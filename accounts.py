"""
Personal / Office account switching for Claude Code (terminal + VS Code).

Claude Code on Linux keeps its login in two places:
  * ~/.claude/.credentials.json  ->  "claudeAiOauth"  (the tokens)
  * ~/.claude.json               ->  "oauthAccount"   (who is logged in: email, org)

The VS Code extension uses the same files, so swapping just those two keys
switches both. Nothing else in either file is touched (projects, MCP servers,
settings stay as they are).

Saved logins live in ~/.local/share/claude-usage-gadget/accounts/<mode>/
(folder 700, files 600). Before switching away from an account its *live*
tokens are saved back first, because Claude Code rotates refresh tokens —
an old copy could otherwise be stale.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path

MODES = ("personal", "office")
MODE_LABELS = {"personal": "Personal", "office": "Office"}


def _home() -> Path:
    return Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))


def claude_dir() -> Path:
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env) if env else _home() / ".claude"


def creds_file() -> Path:
    return claude_dir() / ".credentials.json"


def claude_json() -> Path:
    # Claude Code keeps ~/.claude.json next to ~/.claude (or inside CLAUDE_CONFIG_DIR)
    env = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(env) / ".claude.json" if env else _home() / ".claude.json"


def store_dir() -> Path:
    import paths
    return paths.data_home() / "claude-usage-gadget" / "accounts"


def slot_dir(mode: str) -> Path:
    return store_dir() / mode


class AccountError(Exception):
    pass


# ----------------------------------------------------------------------------- io

def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as e:
        raise AccountError(f"Can't read {p}: {e}") from e


def _write_json_atomic(p: Path, data: dict, mode: int = 0o600) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".cug-tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    os.chmod(tmp, mode)
    os.replace(tmp, p)


def _secure_dir(p: Path) -> None:
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    for parent in (p.parent,):
        try:
            os.chmod(parent, 0o700)
        except OSError:
            pass



# ----------------------------------------------------------------------------- live tokens
# Linux / Windows: ~/.claude/.credentials.json.  macOS: the login Keychain, item
# "Claude Code-credentials" (same JSON), with the file as Claude Code's own fallback.

IS_MAC = sys.platform == "darwin"
KEYCHAIN_SERVICE = "Claude Code-credentials"


def _keychain_account() -> str:
    return os.environ.get("USER") or os.environ.get("LOGNAME") or "claude"


def _security(*args: str, stdin: str | None = None):
    import subprocess
    return subprocess.run(["/usr/bin/security", *args], input=stdin, capture_output=True,
                          text=True, timeout=20)


def _keychain_read() -> dict | None:
    """The Claude Code login from the Keychain, {} if the item holds nothing usable,
    None if there is no item."""
    try:
        r = _security("find-generic-password", "-s", KEYCHAIN_SERVICE, "-w")
    except (OSError, ValueError) as e:
        raise AccountError(f"Couldn't read the Keychain: {e}") from e
    if r.returncode != 0:
        return None
    try:
        d = json.loads(r.stdout.strip() or "{}")
        return d if isinstance(d, dict) else {}
    except json.JSONDecodeError:
        return {}


def _keychain_write(data: dict) -> None:
    # sent through `security -i` on stdin, hex-encoded, so the token never shows up in
    # the process list and needs no quoting
    hexed = json.dumps(data, separators=(",", ":")).encode().hex()
    acct = _keychain_account().replace('"', "")
    r = _security("-i", stdin=f'add-generic-password -U -a "{acct}" -s "{KEYCHAIN_SERVICE}" -X {hexed}\n')
    if r.returncode != 0 or "error" in (r.stderr or "").lower():
        raise AccountError(f"Couldn't save the login in the Keychain: {(r.stderr or '').strip()}")


def _keychain_delete() -> None:
    _security("delete-generic-password", "-s", KEYCHAIN_SERVICE)


def _use_keychain() -> bool:
    if not IS_MAC or os.environ.get("CUG_NO_KEYCHAIN"):
        return False
    # Claude Code falls back to the file only when the Keychain can't be used
    return _keychain_read() is not None or not creds_file().exists()


def read_creds() -> dict:
    """Claude Code's credentials JSON ({"claudeAiOauth": {...}, ...})."""
    if _use_keychain():
        return _keychain_read() or {}
    return _read_json(creds_file())


def write_creds(data: dict) -> None:
    if _use_keychain():
        if data:
            _keychain_write(data)
        else:
            _keychain_delete()
        return
    _write_json_atomic(creds_file(), data, 0o600)


# ----------------------------------------------------------------------------- live

