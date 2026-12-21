"""Execution evidence, separate from CW/1 business events, replies and command IDs."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

# An observation is for one version of one execution. Never renew by re-reading a row.
KINDS = ("sample", "running", "sleeping", "resumed", "cancelled")
OLD_QUIET = "本轮仍在进行，暂未收到新的执行进度。"
SLEEP_TOOLS = ("clock.sleep", "clock__sleep", "mcp__clock__sleep")
BATCH = 48


def seconds(name, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(os.getenv(name) or default)))
    except ValueError:
        return default


def interval():
    return seconds("CW_OBSERVE_SECONDS", 60, 30, 300)


def grace():
    return seconds("CW_WAKE_GRACE_SECONDS", 300, 0, 3600)


def instant(at):
    return datetime.fromtimestamp(at, timezone.utc)


def iso(at):
    return (
        datetime.fromtimestamp(at, timezone.utc).isoformat(timespec="milliseconds") if at else None
    )


def valid_time(t):
    return type(t) in (float, int) and 0 < t < 253402300799


def legacy_wait(event):
    return (
        event.get("event") == "wait"
        and event.get("summary_kind") == "rule"
        and event.get("summary") == OLD_QUIET
    )


def observable(event):
    return (event.get("status") == "working" or legacy_wait(event)) and bool(event.get("turn_id"))


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS observations(
        stream TEXT PRIMARY KEY, device TEXT NOT NULL, project TEXT NOT NULL, anchor TEXT NOT NULL,
        turn TEXT NOT NULL, revision INTEGER NOT NULL, kind TEXT NOT NULL, observed REAL NOT NULL,
        wake REAL, period INTEGER NOT NULL)""")


def attach(db):
    db.execute("""CREATE TABLE IF NOT EXISTS link.observations(
        stream TEXT PRIMARY KEY, anchor TEXT NOT NULL, revision INTEGER NOT NULL,
        kind TEXT NOT NULL, observed REAL NOT NULL, wake REAL, tool TEXT, dirty INTEGER NOT NULL)""")


def local(db, event):
    return db.execute(
        "SELECT * FROM link.observations WHERE stream=? AND anchor=?",
        (event["stream_id"], event["event_id"]),
    ).fetchone()


def record(db, event, kind, now, wake=None, tool=None):
    """Under the collector write lock. No raw native/session IDs leave this machine."""
    if not observable(event) or kind not in KINDS or not valid_time(now):
        return False
    if kind == "sleeping":
        if not valid_time(wake) or not now < wake <= now + 365 * 86400:
            return False
    elif wake is not None:
        return False
    prev = local(db, event)
    if prev:
        if now < prev["observed"]:
            return False
        # A sleeping turn can still be listed as inProgress. Only a real wake can end the plan.
        if prev["kind"] == "sleeping" and kind in ("running", "sample"):
            return False
        if (
            kind in ("running", "sample")
            and (kind == "sample" or prev["kind"] != "sample")
            and now - prev["observed"] < interval() * 0.75
        ):
            return False
        if kind == "sleeping" and tool and prev["tool"] == tool:
            return False
    if kind in ("resumed", "cancelled") and (not prev or prev["kind"] != "sleeping"):
        return False
    db.execute(
        """INSERT INTO link.observations VALUES(?,?,1,?,?,?,?,1)
      ON CONFLICT(stream) DO UPDATE SET anchor=excluded.anchor,revision=revision+1,
      kind=excluded.kind,observed=excluded.observed,wake=excluded.wake,tool=excluded.tool,dirty=1""",
        (event["stream_id"], event["event_id"], kind, now, wake, tool),
    )
    return True


def packet(db, frames):
    # An older pending frame may precede this anchor. Wait until its own frame is sent.
    included = {f["event"]["event_id"] for f in frames}
    rows = db.execute(
        """SELECT o.*,d.last_ev,p.eid AS pending FROM link.observations o
      JOIN desks d ON d.stream=o.stream
      LEFT JOIN link.outgoing p ON p.eid=o.anchor
      WHERE o.dirty=1 ORDER BY o.observed LIMIT ?""",
        (BATCH,),
    ).fetchall()
    out = []
    for r in rows:
        e = json.loads(r["last_ev"])
        if e["event_id"] != r["anchor"]:
            db.execute(
                "DELETE FROM link.observations WHERE stream=? AND anchor=?",
                (r["stream"], r["anchor"]),
            )
            continue
        if r["pending"] and r["pending"] not in included:
            continue
        out.append(
            dict(
                stream_id=r["stream"],
                project_key=e["project_key"],
                turn_id=e["turn_id"],
                event_id=r["anchor"],
                revision=r["revision"],
                kind=r["kind"],
                observed_at=r["observed"],
                wake_at=r["wake"],
                interval=interval(),
            )
        )
    return out


