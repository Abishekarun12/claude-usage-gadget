#!/usr/bin/env python3
"""
Claude Usage Gadget for Linux — version 2.0.0
Developed by Abishek Arunachalam
=============================================

A small tray/panel gadget that shows how much of your Claude plan limits
you have used (5-hour session limit and weekly limits) and sends a desktop
notification when you cross the thresholds you choose (default 50/75/90/100 %).

Authentication (auto-detected, in this order):
  1. Claude Code login   -> ~/.claude/.credentials.json  (or $CLAUDE_CODE_OAUTH_TOKEN)
  2. claude.ai cookie    -> the `sessionKey` cookie you paste once

NOTE: Anthropic does not publish an official API for subscription limits.
This uses the same private endpoints that Claude's own apps use, so it may
stop working if Anthropic changes them. The gadget fails gracefully.

Usage:
  claude-usage-gadget              start the tray gadget
  claude-usage-gadget --once       print current usage in the terminal and exit
  claude-usage-gadget --json       print raw usage JSON and exit
  claude-usage-gadget --set-cookie save a claude.ai sessionKey cookie
  claude-usage-gadget --test-notify  send a test notification
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

# make the bundled desktop_gadget.py importable even when started via a symlink
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import accounts  # noqa: E402  Personal / Office switching
if os.name == "nt":
    import look_win as look  # noqa: E402  per-mode wallpaper (Windows)
elif sys.platform == "darwin":
    import look_mac as look  # noqa: E402  per-mode wallpaper (macOS)
else:
    import look  # noqa: E402  per-mode wallpaper + accent colour (GNOME)
import models  # noqa: E402  Claude Code model per mode
import bridge  # noqa: E402  Claude Code status / popups
import live  # noqa: E402
import sessions  # noqa: E402  continue Claude Code chats across accounts
import updater  # noqa: E402  updates from GitHub Releases

APP_ID = "claude-usage-gadget"
APP_NAME = "Claude Usage"
VERSION = "2.1.0"
DEVELOPER = "Abishek Arunachalam"
COPYRIGHT = f"© 2026 {DEVELOPER}"
DEVELOPER_URL = "https://abishek-portfolio.vercel.app"

# --------------------------------------------------------------------------- #
# Paths & config
# --------------------------------------------------------------------------- #

import paths  # noqa: E402  per-platform folders (Linux XDG / Windows AppData)

IS_WIN = paths.IS_WIN
IS_MAC = paths.IS_MAC
XDG_CONFIG = paths.config_home()
XDG_STATE = paths.state_home()
XDG_CACHE = paths.cache_home()

CONFIG_DIR = XDG_CONFIG / APP_ID
if IS_WIN or IS_MAC:
    # %APPDATA%\ClaudeUsageGadget\config.json / ~/Library/Application Support/ClaudeUsageGadget/config.json
    _old_cfg = CONFIG_DIR
    CONFIG_DIR = paths.app_support()
    if (_old_cfg / "config.json").exists() and not (CONFIG_DIR / "config.json").exists():
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            (_old_cfg / "config.json").replace(CONFIG_DIR / "config.json")
        except OSError:
            CONFIG_DIR = _old_cfg
CONFIG_FILE = CONFIG_DIR / "config.json"
STATE_FILE = XDG_STATE / APP_ID / "state.json"
ICON_DIR = XDG_CACHE / APP_ID / "icons"

CLAUDE_CONFIG_DIR = Path(os.environ["CLAUDE_CONFIG_DIR"]) if os.environ.get("CLAUDE_CONFIG_DIR") \
    else Path.home() / ".claude"
CLAUDE_CREDENTIALS = CLAUDE_CONFIG_DIR / ".credentials.json"

OAUTH_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_AI = "https://claude.ai"
USAGE_PAGE = "https://claude.ai/settings/usage"

# D-Bus service used by the GNOME top-bar extension (click -> popup)
DBUS_NAME = "io.github.ClaudeUsageGadget"
DBUS_PATH = "/io/github/ClaudeUsageGadget"
SHELL_EXT_UUID = "claude-usage@claude-usage-gadget"
DBUS_XML = f"""<node>
  <interface name="{DBUS_NAME}">
    <method name="TogglePopup">
      <arg type="i" name="x_right" direction="in"/>
      <arg type="i" name="y_bottom" direction="in"/>
      <arg type="i" name="stage_width" direction="in"/>
    </method>
    <method name="TogglePanel">
      <arg type="i" name="x_right" direction="in"/>
      <arg type="i" name="y_bottom" direction="in"/>
      <arg type="i" name="stage_width" direction="in"/>
    </method>
    <method name="Command"><arg type="s" name="name" direction="in"/></method>
    <method name="GetState">
      <arg type="s" name="label" direction="out"/>
      <arg type="s" name="icon" direction="out"/>
    </method>
    <signal name="StateChanged">
      <arg type="s" name="label"/>
      <arg type="s" name="icon"/>
    </signal>
  </interface>
</node>"""

BROWSER_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

DEFAULT_CONFIG = {
    # "auto" | "claude_code" | "cookie"
    "auth": "auto",
    # claude.ai `sessionKey` cookie (only needed for cookie auth)
    "session_key": "",
    # optional: force a claude.ai organization UUID (cookie auth)
    "org_id": "",
    # notify when usage reaches each of these percentages (once per reset window)
    "thresholds": [50, 75, 90, 100],
    # which limits to watch / alert on
    "watch": {
        "five_hour": True,
        "seven_day": True,
        "seven_day_opus": True,
        "seven_day_sonnet": True,
    },
    # how often to check, in minutes (the endpoint rate-limits fast polling)
    "interval_minutes": 5,
    # notify when a limit resets back to ~0 %
    "notify_on_reset": True,
    # Personal / Office mode: per-account extras (the Claude Code logins themselves are
    # stored separately in ~/.local/share/claude-usage-gadget/accounts/)
    "modes": {
        "personal": {"session_key": "", "browser": "", "model": "", "name": "Personal", "icon": "🏠",
                     "color": "#3c8f5a", "wallpaper": "", "wallpaper_dark": "", "accent": ""},
        "office": {"session_key": "", "browser": "", "model": "", "name": "Office", "icon": "🏢",
                   "color": "#3d6fb0", "wallpaper": "", "wallpaper_dark": "", "accent": ""},
    },
    # when you switch Personal/Office while VS Code has Claude chats open:
    # "ask" (notification with a Restart button) | "restart" (always) | "ignore"
    "vscode_on_switch": "ask",
    # after switching, offer to continue your most recent Claude Code chat on the new account
    "offer_continue_on_switch": True,
    # check GitHub once a day for a new version and offer to install it
    "check_updates": True,
    "claude_live": dict(live.DEFAULTS),
    # colours: "system" (follow Ubuntu's light/dark style) | "light" | "dark"
    "theme": "system",
    # which limit the panel label/icon shows: "highest" | "five_hour" | "seven_day"
    "panel_shows": "highest",
    # show the percentage text next to the tray icon
    "show_label": True,
    # the illustrated desktop gadget (gauge + tank + smoke chimney)
    "widget": {
        "enabled": True,
        "show_at_login": False, # false = hidden until you click the top-bar icon
        "layout": "compact",    # "compact" = meter + read-out lines; "full" = + tank & chimney
        "scale": 0.55,          # size multiplier (compact 0.55 ≈ 330x446 px)
        "locked": False,        # true = can't be dragged (fixed in place)
        "x": None,              # remembered position (set by dragging)
        "y": None,
        "on_top": True,         # keep the meter above all apps while it's shown
        "background": False,    # cream paper card; false = floating, see-through
        "fps": 20,              # animation frame rate (lower = less CPU)
    },
}

LIMIT_NAMES = {
    "five_hour": "5-hour session",
    "seven_day": "Weekly (all models)",
    "seven_day_opus": "Weekly (Opus)",
    "seven_day_sonnet": "Weekly (Sonnet)",
    "seven_day_oauth_apps": "Weekly (apps)",
}
SHORT_NAMES = {
    "five_hour": "5h",
    "seven_day": "7d",
    "seven_day_opus": "Opus",
    "seven_day_sonnet": "Sonnet",
    "seven_day_oauth_apps": "Apps",
}


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if CONFIG_FILE.exists():
        try:
            user = json.loads(CONFIG_FILE.read_text())
            for k, v in user.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except (OSError, json.JSONDecodeError) as e:
            print(f"[{APP_ID}] could not read config ({e}); using defaults", file=sys.stderr)
    cfg["thresholds"] = sorted({int(t) for t in cfg.get("thresholds", []) if 0 < int(t) <= 100})
    cfg["interval_minutes"] = max(1, float(cfg.get("interval_minutes", 5)))
    return cfg


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    os.chmod(tmp, 0o600)  # may contain your cookie
    tmp.replace(CONFIG_FILE)


def ensure_config_file() -> None:
    if not CONFIG_FILE.exists():
        save_config(DEFAULT_CONFIG)


LOG_FILE = XDG_CACHE / APP_ID / "gadget.log"
LOCK_FILE = XDG_CACHE / APP_ID / "gadget.lock"


def log(msg: str) -> None:
    line = f"[{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, file=sys.stderr, flush=True)


def setup_logging() -> None:
    """When started from autostart/menu (no terminal), send all output to a log file."""
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 512_000:
            LOG_FILE.replace(LOG_FILE.with_suffix(".log.old"))
    except OSError:
        pass
    if not sys.stderr.isatty():
        fd = os.open(LOG_FILE, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        os.dup2(fd, 2)  # also captures GTK warnings
        os.dup2(fd, 1)


_lock_fh = None


def acquire_single_instance() -> bool:
    """Only one gadget may poll at a time (two copies = double requests = 429s)."""
    global _lock_fh
    import fcntl
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    _lock_fh = open(LOCK_FILE, "w")
    try:
        fcntl.flock(_lock_fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    _lock_fh.write(str(os.getpid()))
    _lock_fh.flush()
    return True


CURRENT_MODE: str | None = None   # "personal" | "office" | None (accounts not set up)


def detect_mode() -> str | None:
    try:
        return accounts.active_mode()
    except Exception:  # noqa: BLE001
        return None


def state_file() -> Path:
    # each account keeps its own cached numbers + alert history
    return STATE_FILE.with_name(f"state-{CURRENT_MODE}.json") if CURRENT_MODE else STATE_FILE


def load_state() -> dict:
    try:
        return json.loads(state_file().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict) -> None:
    f = state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(f)


def mode_cfg(cfg: dict, mode: str | None = None) -> dict:
    mode = mode or CURRENT_MODE
    return (cfg.get("modes") or {}).get(mode or "", {}) if mode else {}


def effective_session_key(cfg: dict) -> str:
    """claude.ai cookie for the active mode (the old single cookie counts as Personal)."""
    if CURRENT_MODE:
        k = (mode_cfg(cfg).get("session_key") or "").strip()
        if k or CURRENT_MODE == "office":
            return k
    return (cfg.get("session_key") or "").strip()


def store_session_key(cfg: dict, key: str) -> None:
    if CURRENT_MODE:
        cfg.setdefault("modes", {}).setdefault(CURRENT_MODE, {})["session_key"] = key
    else:
        cfg["session_key"] = key
    cfg["org_id"] = ""


def mode_name(mode: str | None, cfg: dict | None = None) -> str:
    if not mode:
        return "not set up"
    return (mode_cfg(cfg or load_config(), mode).get("name") or accounts.MODE_LABELS[mode]).strip()


def mode_icon(mode: str | None, cfg: dict | None = None) -> str:
    if not mode:
        return ""
    return (mode_cfg(cfg or load_config(), mode).get("icon")
            or ("🏠" if mode == "personal" else "🏢")).strip()


def mode_color(mode: str, cfg: dict | None = None) -> str:
    return mode_cfg(cfg or load_config(), mode).get("color") or (
        "#3c8f5a" if mode == "personal" else "#3d6fb0")


def mode_badge() -> str:
    ic = mode_icon(CURRENT_MODE)
    return f"{ic} " if ic else ""


def set_mode_setting(mode: str, key: str, value) -> dict:
    cfg = load_config()
    cfg.setdefault("modes", {}).setdefault(mode, {})[key] = value
    save_config(cfg)
    return cfg


def apply_mode_extras(mode: str, cfg: dict | None = None) -> list[str]:
    """What a mode brings besides the account: its wallpaper (and accent) and its Claude
    Code model. Returns what changed, e.g. ["wallpaper", "model (Opus)"]."""
    m = mode_cfg(cfg or load_config(), mode)
    changed = list(look.apply(m))
    want = (m.get("model") or "").strip()
    try:
        if models.apply(want):
            changed.append(f"model ({models.label(want)})")
    except models.ModelError as e:
        log(f"model for {mode}: {e}")
        changed.append(f"model not changed: {e}")
    return changed


def set_active_model(value: str) -> list[str]:
    """Quick switch from the menus: use `value` now, and remember it for the active mode."""
    value = (value or "").strip()
    if not models.valid(value):
        raise models.ModelError(f"“{value}” isn't a model name Claude Code would accept.")
    if CURRENT_MODE:
        set_mode_setting(CURRENT_MODE, "model", value)
    else:
        cfg = load_config()
        cfg["model"] = value
        save_config(cfg)
    return [f"model ({models.label(value)})"] if models.apply(value) else []


def model_summary() -> str:
    """Short text for menus: 'Model: Opus' / 'Model: account default'."""
    cur = models.current()
    return "Model: " + (models.label(cur) if cur else "account default")


def capture_look_if_empty(mode: str) -> None:
    """First time an account is saved, remember the desktop's current look for it."""
    cfg = load_config()
    m = mode_cfg(cfg, mode)
    if not m.get("wallpaper") and not m.get("accent"):
        try:
            for k, v in look.capture().items():
                cfg["modes"][mode][k] = v
            save_config(cfg)
        except Exception:  # noqa: BLE001
            pass


# ---- browser profiles (open claude.ai in the right account's browser profile) ----
BROWSERS = [
    ("chrome", "Google Chrome", [".config/google-chrome"], ["google-chrome", "google-chrome-stable"]),
    ("brave", "Brave", [".config/BraveSoftware/Brave-Browser"], ["brave-browser", "brave"]),
    ("chromium", "Chromium", [".config/chromium", "snap/chromium/common/chromium"],
     ["chromium", "chromium-browser"]),
    ("edge", "Microsoft Edge", [".config/microsoft-edge"], ["microsoft-edge", "microsoft-edge-stable"]),
]


def _win_browsers() -> list:
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    progs = [Path(os.environ.get(k, "")) for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]

    def find(*rel):
        for base in progs:
            for r in rel:
                if (base / r).exists():
                    return str(base / r)
        return None
    return [
        ("chrome", "Google Chrome", [local / "Google/Chrome/User Data"],
         find("Google/Chrome/Application/chrome.exe")),
        ("brave", "Brave", [local / "BraveSoftware/Brave-Browser/User Data"],
         find("BraveSoftware/Brave-Browser/Application/brave.exe")),
        ("edge", "Microsoft Edge", [local / "Microsoft/Edge/User Data"],
         find("Microsoft/Edge/Application/msedge.exe")),
        ("chromium", "Chromium", [local / "Chromium/User Data"], find("Chromium/Application/chrome.exe")),
    ]


def _mac_browsers() -> list:
    sup = Path.home() / "Library" / "Application Support"

    def app(name):
        for base in (Path("/Applications"), Path.home() / "Applications"):
            if (base / f"{name}.app").exists():
                return str(base / f"{name}.app")
        return None
    return [
        ("chrome", "Google Chrome", [sup / "Google/Chrome"], app("Google Chrome")),
        ("brave", "Brave", [sup / "BraveSoftware/Brave-Browser"], app("Brave Browser")),
        ("edge", "Microsoft Edge", [sup / "Microsoft Edge"], app("Microsoft Edge")),
        ("chromium", "Chromium", [sup / "Chromium"], app("Chromium")),
    ]


def browser_profiles() -> list[dict]:
    """[{"id": "chrome|Profile 1", "label": "Google Chrome — Work (me@x.com)", ...}]"""
    out = []
    home = Path.home()
    native = IS_WIN or IS_MAC
    if native:
        entries = [(bid, bname, dirs, [exe] if exe else [])
                   for bid, bname, dirs, exe in (_win_browsers() if IS_WIN else _mac_browsers())]
    else:
        entries = BROWSERS
    for bid, bname, dirs, exes in entries:
        exe = next((e for e in exes if e and os.path.exists(e)), None) if native else \
            next((shutil.which(e) for e in exes if shutil.which(e)), None)
        if not exe:
            continue
        for d in dirs:
            ls = Path(d) / "Local State" if native else home / d / "Local State"
            if not ls.exists():
                continue
            try:
                cache = json.loads(ls.read_text()).get("profile", {}).get("info_cache", {})
            except (OSError, json.JSONDecodeError):
                continue
            for pdir, info in sorted(cache.items()):
                who = info.get("user_name") or ""
                label = f"{bname} — {info.get('name') or pdir}" + (f" ({who})" if who else "")
                out.append({"id": f"{bid}|{pdir}", "label": label, "exe": exe, "dir": pdir})
            break
    return out


def claude_exe() -> str:
    found = shutil.which("claude")
    if found:
        return found
    if IS_WIN:
        for c in (Path.home() / ".local" / "bin" / "claude.exe",
                  Path(os.environ.get("APPDATA", "")) / "npm" / "claude.cmd",
                  Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "claude" / "claude.exe"):
            if c.exists():
                return str(c)
        return "claude"
    if IS_MAC:     # apps started from Finder get a short PATH, so look in the usual places
        for c in (Path.home() / ".local" / "bin" / "claude", Path.home() / ".claude" / "local" / "claude",
                  Path("/opt/homebrew/bin/claude"), Path("/usr/local/bin/claude"),
                  Path.home() / ".npm-global" / "bin" / "claude", Path.home() / ".bun" / "bin" / "claude"):
            if c.exists():
                return str(c)
    return str(Path.home() / ".local" / "bin" / "claude")


