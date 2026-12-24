"""
Self-update from GitHub Releases.

* Checks https://api.github.com/repos/<REPO>/releases/latest (at most once a day).
* A release has two assets: claude-usage-gadget.zip and SHA256SUMS.
* The zip is downloaded, its SHA-256 checked against SHA256SUMS, unpacked safely,
  and its install.sh run with --update (no sudo needed; it only copies files and
  restarts the gadget).
"""

from __future__ import annotations

import hashlib
import sys
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

REPO = "Abishekarun12/claude-usage-gadget"
API_LATEST = os.environ.get("CUG_UPDATE_API",   # override only for testing
                            f"https://api.github.com/repos/{REPO}/releases/latest")
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ZIP_NAME = "claude-usage-gadget.zip"                 # Linux
WIN_SETUP = "ClaudeUsageGadget-Setup.exe"             # Windows, installed
WIN_PORTABLE = "ClaudeUsageGadget-Portable.exe"       # Windows, portable
MAC_DMG = "ClaudeUsageGadget-mac.dmg"                # macOS (Apple Silicon)
MAC_APP = "Claude Usage Gadget.app"
SUMS_NAME = "SHA256SUMS"
IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"


def is_portable() -> bool:
    """Windows: running the single portable exe (not from the installed folder)."""
    if not IS_WIN or not getattr(sys, "frozen", False):
        return False
    installed = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "ClaudeUsageGadget"
    return not str(Path(sys.executable).resolve()).lower().startswith(str(installed).lower())


def wanted_asset() -> str:
    if IS_WIN:
        return WIN_PORTABLE if is_portable() else WIN_SETUP
    if IS_MAC:
        return MAC_DMG
    return ZIP_NAME
CHECK_EVERY = 24 * 3600


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _state_file() -> Path:
    import paths
    return paths.state_home() / "claude-usage-gadget" / "update.json"


def load_state() -> dict:
    try:
        return json.loads(_state_file().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(st: dict) -> None:
    f = _state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(st, indent=2))


def _get(url: str, timeout: float = 30, accept: str = "application/octet-stream") -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "claude-usage-gadget-updater",
                                               "Accept": accept})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("No release published yet.") from e
        if e.code in (403, 429):
            raise UpdateError("GitHub is rate-limiting update checks; will try later.") from e
        raise UpdateError(f"GitHub returned HTTP {e.code}") from e
    except (urllib.error.URLError, TimeoutError) as e:
        raise UpdateError(f"Can't reach GitHub ({getattr(e, 'reason', e)})") from e


def latest_release(api_url: str = API_LATEST) -> dict:
    data = json.loads(_get(api_url, accept="application/vnd.github+json").decode())
    assets = {a.get("name"): a.get("browser_download_url") for a in data.get("assets", [])}
    name = wanted_asset()
    if name not in assets or SUMS_NAME not in assets:
        raise UpdateError("The latest release is missing its download files.")
    return {"version": ".".join(map(str, parse_version(data.get("tag_name", "")))),
            "tag": data.get("tag_name", ""), "name": data.get("name") or data.get("tag_name", ""),
            "notes": (data.get("body") or "").strip(), "url": data.get("html_url") or RELEASES_PAGE,
            "asset": name, "asset_url": assets[name], "zip_url": assets[name],
            "sums_url": assets[SUMS_NAME],
            "published": data.get("published_at", "")}


def check(current: str, force: bool = False, api_url: str = API_LATEST) -> dict | None:
    """Newer release info, or None. Without force, asks GitHub at most once a day."""
    st = load_state()
    if not force and time.time() - float(st.get("last_check", 0)) < CHECK_EVERY:
        cached = st.get("latest")
        if cached and parse_version(cached["version"]) > parse_version(current) \
                and cached["version"] != st.get("skipped"):
            return cached
        return None
    rel = latest_release(api_url)
    st.update(last_check=time.time(), latest=rel)
    save_state(st)
    if parse_version(rel["version"]) > parse_version(current):
        if not force and rel["version"] == st.get("skipped"):
            return None
        return rel
    return None


def skip(version: str) -> None:
    st = load_state()
    st["skipped"] = version
    save_state(st)


def short_notes(notes: str, limit: int = 220) -> str:
    """The first lines of the release notes, as plain text for a notification."""
    import re
    lines = []
    for ln in notes.splitlines():
        ln = re.sub(r"\*\*|__|`|\[([^\]]*)\]\([^)]*\)", lambda m: m.group(1) or "", ln.strip())
        ln = ln.strip("-*# ").strip()
        if ln and ln.lower() not in ("added", "changed", "fixed", "removed", "---"):
            lines.append(ln)
    text = " · ".join(ln for ln in lines if ln)[:limit]
    return text + ("…" if len(text) == limit else "")


def _safe_extract(zf: zipfile.ZipFile, dest: Path) -> None:
    dest = dest.resolve()
    for m in zf.infolist():
        target = (dest / m.filename).resolve()
        if not str(target).startswith(str(dest) + os.sep) and target != dest:
            raise UpdateError(f"Unsafe path in update: {m.filename}")
    zf.extractall(dest)


