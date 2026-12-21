import contextlib
import json
import os
import runpy
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cw import bridge, channel, control


class Channel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.cli = runpy.run_path(str(Path(__file__).resolve().parents[1] / "cyberctl"))
        self.cli["setup"].__globals__["DATA"] = self.root / "db"
        self.db = self.cli["setup"]()
        self.addCleanup(self.db.close)
        self.cli["register"](self.db, self.project, "project", "Work")
        self.device = self.cli["val"](self.db, "device")
        self.hub = channel.Hub(self.root / "server.db")
        self.owner = ("control", "")
        self.viewer = ("read", "")
        self.tx = self.cli["transaction"]
        self.session = "original-session"
        self.turn = "native-turn"
        self.event("UserPromptSubmit")
        self.sync()

    def event(self, name, text=None, source="codex", **kwargs):
        data = dict(
            session_id=self.session,
            turn_id=self.turn,
            prompt_id=self.turn,
            cwd=str(self.project),
            hook_event_name=name,
            prompt="PRIVATE USER PROMPT",
            transcript_path="NEVER_OPEN",
            tool_response="PRIVATE TOOL RESULT",
            last_assistant_message=text,
            **kwargs,
        )
        return self.cli["ingest"](self.db, source, data)

    def sync(self):
        return bridge.cycle(
            self.db, self.tx, self.device, lambda p: self.hub.exchange(self.device, p)
        )

    def api(self, action, actor=None, **kw):
        return self.hub.api(actor or self.owner, action, kw)

    def worker(self):
        return self.api("workers")["items"][0]

    def target(self):
        return dict(stream_id=self.worker()["stream_id"], project_key="project")

    def request(self):
        w = self.worker()
        return dict(
            **self.target(),
            mode="steer" if w["status"] == "working" else "next",
            text="下一步检查边界条件",
            id="unique-request-id",
            expected_event_id=w["event_id"],
        )

    def handle(self):
        return self.cli["issue_handle"](
            self.db, "codex", dict(session=self.session, turn=self.turn, cwd=str(self.project))
        )["handle"]

    def test_private_reply_not_in_status_notion_markdown_or_user_input(self):
        self.event("Stop", "FULL OUTPUT")
        self.assertNotIn("FULL OUTPUT", str(list(self.db.iterdump())))
        self.assertNotIn("PRIVATE", str(list(self.db.iterdump())))
        doc = bridge.batch(self.db, self.device)
        self.assertNotIn("PRIVATE", json.dumps(doc))
        self.assertNotIn(self.session, json.dumps(doc))
        self.assertNotIn(self.turn, json.dumps(doc))
        self.assertNotIn(str(self.root), json.dumps(doc))
        self.hub.exchange(self.device, doc)
        self.hub.exchange(self.device, doc)
        self.assertNotIn("FULL OUTPUT", str(self.worker()))
        self.assertEqual(
            len(self.api("replies", self.viewer, **self.target(), limit=10)["items"]), 1
        )
        self.assertEqual(
            self.api("replies", self.viewer, **self.target())["items"][0]["text"], "FULL OUTPUT"
        )
        self.assertFalse(
            self.api("replies", project_key="other", stream_id=self.target()["stream_id"])["items"]
        )

    def test_project_switch_server_and_local(self):
        self.event("Stop", "before")
        self.sync()
        self.api("policy", project_key="project", enabled=False)
        self.assertFalse(self.worker()["replies_enabled"])
        self.assertFalse(self.api("replies", **self.target())["items"])
        self.sync()
        self.turn = "second"
        self.event("UserPromptSubmit")
        self.event("Stop", "hidden")
        self.assertNotIn("hidden", str(bridge.batch(self.db, self.device)))
        self.api("policy", project_key="project", enabled=True)
        self.sync()
        self.turn = "third"
        self.event("UserPromptSubmit")
        self.event("Stop", "readable")
        self.sync()
        self.assertEqual(self.api("replies", **self.target())["items"][0]["text"], "readable")
        bridge.setting(self.db, "project", "off")
        self.sync()
        self.assertFalse(self.worker()["replies_enabled"])
        self.assertFalse(self.api("replies", **self.target())["items"])
        bridge.setting(self.db, "project", "on")
        self.sync()
        self.assertTrue(self.worker()["replies_enabled"])
        self.assertFalse(self.api("replies", **self.target())["items"])

    def test_offline_cache_cannot_resurrect_after_toggle(self):
        self.event("Stop", "offline-only")
        queued = bridge.batch(self.db, self.device)
        self.api("policy", project_key="project", enabled=False)
        self.api("policy", project_key="project", enabled=True)
        self.hub.exchange(self.device, queued)
        self.assertFalse(self.api("replies", **self.target())["items"])

    def test_project_opt_out_isolated_and_no_retroactive_restore(self):
        bridge.setting(self.db, "other", "off")
        self.event("Stop", "available")
        self.sync()
        self.assertEqual(self.api("replies", **self.target())["items"][0]["text"], "available")
        bridge.setting(self.db, "project", "off")
        self.turn = "later"
        self.event("UserPromptSubmit")
        self.event("Stop", "not captured")
        self.assertNotIn("not captured", str(bridge.batch(self.db, self.device)))
        bridge.setting(self.db, "project", "on")
        self.sync()
        self.assertFalse(self.api("replies", **self.target())["items"])

    def test_unavailable_excessive_and_secret(self):
        for n, text in enumerate(
            [
                None,
                "  ",
                "a" * (channel.MAX_REPLY + 1),
                "token=demovalue",
                "Bearer " + "abc" * 10,
                "a\x00b",
            ]
        ):
            self.turn = str(n)
            self.event("UserPromptSubmit")
            self.event("Stop", text)
            self.sync()
            self.assertIsNone(self.worker()["latest_reply_id"])

    def test_duplicate_and_order_and_retention(self):
        self.event("Stop", "first")
        older = bridge.batch(self.db, self.device)
        self.turn = "second"
        self.event("UserPromptSubmit")
        self.event("Stop", "second")
        self.sync()
        self.hub.exchange(self.device, older)
        rows = self.api("replies", **self.target(), limit=2)["items"]
        self.assertEqual([r["text"] for r in rows], ["second", "first"])
        self.assertEqual(
            self.api("replies", **self.target(), before_seq=rows[0]["seq"])["items"], rows[1:]
        )
        with patch("time.time", return_value=time.time() + channel.KEEP + 5):
            self.assertEqual(self.api("replies", **self.target())["items"], [])

    def test_roles_and_device_binding(self):
        req = self.request()
        with self.assertRaises(channel.Fault):
            self.api("send", self.viewer, **req)
        with self.assertRaises(channel.Fault):
            self.api("workers", ("device", self.device))
        with patch.dict(os.environ, CW_READ_PROJECTS="different"):
            self.assertFalse(self.api("workers", self.viewer)["items"])
            with self.assertRaises(channel.Fault):
                self.api("replies", self.viewer, **self.target())
        self.event("Stop", "test")
        doc = bridge.batch(self.db, self.device)
        with self.assertRaises(channel.Fault):
            self.hub.exchange("other", doc)
        with self.assertRaises(channel.Fault):
            self.hub.exchange("other", dict(doc, device="other"))
        with patch.dict(os.environ, CW_READ_TOKEN="x" * 40, CW_CONTROL_TOKEN="x" * 40):
            with self.assertRaises(channel.Fault):
                channel.authorize("Bearer " + "x" * 40)

    def test_stale_before_local_take(self):
        req = self.request()
        self.api("send", **req)
        self.sync()
        self.turn = "new"
        self.event("UserPromptSubmit")
        with self.tx(self.db):
            self.assertIsNone(bridge.claim(self.db, req["stream_id"]))
        self.sync()
        self.assertEqual(self.api("receipts", **self.target())["items"][0]["state"], "stale")
        with self.assertRaises(channel.Fault):
            self.api("send", **dict(req, id="other-request-number"))

    def test_adapter_ack_and_idempotency(self):
        self.event("Stop", "hi")
        self.sync()
        req = self.request()
        self.assertEqual(self.api("send", **req)["state"], "queued")
        self.assertEqual(self.api("send", **req)["state"], "queued")
        with self.assertRaises(channel.Fault):
            self.api("send", **dict(req, text="different"))
        with self.assertRaises(channel.Fault):
            self.api("send", **dict(req, id="other-request-number"))
        self.sync()
        self.sync()
        self.assertEqual(self.api("receipts", **self.target())["items"][0]["state"], "delivered")
        handle = self.handle()
        with self.tx(self.db):
            with self.assertRaises(channel.Fault):
                bridge.adapter(self.db, dict(op="take", handle="wrong"))
            op = dict(op="take", handle=handle)
            self.assertEqual(bridge.adapter(self.db, op)["command"]["text"], req["text"])
            self.assertIsNone(bridge.adapter(self.db, op)["command"])
            bridge.adapter(self.db, dict(op="ack", handle=handle, id=req["id"], state="accepted"))
        self.sync()
        self.assertEqual(self.api("send", **req)["state"], "accepted")
        self.assertNotIn(req["text"], str(self.api("receipts", **self.target())))

    def test_receipt_for_other_event_is_not_acceptance(self):
        doc = self.request()
        self.api("send", **doc)
        data = bridge.batch(self.db, self.device)
        data["receipts"] = [dict(id=doc["id"], state="accepted", expected="wrong:7")]
        self.hub.exchange(self.device, data)
        self.assertEqual(self.api("receipts", **self.target())["items"][0]["state"], "rejected")

    def test_expire(self):
        self.api("send", **self.request())
        with patch("time.time", return_value=time.time() + 605):
            self.assertEqual(self.api("receipts", **self.target())["items"][0]["state"], "expired")
        self.assertEqual(self.sync()["received"], 0)

    def test_reply_provider_adapters(self):
        for source in ("agent", "claude"):
            self.event("UserPromptSubmit", source=source)
            self.event("Stop", "claude", source, final_text="agent")
            self.sync()
            e = next(e for e in self.api("workers")["items"] if e["source"] == source)
            self.assertEqual(
                self.api("replies", stream_id=e["stream_id"], project_key="project")["items"][0][
                    "text"
                ],
                source,
            )

    def codex(self, active, stale=False, lose=False):
        if not active:
            self.event("Stop", "answer")
            self.sync()
        self.api("send", **self.request())
        self.sync()
        sent = []

        @contextlib.contextmanager
        def rpc(control):
            def send(method, params, idx):
                if method == "thread/loaded/list":
                    return {"data": ["wrong", self.session]}
                if method == "thread/turns/list":
                    return {
                        "data": [
                            dict(
                                id="old"
                                if stale
                                else ("new" if sent and not active else self.turn),
                                itemsView="notLoaded",
                                status="inProgress" if active else "completed",
                            )
                        ]
                    }
                sent.append((method, params))
                if lose:
                    raise TimeoutError()
                return {"turnId": self.turn} if active else {"turn": {"id": "new"}}

            yield send

        for _ in range(2):
            control.process(self.db, self.tx, rpc, self.cli["read_turns"], self.cli["sha"])
            self.sync()
        self.assertEqual(len(sent), 0 if stale else 1)
        if sent:
            self.assertEqual(sent[0][0], "turn/steer" if active else "turn/start")
            self.assertEqual(sent[0][1]["threadId"], self.session)
            if active:
                self.assertEqual(sent[0][1]["expectedTurnId"], self.turn)
        self.assertEqual(
            self.api("receipts", **self.target())["items"][0]["state"],
            "stale" if stale else "uncertain" if lose else "accepted",
        )

    def test_codex_next(self):
        self.codex(False)

    def test_codex_steer(self):
        self.codex(True)

    def test_codex_stale(self):
        self.codex(False, stale=True)

    def test_codex_ambiguous(self):
        self.codex(True, lose=True)
