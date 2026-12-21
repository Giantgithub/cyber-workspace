"""Isolated network exercise with a simulated independent Agent. No real credentials or tasks."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run():
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        for k in list(os.environ):
            if k.startswith("CW_"):
                del os.environ[k]
        device_token, read, control = (secrets.token_urlsafe(32) for _ in range(3))
        os.environ.update(CW_HOME=str(base / "hub"), CW_CONTROL_TOKEN=control, CW_READ_TOKEN=read)
        from app import create_server
        from cw import bridge, channel

        local = str(base / "device")
        root = base / "repo"
        root.mkdir()
        env = dict(os.environ, CW_HOME=local, CW_TRANSPORT="off", CW_DEVICE_TOKEN=device_token)
        for k in ("CW_READ_TOKEN", "CW_CONTROL_TOKEN"):
            del env[k]

        def cli(*args, payload=None):
            p = subprocess.run(
                [sys.executable, "cyberctl", *args],
                cwd=ROOT,
                env=env,
                text=True,
                capture_output=True,
                input=json.dumps(payload),
                timeout=15,
            )
            assert p.returncode == 0, p.stderr[-350:]
            return json.loads(p.stdout)

        cli("register", str(root), "example", "Demo")
        device = cli("channel-info")["device"]
        os.environ["CW_CHANNEL_DEVICES"] = json.dumps({device: device_token})
        server = create_server(0)
        http = "http://127.0.0.1:" + str(server.server_port)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        ws = None

        def api(op, token=control, code=200, **data):
            req = Request(
                http + channel.PATH + op,
                data=json.dumps(data).encode(),
                headers={"Content-Type": "application/json", "Authorization": "Bearer " + token},
            )
            try:
                with urlopen(req, timeout=5) as res:
                    assert res.status == code
                    return json.load(res)
            except HTTPError as err:
                assert err.code == code, (err.code, op)
                err.close()

        try:
            env["CW_CHANNEL_URL"] = http
            agent = dict(session_id="example-session", turn_id="turn-one", cwd=str(root))
            cli("agent-event", "--stdin", payload=dict(agent, event="start"))
            cli("channel", "--once")
            api("workers", "", 401)
            api("workers", device_token, 403)
            assert api("workers", read)["items"][0]["event"] == "start"

            def observation(kind, **options):
                cli(
                    "observe",
                    "--stdin",
                    payload=dict(
                        kind=kind, event_id=source["event_id"], turn_id=source["turn_id"], **options
                    ),
                )
                cli("channel", "--once")
                return api("workers", read)["items"][0]

            source = api("workers", read)["items"][0]
            assert (
                observation("sleeping", wake_at=time.time() + 1800)["reason"] == "scheduled_sleep"
            )
            if "--http-only" not in sys.argv:
                ws = bridge.websocket_server(server.channel, 0)
                threading.Thread(target=ws.serve_forever, daemon=True).start()
                env["CW_CHANNEL_URL"] = "ws://127.0.0.1:" + str(ws.socket.getsockname()[1])
            resumed = observation("resumed")
            assert (
                resumed["reason"] == "observed_running"
                and resumed["event_id"] == source["event_id"]
            )
            cli(
                "agent-event",
                "--stdin",
                payload=dict(
                    agent,
                    event="turn_end",
                    final_text="测试回复：已完成检查",
                    prompt="do-not-upload",
                    tool_output="private",
                ),
            )
            cli("channel", "--once")
            w = api("workers", read)["items"][0]
            assert "测试回复" not in str(w) and w["latest_reply_id"] == w["event_id"]
            target = dict(stream_id=w["stream_id"], project_key=w["project_key"])
            assert api("replies", read, **target)["items"][0]["text"] == "测试回复：已完成检查"
            cmd = dict(
                **target,
                expected_event_id=w["event_id"],
                mode="next",
                text="请核对第二组",
                id=secrets.token_hex(16),
            )
            api("send", read, 403, **cmd)
            assert api("send", **cmd)["state"] == "queued"
            assert api("send", **cmd)["state"] == "queued"
            assert cli("channel", "--once")["received"] == 1
            cli("channel", "--once")
            assert api("receipts", **target)["items"][0]["state"] == "delivered"
            handle = cli(
                "bind",
                "agent",
                payload=dict(session=agent["session_id"], turn=agent["turn_id"], cwd=str(root)),
            )["handle"]
            req = dict(op="take", handle=handle)
            claimed = cli("adapter", "--stdin", payload=req)["command"]
            assert claimed["text"] == cmd["text"]
            assert cli("adapter", "--stdin", payload=req)["command"] is None
            cli(
                "adapter",
                "--stdin",
                payload=dict(op="ack", handle=handle, id=claimed["id"], state="accepted"),
            )
            cli("channel", "--once")
            assert api("receipts", **target)["items"][0]["state"] == "accepted"
            cli("replies", "example", "off")
            cli("channel", "--once")
            assert not api("replies", **target)["items"]
            assert not api("workers")["items"][0]["replies_enabled"]
            print(
                "PASS: HTTP"
                + (" + WebSocket" if ws else "")
                + ", isolated device, final reply, scopes, durable delivery, provider adapter, ack, purge"
            )
        finally:
            if ws:
                ws.shutdown()
            server.shutdown()
            server.server_close()
            thread.join(2)


if __name__ == "__main__":
    run()
