"""Synthetic CW/1 archive, no client logs, external services or model access."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from cw import journal, progress, projects
from cw.engine import Local
from cw.settings import LOCAL_TZ
from cw.store import EVENT_EXPECTED_STATUS


class Journal(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.app = Local(Path(home.name) / "test.db")
        self.store = self.app.store
        self.t = datetime(2025, 7, 10, 12, tzinfo=LOCAL_TZ)

    def emit(
        self,
        n,
        event="activity",
        summary="Check tests",
        project="one",
        turn="t1",
        at=None,
        kind="explicit",
    ):
        row = dict(
            v=1,
            stream_id="codex.dev.a",
            seq=n,
            event_id=f"codex.dev.a:{n}",
            source="codex",
            actor="Worker",
            project_key=project,
            event=event,
            summary=summary,
            summary_kind=kind,
            status=EVENT_EXPECTED_STATUS[event],
            at=(at or self.t + timedelta(minutes=n)).isoformat(),
            turn_id=turn,
            task_id=None,
            result=None,
            parent_stream=None,
        )
        self.app.send("state" if event == "pulse" else "history", row)
        return row

    def day(self, project=None):
        return journal.daily(self.store, self.t.date().isoformat(), project)

    def test_replay_late_delivery_and_day_boundaries(self):
        start = self.emit(1, "start", "Check build")
        self.emit(4, "turn_end", "Stopped", kind="rule")
        self.emit(2, summary="Build front end")
        self.emit(3, "pulse", "Noise")
        self.app.send("history", start)
        self.emit(5, "start", "Tomorrow", at=self.t + timedelta(hours=13))
        self.emit(6, "start", "Yesterday", at=self.t - timedelta(hours=13))
        report = self.day()
        self.assertEqual(len(report["entries"]), 1)
        e = report["entries"][0]
        self.assertEqual(e["current_action"], "Build front end")
        self.assertEqual(e["methods"], ["Check build", "Build front end"])
        self.assertEqual(e["event"], "turn_end")
        self.assertEqual(e["duration_sec"], 180)
        self.assertEqual(e["event_count"], 3)
        self.assertEqual(e["reply_event_id"], "codex.dev.a:4")
        self.assertEqual(json.loads(journal.export(report, "jsonl"))["hour"], 12)
        self.assertIn("Build front end", journal.export(report, "md"))
        self.assertNotIn("Noise", json.dumps(report))
        with self.assertRaises(ValueError):
            journal.daily(self.store, "bad-date")

    def test_isolated_turns_and_projects_and_legacy_events(self):
        self.emit(1, summary="First project")
        self.emit(2, project="two", summary="Private second")
        self.emit(3, turn="t2", summary="Later turn")
        self.emit(4, turn=None, summary="Legacy worker")
        self.emit(5, turn=None, summary="Legacy update")
        rows = self.day("one")["entries"]
        self.assertEqual(len(rows), 4)
        self.assertNotIn("Private second", str(rows))
        self.assertIsNone(
            projects.project_board(self.store)["projects"][0]["threads"][0]["progress"]
        )
        self.assertFalse(self.day("absent")["entries"])
        with self.store.connect() as db:
            self.assertEqual(
                journal.recent(db, "one", "codex.dev.a", "t1", 5)["methods"], ["First project"]
            )

    def test_projection_ignores_repeated_steps_and_filtered_data(self):
        self.emit(1, summary="Build")
        self.emit(2, summary="Build")
        self.emit(3, summary="Review")
        self.emit(4, "turn_end", "Ended", kind="rule")
        with self.store.connect() as db:
            db.execute("UPDATE cw_events SET protected_hold=1 WHERE seq=3")
        board = projects.project_board(self.store)["projects"][0]["threads"][0]
        self.assertEqual(board["progress"]["methods"], ["Build"])
        self.assertEqual(self.day()["entries"][0]["current_action"], "Build")
        self.assertNotIn("Review", str(board["progress"]))
        self.assertNotIn("payload_json", json.dumps(self.day()))

    def test_safe_excerpts(self):
        lines = "**24 tests passed**\nNext steps: review the draft\n/opt/work/private\n```\nignored\n```"
        self.assertEqual(
            journal.reply_digest(lines),
            dict(outcome_summary="24 tests passed", next_blocker="Next steps: review the draft"),
        )
        self.assertIsNone(journal.reply_digest("password=hidden"))
        self.assertIsNone(journal.reply_digest("https://example.com/path"))
        self.assertNotIn("discard", str(journal.reply_digest("[已更新](discard)\n待确认文案。")))

    def test_tool_allowlist_and_filename_opt_in(self):
        sh = dict(tool_name="exec_command", tool_input={"cmd": "python3 -m pytest -k PRIVATE_ARG"})
        self.assertEqual(progress.action(sh, True), "运行 Python 测试")
        self.assertEqual(
            progress.action(dict(tool_name="unknown", tool_input={"query": "private"})), ""
        )
        with patch.dict(os.environ, CW_PROGRESS_FILES="1"):
            for file in (
                "../private.key",
                "hidden/.folder/run.py",
                "secrets.py",
                "key.env",
                "a.py?x=1",
                "https://example.org/file.md",
            ):
                self.assertEqual(progress.filename(file), "")
            p = dict(tool_name="apply_patch", tool_input="*** Update File: src/view.tsx\n+ OMIT")
            self.assertEqual(progress.action(p), "修改文件")
            self.assertEqual(progress.action(p, True), "修改文件 · view.tsx")
            ag = dict(
                toolCall={
                    "name": "run_command",
                    "args": {"CommandLine": "npm run build --password=hidden"},
                }
            )
            self.assertEqual(progress.action(ag, True), "构建前端")

    def test_bounded_steps_keep_first_report_across_a_long_turn(self):
        self.emit(1, "start", "Review layouts")
        for n in range(2, 36):
            self.emit(n, summary=f"Review component {n}")
        record = projects.project_board(self.store)["projects"][0]["threads"][0]["progress"]
        self.assertEqual(record["goal"], "Review layouts")
        self.assertEqual(len(record["methods"]), 8)
        self.assertEqual(record["current_action"], "Review component 35")
        self.assertIn("Review layouts", journal.export(self.day(), "md"))

    def test_unverified_moves_only_in_display_and_recovers(self):
        self.emit(1)

        def snap(minutes):
            return self.store.build_snapshot(now=self.t + timedelta(minutes=minutes))

        self.assertTrue(snap(61)["workstations"][0]["can_park"])
        self.assertFalse(snap(120)["queues"]["codex"])
        parked = snap(121)
        self.assertTrue(parked["queues"]["codex"][0]["parked"])
        self.assertEqual(parked["stats"]["offline_threads"], 0)
        self.assertEqual(parked["stats"]["unverified_threads"], 1)
        self.assertEqual(parked["stats"]["parked_threads"], 1)
        self.assertEqual(parked["stats"]["today_completed"], 0)
        self.assertTrue(self.store.park_seat("codex.dev.a", "codex.dev.a:1"))
        self.assertTrue(snap(61)["queues"]["codex"][0]["parked"])
        self.assertEqual(self.day()["entries"][0]["event_count"], 1)
        self.emit(2, "wait", "Review draft")
        self.assertFalse(self.store.park_seat("codex.dev.a", "codex.dev.a:1"))
        self.assertTrue(snap(242)["workstations"][0]["explicit_wait"])
