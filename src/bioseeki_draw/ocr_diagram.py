"""Local second reads for crowded figure labels and small coloured badges."""
import time

import numpy as np
from PIL import Image, ImageOps


def _ink_bounds(rgb, points):
    import cv2
    corners = np.asarray(points, dtype=float)
    if corners.shape != (4,2) or not np.isfinite(corners).all():
        return None
    left, top = np.maximum(0, np.floor(corners.min(axis=0)).astype(int))
    right, bottom = np.minimum(rgb.shape[1::-1], np.ceil(corners.max(axis=0)).astype(int)+1)
    width, height = right-left, bottom-top
    slope = max(abs(corners[0,1]-corners[1,1]), abs(corners[2,1]-corners[3,1]))
    if width < 4 or height < 6 or width*height > 600_000 or slope > max(3,.09*width):
        return None
    x0, y0 = max(0,left-3), max(0,top-3)
    gray = cv2.cvtColor(rgb[y0:bottom+3, x0:right+3], cv2.COLOR_RGB2GRAY)
    pad = int(.17 * height)
    middle = gray[top-y0+pad:bottom-y0-pad, left-x0:right-x0]
    ink, ground = np.percentile(middle, (7,70))
    if ground-ink < 48:
        return None
    mask = (gray < ink + .45*(ground-ink)).astype("uint8")
    _, _, stats, centres = cv2.connectedComponentsWithStats(mask)
    pieces, accents = [], []
    for (x,y,w,h,area), (mx,my) in zip(stats[1:], centres[1:]):
        if x < 1 or y < 1 or x+w >= gray.shape[1] or y+h >= gray.shape[0] or area < 2 or h < 2:
            continue
        x, y = int(x+x0), int(y+y0)
        piece = (x, y, int(x+w), int(y+h))
        if left-2 <= x and x+w <= right+2 and top-3 <= y and y+h <= bottom+2:
            accents.append(piece)
            if (left < mx+x0 < right and top+.20*height < my+y0 < bottom-.18*height
                    and h <= height*1.03 and w <= max(width*.27, height*1.6)):
                pieces.append(piece)
    if not pieces:
        return None
    x, y = np.min(np.array(pieces)[:,:2], axis=0)
    r, b = np.max(np.array(pieces)[:,2:], axis=0)
    for ax,ay,ar,ab in accents:
        if x <= ax and ar <= r and ab-ay <= .34*(b-y) and y-.32*(b-y) <= ay and ab <= b:
            y = min(y, ay)  # Include detached dots and accents in the same text line.
    if slope > 5:
        # Sloping detector boxes are common for level text. Keep genuine rotation
        # when the measured baselines of several characters also rise or fall.
        base = [(a,by) for a,ay,_,by in pieces if by-ay >= .52*(b-y)]
        if len(base) < 4:
            return None
        pairs = [(by-ay)/(bx-ax) for ax,ay in base for bx,by in base if bx-ax > .3*(r-x)]
        if not pairs or abs(np.median(pairs)) > .025:
            return None
    return tuple(map(int,(x,y,r,b)))


def _box(rect):
    x,y,r,b = rect
    return [[x,y], [r-1,y], [r-1,b-1], [x,b-1]]


def _split_shared_bar(gray, regions):
    # Both OCR boxes sometimes include the same vertical separator. Preserve the
    # stroke as artwork and re-read the text on either side of the measured gaps.
    ordered = sorted(regions, key=lambda item: item["rect"][0])
    for i, left in enumerate(ordered):
        for right in ordered[i+1:]:
            a,t,b,u = left["rect"]
            c,y,d,z = right["rect"]
            if c >= b:
                break
            h = min(u-t,z-y)
            if not (a < c < b < d and min(u,z)-max(t,y) >= .7*h and b-c <= max(3,.17*h)):
                continue
            strip = gray[min(t,y):max(u,z), max(a,c-h):min(d,b+h)]
            origin = max(a,c-h)
            low, high = np.percentile(strip, (7,85))
            if high-low < 70:
                continue
            mask = strip < low + .45*(high-low)
            occupied = mask.any(axis=0)
            runs = np.flatnonzero(np.diff(np.r_[False,occupied,False])).reshape(-1,2)
            shared = [(start,end) for start,end in runs if origin+start >= c-1 and origin+end <= b+1
                      and end-start <= max(3,.17*h) and mask[:, start:end].any(axis=1).sum() >= .65*h]
            if len(shared) != 1:
                continue
            start,end = shared[0]
            previous = np.flatnonzero(occupied[:start])
            following = np.flatnonzero(occupied[end:]) + end
            if not previous.size or not following.size or start-previous[-1] < 4 or following[0]-end < 3:
                continue
            left["rect"] = (a,t,int(origin+previous[-1]+1),u)
            right["rect"] = (int(origin+following[0]),y,d,z)
            left["separator"], right["separator"] = "right", "left"


