"""Run before writing any client configuration. No network requests or model downloads."""
import importlib
from pathlib import Path
import sys
from . import __version__, ocr_image, local_figure
from .bridge import WEB, bundle


def check():
    for package in ("uvicorn", "rapidocr", "mcp.server.mcpserver", "onnxruntime", "cv2", "pptx",
                    "fontTools", "defusedxml", "vtracer", "PIL"):
        importlib.import_module(package)
    if sys.platform == "win32":
        importlib.import_module("win32com.client")
    local_figure.engine_integrity()
    for name, expected in ((ocr_image.DET_NAME, ocr_image.DET_SHA256), (ocr_image.REC_NAME, ocr_image.REC_SHA256)):
        if ocr_image.digest(WEB.parent / "models" / name) != expected:
            raise RuntimeError("OCR model verification failed.")
    if not (WEB.parent / "dsh_panel/client.js").is_file() or "ui/initialize" not in bundle("codex"):
        raise RuntimeError("The panel is missing.")
    print("BioSeeki Draw", __version__, "OK: panel, local export, two verified PP-OCRv5 files")


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] != __version__:
        sys.exit("Unexpected runtime version.")
    check()
