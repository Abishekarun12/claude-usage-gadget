"""
Bridge between Claude Code and the gadget.

Claude Code runs hookclient.py (through hooks in ~/.claude/settings.json) when it starts
working, uses a tool, needs a permission, asks a question, finishes or fails. hookclient
connects to this small server on 127.0.0.1 with a secret token, so the gadget can:

  * show what each Claude Code session is doing (working / needs you / finished / stuck)
  * pop up permission requests and questions, and send the answer back to Claude Code

No GUI code here: the GTK (Linux) and Qt (Windows / macOS) apps pass callbacks.
"""

from __future__ import annotations

import json
import os
import secrets
import select
import socket
import threading
import time
import uuid
from pathlib import Path

import paths

APP_ID = "claude-usage-gadget"
PROTOCOL = 1


def bridge_file() -> Path:
    return paths.state_home() / APP_ID / "bridge.json"


# ----------------------------------------------------------------------------- status

STATES = ("working", "waiting", "stuck", "finished", "idle")
# overall status = the most urgent state of any session
PRIORITY = {"waiting": 0, "stuck": 1, "working": 2, "finished": 3, "idle": 4}
COLORS = {"working": "#3584e4", "waiting": "#ff7800", "stuck": "#e01b24",
          "finished": "#2ec27e", "idle": "#9a9996"}
LABELS = {"working": "Working", "waiting": "Needs you", "stuck": "Stuck",
          "finished": "Finished", "idle": "Idle"}
FINISHED_KEEP = 30 * 60          # forget finished sessions after 30 min
GONE_KEEP = 6 * 3600             # forget anything silent for 6 h


class SessionTracker:
    """What every Claude Code session is doing, from the hook events."""

    def __init__(self, stuck_after: float = 300.0):
        self.stuck_after = stuck_after
        self.sessions: dict[str, dict] = {}
        self.lock = threading.Lock()

    def _get(self, ev: dict) -> dict:
        sid = ev.get("session_id") or "unknown"
        s = self.sessions.get(sid)
        if s is None:
            cwd = ev.get("cwd") or ""
            s = self.sessions[sid] = {
                "id": sid, "cwd": cwd, "project": os.path.basename(cwd.rstrip("/\\")) or cwd or "Claude Code",
                "state": "idle", "since": time.time(), "updated": time.time(), "detail": "",
                "error": "", "transcript": ev.get("transcript_path") or "", "pending": 0,
            }
        if ev.get("cwd"):
            s["cwd"] = ev["cwd"]
            s["project"] = os.path.basename(ev["cwd"].rstrip("/\\")) or ev["cwd"]
        if ev.get("transcript_path"):
            s["transcript"] = ev["transcript_path"]
        return s

    def _set(self, s: dict, state: str, detail: str = ""):
        if s["state"] != state:
            s["since"] = time.time()
        s["state"] = state
        s["detail"] = detail
        s["updated"] = time.time()
        if state != "stuck":
            s["error"] = ""

    def event(self, ev: dict) -> None:
        name = ev.get("hook_event_name", "")
        with self.lock:
            if name == "SessionEnd":
                self.sessions.pop(ev.get("session_id") or "unknown", None)
                return
            s = self._get(ev)
            if name == "SessionStart":
                if s["state"] == "idle":
                    self._set(s, "idle", "Ready")
            elif name == "UserPromptSubmit":
                self._set(s, "working", "Thinking…")
            elif name in ("PreToolUse", "PostToolUse", "PostToolUseFailure", "SubagentStop"):
                if s["pending"] and name == "PreToolUse" and ev.get("tool_name") == "AskUserQuestion":
                    return
                if not s["pending"]:
                    self._set(s, "working", describe_tool(ev) if name == "PreToolUse" else "Working…")
                else:
                    s["updated"] = time.time()
            elif name == "PermissionRequest":
                self._set(s, "waiting", "Wants to " + describe_tool(ev, verb=True))
            elif name == "Notification":
                kind = ev.get("notification_type", "")
                if kind in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog",
                            "agent_needs_input"):
                    self._set(s, "waiting", ev.get("message") or "Needs your input")
                elif kind == "idle_prompt" and s["state"] != "finished":
                    self._set(s, "finished", "Waiting for your next message")
            elif name == "Stop":
                if not ev.get("stop_hook_active"):
                    msg = (ev.get("last_assistant_message") or "").strip().splitlines()
                    self._set(s, "finished", (msg[0][:120] if msg else "Done"))
            elif name == "StopFailure":
                err = ev.get("error") or "unknown"
                self._set(s, "stuck", ERRORS.get(err, "Stopped by an error"))
                s["error"] = (ev.get("last_assistant_message") or "").strip()[:200]
            elif name == "Interrupt":
                self._set(s, "idle", "Stopped by you")

    def question_started(self, ev: dict, text: str) -> None:
        with self.lock:
            s = self._get(ev)
            s["pending"] += 1
            self._set(s, "waiting", text)

    def question_done(self, ev: dict, answered: bool) -> None:
        with self.lock:
            s = self._get(ev)
            s["pending"] = max(0, s["pending"] - 1)
            if not s["pending"]:
                self._set(s, "working" if answered else "waiting",
                          "Continuing…" if answered else "Waiting in Claude Code")

    def snapshot(self) -> list[dict]:
        """Sessions, most urgent first, with time-based states (stuck) applied."""
        now = time.time()
        out = []
        with self.lock:
            for sid in list(self.sessions):
                s = self.sessions[sid]
                quiet = now - s["updated"]
                if quiet > GONE_KEEP or (s["state"] in ("finished", "idle") and quiet > FINISHED_KEEP):
                    del self.sessions[sid]
                    continue
                v = dict(s)
                if v["state"] == "working" and quiet > self.stuck_after:
                    v["state"], v["detail"] = "stuck", f"No progress for {int(quiet // 60)} min"
                elif v["state"] == "waiting" and now - v["since"] > self.stuck_after:
                    v["state"], v["detail"] = "stuck", f"Waiting for you for {int((now - v['since']) // 60)} min"
                out.append(v)
        out.sort(key=lambda v: (PRIORITY[v["state"]], -v["updated"]))
        return out

    def overall(self) -> tuple[str, str, int]:
        """(state, text, number of sessions) for the indicator."""
        snap = self.snapshot()
        if not snap:
            return "idle", "No Claude Code activity", 0
        top = snap[0]
        text = f"{LABELS[top['state']]} · {top['project']}"
        if len(snap) > 1:
            text += f" (+{len(snap) - 1} more)"
        return top["state"], text, len(snap)


