"""Scoped project supervision. No command, approval or model execution paths."""

from __future__ import annotations

import hashlib
import json

from cw import journal, presence
from cw.channel import check, clean, key
from cw.store import parse_iso_datetime

EXTERNAL = frozenset({"projects", "milestones", "reply", "scan", "alerts"})
OWNER = frozenset({"inbox", "dismiss"})
LIVE_RISKS = {"waiting", "wake_overdue", "runner_failed"}


def init(db):
    # Presence of a row is an explicit, additional owner grant. No migration of old opt-ins.
    db.executescript("""
        CREATE TABLE IF NOT EXISTS supervisor_watch(
          project TEXT PRIMARY KEY, read_replies INTEGER NOT NULL DEFAULT 0,
          cursor INTEGER NOT NULL, last_scan INTEGER);
        CREATE TABLE IF NOT EXISTS supervisor_alerts(
          id TEXT PRIMARY KEY, project TEXT NOT NULL, stream TEXT NOT NULL, event_id TEXT NOT NULL,
          kind TEXT NOT NULL, actor TEXT NOT NULL, at TEXT NOT NULL, summary TEXT NOT NULL,
          created INTEGER NOT NULL, state TEXT NOT NULL, advice TEXT, published INTEGER);
        CREATE INDEX IF NOT EXISTS watch_state ON supervisor_alerts(project,state,created);
    """)


def stop(db, project=None):
    suffix, params = (" WHERE project=?", (project,)) if project is not None else ("", ())
    db.execute("DELETE FROM supervisor_watch" + suffix, params)
    db.execute("DELETE FROM supervisor_alerts" + suffix, params)


def flags(db, project):
    row = db.execute("SELECT * FROM supervisor_watch WHERE project=?", (project,)).fetchone()
    off = db.execute("SELECT 1 FROM disabled WHERE device='' AND project=?", (project,)).fetchone()
    return dict(
        monitor=bool(row),
        read_replies=bool(row and row["read_replies"] and not off),
        last_scan=row["last_scan"] if row else None,
    )


def cursor(archive, project):
    return int(
        archive.execute(
            "SELECT COALESCE(MAX(archive_version),0) FROM cw_events WHERE project_key=?", (project,)
        ).fetchone()[0]
    )


def configure(db, store, project, data):
    check(set(data) <= {"enabled", "project_key", "monitor", "read_replies"})
    for name in ("monitor", "read_replies"):
        if name in data:
            check(type(data[name]) is bool)
    if not data["enabled"] or data.get("monitor") is False:
        check(not data.get("read_replies"))
        stop(db, project)
        return
    if data.get("monitor"):
        with store.connect() as archive:
            check(
                archive.execute(
                    "SELECT 1 FROM cw_current WHERE project_key=? LIMIT 1", (project,)
                ).fetchone()
                or archive.execute(
                    "SELECT 1 FROM cw_events WHERE project_key=? LIMIT 1", (project,)
                ).fetchone(),
                "unknown_project",
                409,
            )
            db.execute(
                "INSERT OR IGNORE INTO supervisor_watch(project,cursor) VALUES(?,?)",
                (project, cursor(archive, project)),
            )
    if "read_replies" in data:
        check(flags(db, project)["monitor"], "monitor_required", 409)
        if data["read_replies"]:
            check(
                not db.execute(
                    "SELECT 1 FROM disabled WHERE device='' AND project=?", (project,)
                ).fetchone(),
                "replies_disabled",
                409,
            )
        db.execute(
            "UPDATE supervisor_watch SET read_replies=? WHERE project=?",
            (int(data["read_replies"]), project),
        )


def enabled_projects(db):
    from cw.supervisor import allowed

    return {
        row["project"]: row
        for row in db.execute("""
        SELECT w.* FROM supervisor_watch w JOIN supervisor_projects p ON p.project=w.project
        WHERE p.enabled=1 ORDER BY w.project""")
        if allowed(row["project"])
    }


def summary(row):
    # Deliberately do not include raw event payloads, page IDs, paths or full reply text.
    return dict(
        stream_id=row["stream_id"],
        actor=clean(row["actor"], 256) or "Agent",
        event_id=row["event_id"],
        source=row["source"],
        event=row["event"],
        at=row["at"],
        summary=clean(row["summary"], 512) or "",
        result=row["result"],
        task_id=row["task_id"],
    )