def open_mac_terminal(cwd: str | None, command: str) -> bool:
    """macOS: run `command` in a new Terminal window (it stays open afterwards)."""
    script = (f"cd {shlex.quote(cwd)} && " if cwd else "") + command

    def osa(text):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    try:
        subprocess.Popen(["osascript", "-e", f'tell application "Terminal" to do script {osa(script)}',
                          "-e", 'tell application "Terminal" to activate'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def no_window() -> dict:
    """subprocess kwargs that stop a console window flashing up on Windows."""
    return {"creationflags": 0x08000000} if IS_WIN else {}


def open_win_terminal(cwd: str | None, command: str) -> bool:
    """Windows: run `command` in Windows Terminal (or a cmd window) and keep it open."""
    cwd = cwd or str(Path.home())
    try:
        if shutil.which("wt"):
            subprocess.Popen(["wt", "-d", cwd, "cmd", "/k", command])
        else:
            subprocess.Popen(["cmd", "/c", "start", "Claude", "cmd", "/k", command], cwd=cwd)
        return True
    except OSError:
        return False


def open_login_terminal() -> bool:
    """Open a terminal running Claude Code so the user can /login with another account."""
    exe = claude_exe()
    if IS_MAC:
        return open_mac_terminal(None, 'clear; echo "Type  /login  and sign in with your other account '
                                 '(e.g. company email)."; echo "When it says you are logged in, type '
                                 f'/exit and go back to the gadget."; echo; {shlex.quote(exe)}')
    if IS_WIN:
        return open_win_terminal(None, 'echo Type /login and sign in with your other account (e.g. '
                                 'company email), then type /exit and go back to the gadget. && '
                                 f'"{exe}"')
    return open_terminal(
        'echo "Type  /login  and sign in with your other account (e.g. company email)."; '
        'echo "When it says you are logged in, type /exit and go back to the gadget."; echo; '
        f'"{exe}"; echo; read -p "Press Enter to close…" _')


def open_resume_terminal(session: dict, fork: bool = False) -> bool:
    """Continue a Claude Code chat (with whichever account is active now) in a terminal."""
    if not os.path.isdir(session.get("cwd", "")):
        return False
    if IS_WIN:
        cmd = f'"{claude_exe()}" --resume {session["id"]}' + (" --fork-session" if fork else "")
        return open_win_terminal(session["cwd"], cmd)
    if IS_MAC:
        cmd = f'{shlex.quote(claude_exe())} --resume {shlex.quote(session["id"])}' + \
            (" --fork-session" if fork else "")
        return open_mac_terminal(session["cwd"], cmd)
    return open_terminal(sessions.resume_command(session, fork=fork, claude=claude_exe())
                         + '; echo; read -p "Press Enter to close…" _')


def open_terminal(script: str) -> bool:
    for cmd in (["gnome-terminal", "--", "bash", "-lc", script],
                ["ptyxis", "--", "bash", "-lc", script],
                ["kgx", "-e", "bash", "-lc", script],
                ["konsole", "-e", "bash", "-lc", script],
                ["xfce4-terminal", "-x", "bash", "-lc", script],
                ["tilix", "-e", "bash", "-lc", script],
                ["x-terminal-emulator", "-e", "bash", "-lc", script]):
        if shutil.which(cmd[0]):
            try:
                subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return False


def open_in_mode_browser(url: str, cfg: dict) -> bool:
    """Open a claude.ai link in the browser profile chosen for the active mode."""
    choice = mode_cfg(cfg).get("browser") or ""
    if not choice:
        return False
    for p in browser_profiles():
        if p["id"] == choice:
            try:
                cmd = [p["exe"], f"--profile-directory={p['dir']}", url]
                if IS_MAC:     # p["exe"] is the .app; `open` hands the link to a running browser
                    cmd = ["open", "-na", p["exe"], "--args", f"--profile-directory={p['dir']}", url]
                subprocess.Popen(cmd,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                return False
    return False


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

class UsageError(Exception):
    """Human-readable error shown in the gadget."""

    def __init__(self, msg: str, kind: str = "error", retry_after: float | None = None):
        super().__init__(msg)
        self.kind = kind  # "auth" | "rate_limit" | "network" | "error"
        self.retry_after = retry_after


def _http_get_json(url: str, headers: dict, timeout: float = 15) -> object:
    # Prefer curl_cffi if installed: it looks like a real browser to Cloudflare,
    # which claude.ai sometimes requires. Falls back to the standard library.
    if url.startswith(CLAUDE_AI):
        try:
            from curl_cffi import requests as creq  # type: ignore
            r = creq.get(url, headers=headers, impersonate="chrome", timeout=timeout)
            return _handle_status(r.status_code, r.text, r.headers.get("retry-after"))
        except ImportError:
            pass
        except UsageError:
            raise
        except Exception as e:  # noqa: BLE001
            raise UsageError(f"Network error: {e}", "network") from e

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return _handle_status(resp.status, resp.read().decode("utf-8", "replace"), None)
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace") if e.fp else ""
        return _handle_status(e.code, body, e.headers.get("retry-after") if e.headers else None)
    except urllib.error.URLError as e:
        raise UsageError(f"Network error: {e.reason}", "network") from e
    except TimeoutError as e:
        raise UsageError("Network timeout", "network") from e


def _handle_status(code: int, body: str, retry_after: str | None) -> object:
    if code == 200:
        try:
            return json.loads(body)
        except json.JSONDecodeError as e:
            raise UsageError("Unexpected response (not JSON). If using a cookie, "
                             "claude.ai may be blocking the request — see README.") from e
    if code in (401, 403):
        if "cloudflare" in body.lower() or "just a moment" in body.lower():
            raise UsageError("claude.ai blocked the request (Cloudflare). Install curl_cffi: "
                             "pip install --user curl_cffi", "auth")
        raise UsageError("Not logged in / token expired", "auth")
    if code == 429:
        ra = None
        try:
            ra = float(retry_after) if retry_after else None
        except ValueError:
            pass
        raise UsageError("Rate-limited by the server; will retry later", "rate_limit", ra)
    raise UsageError(f"Server returned HTTP {code}")


# --------------------------------------------------------------------------- #
# Data sources
# --------------------------------------------------------------------------- #

def read_claude_code_token() -> tuple[str | None, str | None]:
    """Return (token, problem). problem is a message if the token is unusable."""
    env = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")
    if env:
        return env.strip(), None
    try:
        data = accounts.read_creds()      # the file, or the Keychain on macOS
    except (OSError, ValueError, accounts.AccountError) as e:
        return None, f"Could not read Claude Code's login: {e}"
    if not data:
        return None, "Claude Code is not logged in on this machine"
    oauth = data.get("claudeAiOauth", data)
    token = oauth.get("accessToken")
    if not token:
        return None, "No access token in Claude Code credentials"
    exp = oauth.get("expiresAt")
    if exp:
        exp_s = exp / 1000 if exp > 1e11 else exp
        if exp_s < time.time():
            return token, "Claude Code token expired"
    return token, None


_UA_CACHE: str | None = None


def claude_code_user_agent() -> str:
    """Identify like Claude Code does (the endpoint is stricter with unknown clients)."""
    global _UA_CACHE
    if _UA_CACHE:
        return _UA_CACHE
    ver = "2.1.85"
    exe = shutil.which("claude") or str(Path.home() / ".local" / "bin" / "claude")
    try:
        out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=8,
                             **no_window()).stdout
        tok = out.strip().split()[0] if out.strip() else ""
        if tok[:1].isdigit():
            ver = tok
    except Exception:  # noqa: BLE001
        pass
    _UA_CACHE = f"claude-code/{ver}"
    return _UA_CACHE


def _post_json(url: str, body: dict, timeout: float = 20) -> tuple[int, dict]:
    headers = {"Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": claude_code_user_agent()}
    data = json.dumps(body).encode()
    try:  # looks like a normal client to Cloudflare, if available
        from curl_cffi import requests as creq  # type: ignore
        r = creq.post(url, data=data, headers=headers, impersonate="chrome", timeout=timeout)
        try:
            return r.status_code, r.json()
        except Exception:  # noqa: BLE001
            return r.status_code, {}
    except ImportError:
        pass
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except Exception:  # noqa: BLE001
            return e.code, {}


RENEW_STATE = XDG_STATE / APP_ID / "renew.json"


def _renew_state() -> dict:
    try:
        return json.loads(RENEW_STATE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def renew_wait_until() -> float:
    """Time before which we shouldn't ask Anthropic to renew again (after a 429/failure)."""
    return float(_renew_state().get("next_try", 0))


def renew_claude_code_login(force: bool = False) -> bool:
    """Renew an expired Claude Code access token (Claude Code only does this when it runs).

    After a refusal (e.g. HTTP 429) it backs off 5 → 10 → 20 → 40 → 60 min, shared by every
    copy of the gadget and the CLI, so retries never make Anthropic's rate limit worse."""
    if os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        return False
    st = _renew_state()
    if time.time() < float(st.get("next_try", 0)):
        return False
    try:
        ok = accounts.refresh_live(_post_json, force=force)
        if ok:
            log("renewed the expired Claude Code login token")
            st = {}
        RENEW_STATE.parent.mkdir(parents=True, exist_ok=True)
        RENEW_STATE.write_text(json.dumps(st))
        return ok
    except accounts.RefreshDead as e:
        raise UsageError(str(e), "auth") from e
    except accounts.AccountError as e:
        fails = int(st.get("fails", 0)) + 1
        wait = min(60, 5 * 2 ** (fails - 1)) * 60
        st = {"fails": fails, "next_try": time.time() + wait, "last_error": str(e)}
        RENEW_STATE.parent.mkdir(parents=True, exist_ok=True)
        RENEW_STATE.write_text(json.dumps(st))
        log(f"token renewal failed: {e} — next try in {wait // 60} min")
        return False


def expired_message() -> str:
    nxt = renew_wait_until()
    when = (" — renewal paused by Anthropic's rate limit, next try "
            + dt.datetime.fromtimestamp(nxt).strftime("%H:%M")) if nxt > time.time() else ""
    return (f"Claude Code login expired{when}. Quick fix: run  claude -p \"hi\"  in a terminal, "
            "then refresh")


def fetch_via_claude_code() -> dict:
    token, problem = read_claude_code_token()
    if token and problem and "expired" in problem:
        if renew_claude_code_login():
            token, problem = read_claude_code_token()
        if problem and "expired" in problem:
            problem = expired_message()
    if not token:
        raise UsageError(problem or "No Claude Code token", "auth")
    headers = {
        "Authorization": f"Bearer {token}",
        "anthropic-beta": "oauth-2025-04-20",
        "Accept": "application/json",
        "User-Agent": claude_code_user_agent(),
    }
    try:
        return _http_get_json(OAUTH_USAGE_URL, headers)  # type: ignore[return-value]
    except UsageError as e:
        # the server can reject a token before its expiry time: renew once and retry
        if e.kind == "auth" and not problem and renew_claude_code_login(force=True):
            token, problem = read_claude_code_token()
            headers["Authorization"] = f"Bearer {token}"
            return _http_get_json(OAUTH_USAGE_URL, headers)  # type: ignore[return-value]
        if e.kind == "auth" and problem:
            raise UsageError(problem, "auth") from e
        raise


def _cookie_headers(session_key: str) -> dict:
    return {
        "Cookie": f"sessionKey={session_key}",
        "User-Agent": BROWSER_UA,
        "Accept": "application/json",
        "Referer": USAGE_PAGE,
        "anthropic-client-platform": "web_claude_ai",
    }


def fetch_via_cookie(cfg: dict, state: dict) -> dict:
    key = effective_session_key(cfg)
    if not key:
        raise UsageError("No claude.ai cookie set (tray menu → Set claude.ai cookie…)", "auth")
    if key.lower().startswith("sessionkey="):
        key = key.split("=", 1)[1]
    headers = _cookie_headers(key)
    org = cfg.get("org_id") or state.get("_org_id")
    if not org:
        orgs = _http_get_json(f"{CLAUDE_AI}/api/organizations", headers)
        if not isinstance(orgs, list) or not orgs:
            raise UsageError("No organizations found for this cookie", "auth")
        # prefer an org that can chat (your personal Pro/Max org)
        chosen = next((o for o in orgs if "chat" in (o.get("capabilities") or [])), orgs[0])
        org = chosen.get("uuid")
        state["_org_id"] = org
    return _http_get_json(f"{CLAUDE_AI}/api/organizations/{org}/usage", headers)  # type: ignore


def fetch_usage(cfg: dict, state: dict) -> tuple[dict, str]:
    """Returns (raw_json, source_label)."""
    mode = cfg.get("auth", "auto")
    if mode == "claude_code":
        return fetch_via_claude_code(), "Claude Code login"
    if mode == "cookie":
        return fetch_via_cookie(cfg, state), "claude.ai cookie"

    # auto: try Claude Code first, then cookie
    errors = []
    token, _ = read_claude_code_token()
    if token:
        try:
            return fetch_via_claude_code(), "Claude Code login"
        except UsageError as e:
            if e.kind == "network":
                raise
            errors.append(e)  # rate-limited/auth problem: try the cookie if there is one
    if effective_session_key(cfg):
        try:
            return fetch_via_cookie(cfg, state), "claude.ai cookie"
        except UsageError as e:
            errors.append(e)
    if errors:
        raise errors[0]
    raise UsageError("Not connected. Log in to Claude Code (run `claude`) or set a "
                     "claude.ai cookie from the tray menu.", "auth")


# --------------------------------------------------------------------------- #
# Parsing
# --------------------------------------------------------------------------- #

def parse_time(s) -> dt.datetime | None:
    if not s:
        return None
    try:
        if isinstance(s, (int, float)):
            return dt.datetime.fromtimestamp(s / 1000 if s > 1e11 else s, dt.timezone.utc)
        s = str(s).replace("Z", "+00:00")
        t = dt.datetime.fromisoformat(s)
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OSError):
        return None


def parse_usage(raw: dict) -> dict:
    """Normalise the response into {key: {"pct": float, "resets_at": datetime|None}}."""
    limits = {}
    if not isinstance(raw, dict):
        return limits
    for key in LIMIT_NAMES:
        v = raw.get(key)
        if not isinstance(v, dict):
            continue
        u = v.get("utilization")
        if u is None:
            continue
        try:
            pct = float(u)
        except (TypeError, ValueError):
            continue
        limits[key] = {"pct": max(0.0, pct), "resets_at": parse_time(v.get("resets_at"))}
    return limits


# --------------------------------------------------------------------------- #
# Formatting
# --------------------------------------------------------------------------- #

def fmt_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m:02d}m"
    return f"{m}m"


def fmt_reset(t: dt.datetime | None, now: dt.datetime | None = None) -> str:
    if not t:
        return "starts with your first message"
    now = now or dt.datetime.now(dt.timezone.utc)
    secs = (t - now).total_seconds()
    if secs <= 0:
        return "resetting now"
    local = t.astimezone()
    when = local.strftime("%H:%M") if secs < 86400 else local.strftime("%a %H:%M")
    return f"resets in {fmt_duration(secs)} ({when})"


def cap(s: str) -> str:
    """Capitalise only the first letter (str.capitalize() lowercases the rest)."""
    return s[:1].upper() + s[1:]


def level_for(pct: float) -> str:
    if pct >= 90:
        return "red"
    if pct >= 75:
        return "orange"
    if pct >= 50:
        return "yellow"
    return "green"


LEVEL_COLORS = {
    "green": "#2ec27e",
    "yellow": "#e5a50a",
    "orange": "#ff7800",
    "red": "#e01b24",
    "grey": "#9a9996",
}


def bar(pct: float, width: int = 20) -> str:
    filled = int(round(min(pct, 100) / 100 * width))
    return "█" * filled + "░" * (width - filled)


def panel_value(limits: dict, cfg: dict) -> tuple[str | None, float | None]:
    watched = {k: v for k, v in limits.items() if cfg["watch"].get(k, True)}
    if not watched:
        return None, None
    choice = cfg.get("panel_shows", "highest")
    if choice in watched:
        return choice, watched[choice]["pct"]
    k = max(watched, key=lambda x: watched[x]["pct"])
    return k, watched[k]["pct"]


# --------------------------------------------------------------------------- #
# Alert logic (pure — easy to test)
# --------------------------------------------------------------------------- #

def compute_alerts(limits: dict, state: dict, cfg: dict,
                   now: dt.datetime | None = None) -> list[dict]:
    """
    Decide which notifications to send and update `state` in place.

    state[key] = {"window": iso-reset-time, "notified": [50, 75], "last_pct": 42.0}

    - Each threshold fires at most once per reset window.
    - If several thresholds are crossed at once, only the highest one is shown.
    - When a window resets (reset time jumps forward / usage drops), the
      notified list is cleared and an optional "limit reset" message is sent.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    alerts = []
    thresholds = cfg["thresholds"]
    for key, info in limits.items():
        if not cfg["watch"].get(key, True):
            continue
        pct = info["pct"]
        reset = info["resets_at"]
        s = state.get(key) or {"window": None, "notified": [], "last_pct": None}
        old_reset = parse_time(s.get("window"))
        notified = set(s.get("notified", []))

        new_window = False
        if old_reset and reset and (reset - old_reset).total_seconds() > 600:
            new_window = True  # reset time moved forward => new window
        elif old_reset and old_reset <= now and (reset is None or reset > old_reset):
            new_window = True  # previous window has expired
        elif s.get("last_pct") is not None and notified and pct < min(notified) - 10:
            new_window = True  # big drop in usage => it was reset

        if new_window:
            if notified and cfg.get("notify_on_reset", True):
                alerts.append({
                    "key": key, "kind": "reset", "pct": pct, "resets_at": reset,
                    "title": f"Claude {LIMIT_NAMES[key]} limit reset",
                    "body": f"You're back to {pct:.0f}% used. {cap(fmt_reset(reset, now))}.",
                    "urgency": "low",
                })
            notified = set()

        crossed = [t for t in thresholds if pct >= t and t not in notified]
        if crossed:
            top = max(crossed)
            if top >= 100 or pct >= 100:
                title = f"Claude {LIMIT_NAMES[key]} limit reached (100%)"
                body = f"You've used your {LIMIT_NAMES[key].lower()} limit. " \
                       f"{cap(fmt_reset(reset, now))}."
            else:
                title = f"Claude {LIMIT_NAMES[key]} limit at {pct:.0f}%"
                body = f"You've passed {top}% of your {LIMIT_NAMES[key].lower()} limit. " \
                       f"{cap(fmt_reset(reset, now))}."
            alerts.append({
                "key": key, "kind": "threshold", "threshold": top, "pct": pct,
                "resets_at": reset, "title": title, "body": body,
                "urgency": "critical" if top >= 90 else "normal",
            })
            notified.update(crossed)

        state[key] = {
            "window": reset.isoformat() if reset else (s.get("window") if not new_window else None),
            "notified": sorted(notified),
            "last_pct": pct,
        }
    return alerts


# --------------------------------------------------------------------------- #
# Notifications
# --------------------------------------------------------------------------- #

_notify_ready = None


VSCODE_EXT_MARK = "anthropic.claude-code"   # extension id in the bundled binary's path


def vscode_claude_pids() -> list[int]:
    """Claude Code processes started by the VS Code extension (also Cursor, VSCodium…)."""
    if IS_WIN or IS_MAC:
        try:
            import psutil  # type: ignore
        except ImportError:
            return []
        out, want = [], ("claude.exe" if IS_WIN else "claude")
        for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
            try:
                exe = (p.info.get("exe") or (p.info.get("cmdline") or [""])[0] or "").lower()
                if os.path.basename(exe) == want and VSCODE_EXT_MARK in exe:
                    out.append(p.info["pid"])
            except Exception:  # noqa: BLE001
                continue
        return out
    pids, me = [], os.getuid()
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            if d.stat().st_uid != me:
                continue
            argv0 = (d / "cmdline").read_bytes().split(b"\0")[0].decode(errors="replace")
        except OSError:
            continue
        if os.path.basename(argv0) != "claude":
            continue                     # only the Claude program itself, not shells mentioning it
        if VSCODE_EXT_MARK in argv0:
            pids.append(int(d.name))     # the extension's bundled claude binary
            continue
        try:
            env = (d / "environ").read_bytes()
        except OSError:
            continue
        if b"CLAUDE_CODE_ENTRYPOINT=claude-vscode" in env:
            pids.append(int(d.name))     # extension configured to use your installed claude
    return sorted(set(pids))


def restart_vscode_claude(pids: list[int] | None = None) -> int:
    """Stop VS Code's Claude processes so the extension starts them again with the new login."""
    import signal as _sig
    n = 0
    for pid in pids if pids is not None else vscode_claude_pids():
        try:
            if IS_WIN or IS_MAC:
                import psutil  # type: ignore
                psutil.Process(pid).terminate()
            else:
                os.kill(pid, _sig.SIGTERM)
            n += 1
        except Exception:  # noqa: BLE001
            pass
    return n


_live_notes: list = []   # keep notifications with buttons alive until clicked


NOTIFY_HOOK = None          # Windows app: callable(title, body, urgency, actions)


def notify_with_action(title: str, body: str, action_label: str, on_action,
                       urgency: str = "normal", more: list | None = None) -> None:
    """Notification with buttons (falls back to a plain one if buttons aren't supported).
    `more` = extra [(label, callback), ...] buttons."""
    if NOTIFY_HOOK:
        NOTIFY_HOOK(title, body, urgency, [(action_label, on_action)] + list(more or []))
        return
    try:
        import gi
        gi.require_version("Notify", "0.7")
        from gi.repository import Notify  # type: ignore
        from gi.repository import Gio  # type: ignore
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        has = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                            "NameHasOwner", GLib_variant("(s)", ("org.freedesktop.Notifications",)),
                            None, 0, 1000, None).unpack()[0]
        if not has:
            raise RuntimeError("no notification service")   # don't block waiting for one
        if not Notify.is_initted():
            Notify.init(APP_NAME)
        if "actions" in (Notify.get_server_caps() or []):
            n = Notify.Notification.new(title, body, "dialog-information")
            n.set_urgency({"low": 0, "normal": 1, "critical": 2}.get(urgency, 1))
            n.set_timeout(0)  # stay until answered
            n.add_action("go", action_label, lambda *_: on_action(), None)
            for i, (lbl, cb) in enumerate(more or []):
                n.add_action(f"b{i}", lbl, lambda *_a, cb=cb: cb(), None)
            n.connect("closed", lambda note: _live_notes.remove(note) if note in _live_notes else None)
            _live_notes.append(n)
            n.show()
            return
    except Exception:  # noqa: BLE001
        pass
    send_notification(title, body, urgency)


def send_notification(title: str, body: str, urgency: str = "normal",
                      icon: str | None = None) -> None:
    if NOTIFY_HOOK:
        NOTIFY_HOOK(title, body, urgency, [])
        return
    global _notify_ready
    icon = icon or "dialog-information"
    # 1) libnotify via GObject introspection
    try:
        import gi
        gi.require_version("Notify", "0.7")
        from gi.repository import Notify  # type: ignore
        if _notify_ready is None:
            _notify_ready = Notify.init(APP_NAME)
        if _notify_ready:
            n = Notify.Notification.new(title, body, icon)
            n.set_urgency({"low": 0, "normal": 1, "critical": 2}.get(urgency, 1))
            n.set_app_name(APP_NAME)
            n.show()
            return
    except Exception:  # noqa: BLE001
        pass
    # 2) notify-send command
    if shutil.which("notify-send"):
        try:
            subprocess.run(["notify-send", "-a", APP_NAME, "-u", urgency, "-i", icon,
                            title, body], check=False, timeout=5)
            return
        except Exception:  # noqa: BLE001
            pass
    # 3) last resort
    print(f"[notify] {title}: {body}")


# --------------------------------------------------------------------------- #
# Tray icons (generated SVG ring gauges)
# --------------------------------------------------------------------------- #

LIVE_DOT = None   # Claude Code status shown as a dot on the top-bar icon (set by the app)
LIVE_INFO = None  # {"state", "text"} for the meter's status chip (set by the app)


def make_icon(pct: float | None, level: str, dot: str | None = "") -> str:
    """Create (or reuse) a ring-gauge SVG icon and return its path. `dot` adds a small
    status dot (working / waiting / stuck / finished); "" = the current LIVE_DOT."""
    ICON_DIR.mkdir(parents=True, exist_ok=True)
    if dot == "":
        dot = LIVE_DOT
    step = None if pct is None else int(min(100, max(0, round(pct / 5) * 5)))
    name = f"cug-{level}-{'na' if step is None else step}" + (f"-{dot}" if dot else "")
    path = ICON_DIR / f"{name}.svg"
    if path.exists():
        return str(path)
    color = LEVEL_COLORS.get(level, LEVEL_COLORS["grey"])
    r = 9.0
    circ = 2 * 3.14159265 * r
    frac = 0 if step is None else step / 100
    dash = f"{circ * frac:.2f} {circ:.2f}"
    center = "?" if step is None else ("!" if step >= 100 else "")
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">
  <circle cx="12" cy="12" r="{r}" fill="none" stroke="#888888" stroke-opacity="0.45" stroke-width="3.2"/>
  <circle cx="12" cy="12" r="{r}" fill="none" stroke="{color}" stroke-width="3.2"
          stroke-linecap="round" stroke-dasharray="{dash}" transform="rotate(-90 12 12)"/>
  <circle cx="12" cy="12" r="3" fill="{color}"/>
  {"<text x='12' y='16' font-size='11' font-family='sans-serif' font-weight='bold' text-anchor='middle' fill='" + color + "'>" + center + "</text>" if center else ""}
