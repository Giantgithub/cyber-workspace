"""Single-owner browser sessions and revocable, scoped connector credentials."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from http.cookies import CookieError, SimpleCookie

from cw.channel import check, credentials, key


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS connector_keys (
          kind TEXT NOT NULL, subject TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
          projects TEXT NOT NULL, created INTEGER NOT NULL, used INTEGER,
          PRIMARY KEY(kind,subject)
        );
    """)


def lookup(hub, header):
    if not header.startswith("Bearer ") or not os.getenv("CW_ADMIN_TOKEN"):
        return None
    with hub.tx() as db:
        fingerprint = digest(header[7:])
        item = db.execute(
            "SELECT * FROM connector_keys WHERE fingerprint=?", (fingerprint,)
        ).fetchone()
        if not item:
            return None
        now = int(time.time())
        if (item["used"] or 0) < now - 10:
            db.execute("UPDATE connector_keys SET used=? WHERE fingerprint=?", (now, fingerprint))
        if item["kind"] == "read":
            return ("read", item["projects"])
        return (item["kind"], item["subject"])


def read_settings(hub):
    with hub.tx() as db:
        items = [
            dict(r)
            for r in db.execute(
                "SELECT kind,subject,projects,created,used FROM connector_keys ORDER BY kind,subject"
            )
        ]
    return {
        "items": items,
        "managed": [
            {"kind": role, "subject": subject}
            for role, subject in credentials()
            if role in ("supervisor", "device", "read", "ingest")
        ],
    }


def change(hub, operation, doc):
    kind = doc["kind"]
    check(kind in ("device", "supervisor", "read", "ingest"))
    subject = key(doc["subject"]) if kind == "device" else ""
    if kind == "device":
        check(re.fullmatch(r"[A-Za-z0-9_-]{1,64}", subject), "invalid_device")
    check((kind, subject) not in credentials(), "environment_managed", 409)
    check(operation in ("issue", "revoke"))
    with hub.tx() as db:
        if operation == "revoke":
            db.execute("DELETE FROM connector_keys WHERE kind=? AND subject=?", (kind, subject))
            if kind == "supervisor":
                from cw import monitor

                monitor.stop(db)
                db.execute("UPDATE supervisor_projects SET enabled=0")
                db.execute("DELETE FROM supervisor_presence")
                db.execute("""UPDATE consultations SET state='cancelled',claim=NULL
                              WHERE state IN ('pending','claimed')""")
            if kind == "device":
                db.execute("UPDATE devices SET seen=0 WHERE device=?", (subject,))
                db.execute(
                    "UPDATE commands SET state='rejected',body=NULL WHERE device=? AND state='queued'",
                    (subject,),
                )
            return {"revoked": True}
        check(
            not db.execute(
                "SELECT 1 FROM connector_keys WHERE kind=? AND subject=?", (kind, subject)
            ).fetchone(),
            "already_paired",
            409,
        )
        scope = doc.get("projects", "")
        check(isinstance(scope, str) and len(scope) <= 2048)
        if kind != "read":
            check(not scope)
        else:
            scope = ",".join(sorted({key(p.strip()) for p in scope.split(",") if p.strip()}))
            check(scope, "projects_required")
        value = secrets.token_urlsafe(36)
        db.execute(
            "INSERT INTO connector_keys VALUES(?,?,?,?,?,NULL)",
            (kind, subject, digest(value), scope, int(time.time())),
        )
        return {"token": value}


class Sessions:
    lifetime = 8 * 3600

    def __init__(self, host):
        self.token = os.getenv("CW_ADMIN_TOKEN", "")
        if self.token:
            check(
                self.token.isascii()
                and not re.search(r"\s", self.token)
                and len(self.token) >= 32
                and self.token not in credentials().values(),
                "invalid_admin_token",
            )
        if host != "127.0.0.1":
            check(self.token, "CW_ADMIN_TOKEN_required_for_hosting")
        self.host = host
        self.lock = threading.Lock()
        self.sessions = {}
        self.failures = {}

    def authenticate(self, value, addr):
        check(self.token and isinstance(value, str), "disabled", 403)
        now = time.monotonic()
        with self.lock:
            self.failures = {a: v for a, v in self.failures.items() if v[1] > now}
            count, end = self.failures.get(addr, (0, now + 60))
            check(count < 10, "rate_limited", 429)
            if not hmac.compare_digest(value.encode(), self.token.encode()):
                self.failures[addr] = (count + 1, end)
                check(False, "unauthorized", 401)
            self.failures.pop(addr, None)
            self.sessions = {k: v for k, v in self.sessions.items() if v > now}
            if len(self.sessions) >= 40:
                self.sessions.pop(next(iter(self.sessions)))
            token = secrets.token_urlsafe(32)
            self.sessions[digest(token)] = now + self.lifetime
            return token

    def is_owner(self, cookie, logout=False):
        if not self.token or not cookie:
            return False
        try:
            value = SimpleCookie(cookie).get("cw_session")
        except CookieError:
            return False
        if not value:
            return False
        with self.lock:
            fingerprint = digest(value.value)
            valid = self.sessions.get(fingerprint, 0) > time.monotonic()
            if logout:
                self.sessions.pop(fingerprint, None)
            return valid

    def cookie(self, token, local):
        secure = "" if local else "; Secure"
        return f"cw_session={token}; Max-Age={self.lifetime if token else 0}; Path=/; HttpOnly; SameSite=Strict{secure}"
