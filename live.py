"""
"Claude live": what Claude Code is doing right now, and its questions / permission
requests as popups. GUI-independent part shared by the GTK (Linux) and Qt (Windows,
macOS) apps; they only draw the windows.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

import bridge
import hooks_setup
import models

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"

DEFAULTS = {"enabled": None,          # None = not asked yet, True / False = the user's choice
            "timeout": 60,            # seconds a popup waits before Claude Code asks itself
            "stuck_minutes": 5,
            "popups": True,           # show approval / question popups (else status only)
            "notify_finished": True}  # notification when a longer task finishes


def settings(cfg: dict) -> dict:
    out = dict(DEFAULTS)
    out.update(cfg.get("claude_live") or {})
    out["timeout"] = max(15, min(570, int(out.get("timeout") or 60)))
    out["stuck_minutes"] = max(1, min(120, int(out.get("stuck_minutes") or 5)))
    return out


# ----------------------------------------------------------------------------- hooks

def hook_command() -> str:
    """How Claude Code should start the hook client, quoted for its shell."""
    if getattr(sys, "frozen", False):            # the built Windows / Mac app
        exe = sys.executable.replace("\\", "/") if IS_WIN else sys.executable
        return f'"{exe}" --hook'
    script = os.path.join(os.path.dirname(os.path.realpath(__file__)), "hookclient.py")
    py = sys.executable or "python3"
    if IS_WIN:
        py, script = py.replace("\\", "/"), script.replace("\\", "/")
    return f'"{py}" "{script}"'


def sync_hooks(cfg: dict) -> str:
    """Make Claude Code's hooks match the setting. Returns '' or an error message."""
    st = settings(cfg)
    try:
        if st["enabled"]:
            hooks_setup.install(hook_command(), st["timeout"])
        elif st["enabled"] is False and hooks_setup.installed():
            hooks_setup.uninstall()
    except models.ModelError as e:
        return str(e)
    return ""


# ----------------------------------------------------------------------------- the server

class Live:
    """Owns the bridge server and the session tracker.

    gui_call(fn)        run fn on the GUI thread
    show_request(p)     open a popup for bridge.Pending p (GUI thread)
    close_request(p)    close it: answered elsewhere / timed out (GUI thread)
    changed()           status changed: redraw indicators (GUI thread)
    notify(t, b, u, actions)  desktop notification
    """

    def __init__(self, cfg, gui_call, show_request, close_request, changed, notify):
        self.cfg = settings(cfg)
        self.gui_call, self.show_request, self.close_request = gui_call, show_request, close_request
        self.changed, self.notify = changed, notify
        self.tracker = bridge.SessionTracker(self.cfg["stuck_minutes"] * 60)
        self.server: bridge.BridgeServer | None = None
        self.last_state: dict[str, str] = {}
        self.work_started: dict[str, float] = {}

    # life cycle
    def start(self) -> None:
        if self.server:
            return
        self.server = bridge.BridgeServer(self._on_event, self._on_request, self._on_cancel,
                                          self.cfg["timeout"])
        self.server.start()

    def stop(self) -> None:
        if self.server:
            self.server.stop()
            self.server = None

    def reconfigure(self, cfg: dict) -> None:
        self.cfg = settings(cfg)
        self.tracker.stuck_after = self.cfg["stuck_minutes"] * 60
        if self.server:
            self.server.set_timeout(self.cfg["timeout"])

    @property
    def running(self) -> bool:
        return self.server is not None

    # from the server threads
    def _on_event(self, ev: dict) -> None:
        self.tracker.event(ev)
        self.gui_call(self.tick)

    def _on_request(self, p: bridge.Pending) -> None:
        ev = p.payload
        if p.kind == "question":
            qs = (ev.get("tool_input") or {}).get("questions") or []
            self.tracker.question_started(ev, "Asks: " + str((qs[0] or {}).get("question", ""))[:100]
                                          if qs else "Has a question")
        else:
            self.tracker.event(ev)
        if not self.cfg["popups"]:
            self.server.resolve(p.id, None)
            return
        self.gui_call(lambda: (self.show_request(p), self.tick()))

    def _on_cancel(self, p: bridge.Pending) -> None:
        if p.kind == "question":
            self.tracker.question_done(p.payload, answered=False)
        self.gui_call(lambda: (self.close_request(p), self.tick()))

    # from the GUI
    def answer(self, p: bridge.Pending, answer: dict | None) -> None:
        if p.kind == "question":
            self.tracker.question_done(p.payload, answered=bool(answer))
        elif answer and answer.get("behavior") == "allow":
            self.tracker.event(dict(p.payload, hook_event_name="PostToolUse"))
        elif answer:
            self.tracker.event(dict(p.payload, hook_event_name="UserPromptSubmit"))
        if self.server:
            self.server.resolve(p.id, answer)
        self.tick()

    def tick(self) -> None:
        """Re-evaluate states (stuck after a while), notify about changes, redraw."""
        snap = self.tracker.snapshot()
        seen = set()
        for s in snap:
            seen.add(s["id"])
            old = self.last_state.get(s["id"])
            if s["state"] == "working" and old != "working":
                self.work_started.setdefault(s["id"], time.time())
            if old != s["state"]:
                self._announce(s, old)
            if s["state"] in ("finished", "idle"):
                self.work_started.pop(s["id"], None)
            self.last_state[s["id"]] = s["state"]
        for sid in list(self.last_state):
            if sid not in seen:
                del self.last_state[sid]
                self.work_started.pop(sid, None)
        self.changed()

    def _announce(self, s: dict, old: str | None) -> None:
        took = time.time() - self.work_started.get(s["id"], time.time())
        if s["state"] == "finished" and old in ("working", "stuck") and self.cfg["notify_finished"] \
                and took >= 30:              # quick replies don't need a notification
            self.notify(f"Claude finished · {s['project']}", s["detail"] or "Done", "low",
                        [("open in VS Code", lambda c=s["cwd"]: open_in_vscode(c))])
        elif s["state"] == "stuck":
            body = s["detail"] + (f"\n{s['error']}" if s.get("error") else "")
            self.notify(f"Claude is stuck · {s['project']}", body, "normal",
                        [("open in VS Code", lambda c=s["cwd"]: open_in_vscode(c))])