</svg>"""
    if center:  # replace centre dot with the symbol
        svg = svg.replace(f'<circle cx="12" cy="12" r="3" fill="{color}"/>', "")
    if dot in bridge.COLORS and dot != "idle":
        svg = svg.replace("</svg>", f'  <circle cx="19" cy="19" r="4.6" fill="{bridge.COLORS[dot]}" '
                                    'stroke="#ffffff" stroke-width="1.4"/>\n</svg>')
    path.write_text(svg)
    return str(path)


# --------------------------------------------------------------------------- #
# Core monitor (GUI independent)
# --------------------------------------------------------------------------- #

class Monitor:
    def __init__(self):
        self.cfg = load_config()
        self.state = load_state()
        self.limits: dict = {}
        self.source: str | None = None
        self.error: UsageError | None = None
        self.last_ok: dt.datetime | None = None
        self.last_try: dt.datetime | None = None
        self.backoff = 1.0
        self.lock = threading.Lock()
        self._load_cached()

    def switch_mode(self, mode: str | None):
        """Load the cached numbers / alert history that belong to another account."""
        global CURRENT_MODE
        with self.lock:
            save_state(self.state)
            CURRENT_MODE = mode
            self.state = load_state()
            self.limits, self.source, self.last_ok, self.error = {}, None, None, None
            self.backoff = 1.0
            self._load_cached()

    def _load_cached(self):
        """Show the last known numbers immediately (e.g. after a restart or a 429)."""
        c = self.state.get("_last")
        if not c:
            return
        try:
            self.limits = parse_usage(c["raw"])
            self.source = c.get("source")
            self.last_ok = parse_time(c.get("time"))
            self.expire_stale()
        except Exception:  # noqa: BLE001
            self.limits = {}

    def reload_config(self):
        self.cfg = load_config()

    def check(self, notify: bool = True) -> list[dict]:
        with self.lock:
            self.last_try = dt.datetime.now(dt.timezone.utc)
            try:
                try:
                    accounts.sync_active()  # keep the saved copy of the live login fresh
                except Exception:  # noqa: BLE001
                    pass
                raw, source = fetch_usage(self.cfg, self.state)
                log(f"usage OK via {source}")
                limits = parse_usage(raw)
                if not limits:
                    raise UsageError("Response had no usage data (endpoint may have changed)")
            except UsageError as e:
                self.error = e
                log(f"usage check failed ({e.kind}): {e}")
                if e.kind == "rate_limit":
                    self.backoff = min(self.backoff * 2, 8)
                elif e.kind == "auth":
                    self.state.pop("_org_id", None)
                save_state(self.state)
                return []
            self.error = None
            self.backoff = 1.0
            self.limits = limits
            self.source = source
            self.last_ok = dt.datetime.now(dt.timezone.utc)
            self.state["_last"] = {"raw": raw, "source": source, "time": self.last_ok.isoformat()}
            alerts = compute_alerts(limits, self.state, self.cfg)
            save_state(self.state)
        if notify:
            for a in alerts:
                lvl = "green" if a["kind"] == "reset" else level_for(a["pct"])
                send_notification(a["title"], a["body"], a["urgency"],
                                  icon=make_icon(a["pct"], lvl))
        return alerts

    def expire_stale(self, now: dt.datetime | None = None) -> bool:
        """A limit whose reset time has passed is back to 0 % — even if we couldn't
        fetch fresh numbers yet (e.g. rate-limited, or the PC was asleep).
        Returns True if anything expired (caller should refresh soon)."""
        now = now or dt.datetime.now(dt.timezone.utc)
        changed = False
        for info in self.limits.values():
            r = info.get("resets_at")
            if r is not None and r <= now:
                info["pct"] = 0.0
                info["resets_at"] = None
                changed = True
        return changed

    def next_delay_seconds(self) -> float:
        base = self.cfg["interval_minutes"] * 60
        if self.error and self.error.kind == "rate_limit":
            # back off 2 → 4 → 8 → 15 min (never longer), or what the server asks (≤ 30 min)
            if self.error.retry_after and self.error.retry_after > 0:
                return min(max(120, self.error.retry_after), 1800)
            return min(60 * self.backoff * 2, 900)
        if self.error:
            return min(base, 300)  # other errors: retry within 5 min
        return base

    def summary_lines(self) -> list[str]:
        lines = []
        for key, info in self.limits.items():
            if not self.cfg["watch"].get(key, True):
                continue
            lines.append(f"{LIMIT_NAMES[key]}: {info['pct']:.0f}% · {fmt_reset(info['resets_at'])}")
        return lines


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def cli_once(as_json: bool) -> int:
    cfg = load_config()
    state = load_state()
    try:
        raw, source = fetch_usage(cfg, state)
    except UsageError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    save_state(state)
    if as_json:
        print(json.dumps(raw, indent=2))
        return 0
    limits = parse_usage(raw)
    print(f"Claude usage  (via {source})")
    print("-" * 64)
    for key, info in limits.items():
        print(f"{LIMIT_NAMES[key]:<22} {bar(info['pct'])} {info['pct']:5.1f}%   "
              f"{fmt_reset(info['resets_at'])}")
    if not limits:
        print("No usage data in the response.")
    return 0


def cli_diagnose() -> int:
    ok = lambda b: "OK " if b else "!! "  # noqa: E731
    print(f"Claude Usage Gadget {VERSION} by {DEVELOPER} — diagnostics\n")
    print(f"   session: {os.environ.get('XDG_SESSION_TYPE')}  desktop: "
          f"{os.environ.get('XDG_CURRENT_DESKTOP')}  python: {sys.version.split()[0]}")
    checks = []
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk  # noqa: F401
        checks.append(("GTK 3", True, ""))
    except Exception as e:  # noqa: BLE001
        checks.append(("GTK 3", False, str(e)))
        gi = None
    try:
        import cairo  # noqa: F401
        if gi:
            gi.require_foreign("cairo")
        checks.append(("Cairo for GTK (python3-gi-cairo)", True, ""))
    except Exception as e:  # noqa: BLE001
        checks.append(("Cairo for GTK (python3-gi-cairo)", False, str(e)))
    ind = False
    for name in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(name, "0.1")
            __import__("gi.repository." + name)
            ind = True
            break
        except Exception:  # noqa: BLE001
            pass
    checks.append(("Tray indicator library", ind, ""))
    try:
        import desktop_gadget  # noqa: F401
        checks.append(("desktop_gadget.py artwork module", True, ""))
    except Exception as e:  # noqa: BLE001
        checks.append(("desktop_gadget.py artwork module", False, str(e)))
    token, problem = read_claude_code_token()
    checks.append(("Claude Code login", bool(token) and not problem, problem or ""))
    checks.append(("claude.ai cookie set", bool(load_config().get("session_key")), "optional"))
    for name, good, note in checks:
        print(f"   {ok(good)} {name}" + (f"  ({note})" if note else ""))

    import fcntl
    running = False
    try:
        LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(LOCK_FILE, "a+") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(fh, fcntl.LOCK_UN)
            except OSError:
                running = True
    except OSError:
        pass
    print(f"   {'OK ' if running else '-- '} gadget process running: {running}")
    try:
        from gi.repository import Gio  # type: ignore
        es = shell_extension_status(Gio)
        print(f"   {'OK ' if es['active'] else '!! '} top-bar extension (click → meter): "
              + ("active" if es["active"] else es["why"]))
    except Exception as e:  # noqa: BLE001
        print(f"   !!  top-bar extension check failed: {e}")
    if shutil.which("gnome-extensions"):
        print(f"\n   Extension folder present: {SHELL_EXT_DIR.exists()}  ({SHELL_EXT_DIR})")
        out = subprocess.run(["gnome-extensions", "info", SHELL_EXT_UUID],
                             capture_output=True, text=True)
        print("   gnome-extensions info:\n      "
              + ((out.stdout or out.stderr).strip().replace("\n", "\n      ") or "(nothing)"))
        en = subprocess.run(["gsettings", "get", "org.gnome.shell", "enabled-extensions"],
                            capture_output=True, text=True).stdout
        print(f"   listed as enabled: {SHELL_EXT_UUID in en}")
        dis = subprocess.run(["gsettings", "get", "org.gnome.shell", "disable-user-extensions"],
                             capture_output=True, text=True).stdout.strip()
        print(f"   user extensions turned off globally: {dis}")
    if shutil.which("journalctl"):
        j = subprocess.run(["journalctl", "--user", "-b", "--no-pager", "-o", "cat",
                            "-g", "claude-usage", "-n", "8"], capture_output=True, text=True)
        txt = (j.stdout or "").strip()
        if txt:
            print("   GNOME Shell log lines about the extension:\n      "
                  + txt.replace("\n", "\n      "))
    print(f"   widget settings: {json.dumps(load_config().get('widget'))}")
    print(f"   user-agent: {claude_code_user_agent()}")
    print("\nOne usage check now:")
    rc = cli_once(False)
    if LOG_FILE.exists():
        print(f"\nLast lines of {LOG_FILE}:")
        print("".join(LOG_FILE.read_text(errors="replace").splitlines(True)[-25:]))
    return rc


def _poke_gadget(command: str) -> None:
    """Tell a running gadget to update right away (it would notice within 30 s anyway)."""
    try:
        from gi.repository import Gio, GLib  # type: ignore
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync(DBUS_NAME, DBUS_PATH, DBUS_NAME, "Command", GLib.Variant("(s)", (command,)),
                      None, 0, 2000, None)
    except Exception:  # noqa: BLE001
        pass


def logout_mode(mode: str) -> dict:
    """Log out of one account (shared by the window, the menu and the CLI)."""
    res = accounts.logout(mode, claude_exe())
    cfg = set_mode_setting(mode, "session_key", "")   # its claude.ai cookie goes too
    del cfg
    log(f"logged out of {mode} ({res['email']}); was active: {res['was_active']}")
    return res


def cli_update(install: bool) -> int:
    print(f"Claude Usage Gadget v{VERSION} — checking {updater.RELEASES_PAGE} …")
    try:
        rel = updater.check(VERSION, force=True)
    except updater.UpdateError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    if not rel:
        print(f"You're up to date (v{VERSION}).")
        return 0
    print(f"New version available: v{rel['version']}  ({rel['url']})")
    if rel["notes"]:
        print("\nWhat's new:\n" + "\n".join("  " + ln for ln in rel["notes"].splitlines()[:20]))
    if not install:
        print("\nInstall it with:  claude-usage-gadget --update")
        return 0
    try:
        src = updater.download(rel)
    except updater.UpdateError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    print("\nDownloaded and verified (SHA-256). Installing…")
    r = subprocess.run(["bash", str(src / "install.sh"), "--update"], cwd=str(src),
                       env=dict(os.environ, CUG_UPDATE_FROM=VERSION))
    return r.returncode


def cli_logout(mode: str) -> int:
    st = accounts.status()
    email = st["slots"].get(mode) or (st["live_email"] if st["active"] == mode else "")
    if not email and st["active"] != mode:
        print(f"No {mode_name(mode)} account is saved.")
        return 1
    active = st["active"] == mode
    print(f"Log out of {mode_name(mode)} ({email or 'unknown email'})?")
    print("  • its saved login is removed from this computer"
          + ("\n  • Claude Code (terminal + VS Code) is logged out — it's the active account"
             if active else ""))
    print("  • its name, wallpaper and other settings are kept")
    try:
        if input("Type y to log out: ").strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            return 1
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled.")
        return 1
    res = logout_mode(mode)
    print(f"Logged out of {mode_name(mode)}." + (" Claude Code is now logged out; run "
          "`claude auth login` or switch to your other account." if res["was_active"] else ""))
    _poke_gadget("mode-sync")
    return 0


def cli_claude_live(what: str) -> int:
    import hooks_setup
    cfg = load_config()
    if what in ("on", "off"):
        cfg.setdefault("claude_live", {})["enabled"] = what == "on"
        save_config(cfg)
        err = live.sync_hooks(cfg)
        if err:
            print(f"Error: {err}", file=sys.stderr)
            return 1
        print("Claude Code popups and status: " + ("on (hooks added to " if what == "on" else "off (hooks removed from ")
              + f"{models.settings_file()}). Restart open Claude Code sessions to pick it up.")
        _poke_gadget("mode-sync")
        return 0
    st = live.settings(cfg)
    print(f"Popups and status: {'on' if st['enabled'] else 'off' if st['enabled'] is False else 'not set up yet'}")
    print(f"Hooks in {models.settings_file()}: {'yes' if hooks_setup.installed() else 'no'}")
    print(f"Popup waits {st['timeout']} s, then Claude Code asks itself; 'stuck' after {st['stuck_minutes']} min")
    try:
        info = json.loads(bridge.bridge_file().read_text())
        print(f"Gadget listening: yes (127.0.0.1:{info['port']})")
    except (OSError, ValueError, KeyError):
        print("Gadget listening: no (start the gadget)")
    return 0


def cli_model(value: str) -> int:
    global CURRENT_MODE
    CURRENT_MODE = detect_mode()
    cfg = load_config()
    if value != "status":
        try:
            changed = set_active_model(value)
        except models.ModelError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
        where = f" ({mode_name(CURRENT_MODE)} mode)" if CURRENT_MODE else ""
        print(f"Claude Code model{where}: {models.label(value)}" + ("" if changed else " (already set)"))
        print("New chats in the terminal and VS Code use it; open chats keep theirs until /model.")
        _poke_gadget("mode-sync")
        return 0
    print(model_summary().replace("Model:", "Claude Code model now:"))
    for m in accounts.MODES:
        want = mode_cfg(cfg, m).get("model") or ""
        print(f"  {mode_name(m, cfg):<10} {models.label(want)}")
    if models.env_override():
        print(f"Note: ANTHROPIC_MODEL={models.env_override()} is set in this shell and wins over the setting.")
    print("Choices: " + ", ".join(v for v, _n, _d in models.CHOICES if v) + ", or a full model name")
    return 0


def cli_mode(mode: str | None, save: str | None) -> int:
    try:
        if save:
            live = accounts.live_login()
            accounts.save_slot(save, live)
            if save == "personal":
                capture_look_if_empty(save)
            print(f"Saved {accounts.email_of(live['account']) or 'current login'} as your "
                  f"{accounts.MODE_LABELS[save]} account.")
            _poke_gadget("mode-sync")
        if mode and mode != "status":
            res = accounts.switch_to(mode)
            changed_look = apply_mode_extras(mode)
            if changed_look:
                print("Changed: " + " and ".join(changed_look))
            if res["changed"]:
                print(f"Switched to {mode_name(mode)} mode: {res['email']}")
                print("Claude Code in the terminal and VS Code now use this account "
                      "(open chats switch on their next message).")
                if res.get("backup"):
                    print(f"Your previous unsaved login was backed up to {res['backup']}")
            else:
                print(f"Already in {accounts.MODE_LABELS[mode]} mode ({res['email']}).")
            _poke_gadget("mode-sync")
        st = accounts.status()
        if not save and (not mode or mode == "status"):
            cur = accounts.MODE_LABELS.get(st["active"] or "", "not a saved account")
            print(f"Current mode: {cur}  (Claude Code logged in as {st['live_email'] or '—'})")
            for m in accounts.MODES:
                print(f"  {accounts.MODE_LABELS[m]:<9} {st['slots'].get(m) or 'not set up'}")
        return 0
    except accounts.AccountError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1


def cli_set_cookie() -> int:
    print("Paste your claude.ai `sessionKey` cookie value (starts with sk-ant-sid…).")
    print("Find it in your browser: claude.ai → F12 → Application/Storage → Cookies → sessionKey")
    try:
        import getpass
        key = getpass.getpass("sessionKey: ").strip()
    except (EOFError, KeyboardInterrupt):
        return 1
    if not key:
        print("Nothing entered.")
        return 1
    cfg = load_config()
    store_session_key(cfg, key)
    save_config(cfg)
    st = load_state()
    st.pop("_org_id", None)
    save_state(st)
    print(f"Saved to {CONFIG_FILE} (permissions 600). Testing…")
    return cli_once(False)


# --------------------------------------------------------------------------- #
# GTK tray gadget
# --------------------------------------------------------------------------- #

class ThemeWatcher:
    """Works out light/dark from the config + desktop setting, and notices changes.

    "system" follows GNOME's Settings → Appearance → Style (org.gnome.desktop.interface
    color-scheme), falling back to the freedesktop portal (KDE, etc.) and the GTK theme
    name."""

    def __init__(self, Gio, GLib, on_change):
        self.Gio, self.GLib, self.on_change = Gio, GLib, on_change
        self.mode = "system"
        self.dark = False
        self._gs = None
        self._portal_sub = None
        try:
            src = Gio.SettingsSchemaSource.get_default()
            schema = src.lookup("org.gnome.desktop.interface", True) if src else None
            if schema:
                self._gs = Gio.Settings.new("org.gnome.desktop.interface")
                self._has_scheme = schema.has_key("color-scheme")
                self._gs.connect("changed", lambda *_: self.recompute())
        except Exception as e:  # noqa: BLE001
            log(f"theme: gsettings unavailable ({e})")
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            self._portal_sub = bus.signal_subscribe(
                "org.freedesktop.portal.Desktop", "org.freedesktop.portal.Settings",
                "SettingChanged", "/org/freedesktop/portal/desktop", None,
                Gio.DBusSignalFlags.NONE, lambda *_: self.recompute())
        except Exception:  # noqa: BLE001
            pass

    def system_dark(self) -> bool:
        if self._gs is not None:
            try:
                if getattr(self, "_has_scheme", False):
                    scheme = self._gs.get_string("color-scheme")
                    if scheme == "prefer-dark":
                        return True
                    if scheme == "prefer-light":
                        return False
                if "dark" in self._gs.get_string("gtk-theme").lower():
                    return True
                if getattr(self, "_has_scheme", False):
                    return False
            except Exception:  # noqa: BLE001
                pass
        try:  # freedesktop portal: 1 = prefer dark
            bus = self.Gio.bus_get_sync(self.Gio.BusType.SESSION, None)
            res = bus.call_sync("org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                                "org.freedesktop.portal.Settings", "ReadOne",
                                self.GLib.Variant("(ss)", ("org.freedesktop.appearance",
                                                           "color-scheme")),
                                None, 0, 1500, None)
            val = res.unpack()[0]
            return int(val) == 1
        except Exception:  # noqa: BLE001
            pass
        return ":dark" in os.environ.get("GTK_THEME", "").lower()

    def set_mode(self, mode: str):
        self.mode = mode if mode in ("system", "light", "dark") else "system"
        self.recompute(force=True)

    def recompute(self, force=False):
        dark = self.system_dark() if self.mode == "system" else (self.mode == "dark")
        if force or dark != self.dark:
            self.dark = dark
            self.on_change(dark)

    def describe(self) -> str:
        base = {"system": "System", "light": "Light", "dark": "Dark"}[self.mode]
        return f"{base} ({'dark' if self.dark else 'light'})" if self.mode == "system" else base


def pick_icon(names: list[str]) -> str:
    """First icon name the current icon theme has (falls back to the first)."""
    try:
        from gi.repository import Gtk  # type: ignore
        theme = Gtk.IconTheme.get_default()
        for n in names:
            if theme.has_icon(n):
                return n
    except Exception:  # noqa: BLE001
        pass
    return names[0]


SHELL_EXT_DIR = Path.home() / ".local" / "share" / "gnome-shell" / "extensions" / SHELL_EXT_UUID


def shell_extension_status(Gio) -> dict:
    """State of our GNOME Shell top-bar extension, with a human explanation."""
    st = {"active": False, "installed": SHELL_EXT_DIR.exists(), "gnome": False, "why": ""}
    if os.environ.get("CLAUDE_USAGE_FORCE_TRAY"):
        st["why"] = "disabled by CLAUDE_USAGE_FORCE_TRAY"
        return st
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        res = bus.call_sync("org.gnome.Shell.Extensions", "/org/gnome/Shell/Extensions",
                            "org.gnome.Shell.Extensions", "GetExtensionInfo",
                            GLib_variant("(s)", (SHELL_EXT_UUID,)), None, 0, 3000, None)
        st["gnome"] = True
        info = res.unpack()[0]
    except Exception:  # noqa: BLE001
        st["why"] = "not running GNOME Shell"
        return st
    state = float(info.get("state", 0)) if info else 0.0
    if state == 1.0:
        st["active"] = True
    elif not info:
        st["why"] = ("log out and back in once to load the top-bar meter"
                     if st["installed"] else "top-bar extension not installed — re-run install.sh")
    elif state == 2.0:
        st["why"] = "top-bar extension is turned off — enable it in the Extensions app"
    elif state == 3.0:
        st["why"] = "top-bar extension error: " + str(info.get("error", "unknown"))[:120]
    elif state == 4.0:
        st["why"] = "top-bar extension doesn't support this GNOME version"
    else:
        st["why"] = f"top-bar extension state {state:g} — try logging out and back in"
    return st


def shell_extension_active(Gio) -> bool:
    return shell_extension_status(Gio)["active"]


def GLib_variant(fmt, value):
    from gi.repository import GLib  # type: ignore
    return GLib.Variant(fmt, value)


def gadget_data(mon: "Monitor") -> dict:
    """Turn the monitor state into what the desktop artwork needs."""
    L = mon.limits
    watch = mon.cfg["watch"]

    def pct(k):
        return L[k]["pct"] if k in L and watch.get(k, True) else None

    third = ("Opus", pct("seven_day_opus"))
    if third[1] is None and pct("seven_day_sonnet") is not None:
        third = ("Sonnet", pct("seven_day_sonnet"))
    five = L.get("five_hour")
    footer = []
    if mon.last_ok:
        footer.append("updated " + mon.last_ok.astimezone().strftime("%H:%M"))
    if mon.error and L:
        footer.append(f"⚠ {mon.error}")
    footer.append("drag to move · right-click for menu")
    return {
        "gauge_pct": pct("five_hour"),
        "gauge_name": "5-hour",
        "gauge_reset": cap(fmt_reset(five["resets_at"])) if five else "",
        "tank_pct": pct("seven_day"),
        "pipes": [("5-hour", pct("five_hour")), ("Weekly", pct("seven_day")), third],
        "message": str(mon.error) if (mon.error and not L) else None,
        "footer": " · ".join(footer),
        "footer_short": footer[0] if mon.last_ok else "",
        "mode": ({"text": mode_name(CURRENT_MODE, mon.cfg).upper(),
                  "color": mode_color(CURRENT_MODE, mon.cfg)} if CURRENT_MODE else None),
        "claude": LIVE_INFO,
        "toggle": {"office": CURRENT_MODE == "office", "pcolor": mode_color("personal", mon.cfg),
                   "ocolor": mode_color("office", mon.cfg)},
    }


def run_gui() -> int:
    setup_logging()
    if not acquire_single_instance():
        log("Another copy of the gadget is already running — exiting.")
        send_notification(APP_NAME, "The gadget is already running (look in the top bar).", "low")
        return 0
    log(f"starting {APP_ID} {VERSION}; session={os.environ.get('XDG_SESSION_TYPE')} "
        f"desktop={os.environ.get('XDG_CURRENT_DESKTOP')}")
    pre = load_config()
    # GNOME on Wayland doesn't let apps place windows or keep them on the
    # desktop layer, so the gadget runs through XWayland where that works.
    if (pre["widget"].get("enabled") and os.environ.get("XDG_SESSION_TYPE") == "wayland"
            and "GDK_BACKEND" not in os.environ):
        os.environ["GDK_BACKEND"] = "x11"
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, Gdk, GLib, Gio  # type: ignore
    except (ImportError, ValueError) as e:
        print("GTK 3 for Python is missing. On Ubuntu run:\n"
              "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1 "
              f"gir1.2-notify-0.7\n({e})", file=sys.stderr)
        return 1

    AppIndicator = None
    for name in ("AyatanaAppIndicator3", "AppIndicator3"):
        try:
            gi.require_version(name, "0.1")
            AppIndicator = getattr(__import__("gi.repository", fromlist=[name]), name)
            break
        except (ValueError, ImportError, AttributeError):
            continue

    ensure_config_file()
    mon = Monitor()

    def safe_icon(win):
        # needs the SVG pixbuf loader (librsvg); a missing icon must never break the app
        try:
            win.set_icon_from_file(make_icon(50, "green"))
        except Exception:  # noqa: BLE001
            win.set_icon_name("utilities-system-monitor")

    class Gadget:
        def __init__(self):
            self.window = None
            self.timer = None
            self.busy = False
            self.status_icon = None

            self.ext_status = shell_extension_status(Gio)  # top-bar extension (click → meter)
            self.theme_radios = []      # every Theme submenu (tray + gadget) to keep in sync
            self.mode_menus = []        # every Mode submenu, kept in sync
            self.acct_dialog = None
            self.theme = ThemeWatcher(Gio, GLib, self.apply_theme)
            self.theme.set_mode(mon.cfg.get("theme", "system"))

            self.menu = Gtk.Menu()
            es = self.ext_status
            if es["gnome"] and not es["active"]:
                why = Gtk.MenuItem(label=f"⚠ Click-to-open meter inactive: {es['why']}"[:110])
                why.set_sensitive(False)
                self.menu.append(why)
                today = dt.date.today().isoformat()
                if mon.state.get("_ext_notice") != today:
                    mon.state["_ext_notice"] = today
                    save_state(mon.state)
                    GLib.timeout_add_seconds(4, lambda: send_notification(
                        "Claude Usage: top-bar meter not active yet",
                        es["why"][:1].upper() + es["why"][1:]
                        + ". Until then, use “Open usage panel…” in this menu.", "normal") or False)
            self.meter_item = self._add("Show meter", lambda *_: self.toggle_meter())
            self.panel_item = self._add("Actions bar…", lambda *_: self.toggle_popup())
            self.menu.append(Gtk.SeparatorMenuItem())
            self.header = Gtk.MenuItem(label="Claude usage — checking…")
            self.header.set_sensitive(False)
            self.menu.append(self.header)
            self.live_item = Gtk.MenuItem(label="⚪ Claude Code: no activity")
            self.live_item.set_submenu(Gtk.Menu())
            self.live_item.connect("select", lambda w: (w.set_label(self.live_label()),
                                                        w.set_submenu(self.live_menu())))
            self.menu.append(self.live_item)
            self.limit_items: list = []
            self.sep1 = Gtk.SeparatorMenuItem()
            self.menu.append(self.sep1)
            self.status_item = Gtk.MenuItem(label="")
            self.status_item.set_sensitive(False)
            self.menu.append(self.status_item)
            self.menu.append(Gtk.SeparatorMenuItem())
            self.details_item = self._add("Show details", lambda *_: self.show_window())
            self.widget_toggle = Gtk.CheckMenuItem(label="Show desktop gadget")
            self.widget_toggle.set_active(bool(mon.cfg["widget"].get("enabled", True)))
            self.widget_toggle.connect("toggled", lambda it: self.set_widget(it.get_active()))
            self.menu.append(self.widget_toggle)
            self._add("Bring gadget to front", lambda *_: self.front())
            self.desk_error = Gtk.MenuItem(label="")
            self.desk_error.set_sensitive(False)
            self.desk_error.set_no_show_all(True)
            self.menu.append(self.desk_error)
            self._add("Refresh now", lambda *_: self.refresh())
            self._add("Open claude.ai usage page", lambda *_: self.open_url(USAGE_PAGE))
            self.menu.append(Gtk.SeparatorMenuItem())
            self._add("Set claude.ai cookie…", lambda *_: self.cookie_dialog())
            self.menu.append(self.mode_menu_item())
            self.menu.append(self.settings_menu_item())
            self.menu.append(self.model_menu_item())
            self.menu.append(self.continue_menu_item())
            self.menu.append(self.update_menu_item())
            self.menu.append(self.about_menu_item())
            self.menu.append(self.theme_menu_item())
            self._add("Edit settings…", lambda *_: self.open_settings())
            self._add("Send test notification", lambda *_: send_notification(
                "Claude Usage gadget", "Notifications are working 👍", "normal",
                make_icon(42, "green")))
            self.menu.append(Gtk.SeparatorMenuItem())
            self._add("Quit", lambda *_: Gtk.main_quit())
            self.menu.show_all()

            self.popup = None
            self.state = ("Claude …", make_icon(None, "grey"))
            self.dbus_conn = None
            self.start_dbus()
            self.use_shell_ext = self.ext_status["active"]
            if self.use_shell_ext:
                log("GNOME top-bar extension is active: using it instead of the tray icon")
            else:
                log(f"top-bar extension not active: {self.ext_status['why']}")

            icon = make_icon(None, "grey")
            if self.use_shell_ext:
                self.ind = None
            elif AppIndicator:
                self.ind = AppIndicator.Indicator.new(
                    APP_ID, icon, AppIndicator.IndicatorCategory.APPLICATION_STATUS)
                self.ind.set_status(AppIndicator.IndicatorStatus.ACTIVE)
                self.ind.set_title(APP_NAME)
                self.ind.set_menu(self.menu)
                try:
                    # middle-click on the icon shows/hides the meter
                    self.ind.set_secondary_activate_target(self.meter_item)
                except Exception:  # noqa: BLE001
                    pass
            else:
                self.ind = None
                print("AppIndicator not available; using a fallback status icon. On GNOME install "
                      "gir1.2-ayatanaappindicator3-0.1 and the AppIndicator extension.",
                      file=sys.stderr)
                self.status_icon = Gtk.StatusIcon.new_from_file(icon)
                self.status_icon.set_tooltip_text(APP_NAME)
                self.status_icon.connect("activate", lambda *_: self.toggle_popup())
                self.status_icon.connect("popup-menu", lambda i, b, t: self.menu.popup(
                    None, None, Gtk.StatusIcon.position_menu, i, b, t))
                if not mon.cfg["widget"].get("enabled", True):
                    self.show_window()

            self.desk = None
            # The meter appears only when you click the top-bar icon
            # (set "show_at_login": true to have it on screen from the start).
            if mon.cfg["widget"].get("show_at_login", False):
                self.set_widget(True, save=False)
            else:
                cfg = load_config()
                cfg["widget"]["enabled"] = False
                save_config(cfg)
                mon.cfg["widget"]["enabled"] = False
                self.widget_toggle.set_active(False)

            GLib.timeout_add_seconds(30, self.tick)  # refresh countdowns in UI
            self.refresh()
            GLib.timeout_add_seconds(5, lambda: self.after_update_notice() or False)
            GLib.timeout_add_seconds(60, lambda: self.check_updates() and False)
            GLib.timeout_add_seconds(6 * 3600, lambda: self.check_updates())
            updater.cleanup_old()
            self.start_live()

        # ------------------------------------------------ Claude live: status + popups
        def start_live(self):
            self.live_windows = {}
            self.live_shown = None

            def notify(t, b, u, actions):
                if actions:
                    notify_with_action(t, b, actions[0][0][:1].upper() + actions[0][0][1:], actions[0][1], u)
                else:
                    send_notification(t, b, u)
            self.live = live.Live(mon.cfg, lambda fn: GLib.idle_add(lambda: fn() and False),
                                  self.show_request, self.close_request, self.on_live_changed, notify)
            try:
                self.live.start()
            except OSError as e:
                log(f"Claude live: bridge not started: {e}")
            err = live.sync_hooks(mon.cfg)
            if err:
                log(f"Claude live: hooks not updated: {err}")
            import atexit
            atexit.register(self.live.stop)
            GLib.timeout_add_seconds(15, lambda: self.live.tick() or True)
            if live.settings(mon.cfg)["enabled"] is None:
                GLib.timeout_add_seconds(8, lambda: self.offer_live() or False)
            self.on_live_changed()

        def show_request(self, p):
            win = (QuestionWindow if p.kind == "question" else ApprovalWindow)(self, p)
            self.live_windows[p.id] = win
            win.show_up()

        def close_request(self, p):
            win = self.live_windows.pop(p.id, None)
            if win:
                win.closed_elsewhere()

        def on_live_changed(self):
            global LIVE_DOT, LIVE_INFO
            on = bool(live.settings(mon.cfg)["enabled"])
            state, text_, n = self.live.tracker.overall()
            LIVE_DOT = state if on and state != "idle" else None
            LIVE_INFO = {"state": state, "text": text_ if n else "Claude Code: no activity"} if on else None
            shown = (LIVE_DOT, LIVE_INFO and LIVE_INFO["text"])
            if hasattr(self, "live_item"):
                self.live_item.set_label(self.live_label())
            if shown != self.live_shown:
                self.live_shown = shown
                self.update_ui()
                if self.desk:
                    self.desk.update_input_shape()

        def sync_from_cli(self):
            """The command line changed something: account, model or the live setting."""
            self.check_mode_change()
            cl = load_config().get("claude_live") or {}
            if cl != (mon.cfg.get("claude_live") or {}):
                mon.cfg["claude_live"] = dict(cl)
                self.live.reconfigure(mon.cfg)
                self.live_shown = None
                self.on_live_changed()

        def live_label(self) -> str:
            if not live.settings(mon.cfg)["enabled"]:
                return "Claude Code status & popups: off"
            state, text_, n = self.live.tracker.overall()
            dot = {"working": "🔵", "waiting": "🟠", "stuck": "🔴", "finished": "🟢"}.get(state, "⚪")
            return f"{dot} Claude: {text_}" if n else "⚪ Claude Code: no activity"

        def live_menu(self) -> "Gtk.Menu":
            menu = Gtk.Menu()
            on = bool(live.settings(mon.cfg)["enabled"])
            if on:
                snap = self.live.tracker.snapshot()
                if not snap:
                    it = Gtk.MenuItem(label="No Claude Code sessions right now")
                    it.set_sensitive(False)
                    menu.append(it)
                dots = {"working": "🔵", "waiting": "🟠", "stuck": "🔴", "finished": "🟢", "idle": "⚪"}
                for s in snap[:12]:
                    it = Gtk.MenuItem(label=f"{dots[s['state']]} {bridge.LABELS[s['state']]} · "
                                            f"{s['project']} — {s['detail']}"[:110])
                    it.set_tooltip_text(f"{s['cwd']}\nClick to open it in VS Code")
                    it.connect("activate", lambda *_, c=s["cwd"]: live.open_in_vscode(c))
                    menu.append(it)
                pend = [w for w in self.live_windows.values()]
                for w in pend:
                    it = Gtk.MenuItem(label=f"▶ Show: {w.v['title']} ({w.v['project']})"[:100])
                    it.connect("activate", lambda *_, w=w: w.present())
                    menu.append(it)
                menu.append(Gtk.SeparatorMenuItem())
            tog = Gtk.CheckMenuItem(label="Popups for Claude's questions and approvals, status light")
            tog.set_active(on)
            tog.connect("toggled", lambda w: self.set_live(w.get_active()))
            menu.append(tog)
            menu.show_all()
            return menu

        def live_menu_item(self):
            it = Gtk.MenuItem(label=self.live_label())
            it.set_submenu(self.live_menu())
            it.connect("select", lambda w: (w.set_label(self.live_label()),
                                            w.set_submenu(self.live_menu())))
            it.show()
            return it

        def set_live(self, on: bool):
            cfg = load_config()
            cl = cfg.setdefault("claude_live", {})
            if bool(cl.get("enabled")) == on and cl.get("enabled") is not None:
                return
            cl["enabled"] = on
            save_config(cfg)
            mon.cfg["claude_live"] = dict(cl)
            self.live.reconfigure(mon.cfg)
            err = live.sync_hooks(mon.cfg)
            if err:
                send_notification("Couldn't change Claude Code's settings", err, "normal")
            elif on:
                send_notification("Claude Code popups are on",
                                  "Questions and approvals from Claude Code now pop up here, and the "
                                  "top-bar icon and meter show working / needs you / finished / stuck. "
                                  "It starts with your next Claude Code session (restart open ones).",
                                  "normal")
            else:
                send_notification("Claude Code popups are off", "Claude Code asks in the terminal / "
                                  "VS Code again. Turn it back on from the menu any time.", "low")
            self.live_shown = None
            self.on_live_changed()

        def offer_live(self):
            d = Gtk.MessageDialog(message_type=Gtk.MessageType.QUESTION, buttons=Gtk.ButtonsType.NONE,
                                  text=f"New in {APP_NAME} {VERSION}: answer Claude from a popup")
            d.format_secondary_markup(
                "When Claude Code (terminal or VS Code) needs your OK or asks a question, a popup shows "
                "what it wants to do with <b>Approve</b>, <b>Always allow</b>, <b>Reject</b> and "
                "<b>Open in VS Code</b>. The top-bar icon and the meter show whether Claude is "
                "<b>working</b>, <b>needs you</b>, has <b>finished</b> or is <b>stuck</b>.\n\n"
                "This adds hooks to Claude Code's settings (<tt>~/.claude/settings.json</tt>); your own "
                "settings are kept. If you don't answer a popup within a minute, Claude Code asks you "
                "as usual. You can turn it off from the menu.")
            d.add_button("Not now", Gtk.ResponseType.NO)
            d.add_button("Turn on", Gtk.ResponseType.YES)
            d.set_default_response(Gtk.ResponseType.YES)
            d.set_keep_above(True)
            r = d.run()
            d.destroy()
            self.set_live(r == Gtk.ResponseType.YES)

        def set_widget(self, on: bool, save: bool = True):
            if on:
                if self.desk is None:
                    try:
                        self.desk = DesktopWidget(self)
                    except Exception as e:  # noqa: BLE001
                        import traceback
                        log("Desktop gadget failed to start:\n" + traceback.format_exc())
                        self.desk = None
                        self.desk_error.set_label(f"⚠ Gadget error: {e}"[:90])
                        self.desk_error.show()
                        send_notification("Claude Usage: desktop gadget failed",
                                          f"{e}\nRun: claude-usage-gadget --diagnose", "normal")
                        return
                self.desk.show()
            elif self.desk:
                self.desk.hide()
            if self.widget_toggle.get_active() != on:
                self.widget_toggle.set_active(on)
            self.update_meter_item()
            if save:
                cfg = load_config()
                cfg["widget"]["enabled"] = on
                save_config(cfg)
                mon.cfg["widget"]["enabled"] = on

        # ---- Personal / Office mode ----------------------------------------
        def set_mode(self, mode):
            prev = CURRENT_MODE
            try:
                res = accounts.switch_to(mode)
            except accounts.AccountError as e:
                log(f"mode switch to {mode} failed: {e}")
                send_notification("Claude Usage: can't switch yet", str(e), "normal")
                self.accounts_dialog()
                return
            except Exception as e:  # noqa: BLE001
                log(f"mode switch error: {e}")
                send_notification("Claude Usage: switch failed", str(e), "critical")
                return
            mon.cfg = load_config()
            mon.switch_mode(mode)
            changed_look = apply_mode_extras(mode, mon.cfg)
            self.sync_mode_menus()
            self.update_ui()
            self.refresh()
            if res["changed"] or changed_look:
                body = (f"{res['email'] or 'Account'} is now used by Claude Code in the terminal "
                        "and by new VS Code chats.")
                if changed_look:
                    body += " Changed: " + " and ".join(changed_look) + "."
                if res.get("backup"):
                    body += " Your previous, unsaved login was backed up."
                send_notification(f"Claude: {mode_icon(mode)} {mode_name(mode)} mode", body,
                                  "normal", icon=make_icon(50, "green"))
                log(f"switched to {mode} ({res['email']}); look: {changed_look}")
            if res["changed"]:
                self._last_switch = (time.time(), mode, prev)
                GLib.timeout_add_seconds(2, lambda: self.handle_vscode(mode) or False)
                GLib.timeout_add_seconds(4, lambda: self.offer_continue(mode) or False)

        def handle_vscode(self, mode):
            """VS Code keeps the account its Claude chat started with: offer a restart."""
            pids = vscode_claude_pids()
            if not pids:
                return
            policy = load_config().get("vscode_on_switch", "ask")  # "ask" | "restart" | "ignore"
            name = f"{mode_icon(mode)} {mode_name(mode)}"
            if policy == "restart":
                n = restart_vscode_claude(pids)
                send_notification("VS Code Claude restarted",
                                  f"Closed {n} Claude chat process(es) so VS Code uses {name}. "
                                  "Send your next message (or reopen the chat) to continue.", "low")
            elif policy == "ask":
                notify_with_action(
                    "VS Code is still using your previous account",
                    f"{len(pids)} Claude chat(s) in VS Code started before the switch. Restart "
                    f"them to use {name} — or reload VS Code (Ctrl+Shift+P → Reload Window).",
                    "Restart VS Code's Claude",
                    lambda: send_notification(
                        "VS Code Claude restarted",
                        f"Closed {restart_vscode_claude()} process(es). Reopen or continue the chat "
                        f"in VS Code and it will use {name}.", "low"))

        def toggle_mode(self):
            self.set_mode("office" if CURRENT_MODE == "personal" else "personal")

        def check_mode_change(self, refresh=True):
            m = detect_mode()
            if m != CURRENT_MODE:
                log(f"active account changed outside the gadget: {CURRENT_MODE} -> {m}")
                ls = getattr(self, "_last_switch", None)
                if ls and time.time() - ls[0] < 3600 and m == ls[2] and ls[2] is not None \
                        and vscode_claude_pids():
                    # an open VS Code chat wrote its old login back over our switch
                    target = ls[1]
                    notify_with_action(
                        "VS Code switched Claude back",
                        f"An open VS Code chat put your {mode_name(m)} login back. Restart VS Code's "
                        f"Claude and switch to {mode_name(target)} again?",
                        f"Restart & switch to {mode_name(target)}",
                        lambda: (restart_vscode_claude(),
                                 GLib.timeout_add(800, lambda: self.set_mode(target) or False)),
                        "critical")
                mon.switch_mode(m)
                self.sync_mode_menus()
                if refresh and not self.busy:
                    self.refresh()
                elif not self.busy:
                    GLib.timeout_add_seconds(2, lambda: self.refresh() or False)

        def mode_menu_item(self):
            """A check item that works like the toggle: on = Office, off = Personal."""
            it = Gtk.CheckMenuItem(label="")
            it.connect("toggled", self._on_mode_item)
            it.show()
            self.mode_menus.append(it)
            self.sync_mode_menus()
            return it

        def model_menu(self) -> "Gtk.Menu":
            """Radio list of Claude models; picking one switches Claude Code now and is
            remembered for the active mode."""
            menu = Gtk.Menu()
            cur = models.current() or "default"
            group = None
            for val, name, desc in models.CHOICES:
                if not val:
                    continue
                it = Gtk.RadioMenuItem.new_with_label_from_widget(group, f"{name} — {desc}")
                group = it
                it.set_active(val == cur)
                it.connect("toggled", lambda w, v=val: w.get_active() and self.pick_model(v))
                menu.append(it)
            if cur not in [v for v, _n, _d in models.CHOICES]:
                it = Gtk.RadioMenuItem.new_with_label_from_widget(group, cur)
                it.set_active(True)
                menu.append(it)
            menu.append(Gtk.SeparatorMenuItem())
            more = Gtk.MenuItem(label="Model per account / other name…")
            more.connect("activate", lambda *_: self.accounts_dialog())
            menu.append(more)
            menu.show_all()
            return menu

        def model_menu_item(self):
            it = Gtk.MenuItem(label=model_summary())
            it.set_submenu(self.model_menu())
            it.connect("select", lambda w: (w.set_label(model_summary()),
                                            w.set_submenu(self.model_menu())))
            it.show()
            return it

        def pick_model(self, value):
            try:
                changed = set_active_model(value)
            except models.ModelError as e:
                send_notification("Couldn't change the Claude model", str(e), "normal")
                return
            if changed:
                where = f" for {mode_name(CURRENT_MODE)}" if CURRENT_MODE else ""
                send_notification("Claude model changed",
                                  f"New Claude Code chats{where} use {models.label(value)} "
                                  "(terminal and VS Code). Open chats keep their model until you "
                                  "start a new one or type /model.", "low")
                log(f"model -> {value}")

        def settings_menu_item(self):
            it = Gtk.MenuItem(label="Personal / Office settings…")
            it.connect("activate", lambda *_: self.accounts_dialog())
            it.show()
            return it

        # ---- updates (GitHub Releases) -----------------------------------
        def update_menu_item(self):
            it = Gtk.MenuItem(label="Check for updates…")
            it.connect("activate", lambda *_: self.check_updates(manual=True))
            it.show()
            return it

        def check_updates(self, manual=False):
            if not manual and not load_config().get("check_updates", True):
                return True

            def work():
                try:
                    rel = updater.check(VERSION, force=manual)
                    GLib.idle_add(lambda: self._update_result(rel, None, manual) or False)
                except updater.UpdateError as e:
                    msg = str(e)
                    GLib.idle_add(lambda: self._update_result(None, msg, manual) or False)
            threading.Thread(target=work, daemon=True).start()
            return True  # keep the daily timer

        def _update_result(self, rel, err, manual):
            if err:
                log(f"update check: {err}")
                if manual:
                    send_notification("Couldn't check for updates", err, "normal")
                return
            if not rel:
                if manual:
                    send_notification("Claude Usage Gadget is up to date",
                                      f"You have the latest version, v{VERSION}.", "low")
                return
            log(f"update available: {rel['version']}")
            notify_with_action(
                f"Claude Usage Gadget v{rel['version']} is available",
                (updater.short_notes(rel["notes"]) or "A new version is ready.")
                + f"\nYou have v{VERSION}.",
                "Update now", lambda: self.install_update(rel),
                more=[("What's new", lambda: self.open_url(rel["url"])),
                      ("Skip this version", lambda: updater.skip(rel["version"]))])

        def install_update(self, rel):
            send_notification(f"Updating to v{rel['version']}…",
                              "Downloading and checking the update. The gadget restarts by itself.",
                              "low")

            def work():
                try:
                    src = updater.download(rel)
                    log(f"update v{rel['version']} downloaded and verified: {src}")
                    updater.apply(src, VERSION)
                except updater.UpdateError as e:
                    msg = str(e)
                    GLib.idle_add(lambda: send_notification("Update failed", msg,
                                                            "normal") or False)
            threading.Thread(target=work, daemon=True).start()

        def after_update_notice(self):
            f = XDG_CACHE / APP_ID / "update-result.json"
            try:
                res = json.loads(f.read_text())
                f.unlink()
            except (OSError, json.JSONDecodeError):
                return
            if res.get("error"):
                send_notification("Update didn't finish", res["error"], "critical")
                return
            body = f"You're now on v{res.get('to', VERSION)} (was v{res.get('from') or '?'})."
            if res.get("relogin"):
                body += " The top-bar button changed: log out and back in once to load it."
            notify_with_action(f"Claude Usage Gadget updated to v{res.get('to', VERSION)}", body,
                               "What's new", lambda: self.open_url(
                                   f"{updater.RELEASES_PAGE}/tag/v{res.get('to', VERSION)}"))

        def about_menu_item(self):
            it = Gtk.MenuItem(label=f"About Claude Usage Gadget (v{VERSION})")
            it.connect("activate", lambda *_: self.about())
            it.show()
            return it

        def about(self):
            d = Gtk.AboutDialog()
            d.set_program_name("Claude Usage Gadget")
            d.set_version(f"Version {VERSION}")
            d.set_authors([f"{DEVELOPER} ({DEVELOPER_URL.replace('https://', '')})"])
            d.set_website(f"https://github.com/{updater.REPO}")
            d.set_website_label("Project on GitHub")
            d.set_license_type(Gtk.License.MIT_X11)
            upd = d.add_button("Check for updates", 1)
            upd.connect("clicked", lambda *_: self.check_updates(manual=True))
            d.set_copyright(COPYRIGHT)
            d.set_comments("Your Claude plan limits on the Linux desktop: a live fuel-gauge meter, "
                           "alerts at the limits you choose, and one-flip Personal ⇄ Office "
                           "switching for Claude Code and VS Code.\n\n"
                           f"Developed by {DEVELOPER}.")
            d.set_keep_above(True)
            try:
                from gi.repository import GdkPixbuf  # type: ignore
                d.set_logo(GdkPixbuf.Pixbuf.new_from_file_at_size(make_icon(60, "green"), 96, 96))
            except Exception:  # noqa: BLE001
                d.set_logo_icon_name("utilities-system-monitor")
            d.connect("response", lambda dlg, r: None if r == 1 else dlg.destroy())
            d.show()

        def logout(self, mode, parent=None):
            st = accounts.status()
            email = st["slots"].get(mode) or (st["live_email"] if st["active"] == mode else "")
            active = st["active"] == mode
            text = (f"Log out of {mode_icon(mode)} {mode_name(mode)}"
                    + (f" ({email})" if email else "") + "?")
            sec = ("Its saved login is removed from this computer."
                   + (" Claude Code in the terminal and VS Code will be logged out, because this "
                      "is the account they're using now." if active else "")
                   + " Its name, wallpaper and other settings are kept, so you can log in again "
                     "later with “Save current login here”.")
            md = Gtk.MessageDialog(transient_for=parent, flags=0,
                                   message_type=Gtk.MessageType.WARNING,
                                   buttons=Gtk.ButtonsType.NONE, text=text)
            md.format_secondary_text(sec)
            md.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Log out", Gtk.ResponseType.OK)
            md.get_widget_for_response(Gtk.ResponseType.OK).get_style_context().add_class(
                "destructive-action")
            md.set_keep_above(True)
            r = md.run()
            md.destroy()
            if r != Gtk.ResponseType.OK:
                return False
            try:
                res = logout_mode(mode)
            except accounts.AccountError as e:
                send_notification("Claude Usage", str(e), "normal")
                return False
            mon.cfg = load_config()
            self.check_mode_change()
            self.sync_mode_menus()
            msg = f"{res['email'] or mode_name(mode)} was removed from this computer."
            if res["was_active"]:
                msg += (" Claude Code is now logged out: switch to your other account, or run "
                        "`claude auth login`.")
                GLib.timeout_add_seconds(2, lambda: self.handle_vscode(mode) or False)
            send_notification(f"Logged out of {mode_name(mode)}", msg, "normal")
            return True

        def continue_menu_item(self):
            it = Gtk.MenuItem(label="Continue a Claude Code chat…")
            it.connect("activate", lambda *_: self.continue_dialog())
            it.show()
            return it

        def _on_mode_item(self, it):
            if getattr(self, "_mode_syncing", False):
                return
            want = "office" if it.get_active() else "personal"
            self.sync_mode_menus()          # truth comes from the login files
            if want != CURRENT_MODE:
                GLib.idle_add(lambda: self.set_mode(want) or False)

        def sync_mode_menus(self):
            self._mode_syncing = True
            cfg = load_config()
            for it in self.mode_menus:
                it.set_label(f"{mode_icon('office', cfg)} {mode_name('office', cfg)} mode "
                             f"(off = {mode_icon('personal', cfg)} {mode_name('personal', cfg)})")
                it.set_active(CURRENT_MODE == "office")
            self._mode_syncing = False
            if getattr(self, "popup", None):
                self.popup.sync_buttons()
            if getattr(self, "desk", None):
                self.desk.win.queue_draw()

        def continue_dialog(self):
            if getattr(self, "cont_dialog", None) is None:
                self.cont_dialog = ContinueDialog(self)
            self.cont_dialog.show()

        def offer_continue(self, mode):
            if not load_config().get("offer_continue_on_switch", True):
                return
            recent = [x for x in sessions.recent_sessions(3) if time.time() - x["mtime"] < 3 * 3600]
            if not recent:
                return
            sess = recent[0]
            name = f"{mode_icon(mode)} {mode_name(mode)}"
            notify_with_action(
                f"Continue your last chat as {name}?",
                f"“{sess['title']}” — {os.path.basename(sess['cwd'])}, {sessions.ago(sess['mtime'])}. "
                "Opens it in a terminal with this account. More chats: actions bar → chat icon.",
                "Continue chat",
                lambda: open_resume_terminal(sess) or send_notification(
                    "Couldn't continue the chat", "Its folder no longer exists or no terminal "
                    "was found.", "normal"))

        def accounts_dialog(self):
            if self.acct_dialog is None:
                self.acct_dialog = AccountsDialog(self)
            self.acct_dialog.show()

        # ---- theme (system / light / dark) --------------------------------
        def apply_theme(self, dark):
            try:
                import desktop_gadget
                desktop_gadget.set_theme(dark)
            except Exception as e:  # noqa: BLE001
                log(f"theme: artwork module unavailable ({e})")
            settings = Gtk.Settings.get_default()
            if settings is not None:
                settings.set_property("gtk-application-prefer-dark-theme", bool(dark))
            if getattr(self, "popup", None):
                self.popup.restyle()
            if getattr(self, "desk", None):
                self.desk.win.queue_draw()
            if getattr(self, "window", None) and self.window.get_visible():
                self.fill_window()
            log(f"theme: {'dark' if dark else 'light'} (mode {self.theme.mode if hasattr(self, 'theme') else '?'})")

        def set_theme_mode(self, mode):
            cfg = load_config()
            cfg["theme"] = mode
            save_config(cfg)
            mon.cfg["theme"] = mode
            self.theme.set_mode(mode)
            self.sync_theme_menus()

        def theme_menu_item(self):
            """A 'Theme' submenu with System / Light / Dark radio items."""
            item = Gtk.MenuItem(label="Theme")
            sub = Gtk.Menu()
            group, radios = None, {}
            for mode, label in (("system", "System (follow Ubuntu)"), ("light", "Light"),
                                ("dark", "Dark")):
                r = Gtk.RadioMenuItem.new_with_label_from_widget(group, label)
                group = group or r
                r.set_active(self.theme.mode == mode)
                r.connect("toggled", self._on_theme_radio, mode)
                sub.append(r)
                radios[mode] = r
            item.set_submenu(sub)
            item.show_all()
            self.theme_radios.append(radios)
            return item

        def _on_theme_radio(self, r, mode):
            if r.get_active() and not getattr(self, "_theme_syncing", False) \
                    and mode != self.theme.mode:
                self.set_theme_mode(mode)

        def sync_theme_menus(self):
            self._theme_syncing = True
            for radios in self.theme_radios:
                radios[self.theme.mode].set_active(True)
            self._theme_syncing = False
            if getattr(self, "popup", None):
                self.popup.restyle()

        def cycle_theme(self):
            order = ["system", "light", "dark"]
            self.set_theme_mode(order[(order.index(self.theme.mode) + 1) % 3])

        # ---- D-Bus (GNOME top-bar extension) ------------------------------
        def start_dbus(self):
            node = Gio.DBusNodeInfo.new_for_xml(DBUS_XML)

            def on_call(conn, sender, path, iface, method, params, inv):
                args = params.unpack()
                if method == "GetState":
                    inv.return_value(GLib.Variant("(ss)", self.state))
                    return
                inv.return_value(None)
                if method == "TogglePopup":      # left click on the top-bar icon
                    GLib.idle_add(lambda: self.toggle_meter() or False)
                elif method == "TogglePanel":    # right click: icon-button bar
                    GLib.idle_add(lambda: self.toggle_popup(*args) or False)
                elif method == "Command":
                    GLib.idle_add(lambda: self.command(args[0]) or False)

            def on_bus(conn, name):
                try:
                    conn.register_object(DBUS_PATH, node.interfaces[0], on_call, None, None)
                    self.dbus_conn = conn
                except Exception as e:  # noqa: BLE001
                    log(f"D-Bus export failed: {e}")

            self._bus_id = Gio.bus_own_name(Gio.BusType.SESSION, DBUS_NAME,
                                            Gio.BusNameOwnerFlags.NONE, on_bus, None,
                                            lambda *_: log("D-Bus name not acquired"))

        def emit_state(self, label, icon):
            self.state = (label, icon)
            if self.dbus_conn:
                try:
                    self.dbus_conn.emit_signal(None, DBUS_PATH, DBUS_NAME, "StateChanged",
                                               GLib.Variant("(ss)", self.state))
                except Exception as e:  # noqa: BLE001
                    log(f"D-Bus signal failed: {e}")

        def command(self, name):
            actions = {
                "refresh": self.refresh, "details": self.show_window,
                "gadget-on": lambda: self.set_widget(True),
                "gadget-off": lambda: self.set_widget(False),
                "front": self.front, "usage-page": lambda: self.open_url(USAGE_PAGE),
                "toggle-meter": self.toggle_meter, "panel": self.toggle_popup,
                "cookie": self.cookie_dialog, "settings": self.open_settings,
                "theme-system": lambda: self.set_theme_mode("system"),
                "theme-light": lambda: self.set_theme_mode("light"),
                "theme-dark": lambda: self.set_theme_mode("dark"),
                "theme-cycle": self.cycle_theme,
                "mode-personal": lambda: self.set_mode("personal"),
                "mode-office": lambda: self.set_mode("office"),
                "mode-toggle": self.toggle_mode,
                "mode-sync": self.sync_from_cli,
                "live-on": lambda: self.set_live(True),
                "live-off": lambda: self.set_live(False),
                "accounts": self.accounts_dialog,
                "continue": self.continue_dialog,
                "about": self.about,
                "check-updates": lambda: self.check_updates(manual=True),
                "logout-personal": lambda: self.logout("personal"),
                "logout-office": lambda: self.logout("office"),
                "quit": Gtk.main_quit,
            }
            fn = actions.get(name)
            if fn:
                fn()

        def meter_visible(self) -> bool:
            return bool(self.desk and self.desk.win.get_visible())

        def toggle_meter(self):
            """Top-bar click: show the meter (in front, at its saved spot) / hide it."""
            if self.popup and self.popup.win.get_visible():
                self.popup.hide()
            self.set_widget(not self.meter_visible())
            if self.meter_visible():
                self.desk.bring_to_front()
            self.update_meter_item()

        def update_meter_item(self):
            if getattr(self, "meter_item", None):
                self.meter_item.set_label("Hide meter" if self.meter_visible() else "Show meter")

        def toggle_popup(self, x_right=-1, y_bottom=-1, stage_w=0):
            if self.popup is None:
                try:
                    self.popup = UsagePopup(self)
                except Exception:  # noqa: BLE001
                    import traceback
                    log("Usage panel failed:\n" + traceback.format_exc())
                    self.show_window()
                    return
            self.popup.toggle(x_right, stage_w)

        def front(self):
            if not self.desk:
                self.set_widget(True)
            if self.desk:
                self.desk.bring_to_front()

        def _add(self, label, cb):
            it = Gtk.MenuItem(label=label)
            it.connect("activate", cb)
            self.menu.append(it)
            return it

        # ---- polling ------------------------------------------------------
        def refresh(self):
            if self.busy:
                return
            self.busy = True
            if self.timer:
                GLib.source_remove(self.timer)
                self.timer = None
            mon.reload_config()

            def work():
                try:
                    mon.check(notify=True)
                finally:
                    GLib.idle_add(self.after_check)
            threading.Thread(target=work, daemon=True).start()

        def after_check(self):
            self.busy = False
            self.update_ui()
            delay = int(mon.next_delay_seconds())
            self.timer = GLib.timeout_add_seconds(delay, self._timer_fire)
            return False

        def _timer_fire(self):
            self.timer = None
            self.refresh()
            return False

        def tick(self):
            self.update_ui()
            return True

        # ---- UI -----------------------------------------------------------
        def update_ui(self):
            self.check_mode_change(refresh=False)
            if mon.expire_stale():
                # a window just ended: show 0 % now and fetch real numbers soon
                if not self.busy and not (mon.error and mon.error.kind == "rate_limit"):
                    GLib.timeout_add_seconds(20, lambda: self.refresh() or False)
            key, pct = panel_value(mon.limits, mon.cfg)
            if mon.error and not mon.limits:
                icon = make_icon(None, "grey")
                label = "Claude ?"
                header = f"⚠ {mon.error}"
            elif pct is None:
                icon = make_icon(None, "grey")
                label = "Claude …"
                header = "Claude usage — checking…"
            else:
                icon = make_icon(pct, level_for(pct))
                label = f"{mode_badge()}{SHORT_NAMES.get(key, '')} {pct:.0f}%"
                header = f"Claude usage (via {mon.source})"

            # limit lines
            for it in self.limit_items:
                self.menu.remove(it)
            self.limit_items = []
            pos = 4 + (1 if (self.ext_status["gnome"] and not self.ext_status["active"]) else 0)
            for line in mon.summary_lines():
                it = Gtk.MenuItem(label=line)
                it.connect("activate", lambda *_: self.show_window())
                self.menu.insert(it, pos)
                it.show()
                self.limit_items.append(it)
                pos += 1
            self.header.set_label(header)

            status = []
            if mon.last_ok:
                status.append("Updated " + mon.last_ok.astimezone().strftime("%H:%M"))
            if mon.error and mon.limits:
                status.append(f"⚠ {mon.error}")
            nxt = int(mon.next_delay_seconds() // 60)
            status.append(f"checks every {nxt} min")
            self.status_item.set_label(" · ".join(status))

            self.emit_state(label if mon.cfg.get("show_label", True) else "", icon)
            if self.popup:
                self.popup.update_status()
            if self.ind:
                self.ind.set_icon_full(icon, label)
                self.ind.set_label(label if mon.cfg.get("show_label", True) else "", "Claude 100%")
            elif self.status_icon:
                self.status_icon.set_from_file(icon)
                self.status_icon.set_tooltip_text("\n".join([header] + mon.summary_lines()))

            if self.window and self.window.get_visible():
                self.fill_window()

        def show_window(self):
            if not self.window:
                self.window = Gtk.Window(title=APP_NAME)
                self.window.set_default_size(420, -1)
                self.window.set_border_width(16)
                self.window.set_resizable(False)
                safe_icon(self.window)
                self.window.connect("delete-event", lambda w, e: w.hide() or True)
                self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
                self.window.add(self.box)
            self.fill_window()
            self.window.show_all()
            self.window.present()

        def fill_window(self):
            for c in self.box.get_children():
                self.box.remove(c)
            title = Gtk.Label(xalign=0)
            title.set_markup("<b><big>Claude usage limits</big></b>")
            self.box.pack_start(title, False, False, 0)

            if mon.error and not mon.limits:
                err = Gtk.Label(label=str(mon.error), xalign=0)
                err.set_line_wrap(True)
                self.box.pack_start(err, False, False, 0)
                hint = Gtk.Label(xalign=0)
                hint.set_line_wrap(True)
                hint.set_markup("<small>Log in to Claude Code by running <tt>claude</tt> in a "
                                "terminal, or use <i>Set claude.ai cookie…</i> from the tray "
                                "menu.</small>")
                self.box.pack_start(hint, False, False, 0)

            for key, info in mon.limits.items():
                if not mon.cfg["watch"].get(key, True):
                    continue
                pct = info["pct"]
                row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                top = Gtk.Box(spacing=8)
                name = Gtk.Label(xalign=0)
                name.set_markup(f"<b>{LIMIT_NAMES[key]}</b>")
                val = Gtk.Label(xalign=1)
                val.set_markup(f"<span foreground='{LEVEL_COLORS[level_for(pct)]}'>"
                               f"<b>{pct:.0f}%</b></span>")
                top.pack_start(name, True, True, 0)
                top.pack_end(val, False, False, 0)
                pb = Gtk.ProgressBar()
                pb.set_fraction(min(pct, 100) / 100)
                sub = Gtk.Label(xalign=0)
                sub.set_markup(f"<small>{cap(fmt_reset(info['resets_at']))}</small>")
                row.pack_start(top, False, False, 0)
                row.pack_start(pb, False, False, 0)
                row.pack_start(sub, False, False, 0)
                self.box.pack_start(row, False, False, 4)

            foot = Gtk.Label(xalign=0)
            bits = []
            if mon.last_ok:
                bits.append("Updated " + mon.last_ok.astimezone().strftime("%H:%M:%S"))
            if mon.error and mon.limits:
                bits.append(f"⚠ {mon.error}")
            bits.append("alerts at " + ", ".join(f"{t}%" for t in mon.cfg["thresholds"]))
            bits.append(f"v{VERSION} · by {DEVELOPER}")
            foot.set_markup(f"<small>{GLib.markup_escape_text(' · '.join(bits))}</small>")
            foot.set_line_wrap(True)
            self.box.pack_start(foot, False, False, 0)

            btns = Gtk.Box(spacing=8)
            b1 = Gtk.Button(label="Refresh")
            b1.connect("clicked", lambda *_: self.refresh())
            b2 = Gtk.Button(label="Open usage page")
            b2.connect("clicked", lambda *_: self.open_url(USAGE_PAGE))
            btns.pack_end(b1, False, False, 0)
            btns.pack_end(b2, False, False, 0)
            self.box.pack_start(btns, False, False, 4)
            self.box.show_all()

        def cookie_dialog(self):
            d = Gtk.Dialog(title="Set claude.ai cookie", flags=0)
            d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.OK)
            d.set_default_response(Gtk.ResponseType.OK)
            area = d.get_content_area()
            area.set_border_width(12)
            area.set_spacing(8)
            lbl = Gtk.Label(xalign=0)
            lbl.set_line_wrap(True)
            lbl.set_markup("Only needed if you don't use Claude Code.\n\n"
                           "1. Open <b>claude.ai</b> in your browser and log in\n"
                           "2. Press <b>F12</b> → <i>Application</i> (Chrome) or <i>Storage</i> "
                           "(Firefox) → <i>Cookies</i> → https://claude.ai\n"
                           "3. Copy the value of <b>sessionKey</b> and paste it below\n\n"
                           "<small>It's stored only in ~/.config/claude-usage-gadget/config.json "
                           "(readable by you only). Treat it like a password.</small>")
            entry = Gtk.Entry()
            entry.set_visibility(False)
            entry.set_placeholder_text("sk-ant-sid01-…")
            entry.set_activates_default(True)
            area.pack_start(lbl, False, False, 0)
            area.pack_start(entry, False, False, 0)
            d.show_all()
            resp = d.run()
            key = entry.get_text().strip()
            d.destroy()
            if resp == Gtk.ResponseType.OK and key:
                cfg = load_config()
                store_session_key(cfg, key)
                save_config(cfg)
                mon.state.pop("_org_id", None)
                self.refresh()

        def open_settings(self):
            ensure_config_file()
            self.open_url(str(CONFIG_FILE))
            send_notification("Claude Usage settings",
                              "Edit the file, save it, then choose “Refresh now”.", "low")

        @staticmethod
        def open_url(url):
            if url.startswith(CLAUDE_AI) and open_in_mode_browser(url, load_config()):
                return
            try:
                subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            except FileNotFoundError:
                pass

    class DesktopWidget:
        """Frameless, transparent, draggable window with the animated artwork."""

        def __init__(self, gadget):
            import cairo  # noqa: F401  (needs python3-gi-cairo)
            gi.require_foreign("cairo")
            from desktop_gadget import GadgetArt, art_size
            self.cairo = cairo
            self.GadgetArt = GadgetArt
            self.art_size = art_size
            self.migrate_v2()
            self.g = gadget
            self.art = GadgetArt()
            self.art.warm_up(self.intensity())
            self._save_id = None

            w = self.win = Gtk.Window(title="Claude Usage Gadget")
            w.set_decorated(False)
            w.set_app_paintable(True)
            w.set_resizable(False)
            w.set_skip_taskbar_hint(True)
            w.set_skip_pager_hint(True)
            w.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            safe_icon(w)
            screen = w.get_screen()
            visual = screen.get_rgba_visual()
            self.transparent = bool(visual and screen.is_composited())
            if self.transparent:
                w.set_visual(visual)
            self.apply_size()
            self.place()
            w.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
            w.connect("draw", self.on_draw)
            w.connect("button-press-event", self.on_button)
            w.connect("configure-event", self.on_configure)
            w.connect("delete-event", lambda *_: self.g.set_widget(False) or True)
            w.connect("realize", lambda *_: (self.apply_layer(), self.update_input_shape()))
            self.menu = self.build_menu()
            self._last = time.monotonic()
            fps = max(5, min(60, int(mon.cfg["widget"].get("fps", 20))))
            GLib.timeout_add(int(1000 / fps), self.animate)

        # ---- helpers ----------------------------------------------------
        def wcfg(self):
            return mon.cfg["widget"]

        def layout(self):
            return "compact" if self.wcfg().get("layout", "compact") != "full" else "full"

        def size_for(self, layout, scale):
            bw, bh = self.art_size(layout)
            return int(bw * scale), int(bh * scale)

        def migrate_v2(self):
            """Older configs had the big paper card; switch to the compact see-through
            gadget once, keeping its right edge where the user put it."""
            try:
                user_w = json.loads(CONFIG_FILE.read_text()).get("widget", {})
            except (OSError, json.JSONDecodeError):
                user_w = {}
            if "layout" in user_w:
                return
            cfg = load_config()
            w = cfg["widget"]
            old_w, _ = self.size_for("full", float(user_w.get("scale", 0.45)))
            new_w, _ = self.size_for("compact", 0.55)
            if w.get("x") is not None:
                w["x"] = int(w["x"]) + old_w - new_w
            w.update({"layout": "compact", "scale": 0.55, "background": False, "locked": False})
            save_config(cfg)
            mon.cfg["widget"].update(w)
            log("migrated desktop gadget to compact see-through layout")

        def update_input_shape(self):
            """Let clicks pass through the see-through parts to the desktop."""
            try:
                cairo = self.cairo
                if not self.transparent or self.wcfg().get("background", False):
                    self.win.input_shape_combine_region(None)
                    return
                W, H = self.win.get_size_request()
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
                cr = cairo.Context(surf)
                self.GadgetArt().draw(cr, W, H, gadget_data(mon), background=False,
                                      layout=self.layout())
                region = Gdk.cairo_region_create_from_surface(surf)
                self.win.input_shape_combine_region(region)
            except Exception as e:  # noqa: BLE001
                log(f"input shape not applied: {e}")

        def intensity(self):
            d = mon.limits.get("five_hour")
            return 0.0 if not d else max(0.0, min(1.0, d["pct"] / 100))

        def apply_size(self):
            s = max(0.2, min(1.5, float(self.wcfg().get("scale", 0.55))))
            W, H = self.size_for(self.layout(), s)
            self.win.set_size_request(W, H)
            self.win.resize(W, H)
            return W, H

        def place(self):
            x, y = self.wcfg().get("x"), self.wcfg().get("y")
            display = Gdk.Display.get_default()
            if x is not None and y is not None:
                # only reuse the saved spot if it is still on a connected screen
                for i in range(display.get_n_monitors()):
                    g = display.get_monitor(i).get_geometry()
                    if g.x - 50 <= int(x) < g.x + g.width - 100 and g.y - 50 <= int(y) < g.y + g.height - 100:
                        self.win.move(int(x), int(y))
                        return
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            wa = monitor.get_workarea()
            W, _ = self.win.get_size_request()
            self.win.move(wa.x + wa.width - W - 40, wa.y + 50)

        def apply_layer(self):
            self.win.stick()  # visible on all workspaces
            on_top = bool(self.wcfg().get("on_top", True))
            self.win.set_keep_below(False)
            self.win.set_keep_above(on_top)

        def show(self):
            self.win.show_all()
            self.place()
            self.apply_layer()
            log(f"desktop gadget shown at {self.win.get_position()} size {self.win.get_size()} "
                f"transparent={self.transparent} backend={os.environ.get('GDK_BACKEND', 'default')}")

        def bring_to_front(self):
            self.win.show_all()
            self.place()                     # same spot as before — never moves
            self.apply_layer()
            self.win.present_with_time(Gtk.get_current_event_time() or 0)

        def hide(self):
            self.win.hide()

        def build_menu(self):
            m = Gtk.Menu()

            def add(label, cb, parent=m):
                it = Gtk.MenuItem(label=label)
                it.connect("activate", cb)
                parent.append(it)
                return it
            add("Show details", lambda *_: self.g.show_window())
            add("Refresh now", lambda *_: self.g.refresh())
            add("Open claude.ai usage page", lambda *_: self.g.open_url(USAGE_PAGE))
            m.append(Gtk.SeparatorMenuItem())
            size_item = Gtk.MenuItem(label="Gadget size")
            sub = Gtk.Menu()
            for name, f in (("Small", 0.75), ("Medium", 1.0), ("Large", 1.3), ("Extra large", 1.7)):
                add(name, lambda _i, f=f: self.set_option(
                    "scale", round((0.55 if self.layout() == "compact" else 0.45) * f, 3)), sub)
            size_item.set_submenu(sub)
            m.append(size_item)
            lock = Gtk.CheckMenuItem(label="Lock position")
            lock.set_active(bool(self.wcfg().get("locked", False)))
            lock.connect("toggled", lambda it: self.set_option("locked", it.get_active()))
            m.append(lock)
            full = Gtk.CheckMenuItem(label="Show tank & chimney")
            full.set_active(self.layout() == "full")
            full.connect("toggled", lambda it: self.set_layout("full" if it.get_active() else "compact"))
            m.append(full)
            top = Gtk.CheckMenuItem(label="Always on top")
            top.set_active(bool(self.wcfg().get("on_top", True)))
            top.connect("toggled", lambda it: self.set_option("on_top", it.get_active()))
            m.append(top)
            bg = Gtk.CheckMenuItem(label="Paper background")
            bg.set_active(bool(self.wcfg().get("background", False)))
            bg.connect("toggled", lambda it: self.set_option("background", it.get_active()))
            m.append(bg)
            add("Reset position", lambda *_: self.reset_position())
            m.append(self.g.mode_menu_item())
            m.append(self.g.settings_menu_item())
            m.append(self.g.model_menu_item())
            m.append(self.g.continue_menu_item())
            m.append(self.g.live_menu_item())
            m.append(self.g.update_menu_item())
            m.append(self.g.about_menu_item())
            m.append(self.g.theme_menu_item())
            m.append(Gtk.SeparatorMenuItem())
            add("Hide gadget", lambda *_: self.g.set_widget(False))
            add("Quit", lambda *_: Gtk.main_quit())
            m.show_all()
            return m

        def set_option(self, key, value):
            cfg = load_config()
            cfg["widget"][key] = value
            save_config(cfg)
            mon.cfg["widget"][key] = value
            if key == "scale":
                self.keep_right_edge(self.apply_size)
            elif key == "on_top":
                self.apply_layer()
            if key in ("scale", "background"):
                GLib.timeout_add(150, lambda: self.update_input_shape() or False)
            self.win.queue_draw()

        def keep_right_edge(self, change):
            """Resize/re-layout without the gadget jumping away from the screen edge."""
            old_w, _ = self.win.get_size_request()
            x, y = self.win.get_position()
            new_w, _ = change()
            self.win.move(x + old_w - new_w, y)

        def set_layout(self, layout):
            cfg = load_config()
            cfg["widget"]["layout"] = layout
            cfg["widget"]["scale"] = 0.55 if layout == "compact" else 0.45
            save_config(cfg)
            mon.cfg["widget"].update(layout=layout, scale=cfg["widget"]["scale"])
            self.keep_right_edge(self.apply_size)
            GLib.timeout_add(150, lambda: self.update_input_shape() or False)
            self.win.queue_draw()

        def reset_position(self):
            for k in ("x", "y"):
                mon.cfg["widget"][k] = None
            cfg = load_config()
            cfg["widget"]["x"] = cfg["widget"]["y"] = None
            save_config(cfg)
            self.place()

        # ---- events -----------------------------------------------------
        def animate(self):
            now = time.monotonic()
            dt, self._last = min(0.2, now - self._last), now
            if self.win.get_visible():
                self.art.step(dt, self.intensity(), active=bool(mon.limits))
                self.win.queue_draw()
            return True

        def on_draw(self, widget, cr):
            cairo = self.cairo
            if self.transparent:
                cr.set_operator(cairo.OPERATOR_SOURCE)
                cr.set_source_rgba(0, 0, 0, 0)
                cr.paint()
                cr.set_operator(cairo.OPERATOR_OVER)
            a = widget.get_allocation()
            bg = bool(self.wcfg().get("background", False)) or not self.transparent
            self.art.draw(cr, a.width, a.height, gadget_data(mon), background=bg,
                          layout=self.layout())
            return False

        def on_button(self, widget, ev):
            if ev.type == Gdk.EventType._2BUTTON_PRESS and ev.button == 1:
                self.g.show_window()
            elif ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 1 \
                    and self.art.toggle_hit(ev.x, ev.y):
                self.g.toggle_mode()             # click on the Personal ⇄ Office toggle
            elif ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 1 \
                    and self.art.live_hit(ev.x, ev.y):
                m = self.g.live_menu()           # click on the Claude status chip
                m.attach_to_widget(widget, None)
                self._live_menu = m
                m.popup_at_pointer(ev)
            elif ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 1:
                if not self.wcfg().get("locked", False):
                    widget.begin_move_drag(ev.button, int(ev.x_root), int(ev.y_root), ev.time)
            elif ev.type == Gdk.EventType.BUTTON_PRESS and ev.button == 3:
                self.menu.popup_at_pointer(ev)
            return True

        def on_configure(self, widget, ev):
            if self._save_id:
                GLib.source_remove(self._save_id)
            self._save_id = GLib.timeout_add(800, self._save_pos)
            return False

        def _save_pos(self):
            self._save_id = None
            if not self.win.get_visible():
                return False
            x, y = self.win.get_position()
            if (x, y) != (mon.cfg["widget"].get("x"), mon.cfg["widget"].get("y")):
                mon.cfg["widget"]["x"], mon.cfg["widget"]["y"] = x, y
                cfg = load_config()
                cfg["widget"]["x"], cfg["widget"]["y"] = x, y
                save_config(cfg)
            return False

    class UsagePopup:
        """Popup under the top-bar button: full meter (gauge, pump, tank, chimney)
        plus every menu action as an icon button."""

        ART_SCALE = 0.42
        PAD = 14

        @staticmethod
        def build_css() -> bytes:
            import desktop_gadget as dg
            r, g, b = (int(c * 255) for c in dg.hex_rgb(dg.INK))
            return f"""
            .cug-popup {{ background: transparent; }}
            .cug-popup button {{
                color: {dg.INK}; background: transparent; background-image: none;
                border: none; box-shadow: none; border-radius: 10px;
                padding: 6px; min-width: 24px; min-height: 24px;
            }}
            .cug-popup button:hover {{ background: rgba({r}, {g}, {b}, 0.13); }}
            .cug-popup button:active {{ background: rgba({r}, {g}, {b}, 0.24); }}
            .cug-popup button:checked {{ background: rgba(232, 115, 46, 0.30); }}
            .cug-popup .cug-quit:hover {{ background: rgba(212, 87, 42, 0.25); }}
            .cug-popup label.cug-status {{ color: {dg.INK_SOFT}; font-size: 9pt; }}
            .cug-popup label.cug-warn {{ color: {dg.RED}; }}
            .cug-popup separator {{ background: rgba({r}, {g}, {b}, 0.25); min-width: 1px;
                                   margin: 6px 4px; }}
            """.encode()

        def __init__(self, gadget):
            import cairo
            gi.require_foreign("cairo")
            from desktop_gadget import GadgetArt, art_size
            self.cairo = cairo
            self.g = gadget
            self.art = GadgetArt()
            five = mon.limits.get("five_hour")
            self.art.warm_up((five["pct"] / 100) if five else 0.0)
            bw, bh = art_size("full")
            self.AW, self.AH = int(bw * self.ART_SCALE), int(bh * self.ART_SCALE)
            self._last = time.monotonic()
            self._hide_id = None
            self._shown_at = 0.0
            self._hidden_at = 0.0
            self._hovered = False
            self._focused = False
            self._grabbed = False

            self.prov = Gtk.CssProvider()
            self.prov.load_from_data(self.build_css())
            Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), self.prov,
                                                     Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
            self.icon_buttons = []

            w = self.win = Gtk.Window(title="Claude Usage")
            w.get_style_context().add_class("cug-popup")
            w.set_decorated(False)
            w.set_app_paintable(True)
            w.set_resizable(False)
            w.set_skip_taskbar_hint(True)
            w.set_skip_pager_hint(True)
            w.set_keep_above(True)
            w.set_type_hint(Gdk.WindowTypeHint.UTILITY)
            safe_icon(w)
            screen = w.get_screen()
            visual = screen.get_rgba_visual()
            self.transparent = bool(visual and screen.is_composited())
            if self.transparent:
                w.set_visual(visual)

            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.set_border_width(self.PAD)
            w.add(box)
            self.area = Gtk.DrawingArea()
            self.area.set_size_request(self.AW, self.AH)
            self.area.connect("draw", self.on_draw_art)
            box.pack_start(self.area, False, False, 0)
            # the meter itself lives on the desktop now: this bar is actions only
            self.area.set_no_show_all(True)
            self.area.hide()

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
            self.status = Gtk.Label(xalign=0)
            self.status.get_style_context().add_class("cug-status")
            self.status.set_ellipsize(3)  # Pango.EllipsizeMode.END
            self.status.set_margin_start(8)
            row.pack_start(self.status, True, True, 0)

            from desktop_gadget import icon_surface
            self.icon_surface = icon_surface

            def btn(icon, tip, cb, toggle=False, extra_class=None):
                b = Gtk.ToggleButton() if toggle else Gtk.Button()
                b.set_relief(Gtk.ReliefStyle.NONE)
                b.set_image(Gtk.Image.new_from_surface(icon_surface(icon, 22)))
                self.icon_buttons.append((b, icon))
                b.set_always_show_image(True)
                b.set_tooltip_text(tip)
                b.set_can_focus(False)
                if extra_class:
                    b.get_style_context().add_class(extra_class)
                b.connect("toggled" if toggle else "clicked", cb)
                row.pack_start(b, False, False, 0)
                return b

            def sep():
                row.pack_start(Gtk.Separator(orientation=Gtk.Orientation.VERTICAL), False, False, 0)

            btn("refresh", "Refresh now", lambda *_: self.g.refresh())
            btn("details", "Details window",
                lambda *_: self.then(self.g.show_window))
            btn("web",
                "Open claude.ai usage page", lambda *_: self.then(lambda: self.g.open_url(USAGE_PAGE)))
            sep()
            self.gadget_btn = btn("desktop",
                                  "Show meter", self.on_gadget_toggled, toggle=True)
            btn("front", "Bring gadget to front",
                lambda *_: self.g.front())
            sep()
            btn("key", "Set claude.ai cookie…",
                lambda *_: self.then(self.g.cookie_dialog))
            # Personal ⇄ Office toggle switch
            tbox = Gtk.Box(spacing=6)
            tbox.set_margin_start(6)
            tbox.set_margin_end(6)
            self.p_lbl = Gtk.Label()
            self.o_lbl = Gtk.Label()
            self.mode_switch = Gtk.Switch()
            self.mode_switch.set_valign(Gtk.Align.CENTER)
            self.mode_switch.set_can_focus(False)
            self.mode_switch.connect("state-set", self.on_mode_switch)
            tbox.pack_start(self.p_lbl, False, False, 0)
            tbox.pack_start(self.mode_switch, False, False, 0)
            tbox.pack_start(self.o_lbl, False, False, 0)
            row.pack_start(tbox, False, False, 0)
            btn("accounts", "Personal / Office settings…",
                lambda *_: self.then(self.g.accounts_dialog))
            btn("model", "Claude model for this account…", self.show_model_menu)
            btn("chat", "Continue a Claude Code chat with this account…",
                lambda *_: self.then(self.g.continue_dialog))
            self.theme_btn = btn("theme", "Theme", lambda *_: self.g.cycle_theme())
            btn("settings", "Edit settings…",
                lambda *_: self.then(self.g.open_settings))
            btn("info", f"About — Claude Usage Gadget v{VERSION} by {DEVELOPER}",
                lambda *_: self.then(self.g.about))
            btn("bell",
                "Send test notification", lambda *_: send_notification(
                    "Claude Usage gadget", "Notifications are working 👍", "normal",
                    make_icon(42, "green")))
            sep()
            btn("quit", "Quit Claude Usage",
                lambda *_: Gtk.main_quit(), extra_class="cug-quit")
            box.pack_start(row, False, False, 0)

            w.add_events(Gdk.EventMask.KEY_PRESS_MASK | Gdk.EventMask.ENTER_NOTIFY_MASK
                         | Gdk.EventMask.LEAVE_NOTIFY_MASK | Gdk.EventMask.FOCUS_CHANGE_MASK
                         | Gdk.EventMask.BUTTON_PRESS_MASK)
            w.connect("button-press-event", self.on_button)
            w.connect("focus-in-event", self.on_focus_in)
            w.connect("draw", self.on_draw_card)
            w.connect("key-press-event", self.on_key)
            w.connect("focus-out-event", self.on_focus_out)
            w.connect("enter-notify-event", self.on_enter)
            w.connect("leave-notify-event", self.on_leave)
            w.connect("delete-event", lambda *_: self.hide() or True)
            GLib.timeout_add(1000 // 20, self.animate)

        # ---- behaviour ---------------------------------------------------
        def restyle(self):
            """Re-apply colours after a light/dark switch."""
            self.prov.load_from_data(self.build_css())
            for b, icon in self.icon_buttons:
                b.set_image(Gtk.Image.new_from_surface(self.icon_surface(icon, 22)))
            self.sync_buttons()
            self.theme_btn.set_tooltip_text(
                f"Theme: {self.g.theme.describe()} — click to change")
            self.win.queue_draw()

        def show_model_menu(self, button, *_):
            m = self.g.model_menu()
            m.attach_to_widget(button, None)
            self._model_menu = m                 # keep it alive while it's open
            m.popup_at_widget(button, Gdk.Gravity.SOUTH_WEST, Gdk.Gravity.NORTH_WEST,
                              Gtk.get_current_event())

        def then(self, fn):
            """Close the popup, then open another window/dialog."""
            self.hide()
            self._hidden_at = 0.0
            GLib.idle_add(lambda: fn() or False)

        def on_mode_switch(self, sw, state):
            if getattr(self, "_syncing", False):
                return False
            want = "office" if state else "personal"
            if want != CURRENT_MODE:
                GLib.idle_add(lambda: self.g.set_mode(want) or False)
            return True  # we set the real state in sync_buttons once the switch succeeded

        def on_gadget_toggled(self, b):
            if getattr(self, "_syncing", False):
                return
            if b.get_active() != self.g.meter_visible():
                self.g.toggle_meter()
            self.sync_buttons()

        def sync_buttons(self):
            self._syncing = True
            on = bool(mon.cfg["widget"].get("enabled", True)) and bool(
                self.g.desk and self.g.desk.win.get_visible())
            self.gadget_btn.set_active(on)
            self.gadget_btn.set_tooltip_text("Hide meter" if on else "Show meter")
            if hasattr(self, "mode_switch"):
                cfg = load_config()
                office = CURRENT_MODE == "office"
                for lbl, mode in ((self.p_lbl, "personal"), (self.o_lbl, "office")):
                    active = (mode == "office") == office and CURRENT_MODE is not None
                    name = GLib.markup_escape_text(f"{mode_icon(mode, cfg)} {mode_name(mode, cfg)}")
                    lbl.set_markup(f"<b>{name}</b>" if active else
                                   f"<span alpha='60%'>{name}</span>")
                self.mode_switch.set_state(office)
                self.mode_switch.set_active(office)
                self.mode_switch.set_tooltip_text(
                    f"Flip to switch Claude Code, VS Code, wallpaper and accent to "
                    f"{mode_name('personal' if office else 'office', cfg)}")
            self._syncing = False

        def update_status(self):
            bits, warn = [], False
            if mon.last_ok:
                bits.append("Updated " + mon.last_ok.astimezone().strftime("%H:%M"))
            if mon.error:
                bits.append(f"⚠ {mon.error}")
                warn = True
            elif mon.source:
                bits.append(f"via {mon.source}")
            bits.append(f"every {int(mon.next_delay_seconds() // 60)} min")
            self.status.set_text(" · ".join(bits))
            self.status.set_tooltip_text(" · ".join(bits))
            ctx = self.status.get_style_context()
            (ctx.add_class if warn else ctx.remove_class)("cug-warn")

        def toggle(self, x_right=-1, stage_w=0):
            if self.win.get_visible():
                self.hide()
            elif time.monotonic() - self._hidden_at < 0.6:
                # This click on the top-bar icon already closed the panel (it lost focus /
                # saw the click outside a moment ago) — don't reopen it.
                pass
            else:
                self.show(x_right, stage_w)

        def show(self, x_right=-1, stage_w=0):
            self.update_status()
            self.sync_buttons()
            self.restyle()
            self.win.show_all()
            W, H = self.win.get_size()
            display = Gdk.Display.get_default()
            monitor = display.get_primary_monitor() or display.get_monitor(0)
            wa = monitor.get_workarea()
            if x_right > 0:
                # the shell reports logical stage coords; map them onto this X screen
                scr_w = sum(display.get_monitor(i).get_geometry().width
                            for i in range(display.get_n_monitors())) or wa.width
                factor = (scr_w / stage_w) if stage_w > 0 else 1.0
                x = int(x_right * factor) - W
            else:
                x = wa.x + wa.width - W - 8
            x = max(wa.x + 4, min(x, wa.x + wa.width - W - 4))
            y = wa.y + 6
            self.win.move(x, y)
            self.win.present_with_time(self._server_time())
            self._shown_at = time.monotonic()
            self._hovered = False
            self._focused = False
            self._grabbed = False
            # Modal behaviour: take the pointer/keyboard so a click anywhere outside
            # (including the top-bar icon) closes the panel.
            GLib.timeout_add(60, lambda: self._grab() or False)
            # Safety net only if we can't detect outside clicks at all (see _grab).
            self._arm_hide(60000)

        def _server_time(self):
            """A real X timestamp, so the window manager lets the panel take focus."""
            try:
                gi.require_version("GdkX11", "3.0")
                from gi.repository import GdkX11  # type: ignore
                gw = self.win.get_window()
                if gw is not None and isinstance(gw, GdkX11.X11Window):
                    return GdkX11.x11_get_server_time(gw)
            except Exception:  # noqa: BLE001
                pass
            return Gtk.get_current_event_time() or 0

        def _grab(self):
            if not self.win.get_visible():
                return
            try:
                seat = Gdk.Display.get_default().get_default_seat()
                status = seat.grab(self.win.get_window(), Gdk.SeatCapabilities.ALL, True,
                                   None, None, None)
                self._grabbed = status == Gdk.GrabStatus.SUCCESS
            except Exception as e:  # noqa: BLE001
                log(f"panel grab failed: {e}")
                self._grabbed = False
            if self._grabbed or self._focused:
                self._cancel_hide()  # truly modal: stays until dismissed

        def _ungrab(self):
            if getattr(self, "_grabbed", False):
                try:
                    Gdk.Display.get_default().get_default_seat().ungrab()
                except Exception:  # noqa: BLE001
                    pass
                self._grabbed = False

        def hide(self):
            self._cancel_hide()
            self._ungrab()
            if self.win.get_visible():
                self._hidden_at = time.monotonic()
            self.win.hide()

        def _arm_hide(self, ms):
            self._cancel_hide()
            self._hide_id = GLib.timeout_add(ms, self._auto_hide)

        def _cancel_hide(self):
            if self._hide_id:
                GLib.source_remove(self._hide_id)
                self._hide_id = None

        def _auto_hide(self):
            self._hide_id = None
            self.hide()
            return False

        def on_key(self, w, ev):
            if ev.keyval == Gdk.KEY_Escape:
                self.hide()
                return True
            return False

        def on_button(self, w, ev):
            # With the grab active, clicks outside the panel arrive here with
            # coordinates outside the window: that's "click outside" -> close.
            a = w.get_allocation()
            if ev.window != w.get_window() or not (0 <= ev.x < a.width and 0 <= ev.y < a.height):
                if ev.window == w.get_window():
                    self.hide()
                    return True
            return False

        def on_focus_in(self, *_):
            self._focused = True
            self._cancel_hide()
            return False

        def on_focus_out(self, *_):
            if time.monotonic() - self._shown_at > 0.3:
                self.hide()
            return False

        def on_enter(self, w, ev):
            self._hovered = True
            if not (self._grabbed or self._focused):
                self._cancel_hide()
            return False

        def on_leave(self, w, ev):
            # Only auto-close on mouse-out when outside clicks can't be detected.
            if ev.detail != Gdk.NotifyType.INFERIOR and self._hovered \
                    and not (self._grabbed or self._focused):
                self._arm_hide(2500)
            return False

        def animate(self):
            now = time.monotonic()
            dt, self._last = min(0.2, now - self._last), now
            if self.win.get_visible():
                five = mon.limits.get("five_hour")
                self.art.step(dt, (five["pct"] / 100) if five else 0.0, active=bool(mon.limits))
                self.area.queue_draw()
            return True

        # ---- drawing ------------------------------------------------------
        def on_draw_card(self, w, cr):
            from desktop_gadget import PAPER, PAPER_EDGE, hex_rgb, rrect
            cairo = self.cairo
            if self.transparent:
                cr.set_operator(cairo.OPERATOR_SOURCE)
                cr.set_source_rgba(0, 0, 0, 0)
                cr.paint()
                cr.set_operator(cairo.OPERATOR_OVER)
            a = w.get_allocation()
            rrect(cr, 1.5, 1.5, a.width - 3, a.height - 3, 18 if self.transparent else 0)
            cr.set_source_rgb(*hex_rgb(PAPER))
            cr.fill_preserve()
            cr.set_source_rgb(*hex_rgb(PAPER_EDGE))
            cr.set_line_width(2)
            cr.stroke()
            return False  # let GTK draw the children (art + buttons)

        def on_draw_art(self, area, cr):
            a = area.get_allocation()
            data = gadget_data(mon)
            data["footer"] = ""
            self.art.draw(cr, a.width, a.height, data, background=False, layout="full",
                          halo=False)
            return False

    # ------------------------------------------------------------------ Claude live popups
    def _esc(t) -> str:
        return GLib.markup_escape_text(str(t or ""))

    def _code_view(text_, tint=None, height=220):
        tv = Gtk.TextView()
        tv.set_editable(False)
        tv.set_cursor_visible(False)
        tv.set_monospace(True)
        tv.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        tv.set_left_margin(8)
        tv.set_right_margin(8)
        tv.set_top_margin(6)
        tv.set_bottom_margin(6)
        tv.get_buffer().set_text(text_)
        if tint:
            css = Gtk.CssProvider()
            css.load_from_data(f"textview text {{ background-color: {tint}; }}".encode())
            tv.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        sc = Gtk.ScrolledWindow()
        sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sc.set_shadow_type(Gtk.ShadowType.IN)
        sc.set_propagate_natural_height(True)
        sc.set_max_content_height(height)
        sc.set_min_content_height(min(height, 40))
        sc.add(tv)
        return sc

    class LivePopup(Gtk.Window):
        """Base for the approval and question popups: header, countdown, VS Code button."""

        def __init__(self, gadget, p, view):
            super().__init__(title=view["title"])
            self.g, self.p, self.v = gadget, p, view
            self.done = False
            self.set_keep_above(True)
            self.set_urgency_hint(True)
            self.set_position(Gtk.WindowPosition.CENTER)
            self.set_default_size(600, -1)
            self.set_border_width(16)
            try:
                self.set_icon_from_file(make_icon(None, "grey", "waiting"))
            except GLib.Error:
                pass
            self.connect("delete-event", self.on_close)
            self.box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            self.add(self.box)
            head = Gtk.Label(xalign=0)
            head.set_line_wrap(True)
            mode = f" · {mode_icon(CURRENT_MODE)} {mode_name(CURRENT_MODE)}" if CURRENT_MODE else ""
            head.set_markup(f"<big><b>{_esc(view['title'])}</b></big>\n"
                            f"<span alpha='70%'>📁 {_esc(view['project'])}{_esc(mode)} · "
                            f"<tt>{_esc(view['cwd'])}</tt></span>")
            self.box.pack_start(head, False, False, 0)
            self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            self.box.pack_start(self.body, True, True, 0)
            self.count = Gtk.Label(xalign=0)
            self.count.get_style_context().add_class("dim-label")
            self.box.pack_start(self.count, False, False, 0)
            self.buttons = Gtk.Box(spacing=8)
            self.box.pack_end(self.buttons, False, False, 0)
            vs = Gtk.Button(label="Open in VS Code")
            vs.set_tooltip_text("Review the project (and the file Claude wants to change) in VS Code")
            vs.connect("clicked", lambda *_: live.open_in_vscode(view["cwd"], view.get("file", ""))
                       or send_notification("VS Code not found", "Install VS Code and its `code` "
                                            "command, or open the folder yourself.", "normal"))
            self.buttons.pack_start(vs, False, False, 0)
            later = Gtk.Button(label="Answer in Claude Code")
            later.set_tooltip_text("Close this and answer in the terminal / VS Code instead")
            later.connect("clicked", lambda *_: self.finish(None))
            self.buttons.pack_start(later, False, False, 0)
            GLib.timeout_add_seconds(1, self.tick)
            self.tick()

        def tick(self):
            if self.done:
                return False
            left = int(self.p.remaining())
            self.count.set_text(f"If you don't answer in {left // 60}:{left % 60:02d}, Claude Code "
                                "asks in the terminal / VS Code instead.")
            return left > 0

        def on_close(self, *_):
            self.finish(None)
            return True

        def finish(self, answer):
            if self.done:
                return
            self.done = True
            self.g.live.answer(self.p, answer)
            self.g.live_windows.pop(self.p.id, None)
            self.destroy()

        def closed_elsewhere(self):
            """Timed out, or answered in the terminal: just close."""
            if not self.done:
                self.done = True
                self.g.live_windows.pop(self.p.id, None)
                self.destroy()

        def show_up(self):
            self.show_all()
            self.present()

    class ApprovalWindow(LivePopup):
        def __init__(self, gadget, p):
            v = live.request_view(p)
            super().__init__(gadget, p, v)
            if v["summary"]:
                lab = Gtk.Label(xalign=0)
                lab.set_line_wrap(True)
                lab.set_markup(f"<b>{_esc(v['tool'])}</b> · {_esc(v['summary'])}")
                self.body.pack_start(lab, False, False, 0)
            if v["old"] or v["new"]:
                grid = Gtk.Grid(column_spacing=8, row_spacing=4, column_homogeneous=True)
                for col, (name, txt, tint) in enumerate((("Before", v["old"], "rgba(224,27,36,0.10)"),
                                                         ("After", v["new"], "rgba(46,194,126,0.13)"))):
                    lab = Gtk.Label(label=name, xalign=0)
                    lab.get_style_context().add_class("dim-label")
                    grid.attach(lab, col, 0, 1, 1)
                    grid.attach(_code_view(txt, tint, 240), col, 1, 1, 1)
                self.body.pack_start(grid, True, True, 0)
            elif v["code"]:
                self.body.pack_start(_code_view(v["code"]), True, True, 0)
            self.choice = None
            if v["suggestions"]:
                if len(v["suggestions"]) == 1:
                    lab = Gtk.Label(xalign=0)
                    lab.set_line_wrap(True)
                    lab.set_markup(f"<small><b>Always allow</b> = {_esc(v['suggestions'][0][0])}, "
                                   "so Claude Code won't ask about this again.</small>")
                    self.body.pack_start(lab, False, False, 0)
                else:
                    self.choice = Gtk.ComboBoxText()
                    for i, (txt, _s) in enumerate(v["suggestions"]):
                        self.choice.append(str(i), txt)
                    self.choice.set_active(0)
                    row = Gtk.Box(spacing=8)
                    row.pack_start(Gtk.Label(label="Always allow:"), False, False, 0)
                    row.pack_start(self.choice, True, True, 0)
                    self.body.pack_start(row, False, False, 0)
            self.note = Gtk.Entry(placeholder_text="If you reject: tell Claude why or what to do instead (optional)")
            self.body.pack_start(self.note, False, False, 0)
            approve = Gtk.Button(label="Approve")
            approve.get_style_context().add_class("suggested-action")
            approve.connect("clicked", lambda *_: self.finish({"behavior": "allow"}))
            reject = Gtk.Button(label="Reject")
            reject.get_style_context().add_class("destructive-action")
            reject.connect("clicked", lambda *_: self.finish(
                {"behavior": "deny", "message": self.note.get_text().strip()}))
            self.buttons.pack_end(approve, False, False, 0)
            if v["suggestions"]:
                always = Gtk.Button(label="Always allow")
                always.set_tooltip_text(v["suggestions"][0][0])
                always.connect("clicked", lambda *_: self.finish(
                    {"behavior": "allow", "updatedPermissions": [
                        v["suggestions"][int(self.choice.get_active_id()) if self.choice else 0][1]]}))
                self.buttons.pack_end(always, False, False, 0)
            self.buttons.pack_end(reject, False, False, 0)
            self.note.connect("activate", lambda *_: reject.clicked())

    class QuestionWindow(LivePopup):
        def __init__(self, gadget, p):
            v = live.request_view(p)
            super().__init__(gadget, p, v)
            self.qs = v["questions"]
            self.picks: dict[int, list] = {}
            self.others: dict[int, Gtk.Entry] = {}
            for i, q in enumerate(self.qs):
                frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                lab = Gtk.Label(xalign=0)
                lab.set_line_wrap(True)
                hdr = f"<span alpha='65%'>{_esc(q.get('header', ''))}</span>\n" if q.get("header") else ""
                lab.set_markup(f"{hdr}<b>{_esc(q.get('question', ''))}</b>"
                               + ("  <small>(pick any)</small>" if q.get("multiSelect") else ""))
                frame.pack_start(lab, False, False, 0)
                group = None
                self.picks[i] = []
                for opt in q.get("options") or []:
                    label = str(opt.get("label", ""))
                    if q.get("multiSelect"):
                        b = Gtk.CheckButton(label=label)
                    else:
                        b = Gtk.RadioButton.new_with_label_from_widget(group, label)
                        group = group or b
                    b.connect("toggled", self.on_pick, i, label, bool(q.get("multiSelect")))
                    frame.pack_start(b, False, False, 0)
                    if opt.get("description"):
                        d = Gtk.Label(xalign=0)
                        d.set_line_wrap(True)
                        d.set_margin_start(26)
                        d.set_markup(f"<small><span alpha='70%'>{_esc(opt['description'])}</span></small>")
                        frame.pack_start(d, False, False, 0)
                if group and not q.get("multiSelect"):
                    # radio groups always have one active: start with none picked
                    ghost = Gtk.RadioButton.new_from_widget(group)
                    ghost.set_no_show_all(True)
                    ghost.set_active(True)
                    self.picks[i] = []
                other = Gtk.Entry(placeholder_text="Other answer (optional)")
                other.connect("changed", lambda *_: self.update_send())
                self.others[i] = other
                frame.pack_start(other, False, False, 0)
                self.body.pack_start(frame, False, False, 6)
            self.send = Gtk.Button(label="Send answer" if len(self.qs) == 1 else "Send answers")
            self.send.get_style_context().add_class("suggested-action")
            self.send.connect("clicked", lambda *_: self.finish({"answers": live.answers_from(
                self.qs, self.picks, {i: e.get_text() for i, e in self.others.items()})}))
            self.buttons.pack_end(self.send, False, False, 0)
            self.update_send()

        def on_pick(self, button, i, label, multi):
            cur = self.picks.setdefault(i, [])
            if multi:
                if button.get_active() and label not in cur:
                    cur.append(label)
                elif not button.get_active() and label in cur:
                    cur.remove(label)
            elif button.get_active():
                self.picks[i] = [label]
            self.update_send()

        def update_send(self):
            ok = all(self.picks.get(i) or self.others[i].get_text().strip() for i in range(len(self.qs)))
            self.send.set_sensitive(ok)

    class ContinueDialog:
        """Recent Claude Code chats: continue one with the account that's active now."""

        def __init__(self, gadget):
            self.g = gadget
            w = self.win = Gtk.Window(title="Continue a Claude Code chat")
            w.set_default_size(720, 520)
            w.set_border_width(16)
            w.set_keep_above(True)
            safe_icon(w)
            w.connect("delete-event", lambda *_: w.hide() or True)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
            w.add(box)
            self.head = Gtk.Label(xalign=0)
            self.head.set_line_wrap(True)
            box.pack_start(self.head, False, False, 0)
            sc = Gtk.ScrolledWindow()
            sc.set_vexpand(True)
            sc.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            self.list = Gtk.ListBox()
            self.list.set_selection_mode(Gtk.SelectionMode.NONE)
            sc.add(self.list)
            box.pack_start(sc, True, True, 0)
            note = Gtk.Label(xalign=0)
            note.set_line_wrap(True)
            note.set_markup(
                "<small><b>Continue</b> picks the chat up as it is. <b>Continue as a copy</b> "
                "(fork) leaves the original untouched and carries on in a new chat. The whole "
                "conversation is sent to the active account, so think twice before moving private "
                "chats to a company account.\n<b>VS Code:</b> after switching, restart its Claude "
                "(or Reload Window) and open the chat from Claude's past conversations. Chats on "
                "the claude.ai website stay with their own account.</small>")
            box.pack_start(note, False, False, 0)
            bb = Gtk.Box(spacing=8)
            rf = Gtk.Button(label="Refresh list")
            rf.connect("clicked", lambda *_: self.fill())
            cl = Gtk.Button(label="Close")
            cl.connect("clicked", lambda *_: w.hide())
            bb.pack_start(rf, False, False, 0)
            bb.pack_end(cl, False, False, 0)
            box.pack_start(bb, False, False, 0)

        def show(self):
            self.fill()
            self.win.show_all()
            self.win.present()

        def fill(self):
            st = {}
            try:
                st = accounts.status()
            except Exception:  # noqa: BLE001
                pass
            who = GLib.markup_escape_text(st.get("live_email") or "your current login")
            name = GLib.markup_escape_text(f"{mode_icon(CURRENT_MODE)} {mode_name(CURRENT_MODE)}"
                                           if CURRENT_MODE else "current account")
            self.head.set_markup(f"<b><big>Continue a chat</big></b>\nChats continue with "
                                 f"<b>{name}</b> ({who}). Flip the toggle first to use the other "
                                 "account.")
            for child in self.list.get_children():
                self.list.remove(child)
            items = sessions.recent_sessions(20)
            if not items:
                self.list.add(Gtk.Label(label="No Claude Code chats found in ~/.claude/projects."))
            for sess in items:
                row = Gtk.Box(spacing=10)
                row.set_border_width(8)
                txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
                t = Gtk.Label(xalign=0)
                t.set_ellipsize(3)
                t.set_markup(f"<b>{GLib.markup_escape_text(sess['title'])}</b>")
                sub = Gtk.Label(xalign=0)
                sub.set_ellipsize(1)
                sub.set_markup("<small>" + GLib.markup_escape_text(
                    f"{sess['cwd']} · {sessions.ago(sess['mtime'])} · {sess['messages']} messages")
                    + "</small>")
                txt.pack_start(t, False, False, 0)
                txt.pack_start(sub, False, False, 0)
                row.pack_start(txt, True, True, 0)
                b1 = Gtk.Button(label="Continue")
                b1.connect("clicked", self.go, sess, False)
                b2 = Gtk.Button(label="Continue as a copy")
                b2.connect("clicked", self.go, sess, True)
                cp = Gtk.Button.new_from_icon_name("edit-copy-symbolic", Gtk.IconSize.BUTTON)
                cp.set_tooltip_text("Copy the terminal command")
                cp.connect("clicked", self.copy, sess)
                for b in (b1, b2, cp):
                    b.set_valign(Gtk.Align.CENTER)
                    row.pack_start(b, False, False, 0)
                if not os.path.isdir(sess["cwd"]):
                    b1.set_sensitive(False)
                    b2.set_sensitive(False)
                    sub.set_markup(sub.get_label() + " <small>(folder missing)</small>")
                self.list.add(row)
            self.list.show_all()

        def go(self, _b, sess, fork):
            if open_resume_terminal(sess, fork=fork):
                self.win.hide()
            else:
                send_notification("Couldn't open a terminal",
                                  "Copy the command with the copy button and run it yourself.",
                                  "normal")

        def copy(self, _b, sess):
            cb = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            cb.set_text(sessions.resume_command(sess), -1)
            send_notification("Command copied", sessions.resume_command(sess), "low")

    class AccountsDialog:
        """Personal / Office settings: the Claude logins plus everything that changes
        with the toggle (name, icon, badge colour, wallpaper, accent colour, browser)."""

        def __init__(self, gadget):
            self.g = gadget
            self._loading = False
            d = self.win = Gtk.Window(title="Personal / Office settings")
            d.set_border_width(18)
            d.set_resizable(False)
            d.set_keep_above(True)
            safe_icon(d)
            d.connect("delete-event", lambda *_: self.hide() or True)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            d.add(box)

            title = Gtk.Label(xalign=0)
            title.set_markup("<b><big>Personal / Office mode</big></b>")
            box.pack_start(title, False, False, 0)
            self.live = Gtk.Label(xalign=0)
            self.live.set_line_wrap(True)
            box.pack_start(self.live, False, False, 0)

            cols = Gtk.Box(spacing=14, homogeneous=True)
            box.pack_start(cols, False, False, 0)
            self.w = {}
            profiles = browser_profiles()
            accents = look.accent_options()
            for mode in accounts.MODES:
                frame = Gtk.Frame()
                frame.set_label_widget(self._frame_title(mode))
                g = Gtk.Grid(column_spacing=8, row_spacing=8)
                g.set_border_width(12)
                frame.add(g)
                cols.pack_start(frame, True, True, 0)
                w = self.w[mode] = {}

                def lab(t):
                    lbl = Gtk.Label(label=t, xalign=1)
                    lbl.get_style_context().add_class("dim-label")
                    return lbl

                r = 0
                w["email"] = Gtk.Label(xalign=0)
                w["email"].set_ellipsize(3)
                w["save"] = Gtk.Button(label="Save current login here")
                w["save"].connect("clicked", self.on_save, mode)
                w["logout"] = Gtk.Button(label="Log out")
                w["logout"].get_style_context().add_class("destructive-action")
                w["logout"].set_tooltip_text("Remove this account's login from this computer")
                w["logout"].connect("clicked", self.on_logout, mode)
                g.attach(lab("Account"), 0, r, 1, 1)
                g.attach(w["email"], 1, r, 2, 1)
                r += 1
                acct_btns = Gtk.Box(spacing=6)
                acct_btns.pack_start(w["save"], True, True, 0)
                acct_btns.pack_start(w["logout"], False, False, 0)
                g.attach(acct_btns, 1, r, 2, 1)
                r += 1
                g.attach(Gtk.Separator(), 0, r, 3, 1)
                r += 1

                w["name"] = Gtk.Entry()
                w["name"].set_width_chars(14)
                w["name"].connect("changed", self.on_text, mode, "name")
                w["icon"] = Gtk.Entry()
                w["icon"].set_width_chars(3)
                w["icon"].set_max_length(4)
                w["icon"].set_tooltip_text("Any emoji or short text (Ctrl+. opens the emoji picker)")
                w["icon"].connect("changed", self.on_text, mode, "icon")
                nb = Gtk.Box(spacing=6)
                nb.pack_start(w["name"], True, True, 0)
                nb.pack_start(w["icon"], False, False, 0)
                g.attach(lab("Name / icon"), 0, r, 1, 1)
                g.attach(nb, 1, r, 2, 1)
                r += 1

                w["color"] = Gtk.ColorButton()
                w["color"].set_title(f"Badge colour — {accounts.MODE_LABELS[mode]}")
                w["color"].connect("color-set", self.on_color, mode)
                g.attach(lab("Badge colour"), 0, r, 1, 1)
                g.attach(w["color"], 1, r, 1, 1)
                r += 1

                w["wall"] = Gtk.FileChooserButton(title="Choose a wallpaper",
                                                  action=Gtk.FileChooserAction.OPEN)
                flt = Gtk.FileFilter()
                flt.set_name("Images")
                flt.add_mime_type("image/*")
                w["wall"].add_filter(flt)
                w["wall"].set_width_chars(14)
                w["wall"].connect("file-set", self.on_wall, mode)
                clear = Gtk.Button.new_from_icon_name("edit-clear-symbolic", Gtk.IconSize.BUTTON)
                clear.set_tooltip_text("Don't change the wallpaper for this mode")
                clear.connect("clicked", self.on_wall_clear, mode)
                g.attach(lab("Wallpaper"), 0, r, 1, 1)
                g.attach(w["wall"], 1, r, 1, 1)
                g.attach(clear, 2, r, 1, 1)
                r += 1

                w["accent"] = Gtk.ComboBoxText()
                w["accent"].append("", "Don't change")
                for val, lbl in accents:
                    w["accent"].append(val, lbl)
                w["accent"].set_sensitive(bool(accents))
                if not accents:
                    w["accent"].set_tooltip_text("Accent colours need GNOME 47+ or Ubuntu's Yaru theme")
                w["accent"].connect("changed", self.on_combo, mode, "accent")
                g.attach(lab("Accent colour"), 0, r, 1, 1)
                g.attach(w["accent"], 1, r, 2, 1)
                r += 1

                w["browser"] = Gtk.ComboBoxText()
                w["browser"].append("", "System default")
                for prof in profiles:
                    w["browser"].append(prof["id"], prof["label"])
                w["browser"].connect("changed", self.on_combo, mode, "browser")
                g.attach(lab("Browser"), 0, r, 1, 1)
                g.attach(w["browser"], 1, r, 2, 1)
                r += 1

                # Claude Code model used in this mode (terminal + VS Code)
                w["model"] = Gtk.ComboBoxText()
                for val, name, desc in models.CHOICES:
                    w["model"].append(val, name if not val else f"{name} — {desc}")
                w["model"].append("__custom__", "Other model name…")
                w["model"].set_tooltip_text("The model new Claude Code chats use in this mode, in the "
                                            "terminal and in VS Code. Applied when you switch to it.")
                w["model"].connect("changed", self.on_model, mode)
                w["model_custom"] = Gtk.Entry(placeholder_text="e.g. claude-opus-5-5")
                w["model_custom"].set_no_show_all(True)
                w["model_custom"].connect("activate", self.on_model_custom, mode)
                w["model_custom"].connect("focus-out-event",
                                          lambda e, _ev, m=mode: self.on_model_custom(e, m) or False)
                g.attach(lab("Claude model"), 0, r, 1, 1)
                g.attach(w["model"], 1, r, 2, 1)
                r += 1
                g.attach(w["model_custom"], 1, r, 2, 1)
                r += 1

                cap = Gtk.Button(label="Use my current desktop look")
                cap.set_tooltip_text("Save the wallpaper and accent colour you have right now "
                                     "for this mode")
                cap.connect("clicked", self.on_capture, mode)
                g.attach(cap, 1, r, 2, 1)

            help_ = Gtk.Label(xalign=0)
            help_.set_line_wrap(True)
            help_.set_max_width_chars(90)
            help_.set_markup(
                "<b>Setup:</b> with Claude Code logged in to your personal account press "
                "<i>Save current login here</i> under Personal. Then press <i>Log in with another "
                "account…</i>, type <tt>/login</tt> in the terminal, sign in with your company email "
                "and press <i>Save current login here</i> under Office.\n"
                "<b>Switch</b> with the toggle in the actions bar (right-click the top-bar icon), on "
                "the meter, or in the meter's right-click menu: Claude Code (terminal + VS Code) "
                "and its model, the wallpaper, accent colour and badge all change together.\n"
                "<small>Changes here are saved immediately. Browsers can't be switched by an app — "
                "the chosen profile is used for the gadget's claude.ai links.</small>")
            box.pack_start(help_, False, False, 0)

            btns = Gtk.Box(spacing=8)
            login = Gtk.Button(label="Log in with another account…")
            login.connect("clicked", lambda *_: self.on_login())
            close = Gtk.Button(label="Close")
            close.connect("clicked", lambda *_: self.hide())
            credit = Gtk.Label()
            credit.set_markup(f"<small>Claude Usage Gadget v{VERSION} · developed by "
                              f"{DEVELOPER}</small>")
            credit.get_style_context().add_class("dim-label")
            btns.pack_start(login, False, False, 0)
            btns.pack_end(close, False, False, 0)
            btns.pack_end(credit, False, False, 12)
            box.pack_start(btns, False, False, 4)
            self._poll = None
            self.load_custom()

        def _frame_title(self, mode):
            lbl = Gtk.Label()
            lbl.set_margin_start(4)
            lbl.set_margin_end(4)
            self.w.setdefault("_titles", {})[mode] = lbl
            return lbl

        # ---- load / save ------------------------------------------------
        def load_custom(self):
            self._loading = True
            cfg = load_config()
            for mode in accounts.MODES:
                m, w = mode_cfg(cfg, mode), self.w[mode]
                w["name"].set_text(mode_name(mode, cfg))
                w["icon"].set_text(mode_icon(mode, cfg))
                rgba = Gdk.RGBA()
                rgba.parse(mode_color(mode, cfg))
                w["color"].set_rgba(rgba)
                path = look.uri_to_path(m.get("wallpaper") or "")
                if path and os.path.exists(path):
                    w["wall"].set_filename(path)
                else:
                    w["wall"].unselect_all()
                w["accent"].set_active_id(m.get("accent") or "")
                if w["accent"].get_active_id() is None:
                    w["accent"].set_active_id("")
                w["browser"].set_active_id(m.get("browser") or "")
                if w["browser"].get_active_id() is None:
                    w["browser"].set_active_id("")
                want = (m.get("model") or "").strip()
                known = any(want == v for v, _n, _d in models.CHOICES)
                w["model"].set_active_id(want if known else "__custom__")
                w["model_custom"].set_text("" if known else want)
                w["model_custom"].set_visible(not known)
                self._update_title(mode, cfg)
            self._loading = False

        def _update_title(self, mode, cfg=None):
            cfg = cfg or load_config()
            t = self.w["_titles"][mode]
            name = GLib.markup_escape_text(f" {mode_icon(mode, cfg)} {mode_name(mode, cfg)} ")
            t.set_markup(f"<b><span foreground='{mode_color(mode, cfg)}'>{name}</span></b>"
                         + ("  <small>(active)</small>" if mode == CURRENT_MODE else ""))

        def _changed(self, mode, key, value):
            if self._loading:
                return
            cfg = set_mode_setting(mode, key, value)
            mon.cfg = cfg
            self._update_title(mode, cfg)
            if mode == CURRENT_MODE and key in ("wallpaper", "wallpaper_dark", "accent"):
                look.apply(mode_cfg(cfg, mode))           # see it right away
            if mode == CURRENT_MODE and key == "model":
                try:
                    if models.apply(value):
                        send_notification("Claude model changed",
                                          f"New Claude Code chats use {models.label(value)}.", "low")
                except models.ModelError as e:
                    send_notification("Couldn't change the Claude model", str(e), "normal")
            self.g.sync_mode_menus()
            self.g.update_ui()

        def on_text(self, entry, mode, key):
            self._changed(mode, key, entry.get_text().strip())

        def on_color(self, btn, mode):
            c = btn.get_rgba()
            self._changed(mode, "color", "#%02x%02x%02x" % (int(c.red * 255), int(c.green * 255),
                                                          int(c.blue * 255)))

        def on_wall(self, chooser, mode):
            path = chooser.get_filename() or ""
            self._changed(mode, "wallpaper", look.to_uri(path))
            self._changed(mode, "wallpaper_dark", "")

        def on_wall_clear(self, _b, mode):
            self._changed(mode, "wallpaper", "")
            self._changed(mode, "wallpaper_dark", "")
            self.load_custom()

        def on_combo(self, combo, mode, key):
            self._changed(mode, key, combo.get_active_id() or "")

        def on_model(self, combo, mode):
            val = combo.get_active_id() or ""
            custom = self.w[mode]["model_custom"]
            custom.set_visible(val == "__custom__")
            if val == "__custom__":
                if not self._loading:
                    custom.grab_focus()
                return
            self._changed(mode, "model", val)

        def on_model_custom(self, entry, mode):
            val = entry.get_text().strip()
            if self._loading or not val:
                return
            if not models.valid(val):
                entry.get_style_context().add_class("error")
                return
            entry.get_style_context().remove_class("error")
            if val != (mode_cfg(load_config(), mode).get("model") or ""):
                self._changed(mode, "model", val)

        def on_capture(self, _b, mode):
            cur = look.capture()
            for k, v in cur.items():
                self._changed(mode, k, v)
            self.load_custom()
            send_notification(f"{mode_name(mode)} look saved",
                              "Your current wallpaper and accent colour will be used for this mode.",
                              "low")

        # ---- window -----------------------------------------------------
        def show(self):
            self.load_custom()
            self.refresh()
            self.win.show_all()
            self.win.present()
            if not self._poll:
                self._poll = GLib.timeout_add(1500, self._tick)

        def hide(self):
            self.win.hide()
            if self._poll:
                GLib.source_remove(self._poll)
                self._poll = None

        def _tick(self):
            if not self.win.get_visible():
                self._poll = None
                return False
            self.refresh()
            return True

        def refresh(self):
            try:
                st = accounts.status()
            except accounts.AccountError as e:
                self.live.set_text(str(e))
                return
            who = GLib.markup_escape_text(st["live_email"] or "(no email found)")
            if not st["logged_in"]:
                txt = "Claude Code is <b>not logged in</b>. Run <tt>claude</tt> and log in first."
            elif st["active"]:
                txt = (f"Claude Code is logged in as <b>{who}</b> — your "
                       f"<b>{GLib.markup_escape_text(mode_name(st['active']))}</b> account.")
            else:
                txt = f"Claude Code is logged in as <b>{who}</b> — not saved yet."
            self.live.set_markup(txt)
            for mode in accounts.MODES:
                e = st["slots"].get(mode)
                self.w[mode]["email"].set_markup(GLib.markup_escape_text(e) if e
                                                 else "<i>not set up</i>")
                self.w[mode]["save"].set_sensitive(st["logged_in"])
                self.w[mode]["logout"].set_sensitive(bool(e) or st["active"] == mode)
                self._update_title(mode)

        def _confirm(self, text):
            md = Gtk.MessageDialog(transient_for=self.win, flags=0,
                                   message_type=Gtk.MessageType.QUESTION,
                                   buttons=Gtk.ButtonsType.YES_NO, text=text)
            r = md.run()
            md.destroy()
            return r == Gtk.ResponseType.YES

        def on_save(self, _b, mode):
            st = accounts.status()
            live = st["live_email"]
            other = "office" if mode == "personal" else "personal"
            if st["active"] == other:
                if not self._confirm(f"{live} is already saved as your {mode_name(other)} "
                                     f"account. Save it as {mode_name(mode)} too?"):
                    return
            old = st["slots"].get(mode)
            if old and old != live and not self._confirm(
                    f"Replace the saved {mode_name(mode)} account ({old}) with {live}?"):
                return
            try:
                accounts.save_slot(mode, accounts.live_login())
            except accounts.AccountError as e:
                send_notification("Claude Usage", str(e), "normal")
                return
            if st["active"] in (None, mode) and mode == "personal":
                capture_look_if_empty(mode)
                self.load_custom()
            send_notification(f"Saved as {mode_name(mode)}", live or "Saved", "low")
            self.refresh()
            self.g.check_mode_change()
            self.g.sync_mode_menus()

        def on_logout(self, _b, mode):
            if self.g.logout(mode, parent=self.win):
                self.refresh()

        def on_login(self):
            st = accounts.status()
            if st["logged_in"] and not st["active"]:
                if self._confirm(f"Your current login ({st['live_email']}) isn't saved yet. "
                                 f"Save it as {mode_name('personal')} before logging in with "
                                 "another account?"):
                    accounts.save_slot("personal", accounts.live_login())
                    capture_look_if_empty("personal")
                    self.load_custom()
                    self.refresh()
            if not open_login_terminal():
                send_notification("Claude Usage", "Couldn't open a terminal. Open one yourself, "
                                  "run `claude` and type /login.", "normal")

    Gadget()
    import signal
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    Gtk.main()
    return 0


