#!/usr/bin/env python3
"""
Claude Code hook for Claude Usage Gadget.

Claude Code runs this for the hook events set up by the gadget (see hooks_setup.py),
with the event as JSON on stdin. It forwards the event to the running gadget:

  * status events (UserPromptSubmit, PreToolUse, Stop, StopFailure, …): fire and forget
  * PermissionRequest: the gadget shows Approve / Always allow / Reject, and the answer
    is printed as the hook's decision
  * PreToolUse for AskUserQuestion: the gadget shows the question, and the picked
    answers are passed back as the tool's input

If the gadget isn't running, or nobody answers in time, it prints nothing, and Claude
Code asks in the terminal / VS Code as usual. It never blocks Claude for longer than the
popup timeout, and never fails the hook (always exits 0).
"""

from __future__ import annotations

import json
import os
import socket
import sys

# same folder as the app's modules (installed copy, or inside the built app)
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

DENY_MESSAGE = "The user rejected this in the Claude Usage Gadget popup."


def _bridge() -> dict | None:
    try:
        import paths
        with open(paths.state_home() / "claude-usage-gadget" / "bridge.json", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, ImportError):
        return None


def _ask(info: dict, kind: str, payload: dict, wait: float) -> dict | None:
    """Send to the gadget; returns its reply or None (not running, timed out…)."""
    try:
        s = socket.create_connection(("127.0.0.1", int(info["port"])), timeout=2)
    except (OSError, KeyError, ValueError):
        return None
    try:
        s.sendall((json.dumps({"token": info.get("token"), "kind": kind, "payload": payload,
                               "timeout": wait}) + "\n").encode("utf-8"))
        s.settimeout(wait + 5 if kind != "event" else 3)
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
        return json.loads(buf.split(b"\n", 1)[0].decode("utf-8")) if buf else None
    except (OSError, ValueError):
        return None
    finally:
        try:
            s.close()
        except OSError:
            pass


def _out(obj: dict) -> None:
    if sys.stdout is not None:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()


def permission_output(answer: dict, ev: dict) -> dict:
    decision: dict = {"behavior": "allow" if answer.get("behavior") == "allow" else "deny"}
    if decision["behavior"] == "allow":
        if answer.get("updatedPermissions"):
            decision["updatedPermissions"] = answer["updatedPermissions"]
        if ev.get("tool_name") == "ExitPlanMode" and isinstance(ev.get("tool_input"), dict):
            decision["updatedInput"] = ev["tool_input"]
    else:
        note = (answer.get("message") or "").strip()
        decision["message"] = DENY_MESSAGE + (f" They said: {note}" if note else "")
        if answer.get("interrupt"):
            decision["interrupt"] = True
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


def question_output(answer: dict, ev: dict) -> dict:
    new_input = dict(ev.get("tool_input") or {})
    new_input["answers"] = answer["answers"]
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                   "updatedInput": new_input}}


def _fix_streams() -> None:
    """The windowed Windows app may start without sys.stdin / sys.stdout even though Claude
    Code gives it pipes: open them from the process's standard handles."""
    if os.name != "nt" or (sys.stdin is not None and sys.stdout is not None):
        return
    import ctypes
    import msvcrt
    k32 = ctypes.windll.kernel32
    k32.GetStdHandle.restype = ctypes.c_void_p
    for attr, num, flags, mode in (("stdin", -10, os.O_RDONLY, "r"), ("stdout", -11, os.O_WRONLY, "w")):
        if getattr(sys, attr) is not None:
            continue
        h = k32.GetStdHandle(num)
        if not h or h == ctypes.c_void_p(-1).value:
            continue
        try:
            fd = msvcrt.open_osfhandle(h, flags)
            setattr(sys, attr, open(fd, mode, encoding="utf-8", closefd=False))
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    _fix_streams()
    if sys.stdin is None:
        return 0
    try:
        raw = sys.stdin.buffer.read()
        ev = json.loads(raw.decode("utf-8") or "{}")
    except (OSError, ValueError):
        return 0
    if not isinstance(ev, dict):
        return 0
    info = _bridge()
    if not info:
        return 0
    name = ev.get("hook_event_name", "")
    tool = ev.get("tool_name", "")
    wait = float(info.get("timeout") or 60)

    if name == "PermissionRequest" and tool != "AskUserQuestion":
        reply = _ask(info, "permission", ev, wait)
        answer = (reply or {}).get("answer")
        if answer and answer.get("behavior") in ("allow", "deny"):
            _out(permission_output(answer, ev))
        return 0

    if name == "PreToolUse" and tool == "AskUserQuestion" and "--question" in (argv or []):
        qs = (ev.get("tool_input") or {}).get("questions")
        if not isinstance(qs, list) or not qs:
            return 0
        reply = _ask(info, "question", ev, wait)
        answer = (reply or {}).get("answer")
        if answer and isinstance(answer.get("answers"), dict) and answer["answers"]:
            _out(question_output(answer, ev))
        return 0

    # everything else is a status update
    slim = {k: ev.get(k) for k in ("hook_event_name", "session_id", "cwd", "transcript_path",
                                   "tool_name", "notification_type", "message", "error",
                                   "stop_hook_active", "reason", "source") if k in ev}
    if "tool_input" in ev and isinstance(ev["tool_input"], dict):
        ti = ev["tool_input"]
        slim["tool_input"] = {k: str(ti[k])[:300] for k in ("file_path", "notebook_path", "url", "query",
                                                            "description", "command") if k in ti}
    if "last_assistant_message" in ev:
        slim["last_assistant_message"] = str(ev.get("last_assistant_message") or "")[:400]
    _ask(info, "event", slim, 3)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:  # noqa: BLE001  a hook must never break Claude Code
        sys.exit(0)
