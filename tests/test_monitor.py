"""Isolated owner, connector and device checks for the optional project monitor."""

import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from cw import channel, console, supervisor
from cw.engine import Local
from cw.store import EVENT_EXPECTED_STATUS, validate_cw_record
from extensions import supervisor as connector


class MonitorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.app = Local(root / "archive.db")
        self.hub = channel.Hub(root / "hub.db")
        self.now = int(time.time()) - 3600
        for context in (
            patch.dict(
                os.environ,
                CW_CONTROL_TOKEN="o" * 36,
                CW_SUPERVISOR_TOKEN="s" * 36,
                CW_SUPERVISOR_PROJECTS="",
                CW_CHANNEL_DEVICES="{}",
                CW_WRITE_TOKEN="",
                CW_SUPERVISOR_WAIT_MINUTES="30",
                CW_WAKE_GRACE_SECONDS="300",
            ),
            patch("time.time", side_effect=lambda: self.now),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.target = dict(project_key="alpha", stream_id="codex.dev.a")

    def event(self, stream="codex.dev.a", project="alpha", seq=1, event="start", age=0, **kw):
        data = dict(
            v=1,
            stream_id=stream,
            seq=seq,
            event_id=f"{stream}:{seq}",
            project_key=project,
            event=event,
            status=EVENT_EXPECTED_STATUS[event],
            actor="Worker",
            source=stream.split(".")[0],
            at=datetime.fromtimestamp(self.now - age, timezone.utc).isoformat(),
            turn_id="one",
            task_id=None,
            result=None,
            parent_stream=None,
            summary="Check layout",
            summary_kind="explicit",
        )
        data.update(kw)
        self.app.send("history", data)
        return data

    def sync(self, event, text=None, observations=None, disabled=None):
        self.hub.exchange(
            "dev",
            dict(
                v=1,
                device="dev",
                batch="batch",
                frames=[dict(event=event, reply=text, created=self.now)],
                receipts=[],
                disabled=disabled or [],
                purge=[],
                observations=observations or [],
            ),
        )

    def ext(self, op, **data):
        return supervisor.api(self.hub, self.app.store, "supervisor", op, data)

    def owner(self, op, **data):
        return supervisor.api(self.hub, self.app.store, "control", op, data)

    def grant(self, project="alpha", **options):
        return self.owner("settings", project_key=project, enabled=True, monitor=True, **options)

    def test_no_implicit_migration_or_unscoped_projects(self):
        self.event()
        self.owner("settings", project_key="alpha", enabled=True)
        self.assertEqual(self.ext("projects"), {"enabled_projects": [], "items": []})
        with self.assertRaises(channel.Fault):
            self.owner("settings", project_key="alpha", enabled=True, read_replies=True)
        for key in ("unassigned", "temporary", "multi-project", "Temporary", "unknown"):
            with self.assertRaises(channel.Fault):
                self.grant(key)
        for op in ("settings", "ask", "dismiss", "inbox", "history", "approve", "send"):
            with self.assertRaises(channel.Fault):
                self.ext(op)
        for op in ("projects", "scan", "milestones", "reply", "alerts"):
            for role in ("control", "read", "device", "ingest"):
                with self.assertRaises(channel.Fault):
                    supervisor.api(self.hub, self.app.store, role, op, {})

    def test_scope_rechecked_and_history_scoped_on_reroute(self):
        self.event()
        self.event(seq=2, event="activity")
        self.event(seq=3, project="beta", summary="Restricted work")
        self.event("codex.dev.b")
        self.grant()
        self.assertNotIn("Restricted", json.dumps(self.ext("projects")))
        self.assertEqual(self.ext("projects")["enabled_projects"], ["alpha"])
        with self.assertRaises(channel.Fault):
            self.ext("projects", project_key="beta")
        with self.assertRaises(channel.Fault):
            self.ext("milestones", project_key="beta", stream_id="codex.dev.a")
        page = self.ext("milestones", **self.target, limit=1)
        self.assertTrue(page["more"])
        self.assertEqual(page["items"][0]["seq"], 2)
        self.assertEqual(self.ext("milestones", **self.target, before_seq=2)["items"][0]["seq"], 1)
        with self.assertRaises(channel.Fault):
            self.ext("milestones", **self.target, limit=31)
        self.grant("beta")
        with patch.dict(os.environ, CW_SUPERVISOR_PROJECTS="alpha"):
            self.assertEqual(self.ext("projects")["enabled_projects"], ["alpha"])
            self.assertNotIn("Restricted", json.dumps(self.ext("projects")))

    def test_latest_reply_requires_two_grants_and_current_matching_turn(self):
        self.sync(self.event(event="turn_end"), "First final reply")
        self.grant()
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
        self.grant(read_replies=True)
        self.assertEqual(self.ext("reply", **self.target)["item"]["text"], "First final reply")
        for op, data in [("projects", {}), ("milestones", self.target), ("scan", {})]:
            self.assertNotIn("First final reply", json.dumps(self.ext(op, **data)))
        for options in (dict(before_seq=2), dict(event_id="codex.dev.a:1"), dict(limit=10)):
            with self.assertRaises(channel.Fault):
                self.ext("reply", **self.target, **options)
        self.event(seq=2, turn_id="two")
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
        self.sync(self.event(event="turn_end", seq=3, turn_id="two"))
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
        self.sync(self.event(event="turn_end", seq=4, turn_id="three"), "New result")
        self.assertEqual(self.ext("reply", **self.target)["item"]["text"], "New result")
        self.grant(read_replies=False)
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
        self.grant(read_replies=True)
        self.hub.api(("control", ""), "policy", dict(project_key="alpha", enabled=False))
        with self.assertRaises(channel.Fault):
            self.grant(read_replies=True)
        self.hub.api(("control", ""), "policy", dict(project_key="alpha", enabled=True))
        self.assertFalse(self.grant()["read_replies"])
        with self.hub.tx() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM replies").fetchone()[0], 0)

    def test_excerpts_are_only_built_on_demand_and_purge_with_reply(self):
        self.event(event="activity", summary="Preparing tests")
        last = self.event(seq=2, event="turn_end", summary="Stopped", summary_kind="rule")
        self.sync(last, "Completed 27 tests.\nNext steps: ask for review.")
        self.grant()
        target = dict(self.target, event_id=last["event_id"])
        view = self.ext("projects")
        self.assertNotIn("27 tests", str(view))
        self.assertEqual(view["items"][0]["progress"]["current_action"], "Preparing tests")
        for role in ("read", "supervisor", "device"):
            with self.assertRaises(channel.Fault):
                self.hub.api((role, ""), "digest", target)
        digest = self.hub.api(("control", ""), "digest", target)["digest"]
        self.assertIn("27 tests", digest["outcome_summary"])
        self.assertFalse(
            self.hub.api(("control", ""), "digest", dict(target, project_key="beta"))["digest"]
        )
        self.grant(read_replies=True)
        self.assertEqual(self.ext("reply", **self.target)["digest"], digest)
        self.assertNotIn("27 tests", str(self.ext("projects")))
        self.hub.api(("control", ""), "policy", dict(project_key="alpha", enabled=False))
        self.assertIsNone(self.hub.api(("control", ""), "digest", target)["digest"])

    def test_local_privacy_and_project_mismatch(self):
        e = self.event(event="turn_end")
        self.grant(read_replies=True)
        self.sync(e, "Output", disabled=["alpha"])
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
        self.sync(self.event(seq=2, event="turn_end", project="beta"), "Different project")
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)

    def test_wait_threshold_retry_restart_dismiss_and_recovery(self):
        self.event(event="wait", age=1799)
        self.grant()
        self.assertFalse(self.ext("scan")["items"])
        self.now += 1
        first = self.ext("scan")["items"][0]
        self.assertEqual(first["kind"], "waiting")
        self.hub = channel.Hub(self.hub.path)
        self.assertEqual(self.ext("scan")["items"], [first])
        uid = first["id"]
        for invalid in (
            dict(id="unknown"),
            dict(id=uid, command="approve"),
            dict(id=uid, advice="token=invalid"),
        ):
            with self.assertRaises(channel.Fault):
                self.ext("alerts", **invalid)
        self.assertTrue(self.ext("alerts", id=uid, advice="Check the request")["created"])
        self.assertFalse(self.ext("alerts", id=uid)["created"])
        self.assertFalse(self.ext("scan")["items"])
        self.assertEqual(self.owner("inbox")["items"][0]["advice"], "Check the request")
        self.owner("dismiss", id=uid)
        self.assertFalse(self.ext("scan")["items"])
        self.assertTrue(self.ext("projects")["items"][0]["explicit_wait"])
        self.event(seq=2, event="wait", age=1800)
        uid = self.ext("scan")["items"][0]["id"]
        self.event(seq=3, event="activity")
        with self.assertRaises(channel.Fault):
            self.ext("alerts", id=uid)
        self.assertFalse(self.ext("scan")["items"])
        self.assertFalse(self.owner("inbox")["items"])

    def test_wake_runner_and_result_since_grant(self):
        self.app.store.register_task(project_key="alpha", task_id="old", owner_stream="codex.dev.a")
        self.event(event="task_result", task_id="old", result="completed")
        self.grant()
        self.assertFalse(self.ext("scan")["items"])
        self.app.store.register_task(project_key="alpha", task_id="new", owner_stream="codex.dev.a")
        self.event(seq=2, event="task_result", task_id="new", result="completed")
        self.event(seq=3, event="turn_end")
        self.event("runner.dev.job", event="interrupt", parent_stream="codex.dev.a")
        e = self.event("codex.dev.b", age=900)
        signal = {k: e[k] for k in ("event_id", "project_key", "stream_id", "turn_id")}
        self.sync(
            e,
            observations=[
                dict(
                    signal,
                    revision=1,
                    observed_at=self.now - 800,
                    kind="sleeping",
                    wake_at=self.now + 60,
                    interval=60,
                )
            ],
        )
        self.assertIn("scheduled_sleep", [i["reason"] for i in self.ext("projects")["items"]])
        self.now += 359
        self.assertEqual(
            sorted(i["kind"] for i in self.ext("scan")["items"]), ["result_ready", "runner_failed"]
        )
        self.now += 1
        cases = self.ext("scan")["items"]
        self.assertEqual(
            sorted(i["kind"] for i in cases), ["result_ready", "runner_failed", "wake_overdue"]
        )
        for item in cases:
            self.ext("alerts", id=item["id"])
        self.event("runner.dev.job", seq=2, event="start", parent_stream="codex.dev.a")
        self.event("codex.dev.b", seq=2)
        self.assertFalse(self.ext("scan")["items"])
        self.assertEqual([i["kind"] for i in self.owner("inbox")["items"]], ["result_ready"])
        self.owner("settings", project_key="alpha", enabled=True, monitor=False)
        self.assertFalse(self.owner("inbox")["items"])
        self.assertFalse(self.ext("projects")["items"])
        self.grant()
        self.assertFalse(self.ext("scan")["items"])

    def test_rule_only_connector_never_requests_model_or_replies(self):
        self.event()
        self.grant()
        calls = []

        def route(url, token, data):
            self.assertTrue(url.startswith("https://example.org" + connector.PREFIX))
            action = url.split("/")[-1]
            calls.append(action)
            return self.ext(action, **data)

        with patch.object(connector, "post", side_effect=route):
            self.assertEqual(connector.patrol("https://example.org", "test"), 0)
            self.event(seq=2, event="wait", age=1801)
            self.assertEqual(connector.patrol("https://example.org", "test"), 1)
            self.assertEqual(connector.patrol("https://example.org", "test"), 0)
        self.assertEqual(calls, ["scan", "scan", "alerts", "scan"])

    def test_revoke_generated_key_clears_grants_and_alerts(self):
        with patch.dict(os.environ, CW_SUPERVISOR_TOKEN="", CW_ADMIN_TOKEN="a" * 36):
            console.change(self.hub, "issue", dict(kind="supervisor"))
            self.event(event="wait", age=1801)
            self.grant(read_replies=True)
            alert = self.ext("scan")["items"][0]
            self.ext("alerts", id=alert["id"])
            console.change(self.hub, "revoke", dict(kind="supervisor"))
            with self.assertRaises(channel.Fault):
                self.ext("scan")
            console.change(self.hub, "issue", dict(kind="supervisor"))
            self.assertEqual(self.ext("projects")["enabled_projects"], [])
            self.assertFalse(self.grant()["read_replies"])
            self.assertFalse(self.owner("inbox")["items"])
            with self.assertRaises(channel.Fault):
                self.ext("alerts", id=alert["id"])

    def test_only_explicit_custom_sources_are_normalized(self):
        e = self.event()
        custom = dict(e, source="custom")
        with patch.dict(os.environ, CW_AGENT_ALIASES=""):
            self.assertEqual(validate_cw_record(custom)[1], "invalid_source")
        with patch.dict(os.environ, CW_AGENT_ALIASES="custom,codex"):
            self.assertEqual(validate_cw_record(custom)[0]["source"], "agent")
            self.assertEqual(validate_cw_record(e)[0]["source"], "codex")

    def test_new_history_receipt_after_state_and_expired_reply(self):
        self.event()
        self.grant(read_replies=True)
        end = self.event(seq=2, event="turn_end")
        self.sync(end, "Output")
        result = dict(
            end,
            seq=3,
            event_id="codex.dev.a:3",
            event="task_result",
            status="offline",
            task_id="check",
            result="completed",
        )
        self.app.send("state", result)
        self.assertEqual(self.ext("scan")["items"], [])
        self.app.send("history", result)
        self.assertEqual(self.ext("scan")["items"][0]["kind"], "result_ready")
        self.sync(self.event(seq=4, event="turn_end"), "New output")
        self.now += channel.KEEP
        with self.assertRaises(channel.Fault):
            self.ext("reply", **self.target)
