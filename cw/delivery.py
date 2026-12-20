"""Optional JSON delivery. The dashboard is loopback-only by default."""

import json
import os
import urllib.error
import urllib.request
from urllib.parse import urlsplit


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HttpSink:
    def __init__(self, problem):
        self.problem = problem
        base = os.environ.get("CW_ENDPOINT", "http://127.0.0.1:8765").rstrip("/")
        u = urlsplit(base)
        if (
            not u.hostname
            or u.username
            or u.password
            or u.query
            or u.fragment
            or u.path
            or (
                u.scheme != "https"
                and not (u.scheme == "http" and u.hostname in {"localhost", "127.0.0.1", "::1"})
            )
        ):
            raise problem("invalid_endpoint")
        self.url = base + "/api/cyber-workspace/events"
        self.token = os.environ.get("CW_WRITE_TOKEN", "")
        if len(self.token) < 32:
            raise problem("missing_write_token")
        self.client = urllib.request.build_opener(NoRedirect)

    def send(self, dest, e, previous=None):
        req = urllib.request.Request(
            self.url,
            data=json.dumps({"origin": dest, "event": e}).encode(),
            headers={"Authorization": "Bearer " + self.token, "Content-Type": "application/json"},
        )
        try:
            with self.client.open(req, timeout=10) as resp:
                r = json.loads(resp.read(10000))
                if r.get("accepted") is True and r.get("event_id") == e["event_id"]:
                    return e["event_id"]
                raise self.problem("wrong_ack")
        except urllib.error.HTTPError as exc:
            delay = exc.headers.get("Retry-After", "")
            raise self.problem(
                "http_" + str(exc.code),
                int(delay)
                if delay.isdigit()
                else (20 if exc.code >= 500 or exc.code in (408, 429) else 0),
            )
        except (OSError, ValueError):
            raise self.problem("network", 15)
