"""Owner-controlled consultations and optional, advisory project monitoring."""

from __future__ import annotations

import json
import os
import secrets
import time

from cw import monitor
from cw.channel import UNSCOPED, check, clean, credentials, key
from cw.projects import selected_summaries

DAY = 86400
WAIT = 15 * 60


def init(db):
    monitor.init(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS supervisor_projects(project TEXT PRIMARY KEY, enabled INTEGER);
        CREATE TABLE IF NOT EXISTS supervisor_presence(id INTEGER PRIMARY KEY, seen INTEGER);
        CREATE TABLE IF NOT EXISTS consultations(
            id TEXT PRIMARY KEY, project TEXT, question TEXT, summaries TEXT,
            created INTEGER, state TEXT, claim TEXT, answer TEXT);
        CREATE INDEX IF NOT EXISTS consultations_by_project ON consultations(project,created);
    """)


def maintain(db, now):
    db.execute("DELETE FROM consultations WHERE created<=?", (now - DAY,))
    db.execute(
        """UPDATE consultations SET state='expired',claim=NULL
        WHERE state IN ('pending','claimed') AND created<=?""",
        (now - WAIT,),
    )


def allowed(project):
    scope = {x.strip() for x in os.getenv("CW_SUPERVISOR_PROJECTS", "").split(",") if x.strip()}
    return bool(project) and project.lower() not in UNSCOPED and (not scope or project in scope)


def configured(db=None):
    try:
        keys = credentials()
        owner = bool(os.getenv("CW_ADMIN_TOKEN"))
        generated = (
            owner
            and db is not None
            and bool(db.execute("SELECT 1 FROM connector_keys WHERE kind='supervisor'").fetchone())
        )
        return (owner or ("control", "") in keys) and (generated or ("supervisor", "") in keys)
    except (ValueError, TypeError):
        return False


def status(db, project, now):
    ready = configured(db)
    row = db.execute("SELECT seen FROM supervisor_presence WHERE id=1").fetchone()
    enabled = db.execute(
        "SELECT enabled FROM supervisor_projects WHERE project=?", (project,)
    ).fetchone()
    granted = bool(ready and project and allowed(project) and enabled and enabled[0])
    return dict(
        **(
            monitor.flags(db, project)
            if granted
            else dict(monitor=False, read_replies=False, last_scan=None)
        ),
        configured=ready,
        online=bool(ready and row and row[0] > now - 60),
        allowed=bool(project and allowed(project)),
        enabled=granted,
    )


def api(hub, store, role, op, data):
    check(isinstance(data, dict))
    external = op in ("take", "answer") or op in monitor.EXTERNAL
    check(role == ("supervisor" if external else "control"), "forbidden", 403)
    now = int(time.time())
    with hub.tx() as db:
        check(configured(db), "supervisor_unavailable", 503)
        if op in monitor.EXTERNAL or op in monitor.OWNER:
            # Rule-only checks are independent of the consultation inbox heartbeat.
            hub.maintain(db, now)
            return monitor.api(db, store, hub, op, data, now)
        maintain(db, now)
        if external:
            db.execute("INSERT OR REPLACE INTO supervisor_presence VALUES(1,?)", (now,))
            if op == "take":
                candidates = db.execute("""SELECT c.* FROM consultations c JOIN supervisor_projects p
                    ON c.project=p.project WHERE p.enabled=1 AND c.state='pending'
                    ORDER BY c.created, c.rowid""")
                row = next((r for r in candidates if allowed(r["project"])), None)
                if not row:
                    return {"request": None}
                claim = secrets.token_urlsafe(24)
                db.execute(
                    "UPDATE consultations SET state='claimed',claim=? WHERE id=?",
                    (claim, row["id"]),
                )
                return {
                    "request": dict(
                        id=row["id"],
                        claim=claim,
                        project_key=row["project"],
                        question=row["question"],
                        summaries=json.loads(row["summaries"]),
                        expires=row["created"] + WAIT,
                    )
                }
            check(set(data) == {"id", "claim", "text"} and clean(data["text"], 8192))
            row = db.execute(
                "SELECT * FROM consultations WHERE id=?", (key(data["id"]),)
            ).fetchone()
            check(
                row
                and row["state"] == "claimed"
                and isinstance(data["claim"], str)
                and secrets.compare_digest(row["claim"].encode(), data["claim"].encode())
                and status(db, row["project"], now)["enabled"],
                "request_closed",
                409,
            )
            db.execute(
                "UPDATE consultations SET answer=?,state='answered',claim=NULL WHERE id=?",
                (data["text"], row["id"]),
            )
            return {"state": "answered"}
        project = key(data["project_key"])
        check(allowed(project), "project_disabled", 403)
        if op == "settings":
            check(isinstance(data["enabled"], bool))
            monitor.configure(db, store, project, data)
            db.execute(
                "INSERT OR REPLACE INTO supervisor_projects VALUES(?,?)", (project, data["enabled"])
            )
            if not data["enabled"]:
                db.execute(
                    """UPDATE consultations SET state='cancelled',claim=NULL
                             WHERE project=? AND state IN ('pending','claimed')""",
                    (project,),
                )
            return status(db, project, now)
        if op == "ask":
            check(status(db, project, now)["enabled"], "project_disabled", 403)
            check(
                set(data) == {"project_key", "question", "event_ids"}
                and clean(data["question"], 2048)
            )
            check(
                not db.execute(
                    """SELECT 1 FROM consultations WHERE project=?
                  AND state IN ('pending','claimed')""",
                    (project,),
                ).fetchone(),
                "question_pending",
                409,
            )
            summaries = selected_summaries(store, project, data["event_ids"])
            check(all(clean(n["summary"]) for n in summaries), "sensitive_summary")
            cid = secrets.token_hex(16)
            db.execute(
                "INSERT INTO consultations VALUES(?,?,?,?,?,'pending',NULL,NULL)",
                (cid, project, data["question"], json.dumps(summaries), now),
            )
            return {"id": cid, "state": "pending"}
        check(op == "history", "not_found", 404)
        return {
            "items": [
                dict(row)
                for row in db.execute(
                    """SELECT id,question,created,state,answer
                FROM consultations WHERE project=? ORDER BY created DESC,rowid DESC LIMIT 12""",
                    (project,),
                )
            ]
        }
