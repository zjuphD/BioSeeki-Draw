"""Recover ordinary editing handles from isolated diagram shapes and labels."""
from functools import lru_cache
import json
import re
import xml.etree.ElementTree as ET


@lru_cache(maxsize=96)
def shape_mask(size, preset, radius):
    import numpy as np
    from PIL import Image, ImageDraw
    img = Image.new("1", size)
    draw = ImageDraw.Draw(img)
    bounds = (0, 0, size[0]-1, size[1]-1)
    if preset == "ellipse":
        draw.ellipse(bounds, fill=1)
    else:
        draw.rounded_rectangle(bounds, radius=radius, fill=1)
    return np.asarray(img)


def primitive(path):
    """Recognize only a simple closed silhouette with high area and edge agreement."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.svgLib.path import parse_path
    if len(path) > 2500 or path.lower().count("m") != 1 or path.lower().count("z") != 1:
        return None
    pen = RecordingPen()
    parse_path(path, pen)
    controls = np.asarray([pt for _,pts in pen.value for pt in pts])
    if not len(controls) or np.ptp(controls,axis=0).min() < 12:
        return None
    steps = np.arange(1,9)[:,None]/8
    u = 1-steps
    weights = np.hstack((u**3, 3*u*u*steps, 3*u*steps*steps, steps**3))
    outline = []
    for op, points in pen.value:
        if op in ("moveTo", "lineTo"):
            outline.append(points[0])
        elif op == "curveTo":
            outline.extend(weights @ np.asarray((outline[-1], *points)))
        elif op != "closePath":
            return None
    if len(outline) < 4:
        return None
    xy = np.asarray(outline)
    lo, hi = xy.min(axis=0), xy.max(axis=0)
    width, height = hi-lo
    if min(width,height) < 12 or max(width,height) / min(width,height) > 16:
        return None
    scale = min(2, 124 / max(width,height))
    size = (round(width*scale)+1, round(height*scale)+1)
    img = Image.new("1", size)
    ImageDraw.Draw(img).polygon([tuple(p) for p in np.rint((xy-lo)*scale).astype(int)], fill=1)
    silhouette = np.asarray(img)
    # Reject thin outlines, diagonal bands and deeply concave objects early.
    if silhouette.mean() < .74:
        return None
    short = min(size)-1
    corners = min(np.count_nonzero(~silhouette[0]), np.count_nonzero(~silhouette[-1]))
    radii = {round(short*f) for f in (.08,.15,.25,.35,.45)}
    radii.add(round(corners/2))
    options = [("rect",0), ("ellipse",0)] + [("roundRect",r) for r in sorted(radii) if 1 < r <= short/2]
    best = None
    for preset, rad in options:
        model = shape_mask(size, preset, rad)
        iou = (model & silhouette).sum() / (model | silhouette).sum()
        if iou < .975 or (best and iou <= best[0]):
            continue
        # Area alone would smooth away a small notch in a large rectangle.
        def expanded(bits):
            return np.asarray(Image.fromarray(bits.astype("uint8")).filter(ImageFilter.MaxFilter(3))) != 0
        if (model & ~expanded(silhouette)).any() or (silhouette & ~expanded(model)).any():
            continue
        best = (iou,preset,rad)
    if not best:
        return None
    _, preset, radius = best
    x,y = lo
    if preset == "ellipse":
        return "ellipse", dict(cx=x+width/2, cy=y+height/2, rx=width/2, ry=height/2)
    attrs = dict(x=x, y=y, width=width, height=height)
    if radius:
        attrs["rx"] = radius/scale
    return "rect", attrs


def restore_trace_shapes(root):
    for node in root:  # OCR outline groups and compound contours retain their exact paths.
        if node.tag.rsplit("}",1)[-1] != "path" or node.get("stroke", "none") != "none":
            continue
        result = primitive(node.get("d", ""))
        if result:
            tag, attrs = result
            node.tag = "{http://www.w3.org/2000/svg}" + tag
            del node.attrib["d"]
            node.attrib.update({key: f"{value:.5f}" for key,value in attrs.items()})


def group_tonal_layers(file, svg_file, cache_file, canvas=None):
    """Keep each contiguous stack of measured SVG colour layers movable as one Office object."""
    from pptx import Presentation
    ns = "{http://www.w3.org/2000/svg}"
    groups = [g for g in ET.parse(svg_file).iter(ns+"g")
              if re.fullmatch(r"tonal-object-[0-9]+", g.get("id","")) and len(g) >= 2
              and all(n.tag == ns+"path" and n.get("id") for n in g)]
    if not groups:
        return []
    atoms = json.loads(cache_file.read_text(encoding="utf-8"))["atoms"]
    paint = {a["sourceId"]:[a["objectName"]+f"_PAINT_{k:03d}" for k in range(len(a["paintParts"]))]
             for a in atoms if a["kind"] == "path"}
    prs = Presentation(file)
    slide = prs.slides[0]
    items = list(slide.shapes)
    indices = {shape.name:i for i,shape in enumerate(items)}
    positions = []
    changed = False
    for svg_group in groups:
        if any(n.get("id") not in paint for n in svg_group):
            continue
        sequence = [indices.get(name,-1) for n in svg_group for name in paint[n.get("id")]]
        if not sequence or sequence[0] < 0 or sequence != list(range(sequence[0],sequence[0]+len(sequence))):
            continue  # Never change the stacking order of interleaved content.
        children = [items[i] for i in sequence]
        group = slide.shapes.add_group_shape()
        group.name = svg_group.get("id")
        children[0]._element.addprevious(group._element)
        for child in children:
            group._element.append(child._element)
        group._element.recalculate_extents()
        changed = True
        if canvas:
            factor = canvas[0]/prs.slide_width
            positions.append({"id":f"shape-{group.shape_id}", "kind":"group", "text":"",
                              "box":[v*factor for v in (group.left,group.top,group.left+group.width,group.top+group.height)]})
    if changed:
        prs.save(file)
    return positions


def finish_pptx(file, svg_file, cache_file, labels=(), canvas=None):
    """Upgrade axis-aligned primitives in place, keeping their paint order and source fills."""
    from pptx import Presentation
    from pptx.oxml.xmlchemy import OxmlElement
    from pptx.oxml.ns import qn
    svg = ET.parse(svg_file).getroot()
    presets = {}
    def collect(node):
        transform = node.get("transform", "").strip()
        if transform and not re.fullmatch(r"translate\([\-+\d., eE]+\)", transform):
            return
        tag = node.tag.rsplit("}",1)[-1]
        if tag in {"svg","g"}:
            for child in node:
                collect(child)
        elif tag in {"rect","circle","ellipse"} and node.get("id"):
            preset = "rect" if tag == "rect" else "ellipse"
            adjustment = 0
            if tag == "rect":
                try:
                    w,h = float(node.get("width")),float(node.get("height"))
                    rx = float(node.get("rx",node.get("ry",0)))
                    ry = float(node.get("ry",rx))
                except (ValueError,TypeError):
                    return
                if abs(rx-ry) > .01 or min(w,h) <= 0:
                    return
                if rx > 0:
                    preset,adjustment = "roundRect",round(100000*min(.5,rx/min(w,h)))
            presets[node.get("id")] = (preset,adjustment)
    collect(svg)
    if not presets:
        return []
    cache = json.loads(cache_file.read_text(encoding="utf-8"))
    names = {atom["objectName"]+"_PAINT_000":presets[atom["sourceId"]]
             for atom in cache["atoms"] if atom["sourceId"] in presets and len(atom.get("paintParts",[])) == 1}
    prs = Presentation(file)
    slide = prs.slides[0]
    items = list(slide.shapes)
    containers = []
    elements = []
    def record(shape, kind, text=""):
        if not canvas or len(elements) >= 100:
            return
        width,height=canvas
        scale=width/prs.slide_width
        box=[max(0,shape.left*scale),max(0,shape.top*scale),
             min(width,(shape.left+shape.width)*scale),min(height,(shape.top+shape.height)*scale)]
        if box[2]>box[0] and box[3]>box[1]:
            elements.append({"id":f"shape-{shape.shape_id}", "kind":kind, "text":text[:160], "box":box})
    for i,shape in enumerate(items):
        if shape.name not in names:
            continue
        preset,adj = names[shape.name]
        props = shape._element.spPr
        old = props.find(qn("a:custGeom"))
        if old is None:
            continue
        geom = OxmlElement("a:prstGeom")
        geom.set("prst", preset)
        av = OxmlElement("a:avLst")
        geom.append(av)
        if adj:
            guide = OxmlElement("a:gd")
            guide.set("name","adj")
            guide.set("fmla",f"val {adj}")
            av.append(guide)
        props.replace(old,geom)
        record(shape,preset)
        if shape.width*shape.height < .18*prs.slide_width*prs.slide_height:
            containers.append((i,preset,adj))
    boxes = [(s.left,s.top,s.left+s.width,s.top+s.height) for s in items]
    text_indices = {i for i,s in enumerate(items) if s.has_text_frame and s.text.strip()}
    # Office keeps invisible padding around a text box. Use the measured source
    # ink plus a font-bearing allowance when deciding whether a label belongs to a node.
    source_labels = {label["id"]:label for label in labels}
    ink_by_name = {a["objectName"]:source_labels[a["sourceId"]] for a in cache["atoms"]
                   if a["kind"]=="text" and a["sourceId"] in source_labels}
    factor=prs.slide_width/cache["view_box"][2]
    footprints=boxes.copy()
    for i in text_indices:
        label=ink_by_name.get(items[i].name)
        if label:
            pad=max(2,label["typography"]["font_size"]*.12)
            x0,y0,x1,y1=label["ink_box"]
            footprints[i]=tuple(round(v*factor) for v in (x0-pad,y0-pad,x1+pad,y1+pad))

    consumed = set()
    for i,preset,adj in reversed(containers):
        if i in consumed:
            continue
        l,t,r,b = boxes[i]
        width,height = r-l,b-t
        def inside(x,y):
            if not (l <= x <= r and t <= y <= b):
                return False
            if preset == "ellipse":
                return ((2*x-l-r)/width)**2 + ((2*y-t-b)/height)**2 <= 1
            radius = adj*min(width,height)/100000
            dx = max(l+radius-x, x-r+radius, 0)
            dy = max(t+radius-y, y-b+radius, 0)
            return dx*dx+dy*dy <= radius*radius
        if not any(j>i and all(inside(x,y) for x in (footprints[j][0],footprints[j][2])
                                     for y in (footprints[j][1],footprints[j][3])) for j in text_indices):
            continue
        children = []
        barriers = []
        for j in range(i+1,len(items)):
            x0,y0,x1,y1 = footprints[j]
            if x1 <= l or x0 >= r or y1 <= t or y0 >= b:
                continue
            if j in consumed or not all(inside(x,y) for x in (x0,x1) for y in (y0,y1)):
                barriers.append(boxes[j])
                continue
            # Moving a child up to the parent must not cross an intervening
            # overlapping shape. Use the full Office bounds for this check.
            a,b0,c,d = boxes[j]
            if any(c>u and a<v and d>t0 and b0<b1 for u,t0,v,b1 in barriers):
                children=[]
                break
            children.append(j)
            if len(children) > 16:
                break
        if len(children) > 16 or not text_indices.intersection(children):
            continue
        group = slide.shapes.add_group_shape()
        group.name = next(items[j].text[:80] for j in children if j in text_indices)
        items[i]._element.addprevious(group._element)
        for j in [i,*children]:
            group._element.append(items[j]._element)
            consumed.add(j)
        group._element.recalculate_extents()
        record(group,"group",group.name)
    prs.save(file)
    return elements
