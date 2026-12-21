"""Run a disposable local office, two projects and an external supervisor HTTP client."""

import json
import os
import secrets
import sys
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run():
    with tempfile.TemporaryDirectory() as home:
        for k in list(os.environ):
            if k.startswith("CW_"):
                del os.environ[k]
        owner, external, viewer = [secrets.token_urlsafe(32) for _ in range(3)]
        os.environ.update(CW_HOME=home, CW_CONTROL_TOKEN=owner, CW_READ_TOKEN=viewer)
        from app import API, create_server

        server = create_server(0)
        root = f"http://127.0.0.1:{server.server_port}" + API
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def get(path):
            with urlopen(root + path, timeout=4) as res:
                return json.load(res)

        def post(action, token, data=None, expect=200):
            req = Request(
                root + "/channel/" + action,
                data=json.dumps(data or {}).encode(),
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            )
            try:
                with urlopen(req, timeout=4) as response:
                    assert response.status == expect
                    return json.load(response)
            except HTTPError as exc:
                assert exc.code == expect, (action, exc.code)
                exc.close()

        try:
            project = {"project_key": "public"}
            for name in ["public", "private"]:
                e = dict(
                    v=1,
                    project_key=name,
                    stream_id=name,
                    actor="Example",
                    event_id=name + ":1",
                    source="agent",
                    seq=1,
                    event="start",
                    status="working",
                    summary=name + " task",
                    at=datetime.now(timezone.utc).isoformat(),
                    summary_kind="explicit",
                )
                server.app.send("history", e)
            assert len(get("/projects")["projects"]) == 2
            assert (
                get("/project-history?project_key=public&stream_id=public")["items"][0]["summary"]
                == "public task"
            )
            assert not get("/supervisor?project_key=public")["configured"]
            os.environ.update(CW_SUPERVISOR_TOKEN=external, CW_SUPERVISOR_PROJECTS="public")
            assert not get("/supervisor?project_key=public")["enabled"]
            post("supervisor/settings", viewer, dict(project, enabled=True), 403)
            post("supervisor/settings", owner, dict(project_key="private", enabled=True), 403)
            post("supervisor/settings", owner, dict(project, enabled=True))
            post(
                "supervisor/ask",
                owner,
                dict(project, question="Check", event_ids=["private:1"]),
                409,
            )
            post("supervisor/ask", owner, dict(project, question="Check", event_ids=["public:1"]))
            post("workers", external, {}, 403)
            post("send", external, {}, 403)
            post("supervisor/take", owner, {}, 403)
            req = post("supervisor/take", external)["request"]
            assert req["summaries"][0]["summary"] == "public task" and "private" not in str(req)
            assert post("supervisor/take", external)["request"] is None
            post(
                "supervisor/answer",
                external,
                dict(id=req["id"], claim=req["claim"], text="Review totals"),
            )
            assert (
                post("supervisor/history", owner, project)["items"][0]["answer"] == "Review totals"
            )
            assert not post("supervisor/projects", external)["enabled_projects"]
            post("supervisor/settings", owner, dict(project, enabled=True, monitor=True))
            view = post("supervisor/projects", external)
            assert view["enabled_projects"] == ["public"] and "private" not in str(view)
            scope = dict(project, stream_id="public")
            assert (
                post("supervisor/milestones", external, scope)["items"][0]["event_id"] == "public:1"
            )
            post("supervisor/reply", external, scope, 403)
            post("supervisor/scan", viewer, {}, 403)
            post("supervisor/dismiss", external, {}, 403)
            post("supervisor/alerts", external, {"id": "fake"}, 404)
            post(
                "supervisor/settings", external, dict(project, enabled=True, read_replies=True), 403
            )
            post("supervisor/projects", external, dict(project_key="private"), 403)
            for path in (
                "/projects",
                "/project-history?project_key=private&stream_id=private",
                "/supervisor/alerts",
            ):
                try:
                    with urlopen(
                        Request(root + path, headers={"Authorization": "Bearer " + external}),
                        timeout=4,
                    ):
                        raise AssertionError("supervisor accessed owner route")
                except HTTPError as exc:
                    assert exc.code == 403
                    exc.close()
            from extensions.supervisor import patrol

            assert patrol(root[: -len(API)], external) == 0
            os.environ["CW_SUPERVISOR_WAIT_MINUTES"] = "1"
            server.app.send(
                "history",
                dict(
                    e,
                    **dict(
                        project,
                        stream_id="public",
                        event_id="public:2",
                        seq=2,
                        status="standby",
                        event="wait",
                        summary="Waiting for input",
                        at=(datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat(),
                    ),
                ),
            )
            assert patrol(root[: -len(API)], external) == 1
            assert patrol(root[: -len(API)], external) == 0
            alert = post("supervisor/inbox", owner)["items"][0]
            assert alert["kind"] == "waiting"
            post("supervisor/dismiss", owner, dict(id=alert["id"]))
            assert not post("supervisor/inbox", owner)["items"]
            post("supervisor/settings", owner, dict(project, enabled=False))
            assert not post("supervisor/projects", external)["enabled_projects"]
            assert not get("/supervisor?project_key=public")["enabled"]
            print(
                "PASS: project history, disabled by default, owner opt-in, scoped external handoff, reply, patrol, alerts, dismissal and pause"
            )
        finally:
            server.shutdown()
            server.server_close()
            worker.join(3)


if __name__ == "__main__":
    run()
