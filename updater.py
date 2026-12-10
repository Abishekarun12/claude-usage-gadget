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
ZIP_NAME = "claude-usage-gadget.zip"
SUMS_NAME = "SHA256SUMS"
CHECK_EVERY = 24 * 3600


class UpdateError(Exception):
    pass


def parse_version(v: str) -> tuple:
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


def _state_file() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state")))
    return base / "claude-usage-gadget" / "update.json"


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
    if ZIP_NAME not in assets or SUMS_NAME not in assets:
        raise UpdateError("The latest release is missing its download files.")
    return {"version": ".".join(map(str, parse_version(data.get("tag_name", "")))),
            "tag": data.get("tag_name", ""), "name": data.get("name") or data.get("tag_name", ""),
            "notes": (data.get("body") or "").strip(), "url": data.get("html_url") or RELEASES_PAGE,
            "zip_url": assets[ZIP_NAME], "sums_url": assets[SUMS_NAME],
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
    lines = [ln.strip("-*# ").strip() for ln in notes.splitlines() if ln.strip()]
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
    """Download + verify + unpack. Returns the folder that contains install.sh."""
    work = Path(tempfile.mkdtemp(prefix="cug-update-"))
    zip_bytes = _get(rel["zip_url"], timeout=120)
    sums = _get(rel["sums_url"]).decode(errors="replace")
    expected = None
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == ZIP_NAME:
            expected = parts[0].lower()
    if not expected:
        raise UpdateError("SHA256SUMS doesn't list the zip — update cancelled.")
    actual = hashlib.sha256(zip_bytes).hexdigest()
    if actual != expected:
        raise UpdateError("Downloaded file failed its checksum — update cancelled.")
    (work / ZIP_NAME).write_bytes(zip_bytes)
    with zipfile.ZipFile(work / ZIP_NAME) as zf:
        _safe_extract(zf, work / "src")
    hits = list((work / "src").glob("*/install.sh")) + list((work / "src").glob("install.sh"))
    if not hits:
        raise UpdateError("The update doesn't contain install.sh.")
    return hits[0].parent


def apply(src_dir: Path, from_version: str) -> subprocess.Popen:
    """Run install.sh --update detached: it stops this gadget, copies files, starts the new one."""
    log = Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache"))) / \
        "claude-usage-gadget" / "update.log"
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
