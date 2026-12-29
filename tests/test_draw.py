from pathlib import Path
import base64
import json
import os
import subprocess
import sys
import tomllib

import pytest
from pptx import Presentation

from bioseeki_draw import APP_TOOLS, bridge, files, language, local_figure, ocr_image, pair


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return files.Files(tmp_path / "project", tmp_path / "data")


EXAMPLE = (bridge.WEB / "example.svg").read_bytes()
PNG = (Path(__file__).parent / "data/labels.png").read_bytes()


def test_real_ocr(workspace):
    # The OCR subprocess rejects outbound network calls before importing RapidOCR.
    assert local_figure.ocr_runtime()["available"]
    job = workspace.ingest(PNG, "原图.png")
    assert job["ocr"]
    raw = workspace.read(job["key"], "original")
    assert base64.b64decode(raw["data"]) == PNG
    output = Path(workspace.export(job["key"], "pptx")["path"])
    report = local_figure.inspect_pptx(output)
    assert report["raster_images"] == 0
    assert "Sample B" in report["text"]
    # Windows runners may lack an installed CJK font. Never replace doubtful letters.
    if sys.platform == "darwin" and Path("/System/Library/Fonts/Hiragino Sans GB.ttc").exists():
        assert "研究样本" in report["text"]
    assert job["texts"] == report["editable_text_runs"]


def test_weight_integrity(tmp_path):
    for name, digest in [(ocr_image.DET_NAME, ocr_image.DET_SHA256), (ocr_image.REC_NAME, ocr_image.REC_SHA256)]:
        assert ocr_image.digest(bridge.WEB.parent/"models"/name) == digest
    with pytest.raises(RuntimeError, match="OCR_MODEL_IDENTITY"):
        ocr_image.recognize(tmp_path/"figure.png", tmp_path)


def test_preserve_ambiguous_characters():
    for other in ("样本Ａ", "样本B", "样本a"):
        _, status = local_figure.crop_transcription(
            {"text":"样本A","score":.99,"crop_reads":[{"text":other,"score":.98}]})
        assert status == "disputed"


def test_outline(workspace):
    job = workspace.ingest(PNG, "copy.png", "outlines")
    assert not job["ocr"] and job["texts"] == 0 and job["paths"] > 0


def test_round_trip(workspace):
    orig = workspace.project / "图稿.svg"
    orig.write_bytes(EXAMPLE)
    a = workspace.import_file(orig.name)
    ref = workspace.pin(a["key"])["reference"]["referenceId"]
    updated = EXAMPLE.replace(b"Initial", "起始".encode())
    b = workspace.ingest(updated, orig.name)
    file = Path(workspace.export(b["key"], "pptx")["path"])
    text = [x.text for x in Presentation(file).slides[0].shapes if x.has_text_frame]
    assert "起始" in text and "Initial" not in text
    assert "Initial" in workspace.reference(ref)["labels"]
    assert orig.read_bytes() == EXAMPLE
    assert file != Path(workspace.export(b["key"], "pptx")["path"])
    assert len(workspace.state()["items"]) == 2
    with pytest.raises(ValueError):
        workspace.reference("latest")


def test_chunking(workspace):
    packed = base64.b64encode(EXAMPLE).decode()
    data = workspace.upload(packed, 0)
    key = data["upload_id"]
    with pytest.raises(ValueError):
        workspace.upload(packed, 0, key)
    doc = workspace.consume(key, "plot.svg", data["offset"])
    assert doc["texts"] == 6
    assert not list(workspace.uploads.glob("*.part"))
    with pytest.raises(ValueError):
        workspace.export(doc["key"], "../../outside")


@pytest.mark.parametrize("payload", [
    '<svg><script/></svg>', '<svg onload="x"/>', '<svg><image href="x"/></svg>',
    '<svg><foreignObject/></svg>', '<!DOCTYPE svg><svg/>', '<svg><rect fill="url(x)"/></svg>',
    '<svg><style/></svg>', '<svg><animate/></svg>', '<svg viewBox="0 0 inf 1"/>',
    '<svg><g style="fill:uRl(abc)"/></svg>'
])
def test_reject_unsupported(payload):
    with pytest.raises(ValueError):
        files.safe_svg(payload.replace("<svg>",'<svg viewBox="0 0 10 10">').encode())


def test_paths(workspace):
    p = workspace.project.parent / "outside.svg"
    p.write_bytes(EXAMPLE)
    for invalid in ("../outside.svg", str(p)):
        with pytest.raises(ValueError):
            workspace.import_file(invalid)
    with pytest.raises(ValueError):
        workspace.read("../private")
    assert bridge.dispatch(workspace,"draw_open", {})["isError"]


def test_localization(workspace):
    assert language.language_settings()["preference"] == "system"
    for pref in ("en","zh","system"):
        language.language_settings(pref)
        assert f'name="bioseeki_draw-language" content="{pref}"' in bridge.bundle("codex")
        assert language.language_settings()["preference"] == pref
    with pytest.raises(ValueError):
        language.language_settings("auto")


@pytest.mark.parametrize("panel", ["codex","workbuddy","deepseek"])
def test_bundle(workspace, panel):
    html = bridge.bundle(panel)
    assert "ui/initialize" in html and 'content="'+panel+'"' in html
    assert "api.bioseeki.com" not in html and "fetch(" not in html
    assert "Particle diffusion" in html and "/*app.js*/" not in html
    assert 'Content-Security-Policy' in html


def test_harness_pipe(workspace):
    queries = [{"id":i,"name":name} for i,name in enumerate(["app_state","app_demo","draw_reference","app_bundle"])]
    data = subprocess.check_output([sys.executable,"-I","-m","bioseeki_draw.panel","--root",str(workspace.project),
              "--data-dir",str(workspace.base)], input="".join(json.dumps(q)+"\n" for q in queries).encode())
    state,demo,blocked,html = [json.loads(line)["result"] for line in data.splitlines()]
    assert not state["structuredContent"]["items"] and demo["structuredContent"]["paths"]
    assert blocked["isError"] and "BioSeeki Draw" in html["html"]


def test_compatibility(workspace):
    other = '[mcp_servers.genecode]\ncommand = "keep"\n'
    cfg = pair._codex(other, "python", ["--codex-app"])
    parsed = tomllib.loads(cfg)["mcp_servers"]
    assert parsed["genecode"]["command"] == "keep"
    assert set(parsed["bioseeki_draw"]["enabled_tools"]) == {"draw_open", "draw_reference", *APP_TOOLS}
    dsh = pair._dsh("- insert:\n    - id: other\n      name: other\n", sys.executable, [], workspace.project, workspace.base, desktop=True)
    assert pair._dsh(dsh,sys.executable,[],workspace.project,workspace.base,desktop=True)==dsh
    assert dsh.count("id: other")==1
    wb = pair._workbuddy('{"mcpServers":{"genecode":{"type":"http"}}}',"python",[],port=19091,token="example")
    assert json.loads(wb)["mcpServers"]["genecode"]=={"type":"http"}


def test_json_reads_have_explicit_encoding(workspace, monkeypatch):
    """Guard against cp1252 / GBK falling back to the Windows user locale."""
    read = Path.read_text

    def checked(path, *args, **kwargs):
        if path.suffix == ".json":
            assert (args and args[0]) or kwargs.get("encoding"), path.name
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", checked)
    job = workspace.ingest(EXAMPLE.replace(b"Initial", "中英文标签".encode()), "测试.svg")
    assert job["texts"] == 6
    assert workspace.item(job["key"])["name"] == "测试.svg"
