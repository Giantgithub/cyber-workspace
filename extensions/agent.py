"""Model-independent team event bridge: one explicitly supplied task event via stdin.
No browser access, account credentials, conversation scraping or provider SDK.
"""

from __future__ import annotations

import json
import os
import sys

from cw.settings import ROOT
from cw.store import EVENT_EXPECTED_STATUS, ID_PATTERN, validate_cw_record


def convert(data, role, *, prefix="team"):
    if not ID_PATTERN.fullmatch(role) or len(role) > 48:
        raise ValueError("role")
    if set(data) - {"seq", "event", "at", "project_key", "task_id", "result", "summary"}:
        raise ValueError("unknown field")
    sid = prefix + "." + role
    e = {
        "v": 1,
        "source": "team",
        "stream_id": sid,
        "seq": data["seq"],
        "actor": role[:32],
        "event_id": f"{sid}:{data['seq']}",
        "event": data["event"],
        "status": EVENT_EXPECTED_STATUS[data["event"]],
        "project_key": data["project_key"],
        "at": data["at"],
        "task_id": data.get("task_id"),
        "result": data.get("result"),
        "turn_id": None,
        "parent_stream": None,
        "summary": data["summary"],
        "summary_kind": "explicit",
    }
    obj, error, sensitive = validate_cw_record(e)
    if (
        error
        or not obj
        or sensitive
        or type(data["seq"]) is not int
        or not isinstance(data["summary"], str)
    ):
        raise ValueError("Invalid event")
    return obj


def main(*, prefix="team"):
    import runpy

    cli = runpy.run_path(str(ROOT / "cyberctl"))
    role = os.environ["CW_BOT_ROLE"]
    prefix = os.environ.get("CW_TEAM_PREFIX", prefix)
    e = convert(json.load(sys.stdin), role, prefix=prefix)
    sink = cli["destination"]()
    targets = ("state",) if e["event"] == "pulse" else ("history", "state")
    for target in targets:
        sink.send(target, e)
    print(json.dumps({"accepted": True, "event_id": e["event_id"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        raise SystemExit("Delivery failed: " + str(getattr(exc, "code", type(exc).__name__)))
