"""Exercise real HTTP ingestion with a one-use, local-only server. No account required."""

import json
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib import error, request

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))


def run():
    with tempfile.TemporaryDirectory() as tmp:
        for k in list(os.environ):
            if k.startswith("CW_"):
                os.environ.pop(k)
        os.environ.update(CW_HOME=tmp + "/server", CW_WRITE_TOKEN=secrets.token_urlsafe(32))
        from app import create_server, pump

        service = create_server(0, root / "examples" / "team.json")
        base = f"http://127.0.0.1:{service.server_port}"
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        stop = threading.Event()
        worker = threading.Thread(target=pump, args=(service, stop), daemon=True)
        thread.start()
        worker.start()

        def get(endpoint):
            with request.urlopen(base + endpoint, timeout=5) as resp:
                return json.load(resp)

        def command(*args, data=None, **options):
            result = subprocess.run(
                [sys.executable, *args],
                cwd=root,
                env=dict(os.environ, **options),
                input=json.dumps(data),
                text=True,
                capture_output=True,
                timeout=10,
            )
            assert result.returncode == 0, result.stderr[:180]
            return result.stdout

        try:
            api = "/api/cyber-workspace"
            assert get(api + "?mode=demo")["stats"]["resident_total"] == 5
            assert get(api)["stats"]["resident_total"] == 2
            try:
                request.urlopen(request.Request(base + api + "/events", data=b"{}"), timeout=5)
            except error.HTTPError as ex:
                assert ex.code == 401
            else:
                raise AssertionError("missing authorization accepted")
            repo = Path(tmp) / "fixture"
            repo.mkdir()
            remote = dict(CW_HOME=tmp + "/client", CW_TRANSPORT="http", CW_ENDPOINT=base)
            command("cyberctl", "register", str(repo), "demo", "演示", **remote)
            for tool, row in [
                (
                    "codex",
                    dict(session_id="hello", turn_id="t1", hook_event_name="UserPromptSubmit"),
                ),
                ("antigravity", dict(conversationId="world", hookEventName="PreInvocation")),
                (
                    "claude",
                    dict(
                        session_id="sample-session",
                        prompt_id="sample-prompt",
                        hook_event_name="UserPromptSubmit",
                    ),
                ),
            ]:
                command(
                    "cyberctl",
                    "hook",
                    tool,
                    data=dict(row, cwd=str(repo), prompt="IGNORE_TEST_BODY"),
                    **remote,
                )
            result = json.loads(command("cyberctl", "drain", **remote))
            assert result["queue"]["history"]["acked"] == 3, result
            assert result["queue"]["state"]["acked"] == 3, result
            from datetime import datetime, timezone

            event = {
                "project_key": "demo",
                "event": "start",
                "seq": 1,
                "at": datetime.now(timezone.utc).isoformat(),
                "summary": "运行代码评审。",
            }
            for _ in range(2):
                command("-m", "extensions.agent", data=event, CW_BOT_ROLE="reviewer", **remote)
            archive = get(api + "/archive")["items"]
            assert len(archive) == 4 and "IGNORE_TEST_BODY" not in json.dumps(archive)
            live = get(api)
            assert live["stats"]["active_threads"] == 4 and live["stats"]["resident_busy"] == 1
            assert not (repo / ".cyber-status").exists()
            # Default uploader and app share a local spool without HTTP credentials.
            command("cyberctl", "register", str(repo), "demo", "演示")
            command(
                "cyberctl",
                "hook",
                "codex",
                data=dict(
                    session_id="offline",
                    turn_id="v1",
                    cwd=str(repo),
                    hook_event_name="UserPromptSubmit",
                ),
            )
            for _ in range(15):
                if len(get(api + "/daily")["items"]) == 5:
                    break
                time.sleep(0.4)
            assert len(get(api + "/daily")["items"]) == 5
            assert len(get(api + "/archive")["items"]) == 5
            # Exercise the same routing policy using synthetic inputs in all three formats.
            # The folder name must not become a public project key or summary.
            child = repo / "UNPUBLISHED_FIXTURE"
            child.mkdir()
            (child / "package.json").touch()
            command("cyberctl", "register", str(repo), "demo", "演示", "--container", **remote)
            for i in range(2):
                command(
                    "cyberctl",
                    "hook",
                    "codex",
                    data={
                        "session_id": "hello",
                        "turn_id": "t1",
                        "cwd": str(repo),
                        "hook_event_name": "PostToolUse",
                        "tool_name": "exec_command",
                        "tool_use_id": str(i),
                        "tool_input": {"workdir": str(child)},
                    },
                    **remote,
                )
                command(
                    "cyberctl",
                    "hook",
                    "antigravity",
                    data={
                        "conversationId": "world",
                        "cwd": str(repo),
                        "hookEventName": "PostToolUse",
                        "toolCall": {
                            "id": str(i),
                            "name": "run_command",
                            "args": {"Cwd": str(child)},
                        },
                    },
                    **remote,
                )
                command(
                    "cyberctl",
                    "hook",
                    "claude",
                    data={
                        "session_id": "sample-session",
                        "cwd": str(repo),
                        "prompt_id": "sample-prompt",
                        "hook_event_name": "PostToolUse",
                        "tool_use_id": f"tool-{i}",
                        "tool_name": "Read",
                        "tool_input": {"file_path": str(child / "package.json")},
                        "tool_response": {"content": "NEVER_EXPORT_TOOL_RESPONSE"},
                    },
                    **remote,
                )
            queue = json.loads(command("cyberctl", "drain", **remote))
            assert not queue["issues"], queue
            snapshot = get(api)
            inferred = [d for d in snapshot["workstations"] if d["project_key"].startswith("auto-")]
            assert len(inferred) == 3 and {d["source"] for d in inferred} == {
                "codex",
                "antigravity",
                "claude",
            }
            assert len({d["project_key"] for d in inferred}) == 1
            assert "UNPUBLISHED_FIXTURE" not in json.dumps([snapshot, get(api + "/archive")])
            assert "NEVER_EXPORT_TOOL_RESPONSE" not in json.dumps([snapshot, get(api + "/archive")])
            command(
                "cyberctl",
                "hook",
                "claude",
                data={
                    "session_id": "sample-session",
                    "cwd": str(repo),
                    "hook_event_name": "SessionEnd",
                },
                **remote,
            )
            command("cyberctl", "drain", **remote)
            assert get(api)["queues"]["claude"][0]["source"] == "claude"
            print(
                "PASS: isolated demo, local delivery, authenticated HTTP, duplicate retry, generic team bridge, daily roll-up, adaptive project routing for three simulated clients"
            )
        finally:
            stop.set()
            service.shutdown()
            service.server_close()
            thread.join(4)
            worker.join(4)


if __name__ == "__main__":
    run()