def live_login() -> dict:
    """The login Claude Code is using right now: {"oauth": {...}|None, "account": {...}|None}."""
    creds = read_creds()
    cj = _read_json(claude_json())
    return {"oauth": creds.get("claudeAiOauth"), "account": cj.get("oauthAccount")}


def _identity(account: dict | None) -> str | None:
    if not account:
        return None
    return account.get("accountUuid") or account.get("emailAddress")


def email_of(account: dict | None) -> str:
    return (account or {}).get("emailAddress") or ""


# ----------------------------------------------------------------------------- slots

def load_slot(mode: str) -> dict | None:
    d = slot_dir(mode)
    oauth = _read_json(d / "credentials.json").get("claudeAiOauth")
    if not oauth:
        return None
    return {"oauth": oauth, "account": _read_json(d / "account.json").get("oauthAccount")}


def save_slot(mode: str, login: dict) -> None:
    if mode not in MODES:
        raise AccountError(f"Unknown mode {mode!r}")
    if not login.get("oauth"):
        raise AccountError("Claude Code isn't logged in, so there's nothing to save. "
                           "Run `claude` and log in first.")
    d = slot_dir(mode)
    _secure_dir(d)
    _write_json_atomic(d / "credentials.json", {"claudeAiOauth": login["oauth"]})
    _write_json_atomic(d / "account.json", {"oauthAccount": login.get("account") or {}})


def slot_email(mode: str) -> str:
    s = load_slot(mode)
    return email_of(s["account"]) if s else ""


def active_mode() -> str | None:
    """Which saved mode matches the live login (None = unknown / not saved)."""
    live = _identity(live_login()["account"])
    if not live:
        return None
    for m in MODES:
        s = load_slot(m)
        if s and _identity(s["account"]) == live:
            return m
    return None


def status() -> dict:
    live = live_login()
    return {
        "active": active_mode(),
        "live_email": email_of(live["account"]),
        "logged_in": bool(live["oauth"]),
        "slots": {m: slot_email(m) for m in MODES},
        "configured": {m: load_slot(m) is not None for m in MODES},
    }


# ----------------------------------------------------------------------------- switch

def _backup_live(tag: str) -> Path | None:
    """Copy the live login somewhere safe before overwriting it."""
    live = live_login()
    if not live["oauth"]:
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    d = store_dir() / "_backups" / f"{stamp}-{tag}"
    _secure_dir(d)
    _write_json_atomic(d / "credentials.json", {"claudeAiOauth": live["oauth"]})
    _write_json_atomic(d / "account.json", {"oauthAccount": live.get("account") or {}})
    # keep the 10 most recent backups
    backups = sorted((store_dir() / "_backups").iterdir())
    for old in backups[:-10]:
        shutil.rmtree(old, ignore_errors=True)
    return d


def _write_live(login: dict) -> None:
    creds = read_creds()
    creds["claudeAiOauth"] = login["oauth"]
    write_creds(creds)

    cj_path = claude_json()
    cj = _read_json(cj_path)
    if login.get("account"):
        cj["oauthAccount"] = login["account"]
    else:
        cj.pop("oauthAccount", None)
    keep = (cj_path.stat().st_mode & 0o777) if cj_path.exists() else 0o600
    _write_json_atomic(cj_path, cj, keep)


def switch_to(target: str) -> dict:
    """Make `target` the login used by Claude Code (terminal + VS Code).

    Returns {"changed": bool, "email": str, "backup": path|None}."""
    if target not in MODES:
        raise AccountError(f"Unknown mode {target!r}")
    slot = load_slot(target)
    if not slot:
        raise AccountError(f"No {MODE_LABELS[target]} account saved yet — set it up first.")

    current = active_mode()
    if current == target:
        return {"changed": False, "email": email_of(slot["account"]), "backup": None}

    backup = None
    live = live_login()
    if current:
        # save the live (possibly refreshed/rotated) tokens back into their slot
        save_slot(current, live)
    elif live["oauth"]:
        backup = _backup_live("unsaved-login")  # someone logged in manually: don't lose it

    _write_live(slot)
    return {"changed": True, "email": email_of(slot["account"]), "backup": backup}


def sync_active() -> None:
    """Keep the active slot fresh (Claude Code may have refreshed its tokens)."""
    m = active_mode()
    if m:
        save_slot(m, live_login())


# ----------------------------------------------------------------------------- refresh

TOKEN_URLS = ("https://platform.claude.com/v1/oauth/token",     # what current Claude Code uses
              "https://console.anthropic.com/v1/oauth/token")   # older endpoint (fallback)
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"               # Claude Code's public client id


class RefreshDead(AccountError):
    """The refresh token was rejected: the user has to log in again."""