# ----------------------------------------------------------------------------- popup text

def request_view(p: bridge.Pending) -> dict:
    """Everything a popup shows, as plain data."""
    ev = p.payload
    ti = ev.get("tool_input") or {}
    tool = ev.get("tool_name") or "a tool"
    cwd = ev.get("cwd") or ""
    project = os.path.basename(cwd.rstrip("/\\")) or cwd or "Claude Code"
    v = {"project": project, "cwd": cwd, "tool": tool, "file": "", "title": "", "summary": "",
         "code": "", "old": "", "new": "", "suggestions": [], "questions": []}
    if p.kind == "question":
        v["title"] = "Claude has a question"
        v["questions"] = [q for q in ti.get("questions") or [] if isinstance(q, dict)]
        return v
    v["title"] = "Claude wants to " + bridge._TOOL_VERBS.get(tool, f"use {tool}")
    f = ti.get("file_path") or ti.get("notebook_path") or ""
    v["file"] = f
    if tool == "Bash":
        v["summary"] = ti.get("description") or ""
        v["code"] = ti.get("command") or ""
    elif tool in ("Edit",):
        v["summary"] = _rel(f, cwd)
        v["old"], v["new"] = ti.get("old_string") or "", ti.get("new_string") or ""
    elif tool == "MultiEdit":
        v["summary"] = _rel(f, cwd) + f" · {len(ti.get('edits') or [])} changes"
        edits = ti.get("edits") or []
        v["old"] = "\n…\n".join(str(e.get("old_string", "")) for e in edits[:4])
        v["new"] = "\n…\n".join(str(e.get("new_string", "")) for e in edits[:4])
    elif tool == "Write":
        v["summary"] = _rel(f, cwd) + (" (new file)" if f and not os.path.exists(f) else " (replaces the file)")
        v["code"] = ti.get("content") or ""
    elif tool == "WebFetch":
        v["summary"] = ti.get("url") or ""
        v["code"] = ti.get("prompt") or ""
    elif tool == "ExitPlanMode":
        v["title"] = "Claude's plan is ready"
        v["code"] = ti.get("plan") or ""
    else:
        v["summary"] = ti.get("description") or ""
        try:
            import json
            v["code"] = json.dumps(ti, indent=2, ensure_ascii=False)
        except (TypeError, ValueError):
            v["code"] = str(ti)
    v["code"] = _clip(v["code"])
    v["old"], v["new"] = _clip(v["old"], 40), _clip(v["new"], 40)
    v["suggestions"] = [(suggestion_text(s), s) for s in ev.get("permission_suggestions") or []
                        if isinstance(s, dict) and suggestion_text(s)]
    return v


