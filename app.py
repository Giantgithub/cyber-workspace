#!/usr/bin/env python3
"""Local dashboard and event receiver. No remote dependencies."""

from __future__ import annotations

import argparse
import hmac
import json
import mimetypes
import os
import re
import runpy
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from cw import bridge, channel, console, journal, projects, supervisor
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

    def respond(self, status, obj, ct="application/json; charset=utf-8", *, headers=None):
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
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def local_host(self):
        return bool(
            re.fullmatch(
                r"(?:localhost|127[.]0[.]0[.]1)(?::[0-9]{1,5})?",
                self.headers.get("Host", "").lower(),
            )
        )

    def safe_host(self):
        host = self.headers.get("Host", "").lower()
        if len(self.headers.get_all("Host", [])) != 1:
            return False
        if self.server.sessions.host == "127.0.0.1":
            return host in {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }
        return bool(
            self.server.sessions.token and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?", host)
        )

    def owner(self):
        return self.server.sessions.is_owner(self.headers.get("Cookie"))

    def console_origin(self):
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin", "").lower()
        return self.headers.get("X-CW-Console") == "1" and (
            origin == "https://" + host or (self.local_host() and origin == "http://" + host)
        )

    def console_post(self, op):
        try:
            channel.check(self.console_origin() and self.server.sessions.token, "forbidden", 403)
            channel.check(
                self.headers.get_content_type() == "application/json", "invalid_request", 415
            )
            size = int(self.headers.get("Content-Length", 0))
            channel.check(0 < size <= 8192, "invalid_size", 413)
            doc = json.loads(self.rfile.read(size))
            channel.check(isinstance(doc, dict))
            if op == "login":
                token = self.server.sessions.authenticate(doc["token"], self.client_address[0])
                return self.respond(
                    200,
                    {"owner": True},
                    headers={"Set-Cookie": self.server.sessions.cookie(token, self.local_host())},
                )
            channel.check(self.owner(), "unauthorized", 401)
            if op == "logout":
                self.server.sessions.is_owner(self.headers.get("Cookie"), logout=True)
                return self.respond(
                    200,
                    {"owner": False},
                    headers={"Set-Cookie": self.server.sessions.cookie("", self.local_host())},
                )
            if op == "park":
                channel.check(set(doc) == {"stream_id", "event_id"})
                stream = channel.key(doc["stream_id"])
                live = self.server.app.snapshot(evidence=self.server.channel.evidence())
                channel.check(
                    any(
                        d["thread_id"] == stream
                        and d["event_id"] == doc["event_id"]
                        and d.get("can_park")
                        for d in live["workstations"]
                    ),
                    "stale_target",
                    409,
                )
                channel.check(
                    self.server.app.store.park_seat(stream, doc["event_id"]), "stale_target", 409
                )
                return self.respond(200, {"parked": True})
            if op == "notion":
                result = self.server.notion.configure(doc)
            else:
                result = console.change(self.server.channel, op, doc)
            return self.respond(200, result)
        except channel.Fault as exc:
            return self.respond(exc.status, {"detail": str(exc)})
        except (TypeError, KeyError, ValueError, AttributeError, RecursionError):
            return self.respond(400, {"detail": "invalid_request"})
        except Exception:
            return self.respond(503, {"detail": "settings_unavailable"})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self.safe_host():
            return self.respond(403, {"detail": "Invalid host"})
        u = urlsplit(self.path)
        args = dict((k, v[0]) for k, v in parse_qs(u.query).items())
        app = self.server.app
        if u.path == "/healthz":
            return self.respond(200, {"ready": True})
        if u.path.startswith("/api/") and self.headers.get("Authorization"):
            # Connector bearer tokens are scoped to the POST API, never to dashboard GET routes.
            return self.respond(403, {"detail": "forbidden"})
        if u.path == API + "/session":
            return self.respond(
                200, {"protected": bool(self.server.sessions.token), "owner": self.owner()}
            )
        if self.server.sessions.token and not self.owner():
            if u.path.startswith("/api/"):
                return self.respond(401, {"detail": "unauthorized"})
            if u.path in ("/", "/index.html", "/channel.html", "/settings.html"):
                where = {"/channel.html": "messages", "/settings.html": "settings"}.get(
                    u.path, "office"
                )
                return self.respond(303, b"", headers={"Location": "/login.html?next=" + where})
        if u.path == API + "/settings":
            if not self.owner():
                return self.respond(403, {"detail": "owner_required"})
            rows = projects.project_board(app.store)["projects"]
            with self.server.channel.tx() as db:
                off = self.server.channel.disabled(db, "")
                catalog = []
                for project in rows:
                    name = project["project_key"]
                    flags = supervisor.status(db, name, int(time.time()))
                    catalog.append(
                        dict(
                            key=name,
                            name=project["display_name"],
                            supervisor=flags["enabled"],
                            monitor=flags["monitor"],
                            read_replies=flags["read_replies"],
                            last_scan=flags["last_scan"],
                            can_ask=flags["allowed"] and flags["configured"],
                            replies=name not in off and name not in channel.UNSCOPED,
                            scoped=name not in channel.UNSCOPED,
                        )
                    )
            return self.respond(
                200,
                dict(
                    console.read_settings(self.server.channel),
                    notion=self.server.notion.status(),
                    projects=catalog,
                ),
            )
        if u.path == API:
            if args.get("mode") == "demo":
                return self.respond(200, self.server.sample)
            return self.respond(200, app.snapshot(evidence=self.server.channel.evidence()))
        if u.path == API + "/projects":
            return self.respond(
                200, projects.project_board(app.store, evidence=self.server.channel.evidence())
            )
        if u.path == API + "/journal":
            try:
                channel.check(set(args) <= {"project_key", "date", "format"})
                report = journal.daily(app.store, args.get("date"), args.get("project_key"))
                fmt = args.get("format", "json")
                if fmt == "json":
                    return self.respond(200, dict(report, owner=self.owner()))
                body = journal.export(report, fmt).encode()
                media = "application/x-ndjson" if fmt == "jsonl" else "text/markdown"
                return self.respond(
                    200,
                    body,
                    media + "; charset=utf-8",
                    headers={
                        "Content-Disposition": f'attachment; filename="activity-{report["date"]}.{fmt}"'
                    },
                )
            except (ValueError, OverflowError):
                return self.respond(400, {"detail": "invalid_request"})
        if u.path == API + "/project-history":
            try:
                items = projects.thread_history(
                    app.store,
                    args["project_key"],
                    args["stream_id"],
                    int(args.get("before_seq", 2**63 - 1)),
                )
            except (ValueError, KeyError, OverflowError):
                return self.respond(400, {"detail": "invalid_request"})
            return self.respond(200, items)
        if u.path == API + "/supervisor/alerts":
            if not self.owner():
                return self.respond(401, {"detail": "owner_required"})
            try:
                result = supervisor.api(self.server.channel, app.store, "control", "inbox", {})
            except channel.Fault as exc:
                if exc.status != 503:
                    return self.respond(exc.status, {"detail": str(exc)})
                result = {"items": [], "projects": []}
            return self.respond(200, result)
        if u.path == API + "/supervisor":
            with self.server.channel.tx() as db:
                info = supervisor.status(db, args.get("project_key"), int(time.time()))
                info["owner"] = self.owner()
            return self.respond(200, info)
        if u.path == API + "/health":
            return self.respond(
                200,
                {
                    "service": "ready",
                    "delivery": self.server.delivery_status,
                    "channel": getattr(self.server, "channel_status", "idle"),
                },
            )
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

    def channel_request(self):
        try:
            if not self.headers.get("Authorization") and self.owner() and self.console_origin():
                auth = ("control", "")
            else:
                auth = channel.authorize(self.headers.get("Authorization"), self.server.channel)
            operation = self.path[len(channel.PATH) :]
            if auth[0] == "device" and self.headers.get("Origin"):
                raise channel.Fault("forbidden", 403)
            if self.headers.get_content_type() != "application/json":
                return self.respond(415, {})
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= (channel.MAX_PACKET if auth[0] == "device" else 65536):
                return self.respond(413, {})
            doc = json.loads(self.rfile.read(size))
            if operation == "pair":
                channel.check(auth == ("device", doc["device"]), "wrong_device", 403)
                return self.respond(200, {"device": auth[1], "paired": True})
            if operation.startswith("supervisor/"):
                result = supervisor.api(
                    self.server.channel,
                    self.server.app.store,
                    auth[0],
                    operation.split("/", 1)[1],
                    doc,
                )
            else:
                result = self.server.channel.api(auth, operation, doc)
        except channel.Fault as exc:
            return self.respond(exc.status, {"detail": str(exc)})
        except (TypeError, ValueError, AttributeError, KeyError, OverflowError, RecursionError):
            return self.respond(400, {"detail": "invalid_request"})
        except Exception:
            return self.respond(503, {"detail": "channel_unavailable"})
        return self.respond(200, result)

    def do_POST(self):
        if self.safe_host() and self.path.startswith(API + "/settings/"):
            return self.console_post(self.path[len(API + "/settings/") :])
        if self.safe_host() and self.path.startswith(channel.PATH):
            return self.channel_request()
        if not self.safe_host() or self.headers.get("Origin"):
            return self.respond(403, {})
        if self.path != API + "/events":
            return self.respond(404, {})
        secret = os.getenv("CW_WRITE_TOKEN", "")
        actor = None
        header = self.headers.get("Authorization", "")
        if not (
            len(secret) >= 32
            and hmac.compare_digest(header.encode(), ("Bearer " + secret).encode())
        ):
            try:
                actor = channel.authorize(header, self.server.channel)
            except (ValueError, TypeError):
                return self.respond(
                    401 if secret or self.server.sessions.token else 403, {"detail": "unauthorized"}
                )
            if actor[0] not in ("ingest", "device"):
                return self.respond(403, {"detail": "forbidden"})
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
            if actor and actor[0] == "device":
                source = event.get("source")
                if source not in channel.SOURCES or not str(event.get("stream_id")).startswith(
                    f"{source}.{actor[1]}."
                ):
                    return self.respond(403, {"detail": "wrong_device"})
                if source == "runner" and str(event.get("parent_stream")).split(".")[1:2] != [
                    actor[1]
                ]:
                    return self.respond(403, {"detail": "wrong_parent_device"})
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


