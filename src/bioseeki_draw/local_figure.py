#!/usr/bin/env python3
"""Local diagram -> native editable PPTX. No remote requests or API credentials.

VTracer supplies geometry; pinned MIT Cell_su7 modules export OOXML. Bundled
local PP-OCRv5 supplies optional labels. Scientific photographs should
be preserved as originals instead of tracing their pixels.
"""
from __future__ import annotations

import argparse
from functools import lru_cache
import hashlib
import importlib.util
from io import BytesIO
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "engine"
SCHEMA = "bioseeki-local-figure/1"
MAX_PIXELS = 16_000_000
MAX_OBJECTS = 5000
MAX_TRACE_BYTES = 16 * 1024 * 1024  # Match the desktop SVG artifact size limit.
TRACE_OPTIONS = dict(colormode="color", hierarchical="stacked", mode="spline", filter_speckle=0,
                     color_precision=8, layer_difference=16, corner_threshold=60,
                     length_threshold=4.0, max_iterations=10, splice_threshold=45, path_precision=3)


@lru_cache(maxsize=3)
def _geometry_module(name):
    # The command is also used as a directly loaded module by external callers.
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def editing_geometry():
    return _geometry_module("bioseeki_ppt_geometry")


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        temp = Path(handle.name)
    os.replace(temp, path)


def owned(job, name):
    target = job / name
    if target.is_symlink() or not target.resolve().is_relative_to(job.resolve()):
        raise ValueError("Output path escapes the figure job")
    return target


def dependencies():
    return {name: importlib.util.find_spec(name) is not None for name in ("PIL", "numpy", "vtracer", "fontTools", "pptx")}


def ocr_runtime():
    models = HERE / "models"
    runner = HERE / "ocr_image.py"
    available = runner.is_file() and all((models / f"ch_PP-OCRv5_{role}_mobile.onnx").is_file()
                                         for role in ("det", "rec"))
    return {"available": available, "python": sys.executable, "models": str(models), "runner": str(runner)}


def engine_integrity():
    manifest = json.loads((ENGINE / "upstream.json").read_text(encoding="utf-8"))
    for name, expected in manifest["files"].items():
        if sha(ENGINE / name) != expected:
            raise ValueError(f"Pinned export engine changed: {name}")
    return manifest["commit"]


