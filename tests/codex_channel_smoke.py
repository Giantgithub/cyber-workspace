"""Opt-in integration: real Codex binary with disposable HOME, Unix socket and loopback model fixture."""

import contextlib
import json
import os
import runpy
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Model(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.server.calls += 1
        i = self.server.calls
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def event(kind, **kwargs):
            wire = json.dumps(dict(type=kind, **kwargs))
            self.wfile.write(("event: " + kind + "\ndata: " + wire + "\n\n").encode())
            self.wfile.flush()

        ref = "resp_test_" + str(i)
        event("response.created", response=dict(id=ref))
        if i == 2:
            self.server.requested.set()
            self.server.release.wait(10)
        # Steering may cancel the in-flight HTTP stream before its final packet.
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            event(
                "response.output_item.done",
                output_index=0,
                item=dict(
                    id="msg_test_" + str(i),
                    type="message",
                    role="assistant",
                    phase="final_answer",
                    content=[{"type": "output_text", "text": "TEST_OK"}],
                ),
            )
            event("response.completed", response=dict(id=ref, status="completed", output=[]))


def run(binary):
    with (
        tempfile.TemporaryDirectory(dir="/tmp", prefix="cwtest-") as tmp,
        contextlib.ExitStack() as stack,
    ):
        root = Path(tmp).resolve()
        home, project = root / "home", root / "project"
        home.mkdir()
        project.mkdir()
        sock = str(root / "test.sock")
        model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
        model.calls, model.requested, model.release = 0, threading.Event(), threading.Event()
        threading.Thread(target=model.serve_forever, daemon=True).start()
        stack.callback(model.server_close)
        stack.callback(model.shutdown)
        os.environ.clear()
        os.environ.update(
            HOME=str(home),
            PATH="/usr/bin:/bin",
            LANG="en_US.UTF-8",
            CODEX_HOME=str(home),
            CW_CODEX_CLI=binary,
            CW_CODEX_SOCKET=sock,
            CW_HOME=str(root / "device"),
        )
        from cw import bridge, channel, control

        config = [
            'model_provider="cwtest"',
            'model="gpt-5.4"',
            'sandbox_mode="read-only"',
            'model_providers.cwtest={name="CWTest", wire_api="responses", '
            'base_url="http://127.0.0.1:%d/v1", requires_openai_auth=false}' % model.server_port,
        ]
        args = [binary, "app-server", "--listen", "unix://" + sock]
        for cfg in config:
            args.extend(["-c", cfg])
        proc = subprocess.Popen(
            args,
            cwd=project,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        def close():
            model.release.set()
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

        stack.callback(close)
        for _ in range(60):
            if Path(sock).exists():
                break
            if proc.poll() is not None:
                raise RuntimeError("Isolated App Server did not start")
            time.sleep(0.1)
        assert Path(sock).exists()
        cli = runpy.run_path(str(ROOT / "cyberctl"))
        assert cli["DATA"] == root / "device" / "client"
        db = cli["setup"]()
        assert not db.execute("SELECT 1 FROM link.inbox").fetchone()
        stack.callback(db.close)
        cli["register"](db, str(project), "test", "Test")
        dev = cli["val"](db, "device")
        hub = channel.Hub(root / "hub.sqlite")

        def sync():
            bridge.cycle(db, cli["transaction"], dev, lambda d: hub.exchange(dev, d))

        with control.rpc(control=True) as rpc:
            sid = rpc("thread/start", {"cwd": str(project), "sandbox": "read-only"}, 2)["thread"][
                "id"
            ]
            tid = rpc(
                "turn/start", {"threadId": sid, "input": [{"type": "text", "text": "test one"}]}, 3
            )["turn"]["id"]
            print("isolated thread and turn started", flush=True)

            def submit(mode, event):
                cid = secrets.token_hex(16)
                sync()
                target = dict(stream_id=event["stream_id"], project_key="test")
                hub.api(
                    ("control", ""),
                    "send",
                    dict(
                        **target,
                        id=cid,
                        text="test " + mode,
                        expected_event_id=event["event_id"],
                        mode=mode,
                    ),
                )
                sync()
                control.process(db, cli["transaction"], control.rpc, cli["read_turns"], cli["sha"])
                sync()
                receipt = hub.api(("control", ""), "receipts", target)["items"][0]
                assert receipt["id"] == cid, receipt["id"]
                state = receipt["state"]
                print(mode, state, flush=True)
                assert state == "accepted", state

            def callback(name):
                return cli["ingest"](
                    db,
                    "codex",
                    dict(
                        hook_event_name=name,
                        cwd=str(project),
                        session_id=sid,
                        turn_id=tid,
                        last_assistant_message="TEST_OK",
                    ),
                )

            def wait_for_completed(expected, first):
                for i in range(50):
                    turns = cli["read_turns"](rpc, sid, 1, first + i)
                    if turns and turns[0]["id"] == expected and turns[0]["status"] == "completed":
                        return
                    time.sleep(0.12)
                raise AssertionError("turn did not complete in the original thread")

            callback("UserPromptSubmit")
            wait_for_completed(tid, 20)
            assert model.calls == 1
            submit("next", callback("Stop"))
            assert model.requested.wait(6), "second request did not reach the local fixture"
            newer = cli["read_turns"](rpc, sid, 1, 80)[0]
            assert newer["id"] != tid and newer["status"] == "inProgress"
            tid = newer["id"]
            live_event = callback("UserPromptSubmit")
            observed = control.observe_loaded(
                db, cli["transaction"], control.rpc, cli["read_turns"], cli["sha"]
            )
            assert observed == 1, "observer missed the active simulated turn"
            sync()
            signal = hub.evidence()[live_event["stream_id"]]
            assert signal["anchor"] == live_event["event_id"] and signal["kind"] == "running"
            print("read-only host observation confirmed", flush=True)
            submit("steer", live_event)
            model.release.set()
            wait_for_completed(tid, 90)
            print(
                "PASS: isolated Codex, second model request in original thread, active turn steering"
            )


if __name__ == "__main__":
    run(str(Path(sys.argv[1]).resolve(strict=True)))
