"""Contract and access tests for the project view and optional advisory mailbox."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cw import channel, projects, supervisor
from cw.engine import Local, apply_roster
from cw.store import EVENT_EXPECTED_STATUS


class ProjectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.app = Local(Path(temp.name) / "events.db")
        self.store = self.app.store
        self.channel = channel.Hub(Path(temp.name) / "messages.db")
        env = patch.dict(
            os.environ,
            {
                "CW_CONTROL_TOKEN": "o" * 36,
                "CW_SUPERVISOR_TOKEN": "s" * 36,
                "CW_SUPERVISOR_PROJECTS": "alpha",
                "CW_CHANNEL_DEVICES": "{}",
                "CW_WRITE_TOKEN": "",
                "CW_READ_TOKEN": "r" * 32,
            },
        )
        env.start()
        self.addCleanup(env.stop)
        self.now = datetime.now(timezone.utc)

    def event(self, stream="s1", project="alpha", seq=1, event="start", age=0, **extra):
        doc = dict(
            v=1,
            stream_id=stream,
            event_id=stream + ":" + str(seq),
            seq=seq,
            project_key=project,
            event=event,
            status=EVENT_EXPECTED_STATUS[event],
            actor="Studio",
            source="codex",
            at=(self.now - timedelta(minutes=age)).isoformat(),
            summary="Review layouts",
            summary_kind="explicit",
            **extra,
        )
        self.app.send("history", doc)
        return doc

    def board(self):
        return {
            p["project_key"]: p["threads"] for p in projects.project_board(self.store)["projects"]
        }

    def test_old_threads_and_rerouting(self):
        self.event(age=40 * 24 * 60)
        self.event(project="beta", seq=2, event="wait")
        rows = self.board()
        self.assertFalse(rows["alpha"][0]["current"])
        self.assertEqual(rows["alpha"][0]["reason"], "historical")
        self.assertEqual(rows["beta"][0]["effective"], "standby")
        self.assertTrue(rows["beta"][0]["current"])
        self.assertNotIn("payload_json", json.dumps(rows))
        self.assertNotIn("source_page_id", json.dumps(rows))

    def test_multiple_streams_one_role(self):
        apply_roster(self.store, [dict(role_id="qa", name="Reviewer", streams=["s1", "s2"])])
        self.event()
        self.event("s2", event="turn_end")
        self.assertEqual({r["role_id"] for r in self.board()["alpha"]}, {"qa"})
        self.assertEqual(len(self.board()["alpha"]), 2)

    def test_results_are_authoritative_only_and_survive_new_work(self):
        self.store.register_task(project_key="alpha", task_id="review", owner_stream="s1")
        e = self.event(event="task_result", result="completed", task_id="review")
        self.app.send("state", e)
        self.assertTrue(self.board()["alpha"][0]["verified"])
        self.event(seq=2, event="turn_end")
        current = self.board()["alpha"][0]
        self.assertEqual(current["completions"], 1)
        self.assertFalse(current["verified"])
        self.assertEqual(current["changes"], 2)
        self.assertTrue(
            projects.thread_history(self.store, "alpha", "s1", 3)["items"][1]["verified"]
        )

    def test_history_paged_in_sequence(self):
        for seq in range(1, 35):
            self.event(seq=seq, event="activity")
        self.event(project="beta", seq=35)
        a = projects.thread_history(self.store, "alpha", "s1", 100)
        b = projects.thread_history(self.store, "alpha", "s1", a["items"][-1]["seq"])
        self.assertTrue(a["more"])
        self.assertFalse(b["more"])
        self.assertEqual([r["seq"] for r in a["items"] + b["items"]], list(range(34, 0, -1)))

    def owner(self, op, **kw):
        return supervisor.api(
            self.channel, self.store, "control", op, dict(project_key="alpha", **kw)
        )

    def external(self, op, **data):
        return supervisor.api(self.channel, self.store, "supervisor", op, data)

    def ask(self):
        self.event()
        self.owner("settings", enabled=True)
        return self.owner("ask", question="What should I check?", event_ids=["s1:1"])

    def test_missing_credentials_and_off_by_default(self):
        self.assertEqual(channel.authorize("Bearer " + "s" * 36)[0], "supervisor")
        with self.assertRaises(channel.Fault):
            self.owner("ask", question="Review", event_ids=[])
        with patch.dict(os.environ, CW_SUPERVISOR_TOKEN=""):
            self.assertFalse(supervisor.configured())
            with self.assertRaises(channel.Fault):
                self.owner("settings", enabled=True)
            self.event()
            self.assertEqual(len(self.board()["alpha"]), 1)

    def test_no_access_to_worker_data_or_execution(self):
        for action in ("workers", "replies", "send", "policy", "receipts", "exchange"):
            with self.assertRaises(channel.Fault):
                self.channel.api(("supervisor", ""), action, {})
        for op in ("settings", "ask", "history"):
            with self.assertRaises(channel.Fault):
                self.external(op)
        with self.assertRaises(channel.Fault):
            supervisor.api(self.channel, self.store, "read", "take", {})

    def test_explicit_selection_only(self):
        self.ask()
        self.event("s2")
        picked = self.external("take")["request"]
        self.assertEqual(len(picked["summaries"]), 1)
        self.assertEqual(set(picked["summaries"][0]), {"actor", "source", "at", "event", "summary"})
        self.assertIsNone(self.external("take")["request"])
        with self.assertRaises(channel.Fault):
            self.external("answer", id=picked["id"], claim="wrong", text="go")
        answer = dict(id=picked["id"], claim=picked["claim"], text="Check parameter A first.")
        self.external("answer", **answer)
        with self.assertRaises(channel.Fault):
            self.external("answer", **answer)
        item = self.owner("history")["items"][0]
        self.assertEqual(item["answer"], answer["text"])
        self.assertNotIn("claim", item)
        with self.channel.tx() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM commands").fetchone()[0], 0)

    def test_scope_and_stale_summary(self):
        self.event()
        self.event("s2", "beta")
        self.event(seq=2)
        self.owner("settings", enabled=True)
        for ids in [["s2:1"], ["s1:1"], ["s1:2", "s1:2"]]:
            with self.assertRaises(channel.Fault):
                self.owner("ask", question="test", event_ids=ids)
        with self.assertRaises(channel.Fault):
            supervisor.api(
                self.channel,
                self.store,
                "control",
                "settings",
                dict(project_key="beta", enabled=True),
            )

    def test_disable_cancels_claim(self):
        self.ask()
        picked = self.external("take")["request"]
        self.owner("settings", enabled=False)
        with self.assertRaises(channel.Fault):
            self.external("answer", id=picked["id"], claim=picked["claim"], text="too late")
        self.assertEqual(self.owner("history")["items"][0]["state"], "cancelled")

    def test_expiration_and_retention(self):
        self.ask()
        when = self.owner("history")["items"][0]["created"]
        with patch("time.time", return_value=when + 901):
            self.assertIsNone(self.external("take")["request"])
            self.assertEqual(self.owner("history")["items"][0]["state"], "expired")
        with patch("time.time", return_value=when + 86401):
            self.assertEqual(self.owner("history")["items"], [])