def run_engine(script, *args):
    result = subprocess.run([sys.executable, "-E", "-s", "-B", "-X", "utf8", str(ENGINE / script), *map(str, args)],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    if result.returncode:
        raise RuntimeError(f"{script}: {(result.stderr or result.stdout)[-1200:]}")
    return result.stdout


def inspect_pptx(file):
    with zipfile.ZipFile(file) as archive:
        slides = [n for n in archive.namelist() if n.startswith("ppt/slides/slide") and n.endswith(".xml")]
        if len(slides) != 1:
            raise ValueError("A figure export must contain exactly one slide")
        root = ET.fromstring(archive.read(slides[0]))
        ns = {"p": "http://schemas.openxmlformats.org/presentationml/2006/main",
              "a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        images = root.findall(".//p:pic", ns)
        paths = root.findall(".//a:custGeom", ns)
        labels = [n.text or "" for n in root.findall(".//a:t", ns)]
        ids = [n.get("id") for n in root.findall(".//p:cNvPr", ns)]
        presets = [p for s in root.findall(".//p:sp", ns) if s.find(".//a:t", ns) is None for p in s.findall("p:spPr/a:prstGeom", ns)]
        groups = root.findall(".//p:grpSp", ns)
        if images or not (paths or presets or labels) or len(set(ids)) != len(ids):
            raise ValueError("PPTX is a raster wrapper, has no native paths, or contains duplicate shape IDs")
        return {"slides": 1, "native_paths": len(paths), "preset_shapes": len(presets), "groups": len(groups), "editable_text_runs": len(labels),
                "text": labels, "raster_images": len(images)}


def fit_native_textboxes(file, labels, source_width):
    """Use measured widths and explicit East Asian fonts in Office text boxes.

    The pinned upstream engine estimates all glyphs at 0.7 em, which clips or
    wraps CJK labels. Adjust only BioSeeki's generated text after that engine.
    """
    from pptx import Presentation
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.util import Emu
    prs = Presentation(file)
    shapes = [s for s in prs.slides[0].shapes if getattr(s, "text", "")]
    if [s.text for s in shapes] != [label["text"] for label in labels]:
        raise ValueError("Native text order does not match the source-bound labels")
    scale = prs.slide_width / source_width
    for shape, label in zip(shapes, labels):
        typography = label["typography"]
        left, _, right, _ = label["ink_box"]
        shape.width = Emu(round((right-left + typography["font_size"]) * scale))
        shape.text_frame.word_wrap = False
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                properties = run._r.get_or_add_rPr()
                if typography.get("letter_spacing"):
                    properties.set("spc", str(round(typography["letter_spacing"]*scale/127)))
                for tag in ("a:ea", "a:cs"):
                    element = properties.find("{http://schemas.openxmlformats.org/drawingml/2006/main}" + tag.split(":")[1])
                    if element is None:
                        element = OxmlElement(tag)
                        properties.append(element)
                    element.set("typeface", typography["family"])
    prs.save(file)


def separate_word_boxes(image, lines):
    """Split overlapping horizontal OCR boxes only along a measured empty gutter."""
    import numpy as np
    data = np.asarray(image.convert("RGB"))
    boxes = []
    result = list(lines)
    for i, line in enumerate(lines):
        try:
            points = np.asarray(line["box"], dtype=float)
        except (TypeError, ValueError, KeyError):
            continue
        if points.shape != (4, 2) or not np.isfinite(points).all():
            continue
        if max(abs(points[0,1]-points[1,1]), abs(points[0,0]-points[3,0]),
               abs(points[2,1]-points[3,1]), abs(points[2,0]-points[1,0])) > 2:
            continue
        x, y = map(math.floor, points.min(axis=0))
        r, b = map(math.ceil, points.max(axis=0))
        if 0 <= x < r < image.width and 0 <= y < b < image.height:
            boxes.append([x, y, r, b, i])
    boxes.sort()
    original_left = [box[0] for box in boxes]
    for k, first in enumerate(boxes):
        for j in range(k+1, len(boxes)):
            other = boxes[j]
            l, t, r, b, _ = first
            x, y, right, bottom, _ = other
            if original_left[j] >= r:
                break
            if not l < x < r < right:
                continue
            h = min(b-t, bottom-y)
            if (min(b, bottom)-max(t, y) < .7*max(b-t,bottom-y)
                    or r-x > .3*min(r-l,right-x) or h < 5):
                continue
            lo, hi = max(l, x-h//4), min(right, r+h//4)
            strip = data[min(t,y):max(b,bottom)+1, lo:hi+1].astype(float)
            bg = np.median(np.concatenate((strip[0],strip[-1])), axis=0)
            free = (np.max(np.abs(strip-bg), axis=(0,2)) <= 15)
            runs = np.flatnonzero(np.diff(np.r_[False, free, False])).reshape(-1,2)
            gaps = [(a,z) for a,z in runs if z-a >= 5 and x <= lo+(a+z)//2 <= r]
            if not gaps:
                continue
            a,z = max(gaps, key=lambda pair: pair[1]-pair[0])
            seam = int(lo + (a+z)//2)
            first[2], other[0] = seam, seam
            for bx, by, ex, ey, index in (first, other):
                result[index] = dict(lines[index], box=[[bx,by],[ex,by],[ex,ey],[bx,ey]])
    return result


def crop_transcription(line):
    """Keep literal characters. A change in case, digit, or scientific sign is a disagreement."""
    text = line["text"]
    crop_reads = line.get("crop_reads")
    if not isinstance(crop_reads, list):
        return text, "single-read"
    reads = [(r["text"], r["score"]) for r in crop_reads if isinstance(r, dict)
             and isinstance(r.get("text"), str) and isinstance(r.get("score"), (float,int))
             and math.isfinite(r["score"]) and .82 <= r["score"] <= 1]
    compact = text.replace(" ", "")
    if any(value.replace(" ", "") != compact for value,_ in reads):
        return text, "disputed"
    if not reads or line["score"] < .85 or max(score for _,score in reads) < .95:
        return text, "single-read"
    if (compact != text and compact.isascii() and compact.isalpha() and compact.isupper()
            and len(compact) >= 3 and len(reads) >= 2 and all(s == compact and c >= .90 for s,c in reads)):
        return compact, "check-word-spacing"
    if any(value == text and score >= .90 for value,score in reads):
        return text, "crop-agreement"
    return text, "single-read"


def letter_bands(mask):
    import numpy as np
    return np.flatnonzero(np.diff(np.r_[False, mask.any(axis=0), False])).reshape(-1,2)


def continuous_word(mask, original_text):
    """Verify that OCR-inserted spaces fall in ordinary inter-letter gaps."""
    import numpy as np
    words = original_text.split()
    bands = letter_bands(mask)
    if len(bands) != sum(map(len, words)) or len(words) < 2:
        return False
    gaps = bands[1:,0] - bands[:-1,1]
    word_breaks = np.cumsum([len(word) for word in words[:-1]]) - 1
    ordinary = np.delete(gaps, word_breaks)
    return bool(ordinary.size and gaps[word_breaks].max() <= 1.35*np.median(ordinary)+1)


def displaced_digit(mask, text):
    """Do not replace a raised/lowered digit with an ordinary baseline character."""
    import numpy as np
    compact = text.replace(" ", "")
    if not any(c in "0123456789" for c in compact):
        return False
    bands = letter_bands(mask)
    if len(bands) != len(compact):
        return False
    for i, c in enumerate(compact):
        if c not in "0123456789":
            continue
        ys = np.flatnonzero(mask[:,bands[i,0]:bands[i,1]].any(axis=1))
        for j in (i-1,i+1):
            if 0 <= j < len(bands) and compact[j].isalpha():
                other = np.flatnonzero(mask[:,bands[j,0]:bands[j,1]].any(axis=1))
                height = other[-1]-other[0]+1
                if ys[-1]-ys[0]+1 < .76*height and abs(ys[-1]+ys[0]-other[-1]-other[0]) > .28*height:
                    return True
    return False


def separator_spacing(text, mask):
    """Restore a missing space only at a visible gutter beside a printed separator."""
    import numpy as np
    if len(text) < 3 or " " in text or not any(c in "/+|" for c in text):
        return text
    bands = letter_bands(mask)
    if len(bands) != len(text):
        return text
    gaps = bands[1:,0]-bands[:-1,1]
    typical = np.median(gaps)
    words = [text[0]]
    for i,gap in enumerate(gaps):
        if gap >= max(4,.18*mask.shape[0],2*typical+1) and (text[i] in "/+|" or text[i+1] in "/+|"):
            words.append(" ")
        words.append(text[i+1])
    return "".join(words)


def clear_safe_labels(image, labels, *, min_confidence=.95):
    """Replace reliable transcriptions on separable backgrounds with live text.

    Check the four sides for crossing marks, compare the local letter shapes,
    and preserve uncertain regions for the outline pass.
    """
    import numpy as np
    data = np.asarray(image.convert("RGB"))
    occupied = np.zeros(data.shape[:2], dtype=bool)
    cleaned = image.copy()
    accepted, retained = _clear_labels(data, cleaned, occupied, enumerate(labels), min_confidence)
    retries = [(i, labels[i]["ink_read"]) for i in retained if isinstance(labels[i].get("ink_read"),dict)]
    if retries:
        additional, reasons = _clear_labels(data, cleaned, occupied, retries, min_confidence)
        for item in additional:
            retained.pop(int(item["id"].split("-")[1])-1)
        retained.update(reasons)
        accepted.extend(additional)
        accepted.sort(key=lambda item: int(item["id"].split("-")[1]))
    return cleaned, accepted, list(retained.values())


def _clear_labels(data, cleaned, occupied, entries, min_confidence):
    import numpy as np
    from PIL import Image
    h, w = data.shape[:2]
    accepted, retained = [], {}
    for index, line in entries:
        text, score, points = line.get("text"), line.get("score"), line.get("box")
        reason = None
        if not isinstance(text, str) or not text.strip() or not isinstance(score, (int, float)) or not math.isfinite(score):
            reason = "uncertain-text"
        if not isinstance(points, list) or len(points) != 4 or any(not isinstance(p, list) or len(p) != 2 or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in p) for p in (points or [])):
            reason = "invalid-box"
        if reason:
            retained[index] = {"text": text, "reason": reason}; continue
        text, reading = crop_transcription(line)
        corroborated = reading in {"crop-agreement", "check-word-spacing"}
        if reading == "disputed" or not corroborated and score < min_confidence:
            retained[index] = {"text": text, "reason": "crop-reads-disagree" if reading == "disputed" else "uncertain-text"}; continue
        horizontal_slack = max(2, min(6, abs(points[1][0] - points[0][0]) * .04))
        if (abs(points[1][1] - points[0][1]) > horizontal_slack or abs(points[2][1] - points[3][1]) > horizontal_slack
                or abs(points[3][0] - points[0][0]) > 2 or abs(points[2][0] - points[1][0]) > 2):
            retained[index] = {"text": text, "reason": "rotated-text"}; continue
        left, right = math.floor(min(p[0] for p in points)) - 1, math.ceil(max(p[0] for p in points)) + 1
        top, bottom = math.floor(min(p[1] for p in points)) - 1, math.ceil(max(p[1] for p in points)) + 1
        if left < 3 or top < 3 or right >= w - 3 or bottom >= h - 3 or right <= left or bottom <= top:
            retained[index] = {"text": text, "reason": "edge-or-invalid-box"}; continue
        if len(text) > 256 or (right-left)*(bottom-top) > 600_000:
            retained[index] = {"text": text, "reason": "oversized-label"}; continue
        patch = data[top-2:bottom+3, left-2:right+3]
        background = label_background(patch)
        permission = None
        if line.get("ink_badge") and corroborated and len(text.strip()) <= 2:
            badge = badge_ground(patch)
            if badge is not None:
                background, permission = badge
        if background is None:
            retained[index] = {"text": text, "reason": "nonuniform-surround-or-crossing-connector"}; continue
        inside = patch[2:-2, 2:-2]
        difference = np.abs(inside.astype(float) - background).max(axis=2)
        visible = difference > 30
        if permission is not None:
            visible &= permission
        ys, xs = np.where(visible)
        if not xs.size:
            retained[index] = {"text": text, "reason": "no-visible-ink"}; continue
        ink_box = [left + int(xs.min()), top + int(ys.min()), left + int(xs.max()) + 1, top + int(ys.max()) + 1]
        ink_mask = visible[ys.min():ys.max()+1, xs.min():xs.max()+1]
        ink_depth = np.percentile(difference[visible], 90)
        structure = difference[ys.min():ys.max()+1, xs.min():xs.max()+1] > max(30, ink_depth*.35)
        if reading == "check-word-spacing" and not continuous_word(structure, line["text"]):
            retained[index] = {"text": line["text"], "reason":"ambiguous-word-spacing"}; continue
        if displaced_digit(structure, text):
            retained[index] = {"text": text, "reason":"uncertain-script-position"}; continue
        opacity = np.clip(difference[ys.min():ys.max()+1, xs.min():xs.max()+1] / ink_depth, 0, 1)
        coverage = float(opacity.mean())
        typography = fit_label(text, ink_box, ink_mask, coverage,
                               allow_similar=corroborated and len(text.strip()) > 1 and permission is None,
                               observed_opacity=opacity if permission is not None else None)
        spaced = separator_spacing(text, structure) if corroborated and permission is None else text
        if typography and spaced != text:
            alternate = fit_label(spaced, ink_box, ink_mask, float(coverage), allow_similar=True)
            if alternate and alternate["ink_agreement"] >= typography["ink_agreement"] + .055:
                text, typography, reading = spaced, alternate, "measured-separator-spacing"
        if typography is None:
            retained[index] = {"text": text, "reason": "no-local-font-with-required-glyphs"}; continue
        agreement = typography["ink_agreement"]
        if not typography["matched"] and typography["method"] != "similar-local-font":
            retained[index] = {"text": text, "reason": "transcription-or-font-does-not-match-source-ink",
                             "ink_agreement": round(agreement, 4)}; continue
        ink = inside[visible]
        core = ink[difference[visible] >= np.percentile(difference[visible], 65)]
        typical = np.median(core, axis=0)
        foreground = core[np.argmin(np.sum((core-typical)**2,axis=1))]
        # Preserve unrelated coloured marks even when a word shares their box.
        direction = foreground - background
        strength = (direction * direction).sum(axis=2)
        alpha = ((inside - background) * direction).sum(axis=2) / np.maximum(1, strength)
        residual = np.abs(inside - (background + alpha.clip(0, 1)[:, :, None]*direction)).max(axis=2)
        tolerance = np.maximum(32, difference*.32)
        foreign = visible & ((residual > tolerance) | (alpha < .08))
        if np.count_nonzero(foreign) > .025*visible.sum() or np.any(foreign & (difference > 60)):
            retained[index] = {"text": text, "reason": "mixed-ink-or-graphics"}; continue
        erase = (difference > 4) & (alpha > .015) & (residual <= tolerance)
        if permission is not None:
            erase &= permission
        occupied_patch = occupied[top:bottom+1, left:right+1]
        if (occupied_patch & erase).any():
            retained[index] = {"text": text, "reason": "overlapping-label"}; continue
        occupied_patch |= erase
        erased = np.array(cleaned.crop((left, top, right+1, bottom+1)))
        erased[erase] = np.rint(background[erase]).clip(0, 255).astype("uint8")
        cleaned.paste(Image.fromarray(erased), (left, top))
        accepted.append({"id": f"label-{index+1}", "text": text, "box": [left, top, right, bottom], "transcription": reading,
                         "ink_box": ink_box, "typography": typography,
                         "ink_agreement": round(agreement, 4),
                         "score": score, "fill": "#" + "".join(f"{int(v):02x}" for v in foreground)})
    return accepted, retained


def badge_ground(patch):
    """Sample the coloured fill around a separately read glyph. Protect its rim and neighbours."""
    import numpy as np
    try:
        import cv2
    except ImportError:
        return None
    if min(patch.shape[:2]) < 8 or max(patch.shape[:2]) > 78:
        return None
    rgb = patch.astype("float32")
    coloured = (np.ptp(rgb,axis=2) > 50) & (rgb.max(axis=2)>100)
    if coloured.mean() < .35:
        return None
    reference = np.median(rgb[coloured],axis=0)
    donors = (np.abs(rgb-reference).max(axis=2)<48).astype("float32")
    if donors.mean() < .32:
        return None
    support = cv2.GaussianBlur(donors,(0,0),3.)
    if support[2:-2,2:-2].min() < .05:
        return None
    ground = cv2.GaussianBlur(rgb*donors[...,None],(0,0),3.) / np.maximum(support[...,None],.01)
    darkness = (ground-rgb) @ np.array([.299,.587,.114],dtype="float32")
    peak = np.percentile(darkness,92)
    if peak < 65:
        return None
    _, parts, stats, _ = cv2.connectedComponentsWithStats((darkness>max(45,.45*peak)).astype("uint8"))
    cores = np.zeros(patch.shape[:2],"uint8")
    for k,(x,y,w,h,area) in enumerate(stats[1:],1):
        if x>=2 and y>=2 and x+w<=cores.shape[1]-2 and y+h<=cores.shape[0]-2 and area>=3:
            cores[parts==k] = 1
    if not cores.any():
        return None
    # Only the measured dark glyph and its antialiasing may change. In particular,
    # a bright speck or a colour change elsewhere on a small circle is not old ink.
    permission = cv2.dilate(cores,np.ones((3,3),"uint8")).astype(bool) & (darkness>5)
    return ground[2:-2,2:-2], permission[2:-2,2:-2]


def label_background(patch):
    """Estimate a slowly varying ground from the four sides; veto a crossing stroke."""
    import numpy as np
    height, width = patch.shape[:2]
    ys, xs = np.ogrid[-1:1:height*1j, -1:1:width*1j]
    ring = np.ones((height, width), dtype=bool)
    ring[2:-2, 2:-2] = False
    row, col = np.where(ring)
    design = np.column_stack((np.ones(len(row)), xs[0,col], ys[row,0], xs[0,col]*ys[row,0]))
    samples = patch[ring].astype(float)
    fit = np.linalg.lstsq(design, samples, rcond=None)[0]
    if not np.isfinite(fit).all():
        return None
    residual = np.max(np.abs(samples - np.einsum("ij,jk->ik", design, fit)), axis=1)
    # A percentile alone misses a one-pixel arrow crossing both samples of the ring.
    if np.percentile(residual, 90) > 12 or residual.max() > 30:
        return None
    background = fit[0] + xs[...,None]*fit[1] + ys[...,None]*fit[2] + (xs*ys)[...,None]*fit[3]
    if np.ptp(background, axis=(0,1)).max() > 64:
        return None
    return background[2:-2, 2:-2]


@lru_cache(maxsize=24)
def local_font(path, index=0):
    from PIL import ImageFont
    from fontTools.ttLib import TTFont
    with TTFont(path, fontNumber=index) as font:
        glyphs = set(font.getBestCmap())
    return ImageFont.truetype(path, 96, index=index), glyphs


@lru_cache(maxsize=1)
def label_fonts():
    windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    mac = Path("/System/Library/Fonts/Supplemental")
    linux = Path("/usr/share/fonts/truetype/dejavu")
    faces = []
    for bold, italic, variant, win, dejavu in (
        (False, False, "", "", ""), (True, False, " Bold", "bd", "-Bold"),
        (False, True, " Italic", "i", "-Oblique"), (True, True, " Bold Italic", "bi", "-BoldOblique")
    ):
        choices = [("Arial", mac/("Arial"+variant+".ttf")), ("Arial", windows/("arial"+win+".ttf")),
                   ("DejaVu Sans", linux/("DejaVuSans"+dejavu+".ttf"))]
        for family, file in choices:
            if file.is_file():
                faces.append((family, str(file), bold, italic))
                break
    for family, file in (("Heiti SC", Path("/System/Library/Fonts/STHeiti Medium.ttc")),
                         ("Hiragino Sans GB", Path("/System/Library/Fonts/Hiragino Sans GB.ttc")),
                         ("Microsoft YaHei", windows/"msyh.ttc"),
                         ("Noto Sans CJK SC", Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"))):
        if file.is_file():
            faces.append((family, str(file), False, False))
    return faces


def fit_label(text, box, source=None, ink_density=None, *, allow_similar=False, observed_opacity=None):
    import numpy as np
    from PIL import Image, ImageFilter
    if not text or len(text) > 300:
        return None
    needed = {ord(c) for c in text if not c.isspace()}
    left, top, right, bottom = box
    fits = []
    opacity_errors = {}
    family_used = None
    for family, path, bold, italic in label_fonts():
        if family_used and family != family_used:
            continue
        font, glyphs = local_font(path)
        if not needed <= glyphs:
            continue
        family_used = family
        mask, offset = font.getmask2(text)
        bounds = mask.getbbox()
        if not bounds:
            continue
        x0, y0, x1, y1 = [bounds[i] + offset[i % 2] for i in range(4)]
        sx, sy = (right-left)/(x1-x0), (bottom-top)/(y1-y0)
        size = min(sx, sy) * font.size
        spec = {"family": family, "font_file": path, "font_size": round(size, 4),
                "bold": bold, "italic": italic, "x": left - x0 * size / font.size,
                "y": top + (.95 - y0 / font.size) * size, "method": "local-font-fit-to-source-ink"}
        if source is None:
            return spec
        target = Image.frombytes("L", mask.size, bytes(mask)).crop(bounds).resize((right-left,bottom-top), Image.Resampling.LANCZOS)
        grayscale = np.asarray(target)
        density = grayscale.mean() / 255
        if observed_opacity is not None:
            opacity_errors[path] = np.abs(grayscale / 255 - observed_opacity).mean()
        target = grayscale > 45
        dice = 2 * np.count_nonzero(source & target) / max(1, source.sum() + target.sum())
        # Check local strokes in both directions. Long common prefixes alone must
        # never authorize replacing a missing suffix, exponent or punctuation.
        def dilate(bits):
            return np.asarray(Image.fromarray(bits.astype("uint8")).filter(ImageFilter.MaxFilter(3))) != 0
        miss_source = source & ~dilate(target)
        miss_target = target & ~dilate(source)
        span = max(4, round((right-left) / max(1, len(text.strip()))))
        quality = 1.0
        for x in range(0, right-left, span):
            area = slice(x, min(right-left, x+span))
            for bits, miss in ((source, miss_source), (target, miss_target)):
                n = bits[:,area].sum()
                if n >= 3:
                    quality = min(quality, 1 - miss[:,area].sum()/n)
        spec.update(ink_agreement=float(dice), local_coverage=float(quality), aspect_ratio=float(sx/sy),
                    matched=bool(dice >= .72 and quality >= .77 and .82 <= sx/sy <= 1.22))
        rank = dice*.8 + quality*.2
        fits.append((spec, rank, density))
    if not fits:
        return None
    best = max(fits, key=lambda fit: (fit[0]["matched"], fit[1]))[0]
    if best["italic"] and best["matched"]:
        # Similar font outlines can give an upright word a slightly better
        # italic score. Check whether straightening the observed strokes
        # actually sharpens their vertical projection before adding a slant.
        height, width = source.shape
        spread = math.ceil(height*.21)
        projection = np.zeros(width + spread + 2)
        for row, ink in enumerate(source):
            offset = row*.21
            column = int(offset)
            fraction = offset-column
            projection[column:column+width] += ink*(1-fraction)
            projection[column+1:column+width+1] += ink*fraction
        upright = np.pad(source.sum(axis=0, dtype=float), 1)
        if np.square(np.diff(projection)).sum() < .77*np.square(np.diff(upright)).sum():
            straight = [fit for fit in fits if not fit[0]["italic"]]
            if straight:
                best = max(straight, key=lambda fit: (fit[0]["matched"], fit[1]))[0]
    if best["matched"] and ink_density is not None:
        # Verify the transcription first, then select the closest observed stroke
        # weight without mistaking an alternate font's spacing for missing ink.
        eligible = [(spec,rank,density) for spec,rank,density in fits
                    if spec["italic"] == best["italic"] and spec["ink_agreement"] >= .70
                    and spec["local_coverage"] >= .65 and rank >= .68
                    and .82 <= spec["aspect_ratio"] <= 1.22]
        if observed_opacity is not None:
            # On a small badge a one-pixel shift changes the average density.
            # Match where the dark strokes actually lie on the coloured fill.
            best = min(eligible, key=lambda fit: opacity_errors[fit[0]["font_file"]] + .25*(1-fit[1]))[0]
        else:
            best = max(eligible, key=lambda fit: fit[1] - 2*abs(fit[2]-ink_density))[0]
        best["matched"] = True
    if allow_similar and not best["matched"]:
        # Recognition was checked separately. Select an available face and keep
        # the measured cap height and tracking of widely spaced labels.
        upright = [fit for fit in fits if not fit[0]["italic"]]
        spec, _, _ = max(upright or fits, key=lambda fit: fit[1] - (abs(fit[2]-ink_density) if ink_density is not None else 0))
        best = dict(spec, method="similar-local-font")
    if (allow_similar and ink_density is not None and text.isascii() and text.isupper()
            and len(text) > 1 and best["aspect_ratio"] > 1.05 and len(letter_bands(source)) == len(text)):
        # Track separated capitals at their measured height. Comparing a word
        # stretched to fill the box otherwise mistakes wide spacing for bold ink.
        candidates = [fit for fit in fits if fit[0]["italic"] == best["italic"]]
        spec, _, _ = min(candidates, key=lambda fit: abs(fit[2]/fit[0]["aspect_ratio"] - ink_density))
        best = dict(spec, method="similar-local-font")
        extra = (right-left)*(1-1/best["aspect_ratio"])/(len(text)-1)
        best["letter_spacing"] = round(max(0, min(extra, .6*best["font_size"])), 4)
    return best


def extract_outline_labels(original, cleaned, lines, accepted, job):
    """Trace uncertain lettering from source ink without transcribing characters.

    Restrict to a dominant uniform surround and one ink/background color line. This avoids
    turning anti-aliased glyphs into many competing colored fragments, without
    painting over connectors, multicolored graphics or guessing any letters.
    """
    import numpy as np
    import vtracer
    from PIL import Image
    data = np.asarray(original)
    height, width = data.shape[:2]
    occupied = [label["box"] for label in accepted]
    regions = []
    target = cleaned.copy()
    directory = owned(job, "outline-inputs")
    for index, line in enumerate(lines):
        points = line.get("box")
        if (not isinstance(points, list) or len(points) != 4
                or any(not isinstance(p, list) or len(p) != 2
                       or any(not isinstance(v, (int, float)) or not math.isfinite(v) for v in p) for p in points)):
            continue
        left, right = math.floor(min(p[0] for p in points))-1, math.ceil(max(p[0] for p in points))+1
        top, bottom = math.floor(min(p[1] for p in points))-1, math.ceil(max(p[1] for p in points))+1
        box = [left, top, right, bottom]
        if (left < 3 or top < 3 or right >= width-3 or bottom >= height-3 or right <= left or bottom <= top
                or any(not (right < a[0] or left > a[2] or bottom < a[1] or top > a[3]) for a in occupied)):
            continue
        border = np.concatenate([data[top-2:top, left-2:right+3].reshape(-1, 3),
                                 data[bottom+1:bottom+3, left-2:right+3].reshape(-1, 3),
                                 data[top:bottom+1, left-2:left].reshape(-1, 3),
                                 data[top:bottom+1, right+1:right+3].reshape(-1, 3)])
        background = np.median(border, axis=0)
        if np.mean(np.max(np.abs(border.astype(float)-background), axis=1) <= 10) < .95:
            continue
        pixels = data[top:bottom+1, left:right+1].astype(float)
        visible = np.max(np.abs(pixels-background), axis=2) > 30
        if not visible.any():
            continue
        # Generated figures often contain a slight colour gradient inside each
        # glyph. A single exact RGB mode plus a tight residual punches holes
        # through legitimate strokes. Use the robust core colour instead.
        contrast = np.max(np.abs(pixels-background), axis=2)
        ink = np.median(pixels[visible & (contrast >= np.percentile(contrast[visible], 85))], axis=0)
        vector = ink-background
        denominator = float(vector @ vector)
        if denominator < 900:
            continue
        alpha = ((pixels-background) @ vector) / denominator
        # A darker shade of the same ink still belongs to the glyph. Clip opacity
        # for painting only; clipping it here would discard its darkest strokes.
        residual = np.max(np.abs(pixels-background-np.maximum(alpha, 0)[..., None]*vector), axis=2)
        # Preserve differently colored components and any ink connected to the
        # box boundary, including thin arrows that only cross a few border pixels.
        covered = (alpha > .05) & (residual <= 24)
        stack = [(int(y), int(x)) for y, x in np.argwhere(covered)
                 if y == 0 or x == 0 or y == covered.shape[0]-1 or x == covered.shape[1]-1]
        while stack:
            y, x = stack.pop()
            if not covered[y, x]:
                continue
            covered[y, x] = False
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y+dy, x+dx
                    if 0 <= ny < covered.shape[0] and 0 <= nx < covered.shape[1] and covered[ny, nx]:
                        stack.append((ny, nx))
        mask = (covered & (alpha > .45)).astype("uint8")
        if not mask.any():
            continue
        directory.mkdir(exist_ok=True)
        mask_path = directory / f"outline-{index+1}.png"
        trace_mask_path = directory / f"outline-{index+1}-trace.png"
        svg_path = directory / f"outline-{index+1}.svg"
        # Retain source antialiasing before enlargement. Thresholding first and
        # repeating pixels would permanently bake pixel stairs into the vector.
        opacity = np.clip(alpha, 0, 1) * covered
        source_ink = Image.fromarray(np.rint(255*(1-opacity)).astype("uint8"))
        source_ink.save(mask_path)
        # Interpolate the measured edge at bounded subpixel resolution, then
        # fit short curves. No font substitution or OCR transcription is used.
        trace_scale = 4 if mask.size <= 1_000_000 else 2 if mask.size <= 4_000_000 else 1
        sampled = source_ink.resize((source_ink.width*trace_scale, source_ink.height*trace_scale), Image.Resampling.LANCZOS)
        sampled.point(lambda value: 0 if value < 140 else 255).save(trace_mask_path)
        vtracer.convert_image_to_svg_py(str(trace_mask_path), str(svg_path), colormode="binary", mode="spline",
                                       filter_speckle=0, corner_threshold=60, length_threshold=1.,
                                       splice_threshold=45, path_precision=4)
        region_pixels = np.array(target.crop((left, top, right+1, bottom+1)))
        region_pixels[covered] = background.astype("uint8")
        target.paste(Image.fromarray(region_pixels), (left, top))
        regions.append({"box": box, "svg": str(svg_path), "source_mask": str(mask_path),
                        "trace_mask": str(trace_mask_path), "trace_scale": trace_scale,
                        "edge_method": "source-antialias-lanczos-subpixel-spline",
                        "fill": "#"+"".join(f"{int(v):02x}" for v in ink),
                        "method": "source-ink-outline-no-character-transcription"})
        occupied.append(box)
    return target, regions


def append_outline_paths(svg, regions):
    tree = ET.parse(svg)
    root = tree.getroot()
    ns = "{http://www.w3.org/2000/svg}"
    for index, region in enumerate(regions):
        group = ET.SubElement(root, ns+"g", {"transform": f"translate({region['box'][0]},{region['box'][1]}) scale({1/region['trace_scale']})"})
        for node in ET.parse(region["svg"]).getroot():
            if node.tag.rsplit("}", 1)[-1] == "path" and node.get("d", "").strip():
                node.set("fill", region["fill"])
                group.append(node)
    tree.write(svg, encoding="utf-8", xml_declaration=True)


def native_geometry_source(image, source_sha256, manifest_path):
    """Validate an explicit source-bound native reconstruction, never guess it.

    Background restoration may change only the measured old-ink pixels inside
    declared boxes. A supplied background cannot erase another colored object.
    The untouched original, measured geometry and both hashes remain auditable.
    """
    import numpy as np
    from PIL import Image
    from fontTools.pens.boundsPen import BoundsPen
    from fontTools.svgLib.path import parse_path
    path = Path(manifest_path).resolve()
    manifest_payload = path.read_bytes()
    spec = json.loads(manifest_payload)
    width, height = image.size
    if (spec.get("schema") != "bioseeki-native-geometry/1" or spec.get("source_sha256") != source_sha256
            or spec.get("canvas") != {"width": width, "height": height}):
        raise ValueError("Native geometry source identity or canvas does not match")
    background_path = (path.parent / spec["background"]["file"]).resolve()
    if not background_path.is_relative_to(path.parent):
        raise ValueError("Native geometry background path or hash is invalid")
    background_payload = background_path.read_bytes()
    background_sha = hashlib.sha256(background_payload).hexdigest()
    if background_sha != spec["background"]["sha256"]:
        raise ValueError("Native geometry background path or hash is invalid")
    with Image.open(BytesIO(background_payload)) as source:
        if source.size != image.size or source.mode != "RGB":
            raise ValueError("Native geometry background requires the exact RGB source canvas")
        background = source.copy()
    data = np.asarray(image).astype(int)
    allowed = np.zeros((height, width), dtype=bool)
    objects = spec.get("objects")
    if not isinstance(objects, list) or not 1 <= len(objects) <= 50:
        raise ValueError("Native geometry needs 1–50 measured objects")
    for obj in objects:
        box, ink = obj.get("box"), obj.get("ink_rgb")
        if (not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box)
                or not 0 <= box[0] < box[2] <= width or not 0 <= box[1] < box[3] <= height
                or not isinstance(ink, list) or len(ink) != 3 or any(type(v) is not int or not 0 <= v <= 255 for v in ink)):
            raise ValueError("Native geometry box or measured ink is invalid")
        left, top, right, bottom = box
        allowed[top:bottom, left:right] |= np.max(np.abs(data[top:bottom, left:right]-ink), axis=2) <= 8
        d = obj.get("path")
        if not isinstance(d, str) or len(d) > 50_000:
            raise ValueError("Native geometry path must be bounded SVG path data")
        pen = BoundsPen(None)
        parse_path(d, pen)
        bounds = pen.bounds
        if (not bounds or any(not math.isfinite(v) for v in bounds)
                or bounds[0] < left-1 or bounds[1] < top-1 or bounds[2] > right+1 or bounds[3] > bottom+1):
            raise ValueError("Native geometry path escapes its measured source box")
        if not d.rstrip().lower().endswith('z'):
            raise ValueError("Native filled geometry must be closed")
    changed = np.any(data != np.asarray(background), axis=2)
    if np.any(changed & ~allowed):
        raise ValueError("Native background changes pixels outside declared original ink")
    return background, objects, {"manifest_sha256": hashlib.sha256(manifest_payload).hexdigest(), "background_sha256": background_sha,
                                 "changed_ink_pixels": int(changed.sum()), "objects": objects,
                                 "status": "measured-native-reconstruction-needs-visual-review"}, background_payload


def append_native_geometry(svg, objects):
    tree = ET.parse(svg)
    root = tree.getroot()
    for obj in objects:
        ET.SubElement(root, "{http://www.w3.org/2000/svg}path",
                      {"d": obj["path"], "fill": "#"+"".join(f"{v:02x}" for v in obj["ink_rgb"])})
    tree.write(svg, encoding="utf-8", xml_declaration=True)


class ObjectLimitExceeded(ValueError):
    def __init__(self, count):
        self.count = count
        super().__init__(f"Vector object count {count} exceeds the {MAX_OBJECTS} object limit")


class TraceSizeExceeded(ValueError):
    def __init__(self, size):
        self.size = size
        super().__init__(f"Local trace needs {size} bytes, above the {MAX_TRACE_BYTES} byte limit")


def check_trace_size(path):
    size = path.stat().st_size
    if size > MAX_TRACE_BYTES:
        raise TraceSizeExceeded(size)


def prefer_tonal_trace(raw_svg, input_png, original_image, layer_count, options):
    """Keep the ordinary trace if it already uses fewer objects for the same input."""
    import vtracer

    def path_count(path):
        if path.stat().st_size > MAX_TRACE_BYTES:
            return math.inf
        return sum(bool(node.get("d", "").strip()) for node in ET.parse(path).iter("{http://www.w3.org/2000/svg}path"))

    with tempfile.TemporaryDirectory(dir=raw_svg.parent) as tmp:
        original_png = Path(tmp) / "source.png"
        original_svg = Path(tmp) / "trace.svg"
        original_image.save(original_png)
        vtracer.convert_image_to_svg_py(str(original_png), str(original_svg), **options)
        if path_count(raw_svg) + layer_count < path_count(original_svg):
            return True
        shutil.copyfile(original_svg, raw_svg)
        shutil.copyfile(original_png, input_png)
        return False


def normalize_svg(path, width, height, text_count=0):
    check_trace_size(path)
    payload = path.read_bytes()
    if b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
        raise ValueError("Oversized or unsafe vector XML")
    root = ET.fromstring(payload)
    root.set("viewBox", f"0 0 {width} {height}")
    empty = 0
    # VTracer can emit non-rendering empty nodes for degenerate color clusters.
    # Retain the raw trace separately and remove only d="" nodes, never paths
    # that carry actual geometry, so the canonical SVG has the same appearance.
    for parent in list(root.iter()):
        for node in list(parent):
            if node.tag.rsplit("}", 1)[-1] == "path" and not node.get("d", "").strip():
                parent.remove(node)
                empty += 1
    count = 0
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] in {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon"}:
            count += 1
            node.set("id", f"geometry-{count:06d}")
    if count + text_count > MAX_OBJECTS:
        raise ObjectLimitExceeded(count + text_count)
    if not count:
        raise ValueError("The trace contains no visible geometry")
    editing_geometry().restore_trace_shapes(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return count, empty


def illustration_palette(image, colors=64):
    """Bound gradient fragments without merging small, distinct coloured markers.

    Ordinary median-cut can map a tiny yellow phosphorylation marker to a large
    salmon protein. Reserve source-measured hue representatives, then assign
    exact nearest RGB colours rather than a coarse palette lookup table.
    """
    import numpy as np
    from PIL import Image
    rgb = np.asarray(image.convert("RGB"))
    hsv = np.asarray(image.convert("HSV"))
    hue = hsv[...,0].astype("int32")*12//256
    saturated = (hsv[...,1]>64)&(hsv[...,2]>60)
    representatives=[]
    for bucket in range(12):
        samples=rgb[saturated&(hue==bucket)]
        if len(samples)>=16:
            representatives.append(np.rint(np.median(samples,axis=0)).astype("uint8"))
    quantized=image.quantize(colors=colors-len(representatives),method=Image.Quantize.MEDIANCUT,dither=Image.Dither.NONE)
    indices=[index for _,index in quantized.getcolors()]
    palette=np.asarray(quantized.getpalette(),dtype="uint8").reshape(-1,3)[indices]
    palette=np.unique(np.concatenate([palette,np.asarray(representatives,dtype="uint8").reshape(-1,3)]),axis=0)
    flat=rgb.reshape(-1,3);result=np.empty_like(flat)
    for start in range(0,len(flat),8192):
        block=flat[start:start+8192].astype("int32")
        delta=block[:,None,:]-palette[None,:,:].astype("int32")
        nearest=np.argmin(np.sum(delta*delta,axis=2),axis=1)
        result[start:start+len(block)]=palette[nearest]
    return Image.fromarray(result.reshape(rgb.shape))


def progress_regions(lines, width, height):
    regions = []
    for index, line in enumerate(lines[:100]):
        points = line.get("box")
        if not isinstance(points, list) or len(points) != 4 or any(
                not isinstance(p, list) or len(p) != 2 or
                not all(isinstance(v, (int, float)) and math.isfinite(v) for v in p) for p in points):
            continue
        xs, ys = zip(*points)
        box = [max(0,min(xs)), max(0,min(ys)), min(width,max(xs)), min(height,max(ys))]
        if box[2] > box[0] and box[3] > box[1]:
            regions.append({"id": f"label-{index+1}", "text": str(line.get("text") or "")[:160], "box": box})
    return regions


def convert(image_path, output_root, *, text_mode="auto", labels_file=None, native_objects=None, trace_profile="auto", progress=False):
    started = time.monotonic()
    missing = [name for name, ready in dependencies().items() if not ready]
    if missing:
        raise RuntimeError("Missing local dependencies: " + ", ".join(missing))
    from PIL import Image, ImageOps
    import vtracer
    if trace_profile not in {"auto", "source", "illustration"}:
        raise ValueError("Unknown tracing profile")
    trace_options = dict(TRACE_OPTIONS)
    upstream_commit = engine_integrity()
    image_path, output_root = Path(image_path).resolve(), Path(output_root).resolve()
    original_hash = sha(image_path)
    output_root.mkdir(parents=True, exist_ok=True)
    job = output_root / ("figure-" + uuid.uuid4().hex[:12])
    job.mkdir(mode=0o700)
    report_file = owned(job, "report.json")
    report = {"schema": SCHEMA, "state": "running", "job": str(job), "source_sha256": original_hash,
              "backend": "local-vtracer-cell-ooxml", "network_calls": 0, "upstream_commit": upstream_commit,
              "text_mode": text_mode,
              "trace_profile": trace_profile, "trace_options": trace_options,
              "stage_seconds": {}}
    write_json(report_file, report)
    last_stage = started
    snapshot = {"stage":"starting", "regions": []}
    def publish(stage):
        if progress:
            snapshot["stage"] = stage
            write_json(output_root / "progress.json", snapshot)
    def checkpoint(stage):
        nonlocal last_stage
        now = time.monotonic()
        report["stage_seconds"][stage] = round(now-last_stage, 3)
        report["last_completed_stage"] = stage
        report["elapsed_seconds"] = round(now-started, 3)
        write_json(report_file, report)
        last_stage = now
    try:
        publish("source-normalization")
        shutil.copyfile(image_path, owned(job, "original" + image_path.suffix.lower()))
        with Image.open(image_path) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValueError(f"The figure exceeds the {MAX_PIXELS//1000000} MP local conversion limit")
            image = ImageOps.exif_transpose(source).convert("RGBA")
            white = Image.new("RGBA", image.size, "white")
            white.alpha_composite(image)
            image = white.convert("RGB")
        source_png = owned(job, "source.png")
        image.save(source_png)
        width, height = image.size
        snapshot["canvas"] = [width, height]
        geometry_source = image
        native, native_receipt = [], None
        if native_objects:
            geometry_source, native, native_receipt, background_payload = native_geometry_source(image, sha(source_png), native_objects)
            owned(job, "native-background.png").write_bytes(background_payload)
            shutil.copyfile(native_objects, owned(job, "native-source-spec.json"))
            if sha(owned(job, "native-source-spec.json")) != native_receipt["manifest_sha256"]:
                raise ValueError("Native source manifest changed during conversion")
            write_json(owned(job, "native-geometry.json"), native_receipt)
        checkpoint("source-normalization")
        publish("local-ocr")
        labels = []
        notes = []
        ocr = ocr_runtime()
        if text_mode != "outlines":
            if labels_file:
                raw = json.loads(Path(labels_file).read_text(encoding="utf-8"))
                if raw.get("source_sha256") != sha(source_png) or raw.get("canvas") != {"width": width, "height": height}:
                    raise ValueError("OCR labels belong to a different source image or coordinate canvas")
                write_json(owned(job, "ocr.json"), raw)
            elif ocr["available"]:
                proc = subprocess.run([ocr["python"], "-E", "-s", "-B", "-X", "utf8", ocr["runner"], "--diagram", "--image", str(source_png),
                                       "--models-dir", ocr["models"], "--out", str(owned(job, "ocr.json"))],
                                      capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
                if proc.returncode:
                    if text_mode == "editable":
                        raise RuntimeError("Local OCR failed: " + (proc.stdout or proc.stderr)[-500:])
                    raw = {"lines": []}
                    notes.append("本地 OCR 未通过；文字保留为矢量轮廓，不能直接改字。")
                else:
                    raw = json.loads(owned(job, "ocr.json").read_text(encoding="utf-8"))
            else:
                if text_mode == "editable":
                    raise RuntimeError("Local OCR is unavailable; reinstall BioSeeki Draw or explicitly select outlines mode")
                raw = {"lines": []}
                notes.append("本地 OCR 未就绪；文字保留为矢量轮廓，不能直接改字。")
            if "source_sha256" in raw and (raw["source_sha256"] != sha(source_png) or raw.get("canvas") != {"width": width, "height": height}):
                raise ValueError("Local OCR returned a different source identity or canvas")
            labels = raw.get("lines", [])
            if not isinstance(labels, list):
                raise ValueError("Local OCR lines must be an array")
        snapshot["regions"] = progress_regions(labels, width, height)
        snapshot["detected"] = len(labels)
        publish("label-layout")
        checkpoint("local-ocr")
        layout_labels = separate_word_boxes(geometry_source, labels)
        cleaned, live_labels, retained = clear_safe_labels(geometry_source, layout_labels)
        cleaned, outline_regions = extract_outline_labels(geometry_source, cleaned, layout_labels, live_labels, job)
        accepted_by_id = {item["id"]:item for item in live_labels}
        for item in snapshot["regions"]:
            accepted_label = accepted_by_id.get(item["id"])
            item["editable"] = accepted_label is not None
            if accepted_label:
                item["text"] = accepted_label["text"]
        snapshot["editable"] = len(live_labels)
        checkpoint("label-layout")
        publish("local-vectorization")
        cleaned_path = owned(job, "geometry-input.png")
        raw_svg = owned(job, "geometry.svg")
        tone_groups = []
        trace_source = cleaned
        if trace_profile != "source":
            tones = _geometry_module("bioseeki_tonal_shapes")
            trace_source, tone_groups = tones.extract_tonal_shapes(cleaned)
        def trace(simplified):
            trace_input = trace_source
            detail = None
            if simplified and not tone_groups:
                reserved = len(live_labels) + len(native)
                for region in outline_regions:
                    reserved += sum(bool(node.get("d","").strip()) for node in ET.parse(region["svg"]).iter())
                detail = _geometry_module("bioseeki_diagram_trace").trace_details(
                    trace_source, cleaned_path, raw_svg, MAX_OBJECTS-reserved, MAX_TRACE_BYTES)
            if detail:
                report["detail_trace"] = detail
                report["palette_reduction"] = {"colors":detail["colors"], "method":"edge-colours-subpixel", "dither":False}
                report["trace_options"] = detail["trace_options"]
                if "trace_fallback" in report:
                    report["trace_fallback"]["colors"] = detail["colors"]
                    snapshot["fallback"] = report["trace_fallback"]
                notes.append("已按原图细描边和标记颜色重新采样。")
            elif simplified:
                trace_input = illustration_palette(trace_source)
                trace_options.update(filter_speckle=4, color_precision=6, layer_difference=24)
                report["palette_reduction"] = {"colors": 64, "method": "hue-preserving-median", "dither": False}
                notes.append("机制图归并至 64 色，细微渐变和纹理会有所简化。")
            if detail is None:
                trace_input.save(cleaned_path)
                vtracer.convert_image_to_svg_py(str(cleaned_path), str(raw_svg), **trace_options)
            report.pop("tonal_objects", None)
            if tone_groups:
                layers = sum(map(len, tone_groups))
                original = illustration_palette(cleaned) if simplified else cleaned
                if prefer_tonal_trace(raw_svg, cleaned_path, original, layers, trace_options):
                    report["tonal_objects"] = {"groups": len(tone_groups), "layers": layers}
            check_trace_size(raw_svg)
            shutil.copyfile(raw_svg, owned(job, "trace-raw.svg"))
            if "tonal_objects" in report:
                tones.append_tonal_shapes(raw_svg, tone_groups)
            if outline_regions:
                append_outline_paths(raw_svg, outline_regions)
            if native:
                append_native_geometry(raw_svg, native)
            return normalize_svg(raw_svg, width, height, len(live_labels))
        try:
            count, empty_paths = trace(trace_profile == "illustration")
        except (ObjectLimitExceeded, TraceSizeExceeded) as exc:
            if trace_profile != "auto":
                raise
            limit = ({"reason": "object-limit", "first_objects": exc.count} if isinstance(exc, ObjectLimitExceeded)
                     else {"reason": "trace-size", "first_bytes": exc.size})
            report["trace_fallback"] = {**limit, "colors": 64}
            snapshot["fallback"] = report["trace_fallback"]
            publish("palette-retry")
            count, empty_paths = trace(True)
        snapshot["paths"] = count
        publish("svg-merge-and-validation")
        checkpoint("local-vectorization")
        master = owned(job, "figure.svg")
        if live_labels:
            manifest = {"schema_version": "1.0", "source_canvas": {"width": width, "height": height}, "text_elements": []}
            for label in live_labels:
                left, top, right, bottom = label["box"]
                typography = label["typography"]
                manifest["text_elements"].append({"id": label["id"], "content": label["text"],
                    "source_bbox": [left, top, right-left, bottom-top], "x": typography["x"], "y": typography["y"],
                    "coordinate_space": "pixels", "font_size": typography["font_size"], "font_size_space": "pixels",
                    "font_family": typography["family"], "font_weight": "bold" if typography["bold"] else "normal",
                    "font_style": "italic" if typography["italic"] else "normal", "fill": label["fill"], "text_anchor": "start", "paint_order": 999999})
            write_json(owned(job, "text-manifest.json"), manifest)
            run_engine("merge_live_text.py", "--input-svg", raw_svg, "--text-manifest", owned(job, "text-manifest.json"), "--output-svg", master)
            tracking = {label["id"]:label["typography"]["letter_spacing"] for label in live_labels if label["typography"].get("letter_spacing")}
            if tracking:
                tree = ET.parse(master)
                for node in tree.iter("{http://www.w3.org/2000/svg}text"):
                    if node.get("id") in tracking:
                        node.set("letter-spacing", str(tracking[node.get("id")]))
                tree.write(master, encoding="utf-8", xml_declaration=True)
            notes.append("OCR 文字未经人工校对；请核对基因名、数字、单位及上下标。")
        else:
            shutil.copyfile(raw_svg, master)
            notes.append("图中文字保留为矢量轮廓，未声明可直接编辑字符。")
        if retained:
            notes.append(f"{len(retained)} 处文字因置信度、背景或连线关系不明确，保留原轮廓。")
        if outline_regions:
            notes.append(f"{len(outline_regions)} 处按原图字迹提取单色矢量轮廓，不重新识别或改写字符。")
        if native:
            notes.append(f"{len(native)} 处基础图形按实测参数原生重建；请核对端点、指向、宽度及遮挡关系。")
        run_engine("validate_vector_svg.py", "--svg", master, "--strict-ids", "--report", owned(job, "svg-audit.json"))
        checkpoint("svg-merge-and-validation")
        publish("geometry-cache")
        cache = owned(job, "geometry-cache")
        run_engine("prepare_geometry_cache.py", "--input", master, "--output-dir", cache, "--job-id", job.name)
        checkpoint("geometry-cache")
        publish("native-pptx-export")
        pptx = owned(job, "figure.pptx")
        run_engine("run_cell_ppt_ooxml.py", "--geometry-cache", cache / "geometry-cache.json", "--output-pptx", pptx)
        if live_labels:
            fit_native_textboxes(pptx, live_labels, width)
        tonal_positions = editing_geometry().group_tonal_layers(
            pptx, master, cache / "geometry-cache.json", canvas=(width,height) if progress else None) if "tonal_objects" in report else []
        snapshot["elements"] = tonal_positions + editing_geometry().finish_pptx(
            pptx, master, cache / "geometry-cache.json", live_labels, canvas=(width,height) if progress else None)
        inspection = inspect_pptx(pptx)
        if len(live_labels) != inspection["editable_text_runs"]:
            raise ValueError("Editable label count does not match the native PPTX text")
        if sha(image_path) != original_hash:
            raise ValueError("Original input changed during conversion; compare against the saved snapshot")
        checkpoint("native-pptx-export")
        publish("completed")
        report.update(state="needs_visual_review", pptx=str(pptx), pptx_sha256=sha(pptx), svg=str(master),
                      source_png=str(source_png), canvas={"width": width, "height": height},
                      ocr_json=str(owned(job,"ocr.json")) if owned(job,"ocr.json").is_file() else None,
                      vector_objects=count, nonrendering_trace_nodes=empty_paths,
                      editable_labels=live_labels, retained_labels=retained,
                      source_outline_regions=outline_regions,
                      native_geometry=native_receipt,
                      inspection=inspection, notes=notes, elapsed_seconds=round(time.monotonic()-started, 3),
                      source_unchanged=True, source_png_sha256=sha(source_png))
        write_json(report_file, report)
        return report
    except Exception as exc:
        report.update(state="failed", error=str(exc)[:1500], elapsed_seconds=round(time.monotonic()-started, 3))
        write_json(report_file, report)
        raise


def fit_vector_textboxes(file, cache_file):
    """Give native labels enough measured width without changing their anchor.

    The pinned exporter estimates 0.7 em per character; DNA/WWW can be wider,
    and some Office renderers wrap those labels even with wrap disabled.
    """
    from PIL import ImageFont
    from pptx import Presentation
    from pptx.util import Emu
    cache = json.loads(Path(cache_file).read_text(encoding="utf-8"))
    atoms = {a["objectName"]: a["text"] for a in cache["atoms"] if a["kind"] == "text"}
    prs = Presentation(file)
    adjusted = []
    scale = prs.slide_width/cache["view_box"][2]
    for shape in prs.slides[0].shapes:
        spec = atoms.get(shape.name)
        if spec is None:
            continue
        paragraph = shape.text_frame.paragraphs[0]
        run = paragraph.runs[0]
        size = run.font.size
        text = str(spec["contents"])
        font_name = "Arial Bold.ttf" if run.font.bold else "Arial.ttf"
        windows = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        font_paths = [Path("/System/Library/Fonts/Supplemental") / font_name,
                      windows / ("arialbd.ttf" if run.font.bold else "arial.ttf"),
                      Path("/usr/share/fonts/truetype/msttcorefonts") / font_name]
        metric_font = next((p for p in font_paths if p.is_file() and spec["fontFamily"] == "Arial"), None)
        # Generous width is the fallback; it never reduces the current width.
        ems = ImageFont.truetype(str(metric_font),1000).getlength(text)/1000 if metric_font else len(text)
        tracking = (spec.get("letterSpacing") or 0)*scale
        if tracking:
            run._r.get_or_add_rPr().set("spc", str(round(tracking/127)))
        width = max(shape.width,round((ems+.35)*size + tracking*max(0,len(text)-1)))
        extra = width-shape.width
        if extra:
            anchor = spec.get("textAnchor", "start")
            # Keep SVG's original text anchor for unrotated scientific labels.
            if abs(shape.rotation) > .01:
                raise ValueError("Rotated vector text needs a reviewed anchor-aware layout")
            if anchor == "middle":shape.left -= round(extra/2)
            elif anchor == "end":shape.left -= extra
            shape.width=Emu(width)
            adjusted.append({"text":text,"extra_width_emu":extra,"font_metrics":str(metric_font) if metric_font else "conservative"})
        shape.text_frame.word_wrap=False
    prs.save(file)
    return adjusted


def convert_svg(svg_path, output_root, *, progress=False):
    """Export a provider's actual vector output, never a traced substitute.

    Unsupported SVG constructs fail in the pinned geometry engine. Keep the
    original and report so a rejected vector cannot masquerade as full fidelity.
    """
    started = time.monotonic()
    svg_path = Path(svg_path).resolve(strict=True)
    payload = svg_path.read_bytes()
    if len(payload) > 24 * 1024 * 1024 or b"<!DOCTYPE" in payload.upper() or b"<!ENTITY" in payload.upper():
        raise ValueError("Oversized or unsafe vector XML")
    root = ET.fromstring(payload)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("Vector input must have an SVG root")
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag in {"script", "foreignObject", "image", "iframe", "audio", "video"}:
            raise ValueError(f"Vector input contains forbidden {tag}")
        for name, value in node.attrib.items():
            if name.rsplit("}", 1)[-1].lower().startswith("on") or name.rsplit("}", 1)[-1] == "href":
                raise ValueError("Vector input contains an event handler or resource reference")
    original_hash = sha(svg_path)
    output_root = Path(output_root).resolve()
    output_root.mkdir(parents=True, exist_ok=True)
    job = output_root / ("vector-" + uuid.uuid4().hex[:12])
    job.mkdir()
    source = owned(job, "source.svg")
    source.write_bytes(payload)
    report_file = owned(job, "report.json")
    report = {"schema": "bioseeki-vector-figure/1", "state": "running", "job": str(job),
              "source": str(svg_path), "source_sha256": original_hash, "network_calls": 0,
              "upstream_commit": engine_integrity(), "stages": []}
    write_json(report_file, report)
    snapshot = {"kind":"svg", "regions":[]}
    def publish(stage):
        if progress:
            snapshot["stage"] = stage
            write_json(output_root / "progress.json", snapshot)
    publish("svg-merge-and-validation")
    try:
        if not root.get("viewBox"):
            # A valid uploaded SVG may specify only pixel dimensions. Preserve
            # its coordinate system while supplying the export engine's viewBox.
            width = float((root.get("width") or "").removesuffix("px"))
            height = float((root.get("height") or "").removesuffix("px"))
            if not all(math.isfinite(v) and v > 0 for v in (width, height)):
                raise ValueError("SVG needs a positive viewBox or pixel dimensions")
            root.set("viewBox", f"0 0 {width:g} {height:g}")
        objects = 0
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] in {"path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text"}:
                objects += 1
                node.set("id", f"vector-{objects:06d}")
        if not 1 <= objects <= MAX_OBJECTS:
            raise ValueError(f"Vector object count must be within 1–{MAX_OBJECTS}")
        master = owned(job, "figure.svg")
        ET.ElementTree(root).write(master, encoding="utf-8", xml_declaration=True)
        run_engine("validate_vector_svg.py", "--svg", master, "--strict-ids", "--report", owned(job, "svg-audit.json"))
        report["stages"].append("svg-validation")
        publish("geometry-cache")
        cache = owned(job, "geometry-cache")
        run_engine("prepare_geometry_cache.py", "--input", master, "--output-dir", cache, "--job-id", job.name)
        report["stages"].append("geometry-cache")
        publish("native-pptx-export")
        pptx = owned(job, "figure.pptx")
        run_engine("run_cell_ppt_ooxml.py", "--geometry-cache", cache / "geometry-cache.json", "--output-pptx", pptx)
        text_adjustments = fit_vector_textboxes(pptx,cache / "geometry-cache.json")
        editing_geometry().group_tonal_layers(pptx, master, cache / "geometry-cache.json")
        if progress:
            from pptx import Presentation
            prs = Presentation(pptx)
            # The bounds are the editable boxes written to the exported slide.
            # Normalize both axes equally to keep the canvas aspect ratio.
            width = 1000
            scale = width / prs.slide_width
            height = prs.slide_height * scale
            snapshot["canvas"] = [width, height]
            texts = [s for s in prs.slides[0].shapes if s.has_text_frame and s.text.strip()]
            snapshot["editable"] = len(texts)
            for index, shape in enumerate(texts[:100]):
                if shape.rotation:
                    continue
                box = [max(0, shape.left*scale), max(0, shape.top*scale),
                       min(width,(shape.left+shape.width)*scale), min(height,(shape.top+shape.height)*scale)]
                if box[2]>box[0] and box[3]>box[1]:
                    snapshot["regions"].append({"id":f"text-{index}", "text":shape.text[:160],
                                                "box":box, "editable":True})

        snapshot["elements"] = editing_geometry().finish_pptx(
            pptx, master, cache / "geometry-cache.json", canvas=snapshot.get("canvas"))
        inspection = inspect_pptx(pptx)
        if sha(svg_path) != original_hash:
            raise ValueError("Vector source changed during export")
        report.update(state="needs_visual_review", pptx=str(pptx), pptx_sha256=sha(pptx),
                      svg=str(master), vector_objects=objects, inspection=inspection,
                      text_layout_adjustments=text_adjustments,
                      source_unchanged=True, elapsed_seconds=round(time.monotonic()-started, 3),
                      notes=["原生 SVG 直接导出为 Office 路径和文字，未经过位图描摹。",
                             "路径可改色和形状；不自动等同于语义化细胞组件或带端口连接器。",
                             "生成图的科学关系、标签和实际 PPTX 显示仍须核对。"])
        write_json(report_file, report)
        publish("completed")
        return report
    except Exception as exc:
        report.update(state="failed", error=str(exc)[:1500], elapsed_seconds=round(time.monotonic()-started, 3))
        write_json(report_file, report)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Read-only local dependency and OCR availability; no network or installation")
    run = sub.add_parser("convert", help="Convert a mechanism/flow diagram locally, producing a reviewable native PPTX")
    run.add_argument("image", type=Path)
    run.add_argument("--out-root", type=Path, required=True)
    run.add_argument("--text-mode", choices=["auto", "editable", "outlines"], default="auto")
    run.add_argument("--labels", type=Path, help="Optional source-bound local OCR result; never accept unrelated coordinates")
    run.add_argument("--native-objects", type=Path, help="Optional source-bound measured native paths and verified background")
    run.add_argument("--trace-profile", choices=["auto", "source", "illustration"], default="auto",
                     help="illustration explicitly reduces generated-diagram colors/noise; never for experimental image evidence")
    run.add_argument("--progress", action="store_true", help="Publish progress.json in a dedicated, single-run output root")
    vector = sub.add_parser("svg", help="Export an actual SVG as native PPTX without raster tracing or an image API call")
    vector.add_argument("source", type=Path)
    vector.add_argument("--out-root", type=Path, required=True)
    vector.add_argument("--progress", action="store_true", help="Write local export stages to a dedicated output root")
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            result = {"dependencies": dependencies(), "ocr": ocr_runtime(), "network_calls": 0,
                      "upstream_commit": engine_integrity()}
        elif args.command == "svg":
            result = convert_svg(args.source, args.out_root, progress=args.progress)
        else:
            result = convert(args.image, args.out_root, text_mode=args.text_mode, labels_file=args.labels,
                             native_objects=args.native_objects, trace_profile=args.trace_profile, progress=args.progress)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:1500]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
