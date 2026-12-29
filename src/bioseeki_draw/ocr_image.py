#!/usr/bin/env python3
"""Image-label adapter for BioSeeki's existing, explicitly pinned PP-OCRv5 engine.

No downloads, remote OCR or dictionary-based correction. Coordinates stay in
original image pixels. Confidence is evidence for review, never proof of spelling.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

DET_NAME = "ch_PP-OCRv5_det_mobile.onnx"
REC_NAME = "ch_PP-OCRv5_rec_mobile.onnx"
DET_SHA256 = "4d97c44a20d30a81aad087d6a396b08f786c4635742afc391f6621f5c6ae78ae"
REC_SHA256 = "5825fc7ebf84ae7a412be049820b4d86d77620f204a041697b0494669b1742c5"


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class SingleFlight:
    """Use the same OCR lock as PDF indexing; support both desktop platforms."""
    def __init__(self, path, timeout=120):
        self.path, self.timeout, self.handle = Path(path), timeout, None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open("a+b")
        if os.name == "nt" and self.path.stat().st_size == 0:
            self.handle.write(b"0")
            self.handle.flush()
        until = time.monotonic() + self.timeout
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    self.handle.seek(0)
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= until:
                    self.handle.close()
                    raise RuntimeError("OCR_BUSY: 等待本地 OCR 超时，请稍后重试")
                time.sleep(.2)

    def __exit__(self, *_):
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_UN)
        finally:
            self.handle.close()


def reread_labels(engine, image, lines):
    """Read the detected regions again at two contrasts/scales with the loaded recognizer."""
    import numpy as np
    from PIL import Image, ImageOps
    try:
        from rapidocr.ch_ppocr_rec.typings import TextRecInput
    except ImportError:
        return
    recognizer = getattr(engine, "text_rec", None)
    if recognizer is None:
        return

    gray = image.convert("L")
    deadline = time.monotonic() + 30
    for start in range(0, len(lines), 12):
        if time.monotonic() >= deadline:
            break  # Leave the full-page readings available for dense figures.
        crops, owners = [], []
        for line in lines[start:start + 12]:
            points = np.asarray(line["box"])
            left, top = np.maximum(0, np.floor(points.min(axis=0)).astype(int))
            right, bottom = np.minimum(gray.size, np.ceil(points.max(axis=0)).astype(int) + 1)
            w, h = right - left, bottom - top
            if min(w, h) < 3 or w*h > 600_000 or w > 40*h or h > w*2:
                continue
            values = np.asarray(gray.crop((left, top, right, bottom)), dtype=float)
            border = np.concatenate((values[0], values[-1], values[:, 0], values[:, -1]))
            contrast = values - np.median(border)
            dark, light = np.percentile(contrast, (2, 98))
            peak = dark if abs(dark) > abs(light) else light
            if abs(peak) < 30:
                continue
            opacity = np.clip(contrast / peak, 0, 1)
            y, x = np.where(opacity > .38)
            if not x.size:
                continue
            mono = Image.fromarray(np.rint(255*(1-opacity)).astype("uint8"))
            tight = mono.crop((x.min(), y.min(), x.max()+1, y.max()+1))
            size = (max(1, min(1600, round(40*tight.width/tight.height))), 40)
            padded = ImageOps.expand(tight.resize(size, Image.Resampling.LANCZOS), (3, 4), fill=255)
            for view in (mono, padded):
                crops.append(np.asarray(view.convert("RGB")))
                owners.append(line)
        if not crops:
            continue
        try:
            result = recognizer(TextRecInput(img=crops))
        except (RuntimeError, ValueError):
            continue  # The full-page reading is still usable under the stricter single-read rules.
        texts, scores = getattr(result, "txts", None), getattr(result, "scores", None)
        if texts is None or scores is None or len(texts) != len(owners) or len(scores) != len(owners):
            continue
        for line, text, score in zip(owners, texts, scores):
            if isinstance(text, str) and text.strip() and np.isfinite(score):
                line.setdefault("crop_reads", []).append({"text": text, "score": float(score)})


def recognize(image_path, models_dir, threads=2, *, diagram=False):
    from PIL import Image, ImageOps
    models = Path(models_dir)
    identities = {}
    for name, wanted in [(DET_NAME, DET_SHA256), (REC_NAME, REC_SHA256)]:
        model = models / name
        if not model.is_file() or digest(model) != wanted:
            raise RuntimeError(f"OCR_MODEL_IDENTITY: 本地 OCR 权重缺失或身份不符：{name}")
        identities[name] = wanted
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import EngineType, ModelType, OCRVersion
    params = {
        "Global.text_score": .5, "Global.use_det": True, "Global.use_rec": True,
        "Global.use_cls": False, "Global.max_side_len": 2000, "Global.log_level": "error",
        "EngineConfig.onnxruntime.intra_op_num_threads": max(1, min(4, threads)),
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    }
    for prefix, name in [("Det", DET_NAME), ("Rec", REC_NAME)]:
        params.update({f"{prefix}.engine_type": EngineType.ONNXRUNTIME,
                       f"{prefix}.model_path": str(models / name),
                       f"{prefix}.ocr_version": OCRVersion.PPOCRV5,
                       f"{prefix}.model_type": ModelType.MOBILE, f"{prefix}.lang_type": "ch"})
    with SingleFlight(Path.home() / ".local/share/bioseeki_draw/.ocr.lock"):
        with Image.open(image_path) as source:
            if source.width * source.height > 40_000_000:
                raise ValueError("Image exceeds the 40 MP OCR limit")
            image = ImageOps.exif_transpose(source).convert("RGB")
            width, height = image.size
            engine = RapidOCR(params=params)
            result = engine(image)
            lines = []
            if result is not None and getattr(result, "txts", None):
                for text, score, box in zip(result.txts, result.scores, result.boxes):
                    lines.append({"text": str(text), "score": float(score),
                                  "box": [[float(x), float(y)] for x, y in box]})
                reread_labels(engine, image, lines)
            if diagram:
                from ocr_diagram import add_ink_observations
                add_ink_observations(engine, image, lines)
    return {"schema": "bioseeki-image-labels/1", "engine": "PP-OCRv5 mobile",
            "model_sha256": identities, "source_sha256": digest(image_path),
            "canvas": {"width": width, "height": height}, "lines": lines,
            "review_status": "unreviewed", "network_calls": 0}


def block_network(event, args):
    # Installed only in the dedicated OCR process. Never download missing weights.
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise PermissionError("Offline OCR does not use the network")


def main():
    sys.addaudithook(block_network)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--models-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--diagram", action="store_true")
    args = parser.parse_args()
    try:
        result = recognize(args.image, args.models_dir, diagram=args.diagram)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        temp = args.out.with_suffix(args.out.suffix + ".tmp")
        temp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temp, args.out)
        print(json.dumps({"ok": True, "labels": len(result["lines"]), "network_calls": 0}))
        return 0
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__, "detail": str(exc)[:400]}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.exit(main())
