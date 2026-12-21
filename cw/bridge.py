"""Local half of CW channel v1. All network work happens outside Hooks."""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import time
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from cw.channel import FINAL, KEEP, MAX_PACKET, PATH, UNSCOPED, check, clean, key, matches
from cw.delivery import NoRedirect
from cw import presence


def attach(db, file):
    db.execute("ATTACH DATABASE ? AS link", (str(file),))
    db.execute("PRAGMA link.secure_delete=ON")
    presence.attach(db)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS link.outgoing(eid PRIMARY KEY, stream, project, created, reply);
        CREATE INDEX IF NOT EXISTS link.expiry ON outgoing(created) WHERE reply IS NOT NULL;
        CREATE INDEX IF NOT EXISTS link.pending ON outgoing(stream,reply IS NULL);
        CREATE TABLE IF NOT EXISTS link.policy(project PRIMARY KEY, local_off DEFAULT 0,
                                             server_off DEFAULT 0, purge);
        CREATE TABLE IF NOT EXISTS link.inbox(id PRIMARY KEY, stream, project, expected, mode, body,
            expires INTEGER, state, changed INTEGER, dirty DEFAULT 1);
    """)


def setting(db, project, value):
    check(key(project) not in UNSCOPED)
    if value != "status":
        check(value in ("off", "on"))
        db.execute("INSERT OR IGNORE INTO link.policy(project) VALUES(?)", (project,))
        db.execute(
            "UPDATE link.policy SET local_off=? WHERE project=?", (int(value == "off"), project)
        )
        if value == "off":
            db.execute("UPDATE link.outgoing SET reply=NULL WHERE project=?", (project,))
            db.execute(
                "UPDATE link.policy SET purge=? WHERE project=?", (secrets.token_hex(12), project)
            )
    row = db.execute("SELECT * FROM link.policy WHERE project=?", (project,)).fetchone()
    return dict(
        project_key=project,
        enabled=not row or not (row["local_off"] or row["server_off"]),
        local_enabled=not row or not row["local_off"],
        purge_pending=bool(row and row["purge"]),
    )


def record(db, event, now, final=None):
    project = event["project_key"]
    stream = event["stream_id"]
    body = None
    if event["event"] == "turn_end" and event["turn_id"] and project not in UNSCOPED:
        if setting(db, project, "status")["enabled"]:
            body = clean(final)
    db.execute(
        "UPDATE link.outgoing SET reply=NULL WHERE reply IS NOT NULL AND created<=?",
        (int(now) - KEEP,),
    )
    db.execute("DELETE FROM link.observations WHERE stream=?", (stream,))
    # Intermediate status ticks can be coalesced. Final replies have their own durable row.
    db.execute("DELETE FROM link.outgoing WHERE stream=? AND reply IS NULL", (stream,))
    db.execute(
        "INSERT INTO link.outgoing VALUES(?,?,?,?,?)",
        (event["event_id"], stream, project, now, body),
    )


def target(db, cmd):
    row = db.execute("SELECT * FROM desks WHERE stream=?", (cmd["stream"],)).fetchone()
    if not row or row["closed"] or not row["last_ev"]:
        return None
    event = json.loads(row["last_ev"])
    observation = presence.local(db, event)
    if observation and observation["kind"] == "sleeping":
        return None
    if (
        event["project_key"] == cmd["project"]
        and event["project_key"] not in UNSCOPED
        and event["event_id"] == cmd["expected"]
        and matches(event, cmd["mode"])
    ):
        return row
    return None


def finish(db, cid, state):
    check(state in FINAL or state == "claimed")
    db.execute(
        "UPDATE link.inbox SET state=?,changed=?,dirty=1,body=NULL WHERE id=?",
        (state, int(time.time()), cid),
    )


def claim(db, stream, *, cid=None):
    # Must run under BEGIN IMMEDIATE. A crash after the claim cannot cause a second invocation.
    row = db.execute(
        """SELECT * FROM link.inbox WHERE stream=? AND state='delivered'
                     AND (? IS NULL OR id=?) ORDER BY rowid LIMIT 1""",
        (stream, cid, cid),
    ).fetchone()
    if not row:
        return None
    if row["expires"] <= time.time():
        finish(db, row["id"], "expired")
    elif not target(db, row):
        finish(db, row["id"], "stale")
    else:
        finish(db, row["id"], "claimed")
        return dict(
            id=row["id"], text=row["body"], mode=row["mode"], expected_event_id=row["expected"]
        )
    return None


def adapter(db, data):
    # Use the same short-lived, turn-bound handle as describe/result.
    from hashlib import sha256

    digest = sha256(
        json.dumps([data["handle"]], ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()
    row = db.execute(
        """SELECT h.stream FROM handles h JOIN desks d ON h.stream=d.stream
                     WHERE h.digest=? AND h.turn=d.turn AND h.expires>? AND d.closed=0""",
        (digest, time.time()),
    ).fetchone()
    check(row, "invalid_handle", 403)
    if data["op"] == "take":
        return {"command": claim(db, row["stream"])}
    check(data["op"] == "ack" and data["state"] in ("accepted", "rejected", "uncertain"))
    cid = key(data["id"])
    item = db.execute(
        "SELECT state FROM link.inbox WHERE id=? AND stream=?", (cid, row["stream"])
    ).fetchone()
    check(item and item[0] in ("claimed", data["state"]), "not_claimed")
    finish(db, cid, data["state"])
    return {"id": cid, "state": data["state"]}


def batch(db, device):
    now = int(time.time())
    db.execute("DELETE FROM link.inbox WHERE expires<=?", (now - KEEP,))
    db.execute(
        "UPDATE link.outgoing SET reply=NULL WHERE created<=? AND reply IS NOT NULL", (now - KEEP,)
    )
    for row in db.execute(
        "SELECT * FROM link.inbox WHERE state IN ('delivered','claimed')"
    ).fetchall():
        if row["expires"] <= now:
            finish(db, row["id"], "expired" if row["state"] == "delivered" else "uncertain")
        elif row["state"] == "delivered" and not target(db, row):
            finish(db, row["id"], "stale")
    rules = db.execute("SELECT * FROM link.policy").fetchall()
    doc = dict(
        v=1,
        device=device,
        batch=secrets.token_hex(12),
        frames=[],
        disabled=[r["project"] for r in rules if r["local_off"]],
        purge={r["project"]: r["purge"] for r in rules if r["purge"]},
        receipts=[
            dict(r)
            for r in db.execute("SELECT id,state,expected FROM link.inbox WHERE dirty=1 LIMIT 64")
        ],
    )
    size = 0
    for row in db.execute("""SELECT o.*,e.payload FROM link.outgoing o JOIN events e USING(eid)
                          ORDER BY o.rowid LIMIT 32"""):
        frame = {"event": json.loads(row["payload"]), "created": row["created"]}
        if row["reply"]:
            frame["reply"] = row["reply"]
        size += len(json.dumps(frame, ensure_ascii=False).encode())
        if size > MAX_PACKET - 65536:
            break
        doc["frames"].append(frame)
    doc["observations"] = presence.packet(db, doc["frames"])
    return doc


def confirm(db, data, ack):
    check(
        ack["v"] == 1 and ack["device"] == data["device"] and ack["batch"] == data["batch"],
        "wrong_ack",
    )
    if ack.get("presence_v") == 1:
        db.execute("INSERT OR IGNORE INTO kv VALUES('presence_ack',?)", (str(time.time()),))
        for obs in data.get("observations", []):
            db.execute(
                """UPDATE link.observations SET dirty=0 WHERE stream=? AND anchor=? AND revision=?""",
                (obs["stream_id"], obs["event_id"], obs["revision"]),
            )
    for frame in data["frames"]:
        db.execute("DELETE FROM link.outgoing WHERE eid=?", (frame["event"]["event_id"],))
    for receipt in data["receipts"]:
        db.execute(
            "UPDATE link.inbox SET dirty=0 WHERE id=? AND state=?",
            (receipt["id"], receipt["state"]),
        )
    for project, nonce in data["purge"].items():
        db.execute(
            "UPDATE link.policy SET purge=NULL WHERE project=? AND purge=?", (project, nonce)
        )
    db.execute("UPDATE link.policy SET server_off=0 WHERE server_off=1")
    for project in ack["disabled"]:
        db.execute("INSERT OR IGNORE INTO link.policy(project) VALUES(?)", (key(project),))
        db.execute("UPDATE link.policy SET server_off=1 WHERE project=?", (project,))
        db.execute("UPDATE link.outgoing SET reply=NULL WHERE project=?", (project,))
    now = int(time.time())
    for cmd in ack["commands"]:
        cid = key(cmd["id"])
        check(
            type(cmd["expires"]) is int
            and clean(cmd["body"], 8192)
            and cmd["mode"] in ("next", "steer"),
            "invalid_command",
        )
        if db.execute("SELECT 1 FROM link.inbox WHERE id=?", (cid,)).fetchone():
            db.execute("UPDATE link.inbox SET dirty=1 WHERE id=?", (cid,))
            continue
        state = "delivered" if target(db, cmd) else "stale"
        if not now < cmd["expires"] <= now + 720:
            state = "expired"
        db.execute(
            "INSERT INTO link.inbox VALUES(?,?,?,?,?,?,?,?,?,1)",
            (
                cid,
                key(cmd["stream"]),
                key(cmd["project"]),
                cmd["expected"],
                cmd["mode"],
                cmd["body"] if state == "delivered" else None,
                cmd["expires"],
                state,
                now,
            ),
        )
    return dict(
        sent=len(data["frames"]), received=len(ack["commands"]), receipts=len(data["receipts"])
    )


def cycle(db, tx, device, exchange):
    with tx(db):
        data = batch(db, device)
    ack = exchange(data)
    with tx(db):
        return confirm(db, data, ack)


def encoded(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


@contextlib.contextmanager
def connection():
    base = os.getenv("CW_CHANNEL_URL", "").rstrip("/")
    token = os.getenv("CW_DEVICE_TOKEN", "")
    url = urlsplit(base)
    check(
        url.hostname
        and not (url.username or url.password or url.query or url.fragment or url.path)
        and (
            url.scheme in ("https", "wss")
            or (url.scheme in ("http", "ws") and url.hostname in ("127.0.0.1", "localhost"))
        ),
        "invalid_channel_url",
    )
    check(
        len(token) >= 32 and token.isascii() and not any(c.isspace() for c in token),
        "invalid_token",
    )
    headers = {"Authorization": "Bearer " + token}
    endpoint = base + PATH + "exchange"
    if url.scheme in ("ws", "wss"):
        from websockets.sync.client import connect

        with connect(
            endpoint,
            additional_headers=headers,
            proxy=None,
            compression=None,
            max_size=MAX_PACKET,
            open_timeout=8,
            close_timeout=2,
        ) as socket:

            def exchange(doc):
                socket.send(encoded(doc))
                return json.loads(socket.recv(timeout=12))

            yield exchange
    else:
        opener = build_opener(NoRedirect)

        def exchange(doc):
            req = Request(
                endpoint,
                data=encoded(doc).encode(),
                headers={**headers, "Content-Type": "application/json"},
            )
            with opener.open(req, timeout=12) as response:
                return json.loads(response.read(MAX_PACKET))

        yield exchange


def websocket_server(hub, port):
    from websockets.sync.server import serve

    def handshake(connection, request):
        try:
            role, device = authorize_ws(request, hub)
            connection.device = device
        except Exception:
            return connection.respond(403, "Forbidden\n")

    def handle(ws):
        try:
            while True:
                payload = json.loads(ws.recv(timeout=45))
                check(authorize_ws(ws.request, hub) == ("device", ws.device))
                ws.send(encoded(hub.exchange(ws.device, payload)))
        except Exception:
            ws.close(1008, "exchange closed")

    return serve(
        handle,
        "127.0.0.1",
        port,
        process_request=handshake,
        compression=None,
        max_size=MAX_PACKET,
        close_timeout=2,
    )


def authorize_ws(request, hub=None):
    from cw.channel import authorize

    check(request.path == PATH + "exchange" and "Origin" not in request.headers)
    role = authorize(request.headers.get("Authorization"), hub)
    check(role[0] == "device")
    return role
