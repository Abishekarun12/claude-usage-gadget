"""
Claude Code model per Personal / Office mode.

Claude Code keeps its default model in the "model" field of its user settings
(~/.claude/settings.json, or $CLAUDE_CONFIG_DIR/settings.json). That's what `/model`
writes, and new chats in the terminal and in VS Code start with it.

A mode's model setting is one of:
  ""         leave Claude Code's model as it is (default)
  "default"  Claude Code's own default for the account (removes the "model" field)
  an alias   "opus", "sonnet", "haiku", "fable", "opusplan", …
  a full model name, e.g. "claude-opus-5-5"
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

# (value, short name, description) — shown in the settings and menus
CHOICES = [
    ("", "Don't change", "Keep whatever model Claude Code is set to"),
    ("default", "Account default", "Claude Code picks the default for this account's plan"),
    ("opus", "Opus", "Recommended for most coding work"),
    ("sonnet", "Sonnet", "Lighter, well-scoped tasks"),
    ("haiku", "Haiku", "Fast and efficient for simple tasks"),
    ("fable", "Fable", "Hardest, longest-running tasks (plan access varies)"),
    ("opusplan", "Opus plan + Sonnet", "Opus while planning, Sonnet while making changes"),
]
_NAMES = {v: n for v, n, _ in CHOICES}
_VALID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\[\]/@-]{0,99}$")


class ModelError(Exception):
    pass


def settings_file() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    home = Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))
    return (Path(env) if env else home / ".claude") / "settings.json"


def label(value: str | None) -> str:
    """'opus' -> 'Opus'; 'claude-opus-5-5' -> 'claude-opus-5-5'; '' -> "Don't change"."""
    value = (value or "").strip()
    return _NAMES.get(value, value)


def valid(value: str) -> bool:
    value = (value or "").strip()
    return value in _NAMES or bool(_VALID.match(value))


def _read() -> dict:
    p = settings_file()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError as e:
        raise ModelError(f"{p} isn't valid JSON, so the model wasn't changed ({e.msg}, line {e.lineno}).") from e
    except OSError as e:
        raise ModelError(f"Couldn't read {p}: {e}") from e
    if not isinstance(data, dict):
        raise ModelError(f"{p} doesn't hold a settings object, so the model wasn't changed.")
    return data


def current() -> str:
    """The model Claude Code is set to in its user settings ('' = its own default)."""
    try:
        m = _read().get("model")
    except ModelError:
        return ""
    return m.strip() if isinstance(m, str) else ""


def apply(value: str | None) -> bool:
    """Set Claude Code's default model. Returns True if settings.json changed.
    Every other setting in the file is kept as it is."""
    value = (value or "").strip()
    if not value:
        return False
    if not valid(value):
        raise ModelError(f"“{value}” isn't a model name Claude Code would accept.")
    data = _read()
    if value == "default":
        if "model" not in data:
            return False
        data.pop("model")
    else:
        if data.get("model") == value:
            return False
        data["model"] = value
    write_settings(data)
    return True


def read_settings() -> dict:
    """Claude Code's user settings (raises ModelError if the file can't be used)."""
    return _read()


def write_settings(data: dict) -> None:
    """Save Claude Code's user settings atomically, keeping the file's permissions."""
    p = settings_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    mode = (p.stat().st_mode & 0o777) if p.exists() else 0o644
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(tmp, mode)
        os.replace(tmp, p)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise ModelError(f"Couldn't save {p}: {e}") from e


def env_override() -> str:
    """ANTHROPIC_MODEL in the gadget's own environment beats settings.json."""
    return os.environ.get("ANTHROPIC_MODEL", "").strip()
