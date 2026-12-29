# Adapted for BioSeeki Draw from GeneCode 0.3.0 under Apache-2.0. See NOTICE.
"""Pair local BioSeeki Draw clients, preserving other services and settings."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import stat
import sys
import tempfile
import tomllib
from pathlib import Path

from . import APP_TOOLS

BEGIN, END = "# BioSeeki Draw managed begin", "# BioSeeki Draw managed end"
TOOLS = ["draw_open", "draw_reference"]


def _codex(text: str, python: str, args: list[str]) -> str:
    original = tomllib.loads(text)
    entry = original.get("mcp_servers", {}).get("bioseeki_draw", {})
    if "url" in entry:
        raise ValueError("Existing HTTP server named bioseeki_draw. Rename it before pairing a local workspace.")
    if not entry:
        text = text.rstrip() + "\n\n[mcp_servers.bioseeki_draw]\n"
    match = re.search(r"(?m)^\[mcp_servers\.bioseeki_draw\][ \t]*\n", text)
    if not match:
        raise ValueError("Cannot safely update the existing BioSeeki Draw TOML table.")
    rest = text[match.end() :]
    stop = re.search(r"(?m)^\[", rest)
    boundary = stop.start() if stop else len(rest)
    body = rest[:boundary]
    allowed = TOOLS
    if "--codex-app" in args:
        # Codex applies enabled_tools before the model/app visibility filter.
        allowed = [*TOOLS, *sorted(APP_TOOLS)]
    for key, value in {"command": python, "args": args, "enabled_tools": allowed, "enabled": True}.items():
        line = f"{key} = {json.dumps(value, ensure_ascii=False)}"
        pattern = rf"(?m)^{key}\s*=\s*" + (r"\[[^\]]*\]" if isinstance(value, list) else r"[^\n]*")
        if key in entry:
            body, count = re.subn(pattern, lambda _, replacement=line: replacement, body, count=1)
            if not count:
                raise ValueError(f"Unsupported BioSeeki Draw setting: {key}")
        else:
            body = body.rstrip() + "\n" + line + "\n"
    updated = text[: match.end()] + body + rest[boundary:]
    parsed = tomllib.loads(updated)
    for config in (original, parsed):
        config.get("mcp_servers", {}).pop("bioseeki_draw", None)
        if config.get("mcp_servers") == {}:
            del config["mcp_servers"]
    if original != parsed:
        raise ValueError("Unexpected change outside the BioSeeki Draw server table.")
    return updated


def _dsh(text: str, python: str, args: list[str], project: Path, data_dir: Path, *,
         desktop: bool) -> str:
    if BEGIN in text or END in text:
        if text.count(BEGIN) != 1 or text.count(END) != 1 or text.index(BEGIN) > text.index(END):
            raise ValueError("Cannot locate the BioSeeki Draw managed block.")
        before, rest = text.split(BEGIN)
        managed, after = rest.split(END)
        # Harness may reserialize the patch and append unrelated preferences
        # before the closing comment. Remove just our own insert entry.
        keep = []
        removed = False
        for entry in re.split(r"(?m)(?=^- )", managed):
            if re.match(r"^- insert:\s*\n", entry):
                rows = re.findall(r"(?m)^ +-[ \t]+id:[ \t]+['\"]?([\w-]+)", entry)
                if "mcp-bioseeki-draw" in rows:
                    if (removed or rows != ["mcp-bioseeki-draw", "bioseeki-draw-panel"]
                            or len(re.findall(r"(?m)^    - ", entry)) != len(rows)):
                        raise ValueError("Mixed plugin insert. Keep unrelated entries separate from BioSeeki Draw.")
                    removed = True
                    continue
            keep.append(entry)
        text = before + "".join(keep) + after
    if re.search(
        r"(?m)^\s*(?:- )?(?:id:.*(?:mcp-bioseeki-draw|bioseeki-draw-panel)|serverName:.*bioseeki_draw)", text
    ):
        raise ValueError(
            "An unmanaged BioSeeki Draw profile already exists. Resolve the duplicate before installing."
        )
    remaining = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if remaining == ["[]"]:
        text = re.sub(r"(?m)^\[\]$", "", text)
    elif remaining and not remaining[0].startswith("- "):
        raise ValueError("Expected a block-style Harness profile patch array.")

    def encode(value):
        return json.dumps(value, ensure_ascii=False)

    plugin = Path(__file__).resolve()
    sidebar = ""
    if desktop:
        path = plugin.with_name("dsh_panel") / "index.js"
        if not path.is_file() or not path.with_name("client.js").is_file():
            raise ValueError("Missing DeepSeek panel bundle.")
        args = [*args, "--panel", "deepseek"]
        sidebar = f"""
    - id: bioseeki-draw-panel
      name: {encode(str(path))}
      config:
        python: {encode(python)}
        project: {encode(str(project))}
        dataDir: {encode(str(data_dir))}"""
    return (
        text.rstrip()
        + f"""
{BEGIN}
- insert:
    - id: mcp-bioseeki-draw
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: bioseeki_draw
        transport: stdio
        command: {encode(python)}
        args: {encode(args)}{sidebar}
{END}
"""
    )


WORKBUDDY_TOKEN = "workbuddy-mcp.token"


def load_http_token(path: Path) -> str:
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            (os.name == "posix" and (info.st_mode & 0o077 or info.st_uid != os.getuid()))):
        raise ValueError("The HTTP token must be a private file owned by you.")
    token = path.read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError("Invalid WorkBuddy HTTP token file.")
    return token


def _workbuddy(text: str, python: str, args: list[str], *, port: int | None = None,
               token: str | None = None) -> str:
    """WorkBuddy Desktop's local custom connectors use the user-level mcp.json file."""
    obj = json.loads(text or "{}")
    if not isinstance(obj, dict) or not isinstance(obj.setdefault("mcpServers", {}), dict):
        raise ValueError("Expected a WorkBuddy mcpServers object.")
    services = obj["mcpServers"]
    current = services.get("bioseeki_draw")
    if current is not None:
        if not isinstance(current, dict):
            raise ValueError("Invalid WorkBuddy bioseeki_draw connector.")
        old_args = current.get("args")
        ours = (
            current.get("type", "stdio") == "stdio" and "url" not in current
            and isinstance(old_args, list) and old_args[:3] == ["-I", "-m", "bioseeki_draw"]
        ) or (
            current.get("type") == "http" and current.get("bioseeki_drawManaged") is True
            and re.fullmatch(r"http://127\.0\.0\.1:[0-9]+/mcp", str(current.get("url")))
        )
        if not ours:
            raise ValueError("A different WorkBuddy connector is already named bioseeki_draw.")
    new = {k: v for k, v in (current or {}).items()
           if k not in ("type", "args", "command", "url", "headers", "bioseeki_drawManaged")}
    if port is None:
        new.update(type="stdio", command=python, args=args)
    else:
        if not 1024 <= port <= 65535 or not token:
            raise ValueError("Expected a local WorkBuddy port and private token.")
        new.pop("env", None)
        new.pop("cwd", None)
        new.update(type="http", url=f"http://127.0.0.1:{port}/mcp", bioseeki_drawManaged=True,
                   headers={"Authorization": f"Bearer {token}"})
    if current == new:
        return text
    services["bioseeki_draw"] = new
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def _write(path: Path, body: str):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(body)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def install(
    project: Path, data_dir: Path, codex: Path, dsh: Path, *,
    apply: bool, workbuddy: Path | None = None, workbuddy_only: bool = False,
    workbuddy_port: int | None = None, codex_app: bool = False,
    client: str | None = None,
) -> Path | None:
    if client not in (None, "codex", "deepseek") or (client and (workbuddy or workbuddy_only)):
        raise ValueError("Select a single desktop client or use the combined pairing mode.")
    if client == "deepseek" and codex_app:
        raise ValueError("--codex-app requires a Codex target.")
    python = sys.executable
    project, data_dir = project.expanduser().resolve(), data_dir.expanduser().resolve()
    if data_dir.is_relative_to(project) or project == Path.home().resolve() or project.parent == project:
        raise ValueError("Use a dedicated project folder and a separate private data directory.")
    args = ["-I", "-m", "bioseeki_draw", "--root", str(project), "--data-dir", str(data_dir)]
    codex_args = [*args, *(["--codex-app"] if codex_app else []), "--panel", "codex"]
    actions = {}
    if not workbuddy_only and client != "deepseek":
        def configure_codex(text):
            current = tomllib.loads(text).get("mcp_servers", {}).get("bioseeki_draw")
            if client and current is not None:
                old = current.get("args") if isinstance(current, dict) else None
                if not isinstance(old, list) or old[:3] != ["-I", "-m", "bioseeki_draw"]:
                    raise ValueError("A different Codex service is already named bioseeki_draw.")
            return _codex(text, python, codex_args)
        actions[codex / "config.toml"] = configure_codex
    if not workbuddy_only and client != "codex":
        path = dsh / "profiles" / "desktop" / "cordis.patch.yml"
        actions[path] = lambda text: _dsh(text, python, args, project, data_dir, desktop=True)
    if workbuddy_only:
        if workbuddy is None:
            raise ValueError("The WorkBuddy home directory is required.")
    if workbuddy_port is not None and workbuddy is None:
        raise ValueError("--workbuddy-port requires --workbuddy or --workbuddy-only.")
    if workbuddy is not None:
        # Leave any locally customized skill untouched.
        skill = workbuddy.expanduser() / "skills" / "bioseeki_draw" / "SKILL.md"
        if not skill.exists() and not skill.is_symlink() and not skill.parent.is_symlink():
            actions[skill] = lambda _: Path(__file__).with_name("workbuddy_skill.md").read_text(encoding="utf-8")
        native_args = args + ["--panel", "workbuddy"]
        token = None
        if workbuddy_port is not None:
            token_path = data_dir / WORKBUDDY_TOKEN
            token = load_http_token(token_path) if token_path.exists() else secrets.token_urlsafe(36)
            if not token_path.exists():
                actions[token_path] = lambda _: token + "\n"
        actions[workbuddy.expanduser() / "mcp.json"] = lambda text: _workbuddy(
            text, python, native_args, port=workbuddy_port, token=token
        )
    changes = {}
    for path, transform in actions.items():
        if path.is_symlink():
            raise ValueError(f"Preserve symlink by configuring its target manually: {path}")
        old = path.read_text(encoding="utf-8") if path.exists() else None
        new = transform(old or "")
        if old != new:
            changes[path] = (old, new)
    print("Project", project, "Private data", data_dir)
    for path in changes:
        print("Updating" if apply else "Would update", path)
    if not apply or not changes:
        return None
    project.mkdir(exist_ok=True, parents=True, mode=0o700)
    data_dir.mkdir(exist_ok=True, parents=True, mode=0o700)
    backup = Path(tempfile.mkdtemp(prefix="config-backup-", dir=data_dir))
    manifest = {}
    for i, (path, (old, _)) in enumerate(changes.items()):
        if old is not None:
            _write(backup / str(i), old)
        manifest[str(path)] = str(i) if old is not None else None
    _write(backup / "restore.json", json.dumps(manifest, indent=2))
    print("Backup", backup)
    written = []
    try:
        for path, (old, new) in changes.items():
            if (path.read_text(encoding="utf-8") if path.exists() else None) != old:
                raise RuntimeError(f"Configuration changed concurrently: {path}")
            _write(path, new)
            written.append(path)
    except BaseException:
        for path in reversed(written):
            old = changes[path][0]
            if old is None:
                path.unlink(missing_ok=True)
            else:
                _write(path, old)
        raise
    return backup


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--install", action="store_true", help="Write the changes. Default is a dry run.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--client", choices=("codex", "deepseek"),
                       help="Configure only this desktop client, without adding an automatic prompt hook.")
    group.add_argument("--workbuddy", action="store_true", help="Also configure WorkBuddy Desktop.")
    group.add_argument("--workbuddy-only", action="store_true", help="Only configure WorkBuddy Desktop.")
    parser.add_argument("--workbuddy-port", type=int, help="Use a separately started BioSeeki Draw loopback MCP server.")
    parser.add_argument("--codex-app", action="store_true", help="Use the Codex Desktop MCP App.")
    options = parser.parse_args()
    if options.codex_app and (options.workbuddy_only or options.client == "deepseek"):
        parser.error("--codex-app requires a Codex target")
    wb_home = Path(os.environ.get("WORKBUDDY_HOME") or Path.home() / ".workbuddy")
    install(
        options.project,
        options.data_dir,
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"),
        Path(os.environ.get("DSH_HOME") or Path.home() / ".dsh"),
        apply=options.install,
        workbuddy=wb_home if options.workbuddy or options.workbuddy_only else None,
        workbuddy_only=options.workbuddy_only,
        workbuddy_port=options.workbuddy_port,
        codex_app=options.codex_app,
        client=options.client,
    )


if __name__ == "__main__":
    main()