def _expired(oauth: dict, margin_s: int = 120) -> bool:
    import time
    exp = oauth.get("expiresAt")
    if not exp:
        return False
    exp_s = exp / 1000 if exp > 1e11 else exp
    return exp_s - margin_s <= time.time()


def refresh_live(post_json, force: bool = False) -> bool:
    """Renew Claude Code's expired access token, exactly like Claude Code does.

    `post_json(url, body) -> (status, dict)` does the HTTP call.
    Refresh tokens are single-use, so the new pair is written back to
    ~/.claude/.credentials.json at once (atomic) and to the active saved slot.
    Returns True if the token was renewed. Nothing is changed if renewal fails."""
    import time
    import paths

    with paths.file_lock(store_dir() / ".refresh.lock"):
        creds = read_creds()          # re-read under the lock
        oauth = creds.get("claudeAiOauth") or {}
        if not oauth.get("refreshToken"):
            raise RefreshDead("Claude Code has no refresh token — run `claude` and /login.")
        if not force and not _expired(oauth):
            return False                          # Claude Code (or another run) already renewed it
        body = {"grant_type": "refresh_token", "refresh_token": oauth["refreshToken"],
                "client_id": CLIENT_ID}
        last_err = "no response"
        for url in TOKEN_URLS:
            try:
                status, data = post_json(url, body)
            except Exception as e:  # noqa: BLE001  network trouble: try the next endpoint
                last_err = str(e)
                continue
            if status == 200 and data.get("access_token"):
                mode = active_mode()              # before the identity could change
                new = dict(oauth)
                new["accessToken"] = data["access_token"]
                if data.get("refresh_token"):
                    new["refreshToken"] = data["refresh_token"]
                if data.get("expires_in"):
                    new["expiresAt"] = int((time.time() + float(data["expires_in"])) * 1000)
                if data.get("scope"):
                    new["scopes"] = data["scope"].split()
                fresh = read_creds()
                fresh["claudeAiOauth"] = new
                write_creds(fresh)
                if mode:
                    save_slot(mode, live_login())
                return True
            if status in (400, 401, 403) and isinstance(data, dict) and \
                    str(data.get("error", "")) in ("invalid_grant", "invalid_request", "unauthorized_client"):
                raise RefreshDead("Your Claude Code login has expired — run `claude` and type /login.")
            last_err = f"HTTP {status}"
        raise AccountError(f"Couldn't renew the Claude Code login ({last_err}); will retry.")


# ----------------------------------------------------------------------------- logout

def _cli_logout(claude_exe: str | None) -> bool:
    """Use Claude Code's own `claude auth logout` (it may also end the login on Anthropic's
    side). Only runs it after `claude auth --help` confirms the command exists."""
    import subprocess
    if not claude_exe or (not os.path.exists(claude_exe) and not shutil.which(claude_exe)):
        return False
    try:
        nw = {"creationflags": 0x08000000} if os.name == "nt" else {}
        h = subprocess.run([claude_exe, "auth", "--help"], capture_output=True, text=True,
                           timeout=15, stdin=subprocess.DEVNULL, **nw)
        if "logout" not in (h.stdout + h.stderr):
            return False
        r = subprocess.run([claude_exe, "auth", "logout"], capture_output=True, text=True,
                           timeout=30, stdin=subprocess.DEVNULL, **nw)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _clear_live() -> None:
    creds = read_creds()
    if "claudeAiOauth" in creds:
        creds.pop("claudeAiOauth")
        write_creds(creds)
    cj_path = claude_json()
    cj = _read_json(cj_path)
    if "oauthAccount" in cj:
        cj.pop("oauthAccount")
        keep = (cj_path.stat().st_mode & 0o777) if cj_path.exists() else 0o600
        _write_json_atomic(cj_path, cj, keep)


def logout(mode: str, claude_exe: str | None = None) -> dict:
    """Log out of one account: forget its saved login, and if it's the account Claude Code
    is using right now, log Claude Code out too.

    Returns {"email", "was_active", "used_cli"}."""
    if mode not in MODES:
        raise AccountError(f"Unknown mode {mode!r}")
    slot = load_slot(mode)
    was_active = active_mode() == mode
    if not slot and not was_active:
        raise AccountError(f"No {MODE_LABELS[mode]} account is saved.")
    email = email_of((slot or {}).get("account")) or email_of(live_login()["account"])
    used_cli = False
    if was_active:
        used_cli = _cli_logout(claude_exe)
        _clear_live()                      # make sure tokens + identity are gone either way
    shutil.rmtree(slot_dir(mode), ignore_errors=True)
    return {"email": email, "was_active": was_active, "used_cli": used_cli}