ERRORS = {"rate_limit": "Rate limit reached", "authentication_failed": "Login problem",
          "billing_error": "Billing problem", "server_error": "Claude server error",
          "invalid_request": "Request error", "max_output_tokens": "Reply too long",
          "unknown": "Stopped by an error"}

_TOOL_VERBS = {"Bash": "run a command", "Edit": "edit a file", "MultiEdit": "edit a file",
               "Write": "write a file", "NotebookEdit": "edit a notebook", "WebFetch": "fetch a web page",
               "WebSearch": "search the web", "Read": "read a file", "Task": "start a subagent",
               "Agent": "start a subagent", "AskUserQuestion": "ask you a question",
               "ExitPlanMode": "start on its plan"}


def describe_tool(ev: dict, verb: bool = False) -> str:
    tool = ev.get("tool_name") or "a tool"
    ti = ev.get("tool_input") or {}
    target = ti.get("file_path") or ti.get("notebook_path") or ti.get("url") or ti.get("query") \
        or ti.get("description") or ti.get("command") or ""
    target = os.path.basename(target) if (ti.get("file_path") or ti.get("notebook_path")) else target
    target = " ".join(str(target).split())[:70]
    if verb:
        base = _TOOL_VERBS.get(tool, f"use {tool}")
        return f"{base}: {target}" if target else base
    return f"{tool}: {target}" if target else f"Using {tool}"


# ----------------------------------------------------------------------------- requests

class Pending:
    """A permission request or question waiting for the user."""

    def __init__(self, kind: str, payload: dict, timeout: float):
        self.id = uuid.uuid4().hex[:12]
        self.kind = kind                    # "permission" | "question"
        self.payload = payload              # the Claude Code hook input
        self.created = time.time()
        self.deadline = self.created + timeout
        self.answer: dict | None = None
        self.done = threading.Event()
        self.cancelled = False

    def remaining(self) -> float:
        return max(0.0, self.deadline - time.time())


