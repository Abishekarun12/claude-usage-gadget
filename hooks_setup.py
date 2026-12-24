"""
Adds / removes the gadget's hooks in Claude Code's user settings
(~/.claude/settings.json → "hooks"). Your own hooks are left exactly as they are: the
gadget's entries are recognised by "--cug-hook" in their command.

Hooks used (all in the terminal, VS Code and the desktop app):
  PermissionRequest            popup with Approve / Always allow / Reject   (waits)
  PreToolUse  AskUserQuestion  popup with Claude's question                 (waits)
  UserPromptSubmit, PreToolUse, PostToolUse, Notification, Stop, StopFailure,
  SessionStart, SessionEnd     status: working / needs you / finished / stuck (background)
"""

from __future__ import annotations

import models

MARK = "--cug-hook"

STATUS_EVENTS = ("UserPromptSubmit", "PostToolUse", "Notification", "Stop", "StopFailure",
                 "SessionStart", "SessionEnd")


def ours(hook: dict) -> bool:
    return isinstance(hook, dict) and MARK in str(hook.get("command", ""))


def _strip(data: dict) -> dict:
    """Settings without the gadget's hooks."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return data
    for event in list(hooks):
        groups = hooks[event]
        if not isinstance(groups, list):
            continue
        kept = []
        for g in groups:
            if isinstance(g, dict) and isinstance(g.get("hooks"), list):
                inner = [h for h in g["hooks"] if not ours(h)]
                if inner:
                    kept.append(dict(g, hooks=inner))
                elif not g["hooks"]:
                    kept.append(g)
            else:
                kept.append(g)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]
    if not hooks:
        data.pop("hooks", None)
    return data


def wanted(command: str, wait_seconds: float) -> dict:
    """The gadget's hook entries. `command` runs hookclient (already quoted for a shell)."""
    base = f"{command} {MARK}"
    blocking = int(wait_seconds) + 30           # Claude Code's limit, above the popup's

    def cmd(extra="", timeout=None, background=False):
        h = {"type": "command", "command": base + extra}
        if background:
            h["async"] = True
        if timeout:
            h["timeout"] = timeout
        return h

    hooks = {
        "PermissionRequest": [{"matcher": "*", "hooks": [cmd(timeout=blocking)]}],
        "PreToolUse": [{"matcher": "AskUserQuestion", "hooks": [cmd(" --question", timeout=blocking)]},
                       {"matcher": "*", "hooks": [cmd(background=True)]}],
    }
    for ev in STATUS_EVENTS:
        hooks[ev] = [{"hooks": [cmd(background=True)]}]
    return hooks


def installed() -> bool:
    try:
        data = models.read_settings()
    except models.ModelError:
        return False
    for groups in (data.get("hooks") or {}).values():
        for g in groups if isinstance(groups, list) else []:
            if isinstance(g, dict) and any(ours(h) for h in g.get("hooks") or []):
                return True
    return False


def install(command: str, wait_seconds: float = 60) -> bool:
    """Add (or refresh) the gadget's hooks. Returns True if settings.json changed."""
    data = models.read_settings()
    before = repr(data.get("hooks"))
    data = _strip(data)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise models.ModelError('"hooks" in Claude Code\'s settings.json isn\'t an object, so the '
                                "gadget's hooks weren't added.")
    for event, groups in wanted(command, wait_seconds).items():
        cur = hooks.get(event)
        hooks[event] = (cur if isinstance(cur, list) else []) + groups
    if repr(hooks) == before:
        return False
    models.write_settings(data)
    return True


def uninstall() -> bool:
    data = models.read_settings()
    before = repr(data.get("hooks"))
    data = _strip(data)
    if repr(data.get("hooks")) == before:
        return False
    models.write_settings(data)
    return True