def download(rel: dict) -> Path:
    """Download + verify (SHA-256). Linux: unpacks and returns the folder with install.sh.
    Windows: returns the verified .exe."""
    name = rel.get("asset") or ZIP_NAME
    work = Path(tempfile.mkdtemp(prefix="cug-update-"))
    zip_bytes = _get(rel.get("asset_url") or rel["zip_url"], timeout=180)
    sums = _get(rel["sums_url"]).decode(errors="replace")
    expected = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == name:
            expected = parts[0].lower()
    if not expected:
        raise UpdateError("SHA256SUMS doesn't list the download — update cancelled.")
    actual = hashlib.sha256(zip_bytes).hexdigest()
    if actual != expected:
        raise UpdateError("Downloaded file failed its checksum — update cancelled.")
    if name.endswith((".exe", ".dmg")):
        exe = work / name
        exe.write_bytes(zip_bytes)
        return exe
    (work / ZIP_NAME).write_bytes(zip_bytes)
    with zipfile.ZipFile(work / ZIP_NAME) as zf:
        _safe_extract(zf, work / "src")
    hits = list((work / "src").glob("*/install.sh")) + list((work / "src").glob("install.sh"))
    if not hits:
        raise UpdateError("The update doesn't contain install.sh.")
    return hits[0].parent


def _result_file() -> Path:
    import paths
    return paths.cache_home() / "claude-usage-gadget" / "update-result.json"


def apply_windows(exe: Path, from_version: str, to_version: str) -> None:
    """Installed: run the new setup silently (it closes us and starts the new version).
    Portable: swap our exe for the new one and start it."""
    rf = _result_file()
    rf.parent.mkdir(parents=True, exist_ok=True)
    rf.write_text(json.dumps({"from": from_version, "to": to_version, "relogin": False}))
    flags = 0x00000008 | 0x00000200          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    if exe.name == WIN_SETUP:
        subprocess.Popen([str(exe), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                          "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS"],
                         creationflags=flags, close_fds=True)
        return
    me = Path(sys.executable)
    old = me.with_suffix(".old.exe")
    try:
        if old.exists():
            old.unlink()
        me.rename(old)                       # a running exe can be renamed, not overwritten
        shutil.copy2(exe, me)
    except OSError as e:
        if old.exists() and not me.exists():
            old.rename(me)
        raise UpdateError(f"Couldn't replace the app file: {e}") from e
    subprocess.Popen([str(me), "--cmd", "after-update"], creationflags=flags, close_fds=True)


def mac_app_bundle() -> Path | None:
    """…/Claude Usage Gadget.app when running as the built Mac app."""
    if not (IS_MAC and getattr(sys, "frozen", False)):
        return None
    p = Path(sys.executable).resolve()
    for parent in p.parents:
        if parent.suffix == ".app":
            return parent
    return None


def apply_mac(dmg: Path, from_version: str, to_version: str) -> None:
    """Swap the .app for the one in the new DMG once this copy has quit, then start it.
    The caller quits the app right after this returns."""
    app = mac_app_bundle()
    if not app:
        raise UpdateError("Updates work only for the app in your Applications folder.")
    if str(app).startswith("/Volumes/") or not os.access(app.parent, os.W_OK):
        raise UpdateError(f"Drag {MAC_APP} into Applications first, then update.")
    rf = _result_file()
    rf.parent.mkdir(parents=True, exist_ok=True)
    rf.write_text(json.dumps({"from": from_version, "to": to_version, "relogin": False}))
    import shlex
    work = dmg.parent
    mnt = work / "mnt"
    script = work / "swap.sh"
    q = shlex.quote
    script.write_text(f"""#!/bin/bash
# waits for the old app to quit, then replaces it with the new version
for i in $(seq 1 120); do kill -0 {os.getpid()} 2>/dev/null || break; sleep 0.5; done
set -e
mkdir -p {q(str(mnt))}
hdiutil attach -nobrowse -readonly -noautoopen -mountpoint {q(str(mnt))} {q(str(dmg))}
rm -rf {q(str(app) + ".new")}
ditto {q(str(mnt / MAC_APP))} {q(str(app) + ".new")}
hdiutil detach {q(str(mnt))} -quiet || true
rm -rf {q(str(app))}
mv {q(str(app) + ".new")} {q(str(app))}
xattr -dr com.apple.quarantine {q(str(app))} 2>/dev/null || true
open {q(str(app))}
""")
    script.chmod(0o755)
    import paths
    log = paths.cache_home() / "claude-usage-gadget" / "update.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["/bin/bash", str(script)], stdout=open(log, "a"), stderr=subprocess.STDOUT,
                     stdin=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def cleanup_portable_leftover() -> None:
    if IS_WIN and getattr(sys, "frozen", False):
        old = Path(sys.executable).with_suffix(".old.exe")
        try:
            if old.exists():
                old.unlink()
        except OSError:
            pass


def apply(src_dir: Path, from_version: str) -> subprocess.Popen:
    """Run install.sh --update detached: it stops this gadget, copies files, starts the new one."""
    import paths
    log = paths.cache_home() / "claude-usage-gadget" / "update.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CUG_UPDATE_FROM=from_version)
    fh = open(log, "a")
    return subprocess.Popen(["bash", str(src_dir / "install.sh"), "--update"], cwd=str(src_dir),
                            stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            start_new_session=True, env=env)


def cleanup_old() -> None:
    for d in Path(tempfile.gettempdir()).glob("cug-update-*"):
        if time.time() - d.stat().st_mtime > 3600:
            shutil.rmtree(d, ignore_errors=True)