def create_server(port=8765, roster=None, host="127.0.0.1"):
    from cw.notion_link import NotionLink

    sessions = console.Sessions(host)
    os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    live = Local()
    if roster:
        apply_roster(live.store, json.loads(Path(roster).read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory() as tmp:
        sample = demo(Path(tmp) / "sample.sqlite")
    server = ThreadingHTTPServer((host, port), Handler)
    server.sessions = sessions
    server.notion = NotionLink(live)
    server.app = live
    server.channel = channel.Hub(DATA / "channel.sqlite3")
    server.codex_control = False
    server.codex_observe = False
    server.sample = sample
    server.fields = set(cw_contract_payload()["state_fields"])
    server.delivery_status = "idle"
    return server


def pump(server, stop):
    cli = runpy.run_path(str(ROOT / "cyberctl"))
    with_db = cli["setup"]()
    device = cli["val"](with_db, "device")
    if server.codex_observe:
        cli["start_observer"](stop)
    last_gc = -301
    while not stop.is_set():
        try:
            if not os.getenv("CW_CHANNEL_URL") and cli["transport"]() != "off":
                bridge.cycle(
                    with_db,
                    cli["transaction"],
                    device,
                    lambda doc: server.channel.exchange(device, doc),
                )
                if server.codex_control:
                    cli["dispatch_codex"](with_db)
            elif time.monotonic() - last_gc > 300:
                server.channel.expire()
                last_gc = time.monotonic()
            server.channel_status = "ok"
        except Exception as ex:
            server.channel_status = type(ex).__name__
        try:
            if cli["transport"]() == "local":
                result = cli["drain"](with_db, client=server.app, limit=100)
                server.delivery_status = "paused" if result.get("issues") else "ok"
            else:
                server.delivery_status = "external"
            server.app.daily()
            server.notion.tick()
        except Exception as ex:
            server.delivery_status = type(ex).__name__
        stop.wait(2)
    with_db.close()


def main():
    parser = argparse.ArgumentParser(description="Cyber Workspace")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8765")))
    parser.add_argument("--host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument(
        "--manage", action="store_true", help="Prompt privately for a local dashboard key"
    )
    parser.add_argument("--roster", help="JSON file with optional fixed seats")
    parser.add_argument("--channel-ws-port", type=int, help="Optional loopback WebSocket listener")
    parser.add_argument(
        "--codex", action="store_true", help="Enable local Codex control for paired users"
    )
    parser.add_argument(
        "--observe-codex",
        action="store_true",
        help="Observe local Codex activity without granting control",
    )
    args = parser.parse_args()
    if not (STATIC / "index.html").is_file():
        parser.error("Build the web UI first: cd web && npm ci && npm run build")
    if args.codex and args.observe_codex:
        parser.error("Choose --observe-codex or --codex, not both")
    if args.codex or args.observe_codex:
        from cw import control

        control.check_socket()
    if args.manage:
        import getpass

        if args.host != "127.0.0.1" or not os.isatty(0):
            parser.error("--manage requires a local terminal")
        os.environ["CW_ADMIN_TOKEN"] = getpass.getpass(
            "Dashboard key (32+ random ASCII characters): "
        )
        if not os.environ["CW_ADMIN_TOKEN"]:
            parser.error("A key is required")
    try:
        server = create_server(args.port, args.roster, args.host)
    except channel.Fault as exc:
        parser.error(str(exc))
    server.codex_control = args.codex
    server.codex_observe = args.codex or args.observe_codex
    ws = None
    if args.channel_ws_port:
        ws = bridge.websocket_server(server.channel, args.channel_ws_port)
        threading.Thread(target=ws.serve_forever, daemon=True).start()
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
        if ws:
            ws.shutdown()
        server.server_close()
        worker.join(4)


if __name__ == "__main__":
    main()