def current(db, archive, project, now, *, with_progress=False):
    # Filter in SQL before loading event metadata. Use the same time projection as Office.
    signals = {
        r["stream"]: dict(r)
        for r in db.execute(
            """
      SELECT w.stream,d.seen,o.anchor,o.turn,o.project,o.observed,o.kind,o.wake,o.period
      FROM workers w JOIN devices d ON w.device=d.device LEFT JOIN observations o
        ON o.stream=w.stream AND o.device=w.device AND o.project=w.project
        AND o.anchor=w.stream||':'||w.seq WHERE w.project=?""",
            (project,),
        )
    }
    records = []
    for row in archive.execute(
        """
      SELECT e.seq,e.stream_id,e.event_id,e.actor,e.project_key,e.source,e.status,e.event,e.at,
             e.turn_id,e.task_id,e.summary,e.summary_kind,e.result,e.parent_stream,
             CASE WHEN e.event IN ('pulse','wait') THEN
             (SELECT p.at FROM cw_events p WHERE p.stream_id=e.stream_id AND p.project_key=e.project_key
              AND p.seq<e.seq AND p.event!='pulse' ORDER BY p.seq DESC LIMIT 1) END AS progress_at
        FROM cw_current c JOIN cw_events e ON c.event_id=e.event_id
        WHERE c.project_key=? AND e.project_key=c.project_key AND e.protected_hold=0
        ORDER BY c.stream_id""",
        (project,),
    ):
        eff = presence.project(dict(row), presence.instant(now), signals)
        item = summary(row)
        item.update(
            project_key=project,
            effective=eff["effective_status"],
            reason=eff["reason"],
            explicit_wait=eff["explicit_wait"],
            **presence.public(eff),
        )
        if with_progress:
            item["progress"] = journal.recent(
                archive, project, row["stream_id"], row["turn_id"], row["seq"]
            )
        records.append(item)
    return records


def milestones(archive, project, data):
    check(set(data) <= {"project_key", "stream_id", "before_seq", "limit"})
    stream = key(data["stream_id"])
    before, limit = data.get("before_seq", 2**63 - 1), data.get("limit", 10)
    check(type(before) is int and 0 < before < 2**63 and type(limit) is int and 1 <= limit <= 30)
    rows = archive.execute(
        """SELECT stream_id,event_id,actor,source,seq,event,at,summary,result,task_id
        FROM cw_events WHERE project_key=? AND stream_id=? AND seen_history=1
          AND protected_hold=0 AND event!='pulse' AND seq<? ORDER BY seq DESC LIMIT ?""",
        (project, stream, before, limit + 1),
    ).fetchall()
    return {
        "items": [dict(summary(row), seq=row["seq"]) for row in rows[:limit]],
        "more": len(rows) > limit,
    }


def latest_reply(db, archive, project, data, hub):
    check(set(data) == {"project_key", "stream_id"})
    stream = key(data["stream_id"])
    check(flags(db, project)["read_replies"], "replies_disabled", 403)
    worker = db.execute(
        "SELECT device,event FROM workers WHERE stream=? AND project=?", (stream, project)
    ).fetchone()
    head = archive.execute(
        """SELECT e.event_id, e.turn_id FROM cw_current c JOIN cw_events e ON c.event_id=e.event_id
        WHERE c.stream_id=? AND c.project_key=? AND e.project_key=c.project_key
          AND e.event='turn_end' AND e.protected_hold=0""",
        (stream, project),
    ).fetchone()
    check(worker and head, "reply_unavailable", 404)
    check(project not in hub.disabled(db, worker["device"]), "replies_disabled", 403)
    event = json.loads(worker["event"])
    # Never fall back to a different turn, in particular when a body was filtered or removed.
    check(
        event["event_id"] == head["event_id"]
        and event["event"] == "turn_end"
        and event.get("turn_id")
        and event["turn_id"] == head["turn_id"],
        "reply_unavailable",
        404,
    )
    row = db.execute(
        """SELECT eid AS event_id,created,body AS text FROM replies
                      WHERE device=? AND stream=? AND project=? AND eid=?""",
        (worker["device"], stream, project, head["event_id"]),
    ).fetchone()
    check(row, "reply_unavailable", 404)
    return {"item": dict(row), "digest": journal.reply_digest(row["text"])}


def wait_seconds():
    return presence.seconds("CW_SUPERVISOR_WAIT_MINUTES", 30, 1, 1440) * 60


def risk(item, now):
    at = parse_iso_datetime(item["at"])
    if item["explicit_wait"] and at and now - at.timestamp() >= wait_seconds():
        return "waiting"
    if item["reason"] == "wake_unverified":
        return "wake_overdue"
    if item["source"] == "runner" and (item["event"] == "interrupt" or item["result"] == "failed"):
        return "runner_failed"
    return None


