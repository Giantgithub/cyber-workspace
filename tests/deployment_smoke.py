"""Verify a disposable Compose instance on loopback before and after container recreation."""

import http.client
import json
import os
import sys

BASE = "/api/cyber-workspace"


class Browser:
    def __init__(self, port):
        self.port = port
        self.cookie = ""
        self.origin = f"http://127.0.0.1:{port}"

    def call(self, path, data=None, expected=200, *, token=None, origin=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {}
            body = None
            if token is not None:
                headers["Authorization"] = "Bearer " + token
            else:
                if self.cookie:
                    headers["Cookie"] = self.cookie
                if data is not None:
                    headers.update({"Origin": origin or self.origin, "X-CW-Console": "1"})
            if data is not None:
                body = json.dumps(data)
                headers["Content-Type"] = "application/json"
            conn.request("POST" if body else "GET", path, body, headers)
            r = conn.getresponse()
            raw = r.read()
            assert r.status == expected, (path, r.status, expected)
            cookie = r.getheader("Set-Cookie")
            if cookie:
                assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
                self.cookie = cookie.split(";")[0]
            if raw and "application/json" in r.getheader("Content-Type", ""):
                return json.loads(raw)
            return raw
        finally:
            conn.close()


def verify(stage, port=8765):
    assert stage in ("create", "verify")
    b = Browser(port)
    assert b.call("/healthz")["ready"]
    b.call("/", expected=303)
    b.call(BASE + "/projects", expected=401)
    b.call(BASE + "/settings/login", {"token": "invalid"}, 401)
    b.call(BASE + "/settings/login", {"token": os.environ["CW_ADMIN_TOKEN"]})
    for path in ["/", "/settings.html", "/channel.html", "/settings.js", "/supervisor-guide.html"]:
        assert b.call(path)
    assert b.call(BASE + "?mode=demo")["stats"]["resident_total"] == 5
    subject = {"kind": "device", "subject": "ci_fixture_1"}
    if stage == "create":
        issued = b.call(BASE + "/settings/issue", subject)
        assert len(issued["token"]) >= 32
    settings = b.call(BASE + "/settings")
    assert any(x["subject"] == subject["subject"] for x in settings["items"])
    if stage == "verify":
        b.call(BASE + "/settings/revoke", subject)
    old = b.cookie
    b.call(BASE + "/settings/logout", {})
    b.cookie = old
    b.call(BASE, expected=401)
    print("PASS: deployment", stage, "authentication, assets, settings and session expiry")


if __name__ == "__main__":
    verify(sys.argv[1])
