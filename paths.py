"""
Where things live on each platform, and a cross-platform file lock.

Linux:   ~/.config, ~/.local/state, ~/.cache, ~/.local/share   (XDG, overridable by env)
Windows: %APPDATA%\\ClaudeUsageGadget (settings),
         %LOCALAPPDATA%\\ClaudeUsageGadget\\{state,cache,data}
"""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

IS_WIN = os.name == "nt"
APP_DIR_WIN = "ClaudeUsageGadget"


def _home() -> Path:
    return Path(os.environ.get("HOME") or os.environ.get("USERPROFILE") or str(Path.home()))


def _win_local() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(_home() / "AppData" / "Local"))) / APP_DIR_WIN


def config_home() -> Path:
    if IS_WIN:
        return Path(os.environ.get("APPDATA", str(_home() / "AppData" / "Roaming"))) / APP_DIR_WIN
    return Path(os.environ.get("XDG_CONFIG_HOME", str(_home() / ".config")))


def state_home() -> Path:
    if IS_WIN:
        return _win_local() / "state"
    return Path(os.environ.get("XDG_STATE_HOME", str(_home() / ".local" / "state")))


def cache_home() -> Path:
    if IS_WIN:
        return _win_local() / "cache"
    return Path(os.environ.get("XDG_CACHE_HOME", str(_home() / ".cache")))


def data_home() -> Path:
    if IS_WIN:
        return _win_local() / "data"
    return Path(os.environ.get("XDG_DATA_HOME", str(_home() / ".local" / "share")))


@contextlib.contextmanager
def file_lock(path: Path, blocking: bool = True):
    """Exclusive lock on `path` (created if needed). Yields True if locked, False if
    non-blocking and someone else holds it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path, "a+")
    locked = False
    try:
        if IS_WIN:
            import msvcrt
            fh.seek(0)
            mode = msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK
            try:
                msvcrt.locking(fh.fileno(), mode, 1)
                locked = True
            except OSError:
                locked = False
        else:
            import fcntl
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
                locked = True
            except OSError:
                locked = False
        yield locked
    finally:
        if locked:
            try:
                if IS_WIN:
                    import msvcrt
                    fh.seek(0)
                    msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fh, fcntl.LOCK_UN)
            except OSError:
                pass
        fh.close()
