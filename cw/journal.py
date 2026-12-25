"""Read-only progress projections. CW/1 is the sole activity archive."""

from __future__ import annotations

import json
import re
from datetime import date, datetime

from cw.channel import UNSCOPED, check, clean, key
from cw.settings import LOCAL_TZ, TZ_NAME

# Use explicit columns so that raw inputs, payloads and storage identifiers stay private.
COLUMNS = """stream_id,project_key,event_id,turn_id,seq,source,actor,at,event,
           summary,summary_kind,result"""
MAX_STEPS = 8


def compact(rows):
    """Accept events in ascending sequence. A reported step never proves success."""
    first, last = rows[0], rows[-1]
    goal = ""
    steps = []
    artifacts = []
    for r in rows:
        if r["summary_kind"] == "fallback":
            continue
        s = clean(r["summary"], 512)
        if not s:
            continue
        if r["summary_kind"] == "explicit" and not goal and r["event"] in ("start", "activity"):
            goal = s
        if (
            r["event"] not in ("start", "activity", "task_result")
            and r["summary_kind"] != "explicit"
        ):
            continue
        if not steps or steps[-1] != s:
            steps.append(s)
        if r["summary_kind"] == "rule" and " · " in s:
            from cw.progress import filename

            artifact = filename(s.split(" · ")[-1])
            if artifact and artifact not in artifacts:
                artifacts.append(artifact)
    current = steps[-1] if steps else ""
    if last["event"] == "wait" or not current:
        current = clean(last["summary"], 512) or ""
    return dict(
        goal=goal,
        methods=steps[-MAX_STEPS:],
        artifacts=artifacts[-MAX_STEPS:],
        current_action=current,
        started_at=first["at"],
        updated_at=last["at"],
        event_id=last["event_id"],
        event=last["event"],
        result=last["result"],
        reply_event_id=next(
            (r["event_id"] for r in reversed(rows) if r["event"] == "turn_end"), None
        ),
    )


def recent(db, project, stream, turn, seq):
    """One indexed range, scoped even when one session moves between projects."""
    if not turn:
        return None
    rows = db.execute(
        f"""SELECT {COLUMNS} FROM cw_events
        WHERE stream_id=? AND project_key=? AND turn_id=? AND seq<=?
          AND event!='pulse' AND protected_hold=0
        ORDER BY seq DESC LIMIT 32""",
        (stream, project, turn, seq),
    ).fetchall()
    if not rows:
        return None
    progress = compact(rows[::-1])
    # Preserve the initial description of a long turn while keeping the recent step list bounded.
    if len(rows) == 32:
        initial = db.execute(
            """SELECT at,summary FROM cw_events
            WHERE stream_id=? AND project_key=? AND turn_id=? AND seq<=?
              AND event IN ('start','activity') AND summary_kind='explicit' AND protected_hold=0
            ORDER BY seq LIMIT 1""",
            (stream, project, turn, seq),
        ).fetchone()
        if initial:
            progress["goal"] = clean(initial["summary"], 512) or ""
    return progress


def daily(store, day=None, project=None):
    day = day or datetime.now(LOCAL_TZ).date().isoformat()
    check(isinstance(day, str) and date.fromisoformat(day).isoformat() == day)
    clause, params = "", [day]
    if project is not None:
        clause = " AND project_key=?"
        params.append(key(project))
    groups = {}
    with store.connect() as db:
        for r in db.execute(
            f"""SELECT {COLUMNS} FROM cw_events
            WHERE work_date=? AND protected_hold=0 AND event!='pulse' {clause}
            ORDER BY project_key,stream_id,seq""",
            params,
        ):
            # A client without turn IDs contributes separate events rather than guessed boundaries.
            group = (r["project_key"], r["stream_id"], r["turn_id"] or r["event_id"])
            groups.setdefault(group, []).append(r)
    entries = []
    for rows in groups.values():
        last = rows[-1]
        item = compact(rows)
        start, end = [datetime.fromisoformat(item[k]) for k in ("started_at", "updated_at")]
        item.update(
            project_key=last["project_key"],
            stream_id=last["stream_id"],
            source=last["source"],
            actor=last["actor"],
            hour=end.astimezone(LOCAL_TZ).hour,
            duration_sec=max(0, int((end - start).total_seconds())),
            event_count=len(rows),
        )
        entries.append(item)
    entries.sort(
        key=lambda i: (datetime.fromisoformat(i["updated_at"]), i["event_id"]), reverse=True
    )
    return {"date": day, "timezone": TZ_NAME, "entries": entries}


def export(report, fmt):
    if fmt == "jsonl":
        return "".join(
            json.dumps(
                dict(i, date=report["date"], timezone=report["timezone"]), ensure_ascii=False
            )
            + "\n"
            for i in report["entries"]
        )
    check(fmt == "md")
    out = [f"# {report['date']} · {report['timezone']}", ""]
    # Indented text blocks keep user-supplied content inert in Markdown renderers.
    for i in report["entries"]:
        out.append("## " + i["updated_at"][11:16] + " · " + i["project_key"])
        out.append("")
        fields = [i["actor"] + " · " + i["stream_id"] + " · " + i["event"]]
        if i["goal"] and i["goal"] not in i["methods"]:
            fields.append(i["goal"])
        for field in [*fields, *i["methods"]]:
            out.append("    " + " ".join(field.splitlines()))
        if i["current_action"] not in i["methods"]:
            out.append("    " + " ".join(i["current_action"].splitlines()))
        out.append("")
    return "\n".join(out)


def reply_digest(text):
    """Extract a short outcome and possible follow-up on request. Never persist either."""
    if not clean(text):
        return None
    lines = []
    fenced = False
    for raw in text[:12000].splitlines():
        if raw.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced or raw.startswith(("    ", "\t", ">", "|")):
            continue
        s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", raw)
        s = re.sub(r"`[^`]+`", "", s).strip(" \t#*_•-")
        if not s or re.search(
            r"(?i)https?://|[/\\~]|@|\b(?:\d{1,3}\.){3}\d{1,3}\b|[a-z0-9_-]{30,}|<|>", s
        ):
            continue
        if len(s) > 2 and s not in lines:
            lines.append(s)
    follow = re.compile(
        r"下一步|待确认|需[要请]?你|尚需|仍需|待处理|阻塞|受阻|\b(?:next steps?|blocked|pending|needs? approval|please confirm)\b",
        re.I,
    )
    next_line = next((s for s in lines if follow.search(s)), "")
    success = re.compile(
        r"完成|已|通过|失败|结果|修复|\d+%|\b(?:fixed|completed|passed|failed|updated|added|built)\b",
        re.I,
    )
    outcome = next(
        (s for s in lines if s != next_line and success.search(s)),
        next((s for s in lines if s != next_line), ""),
    )
    if not outcome and not next_line:
        return None
    return dict(outcome_summary=outcome[:240], next_blocker=next_line[:160])


def owner_digest(db, project, stream, eid):
    check(project.lower() not in UNSCOPED and eid.startswith(stream + ":"), "unavailable", 404)
    row = db.execute(
        """SELECT body FROM replies r WHERE project=? AND stream=? AND eid=?
        AND NOT EXISTS (SELECT 1 FROM disabled d WHERE d.project=r.project
            AND d.device IN ('',r.device))""",
        (project, stream, eid),
    ).fetchone()
    return {"digest": reply_digest(row["body"]) if row else None}