# --------------------------------------------------------------------------- #

def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["--hook"]:            # run by Claude Code (see hooks_setup.py)
        import hookclient
        try:
            return hookclient.main(args[1:])
        except Exception:  # noqa: BLE001  a hook must never break Claude Code
            return 0
    osname = "Windows" if IS_WIN else "macOS" if IS_MAC else "Linux"
    p = argparse.ArgumentParser(prog=APP_ID, description=f"Claude Usage Gadget {VERSION} for "
                                f"{osname} — developed by {DEVELOPER}")
    p.add_argument("--once", action="store_true", help="print current usage and exit")
    p.add_argument("--json", action="store_true", help="print raw usage JSON and exit")
    p.add_argument("--set-cookie", action="store_true", help="save a claude.ai sessionKey cookie")
    p.add_argument("--test-notify", action="store_true", help="send a test notification")
    p.add_argument("--diagnose", action="store_true", help="check setup and show the log")
    p.add_argument("--mode", nargs="?", const="status", choices=["personal", "office", "status"],
                   help="switch Claude Code (terminal + VS Code) to your personal/office account; "
                        "no value = show the current mode")
    p.add_argument("--model", nargs="?", const="status", metavar="NAME",
                   help="set the Claude Code model for the active mode: default, opus, sonnet, haiku, "
                        "fable, opusplan or a full model name; no value = show the models")
    p.add_argument("--claude-live", choices=["on", "off", "status"], metavar="on|off|status",
                   help="popups for Claude Code's questions and approvals + working/finished/stuck "
                        "status (adds or removes hooks in ~/.claude/settings.json)")
    p.add_argument("--check-update", action="store_true", help="check GitHub for a newer version")
    p.add_argument("--update", action="store_true", help="download and install the latest version")
    p.add_argument("--logout", choices=list(accounts.MODES), metavar="personal|office",
                   help="log out of your personal or office account (asks first)")
    p.add_argument("--save-account", choices=list(accounts.MODES), metavar="personal|office",
                   help="save the current Claude Code login as your personal or office account")
    p.add_argument("--preview", metavar="PNG", help="render the desktop gadget with your "
                   "current usage to a PNG image and exit")
    p.add_argument("--version", action="version",
                   version=f"Claude Usage Gadget {VERSION} — developed by {DEVELOPER}")
    a = p.parse_args(argv)
    global CURRENT_MODE
    CURRENT_MODE = detect_mode()
    if a.check_update or a.update:
        return cli_update(install=a.update)
    if a.logout:
        return cli_logout(a.logout)
    if a.model:
        return cli_model(a.model)
    if a.claude_live:
        return cli_claude_live(a.claude_live)
    if a.mode or a.save_account:
        return cli_mode(a.mode, a.save_account)
    if a.diagnose:
        return cli_diagnose()
    if a.preview:
        from desktop_gadget import render_png, set_theme
        try:
            from gi.repository import Gio, GLib  # type: ignore
            tw = ThemeWatcher(Gio, GLib, set_theme)
            tw.set_mode(load_config().get("theme", "system"))
        except Exception:  # noqa: BLE001
            set_theme(load_config().get("theme") == "dark")
        m = Monitor()
        m.check(notify=False)
        five = m.limits.get("five_hour")
        render_png(a.preview, gadget_data(m), (five["pct"] / 100) if five else 0.0)
        print(f"Saved {a.preview}")
        return 0
    if a.test_notify:
        send_notification("Claude Usage gadget", "Notifications are working 👍", "normal",
                          make_icon(42, "green"))
        return 0
    if a.set_cookie:
        return cli_set_cookie()
    if a.once or a.json:
        return cli_once(a.json)
    return run_gui()


if __name__ == "__main__":
    sys.exit(main())
