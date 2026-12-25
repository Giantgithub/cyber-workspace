"""Read-only project view. Keep one seat per (project, stream), even after a reroute."""

from __future__ import annotations

import json

from cw.channel import check, key
from cw.store import utc_now
from cw import journal, presence


def project_board(store, *, evidence=None, now=None):
    # Query all streams, not just the 18 most recent activity items. No raw event payloads.
    now = now or utc_now()
    with store.connect() as db:
        db.execute("BEGIN")
        roles = {}
        for role in db.execute("SELECT role_id,name,streams_json FROM cw_roster WHERE enabled=1"):
            for stream in json.loads(role["streams_json"]):
                roles[stream] = (role["role_id"], role["name"])
        index = {
            r["project_key"]: dict(r, threads=[])
            for r in db.execute(
                "SELECT project_key,display_name,color FROM cw_projects WHERE enabled=1 ORDER BY display_name"
            )
        }
        rows = db.execute("""
            WITH by_stream AS (
                SELECT e.project_key, e.stream_id, MAX(e.seq) AS latest,
                       COUNT(CASE WHEN e.event!='pulse' THEN 1 END) AS changes,
                       MIN(e.at) AS first_at
                FROM cw_events e
                GROUP BY e.project_key,e.stream_id
            ), outcomes AS (
                SELECT project_key, result_stream_id AS stream_id,
                       COUNT(CASE WHEN terminal_result='completed' THEN 1 END) AS completions
                FROM cw_tasks WHERE frozen=0 AND result_event_id IS NOT NULL
                GROUP BY project_key,result_stream_id
            )
            SELECT e.stream_id,e.event_id,e.seq,e.source,e.actor,e.project_key,e.event,e.status,
                   e.at,e.summary,e.summary_kind,e.turn_id,e.task_id,e.result,e.parent_stream,
                   CASE WHEN e.event IN ('pulse','wait') THEN
                      (SELECT x.at FROM cw_events x WHERE x.stream_id=e.stream_id AND x.project_key=e.project_key
                       AND x.event!='pulse' AND x.seq<e.seq ORDER BY x.seq DESC LIMIT 1) END AS progress_at,
                   b.changes,b.first_at,c.max_seq,COALESCE(o.completions,0) AS completions,
                   t.result_event_id AS verified_id
            FROM by_stream b JOIN cw_events e ON e.stream_id=b.stream_id AND e.seq=b.latest
            LEFT JOIN cw_current c ON e.stream_id=c.stream_id
            LEFT JOIN outcomes o ON e.stream_id=o.stream_id AND e.project_key=o.project_key
            LEFT JOIN cw_tasks t ON e.task_id=t.task_id AND e.project_key=t.project_key AND t.frozen=0
            ORDER BY e.at DESC, e.stream_id
        """)
        for row in rows:
            item = dict(row)
            project = item["project_key"]
            item["progress"] = journal.recent(
                db, project, item["stream_id"], item["turn_id"], item["seq"]
            )
            role = roles.get(item["stream_id"])
            item["role_id"], item["role_name"] = role or (None, None)
            item["verified"] = item.pop("verified_id") == item["event_id"]
            item["current"] = item.pop("max_seq") == item["seq"]
            effective = presence.project(item, now, evidence if item["current"] else None)
            item.update(presence.public(effective))
            item.pop("progress_at", None)
            item["effective"] = effective["effective_status"]
            item["reason"] = effective["reason"]
            if not item["current"]:
                item.update(effective="offline", reason="historical")
            index.setdefault(
                project,
                dict(project_key=project, display_name=project, color="#63666B", threads=[]),
            )["threads"].append(item)
    return {"projects": [project for project in index.values() if project["threads"]]}


def thread_history(store, project, stream, before):
    key(project)
    key(stream)
    check(type(before) is int and 0 < before < 2**63)
    with store.connect() as db:
        rows = db.execute(
            """
            SELECT e.event_id,e.seq,e.event,e.at,e.summary,e.result,
                   CASE WHEN t.result_event_id=e.event_id THEN 1 ELSE 0 END AS verified
            FROM cw_events e LEFT JOIN cw_tasks t
              ON t.task_id=e.task_id AND t.project_key=e.project_key AND t.frozen=0
            WHERE e.project_key=? AND e.stream_id=? AND e.seq<? AND e.event!='pulse'
            ORDER BY e.seq DESC LIMIT 31
        """,
            (project, stream, before),
        ).fetchall()
    return {
        "items": [dict(row, verified=bool(row["verified"])) for row in rows[:30]],
        "more": len(rows) > 30,
    }


def selected_summaries(store, project, ids):
    check(
        isinstance(ids, list)
        and len(ids) <= 8
        and all(isinstance(x, str) and len(x) <= 128 for x in ids)
    )
    check(len(set(ids)) == len(ids))
    notes = []
    with store.connect() as db:
        db.execute("BEGIN")
        for eid in ids:
            row = db.execute(
                """
                SELECT e.actor,e.source,e.event,e.at,e.summary
                FROM cw_events e WHERE e.event_id=? AND e.project_key=?
                AND NOT EXISTS(SELECT 1 FROM cw_events newer WHERE newer.project_key=e.project_key
                    AND newer.stream_id=e.stream_id AND newer.seq>e.seq)
            """,
                (eid, project),
            ).fetchone()
            check(row, "selection_changed", 409)
            notes.append(dict(row))
    return notes
