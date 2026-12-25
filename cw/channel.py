"""CW channel v1. Reply data and command bodies never enter the CW/1 archive."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from cw import presence
from cw.store import ID_PATTERN, _contains_secret, validate_cw_record

PATH = "/api/cyber-workspace/channel/"
MAX_PACKET = 2 * 1024 * 1024
MAX_REPLY = 128 * 1024
TTL = 600
KEEP = 7 * 86400
UNSCOPED = {"unassigned", "temporary", "multi-project"}
FINAL = ("accepted", "rejected", "uncertain", "expired", "stale")
SOURCES = ("codex", "antigravity", "claude", "agent", "runner")
FIELDS = set(
    "v stream_id seq event_id source actor project_key event status at summary "
    "summary_kind turn_id task_id result parent_stream".split()
)


class Fault(ValueError):
    def __init__(self, message, status=400):
        self.status = status
        super().__init__(message)


def check(ok, message="invalid_request", status=400):
    if not ok:
        raise Fault(message, status)


def key(s):
    check(isinstance(s, str) and ID_PATTERN.fullmatch(s))
    return s


def clean(text, limit=MAX_REPLY):
    """Reject the entire message on a known credential pattern. Never truncate secrets."""
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        return None
    try:
        if len(text.encode()) > limit:
            return None
    except UnicodeError:
        return None
    if _contains_secret(text) or re.search(
        r"(?i)\bbearer\s+\S{6,}|github_pat_\w+|\bAKIA[A-Z0-9]{16}\b|"
        r"\b(?:token|api[-_]?key|password|passwd|secret|密钥|口令|密码)\s*[\"']?\s*[:=：]\s*\S+|"
        r"[\x00-\x08\x0b\x0c\x0e-\x1f]",
        text,
    ):
        return None
    return text


def credentials():
    """Tokens are capabilities. Collisions, including with the old event writer, fail closed."""
    values = {
        ("control", ""): os.getenv("CW_CONTROL_TOKEN", ""),
        ("supervisor", ""): os.getenv("CW_SUPERVISOR_TOKEN", ""),
        ("read", ""): os.getenv("CW_READ_TOKEN", ""),
        ("ingest", ""): os.getenv("CW_WRITE_TOKEN", ""),
    }
    devices = json.loads(os.getenv("CW_CHANNEL_DEVICES") or "{}")
    check(isinstance(devices, dict), "invalid_credentials", 503)
    for device, token in devices.items():
        check("." not in key(device), "invalid_device_identifier", 503)
        values[("device", key(device))] = token
    usable = {k: v for k, v in values.items() if v}
    check(
        all(
            isinstance(v, str) and len(v) >= 32 and v.isascii() and not re.search(r"\s", v)
            for v in usable.values()
        )
        and len(usable) == len(set(usable.values())),
        "invalid_credentials",
        503,
    )
    return usable


def authorize(header, hub=None):
    for role, token in credentials().items():
        if role[0] != "ingest" and hmac.compare_digest(
            (header or "").encode(), ("Bearer " + token).encode()
        ):
            return role
    if hub:
        from cw.console import lookup

        access = lookup(hub, header or "")
        if access:
            return access
    raise Fault("unauthorized", 401)


def matches(event, mode):
    if event["source"] == "runner":
        return False
    if mode == "steer":
        return event["status"] == "working"
    return mode == "next" and event["event"] == "turn_end"


class Hub:
    def __init__(self, path):
        self.path = Path(path)
        from cw import console, supervisor

        with self.tx() as db:
            presence.init(db)
            console.initialize(db)
            supervisor.init(db)
            db.executescript("""
            CREATE TABLE IF NOT EXISTS devices(device PRIMARY KEY, seen INTEGER);
            CREATE TABLE IF NOT EXISTS workers(stream PRIMARY KEY, device, project, seq INTEGER, event);
            CREATE TABLE IF NOT EXISTS replies(eid PRIMARY KEY, device, project, stream, seq INTEGER,
                created INTEGER, body TEXT);
            CREATE INDEX IF NOT EXISTS reply_idx ON replies(project,stream,seq);
            CREATE TABLE IF NOT EXISTS cutoffs(project PRIMARY KEY, changed REAL);
            CREATE TABLE IF NOT EXISTS disabled(device,project,PRIMARY KEY(device,project));
            CREATE TABLE IF NOT EXISTS commands(id PRIMARY KEY, device, project, stream, expected,
                mode, body TEXT, digest, state, created INTEGER, expires INTEGER, updated INTEGER);
            CREATE INDEX IF NOT EXISTS command_idx ON commands(device,state);
            """)

    @contextlib.contextmanager
    def tx(self):
        with contextlib.closing(sqlite3.connect(self.path, timeout=4)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA secure_delete=ON")
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    @staticmethod
    def maintain(db, now):
        from cw import supervisor

        supervisor.maintain(db, now)
        db.execute(
            """UPDATE commands SET state=CASE WHEN state='queued' THEN 'expired'
                       ELSE 'uncertain' END, body=NULL, updated=?
                       WHERE expires<=? AND state IN ('queued','delivered','claimed')""",
            (now, now),
        )
        db.execute("DELETE FROM replies WHERE created<=?", (now - KEEP,))
        db.execute("DELETE FROM commands WHERE created<=?", (now - KEEP,))

    def expire(self):
        with self.tx() as db:
            self.maintain(db, int(time.time()))

    @staticmethod
    def disabled(db, device):
        return {
            r[0]
            for r in db.execute("SELECT project FROM disabled WHERE device IN ('',?)", (device,))
        }

    def evidence(self):
        with self.tx() as db:
            return presence.index(db)

    def exchange(self, device, data):
        """One acknowledged batch. The transport authenticates device, never trust a body identity."""
        check(data.get("device") == key(device) and data.get("v") == 1, "wrong_device", 403)
        frames, receipts = data["frames"], data["receipts"]
        check(isinstance(frames, list) and len(frames) <= 32)
        check(isinstance(receipts, list) and len(receipts) <= 64)
        local_off = {key(p) for p in data["disabled"]}
        purge = {key(p) for p in data["purge"]}
        now = int(time.time())
        with self.tx() as db:
            self.maintain(db, now)
            db.execute("INSERT OR REPLACE INTO devices VALUES(?,?)", (device, now))
            db.execute("DELETE FROM disabled WHERE device=?", (device,))
            db.executemany("INSERT INTO disabled VALUES(?,?)", [(device, p) for p in local_off])
            db.executemany(
                "DELETE FROM replies WHERE device=? AND project=?",
                [(device, p) for p in purge | local_off],
            )
            blocked = self.disabled(db, device)
            for frame in frames:
                raw = frame["event"]
                check(isinstance(raw, dict) and set(raw) == FIELDS)
                check(type(raw["seq"]) is int and 0 < raw["seq"] <= 9007199254740991)
                ev, err, sensitive = validate_cw_record(raw)
                check(not err and not sensitive and ev and ev["source"] in SOURCES)
                stream, project = ev["stream_id"], ev["project_key"]
                check(stream.startswith(ev["source"] + "." + device + "."), "wrong_device", 403)
                if ev["source"] == "runner":
                    check(
                        ev["parent_stream"].split(".")[1:2] == [device], "wrong_parent_device", 403
                    )
                old = db.execute("SELECT * FROM workers WHERE stream=?", (stream,)).fetchone()
                check(not old or old["device"] == device, "wrong_device", 403)
                if not old or ev["seq"] > old["seq"]:
                    db.execute(
                        "INSERT OR REPLACE INTO workers VALUES(?,?,?,?,?)",
                        (stream, device, project, ev["seq"], json.dumps(ev)),
                    )
                elif ev["seq"] == old["seq"]:
                    check(ev == json.loads(old["event"]), "event_conflict", 409)
                body = clean(frame.get("reply"))
                if (
                    body
                    and ev["event"] == "turn_end"
                    and ev["turn_id"]
                    and project not in blocked | UNSCOPED
                ):
                    stamp = float(frame["created"])
                    cutoff = db.execute(
                        "SELECT changed FROM cutoffs WHERE project=?", (project,)
                    ).fetchone()
                    if now - KEEP < stamp <= now + 120 and (not cutoff or stamp > cutoff[0]):
                        db.execute(
                            "INSERT OR IGNORE INTO replies VALUES(?,?,?,?,?,?,?)",
                            (ev["event_id"], device, project, stream, ev["seq"], stamp, body),
                        )
            presence.receive(db, device, data.get("observations", []), time.time())
            for receipt in receipts:
                cid, state = key(receipt["id"]), receipt["state"]
                check(state in FINAL + ("delivered", "claimed"))
                row = db.execute(
                    "SELECT state,expected FROM commands WHERE device=? AND id=?", (device, cid)
                ).fetchone()
                if not row or row[0] in FINAL or (row[0] == "claimed" and state == "delivered"):
                    continue
                # An older device receipt must not acknowledge a reused ID on a new target.
                if receipt["expected"] != row["expected"]:
                    state = "rejected"
                db.execute(
                    "UPDATE commands SET state=?,body=NULL,updated=? WHERE id=? AND state!=?",
                    (state, now, cid, state),
                )
            messages = []
            for row in db.execute(
                """SELECT id,project,stream,expected,mode,body,expires
                    FROM commands WHERE device=? AND state='queued' ORDER BY created LIMIT 16""",
                (device,),
            ).fetchall():
                current = db.execute(
                    "SELECT event FROM workers WHERE stream=?", (row["stream"],)
                ).fetchone()
                if not current or json.loads(current[0])["event_id"] != row["expected"]:
                    db.execute(
                        "UPDATE commands SET state='stale',body=NULL,updated=? WHERE id=?",
                        (now, row["id"]),
                    )
                else:
                    messages.append(dict(row))
            return {
                "v": 1,
                "device": device,
                "batch": key(data["batch"]),
                "commands": messages,
                "presence_v": 1,
                "disabled": sorted(self.disabled(db, "")),
            }

    def api(self, auth, op, doc):
        role, device = auth
        check(isinstance(doc, dict))
        if op == "exchange":
            check(role == "device", "forbidden", 403)
            return self.exchange(device, doc)
        check(role in ("control", "read"), "forbidden", 403)
        write = role == "control"
        check(write or op in ("workers", "replies"), "forbidden", 403)
        projects = set(filter(None, (device or os.getenv("CW_READ_PROJECTS", "")).split(",")))

        def allowed(p):
            return write or not projects or p in projects

        now = int(time.time())
        with self.tx() as db:
            self.maintain(db, now)
            if op == "workers":
                out = []
                server_off = self.disabled(db, "")
                signals = presence.index(db)
                observed_now = presence.instant(time.time())
                for (
                    row
                ) in db.execute("""SELECT w.*,d.seen FROM workers w JOIN devices d USING(device)
                                       ORDER BY d.seen DESC, w.stream"""):
                    project = row["project"]
                    if not allowed(project) or doc.get("project_key", project) != project:
                        continue
                    event = json.loads(row["event"])
                    eff = presence.project(event, observed_now, signals)
                    event.update(
                        **presence.public(eff),
                        reason=eff["reason"],
                        effective=eff["effective_status"],
                        explicit_wait=eff["explicit_wait"],
                    )
                    enabled = project not in self.disabled(db, row["device"]) | UNSCOPED
                    latest = db.execute(
                        """SELECT eid FROM replies WHERE stream=? AND project=?
                                         ORDER BY seq DESC LIMIT 1""",
                        (row["stream"], project),
                    ).fetchone()
                    out.append(
                        dict(
                            event,
                            device=row["device"],
                            last_seen=row["seen"],
                            replies_enabled=enabled,
                            server_enabled=project not in server_off,
                            latest_reply_id=latest[0] if latest and enabled else None,
                        )
                    )
                return {"items": out, "can_control": write, "version": "0.4.3"}
            project = key(doc["project_key"])
            check(allowed(project), "forbidden", 403)
            if op == "policy":
                check(write, "forbidden", 403)
                check(isinstance(doc["enabled"], bool) and project not in UNSCOPED)
                if doc["enabled"] and project in self.disabled(db, ""):
                    db.execute("INSERT OR REPLACE INTO cutoffs VALUES(?,?)", (project, time.time()))
                    db.execute("DELETE FROM disabled WHERE device='' AND project=?", (project,))
                elif not doc["enabled"]:
                    db.execute("INSERT OR IGNORE INTO disabled VALUES('',?)", (project,))
                    db.execute("DELETE FROM replies WHERE project=?", (project,))
                    db.execute(
                        "UPDATE supervisor_watch SET read_replies=0 WHERE project=?", (project,)
                    )
                return {"project_key": project, "enabled": doc["enabled"]}
            stream = key(doc["stream_id"])
            if op == "digest":
                from cw import journal

                check(
                    write and set(doc) == {"stream_id", "project_key", "event_id"}, "forbidden", 403
                )
                check(isinstance(doc["event_id"], str) and len(doc["event_id"]) <= 128)
                return journal.owner_digest(db, project, stream, doc["event_id"])
            if op == "replies":
                count = doc.get("limit", 1)
                before = doc.get("before_seq", 2**63 - 1)
                check(
                    type(count) is int
                    and 1 <= count <= 10
                    and type(before) is int
                    and 0 < before < 2**63
                )
                rows = db.execute(
                    """SELECT eid AS event_id,seq,created,body AS text FROM replies
                              WHERE stream=? AND project=? AND seq<? ORDER BY seq DESC LIMIT ?""",
                    (stream, project, before, count),
                )
                return {"items": [dict(r) for r in rows]}
            check(write, "forbidden", 403)
            if op == "send":
                return self.enqueue(db, doc, stream, project, now)
            check(op == "receipts", "not_found", 404)
            return {
                "items": [
                    dict(r)
                    for r in db.execute(
                        """SELECT id,mode,state,expected,created,
                expires,updated FROM commands WHERE stream=? AND project=?
                ORDER BY created DESC,rowid DESC LIMIT 20""",
                        (stream, project),
                    )
                ]
            }

    @staticmethod
    def enqueue(db, doc, stream, project, now):
        cid, body = key(doc["id"]), clean(doc["text"], 8192)
        mode, expected = doc["mode"], doc["expected_event_id"]
        check(body and len(cid) >= 16 and mode in ("steer", "next") and isinstance(expected, str))
        digest = hashlib.sha256(
            json.dumps([stream, project, mode, expected, body]).encode()
        ).hexdigest()
        old = db.execute("SELECT digest,state FROM commands WHERE id=?", (cid,)).fetchone()
        if old:
            check(old["digest"] == digest, "id_conflict", 409)
            return {"id": cid, "state": old["state"]}
        row = db.execute(
            "SELECT * FROM workers WHERE stream=? AND project=?", (stream, project)
        ).fetchone()
        check(row and project not in UNSCOPED, "unknown_target", 409)
        event = json.loads(row["event"])
        check(
            not db.execute(
                """SELECT 1 FROM observations WHERE stream=? AND anchor=?
            AND kind='sleeping'""",
                (stream, expected),
            ).fetchone(),
            "sleeping",
            409,
        )
        check(
            event["event_id"] == expected and event["turn_id"] and matches(event, mode),
            "stale_target",
            409,
        )
        check(
            not db.execute(
                """SELECT 1 FROM commands WHERE expected=?
              AND state NOT IN ('expired','stale','rejected')""",
                (expected,),
            ).fetchone(),
            "already_sent",
            409,
        )
        db.execute(
            "INSERT INTO commands VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                cid,
                row["device"],
                project,
                stream,
                expected,
                mode,
                body,
                digest,
                "queued",
                now,
                now + TTL,
                now,
            ),
        )
        return {"id": cid, "state": "queued"}
