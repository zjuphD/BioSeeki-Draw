# Adapted for BioSeeki Draw from GeneCode 0.3.0 under Apache-2.0. See NOTICE.
"""Create the shareable install kit from a single locally built wheel."""
import hashlib
import io
from pathlib import Path
import sys
from zipfile import ZipFile, ZIP_DEFLATED


def build(wheel: Path) -> Path:
    if not wheel.match("bioseeki_draw-*-py3-none-any.whl"):
        raise ValueError("Pass the BioSeeki Draw wheel built from this checkout.")
    version = wheel.name.split("-")[1]
    root = Path(__file__).resolve().parents[1]
    prompt = (root / "INSTALL-PROMPT.txt").read_bytes()
    for doc in ("README.md", "docs/install.md"):
        if prompt.decode("utf-8") not in (root / doc).read_text(encoding="utf-8"):
            raise ValueError(f"Refresh the install prompt in {doc} from INSTALL-PROMPT.txt")
    files = {
        wheel.name: wheel.read_bytes(),
        "install.py": Path(__file__).with_name("install.py").read_bytes(),
        "INSTALL.md": (root / "docs/install.md").read_bytes(),
        "INSTALL-PROMPT.txt": prompt,
    }
    with ZipFile(io.BytesIO(files[wheel.name])) as pkg:
        for name in ("doctor.py", "language.py", "web/app.html", "web/app.js", "web/style.css", "web/replay.js", "models/ch_PP-OCRv5_det_mobile.onnx", "models/ch_PP-OCRv5_rec_mobile.onnx", "engine/LICENSE", "engine/NOTICE", "dsh_panel/client.js", "workbuddy_macos.py", "workbuddy_windows.py", "windows_startup.py"):
            if not pkg.read("bioseeki_draw/" + name):
                raise ValueError("Incomplete wheel")
    files["SHA256SUMS"] = "".join(f"{hashlib.sha256(b).hexdigest()}  {name}\n" for name, b in files.items()).encode()
    kit = wheel.parent / f"BioSeeki-Draw-{version}-install.zip"
    with ZipFile(kit, "w", compression=ZIP_DEFLATED) as z:
        for name, content in files.items():
            z.writestr(f"BioSeeki-Draw-{version}/{name}", content)
    prompt_path = kit.parent / "INSTALL-PROMPT.txt"
    prompt_path.write_bytes(prompt)
    manifest = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in (kit, prompt_path))
    (kit.parent / "SHA256SUMS").write_text(manifest, encoding="ascii", newline="\n")
    print(manifest, end="")
    return kit


if __name__ == "__main__":
    build(Path(sys.argv[1]))
