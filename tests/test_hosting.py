import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cw import channel, console
from extensions import supervisor


class Hosted(unittest.TestCase):
    def test_requires_key(self):
        with patch.dict(os.environ, {}, clear=True):
            for val in ["", "short", "a b" * 40]:
                os.environ["CW_ADMIN_TOKEN"] = val
                with self.assertRaises(channel.Fault):
                    console.Sessions("0.0.0.0")

    def test_no_replay_after_logout_or_expiry(self):
        token = secrets.token_urlsafe(32)
        with patch.dict(os.environ, CW_ADMIN_TOKEN=token):
            sessions = console.Sessions("0.0.0.0")
            cookie = sessions.cookie(sessions.authenticate(token, "localhost"), False)
            self.assertIn("; Secure", cookie)
            self.assertTrue(sessions.is_owner(cookie))
            with patch("time.monotonic", return_value=time.monotonic() + sessions.lifetime + 1):
                self.assertFalse(sessions.is_owner(cookie))
            self.assertTrue(sessions.is_owner(cookie, logout=True))
            self.assertFalse(sessions.is_owner(cookie))

    def test_keys_are_distinct_and_persistent(self):
        with (
            tempfile.TemporaryDirectory() as d,
            patch.dict(os.environ, CW_ADMIN_TOKEN=secrets.token_urlsafe(32)),
        ):
            path = Path(d) / "test.db"
            hub = channel.Hub(path)
            doc = {"kind": "device", "subject": "sample"}
            tok = console.change(hub, "issue", doc)["token"]
            self.assertNotIn(tok.encode(), path.read_bytes())
            self.assertEqual(
                channel.authorize("Bearer " + tok, channel.Hub(path)), ("device", "sample")
            )
            with self.assertRaises(channel.Fault):
                console.change(hub, "issue", doc)
            console.change(hub, "revoke", doc)
            with self.assertRaises(channel.Fault):
                channel.authorize("Bearer " + tok, hub)

    def test_no_model_when_idle(self):
        with patch.object(supervisor, "post", return_value={"request": None}) as http:
            self.assertFalse(supervisor.process("hub", "key", "model", "other", "name"))
            self.assertEqual(http.call_count, 1)

    def test_only_selected_content_goes_to_model(self):
        msg = dict(
            project_key="demo",
            question="Advice?",
            summaries=[{"summary": "Hi"}],
            claim="PRIVATE_CLAIM",
            id="private-id",
            expires=time.time() + 60,
        )
        results = [{"request": msg}, {"choices": [{"message": {"content": "Proceed."}}]}, {}]
        with patch.object(supervisor, "post", side_effect=results) as http:
            self.assertTrue(supervisor.process("hub", "key", "model", "other", "name"))
            self.assertEqual(http.call_count, 3)
            self.assertNotIn("PRIVATE_CLAIM", str(http.call_args_list[1]))
            self.assertNotIn("private-id", str(http.call_args_list[1]))
            self.assertEqual(http.call_args_list[1].args[:2], ("model", "other"))
            self.assertEqual(http.call_args_list[2].args[2]["text"], "Proceed.")

    def test_connector_requires_secure_origins(self):
        for url in [
            "http://provider.example/chat/completions",
            "https://example/path",
            "https://user@site.example/v1/chat/completions",
            "file:///chat/completions",
        ]:
            with self.assertRaises(ValueError):
                supervisor.endpoint(url)
        self.assertEqual(
            supervisor.endpoint("http://127.0.0.1:8055/v1/chat/completions"),
            "http://127.0.0.1:8055/v1/chat/completions",
        )
