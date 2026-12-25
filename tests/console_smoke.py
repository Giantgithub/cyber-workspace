"""Test the settings UI protocol against a temporary hosted hub and a separate collector."""

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

from deployment_smoke import BASE, Browser, verify

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))


def run():
    with tempfile.TemporaryDirectory() as tmp:
        for k in list(os.environ):
            if k.startswith("CW_"):
                del os.environ[k]
        os.environ.update(CW_HOME=tmp + "/hub")
        from app import create_server
        from cw.channel import Fault

        try:
            create_server(0, host="0.0.0.0")
        except Fault:
            pass
        else:
            raise AssertionError("hosting must require an owner key")
        admin = secrets.token_urlsafe(36)
        os.environ["CW_ADMIN_TOKEN"] = admin

        def server():
            hub = create_server(0)
            threading.Thread(target=hub.serve_forever, daemon=True).start()
            return hub

        first = server()
        try:
            verify("create", first.server_port)
        finally:
            first.shutdown()
            first.server_close()
        hub = server()
        try:
            verify("verify", hub.server_port)
            b = Browser(hub.server_port)
            b.call(BASE + "/settings/login", {"token": admin})
            b.call(
                BASE + "/settings/issue",
                {"kind": "supervisor"},
                403,
                origin="https://wrong.example",
            )
            owner = b.call(BASE + "/settings")
            assert admin not in str(owner)

            def issue(kind, **fields):
                return b.call(BASE + "/settings/issue", dict(kind=kind, **fields))["token"]

            sup = issue("supervisor")
            assert b.call(BASE + "/supervisor?project_key=demo")["configured"]
            b.call(BASE + "/channel/supervisor/settings", dict(project_key="demo", enabled=True))
            assert b.call(BASE + "/channel/supervisor/take", {}, token=sup)["request"] is None
            b.call(BASE + "/channel/workers", {}, 403, token=sup)
            b.call(BASE + "/settings/revoke", {"kind": "supervisor"})
            b.call(BASE + "/channel/supervisor/take", {}, 401, token=sup)
            assert not b.call(BASE + "/supervisor?project_key=demo")["enabled"]
            env = dict(os.environ, CW_HOME=tmp + "/computer")
            del env["CW_ADMIN_TOKEN"]

            def cli(*args, data=None):
                p = subprocess.run(
                    [sys.executable, "cyberctl", *args],
                    input=json.dumps(data),
                    capture_output=True,
                    text=True,
                    env=env,
                    cwd=root,
                    timeout=15,
                )
                assert p.returncode == 0, (args[0], p.stderr[-90:])
                return json.loads(p.stdout)

            device = cli("channel-info")["device"]
            dev = issue("device", subject=device)
            env["CW_DEVICE_TOKEN"] = dev
            project = Path(tmp).resolve() / "sample"
            project.mkdir()
            cli("register", str(project), "demo", "Demo")
            doc = dict(cwd=str(project), turn_id="example", session_id="demo")
            cli("agent-event", "--stdin", data=dict(doc, event="start"))
            cli(
                "agent-event",
                "--stdin",
                data=dict(doc, event="turn_end", final_text="Synthetic reply"),
            )
            cli("connect", b.origin, "--once")
            office = b.call(BASE + "/projects")
            assert any(p["project_key"] == "demo" for p in office["projects"])
            w = b.call(BASE + "/channel/workers", {})["items"][0]
            assert w["device"] == device
            timeline = b.call(BASE + "/journal?project_key=demo")
            assert timeline["owner"] and len(timeline["entries"]) == 1
            assert "Synthetic reply" not in str(timeline)
            assert b.call(BASE + "/journal?format=md").startswith(b"# ")
            assert json.loads(b.call(BASE + "/journal?format=jsonl"))["event"] == "turn_end"
            b.call(BASE + "/journal?date=invalid", expected=400)
            Browser(hub.server_port).call(BASE + "/journal", expected=401)
            digest = dict(project_key="demo", stream_id=w["stream_id"], event_id=w["event_id"])
            assert (
                b.call(BASE + "/channel/digest", digest)["digest"]["outcome_summary"]
                == "Synthetic reply"
            )
            viewer = issue("read", projects="demo")
            b.call(BASE + "/channel/digest", digest, 403, token=viewer)
            b.call(BASE + "/journal", expected=403, token=viewer)
            assert b.call(BASE + "/channel/workers", {}, token=viewer)["items"]
            b.call(BASE + "/channel/send", {}, 403, token=viewer)
            b.call(BASE + "/settings/revoke", {"kind": "read"})
            other = issue("read", projects="other")
            assert not b.call(BASE + "/channel/workers", {}, token=other)["items"]
            write = issue("ingest")
            b.call(BASE + "/channel/workers", {}, 403, token=write)
            event = dict(
                v=1,
                stream_id="other.case",
                seq=1,
                event_id="other.case:1",
                source="agent",
                actor="Lab",
                project_key="other",
                event="activity",
                status="working",
                at=w["at"],
                summary="Writing a test.",
                summary_kind="explicit",
            )
            b.call(BASE + "/events", dict(origin="history", event=event), 403, token=dev)
            b.call(BASE + "/events", dict(origin="history", event=event), token=write)
            assert not any(k in str(b.call(BASE + "/settings")) for k in (sup, viewer, dev, write))
            b.call(BASE + "/settings/revoke", {"kind": "device", "subject": device})
            b.call(BASE + "/channel/pair", {"device": device}, 401, token=dev)
            with patch("cw.notion_link.NotionLink._run"):
                key = secrets.token_urlsafe(32)
                b.call(
                    BASE + "/settings/notion",
                    dict(action="sync", token=key, state="a" * 32, history="b" * 32),
                )
                assert key not in str(b.call(BASE + "/settings"))
                assert key not in (Path(tmp) / "hub" / "workspaces.sqlite3").read_bytes().decode(
                    errors="ignore"
                )
            print(
                "PASS: one-time credentials, device pairing, event & reply upload, owner access, scopes, revocation, mocked Notion settings"
            )
        finally:
            hub.shutdown()
            hub.server_close()


if __name__ == "__main__":
    run()