def suggestion_text(s: dict) -> str:
    """'Always allow Bash(npm test:*) in this project' and the like."""
    kind = s.get("type")
    where = {"localSettings": "in this project (just you)", "projectSettings": "in this project",
             "userSettings": "everywhere", "session": "for this session"}.get(s.get("destination", ""), "")
    if kind == "addRules" and s.get("behavior", "allow") == "allow":
        rules = []
        for r in s.get("rules") or []:
            if isinstance(r, dict):
                name, content = r.get("toolName", ""), r.get("ruleContent")
                rules.append(f"{name}({content})" if content else name)
        if rules:
            return f"Always allow {', '.join(rules)} {where}".strip()
    if kind == "setMode" and s.get("mode"):
        names = {"acceptEdits": "accept all edits", "bypassPermissions": "allow everything",
                 "plan": "plan mode", "default": "ask every time"}
        return f"Switch to {names.get(s['mode'], s['mode'])} {where}".strip()
    if kind == "addDirectories" and s.get("directories"):
        return f"Allow access to {', '.join(map(str, s['directories']))} {where}".strip()
    return ""


def _rel(path: str, cwd: str) -> str:
    if path and cwd:
        try:
            r = os.path.relpath(path, cwd)
            if not r.startswith(".."):
                return r
        except ValueError:
            pass
    return path


def _clip(text: str, lines: int = 60, chars: int = 6000) -> str:
    text = str(text or "")
    parts = text.splitlines()
    if len(parts) > lines:
        text = "\n".join(parts[:lines]) + f"\n… ({len(parts) - lines} more lines)"
    return text if len(text) <= chars else text[:chars] + "\n…"


def answers_from(questions: list[dict], picked: dict[int, list[str]], other: dict[int, str]) -> dict:
    """Build AskUserQuestion's `answers` ({question text: label, …}; several labels joined
    with ", ")."""
    out = {}
    for i, q in enumerate(questions):
        labels = list(picked.get(i) or [])
        if other.get(i, "").strip():
            labels.append(other[i].strip())
        if labels:
            out[str(q.get("question", ""))] = ", ".join(labels)
    return out


# ----------------------------------------------------------------------------- VS Code

def vscode_cli() -> list[str] | None:
    for name in ("code", "code-insiders", "codium"):
        p = shutil.which(name)
        if p:
            return [p]
    home = os.path.expanduser("~")
    cands = []
    if IS_WIN:
        la = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        cands = [os.path.join(la, "Programs", "Microsoft VS Code", "bin", "code.cmd"),
                 os.path.join(pf, "Microsoft VS Code", "bin", "code.cmd")]
    elif IS_MAC:
        cands = ["/usr/local/bin/code", "/opt/homebrew/bin/code",
                 "/Applications/Visual Studio Code.app/Contents/Resources/app/bin/code",
                 os.path.join(home, "Applications/Visual Studio Code.app/Contents/Resources/app/bin/code")]
    else:
        cands = ["/snap/bin/code", "/usr/bin/code", "/usr/share/code/bin/code",
                 "/var/lib/flatpak/exports/bin/com.visualstudio.code"]
    for c in cands:
        if os.path.exists(c):
            return [c]
    return None


def open_in_vscode(folder: str, file: str = "") -> bool:
    """Open the project (and the file Claude wants to change) in VS Code."""
    folder = folder if folder and os.path.isdir(folder) else ""
    cli = vscode_cli()
    flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0
    try:
        if cli:
            if IS_WIN and cli[0].lower().endswith((".cmd", ".bat")):
                cli = ["cmd", "/c"] + cli
            args = cli + (["-r"] if folder else []) + ([folder] if folder else [])
            if file and os.path.exists(file):
                args += ["-g", file]
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=flags, shell=False)
            return True
        target = file if file and os.path.exists(file) else folder
        if not target:
            return False
        uri = "vscode://file/" + target.replace("\\", "/").lstrip("/")
        if IS_MAC:
            subprocess.Popen(["open", uri])
        elif IS_WIN:
            os.startfile(uri)  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False
