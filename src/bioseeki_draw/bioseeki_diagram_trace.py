"""Preserve thin coloured outlines in crowded diagrams using the source pixels."""
import math
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image


def _palette(rgb, count):
    # Ordinary median cut spends most of its colours on the paper and large fills.
    stride = max(1, math.ceil(rgb.shape[0] * rgb.shape[1] / 2_000_000))
    pixels = rgb.reshape(-1, 3)[::stride]
    bins = (pixels.astype("int32") // 8) @ np.array([1024, 32, 1], dtype="int32")
    histogram = np.bincount(bins, minlength=32768)
    used = np.flatnonzero(histogram)
    weights = histogram[used]
    means = np.column_stack([np.bincount(bins, weights=c, minlength=32768)[used] / weights for c in pixels.T])
    candidates = weights >= max(4, len(bins) // 150000)
    features, support = means[candidates], weights[candidates]
    if len(features) < 8:
        return None
    centres = [features[support.argmax()]]
    distances = np.full(len(support), np.inf)
    for _ in range(count - 1):
        distances = np.minimum(distances, np.square(features - centres[-1]).sum(axis=1))
        best = np.argmax(distances * support**.30)
        if distances[best] < 36:
            break
        centres.append(features[best])
    palette = np.asarray(centres)
    for _ in range(4):
        assigned = np.square(means[:, None] - palette).sum(axis=2).argmin(axis=1)
        totals = np.bincount(assigned, weights=weights, minlength=len(palette))
        active = totals > 0
        palette = np.column_stack([
            np.bincount(assigned, weights=c * weights, minlength=len(totals))[active] / totals[active]
            for c in means.T
        ])
    paper = means[weights.argmax()]
    difference = palette - paper
    same_paper = (np.abs(difference).max(axis=1) < 12) & (np.ptp(difference, axis=1) < 5)
    palette[same_paper] = paper
    return np.unique(np.rint(palette).clip(0, 255).astype("uint8"), axis=0)


def _colour_table(palette):
    colours = np.indices((64, 64, 64), dtype="int16").reshape(3, -1).T.astype("float32") * 4 + 1.5
    table = np.empty(len(colours), dtype="uint8")
    for start in range(0, len(table), 2048):
        chunk = colours[start:start + 2048]
        table[start:start + len(chunk)] = np.square(chunk[:, None] - palette).sum(axis=2).argmin(axis=1)
    return table


def _classify(rgb, table):
    result = np.empty(rgb.shape[:2], dtype="uint8")
    for start in range(0, len(rgb), 96):
        block = rgb[start:start + 96]
        index = (block[..., 0].astype("int32") // 4 * 64 + block[..., 1] // 4) * 64 + block[..., 2] // 4
        result[start:start + len(block)] = table[index]
    return result


def _curve(contour, scale):
    import cv2
    points = cv2.approxPolyDP(contour, .34 * scale, True).reshape(-1, 2) / scale + .5 / scale
    if len(points) < 3:
        return ""
    following = np.roll(points, -1, axis=0)
    entering = points - np.roll(points, 1, axis=0)
    leaving = following - points
    lengths = np.linalg.norm(entering, axis=1)
    next_lengths = np.roll(lengths, -1)
    corner = ((entering * leaving).sum(axis=1) < .40 * lengths * next_lengths) & (lengths + next_lengths > 4.)
    tangents = (entering + leaving) / (lengths + next_lengths)[:, None]

    def xy(point):
        return f"{point[0]:.1f} {point[1]:.1f}"

    parts = ["M" + xy(points[0])]
    for i, first in enumerate(points):
        j = (i + 1) % len(points)
        last, length = points[j], next_lengths[i]
        if (corner[i] and corner[j]) or length < 1.2:
            parts.append("L" + xy(last))
            continue
        # Short tangents keep arrowheads sharp and prevent loops on tight hairpins.
        handle = min(length / 3, 1.5)
        direction = leaving[i] / length
        a = first + (direction if corner[i] else tangents[i]) * handle
        b = last - (direction if corner[j] else tangents[j]) * handle
        parts.append("C" + xy(a) + " " + xy(b) + " " + xy(last))
    return "".join(parts) + "Z"


def _layer_paths(mask, ink, scale):
    import cv2
    coverage = cv2.GaussianBlur(mask.astype("float32"), (0, 0), .50 * scale)
    binary = (coverage >= .47).astype("uint8")
    del coverage
    count, labels = cv2.connectedComponents(binary)
    support = np.bincount(labels[ink], minlength=count)
    keep = support >= 1.8 * scale**2
    keep[0] = False
    visible = keep[labels].astype("uint8")
    contours, hierarchy = cv2.findContours(visible, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hierarchy is None:
        return
    for idx, (_, _, first_hole, parent) in enumerate(hierarchy[0]):
        if parent != -1:
            continue
        outer = _curve(contours[idx], scale)
        if not outer:
            continue
        parts = [outer]
        hole = first_hole
        while hole != -1:
            if cv2.contourArea(contours[hole]) > .5 * scale**2:
                parts.append(_curve(contours[hole], scale))
            hole = hierarchy[0, hole, 0]
        yield "".join(parts)


def trace_details(image, input_png, out_svg, object_limit, byte_limit):
    """Return control to the compact trace when geometry or working memory exceeds its budget."""
    try:
        import cv2
    except ImportError:
        return None
    width, height = image.size
    area = width * height
    scale = min(3, math.isqrt(14_500_000 // area))
    if area < 140_000 or scale < 2:
        return None
    rgb = np.asarray(image.convert("RGB"))
    sample = rgb[::max(1, height // 300), ::max(1, width // 300)]
    if (np.ptp(sample, axis=2) > 40).mean() < .01:
        return None
    smooth = cv2.bilateralFilter(rgb, 7, 13, 3)
    palette = _palette(smooth, 24)
    if palette is None:
        return None
    table = _colour_table(palette)
    # This profile is for diagram artwork on a dominant ground. Fall back on
    # photographs or complex gradients that cannot be represented by these inks.
    sampled = _classify(sample, table)
    ground = palette[np.bincount(sampled.ravel(), minlength=len(palette)).argmax()]
    border = np.concatenate((sample[0], sample[-1], sample[:, 0], sample[:, -1])).astype("int16")
    foreground = np.abs(sample.astype("int16") - ground).max(axis=2) > 25
    if not foreground.any() or (np.abs(border - ground).max(axis=1) <= 20).mean() < .50:
        return None
    error = np.abs(palette[sampled].astype("int16") - sample).max(axis=2)
    if np.percentile(error[foreground], 97) > 33:
        return None
    large = cv2.resize(smooth, (width * scale, height * scale), interpolation=cv2.INTER_CUBIC)
    indexed = _classify(large, table)
    del large
    paper = np.bincount(indexed.ravel(), minlength=len(palette)).argmax()
    difference = palette.astype("float32") - palette[paper]
    distance = np.linalg.norm(difference, axis=1)
    order = np.argsort(distance)
    colours = palette[order]
    direction = difference[order] / np.maximum(1, distance[order])[:, None]
    ranks = np.argsort(order).astype("uint8")[indexed]
    del indexed
    root = ET.Element("svg", {"xmlns": "http://www.w3.org/2000/svg", "width": str(width),
                              "height": str(height), "viewBox": f"0 0 {width} {height}"})
    ET.SubElement(root, "path", fill="#" + bytes(colours[0]).hex(), d=f"M0 0H{width}V{height}H0Z")
    written = 256
    indices = np.arange(len(order))
    for level in indices[1:]:
        # Underpaint related shades together. A yellow badge touching a blue receptor
        # must not inherit a blue fringe. Islands painted at another level get skipped.
        related = (direction @ direction[level] > .80) | (distance[order[level]] < 25)
        layer = (indices >= level) & related
        layer[level] = True
        colour = "#" + bytes(colours[level]).hex()
        for path in _layer_paths(layer[ranks], ranks == level, scale):
            written += len(path) + 48
            if len(root) >= object_limit or written > byte_limit:
                return None
            ET.SubElement(root, "path", fill=colour, d=path)
    if len(root) <= 1:
        return None
    ET.ElementTree(root).write(out_svg, encoding="utf-8", xml_declaration=True)
    Image.fromarray(palette[_classify(smooth, table)]).save(input_png)
    return {"scale": scale, "colors": len(colours), "trace_options": {
        "engine": "source-colour-contours", "subpixel_scale": scale, "colors": len(colours)}}