class BridgeServer:
    """Listens on 127.0.0.1 for hookclient. Callbacks run on the server's threads:
    the GUI must hop to its own thread (GLib.idle_add / Qt signal)."""

    def __init__(self, on_event, on_request, on_cancel, timeout: float = 60.0):
        self.on_event, self.on_request, self.on_cancel = on_event, on_request, on_cancel
        self.timeout = timeout
        self.token = secrets.token_hex(24)
        self.pending: dict[str, Pending] = {}
        self.sock: socket.socket | None = None
        self._stop = False

    # -- life cycle --
    def start(self) -> int:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        port = self.sock.getsockname()[1]
        self._write_file(port)
        threading.Thread(target=self._serve, daemon=True, name="cug-bridge").start()
        return port

    def stop(self) -> None:
        self._stop = True
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass
        try:
            data = json.loads(bridge_file().read_text())
            if data.get("pid") == os.getpid():
                bridge_file().unlink()
        except (OSError, ValueError):
            pass
        for p in list(self.pending.values()):
            p.cancelled = True
            p.done.set()

    def set_timeout(self, seconds: float) -> None:
        self.timeout = seconds
        if self.sock:
            self._write_file(self.sock.getsockname()[1])

    def _write_file(self, port: int) -> None:
        f = bridge_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"protocol": PROTOCOL, "port": port, "token": self.token, "pid": os.getpid(),
                       "timeout": self.timeout}, fh)
        os.replace(tmp, f)

    # -- answers from the GUI --
    def resolve(self, pid: str, answer: dict | None) -> None:
        """answer: {"behavior": "allow"/"deny", ...} for permissions, {"answers": {...}} for
        questions, or None to leave it to Claude Code's own prompt."""
        p = self.pending.get(pid)
        if p and not p.done.is_set():
            p.answer = answer
            p.done.set()

    # -- networking --
    def _serve(self):
        while not self._stop:
            try:
                conn, addr = self.sock.accept()
            except OSError:
                return
            if addr[0] != "127.0.0.1":
                conn.close()
                continue
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket):
        try:
            conn.settimeout(5)
            req = json.loads(_read_line(conn))
            if not secrets.compare_digest(str(req.get("token", "")), self.token):
                _send(conn, {"ok": False, "error": "bad token"})
                return
            kind, payload = req.get("kind"), req.get("payload") or {}
            if kind == "event":
                _send(conn, {"ok": True})
                self.on_event(payload)
                return
            if kind not in ("permission", "question"):
                _send(conn, {"ok": False, "error": "unknown request"})
                return
            p = Pending(kind, payload, min(float(req.get("timeout") or self.timeout), self.timeout))
            self.pending[p.id] = p
            self.on_request(p)
            conn.settimeout(None)
            # wait for the user, the deadline, or Claude Code giving up (client hangs up)
            while not p.done.wait(0.3):
                if p.remaining() <= 0 or _closed(conn):
                    p.cancelled = True
                    break
            self.pending.pop(p.id, None)
            if p.cancelled or p.answer is None:
                self.on_cancel(p)
                _send(conn, {"ok": True, "answer": None})
            else:
                _send(conn, {"ok": True, "answer": p.answer})
        except (OSError, ValueError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


def _read_line(conn: socket.socket, limit: int = 4 * 1024 * 1024) -> str:
    buf = b""
    while b"\n" not in buf:
        chunk = conn.recv(65536)
        if not chunk:
            break
        buf += chunk
        if len(buf) > limit:
            raise ValueError("request too large")
    return buf.split(b"\n", 1)[0].decode("utf-8")


def _send(conn: socket.socket, obj: dict) -> None:
    try:
        conn.sendall((json.dumps(obj) + "\n").encode("utf-8"))
    except OSError:
        pass


def _closed(conn: socket.socket) -> bool:
    try:
        r, _, _ = select.select([conn], [], [], 0)
        if r:
            return conn.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True
    return False
