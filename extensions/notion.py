"""Optional incremental Notion → local mirror. No deletes, commands or schema edits."""

from __future__ import annotations

import argparse
import runpy
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from cw.engine import Local
from cw.settings import ROOT
from cw.store import CW_HISTORY_PROPERTIES, CW_STATE_PROPERTIES


def fetch_window(api, ds, field, start, end):
    props = CW_STATE_PROPERTIES if field == "last_edited_time" else CW_HISTORY_PROPERTIES
    query = urlencode([("filter_properties", k) for k in props])
    url = f"data_sources/{ds}/query?{query}"
    body = {
        "page_size": 100,
        "result_type": "page",
        "sorts": [{"timestamp": field, "direction": "ascending"}],
        "filter": {
            "and": [
                {"timestamp": field, field: {"on_or_after": start.isoformat()}},
                {"timestamp": field, field: {"before": end.isoformat()}},
            ]
        },
    }
    visited = set()
    while True:
        page = api.call("POST", url, body)
        if (page.get("request_status") or {}).get("type") == "incomplete":
            if end - start <= timedelta(seconds=1):
                raise ValueError("window_limit")
            middle = start + (end - start) / 2
            yield from fetch_window(api, ds, field, start, middle)
            yield from fetch_window(api, ds, field, middle, end)
            return
        yield from page["results"]
        if not page.get("has_more"):
            break
        cursor = page.get("next_cursor")
        if not cursor or cursor in visited:
            raise ValueError("invalid_cursor")
        visited.add(cursor)
        body["start_cursor"] = cursor


def sync(days):
    client = runpy.run_path(str(ROOT / "cyberctl"))
    if client["transport"]() != "notion":
        raise ValueError("CW_TRANSPORT must be notion")
    api = client["destination"]()
    api.check()
    mirror_sources(client, api, Local(), client["DS"], days, verbose=True)


def mirror_sources(client, api, mirror, sources, days, verbose=False):
    until = datetime.now(timezone.utc)
    for key, field in (("history", "created_time"), ("state", "last_edited_time")):
        ds = sources[key]
        cursor = "notion." + key + "." + ds
        prev = mirror.store.get_meta(cursor)
        after = (
            datetime.fromisoformat(prev) - timedelta(minutes=5)
            if prev
            else until - timedelta(days=days)
        )
        if after > until:
            raise ValueError("clock moved backwards")
        count = 0
        for page in fetch_window(api, ds, field, after, until):
            record = client["extract"](page, key)
            # REST number fields may be returned as floats.
            if isinstance(record["seq"], float) and record["seq"].is_integer():
                record["seq"] = int(record["seq"])
            result = mirror.ingest(key, record)
            if not result.get("accepted"):
                raise ValueError("event conflict")
            count += 1
        mirror.store.set_meta(cursor, until.isoformat())
        if verbose:
            print(key, count)
    mirror.daily()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument(
        "--days", type=int, default=7, help="Initial window when no cursor has been saved"
    )
    a = p.parse_args()
    try:
        sync(max(1, min(365, a.days)))
    except Exception as exc:
        raise SystemExit("Notion sync failed: " + str(getattr(exc, "code", type(exc).__name__)))