def _badges(rgb, originals):
    import cv2
    if rgb.shape[0]*rgb.shape[1] > 5_000_000:
        return []
    hue, saturation, value = cv2.split(cv2.cvtColor(rgb,cv2.COLOR_RGB2HSV))
    saturated = (saturation > 110) & (value > 100)
    if not saturated.any():
        return []
    found = []
    for start in range(0,180,15):
        mask = (saturated & (hue >= start) & (hue < start+15)).astype("uint8")
        outlines, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        for contour in outlines:
            x,y,w,h = cv2.boundingRect(contour)
            if not (12 <= min(w,h) and max(w,h) <= 70 and .77 < w/h < 1.28):
                continue
            area = cv2.contourArea(contour)
            if area < .55*w*h or 4*np.pi*area / max(1,cv2.arcLength(contour,True)**2) < .70:
                continue
            rect = _ink_bounds(rgb, _box((x,y,x+w,y+h)))
            if rect is None:
                continue
            a,b,r,d = rect
            if not (x+.12*w<a<r<x+.90*w and y+.12*h<b<d<y+.90*h and .22*h<d-b<.66*h):
                continue
            centre = ((a+r)//2,(b+d)//2)
            present = next((v for v in originals if v["rect"][0] <= centre[0] < v["rect"][2]
                            and v["rect"][1] <= centre[1] < v["rect"][3]),None)
            if present is not None:
                if present["rect"] == rect:
                    present["badge"] = True
                continue
            if any(v["rect"] == rect for v in found):
                continue
            found.append({"rect":rect, "badge":True})
            if len(found) >= 48:
                return found
    return found


def _views(gray, rect):
    x,y,r,b = rect
    crop = gray.crop((x-1,y-1,r+1,b+1))
    pixels = np.asarray(crop, dtype=float)
    paper = np.median(np.concatenate((pixels[0],pixels[-1],pixels[:,0],pixels[:,-1])))
    ink = np.percentile(pixels,10)
    mono = Image.fromarray(np.rint(255*(1-np.clip((paper-pixels)/max(50,paper-ink),0,1))).astype("uint8"))
    for view, height, margin in ((crop,46,7),(mono,36,3)):
        size = (max(4,min(2000,round(view.width*height/view.height))), height)
        padded = ImageOps.expand(view.resize(size,Image.Resampling.LANCZOS), (margin,4), fill=255)
        yield np.asarray(padded.convert("RGB"))


def add_ink_observations(engine, image, lines):
    try:
        import cv2
        from rapidocr.ch_ppocr_rec.typings import TextRecInput
    except ImportError:
        return
    recognizer = getattr(engine, "text_rec", None)
    if recognizer is None:
        return
    rgb = np.asarray(image)
    gray = image.convert("L")
    regions = []
    for line in lines[:200]:
        rect = _ink_bounds(rgb, line["box"])
        if rect is not None:
            regions.append({"rect":rect, "line":line})
    _split_shared_bar(np.asarray(gray), regions)
    regions.extend(_badges(rgb, regions))
    deadline = time.monotonic() + 20
    for start in range(0,len(regions),12):
        if time.monotonic() >= deadline:
            break
        batch = regions[start:start+12]
        crops = [view for region in batch for view in _views(gray,region["rect"])]
        try:
            output = recognizer(TextRecInput(img=crops))
        except (RuntimeError,ValueError):
            continue
        if output.txts is None or output.scores is None or len(output.txts)!=len(crops) or len(output.scores)!=len(crops):
            continue
        for i, region in enumerate(batch):
            reads = [{"text":txt, "score":float(score)} for txt,score in
                     zip(output.txts[2*i:2*i+2],output.scores[2*i:2*i+2]) if isinstance(txt,str) and txt.strip()
                     and np.isfinite(score) and .90 <= score <= 1]
            if len(reads)!=2 or reads[0]["text"].replace(" ","") != reads[1]["text"].replace(" ",""):
                continue
            reading = reads[0]["text"]
            score = min(item["score"] for item in reads)
            box = _box(region["rect"])
            line = region.get("line")
            if line is None:
                # Unlabelled dots and simple geometric marks can resemble a glyph.
                if score < .96 or not (reading.isalnum() and len(reading)<=2) or (len(reading)==1 and reading in "Oo0Il1Xx"):
                    continue
                lines.append({"text":reading, "score":score, "box":box, "crop_reads":reads,
                              "ink_badge":True, "detection":"isolated-badge"})
                continue
            original = line["text"].replace(" ","")
            literal = reading.replace(" ","")
            separator = region.get("separator")
            def same(value):
                compact = value.replace(" ","")
                if compact == literal:
                    return True
                excess = len(compact)-len(literal)
                if 1 <= excess <= 3 and separator == "left" and compact.endswith(literal):
                    return all(ch in "|Il" for ch in compact[:excess])
                if 1 <= excess <= 3 and separator == "right" and compact.startswith(literal):
                    return all(ch in "|Il" for ch in compact[-excess:])
                return False
            if not same(original) or not all(same(prev["text"]) for prev in line.get("crop_reads",[])
                                             if prev.get("score",0)>=.82):
                continue
            line["ink_read"] = {"text":reading if separator else line["text"], "score":score,
                                "box":box, "crop_reads":reads, "ink_badge":bool(region.get("badge"))}