def fingerprint(project, item, kind):
    # A replacement wake plan can be tied to the same business event.
    parts = [
        project,
        item["event_id"],
        kind,
        item.get("wake_at") if kind == "wake_overdue" else None,
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def queue(db, project, item, kind, now):
    uid = fingerprint(project, item, kind)
    db.execute(
        """INSERT OR IGNORE INTO supervisor_alerts
      (id,project,stream,event_id,kind,actor,at,summary,created,state)
      VALUES(?,?,?,?,?,?,?,?,?,'pending')""",
        (
            uid,
            project,
            item["stream_id"],
            item["event_id"],
            kind,
            item["actor"],
            item["at"],
            item["summary"],
            now,
        ),
    )
    return uid


def scan(db, archive, grants, now):
    for project, grant in grants.items():
        live = set()
        for item in current(db, archive, project, now):
            kind = risk(item, now)
            if kind:
                live.add(queue(db, project, item, kind, now))
        # Keep dismissed live IDs only while they can recur. Completed results use the cursor.
        for r in db.execute(
            """SELECT id,kind,state FROM supervisor_alerts WHERE project=?""",
            (project,),
        ).fetchall():
            if (r["kind"] in LIVE_RISKS or r["state"] == "dismissed") and r["id"] not in live:
                db.execute("DELETE FROM supervisor_alerts WHERE id=?", (r["id"],))
        # A later turn may already be running by the next inspection. Use the history watermark.
        end = max(grant["cursor"], cursor(archive, project))
        for event in archive.execute(
            """SELECT stream_id,event_id,actor,source,event,at,summary,result,task_id
             FROM cw_events WHERE project_key=? AND archive_version>? AND archive_version<=?
             AND event='task_result' AND result='completed' AND seen_history=1 AND protected_hold=0""",
            (project, grant["cursor"], end),
        ):
            queue(db, project, summary(event), "result_ready", now)
        db.execute(
            "UPDATE supervisor_watch SET cursor=?,last_scan=? WHERE project=?", (end, now, project)
        )
    return rows(db, grants, "pending")


def rows(db, grants, state):
    if not grants:
        return []
    order = "ASC" if state == "pending" else "DESC"
    marks = ",".join("?" for _ in grants)
    items = db.execute(
        f"""SELECT id,project AS project_key,stream AS stream_id,event_id,
                 kind,actor,at,summary,advice,created,published FROM supervisor_alerts
                 WHERE state=? AND project IN ({marks}) ORDER BY created {order},id LIMIT 100""",
        (state, *grants),
    )
    return [dict(r) for r in items]


def publish(db, archive, grants, data, now):
    check(set(data) <= {"id", "advice"})
    uid = key(data["id"])
    advice = data.get("advice", "")
    check(isinstance(advice, str) and (not advice or clean(advice, 1200)))
    row = db.execute("SELECT * FROM supervisor_alerts WHERE id=?", (uid,)).fetchone()
    check(row and row["project"] in grants, "unknown_alert", 404)
    if row["state"] == "open":
        return {"id": uid, "created": False}
    check(row["state"] == "pending", "alert_closed", 409)
    project = row["project"]
    if row["kind"] in LIVE_RISKS:
        event = next(
            (i for i in current(db, archive, project, now) if i["stream_id"] == row["stream"]), None
        )
        check(
            event
            and risk(event, now) == row["kind"]
            and fingerprint(project, event, row["kind"]) == uid,
            "alert_changed",
            409,
        )
    else:
        check(
            archive.execute(
                """SELECT 1 FROM cw_events WHERE project_key=? AND event_id=?
              AND seen_history=1 AND result='completed' AND protected_hold=0""",
                (project, row["event_id"]),
            ).fetchone(),
            "alert_changed",
            409,
        )
    db.execute(
        "UPDATE supervisor_alerts SET state='open',advice=?,published=? WHERE id=?",
        (advice, now, uid),
    )
    return {"id": uid, "created": True}


def api(db, store, hub, op, data, now):
    grants = enabled_projects(db)
    if op == "inbox":
        check(not data)
        return {
            "items": rows(db, grants, "open"),
            "projects": [dict(project_key=p, last_scan=g["last_scan"]) for p, g in grants.items()],
        }
    if op == "dismiss":
        check(set(data) == {"id"})
        uid = key(data["id"])
        row = db.execute("SELECT project FROM supervisor_alerts WHERE id=?", (uid,)).fetchone()
        check(row and row["project"] in grants, "unknown_alert", 404)
        result = db.execute(
            "UPDATE supervisor_alerts SET state='dismissed',advice=NULL,summary='' WHERE id=? AND state='open'",
            (uid,),
        )
        check(result.rowcount == 1, "unknown_alert", 404)
        return {"dismissed": True}
    with store.connect() as archive:
        archive.execute("BEGIN")
        if op == "alerts":
            return publish(db, archive, grants, data, now)
        if op == "scan":
            check(not data)
            return {"items": scan(db, archive, grants, now), "scanned_at": now}
        if op == "projects":
            check(set(data) <= {"project_key"})
            if "project_key" in data:
                name = key(data["project_key"])
                check(name in grants, "project_disabled", 403)
                grants = {name: grants[name]}
            return {
                "enabled_projects": list(grants),
                "items": [
                    item
                    for p in grants
                    for item in current(db, archive, p, now, with_progress=True)
                ],
            }
        project = key(data["project_key"])
        check(project in grants, "project_disabled", 403)
        if op == "milestones":
            return milestones(archive, project, data)
        check(op == "reply", "not_found", 404)
        return latest_reply(db, archive, project, data, hub)
