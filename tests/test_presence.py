"""Virtual-time checks for quiet turns, scheduled rest and independent runner evidence."""

import contextlib
import json
import os
import runpy
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from cw import bridge, channel, control, presence, projects
from cw.engine import Local


class Presence(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.root = root / "work"
        self.root.mkdir()
        env = patch.dict(
            os.environ,
            HOME=str(root),
            CW_TRANSPORT="local",
            CW_OBSERVE_SECONDS="60",
            CW_WAKE_GRACE_SECONDS="300",
            CW_PROJECT_MD="0",
        )
        env.start()
        self.addCleanup(env.stop)
        self.cli = runpy.run_path(str(Path(__file__).resolve().parents[1] / "cyberctl"))
        self.cli["setup"].__globals__["DATA"] = root / "client"
        self.db = self.cli["setup"]()
        self.addCleanup(self.db.close)
        self.cli["register"](self.db, self.root, "demo", "Demo")
        self.device = self.cli["val"](self.db, "device")
        self.tx = self.cli["transaction"]
        self.hub = channel.Hub(root / "hub.db")
        self.store = Local(root / "events.db").store
        self.start = 1700000000
        self.now = self.start
        self.clock = patch("time.time", side_effect=lambda: self.now)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.first = self.hook("UserPromptSubmit")
        self.sync()

    def dt(self):
        return datetime.fromtimestamp(self.now, timezone.utc)

    def hook(self, evt, turn="one", **extra):
        return self.cli["ingest"](
            self.db,
            "codex",
            dict(session_id="mine", cwd=str(self.root), turn_id=turn, hook_event_name=evt, **extra),
            self.now,
        )

    def sync(self):
        for r in self.db.execute("SELECT payload FROM events"):
            event = json.loads(r[0])
            if not self.store.get_archived_event(event["event_id"]):
                self.store.ingest_record(event, origin="state", now=self.dt())
                if event["event"] != "pulse":
                    self.store.ingest_record(event, origin="history", now=self.dt())
        return bridge.cycle(
            self.db, self.tx, self.device, lambda doc: self.hub.exchange(self.device, doc)
        )

    def observe(self, kind, event=None, **kw):
        e = event or self.first
        return self.cli["report_observation"](
            self.db, dict(event_id=e["event_id"], turn_id=e["turn_id"], kind=kind, **kw)
        )

    def views(self, reason, **fields):
        evidence = self.hub.evidence()
        snap = self.store.build_snapshot(now=self.dt(), evidence=evidence)
        board = projects.project_board(self.store, now=self.dt(), evidence=evidence)
        message = self.hub.api(("control", ""), "workers", {})
        sid = self.first["stream_id"]
        worker = next(t for t in message["items"] if t["stream_id"] == sid)
        desk = next(
            t for t in snap["workstations"] + snap["queues"]["codex"] if t["thread_id"] == sid
        )
        row = next(t for p in board["projects"] for t in p["threads"] if t["stream_id"] == sid)
        for part in (worker, desk, row):
            self.assertEqual(part["reason"], reason, part)
            for k, v in fields.items():
                self.assertEqual(part[k], v)
        return desk, snap

    def test_time_boundaries_and_online_device_not_liveness(self):
        for age, reason in [
            (599, "start"),
            (600, "idle_10m"),
            (1799, "idle_10m"),
            (1800, "progress_unverified"),
            (3600, "progress_unverified"),
        ]:
            self.now = self.start + age
            self.sync()
            d, s = self.views(reason)
            self.assertFalse(d["explicit_wait"])
            self.assertEqual(s["stats"]["today_completed"], 0)

    def test_wait_remains_actionable(self):
        self.hook("PermissionRequest")
        self.now += 7200
        self.sync()
        d, s = self.views("wait")
        self.assertTrue(d["explicit_wait"])
        self.assertEqual(s["stats"]["waiting_threads"], 1)

    def test_one_hour_does_not_change_business_identity(self):
        request = dict(
            id="idempotent-command",
            mode="steer",
            text="please review",
            expected_event_id=self.first["event_id"],
            project_key="demo",
            stream_id=self.first["stream_id"],
        )
        for i in range(1, 61):
            self.now = self.start + i * 60
            if i == 60:
                self.hub.api(("control", ""), "send", request)
            self.observe("running")
            self.sync()
        d, s = self.views(
            "confirmed_running",
            last_progress_at=self.store.get_archived_event(self.first["event_id"])["at"],
            last_observed_at=presence.iso(self.now),
        )
        self.assertEqual(d["event_id"], self.first["event_id"])
        self.assertEqual(d["status"], "working")
        self.assertEqual(len(s["recent_events"]), 1)
        self.assertEqual(len(self.store.query_archive_events()), 1)
        self.assertEqual(self.db.execute("select count(*) from deliveries").fetchone()[0], 2)
        with self.tx(self.db):
            self.assertEqual(
                bridge.claim(self.db, self.first["stream_id"])["text"], request["text"]
            )
        self.now += 179
        self.views("confirmed_running")
        self.now += 1
        self.views("progress_unverified")

    def test_sleep_early_resume_overdue_and_cancel(self):
        self.observe("sleeping", wake_at=self.now + 7200)
        self.sync()
        self.now += 3600
        self.assertFalse(self.observe("running")["recorded"])
        d, s = self.views("scheduled_sleep", wake_at=presence.iso(self.start + 7200))
        self.assertEqual(s["stats"]["waiting_threads"], 0)
        self.assertEqual(s["stats"]["sleeping_threads"], 1)
        self.now += 3600
        self.views("wake_pending")
        self.now += 299
        self.views("wake_pending")
        self.now += 1
        self.views("wake_unverified")
        self.observe("resumed")
        self.sync()
        self.views("confirmed_running", wake_at=None)
        self.now += 1
        self.observe("sleeping", wake_at=self.now + 1800)
        self.now += 120
        self.observe("cancelled")
        self.sync()
        self.views("progress_unverified", wake_at=None)
        self.now += 1
        self.observe("sleeping", wake_at=self.now + 1800)
        self.now += 20
        self.observe("resumed")
        self.sync()
        self.views("confirmed_running", wake_at=None)

    def test_matching_clock_only_and_turn_change(self):
        args = dict(
            tool_name="clock.sleep", tool_use_id="clock-1", tool_input={"duration_ms": 1800000}
        )
        self.hook("PreToolUse", **args)
        self.now += 420
        self.hook("PreToolUse", **args)
        self.hook("PostToolUse", tool_name="clock.sleep", tool_use_id="another")
        self.sync()
        self.views("scheduled_sleep", wake_at=presence.iso(self.start + 1800))
        self.hook("PostToolUse", **args)
        self.sync()
        self.views("observed_running")
        self.hook("PreToolUse", **dict(args, tool_use_id="new"))
        old = bridge.batch(self.db, self.device)
        self.hook("Stop")
        self.sync()
        self.views("turn_end", wake_at=None)
        self.hook("UserPromptSubmit", turn="two")
        self.sync()
        self.hub.exchange(self.device, old)
        self.views("start", wake_at=None)
        with self.assertRaises(self.cli["Problem"]):
            self.observe("running")

    def test_clock_does_not_guess_or_reuse_closed_turn(self):
        self.hook(
            "PreToolUse", tool_name="Bash", tool_use_id="a", tool_input={"command": "sleep 7200"}
        )
        self.hook(
            "PreToolUse", tool_name="clock.sleep", tool_use_id="b", tool_input={"duration_ms": -1}
        )
        self.hook(
            "PreToolUse",
            turn="unknown",
            tool_name="clock.sleep",
            tool_use_id="c",
            tool_input={"duration_ms": 8000},
        )
        self.sync()
        self.views("start", wake_at=None)

    def test_dupe_reorder_other_host_and_delivery_time(self):
        self.observe("sleeping", wake_at=self.now + 1800)
        packet = bridge.batch(self.db, self.device)
        self.now += 2
        self.observe("resumed")
        ack = self.hub.exchange(self.device, packet)
        bridge.confirm(self.db, packet, ack)
        self.sync()
        self.hub.exchange(self.device, packet)
        self.views("observed_running", wake_at=None)
        with self.assertRaises(channel.Fault):
            self.hub.exchange("different", dict(packet, device="different"))
        self.now += 600
        self.hub.exchange(self.device, packet)
        self.views("progress_unverified", wake_at=None)
        self.assertNotIn("mine", str(packet))

    def test_rest_and_fresh_runner_protect_unverified_desk(self):
        runner = self.cli["runner_event"](self.db, dict(job_id="job-2", parent_event_id=self.first["event_id"],
            summary="Background tests", event="start"))
        self.now += 7500
        self.observe("running", runner)
        self.sync()
        desk, snap = self.views("progress_unverified")
        self.assertTrue(desk["has_active_job"])
        self.assertFalse(desk["can_park"])
        self.assertFalse(snap["queues"]["codex"])
        self.observe("sleeping", wake_at=self.now+10000)
        self.now+=8000
        self.sync()
        desk, snap = self.views("scheduled_sleep")
        self.assertFalse(desk["parked"])

    def test_runner_is_independent(self):
        job = dict(
            job_id="job-12",
            parent_event_id=self.first["event_id"],
            summary="Test run",
            event="start",
        )
        runner = self.cli["runner_event"](self.db, job)
        self.assertEqual(runner["source"], "runner")
        self.assertEqual(runner["parent_stream"], self.first["stream_id"])
        self.observe("sleeping", wake_at=self.now + 7200)
        self.now += 3600
        self.observe("running", runner)
        self.sync()
        d, s = self.views("scheduled_sleep")
        self.assertTrue(d["has_active_job"])
        self.assertEqual(d["jobs"][0]["reason"], "confirmed_running")
        self.assertEqual(s["stats"]["active_threads"], 0)
        self.cli["runner_event"](self.db, dict(job, event="checkout"))
        self.sync()
        d, s = self.views("scheduled_sleep")
        self.assertFalse(d["has_active_job"])
        self.assertEqual(s["stats"]["today_completed"], 0)

    def test_host_must_have_loaded_and_matching_turn(self):
        requested = []

        @contextlib.contextmanager
        def socket(control):
            self.assertFalse(control)

            def send(method, params, idx):
                requested.append(method)
                if method == "thread/loaded/list":
                    return {"data": ["not-mine", "mine"]}
                self.assertEqual(params["itemsView"], "notLoaded")
                self.assertEqual(params["threadId"], "mine")
                return {"data": [dict(id=turn, status="inProgress", itemsView="notLoaded")]}

            yield send

        def poll():
            return control.observe_loaded(
                self.db, self.tx, socket, self.cli["read_turns"], self.cli["sha"]
            )

        self.now += 3600
        turn = "other"
        self.assertEqual(poll(), 0)
        turn = "one"
        self.assertEqual(poll(), 1)
        self.sync()
        self.views("confirmed_running")
        self.observe("sleeping", wake_at=self.now + 1800)
        self.assertEqual(poll(), 0)
        self.assertEqual(set(requested), {"thread/loaded/list", "thread/turns/list"})

    def test_old_quiet_wait_is_not_a_permission(self):
        e = dict(
            self.first,
            summary=presence.OLD_QUIET,
            summary_kind="rule",
            event="wait",
            status="standby",
        )
        self.assertFalse(presence.project(e, self.dt())["explicit_wait"])
        self.assertTrue(
            presence.project(dict(e, summary_kind="explicit"), self.dt())["explicit_wait"]
        )

    def test_observing_a_tool_does_not_emit_pulse_or_reset_command(self):
        self.now += 720
        self.assertIsNone(self.hook("PostToolUse", tool_use_id="fresh"))
        self.sync()
        self.views("confirmed_running")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
        self.now += 600
        self.views("idle_10m")
        self.now += 1200
        self.views("progress_unverified")

    def test_sleep_has_no_implicit_approval_or_steering(self):
        self.observe("sleeping", wake_at=self.now + 1800)
        self.sync()
        request = dict(
            id="idempotent-command",
            mode="steer",
            text="hello",
            expected_event_id=self.first["event_id"],
            project_key="demo",
            stream_id=self.first["stream_id"],
        )
        with self.assertRaisesRegex(channel.Fault, "sleeping"):
            self.hub.api(("control", ""), "send", request)
        self.hook("Interrupt")
        self.sync()
        self.views("interrupt", wake_at=None)

    def test_bad_time_and_old_turn_are_rejected(self):
        with self.assertRaises(channel.Fault):
            self.observe("running", observed_at=self.now + 80)
        with self.assertRaises(self.cli["Problem"]):
            self.observe("sleeping", wake_at=self.now - 1)
        with self.assertRaises(self.cli["Problem"]):
            self.observe("running", dict(self.first, turn_id="another"))
        self.assertFalse(bridge.batch(self.db, self.device)["observations"])

    def test_configurable_intervals(self):
        with patch.dict(os.environ, CW_OBSERVE_SECONDS="90", CW_WAKE_GRACE_SECONDS="30"):
            self.observe("running")
            self.sync()
            self.now += 269
            self.views("observed_running")
            self.now += 1
            self.views("progress_unverified")
            self.observe("sleeping", wake_at=self.now + 7200)
            self.sync()
            self.now += 7229
            self.views("wake_pending")
            self.now += 1
            self.views("wake_unverified")

    def test_newer_signal_survives_retry_of_an_older_ack(self):
        self.observe("running")
        old = bridge.batch(self.db, self.device)
        self.now += 10
        self.observe("sleeping", wake_at=self.now + 1800)
        ack = self.hub.exchange(self.device, old)
        bridge.confirm(self.db, old, ack)
        self.assertEqual(bridge.batch(self.db, self.device)["observations"][0]["kind"], "sleeping")
        self.sync()
        self.hub.exchange(self.device, old)
        self.views("scheduled_sleep")

    def test_old_channel_body_and_legacy_wait(self):
        old = bridge.batch(self.db, self.device)
        old.pop("observations")
        response = self.hub.exchange(self.device, old)
        self.assertEqual(response["batch"], old["batch"])
        e = self.first
        self.now += 90
        self.hook("PermissionRequest")
        self.sync()
        self.views("wait")
        with self.assertRaises(self.cli["Problem"]):
            self.observe("running", e)
