#!/usr/bin/env python3
"""Local dashboard and event receiver. No remote dependencies."""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import runpy
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from cw.engine import Local, apply_roster, demo
from cw.settings import DATA, ROOT
from cw.store import cw_contract_payload

STATIC = (ROOT / "static").resolve()
API = "/api/cyber-workspace"
MAX_BODY = 16384


class Handler(BaseHTTPRequestHandler):
    server_version = "CyberWorkspace"
    sys_version = ""

    def log_message(self, *args):
        pass

    def respond(self, status, obj, ct="application/json; charset=utf-8"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def safe_host(self):
        port = self.server.server_port
        return self.headers.get("Host", "").lower() in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.safe_host():
            return self.respond(403, {"detail": "Invalid host"})
        u = urlsplit(self.path)
        args = dict((k, v[0]) for k, v in parse_qs(u.query).items())
        app = self.server.app
        if u.path == API:
            if args.get("mode") == "demo":
                return self.respond(200, self.server.sample)
            return self.respond(200, app.snapshot())
        if u.path == API + "/health":
            return self.respond(200, {"service": "ready", "delivery": self.server.delivery_status})
        if u.path == API + "/contract":
            return self.respond(200, cw_contract_payload(list(app.store.list_projects().values())))
        if u.path in (API + "/archive", API + "/daily"):
            filters = {k: args[k] for k in ("work_date", "project_key", "stream_id") if k in args}
            if u.path.endswith("/daily"):
                rows = app.store.query_daily_summaries(**filters)
            else:
                rows = app.store.query_archive_events(**filters)
            return self.respond(200, {"items": rows})
        try:
            p = (STATIC / (unquote(u.path).lstrip("/") or "index.html")).resolve()
            if (
                p.is_relative_to(STATIC)
                and p.is_file()
                and p.suffix in (".html", ".css", ".js", ".svg", ".woff2")
            ):
                return self.respond(
                    200,
                    p.read_bytes(),
                    mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                )
        except (OSError, ValueError):
            pass
        self.respond(404, {"detail": "Not found"})

    def do_POST(self):
        if not self.safe_host() or self.headers.get("Origin"):
            return self.respond(403, {})
        if self.path != API + "/events":
            return self.respond(404, {})
        secret = os.getenv("CW_WRITE_TOKEN", "")
        if len(secret) < 32:
            return self.respond(403, {"detail": "HTTP ingest disabled"})
        if not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), ("Bearer " + secret).encode()
        ):
            return self.respond(401, {"detail": "Invalid authorization"})
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, {})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= MAX_BODY:
                return self.respond(413, {})
            doc = json.loads(self.rfile.read(length))
            event = doc["event"]
            if not isinstance(event, dict) or set(event) - self.server.fields:
                raise ValueError()
            result = self.server.app.ingest(doc["origin"], event)
            if not result.get("accepted"):
                return self.respond(409, {"detail": "Event conflict"})
            return self.respond(
                200,
                {
                    "event_id": event["event_id"],
                    "accepted": True,
                    "duplicate": result.get("duplicate", False),
                },
            )
        except (ValueError, AttributeError, TypeError, KeyError, OverflowError, RecursionError):
            return self.respond(400, {"detail": "Invalid event"})


def create_server(port=8765, roster=None):
    os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    live = Local()
    if roster:
        apply_roster(live.store, json.loads(Path(roster).read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory() as tmp:
        sample = demo(Path(tmp) / "sample.sqlite")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.app = live
    server.sample = sample
    server.fields = set(cw_contract_payload()["state_fields"])
    server.delivery_status = "idle"
    return server


def pump(server, stop):
    cli = runpy.run_path(str(ROOT / "cyberctl"))
    with_db = cli["setup"]()
    while not stop.is_set():
        try:
            if cli["transport"]() == "local":
                result = cli["drain"](with_db, client=server.app, limit=100)
                server.delivery_status = "paused" if result.get("issues") else "ok"
            else:
                server.delivery_status = "external"
            server.app.daily()
        except Exception as ex:
            server.delivery_status = type(ex).__name__
        stop.wait(2)
    with_db.close()


def main():
    parser = argparse.ArgumentParser(description="Cyber Workspace")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--roster", help="JSON file with optional fixed seats")
    args = parser.parse_args()
    if not (STATIC / "index.html").is_file():
        parser.error("Build the web UI first: cd web && npm ci && npm run build")
    server = create_server(args.port, args.roster)
    stop = threading.Event()
    worker = threading.Thread(target=pump, args=(server, stop), daemon=True)
    worker.start()
    print(f"Cyber Workspace  http://127.0.0.1:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        worker.join(4)


if __name__ == "__main__":
    main()
