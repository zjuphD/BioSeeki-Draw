"""Vectorize isolated, gradually shaded artwork as editable, grouped tonal layers.

Only operate on isolated regions whose measured colours follow a single ink-to-paper
ramp. Keep the original colour trace for adjacent marks, textured regions and any
candidate which fails the source-pixel check.
"""
import math

import numpy as np
from PIL import Image


def _colour(value):
    return "#" + "".join(f"{v:02x}" for v in np.rint(value).clip(0, 255).astype(int))


def _curves(contour, scale, origin):
    """Fit a closed contour using straight edges and bounded-error cubic spans."""
    import cv2
    # Start with a contour stable to subpixel sampling noise.
    vertices = cv2.approxPolyDP(contour, .36 * scale, True).reshape(-1, 2)
    if len(vertices) < 3:
        return "", []
    points = vertices / scale + origin + .5/scale
    count = len(points)
    coarse = cv2.approxPolyDP(vertices.reshape(-1,1,2), 1.7*scale, True).reshape(-1,2)
    anchors = {0}
    if len(coarse) >= 3:
        sides = np.roll(coarse,-1,axis=0) - coarse
        sides = sides / np.maximum(1,np.linalg.norm(sides,axis=1))[:,None]
        corners = coarse[(np.roll(sides,1,axis=0)*sides).sum(axis=1)<.65]
        lookup = {tuple(v):i for i,v in enumerate(vertices)}
        anchors.update(lookup[tuple(v)] for v in corners)
    if len(anchors) < 3:
        anchors.update((count//3, 2*count//3))

    def xy(p):
        return f"{p[0]:.1f} {p[1]:.1f}"
    def unit(v):
        return v/max(1.e-8,float(np.hypot(*v)))

    commands, rendered = ["M"+xy(points[0])], []
    def fit(section, first, last):
        p, q = section[0], section[-1]
        chord = q-p
        length = float(np.hypot(*chord))
        off = section-p
        # Do not write cubic controls for a straight edge.
        if len(section) == 2 or (length and np.abs(off[:,0]*chord[1]-off[:,1]*chord[0]).max() < .43*length
                and np.all(np.diff(off @ chord)>=0)):
            commands.append("L"+xy(q))
            rendered.append(p[None,:])
            return
        arc = np.r_[0., np.linalg.norm(np.diff(section,axis=0),axis=1).cumsum()]
        u = arc / max(arc[-1],1.e-8)
        v = 1-u
        a, b = 3*u*v*v, 3*u*u*v
        residual = section - ((v**3+a)[:,None]*p + (u**3+b)[:,None]*q)
        aa, bb = float(a@a), float(b@b)
        ab = -float(a@b)*float(first@last)
        lhs, rhs = float(a@(residual@first)), -float(b@(residual@last))
        det = aa*bb-ab*ab
        ha, hb = ((bb*lhs-ab*rhs)/det,(aa*rhs-ab*lhs)/det) if det>1.e-9 else (length/3,length/3)
        if min(ha,hb)<0 or max(ha,hb)>arc[-1]:
            ha = hb = length/3
        c1,c2 = p+ha*first,q-hb*last
        def bezier(t):
            t=t[:,None]
            return (1-t)**3*p + 3*t*(1-t)**2*c1 + 3*t*t*(1-t)*c2 + t**3*q
        errors = np.square(section-bezier(u)).sum(axis=1)
        if len(section)<4 or errors.max()<=.47**2:
            commands.append("C"+xy(c1)+" "+xy(c2)+" "+xy(q))
            rendered.append(bezier(np.linspace(0,1,max(4,min(36,math.ceil(arc[-1]/2))),endpoint=False)))
            return
        margin = max(1,len(section)//12)
        k = max(margin,min(len(section)-1-margin,int(np.argmax(errors))))
        tangent = unit(section[k+1]-section[k-1])
        fit(section[:k+1], first, tangent)
        fit(section[k:], tangent, last)

    closed = np.vstack((points,points[:1]))
    edges = sorted(anchors) + [count]
    for start,end in zip(edges,edges[1:]):
        seg = closed[start:end+1]
        if len(seg)<2:
            continue
        # Long straight spans need interior samples: endpoints alone would
        # allow a cubic to bow away from them unnoticed.
        delta = np.diff(seg,axis=0)
        steps = np.maximum(1,np.ceil(np.linalg.norm(delta,axis=1)/2.5).astype(int))
        indices = np.repeat(np.arange(len(steps)),steps)
        fractions = (np.arange(len(indices))-np.repeat(steps.cumsum()-steps,steps))/steps[indices]
        dense = np.vstack((seg[indices]+fractions[:,None]*delta[indices],seg[-1]))
        fit(dense,unit(seg[1]-seg[0]),unit(seg[-1]-seg[-2]))
    return "".join(commands)+"Z", np.concatenate(rendered)


def _contours(mask, scale, origin):
    import cv2
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    curves, samples = [], []
    contours = [contour for contour in contours if abs(cv2.contourArea(contour)) >= 2.5 * scale**2]
    if len(contours) > 64:
        return None, []
    for contour in contours:
        path, vertices = _curves(contour, scale, origin)
        if path:
            curves.append(path)
            samples.append(vertices)
    return "".join(curves), samples


def _tone_levels(values, paper, direction):
    # Centre bins on the most frequent measured colours. A fixed bin boundary
    # through a flat, slightly noisy fill would turn it into hundreds of islands.
    histogram = np.bincount(np.clip(np.rint(values), 0, 255).astype(int), minlength=256)
    available = histogram.copy()
    minimum = max(5, int(values.size*.00012))
    levels = []
    while available.max() > 0:
        support = np.convolve(available, [1,2,3,2,1], mode="same")
        centre = int(np.argmax(support))
        brightness = (paper + centre*direction) @ np.array([.21,.72,.07])
        radius = 1 if brightness < 96 else 2
        lo, hi = max(0,centre-radius), min(256,centre+radius+1)
        counts = available[lo:hi]
        if counts.sum() < minimum:
            # A maximum of the convolution can sit between occupied bins.
            centre = int(np.argmax(available))
            if available[centre] < minimum:
                break
            lo, hi = max(0,centre-radius), min(256,centre+radius+1)
            counts = available[lo:hi]
        levels.append(float(np.average(np.arange(lo,hi), weights=counts)))
        available[lo:hi] = 0
    if len(levels) < 2:
        return levels
    levels.sort()
    cuts = (np.asarray(levels[:-1])+levels[1:])/2
    weights = np.bincount(np.searchsorted(cuts, values),minlength=len(levels))
    # A two-pixel highlight may span much of the tonal range. Give rare
    # intermediate shades fewer layers; retain fine steps across broad ramps.
    clusters = [[v,v,v,int(n)] for v,n in zip(levels,weights)]
    while len(clusters) > 2:
        pairs = [(min(a[3],b[3]), b[1]-a[0], i) for i,(a,b) in enumerate(zip(clusters,clusters[1:]))
                 if min(a[3],b[3]) < max(16,values.size*.004) and b[1]-a[0] <= 13]
        if not pairs:
            break
        _, _, i = min(pairs)
        a,b = clusters[i:i+2]
        weight = a[3]+b[3]
        clusters[i:i+2] = [[a[0],b[1],(a[2]*a[3]+b[2]*b[3])/max(1,weight),weight]]
    return [cluster[2] for cluster in clusters]


def _candidate(rgb, component, neighbours, background, origin):
    import cv2
    size = int(component.sum())
    # Find the outside silhouette, including holes, for a local fidelity check.
    contours, _ = cv2.findContours(component.astype("uint8"), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if len(contours) != 1:
        return None
    outer = np.zeros(component.shape, "uint8")
    cv2.drawContours(outer, contours, -1, 1, cv2.FILLED)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    skirt = cv2.dilate(outer, kernel).astype(bool)
    # The immediate outside of the object must belong to the measured paper.
    diff = rgb.astype("float32") - background
    contrast = np.abs(diff).max(axis=2)
    ring = skirt & ~outer.astype(bool)
    if not ring.any() or (ring & neighbours).any() or np.percentile(contrast[ring], 70) > 10 or contrast[ring].max() > 30:
        return None
    strength = np.percentile(contrast[component], 95)
    if strength < 55:
        return None
    extreme = diff[component & (contrast >= strength)]
    direction = np.median(extreme, axis=0)
    direction /= max(float(np.abs(direction).max()), 1)
    tone = np.maximum(0, (diff * direction).sum(axis=2) / np.dot(direction, direction))
    residual = np.abs(diff - tone[..., None] * direction).max(axis=2)
    if np.percentile(residual[skirt], 99) > 12 or residual[skirt].max() > 31:
        return None  # E.g. a coloured phosphorylation dot or a second ink inside the box.

    # Recover a single outside edge from the original antialiasing, rather than
    # retracing each grey pixel on that edge as another ring of paint.
    # A light hairline between two dark folds can be connected to the paper.
    # Threshold against the paper, not the darkest adjacent fold.
    initial = ((tone > 19) & skirt).astype("uint8")
    exterior, _ = cv2.findContours(initial, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not exterior:
        return None
    cv2.drawContours(initial, [max(exterior, key=cv2.contourArea)], -1, 1, cv2.FILLED)
    inside = cv2.erode(initial, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3,3)))
    if int(inside.sum()) < size * .55:
        return None
    values = tone[inside.astype(bool)]
    if np.percentile(values, 95) - np.percentile(values, 5) < 10:
        return None
    # Extrapolate the interior colour to its own outer edge. The outline carries
    # the antialiasing; intermediate edge pixels are not independent objects.
    _, nearest = cv2.distanceTransformWithLabels(1-inside, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
    table = np.zeros(int(nearest.max())+1, dtype="float32")
    known = inside.astype(bool)
    table[nearest[known]] = tone[known]
    extended = table[nearest]
    fringe = initial.astype(bool) & ~known
    # Use the measured local shade on the inside of the silhouette, with a
    # bounded correction for a one-pixel blend with the paper.
    extended[fringe] = np.maximum(tone[fringe], np.minimum(extended[fringe],tone[fringe]+22))
    paint = cv2.bilateralFilter(extended, 9, 14, 3)
    paint = cv2.bilateralFilter(paint, 7, 8, 2)
    # Keep measured specular rims and other thin high-contrast strokes sharp.
    detailed = cv2.dilate(extended,kernel) - cv2.erode(extended,kernel) > 48
    paint[detailed] = .85*extended[detailed] + .15*paint[detailed]
    # The PDF/PPT path scale is independent of this working resolution.
    scale = 4 if initial.size <= 160_000 else 2
    h, w = initial.shape
    high_size = (w*scale, h*scale)
    silhouette = initial.astype("float32")
    edge = cv2.dilate(initial, kernel) != cv2.erode(initial, kernel)
    coverage = tone / np.maximum(extended, 25)
    silhouette[edge] = np.clip(coverage[edge],0,1) * (tone[edge] > 6)
    silhouette = cv2.GaussianBlur(silhouette, (0,0), .55)
    outline = cv2.resize(silhouette, high_size, interpolation=cv2.INTER_CUBIC) >= .5
    field = cv2.resize(paint, high_size, interpolation=cv2.INTER_CUBIC)

    levels = _tone_levels(paint[known], background, direction)
    if not 3 <= len(levels) <= 100:
        return None
    result = []
    path_bytes = 0
    preview = np.zeros((h*scale, w*scale), "uint8")
    midpoints = (np.asarray(levels[:-1])+levels[1:])/2
    # Paint the most common shade once. Highlight and shadow layers then cover
    # only the parts that vary instead of repeating the whole silhouette.
    dominant = int(np.bincount(np.searchsorted(midpoints,paint[known])).argmax())
    order = [dominant, *range(dominant-1,-1,-1), *range(dominant+1,len(levels))]
    for index in order:
        level = levels[index]
        if index == dominant:
            mask = outline
        elif index < dominant:
            mask = outline & (field < midpoints[index])
        else:
            mask = outline & (field >= midpoints[index-1])
        path, polygons = _contours(mask.astype("uint8"), scale, origin)
        if path is None:
            return None
        if not path:
            continue
        path_bytes += len(path)
        if len(path) > 64_000 or path_bytes > 1_000_000:
            return None
        result.append((path, _colour(background + direction * level)))
        local = [np.rint(((poly - origin)*scale - .5)*16).astype("int32") for poly in polygons]
        cv2.fillPoly(preview, local, int(round(level)), shift=4)
    if len(result) < 2:
        return None
    rendered = cv2.resize(preview, (w, h), interpolation=cv2.INTER_AREA)
    error = np.abs(rendered.astype(float) - tone)
    # Measure on the candidate itself, not the surrounding blank canvas.
    if np.mean(error[outer.astype(bool)]) > 5.5 or np.percentile(error[known], 95) > 13:
        return None
    # Protect tiny high-contrast components that might otherwise disappear in
    # a large figure with a good mean score. Only allow edge-local deviations.
    src8 = np.clip(tone,0,255).astype("uint8")
    tol = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5,5))
    absent = (src8.astype(int) > cv2.dilate(rendered,tol).astype(int)+32) | (
        src8.astype(int) < cv2.erode(rendered,tol).astype(int)-32)
    source_range = cv2.dilate(src8,tol) - cv2.erode(src8,tol)
    output_range = cv2.dilate(rendered,tol) - cv2.erode(rendered,tol)
    # A nearby rendered edge may have the same feature at a slightly different
    # subpixel position. A missing dot or hairline in a flat patch has no edge.
    if np.any(absent & known & (output_range < np.maximum(32, .64*source_range))):
        return None
    return result, skirt


def extract_tonal_shapes(image):
    """Return remaining geometry and measured solid-fill layers per isolated object."""
    try:
        import cv2
    except ImportError:
        return image, []
    if min(image.size) < 60:
        return image, []
    rgb = np.asarray(image.convert("RGB"))
    # Estimate the predominant paper from a bounded sample. Avoid optimizing
    # dense photographs or diagrams with no common background.
    stride = max(1, math.ceil(max(image.size)/500))
    sample = rgb[::stride, ::stride].reshape(-1,3).astype("int32")
    buckets = (sample//8) @ np.array([1024,32,1], dtype="int32")
    bg = np.median(sample[buckets == np.bincount(buckets).argmax()],axis=0).astype("float32")
    if np.mean(np.max(np.abs(sample-bg),axis=1) < 12) < .60:
        return image, []
    # Compare each channel separately to bound peak memory on 16 MP images.
    contrast = np.zeros(rgb.shape[:2], "uint8")
    for channel in range(3):
        np.maximum(contrast, cv2.absdiff(rgb[...,channel], float(bg[channel])), out=contrast)
    _, ids, stats, _ = cv2.connectedComponentsWithStats((contrast > 23).astype("uint8"), connectivity=8)
    groups = []
    remaining = None
    claimed = None
    height,width=contrast.shape
    visited_pixels = 0
    for i in np.flatnonzero(stats[1:,cv2.CC_STAT_AREA] >= 600) + 1:
        x, y, w, h, area = map(int, stats[i])
        if min(w,h)<24 or w*h > 640_000 or area < .12*w*h:
            continue
        if x < 4 or y < 4 or x+w+4 > width or y+h+4 > height:
            continue
        x0, y0, x1, y1 = x-4, y-4, x+w+4, y+h+4
        roi = np.s_[y0:y1, x0:x1]
        visited_pixels += w*h
        if visited_pixels > 2_000_000:
            break
        component = ids[roi] == i
        neighbours = (ids[roi] != 0) & ~component
        result = _candidate(rgb[roi], component, neighbours, bg, np.array([x0, y0]))
        if result is None:
            continue
        layers, removed = result
        if remaining is None:
            remaining = rgb.copy()
            claimed = np.zeros(contrast.shape, bool)
        if (claimed[roi] & removed).any():
            continue
        claimed[roi] |= removed
        remaining[roi][removed] = np.rint(bg).astype("uint8")
        groups.append(layers)
    return (Image.fromarray(remaining), groups) if groups else (image, [])


def append_tonal_shapes(file, groups):
    import xml.etree.ElementTree as ET
    ns = "{http://www.w3.org/2000/svg}"
    ET.register_namespace("", ns[1:-1])
    tree = ET.parse(file)
    for index, layers in enumerate(groups, 1):
        group = ET.SubElement(tree.getroot(), ns+"g", {"id":f"tonal-object-{index}"})
        for path, colour in layers:
            ET.SubElement(group, ns+"path", {"d":path, "fill":colour})
    tree.write(file, encoding="utf-8", xml_declaration=True)
