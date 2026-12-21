import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cw.engine import Local, apply_roster, demo
from cw.store import compute_effective_state
from extensions.agent import convert
from extensions.notion import fetch_window


class Server(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.app = Local(self.path / "db")
        self.store = self.app.store
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.event = dict(
            v=1,
            stream_id="local.alfa",
            seq=1,
            event_id="local.alfa:1",
            source="codex",
            actor="Alfa",
            project_key="sample",
            event="start",
            status="working",
            at=self.now.isoformat(),
            summary="检查本地示例。",
            summary_kind="rule",
            turn_id="t1",
            task_id=None,
            parent_stream=None,
            result=None,
        )

    def test_demo_separation(self):
        snap = demo(self.path / "fixture")
        self.assertGreater(len(snap["workstations"]), 5)
        self.assertEqual(snap["stats"]["resident_total"], 5)
        self.assertFalse(self.app.snapshot()["workstations"])
        self.assertFalse(self.store.query_archive_events())

    def test_duplicate_and_stale(self):
        newer = dict(self.event, seq=2, event_id="local.alfa:2", event="turn_end", status="standby")
        self.app.send("state", newer)
        self.app.send("history", self.event)
        self.app.send("history", newer)
        self.app.send("history", newer)
        self.assertEqual(self.app.snapshot()["workstations"][0]["seq"], 2)
        self.assertEqual(len(self.store.query_archive_events()), 2)
        self.assertEqual(self.app.snapshot()["stats"]["today_completed"], 0)
        self.app.daily()
        self.assertEqual(self.store.query_daily_summaries()[0]["event_count"], 2)

    def test_authority_and_daily(self):
        self.store.register_task(project_key="sample", task_id="publish", owner_stream="local.alfa")
        result = dict(
            self.event, status="offline", event="task_result", result="completed", task_id="publish"
        )
        self.app.send("history", result)
        self.app.send("state", result)
        self.app.daily()
        self.app.daily()
        row = self.store.query_daily_summaries()[0]
        self.assertEqual(row["completed_count"], 1)
        self.assertEqual(self.app.snapshot()["stats"]["today_completed"], 1)
        self.assertEqual(self.app.snapshot()["queues"]["codex"][0]["status"], "offline")

    def test_thresholds(self):
        for age, color in [(599, "red"), (600, "blue"), (1800, "grey")]:
            effective = compute_effective_state(
                "working", "activity", (self.now - timedelta(seconds=age)).isoformat(), self.now
            )
            self.assertEqual(effective["light"], color)

    def test_redaction_and_invalid(self):
        marker = "ntn_" + "x" * 24
        self.app.send("history", dict(self.event, summary=marker))
        self.assertNotIn(marker, json.dumps(self.app.snapshot()))
        with self.assertRaises(ValueError):
            self.app.send("state", dict(self.event, seq=0))
        with self.assertRaises(ValueError):
            self.app.send("state", dict(self.event, event_id="mismatch:1"))

    def test_extension_requires_binding(self):
        data = {
            "seq": 1,
            "event": "start",
            "at": self.now.isoformat(),
            "project_key": "example",
            "summary": "检查软件包。",
        }
        role = convert(data, "reviewer")
        with self.assertRaises(ValueError):
            self.app.send("state", role)
        with self.assertRaises(ValueError):
            convert(dict(data, prompt="must not be sent"), "reviewer")
        apply_roster(
            self.store, [{"role_id": "reviewer", "name": "Reviewer", "streams": ["team.reviewer"]}]
        )
        self.app.send("history", role)
        self.assertEqual(self.app.snapshot()["stats"]["resident_busy"], 1)

    def test_notion_cursor(self):
        class Fake:
            def call(s, method, path, body):
                self.assertIn("filter_properties=", path)
                if "start_cursor" in body:
                    self.assertEqual(body["start_cursor"], "next")
                    return {"results": [2], "has_more": False}
                return {"results": [1], "has_more": True, "next_cursor": "next"}

        self.assertEqual(
            list(
                fetch_window(
                    Fake(), "example", "created_time", self.now - timedelta(days=1), self.now
                )
            ),
            [1, 2],
        )
