"""
Per-mode desktop look on Windows: the wallpaper.

Same interface as look.py (GNOME): capture(), apply(mode_settings), accent_options(), …
Wallpaper is read/set with SystemParametersInfoW. Accent colour isn't changed on Windows.
"""

from __future__ import annotations

import os
from urllib.parse import quote, unquote, urlparse

SPI_GETDESKWALLPAPER = 0x0073
SPI_SETDESKWALLPAPER = 0x0014
SPIF_UPDATEINIFILE = 0x01
SPIF_SENDCHANGE = 0x02


def _user32():
    import ctypes
    return ctypes.windll.user32  # type: ignore[attr-defined]


def accent_mode() -> str:
    return ""            # not supported on Windows (by choice)


def accent_options() -> list[tuple[str, str]]:
    return []


def current_accent() -> str:
    return ""


def apply_accent(value: str) -> bool:
    return False


def to_uri(path_or_uri: str) -> str:
    """Stored like on Linux (file:// URI) so config files stay portable."""
    if not path_or_uri:
        return ""
    if "://" in path_or_uri:
        return path_or_uri
    p = os.path.abspath(os.path.expanduser(path_or_uri)).replace("\\", "/")
    return "file:///" + quote(p.lstrip("/"), safe="/:")


def uri_to_path(uri: str) -> str:
    if not uri.startswith("file://"):
        return uri
    p = unquote(urlparse(uri).path)
    if len(p) > 2 and p[0] == "/" and p[2] == ":":      # /C:/Users/... -> C:/Users/...
        p = p[1:]
    return p.replace("/", "\\") if os.name == "nt" else p


def current_wallpaper() -> tuple[str, str]:
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(520)
        _user32().SystemParametersInfoW(SPI_GETDESKWALLPAPER, len(buf), buf, 0)
        return (to_uri(buf.value) if buf.value else ""), ""
    except Exception:  # noqa: BLE001
        return "", ""


def apply_wallpaper(light: str, dark: str = "") -> bool:
    if not light:
        return False
    path = uri_to_path(light)
    if not os.path.exists(path):
        return False
    try:
        ok = _user32().SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, path,
                                             SPIF_UPDATEINIFILE | SPIF_SENDCHANGE)
        return bool(ok)
    except Exception:  # noqa: BLE001
        return False


def capture() -> dict:
    light, _ = current_wallpaper()
    return {"wallpaper": light, "wallpaper_dark": "", "accent": ""}


def apply(mode_settings: dict) -> list[str]:
    done = []
    if apply_wallpaper(mode_settings.get("wallpaper", "")):
        done.append("wallpaper")
    return done


def system_dark() -> bool:
    """Windows 'Choose your app mode': AppsUseLightTheme = 0 means dark."""
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                           r"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize")
        v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
        return int(v) == 0
    except Exception:  # noqa: BLE001
        return False
