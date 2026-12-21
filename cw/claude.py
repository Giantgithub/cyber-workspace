"""Claude Code command hooks. Implemented from the public protocol, not verified
against a running Claude Code client. Final text is handled separately by the channel. No transcript reads.
"""

from __future__ import annotations

from pathlib import Path

EVENTS = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PermissionRequest",
    "PostToolUse",
    "PostToolUseFailure",
    "Stop",
    "StopFailure",
    "Interrupt",
    "SessionEnd",
)
TOOL_EVENTS = {"PostToolUse", "PostToolUseFailure"}


def settings(command):
    groups = {}
    for event in EVENTS:
        group = {"hooks": [{"type": "command", "command": command, "timeout": 3}]}
        if event == "PreToolUse":
            group["matcher"] = "^AskUserQuestion$"
        groups[event] = [group]
    return {"hooks": groups}


def configured(directory):
    """Avoid a second installation. Never overwrite or merge a user's settings."""
    return any(
        (Path(directory) / filename).exists()
        for filename in ("settings.json", "settings.local.json")
    )


def step(db, desk, payload, previous, sha, ident):
    """Normalize one top-level event. Missing IDs use a local segment counter.

    A session is a stable desk. A prompt is a turn, never a task result.
    Promise no exactly-once semantics for old clients without prompt identifiers.
    """
    event = payload["hook_event_name"]
    tool = payload.get("tool_name")
    if not isinstance(tool, str):
        tool = None
    if event == "PreToolUse":
        if tool != "AskUserQuestion":
            return None
        event = "PermissionRequest"
    if event == "SessionEnd":
        return event, False, None, None

    raw = payload.get("prompt_id")
    turn = "t" + sha(ident(raw))[:18] if raw else None
    native = None
    if event in TOOL_EVENTS:
        tool_id = payload.get("tool_use_id")
        if isinstance(tool_id, str) and tool_id:
            native = sha("tool", tool_id)
            if db.execute(
                "SELECT 1 FROM seen WHERE stream=? AND k=?", (desk["stream"], native)
            ).fetchone():
                return None

    # Recover an unobserved start from the first real tool or permission signal.
    start = event == "UserPromptSubmit" or (
        not previous and event in TOOL_EVENTS | {"PermissionRequest"}
    )
    if start:
        if turn:
            if db.execute(
                "SELECT 1 FROM seen WHERE stream=? AND k=?", (desk["stream"], "start:" + turn)
            ).fetchone():
                return None
        else:
            if previous.get("event") == "start" and not desk["closed"]:
                return None
            desk["segment"] += 1
            turn = "local-" + str(desk["segment"])
        desk["turn"] = turn
    elif not previous or desk["closed"] or (turn and desk["turn"] != turn):
        return None

    if event == "PostToolUseFailure" and payload.get("is_interrupt") is True:
        event = "Interrupt"
    if event == "StopFailure":
        event = "Interrupt"
    if event in TOOL_EVENTS and previous.get("event") == "turn_end" and not start:
        return None
    return event, start, native, tool
