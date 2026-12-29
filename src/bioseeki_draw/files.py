"""Local-only figure workspace. A conversion produces a new, immutable snapshot."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
import xml.etree.ElementTree as ET

from defusedxml.ElementTree import fromstring
from . import local_figure as engine

LIMIT = 16 * 1024**2
CHUNK = 36 * 1024
EXT = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
SVG = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG)
TAGS = set("svg g title desc path rect circle line ellipse polygon polyline text tspan".split())
ATTRS = set(("x y x1 y1 x2 y2 width height d cx cy r rx ry points fill fill-rule fill-opacity "
             "stroke stroke-linecap stroke-linejoin stroke-width stroke-opacity stroke-miterlimit opacity "
             "transform text-anchor dominant-baseline font-family font-size font-style font-weight "
             "letter-spacing word-spacing textLength lengthAdjust version viewBox preserveAspectRatio "
             "id class style color vector-effect shape-rendering text-rendering dx dy").split())


def safe_svg(raw: bytes) -> bytes:
    """Pass only declarative geometry to the webview and Office engine."""
    if not 0 < len(raw) <= LIMIT:
        raise ValueError("size")
    try:
        root = fromstring(raw, forbid_dtd=True)
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise ValueError("svg") from exc
    if root.tag not in ("svg", "{" + SVG + "}svg"):
        raise ValueError("svg")
    todo = [(root, 0)]
    count = 0
    while todo:
        el, depth = todo.pop()
        count += 1
        tag = el.tag.removeprefix("{" + SVG + "}")
        if depth > 64 or count > 15000 or tag not in TAGS or (tag == "svg" and depth):
            raise ValueError("svg")
        el.tag = "{" + SVG + "}" + tag
        for key, value in list(el.attrib.items()):
            if key in {"{http://www.w3.org/XML/1998/namespace}space"} or re.fullmatch(r"data-[a-zA-Z0-9_-]+", key):
                continue
            if key not in ATTRS or re.search(r'url\s*\(|@|\\|/\*|javascript:|https?:|data:', value, re.I):
                raise ValueError("svg")
            if key == 'style':
                for part in value.split(';'):
                    if part.strip() and part.partition(':')[0].strip().lower() not in ATTRS:
                        raise ValueError("svg")
        todo.extend((child, depth+1) for child in el)
    try:
        if not root.get('viewBox'):
            root.set('viewBox', '0 0 ' + ' '.join(root.get(k, '').removesuffix('px') for k in ('width','height')))
        x, y, w, h = map(float, root.get("viewBox").replace(",", " ").split())
        if not all(math.isfinite(v) for v in (x, y, w, h)) or min(w, h) <= 0 or max(w, h) > 100000:
            raise ValueError
    except ValueError as exc:
        raise ValueError("svg") from exc
    root.set("viewBox", f"{x:g} {y:g} {w:g} {h:g}")
    root.set("width", str(w))
    root.set("height", str(h))
    return ET.tostring(root, encoding="utf-8")


def name_of(name):
    name = str(name).replace(chr(92), '/').split('/')[-1]
    name = re.sub(r'[<>:"/|?*\x00-\x1f\x7f]', '_', name).strip(' .')
    if len(name) > 96:
        name = name[:86] + Path(name).suffix[:10]
    if Path(name).suffix.lower() not in EXT:
        raise ValueError("format")
    return name


def valid(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("missing")
    return key


class Files:
    def __init__(self, project: Path, data: Path):
        self.project = project.expanduser().resolve()
        self.project.mkdir(mode=0o700, parents=True, exist_ok=True)
        scope = hashlib.sha256(os.fsencode(self.project)).hexdigest()[:16]
        self.base = data.expanduser().resolve() / "figures" / scope
        self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.uploads = self.base / "incoming"
        self.uploads.mkdir(mode=0o700, exist_ok=True)
        for part in self.uploads.glob("*.part"):
            try:
                if part.stat().st_mtime < time.time()-86400:
                    part.unlink()
            except OSError:
                pass

    def item(self, key):
        return json.loads((self.base / valid(key) / "record.json").read_text(encoding="utf8"))

    def state(self):
        recent = sorted((p for p in self.base.glob("[0-9a-f]*/record.json") if len(p.parent.name)==32), key=lambda p: p.stat().st_mtime_ns, reverse=True)
        return {"items": [self.item(p.parent.name) for p in recent[:32]], "event": self.poll(),
                "project": str(self.project)}

    def poll(self):
        try:
            return json.loads((self.base / "event.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}

    def opened(self, key):
        event = {"id": uuid.uuid4().hex, "key": key}
        engine.write_json(self.base / "event.json", event)
        return event

    def ingest(self, raw: bytes, name: str, mode="editable"):
        name = name_of(name)
        if not 0 < len(raw) <= LIMIT:
            raise ValueError("size")
        if mode not in {"editable", "outlines"}:
            raise ValueError("mode")
        suffix = Path(name).suffix.lower()
        key = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix="job-", dir=self.base) as temp:
            folder = Path(temp)
            source = folder / ("source" + suffix)
            if suffix == ".svg":
                source.write_bytes(safe_svg(raw))
                result = engine.convert_svg(source, folder)
            else:
                from PIL import Image
                from io import BytesIO
                with Image.open(BytesIO(raw), formats=("PNG", "JPEG", "WEBP")) as im:
                    if im.width * im.height > engine.MAX_PIXELS or getattr(im, "n_frames", 1) > 1:
                        raise ValueError("size")
                    im.verify()
                source.write_bytes(raw)
                result = engine.convert(source, folder, text_mode=mode)
            counts = result["inspection"]
            generated = safe_svg(Path(result["svg"]).read_bytes())
            (folder / "figure.svg").write_bytes(generated)
            shutil.move(result["pptx"], folder / "figure.pptx")
            if suffix == ".svg":
                source.unlink()
            else:
                source.rename(folder / "original")
            shutil.rmtree(result["job"])
            info = {"name": name, "key": key, "time": int(time.time()), "raster": suffix != ".svg",
                    "ocr": bool(result.get("ocr_json")), "retained": len(result.get("retained_labels", [])), "hash": hashlib.sha256(raw).hexdigest(),
                    "texts": counts["editable_text_runs"], "paths": counts["native_paths"] + counts["preset_shapes"],
                    "svgSize": len(generated)}
            engine.write_json(folder / "record.json", info)
            folder.rename(self.base / key)
        return info

    def import_file(self, name):
        if os.name == "nt" and (name.startswith(("\\", "//")) or ":" in name[2:]):
            raise ValueError("path")
        candidate = self.project / name
        if not candidate.is_relative_to(self.project) or ".." in candidate.parts:
            raise ValueError("path")
        p = candidate.resolve(strict=True)
        if not p.is_relative_to(self.project) or not p.is_file() or p.stat().st_size > LIMIT:
            raise ValueError("path")
        filename = name_of(p.name)
        return self.ingest(p.read_bytes(), filename)

    def upload(self, data, offset, upload_id=None):
        raw = base64.b64decode(data, validate=True)
        if not 0 < len(raw) <= CHUNK or not 0 <= offset <= LIMIT - len(raw):
            raise ValueError("size")
        key = valid(upload_id) if upload_id else uuid.uuid4().hex
        path = self.uploads / (key + ".part")
        with path.open("rb+" if upload_id else "xb") as out:
            if out.seek(0, 2) != offset:
                raise ValueError("offset")
            out.write(raw)
        return {"upload_id": key, "offset": offset + len(raw)}

    def consume(self, upload_id, name, size, mode="editable"):
        path = self.uploads / (valid(upload_id) + ".part")
        try:
            if path.stat().st_size != size:
                raise ValueError("size")
            if mode == "png":
                from PIL import Image
                with Image.open(path, formats=("PNG",)) as image:
                    if image.width * image.height > engine.MAX_PIXELS:
                        raise ValueError("size")
                    image.verify()
                dest = self.project / f"Draw-{Path(name_of(name)).stem}-{uuid.uuid4().hex[:8]}.png"
                with dest.open("xb") as output, path.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output)
                return {"path": str(dest)}
            return self.ingest(path.read_bytes(), name, mode)
        finally:
            path.unlink(missing_ok=True)

    def read(self, key, kind="svg", offset=0):
        files = {"original":"original", "svg":"figure.svg", "pptx":"figure.pptx"}
        file = self.base / valid(key) / files[kind]
        size = file.stat().st_size
        if not 0 <= offset < size:
            raise ValueError("offset")
        with file.open("rb") as stream:
            stream.seek(offset)
            return {"size": size, "data": base64.b64encode(stream.read(CHUNK)).decode("ascii")}

    def export(self, key, kind):
        info = self.item(key)
        if kind not in ("svg", "pptx"):
            raise ValueError("format")
        source = self.base / key / ("figure." + kind)
        stem = Path(info["name"]).stem
        # An explicit click saves a new file, never overwrites the original.
        dest = self.project / f"Draw-{stem}-{uuid.uuid4().hex[:8]}.{kind}"
        with dest.open("xb") as output, source.open("rb") as input_file:
            shutil.copyfileobj(input_file, output)
        return {"path": str(dest)}

    def pin(self, key):
        info = self.item(key)
        reference_id = "ref-" + uuid.uuid4().hex
        engine.write_json(self.base / (reference_id + ".json"), {"key": key})
        return {"reference": {"referenceId": reference_id, "label": info["name"]}}

    def reference(self, reference_id):
        if not re.fullmatch(r"ref-[a-f0-9]{32}", reference_id):
            raise ValueError("missing")
        key = json.loads((self.base / (reference_id + ".json")).read_text(encoding="utf8"))["key"]
        info = self.item(key)
        root = fromstring((self.base / key / "figure.svg").read_bytes())
        labels = ["".join(node.itertext())[:200] for node in root.iter("{" + SVG + "}text")]
        return {"name": info["name"], "hash": info["hash"], "labels": labels[:60],
                "textCount": len(labels), "truncated": len(labels)>60 or any(len("".join(node.itertext()))>200 for node in root.iter("{" + SVG + "}text")),
                "paths": info["paths"], "unverified": True}