def receive(db, device, items, now):
    """Only accept the authenticated worker's current anchor. Drop delayed old observations."""
    from cw.channel import check, key

    check(isinstance(items, list) and len(items) <= BATCH)
    for item in items:
        check(
            isinstance(item, dict)
            and set(item)
            == {
                "stream_id",
                "project_key",
                "turn_id",
                "event_id",
                "revision",
                "kind",
                "observed_at",
                "wake_at",
                "interval",
            }
        )
        sid = key(item["stream_id"])
        check(sid.split(".")[1:2] == [device], "wrong_device", 403)
        row = db.execute(
            "SELECT * FROM workers WHERE stream=? AND device=?", (sid, device)
        ).fetchone()
        if not row:
            continue
        e = json.loads(row["event"])
        if not observable(e) or any(
            e[k] != item[k] for k in ("project_key", "turn_id", "event_id")
        ):
            continue
        kind, t, wake, revision, period = (
            item[k] for k in ("kind", "observed_at", "wake_at", "revision", "interval")
        )
        check(kind in KINDS and type(revision) is int and 0 < revision < 2**63 and valid_time(t))
        check(type(period) is int and 30 <= period <= 300)
        check(
            (kind == "sleeping" and valid_time(wake) and t < wake <= t + 365 * 86400)
            or (kind != "sleeping" and wake is None)
        )
        if (
            t > now + 5
            or t + 1 < datetime.fromisoformat(e["at"].replace("Z", "+00:00")).timestamp()
        ):
            continue
        db.execute(
            """INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(stream) DO UPDATE SET project=excluded.project,anchor=excluded.anchor,
            turn=excluded.turn,revision=excluded.revision,kind=excluded.kind,observed=excluded.observed,
            wake=excluded.wake,period=excluded.period
            WHERE observations.device=excluded.device AND (observations.anchor!=excluded.anchor OR
              (excluded.revision>observations.revision AND excluded.observed>=observations.observed
              AND NOT (observations.kind='sleeping' AND excluded.kind IN ('running','sample'))))""",
            (
                sid,
                device,
                e["project_key"],
                e["event_id"],
                e["turn_id"],
                revision,
                kind,
                t,
                wake,
                period,
            ),
        )


def index(db):
    return {
        r["stream"]: dict(r)
        for r in db.execute("""
        SELECT w.stream, d.seen, o.anchor,o.turn,o.project,o.observed,o.kind,o.wake,o.period
        FROM workers w JOIN devices d ON d.device=w.device
        LEFT JOIN observations o ON o.stream=w.stream AND o.device=w.device
        AND o.project=w.project AND o.anchor=w.stream||':'||w.seq""")
    }


def project(event, now, evidence=None):
    """Single projection used by the office, project index and authenticated message list."""
    from cw.store import (
        compute_effective_state,
        parse_iso_datetime,
        STANDBY_AGE_SECONDS,
        OFFLINE_AGE_SECONDS,
    )

    signal = (evidence or {}).get(event["stream_id"], {})
    quiet = legacy_wait(event)
    base = compute_effective_state(
        "working" if quiet else event["status"],
        "activity" if quiet else event["event"],
        event["at"],
        now,
    )
    good = (
        observable(event)
        and signal.get("anchor") == event["event_id"]
        and (
            signal.get("turn") == event.get("turn_id")
            and signal.get("project") == event["project_key"]
        )
    )
    state = signal.get("kind") if good else None
    observed = signal.get("observed") if good else None
    wake = signal.get("wake") if good else None
    progress = event.get("progress_at") if event["event"] == "pulse" or quiet else event["at"]
    fields = dict(
        last_progress_at=progress,
        last_observed_at=iso(observed),
        wake_at=iso(wake),
        sleep_since=iso(observed) if wake else None,
        device_seen_at=iso(signal.get("seen")),
    )
    base.update(fields)

    def set_state(status, light, reason, label):
        base.update(
            effective_status=status,
            light=light,
            reason=reason,
            reason_label=label,
            explicit_wait=False,
        )

    if quiet:
        set_state("standby", "grey", "progress_unverified", "状态待核实")
    if state == "sleeping":
        delta = now.timestamp() - wake
        if delta < 0:
            set_state("standby", "blue", "scheduled_sleep", "计划休眠")
        elif delta < grace():
            set_state("standby", "blue", "wake_pending", "等待恢复信号")
        else:
            set_state("standby", "grey", "wake_unverified", "唤醒待核实")
    elif state == "cancelled":
        set_state("standby", "grey", "progress_unverified", "计划已取消，状态待核实")
    elif observed:
        at = parse_iso_datetime(progress)
        elapsed = now.timestamp() - observed
        if state == "sample" and elapsed >= STANDBY_AGE_SECONDS:
            if elapsed >= OFFLINE_AGE_SECONDS:
                set_state("standby", "grey", "progress_unverified", "状态待核实")
            else:
                set_state("standby", "blue", "idle_10m", "暂无进度上报")
        elif state != "sample" and elapsed >= signal["period"] * 3:
            set_state("standby", "grey", "progress_unverified", "状态待核实")
        elif not at or (now - at).total_seconds() >= STANDBY_AGE_SECONDS:
            set_state("working", "red", "confirmed_running", "持续运行")
        else:
            set_state("working", "red", "observed_running", "工作中")
    return base


def public(eff):
    return {
        k: eff.get(k)
        for k in (
            "last_progress_at",
            "last_observed_at",
            "wake_at",
            "sleep_since",
            "device_seen_at",
        )
    }
