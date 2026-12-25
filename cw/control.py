"""Control a matching, already-loaded Codex session. Never resume or approve on its behalf."""

from __future__ import annotations

import contextlib
import json
import os
import time
from pathlib import Path

from cw import bridge
from cw.channel import check


class Rejected(Exception):
    pass


def check_socket():
    from websockets.sync.client import unix_connect  # noqa: F401

    path = Path(os.getenv("CW_CODEX_SOCKET", ""))
    check(
        path.is_absolute() and path.is_socket() and path.lstat().st_uid == os.getuid(),
        "invalid_codex_socket",
    )
    resolved = path.resolve(strict=True)
    check(
        resolved.is_socket()
        and resolved.stat().st_uid == os.getuid()
        and resolved.parent.stat().st_uid == os.getuid()
        and not resolved.parent.stat().st_mode & 0o022,
        "unsafe_codex_socket",
    )
    return str(resolved)


@contextlib.contextmanager
def rpc(*, control=True):
    # Codex uses HTTP Upgrade + WebSocket frames even on Unix domain sockets.
    from websockets.sync.client import unix_connect

    with unix_connect(
        check_socket(),
        uri="ws://localhost/",
        compression=None,
        open_timeout=4,
        close_timeout=1,
        max_size=2**20,
    ) as sock:

        def send(method, params, idx):
            request = {"method": method, "params": params}
            if idx is not None:
                request["id"] = idx
            sock.send(json.dumps(request))
            if idx is None:
                return
            deadline = time.monotonic() + 8
            while True:
                message = json.loads(sock.recv(timeout=max(0, deadline - time.monotonic())))
                if "method" in message or message.get("id") != idx:
                    continue
                if "error" in message:
                    raise Rejected()
                return message["result"]

        send(
            "initialize",
            {
                "clientInfo": {"name": "cw_channel", "version": "0.4.3"},
                "capabilities": {"experimentalApi": True},
            },
            1,
        )
        send("initialized", {}, None)
        yield send


def process(db, tx, rpc, read_turns, digest):
    items = db.execute("""SELECT i.*,d.binding,d.turn,p.pkey FROM link.inbox i
                JOIN desks d ON d.stream=i.stream JOIN projects p ON p.root=d.root
                WHERE i.state='delivered' AND d.src='codex' ORDER BY i.rowid""").fetchall()
    if not items:
        return
    with rpc(control=True) as send:
        # Only query identifiers. No disk scans and no transcript reads.
        cursor, sid = None, None
        for page in range(10):
            loaded = send("thread/loaded/list", {"cursor": cursor, "limit": 100}, page + 2)
            for item in items:
                sid = next(
                    (
                        s
                        for s in loaded["data"]
                        if isinstance(s, str)
                        and digest("codex", item["pkey"], s) == item["binding"]
                    ),
                    None,
                )
                if sid:
                    break
            cursor = loaded.get("nextCursor")
            if sid or not cursor:
                break
        if not sid:
            return  # disconnected, or this thread belongs to another host
        turns = read_turns(send, sid, 1, 13)
        expected = "inProgress" if item["mode"] == "steer" else "completed"
        if (
            not turns
            or not turns[0]["id"]
            or turns[0]["status"] != expected
            or "t" + digest(turns[0]["id"])[:18] != item["turn"]
        ):
            with tx(db):
                db.execute(
                    """UPDATE link.inbox SET state='stale',dirty=1,body=NULL
                           WHERE id=? AND state='delivered'""",
                    (item["id"],),
                )
            return
        with tx(db):
            cmd = bridge.claim(db, item["stream"], cid=item["id"])
        if not cmd:
            return
        params = {
            "threadId": sid,
            "input": [{"type": "text", "text": cmd["text"], "text_elements": []}],
        }
        steer = cmd["mode"] == "steer"
        if steer:
            params["expectedTurnId"] = turns[0]["id"]
        # An ambiguous result must not cause an automatic replay.
        state = "uncertain"
        try:
            res = send("turn/steer" if steer else "turn/start", params, 14)
            ok = (
                res.get("turnId") == turns[0]["id"]
                if steer
                else bool(res.get("turn", {}).get("id") and res["turn"]["id"] != turns[0]["id"])
            )
            if ok and not steer:
                # Keep the submitting connection alive until the new turn is visible
                # on the same thread. A start RPC alone isn't a delivery receipt.
                for attempt in range(16):
                    latest = read_turns(send, sid, 1, 15 + attempt)
                    if latest and latest[0]["id"] == res["turn"]["id"]:
                        state = "accepted"
                        break
                    time.sleep(0.1)
            elif ok:
                state = "accepted"
        except Exception as exc:
            if isinstance(exc, Rejected):
                state = "rejected"
        finally:
            with tx(db):
                bridge.finish(db, cmd["id"], state)


def observe_loaded(db, tx, rpc, read_turns, digest):
    """Match a registered local binding and live native turn, with no item bodies."""
    from cw import presence

    candidates = db.execute("""
        SELECT d.stream,d.binding,d.turn,d.last_ev,p.pkey
        FROM desks d JOIN projects p ON d.root=p.root
        WHERE d.src='codex' AND d.closed=0 AND d.last_ev IS NOT NULL
    """).fetchall()
    roots = {}
    for row in candidates:
        e = json.loads(row["last_ev"])
        if not presence.observable(e):
            continue
        previous = presence.local(db, e)
        if previous and previous["kind"] == "sleeping":
            continue
        roots.setdefault(row["pkey"], {})[row["binding"]] = e
    if not roots:
        return 0
    count = 0
    with rpc(control=False) as send:
        cursor = None
        request_id = 20
        for page in range(10):
            result = send("thread/loaded/list", {"cursor": cursor, "limit": 100}, page + 2)
            for sid in result["data"]:
                if not isinstance(sid, str):
                    continue
                matches = [
                    by_binding[b]
                    for pk, by_binding in roots.items()
                    if (b := digest("codex", pk, sid)) in by_binding
                ]
                if len(matches) != 1:
                    continue
                e = matches[0]
                request_id += 1
                try:
                    turns = read_turns(send, sid, 1, request_id)
                except Rejected:
                    continue
                if (
                    not turns
                    or turns[0]["status"] != "inProgress"
                    or turns[0].get("completedAt")
                    or not turns[0]["id"]
                    or "t" + digest(turns[0]["id"])[:18] != e["turn_id"]
                ):
                    continue
                with tx(db):
                    current = db.execute(
                        "SELECT last_ev FROM desks WHERE stream=? AND closed=0", (e["stream_id"],)
                    ).fetchone()
                    if current and json.loads(current[0])["event_id"] == e["event_id"]:
                        count += int(presence.record(db, e, "running", time.time()))
            cursor = result.get("nextCursor")
            if not cursor:
                break
    return count
