"""
Per-mode desktop look on macOS: the wallpaper (every display and Space that System Events
can reach). Same interface as look.py (GNOME) and look_win.py. The accent colour isn't
changed on macOS.
"""

from __future__ import annotations

import os
import subprocess
from urllib.parse import quote, unquote, urlparse


def accent_mode() -> str:
    return ""


def accent_options() -> list[tuple[str, str]]:
    return []


def current_accent() -> str:
    return ""


def apply_accent(value: str) -> bool:
    return False


def to_uri(path_or_uri: str) -> str:
    if not path_or_uri:
        return ""
    if "://" in path_or_uri:
        return path_or_uri
    return "file://" + quote(os.path.abspath(os.path.expanduser(path_or_uri)))


def uri_to_path(uri: str) -> str:
    if not uri.startswith("file://"):
        return uri
    return unquote(urlparse(uri).path)


def _osa(script: str) -> tuple[int, str]:
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=20)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _q(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def current_wallpaper() -> tuple[str, str]:
    rc, out = _osa('tell application "System Events" to get picture of desktop 1')
    return (to_uri(out) if rc == 0 and out and os.path.exists(out) else ""), ""


def apply_wallpaper(light: str, dark: str = "") -> bool:
    path = uri_to_path(light) if light else ""
    if not path or not os.path.exists(path):
        return False
    # the first run asks once to let the app control "System Events"
    rc, _ = _osa(f'tell application "System Events" to tell every desktop to set picture to {_q(path)}')
    return rc == 0


def capture() -> dict:
    light, _ = current_wallpaper()
    return {"wallpaper": light, "wallpaper_dark": "", "accent": ""}


def apply(mode_settings: dict) -> list[str]:
    return ["wallpaper"] if apply_wallpaper(mode_settings.get("wallpaper", "")) else []


def system_dark() -> bool:
    """Appearance: Dark (or Auto while it's dark) sets AppleInterfaceStyle = Dark."""
    try:
        r = subprocess.run(["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True,
                           text=True, timeout=5)
        return r.stdout.strip().lower() == "dark"
    except (OSError, subprocess.SubprocessError):
        return False
