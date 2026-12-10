"""
Recent Claude Code chats, so one can be continued after switching Personal ⇄ Office.

Claude Code saves every chat on this computer, not in the account:
    ~/.claude/projects/<project>/<session-id>.jsonl
so `claude --resume <session-id>` (run from the chat's folder) continues it with
whichever account is logged in now. `--fork-session` continues from a copy and
leaves the original chat untouched.
"""

from __future__ import annotations

import json
import os
import shlex
import time
from pathlib import Path


def projects_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    home = os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home())
    base = Path(env) if env else Path(home) / ".claude"
    return base / "projects"


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                return block["text"]
    return ""


def _clean(t: str) -> str:
    t = " ".join(t.split())
    return t[:90] + ("…" if len(t) > 90 else "")


def read_session(path: Path, max_lines: int = 400) -> dict | None:
    """Folder, title and size of one chat file (reads only the start of big files)."""
    info = {"id": path.stem, "file": str(path), "cwd": "", "title": "", "summary": "",
            "messages": 0, "mtime": path.stat().st_mtime}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if i >= max_lines:
                    break
                try:
                    e = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(e, dict):
                    continue
                if e.get("type") == "summary" and e.get("summary") and not info["summary"]:
                    info["summary"] = e["summary"]
                if e.get("type") in ("custom-title", "title") and (e.get("customTitle") or e.get("title")):
                    info["summary"] = e.get("customTitle") or e.get("title")
                if e.get("cwd") and not info["cwd"]:
                    info["cwd"] = e["cwd"]
                if e.get("type") in ("user", "assistant"):
                    info["messages"] += 1
                if e.get("type") == "user" and not info["title"] and not e.get("isMeta"):
                    t = _text_of((e.get("message") or {}).get("content")).strip()
                    if t and not t.startswith("<") and not t.startswith("Caveat:"):
                        info["title"] = _clean(t)
    except OSError:
        return None
    if not info["cwd"] or info["messages"] == 0:
        return None
    info["title"] = _clean(info["summary"]) if info["summary"] else (info["title"] or "(untitled chat)")
    return info


def recent_sessions(limit: int = 15) -> list[dict]:
    root = projects_dir()
    if not root.is_dir():
        return []
    files = []
    for proj in root.iterdir():
        if proj.is_dir():
            # main chats only (sub-agent transcripts live in agent-*.jsonl / subfolders)
            files += [f for f in proj.glob("*.jsonl") if not f.name.startswith("agent-")]
    files.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    out = []
    for f in files:
        s = read_session(f)
        if s:
            out.append(s)
        if len(out) >= limit:
            break
    return out


def resume_command(session: dict, fork: bool = False, claude: str = "claude") -> str:
    """Shell command that continues the chat from its own folder."""
    cmd = f"cd {shlex.quote(session['cwd'])} && {shlex.quote(claude)} --resume {shlex.quote(session['id'])}"
    return cmd + (" --fork-session" if fork else "")


def ago(ts: float) -> str:
    s = max(0, int(time.time() - ts))
    if s < 60:
        return "just now"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"
