"""Optional, fixed-destination, read-only Notion mirror for the owner console."""

from __future__ import annotations

import json
import os
import runpy
import threading
import time
from uuid import UUID

from cw.channel import check
from cw.settings import ROOT


class NotionLink:
    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()
        self.busy = False
        self.next_run = 0
        self.token = ""
        self.code = "off"
        self.last = None
        self.ids = json.loads(app.store.get_meta("console.notion.ids") or "{}")
        if self.ids:
            self.code = "ready" if os.getenv("CW_NOTION_TOKEN") else "needs_token"

    def status(self):
        with self.lock:
            return dict(
                sources=self.ids,
                managed=bool(os.getenv("CW_NOTION_TOKEN")),
                state=self.code,
                busy=self.busy,
                last=self.last,
            )

    def configure(self, doc):
        with self.lock:
            check(not self.busy, "busy", 409)
            if doc["action"] == "disconnect":
                self.app.store.set_meta("console.notion.ids", "{}")
                self.ids, self.token, self.code, self.last = {}, "", "off", None
            else:
                check(doc["action"] == "sync")
                ids = {k: str(UUID(doc[k])) for k in ("state", "history")}
                check(ids["state"] != ids["history"], "distinct_sources")
                # Never reuse a previously entered secret for a different pair.
                token = doc.get("token") or (self.token if self.ids == ids else "")
                check(
                    isinstance(token, str)
                    and token.isascii()
                    and not any(c.isspace() for c in token)
                )
                check(bool(os.getenv("CW_NOTION_TOKEN") or token), "missing_token")
                self.app.store.set_meta("console.notion.ids", json.dumps(ids))
                self.ids, self.token, self.code, self.next_run, self.last = (
                    ids,
                    token,
                    "ready",
                    0,
                    None,
                )
                self.tick()
            return self.status()

    def tick(self):
        with self.lock:
            token = os.getenv("CW_NOTION_TOKEN") or self.token
            if not token or self.busy or not self.ids or self.next_run > time.monotonic():
                return
            self.busy = True
            threading.Thread(target=self._run, args=(token, self.ids.copy()), daemon=True).start()

    def _run(self, token, ids):
        from extensions.notion import mirror_sources

        result = "ok"
        try:
            client = runpy.run_path(str(ROOT / "cyberctl"))
            api = client["Notion"](token)
            api.check(ids)
            mirror_sources(client, api, self.app, ids, 7)
        except Exception as exc:
            err = str(getattr(exc, "code", ""))
            result = (
                "credentials"
                if err in ("http_401", "http_403", "http_404")
                else (
                    "schema"
                    if err.startswith(("history_", "state_", "remote_schema"))
                    else "failed"
                )
            )
        finally:
            with self.lock:
                self.busy = False
                self.code = result
                if result == "ok":
                    self.last = int(time.time())
                self.next_run = time.monotonic() + (120 if result == "ok" else 300)
