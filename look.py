"""
Per-mode desktop look: wallpaper + accent colour (GNOME / Ubuntu).

* Wallpaper: org.gnome.desktop.background picture-uri (+ picture-uri-dark)
* Accent colour:
    - GNOME 47+:      org.gnome.desktop.interface accent-color
    - Ubuntu 22.04/24.04 (Yaru): the accent is part of the theme name,
      e.g. gtk-theme / icon-theme "Yaru-blue" or "Yaru-blue-dark"

Values are stored as strings: accent "gnome:blue" or "yaru:Yaru-blue"; "" = don't change.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

IFACE = "org.gnome.desktop.interface"
BG = "org.gnome.desktop.background"
GNOME_ACCENTS = ["blue", "teal", "green", "yellow", "orange", "red", "pink", "purple", "slate"]
YARU_NAMES = {
    "Yaru": "Orange (default)", "Yaru-bark": "Bark", "Yaru-sage": "Sage", "Yaru-olive": "Olive",
    "Yaru-viridian": "Viridian", "Yaru-prussiangreen": "Prussian green", "Yaru-blue": "Blue",
    "Yaru-purple": "Purple", "Yaru-magenta": "Magenta", "Yaru-red": "Red",
}
THEME_DIRS = [Path("/usr/share/themes"), Path.home() / ".themes", Path.home() / ".local/share/themes"]
ICON_DIRS = [Path("/usr/share/icons"), Path.home() / ".icons", Path.home() / ".local/share/icons"]


def _gio():
    from gi.repository import Gio  # type: ignore
    return Gio


def _settings(schema: str):
    Gio = _gio()
    src = Gio.SettingsSchemaSource.get_default()
    sch = src.lookup(schema, True) if src else None
    return (Gio.Settings.new(schema), sch) if sch else (None, None)


def _has_dir(name: str, dirs) -> bool:
    return any((d / name).is_dir() for d in dirs)


# ------------------------------------------------------------------ accent

def accent_mode() -> str:
    """'gnome' (accent-color key), 'yaru' (Yaru theme variants) or '' (unsupported)."""
    s, sch = _settings(IFACE)
    if not s:
        return ""
    if sch.has_key("accent-color"):
        return "gnome"
    if _has_dir("Yaru", THEME_DIRS) or s.get_string("gtk-theme").startswith("Yaru"):
        return "yaru"
    return ""


def accent_options() -> list[tuple[str, str]]:
    m = accent_mode()
    if m == "gnome":
        return [(f"gnome:{c}", c.title()) for c in GNOME_ACCENTS]
    if m == "yaru":
        opts = [(f"yaru:{n}", lbl) for n, lbl in YARU_NAMES.items() if _has_dir(n, THEME_DIRS)]
        return opts or [(f"yaru:{n}", lbl) for n, lbl in YARU_NAMES.items()]
    return []


def current_accent() -> str:
    s, sch = _settings(IFACE)
    if not s:
        return ""
    if sch.has_key("accent-color"):
        return "gnome:" + s.get_string("accent-color")
    theme = s.get_string("gtk-theme")
    if theme.startswith("Yaru"):
        return "yaru:" + (theme[:-5] if theme.endswith("-dark") else theme)
    return ""


def _is_dark(s) -> bool:
    try:
        if s.get_string("color-scheme") == "prefer-dark":
            return True
    except Exception:  # noqa: BLE001
        pass
    return s.get_string("gtk-theme").endswith("-dark")


def apply_accent(value: str) -> bool:
    if not value:
        return False
    s, sch = _settings(IFACE)
    if not s:
        return False
    kind, _, name = value.partition(":")
    if kind == "gnome" and sch.has_key("accent-color"):
        s.set_string("accent-color", name)
        return True
    if kind == "yaru":
        full = name + ("-dark" if _is_dark(s) else "")
        changed = False
        if _has_dir(full, THEME_DIRS) or not any(d.exists() for d in THEME_DIRS):
            s.set_string("gtk-theme", full)
            changed = True
        if _has_dir(full, ICON_DIRS):
            s.set_string("icon-theme", full)
            changed = True
        return changed
    return False


# ------------------------------------------------------------------ wallpaper

def to_uri(path_or_uri: str) -> str:
    if not path_or_uri:
        return ""
    if "://" in path_or_uri:
        return path_or_uri
    return "file://" + quote(os.path.abspath(os.path.expanduser(path_or_uri)))


def uri_to_path(uri: str) -> str:
    return unquote(urlparse(uri).path) if uri.startswith("file://") else uri


def current_wallpaper() -> tuple[str, str]:
    s, sch = _settings(BG)
    if not s:
        return "", ""
    light = s.get_string("picture-uri")
    dark = s.get_string("picture-uri-dark") if sch.has_key("picture-uri-dark") else ""
    return light, dark


def apply_wallpaper(light: str, dark: str = "") -> bool:
    if not light:
        return False
    s, sch = _settings(BG)
    if not s:
        return False
    s.set_string("picture-uri", to_uri(light))
    if sch.has_key("picture-uri-dark"):
        s.set_string("picture-uri-dark", to_uri(dark or light))
    return True


# ------------------------------------------------------------------ whole look

def capture() -> dict:
    """The current desktop look, ready to store in a mode's settings."""
    light, dark = current_wallpaper()
    return {"wallpaper": light, "wallpaper_dark": dark, "accent": current_accent()}


def apply(mode_settings: dict) -> list[str]:
    """Apply a mode's wallpaper + accent. Returns what changed (for messages/logs)."""
    done = []
    try:
        if apply_wallpaper(mode_settings.get("wallpaper", ""), mode_settings.get("wallpaper_dark", "")):
            done.append("wallpaper")
        if apply_accent(mode_settings.get("accent", "")):
            done.append("accent colour")
        _gio().Settings.sync()
    except Exception:  # noqa: BLE001  (no GNOME / no gsettings: nothing to do)
        pass
    return done
