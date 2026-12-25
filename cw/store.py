"""Independent CW/1 storage, protocol validator, state machine, and statistics engine.

Strictly isolated in its own SQLite database (``workspaces.sqlite3``) so
other applications keep their existing databases.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from . import presence
from .daily import (
    CW_DAILY_PROPERTIES,
    DAILY_RULE_VERSION,
    _clean_phrase,
    _is_generic_phrase,
    compute_daily_record,
    make_daily_key,
    work_date_from_iso,
)
from .migrate import (
    DEFAULT_TEAM_RESIDENTS,
    apply_cw_migrations,
)
from .settings import LOCAL_TZ as BUSINESS_TZ
from .settings import TZ_NAME

CW_SCHEMA_VERSION = "cw/1.0"
CW_SUPPLEMENT_VERSION = "2.4"
CW_PROTOCOL_VERSION = 1
RETENTION_DAYS = 0  # This distribution does not purge live data automatically.
HISTORY_RETENTION_DAYS = 7
ARCHIVE_RETENTION_POLICY = "local"
FUTURE_SKEW_SECONDS = 120
STANDBY_AGE_SECONDS = 10 * 60
OFFLINE_AGE_SECONDS = 30 * 60
DATA_DELAY_SECONDS = 90
SINGLE_SIDE_GAP_SECONDS = 5 * 60
PROJECT_DICT_VERSION = "1"

VALID_SOURCES = ("codex", "antigravity", "claude", "agent", "team", "work", "runner")
VALID_EVENTS = (
    "start",
    "activity",
    "pulse",
    "wait",
    "turn_end",
    "interrupt",
    "checkout",
    "task_result",
)
VALID_STATUSES = ("working", "standby", "offline")
VALID_SUMMARY_KINDS = ("explicit", "rule", "fallback")
VALID_RESULTS = ("completed", "failed", "cancelled")

EVENT_EXPECTED_STATUS: dict[str, str] = {
    "start": "working",
    "activity": "working",
    "pulse": "working",
    "wait": "standby",
    "turn_end": "standby",
    "interrupt": "offline",
    "checkout": "offline",
    "task_result": "offline",
}

ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,96}$")
EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,96}:[1-9][0-9]*$")

# Conservative secret/credential leak detectors so raw tokens never enter logs or UI.
SECRET_PATTERNS = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bntn_[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bsecret_[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(
        r"(?i)\b(?:bearer|api[_-]?key|access[_-]?token|password|passwd|secret)\s*[:=]\s*\S{6,}"
    ),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
)

CW_STATE_PROPERTIES: dict[str, str] = {
    "v": "number",
    "stream_id": "title",
    "seq": "number",
    "event_id": "rich_text",
    "source": "select",
    "actor": "rich_text",
    "project_key": "rich_text",
    "event": "select",
    "status": "select",
    "at": "date",
    "summary": "rich_text",
    "summary_kind": "select",
    "turn_id": "rich_text",
    "task_id": "rich_text",
    "result": "select",
    "parent_stream": "rich_text",
}

CW_HISTORY_PROPERTIES: dict[str, str] = {
    **CW_STATE_PROPERTIES,
    "stream_id": "rich_text",
    "event_id": "title",
}

DEFAULT_PROJECTS = (
    {"project_key": "unassigned", "display_name": "未归类", "color": "#77869a"},
    {"project_key": "temporary", "display_name": "临时工位", "color": "#64748b"},
)

FALLBACK_PALETTE = (
    "#2979C5",
    "#0E9AA7",
    "#2A9D8F",
    "#7C5CFF",
    "#D98A2B",
    "#C85A7C",
    "#4B7BEC",
    "#3B9A6F",
)

# Register a roster at runtime. Empty installations have no fictional team members.
INDEPENDENT_ROSTER = ()

GROUP_META: tuple[dict[str, str], ...] = (
    {"group": "codex", "label": "Codex 组"},
    {"group": "antigravity", "label": "反重力组"},
    {"group": "claude", "label": "Claude Code"},
    {"group": "residents", "label": "常驻团队"},
    {"group": "independent", "label": "扩展工位"},
)

GROUP_LABELS = {item["group"]: item["label"] for item in GROUP_META}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def parse_iso_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def to_business_iso(value: datetime) -> str:
    return value.astimezone(BUSINESS_TZ).isoformat(timespec="seconds")


def deterministic_project_color(project_key: str) -> str:
    if not project_key or project_key == "unassigned":
        return "#7E8B97"
    digest = hashlib.sha256(project_key.encode("utf-8")).digest()
    return FALLBACK_PALETTE[digest[0] % len(FALLBACK_PALETTE)]


def _normalize_optional_text(value: Any, max_len: int = 96) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    return text[:max_len]


def _contains_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in SECRET_PATTERNS)


def validate_cw_record(
    raw: dict[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[dict[str, Any] | None, str | None, bool]:
    """Validate and normalize a CW/1 record.

    Returns ``(normalized, error_code, sanitized_secret)``.
    """
    server_now = now or utc_now()
    if not isinstance(raw, dict):
        return None, "invalid_payload_type", False

    # Version check
    v = raw.get("v")
    if isinstance(v, bool) or v is None:
        return None, "invalid_version", False
    try:
        v_int = int(v)
        if float(v) != float(v_int) or v_int != CW_PROTOCOL_VERSION:
            return None, "unsupported_version", False
    except (TypeError, ValueError):
        return None, "invalid_version", False

    # stream_id
    stream_id = _normalize_optional_text(raw.get("stream_id"), 96)
    if not stream_id or not ID_PATTERN.fullmatch(stream_id):
        return None, "invalid_stream_id", False

    # seq
    seq_raw = raw.get("seq")
    if isinstance(seq_raw, bool) or seq_raw is None:
        return None, "invalid_seq", False
    try:
        seq = int(seq_raw)
        if float(seq_raw) != float(seq) or seq < 1:
            return None, "invalid_seq", False
    except (TypeError, ValueError):
        return None, "invalid_seq", False

    # event_id must strictly equal stream_id:seq
    event_id = _normalize_optional_text(raw.get("event_id"), 128)
    expected_event_id = f"{stream_id}:{seq}"
    if not event_id or not EVENT_ID_PATTERN.fullmatch(event_id) or event_id != expected_event_id:
        return None, "invalid_event_id", False

    source = (_normalize_optional_text(raw.get("source"), 32) or "").lower()
    if source not in VALID_SOURCES:
        # Opt-in migration of custom CW/1 sources. Never map an empty or built-in type.
        aliases = {x.strip().lower() for x in os.getenv("CW_AGENT_ALIASES", "").split(",")}
        if not source or source not in aliases or not ID_PATTERN.fullmatch(source):
            return None, "invalid_source", False
        source = "agent"

    actor_raw = raw.get("actor")
    actor = re.sub(r"[\r\n\t]+", " ", str(actor_raw or "")).strip()
    if not actor or len(actor) > 32:
        return None, "invalid_actor", False

    project_key = _normalize_optional_text(raw.get("project_key"), 96) or "unassigned"
    if not ID_PATTERN.fullmatch(project_key):
        project_key = "unassigned"

    event = (_normalize_optional_text(raw.get("event"), 32) or "").lower()
    if event not in VALID_EVENTS:
        return None, "invalid_event", False

    status = (_normalize_optional_text(raw.get("status"), 32) or "").lower()
    if status not in VALID_STATUSES:
        return None, "invalid_status", False

    if EVENT_EXPECTED_STATUS[event] != status:
        return None, "event_status_mismatch", False

    at_dt = parse_iso_datetime(raw.get("at"))
    if at_dt is None:
        return None, "invalid_at", False

    # Reject timestamps more than 120s in the future relative to server_now
    if (at_dt - server_now).total_seconds() > FUTURE_SKEW_SECONDS:
        return None, "future_timestamp", False

    summary_raw = re.sub(r"[\r\n]+", " ", str(raw.get("summary") or "")).strip()
    if not summary_raw:
        return None, "empty_summary", False

    summary_kind = (_normalize_optional_text(raw.get("summary_kind"), 32) or "").lower()
    if summary_kind not in VALID_SUMMARY_KINDS:
        return None, "invalid_summary_kind", False

    sanitized_secret = False
    if _contains_secret(summary_raw):
        summary = "状态说明已脱敏（检测到敏感片段）"
        summary_kind = "fallback"
        sanitized_secret = True
    else:
        summary = summary_raw[:80]

    turn_id = _normalize_optional_text(raw.get("turn_id"), 96)
    if turn_id is not None and not ID_PATTERN.fullmatch(turn_id):
        return None, "invalid_turn_id", False

    task_id = _normalize_optional_text(raw.get("task_id"), 96)
    if task_id is not None and not ID_PATTERN.fullmatch(task_id):
        return None, "invalid_task_id", False

    result = _normalize_optional_text(raw.get("result"), 32)
    if result is not None:
        result = result.lower()

    if event == "task_result":
        if not task_id or result not in VALID_RESULTS:
            return None, "invalid_task_result_fields", False
    else:
        if result is not None:
            return None, "unexpected_result_field", False

    parent_stream = _normalize_optional_text(raw.get("parent_stream"), 96)
    if source == "runner":
        if not parent_stream or not ID_PATTERN.fullmatch(parent_stream):
            return None, "runner_missing_parent_stream", False
    else:
        if parent_stream is not None:
            return None, "unexpected_parent_stream", False

    normalized = {
        "v": v_int,
        "stream_id": stream_id,
        "seq": seq,
        "event_id": event_id,
        "source": source,
        "actor": actor,
        "project_key": project_key,
        "event": event,
        "status": status,
        "at": to_business_iso(at_dt),
        "summary": summary,
        "summary_kind": summary_kind,
        "turn_id": turn_id,
        "task_id": task_id,
        "result": result,
        "parent_stream": parent_stream,
    }
    return normalized, None, sanitized_secret


def canonical_payload_hash(record: dict[str, Any]) -> str:
    keys = (
        "v",
        "stream_id",
        "seq",
        "event_id",
        "source",
        "actor",
        "project_key",
        "event",
        "status",
        "at",
        "summary",
        "summary_kind",
        "turn_id",
        "task_id",
        "result",
        "parent_stream",
    )
    canonical = {k: record.get(k) for k in keys}
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def compute_effective_state(
    status: str,
    event: str,
    at_iso: str,
    now: datetime,
) -> dict[str, Any]:
    """Single canonical three-color light state machine (CW/1 Section '三色灯的唯一算法')."""
    at_dt = parse_iso_datetime(at_iso)
    if at_dt is None:
        return {
            "effective_status": "offline",
            "light": "grey",
            "reason": "invalid_time",
            "reason_label": "时间无效",
            "age_seconds": None,
            "explicit_wait": False,
        }

    raw_age = (now.astimezone(timezone.utc) - at_dt.astimezone(timezone.utc)).total_seconds()
    age_seconds = max(0, int(raw_age))

    # Rule 1: explicit offline
    if status == "offline":
        reason_map = {
            "checkout": "已签退",
            "interrupt": "本轮中断",
            "task_result": "提交结论并签退",
        }
        return {
            "effective_status": "offline",
            "light": "grey",
            "reason": event,
            "reason_label": reason_map.get(event, "已离座"),
            "age_seconds": age_seconds,
            "explicit_wait": False,
        }

    # Silence cannot resolve an approval or prove a process has stopped.
    if age_seconds >= OFFLINE_AGE_SECONDS and event!="wait":
        return {
            "effective_status": "offline" if event=="turn_end" else "standby",
            "light": "grey",
            "reason": "turn_end" if event=="turn_end" else "progress_unverified",
            "reason_label": "本轮结束" if event=="turn_end" else "状态待核实",
            "age_seconds": age_seconds,
            "explicit_wait": False,
        }

    # Rule 3: explicit standby OR age >= 10 minutes -> blue
    if status == "standby":
        reason_label = "等你确认" if event == "wait" else "本轮结束 · 待命"
        return {
            "effective_status": "standby",
            "light": "blue",
            "reason": event,
            "reason_label": reason_label,
            "age_seconds": age_seconds,
            "explicit_wait": event == "wait",
        }
    if age_seconds >= STANDBY_AGE_SECONDS:
        return {
            "effective_status": "standby",
            "light": "blue",
            "reason": "idle_10m",
            "reason_label": "最近 10 分钟无进度上报",
            "age_seconds": age_seconds,
            "explicit_wait": False,
        }

    # Rule 4: remaining working -> red
    return {
        "effective_status": "working",
        "light": "red",
        "reason": event,
        "reason_label": "工作中",
        "age_seconds": age_seconds,
        "explicit_wait": False,
    }


def source_to_group(source: str) -> str:
    if source == "codex":
        return "codex"
    if source in ("antigravity","claude"):
        return source
    if source == "team":
        return "residents"
    return "independent"


def source_to_queue(source: str) -> str:
    if source == "codex":
        return "codex"
    if source in ("antigravity","claude"):
        return source
    return "agent"


def _clean_action_verb(text: str | None) -> str:
    """Strip progressive/completed prefixes so '上次完成/上次处理/上次上报' reads naturally."""
    cleaned = _clean_phrase(str(text or ""))
    if not cleaned or _is_generic_phrase(cleaned):
        return ""
    stripped = re.sub(r"^(?:当前正在|正在|已完成|已经完成|已|完成)\s*", "", cleaned).strip()
    if stripped and not _is_generic_phrase(stripped):
        return stripped
    return cleaned


def _next_unused_team_position(used_positions: set[str]) -> str:
    if "head" not in used_positions:
        return "head"
    idx = 1
    while True:
        for side in ("top", "bottom"):
            pos = f"{side}-{idx}"
            if pos not in used_positions:
                return pos
        idx += 1


def _match_team_seat_from_roster(
    roster_rows: list[dict[str, Any]],
    stream_id: str,
    actor: str,
) -> dict[str, Any] | None:
    sid_low = stream_id.strip().lower()
    # 1. Exact stream binding
    for row in roster_rows:
        streams = row.get("streams")
        if streams is None:
            streams = json.loads(row.get("streams_json") or "[]")
        if any(str(s).strip().lower() == sid_low for s in streams):
            return row
    return None


def match_independent_seat(source: str, stream_id: str, actor: str) -> tuple[str | None, bool]:
    sid_low = stream_id.lower()
    actor_low = actor.strip().lower()
    if (
        source == "work"
        or sid_low.startswith("work.")
        or actor_low == "work"
    ):
        return "work", True
    return None, False


def cw_contract_payload(projects=None):
    return {
        "protocol": "CW/1",
        "schema_version": CW_SCHEMA_VERSION,
        "projects": projects or list(DEFAULT_PROJECTS),
        "sources": list(VALID_SOURCES),
        "events": EVENT_EXPECTED_STATUS,
        "state_fields": CW_STATE_PROPERTIES,
        "history_fields": CW_HISTORY_PROPERTIES,
        "daily_fields": CW_DAILY_PROPERTIES,
    }


class CyberWorkspaceStore:
    """Dedicated SQLite persistence layer for CW/1 (+ 2.3 archival/daily/cleanup)."""

    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as conn:
            apply_cw_migrations(conn)
            for item in DEFAULT_PROJECTS:
                conn.execute(
                    """
                    INSERT INTO cw_projects(project_key, display_name, color, dict_version, enabled)
                    VALUES(?, ?, ?, ?, 1)
                    ON CONFLICT(project_key) DO UPDATE SET
                        display_name = CASE WHEN cw_projects.display_name = cw_projects.project_key THEN excluded.display_name ELSE cw_projects.display_name END,
                        color = CASE WHEN cw_projects.display_name = cw_projects.project_key THEN excluded.color ELSE cw_projects.color END
                    """,
                    (
                        item["project_key"],
                        item["display_name"],
                        item["color"],
                        PROJECT_DICT_VERSION,
                    ),
                )
            prev_rule = conn.execute(
                "SELECT value FROM cw_meta WHERE key = 'daily_rule_version'"
            ).fetchone()
            if prev_rule and prev_rule["value"] != DAILY_RULE_VERSION:
                ts = to_business_iso(utc_now())
                conn.execute(
                    """
                    INSERT INTO cw_daily_queue(daily_key, work_date, project_key, stream_id, input_version, reason, dirty, enqueued_at, updated_at)
                    SELECT daily_key, work_date, project_key, stream_id, 1, 'rule_version_changed', 1, ?, ?
                    FROM cw_daily
                    WHERE 1=1
                    ON CONFLICT(daily_key) DO UPDATE SET
                        input_version = cw_daily_queue.input_version + 1,
                        reason = 'rule_version_changed',
                        dirty = 1,
                        updated_at = excluded.updated_at
                    """,
                    (ts, ts),
                )
            conn.execute(
                "INSERT INTO cw_meta(key, value) VALUES('daily_rule_version', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (DAILY_RULE_VERSION,),
            )
        if self.path.exists():
            self.path.chmod(0o600)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self.path, timeout=10)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _record_issue_conn(
        self,
        conn: sqlite3.Connection,
        *,
        category: str,
        error_code: str,
        page_id: str | None = None,
        stream_id: str | None = None,
        event_id: str | None = None,
        now: datetime | None = None,
    ) -> None:
        ts = to_business_iso(now or utc_now())
        fp_src = f"{category}|{error_code}|{page_id or ''}|{stream_id or ''}|{event_id or ''}"
        fingerprint = hashlib.sha256(fp_src.encode("utf-8")).hexdigest()[:32]
        conn.execute(
            """
            INSERT INTO cw_issues(fingerprint, page_id, category, error_code, stream_id, event_id, first_seen_at, last_seen_at, occurrences, status)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?, 1, 'open')
            ON CONFLICT(fingerprint) DO UPDATE SET
                last_seen_at=excluded.last_seen_at,
                occurrences=cw_issues.occurrences + 1,
                status='open'
            """,
            (fingerprint, page_id, category, error_code, stream_id, event_id, ts, ts),
        )

    def record_issue(
        self,
        *,
        category: str,
        error_code: str,
        page_id: str | None = None,
        stream_id: str | None = None,
        event_id: str | None = None,
        now: datetime | None = None,
    ) -> None:
        with self.connect() as conn:
            self._record_issue_conn(
                conn,
                category=category,
                error_code=error_code,
                page_id=page_id,
                stream_id=stream_id,
                event_id=event_id,
                now=now,
            )

    def register_project(
        self,
        project_key: str,
        display_name: str,
        color: str | None = None,
        enabled: bool = True,
    ) -> None:
        chosen_color = color or deterministic_project_color(project_key)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO cw_projects(project_key, display_name, color, dict_version, enabled)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(project_key) DO UPDATE SET
                    display_name=excluded.display_name,
                    color=excluded.color,
                    dict_version=excluded.dict_version,
                    enabled=excluded.enabled
                """,
                (
                    project_key,
                    display_name,
                    chosen_color,
                    PROJECT_DICT_VERSION,
                    1 if enabled else 0,
                ),
            )

    def _next_archive_version_conn(self, conn: sqlite3.Connection) -> int:
        row = conn.execute("SELECT value FROM cw_meta WHERE key = 'archive_version_seq'").fetchone()
        ver = (int(row["value"]) if row else 0) + 1
        conn.execute(
            "INSERT INTO cw_meta(key, value) VALUES('archive_version_seq', ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (str(ver),),
        )
        return ver

    def _enqueue_daily_key_conn(
        self,
        conn: sqlite3.Connection,
        *,
        work_date: str,
        project_key: str,
        stream_id: str,
        reason: str,
        ts: str,
    ) -> str:
        daily_key = make_daily_key(work_date, project_key, stream_id)
        conn.execute(
            """
            INSERT INTO cw_daily_queue(
                daily_key, work_date, project_key, stream_id, input_version, reason, dirty, enqueued_at, updated_at
            ) VALUES(?, ?, ?, ?, 1, ?, 1, ?, ?)
            ON CONFLICT(daily_key) DO UPDATE SET
                input_version = cw_daily_queue.input_version + 1,
                reason = excluded.reason,
                dirty = 1,
                updated_at = excluded.updated_at
            """,
            (daily_key, work_date, project_key, stream_id, reason, ts, ts),
        )
        return daily_key

    def _recompute_task_outcome_conn(
        self,
        conn: sqlite3.Connection,
        *,
        project_key: str,
        task_id: str,
        ts: str,
        tz_name: str = TZ_NAME,
    ) -> set[tuple[str, str, str]]:
        """Re-evaluate a task's global terminal outcome from confirmed history events.

        Returns affected ``(work_date, project_key, stream_id)`` keys that should be re-summarized.
        """
        task = conn.execute(
            "SELECT * FROM cw_tasks WHERE project_key = ? AND task_id = ?",
            (project_key, task_id),
        ).fetchone()
        if task is None:
            return set()

        affected: set[tuple[str, str, str]] = set()
        if task["result_work_date"] and task["result_stream_id"]:
            affected.add((task["result_work_date"], project_key, task["result_stream_id"]))

        # Check if any payload conflict exists for events referencing this task
        has_conflict = (
            conn.execute(
                """
            SELECT 1 FROM cw_event_pages p
            JOIN cw_events e ON e.event_id = p.event_id
            WHERE p.conflict_flag = 1 AND e.project_key = ? AND e.task_id = ?
            LIMIT 1
            """,
                (project_key, task_id),
            ).fetchone()
            is not None
        )

        owner = task["owner_stream"]
        runner_auth = task["authorized_runner_stream"]
        auth_streams = {s for s in (owner, runner_auth) if s}

        rows = conn.execute(
            """
            SELECT event_id, stream_id, seq, at, work_date, result
            FROM cw_events
            WHERE project_key = ? AND task_id = ? AND seen_history = 1 AND event = 'task_result'
            ORDER BY at ASC, seq ASC, event_id ASC
            """,
            (project_key, task_id),
        ).fetchall()

        auth_results: list[sqlite3.Row] = []
        for r in rows:
            wd = r["work_date"] or work_date_from_iso(r["at"], tz_name=tz_name)
            affected.add((wd, project_key, r["stream_id"]))
            if r["stream_id"] in auth_streams and r["result"] in VALID_RESULTS:
                auth_results.append(r)

        distinct_results = {r["result"] for r in auth_results}
        frozen = 1 if (has_conflict or len(distinct_results) > 1) else 0
        if frozen:
            conn.execute(
                """
                UPDATE cw_tasks
                SET frozen = 1, updated_at = ?
                WHERE project_key = ? AND task_id = ?
                """,
                (ts, project_key, task_id),
            )
            self._sync_resident_verified_task_conn(conn, project_key, task_id, None, None, True, ts)
        elif auth_results:
            chosen = auth_results[0]
            chosen_wd = chosen["work_date"] or work_date_from_iso(chosen["at"], tz_name=tz_name)
            affected.add((chosen_wd, project_key, chosen["stream_id"]))
            conn.execute(
                """
                UPDATE cw_tasks
                SET terminal_result = ?, result_at = ?, result_event_id = ?,
                    result_stream_id = ?, result_work_date = ?, frozen = 0, updated_at = ?
                WHERE project_key = ? AND task_id = ?
                """,
                (
                    chosen["result"],
                    chosen["at"],
                    chosen["event_id"],
                    chosen["stream_id"],
                    chosen_wd,
                    ts,
                    project_key,
                    task_id,
                ),
            )
            self._sync_resident_verified_task_conn(
                conn, project_key, task_id, chosen["result"], chosen["event_id"], False, ts
            )
        else:
            conn.execute(
                """
                UPDATE cw_tasks
                SET terminal_result = NULL, result_at = NULL, result_event_id = NULL,
                    result_stream_id = NULL, result_work_date = NULL, frozen = 0, updated_at = ?
                WHERE project_key = ? AND task_id = ?
                """,
                (ts, project_key, task_id),
            )
            self._sync_resident_verified_task_conn(
                conn, project_key, task_id, None, None, False, ts
            )
        return affected

    def register_task(
        self,
        *,
        project_key: str,
        task_id: str,
        owner_stream: str,
        authorized_runner_stream: str | None = None,
        acceptance_note: str | None = None,
        now: datetime | None = None,
        tz_name: str = TZ_NAME,
    ) -> dict[str, Any]:
        ts = to_business_iso(now or utc_now())
        with self.connect() as conn:
            prev = conn.execute(
                "SELECT owner_stream, authorized_runner_stream, result_stream_id, result_work_date "
                "FROM cw_tasks WHERE project_key = ? AND task_id = ?",
                (project_key, task_id),
            ).fetchone()

            conn.execute(
                """
                INSERT INTO cw_tasks(project_key, task_id, owner_stream, authorized_runner_stream, acceptance_note, updated_at)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(project_key, task_id) DO UPDATE SET
                    owner_stream=excluded.owner_stream,
                    authorized_runner_stream=COALESCE(excluded.authorized_runner_stream, cw_tasks.authorized_runner_stream),
                    acceptance_note=COALESCE(excluded.acceptance_note, cw_tasks.acceptance_note),
                    updated_at=excluded.updated_at
                """,
                (project_key, task_id, owner_stream, authorized_runner_stream, acceptance_note, ts),
            )

            affected = self._recompute_task_outcome_conn(
                conn,
                project_key=project_key,
                task_id=task_id,
                ts=ts,
                tz_name=tz_name,
            )
            # Also enqueue any work_date where prior/new owners had events for this project & task
            ev_dates = conn.execute(
                "SELECT DISTINCT work_date, stream_id FROM cw_events WHERE project_key = ? AND task_id = ? AND seen_history = 1 AND work_date IS NOT NULL",
                (project_key, task_id),
            ).fetchall()
            for r in ev_dates:
                affected.add((r["work_date"], project_key, r["stream_id"]))
                for s in (
                    prev["owner_stream"] if prev else None,
                    prev["authorized_runner_stream"] if prev else None,
                    owner_stream,
                    authorized_runner_stream,
                ):
                    if s:
                        # Only enqueue if that stream has confirmed history events on that date
                        has_ev = conn.execute(
                            "SELECT 1 FROM cw_events WHERE work_date = ? AND project_key = ? AND stream_id = ? AND seen_history = 1 AND event != 'pulse' LIMIT 1",
                            (r["work_date"], project_key, s),
                        ).fetchone()
                        if has_ev:
                            affected.add((r["work_date"], project_key, s))

            enqueued_keys: list[str] = []
            for wd, pk, sid in sorted(affected):
                if wd and pk and sid:
                    enqueued_keys.append(
                        self._enqueue_daily_key_conn(
                            conn,
                            work_date=wd,
                            project_key=pk,
                            stream_id=sid,
                            reason="task_responsibility_updated",
                            ts=ts,
                        )
                    )
            task_row = conn.execute(
                "SELECT * FROM cw_tasks WHERE project_key = ? AND task_id = ?",
                (project_key, task_id),
            ).fetchone()
        return {
            "task": dict(task_row) if task_row else None,
            "enqueued_daily_keys": enqueued_keys,
        }

    def list_projects(self) -> dict[str, dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT project_key, display_name, color, dict_version, enabled FROM cw_projects ORDER BY project_key"
            ).fetchall()
        return {row["project_key"]: dict(row) for row in rows}

    def ingest_record(
        self,
        raw: dict[str, Any],
        *,
        origin: str,
        source_page_id: str | None = None,
        data_source_id: str | None = None,
        notion_created_time: str | None = None,
        notion_last_edited_time: str | None = None,
        archive_batch_id: str | None = None,
        now: datetime | None = None,
        tz_name: str = TZ_NAME,
    ) -> dict[str, Any]:
        """Validate, deduplicate, detect conflicts, track source pages, and enqueue daily summaries atomically."""
        server_now = now or utc_now()
        ts = to_business_iso(server_now)
        normalized, error_code, sanitized_secret = validate_cw_record(raw, now=server_now)
        if error_code or normalized is None:
            raw_sid = (
                _normalize_optional_text(raw.get("stream_id"), 96)
                if isinstance(raw, dict)
                else None
            )
            raw_eid = (
                _normalize_optional_text(raw.get("event_id"), 128)
                if isinstance(raw, dict)
                else None
            )
            with self.connect() as conn:
                self._record_issue_conn(
                    conn,
                    category="validation",
                    error_code=error_code or "invalid_record",
                    page_id=source_page_id,
                    stream_id=raw_sid,
                    event_id=raw_eid,
                    now=server_now,
                )
                if source_page_id:
                    conn.execute(
                        """
                        INSERT INTO cw_event_pages(
                            page_id, origin, data_source_id, event_id, stream_id,
                            notion_created_time, notion_last_edited_time, received_at,
                            archive_batch_id, conflict_flag
                        ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                        ON CONFLICT(page_id) DO UPDATE SET
                            notion_last_edited_time=COALESCE(excluded.notion_last_edited_time, cw_event_pages.notion_last_edited_time),
                            received_at=excluded.received_at,
                            conflict_flag=1
                        """,
                        (
                            source_page_id,
                            origin,
                            data_source_id or "",
                            raw_eid,
                            raw_sid,
                            notion_created_time,
                            notion_last_edited_time,
                            ts,
                            archive_batch_id,
                        ),
                    )
            return {"accepted": False, "error": error_code}

        if sanitized_secret:
            self.record_issue(
                category="redaction",
                error_code="secret_redacted_in_summary",
                page_id=source_page_id,
                stream_id=normalized["stream_id"],
                event_id=normalized["event_id"],
                now=server_now,
            )

        p_hash = canonical_payload_hash(normalized)
        work_date = work_date_from_iso(normalized["at"], tz_name=tz_name)
        seen_history = 1 if origin == "history" else 0
        seen_state = 1 if origin == "state" else 0

        with self.connect() as conn:
            # Ensure project entry exists
            if normalized["project_key"] != "unassigned":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO cw_projects(project_key, display_name, color, dict_version, enabled)
                    VALUES(?, ?, ?, ?, 1)
                    """,
                    (
                        normalized["project_key"],
                        normalized["project_key"],
                        deterministic_project_color(normalized["project_key"]),
                        PROJECT_DICT_VERSION,
                    ),
                )

            existing = conn.execute(
                "SELECT event_id, payload_hash, seen_history, seen_state, task_id, project_key, stream_id, work_date, archive_version "
                "FROM cw_events WHERE event_id = ? OR (stream_id = ? AND seq = ?)",
                (normalized["event_id"], normalized["stream_id"], normalized["seq"]),
            ).fetchone()

            duplicate = False
            conflict = False
            newly_seen_in_history = False
            event_archive_ver = 0

            if existing is not None:
                if existing["payload_hash"] != p_hash:
                    conflict = True
                    event_archive_ver = int(existing["archive_version"] or 0)
                    conn.execute(
                        "UPDATE cw_sync SET conflict_count = conflict_count + 1 WHERE source_kind = ?",
                        ("history" if origin == "history" else "state",),
                    )
                    # Freeze disputed task out of official stats and re-enqueue affected daily keys
                    for pk, tid, wd, sid in (
                        (
                            existing["project_key"],
                            existing["task_id"],
                            existing["work_date"],
                            existing["stream_id"],
                        ),
                        (
                            normalized["project_key"],
                            normalized["task_id"],
                            work_date,
                            normalized["stream_id"],
                        ),
                    ):
                        if pk and tid:
                            conn.execute(
                                """
                                INSERT INTO cw_tasks(project_key, task_id, frozen, updated_at)
                                VALUES(?, ?, 1, ?)
                                ON CONFLICT(project_key, task_id) DO UPDATE SET frozen=1, updated_at=excluded.updated_at
                                """,
                                (pk, tid, ts),
                            )
                        if wd and pk and sid:
                            self._enqueue_daily_key_conn(
                                conn,
                                work_date=wd,
                                project_key=pk,
                                stream_id=sid,
                                reason="event_payload_conflict",
                                ts=ts,
                            )
                else:
                    duplicate = True
                    was_seen_history = int(existing["seen_history"] or 0)
                    new_seen_h = 1 if (was_seen_history or seen_history) else 0
                    new_seen_s = 1 if (existing["seen_state"] or seen_state) else 0
                    newly_seen_in_history = was_seen_history == 0 and new_seen_h == 1
                    event_archive_ver = int(existing["archive_version"] or 0)
                    if newly_seen_in_history or event_archive_ver == 0:
                        event_archive_ver = self._next_archive_version_conn(conn)
                    conn.execute(
                        """
                        UPDATE cw_events
                        SET seen_history = ?, seen_state = ?,
                            work_date = COALESCE(work_date, ?),
                            source_page_id = CASE WHEN ? = 1 AND ? IS NOT NULL THEN ? ELSE source_page_id END,
                            source_data_source_id = CASE WHEN ? = 1 AND ? IS NOT NULL THEN ? ELSE source_data_source_id END,
                            notion_created_time = COALESCE(?, notion_created_time),
                            notion_last_edited_time = COALESCE(?, notion_last_edited_time),
                            archive_batch_id = COALESCE(?, archive_batch_id),
                            archive_version = ?
                        WHERE event_id = ?
                        """,
                        (
                            new_seen_h,
                            new_seen_s,
                            work_date,
                            seen_history,
                            source_page_id,
                            source_page_id,
                            seen_history,
                            data_source_id,
                            data_source_id,
                            notion_created_time,
                            notion_last_edited_time,
                            archive_batch_id,
                            event_archive_ver,
                            existing["event_id"],
                        ),
                    )
                    if (origin == "history" and was_seen_history) or (
                        origin == "state" and existing["seen_state"]
                    ):
                        conn.execute(
                            "UPDATE cw_sync SET duplicate_count = duplicate_count + 1 WHERE source_kind = ?",
                            ("history" if origin == "history" else "state",),
                        )
            else:
                event_archive_ver = self._next_archive_version_conn(conn)
                newly_seen_in_history = seen_history == 1
                conn.execute(
                    """
                    INSERT INTO cw_events(
                        event_id, stream_id, seq, v, source, actor, project_key, event, status, at,
                        summary, summary_kind, turn_id, task_id, result, parent_stream,
                        seen_history, seen_state, first_ingested_at, source_page_id, payload_hash, payload_json,
                        work_date, source_data_source_id, notion_created_time, notion_last_edited_time,
                        archive_batch_id, archive_version, raw_committed
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                    """,
                    (
                        normalized["event_id"],
                        normalized["stream_id"],
                        normalized["seq"],
                        normalized["v"],
                        normalized["source"],
                        normalized["actor"],
                        normalized["project_key"],
                        normalized["event"],
                        normalized["status"],
                        normalized["at"],
                        normalized["summary"],
                        normalized["summary_kind"],
                        normalized["turn_id"],
                        normalized["task_id"],
                        normalized["result"],
                        normalized["parent_stream"],
                        seen_history,
                        seen_state,
                        ts,
                        source_page_id,
                        p_hash,
                        json.dumps(normalized, ensure_ascii=False),
                        work_date,
                        data_source_id,
                        notion_created_time,
                        notion_last_edited_time,
                        archive_batch_id,
                        event_archive_ver,
                    ),
                )

            # Always preserve source page_id mapping (including duplicate pages & conflicts!)
            if source_page_id:
                existing_page = conn.execute(
                    "SELECT page_id FROM cw_event_pages WHERE page_id = ?",
                    (source_page_id,),
                ).fetchone()
                is_dup_page = (
                    1
                    if (
                        not conflict
                        and duplicate
                        and origin == "history"
                        and existing is not None
                        and int(existing["seen_history"] or 0) == 1
                        and existing_page is None
                    )
                    else 0
                )
                conn.execute(
                    """
                    INSERT INTO cw_event_pages(
                        page_id, origin, data_source_id, event_id, stream_id, seq, work_date, project_key,
                        payload_hash, notion_created_time, notion_last_edited_time, received_at,
                        archive_batch_id, archive_version, conflict_flag, is_duplicate_page
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(page_id) DO UPDATE SET
                        data_source_id = CASE WHEN excluded.data_source_id != '' THEN excluded.data_source_id ELSE cw_event_pages.data_source_id END,
                        event_id = COALESCE(excluded.event_id, cw_event_pages.event_id),
                        stream_id = COALESCE(excluded.stream_id, cw_event_pages.stream_id),
                        seq = COALESCE(excluded.seq, cw_event_pages.seq),
                        work_date = COALESCE(excluded.work_date, cw_event_pages.work_date),
                        project_key = COALESCE(excluded.project_key, cw_event_pages.project_key),
                        payload_hash = CASE WHEN excluded.conflict_flag = 1 THEN cw_event_pages.payload_hash ELSE excluded.payload_hash END,
                        notion_created_time = COALESCE(excluded.notion_created_time, cw_event_pages.notion_created_time),
                        notion_last_edited_time = COALESCE(excluded.notion_last_edited_time, cw_event_pages.notion_last_edited_time),
                        received_at = excluded.received_at,
                        archive_batch_id = COALESCE(excluded.archive_batch_id, cw_event_pages.archive_batch_id),
                        archive_version = CASE WHEN excluded.archive_version > cw_event_pages.archive_version THEN excluded.archive_version ELSE cw_event_pages.archive_version END,
                        conflict_flag = CASE WHEN excluded.conflict_flag = 1 THEN 1 ELSE cw_event_pages.conflict_flag END
                    """,
                    (
                        source_page_id,
                        origin,
                        data_source_id or "",
                        normalized["event_id"],
                        normalized["stream_id"],
                        normalized["seq"],
                        work_date,
                        normalized["project_key"],
                        p_hash,
                        notion_created_time,
                        notion_last_edited_time,
                        ts,
                        archive_batch_id,
                        event_archive_ver,
                        1 if conflict else 0,
                        is_dup_page,
                    ),
                )

            if conflict:
                self._record_issue_conn(
                    conn,
                    category="conflict",
                    error_code="event_payload_conflict",
                    page_id=source_page_id,
                    stream_id=normalized["stream_id"],
                    event_id=normalized["event_id"],
                    now=server_now,
                )
                return {"accepted": False, "conflict": True, "error": "event_payload_conflict"}

            # Advance cw_current strictly by highest valid seq (never roll back on low-seq history)
            current = conn.execute(
                "SELECT max_seq, status, at, arrival_seq, arrival_id, event FROM cw_current WHERE stream_id = ?",
                (normalized["stream_id"],),
            ).fetchone()

            if current is None or normalized["seq"] > current["max_seq"]:
                prev_arrival_seq = current["arrival_seq"] if current else 0
                prev_arrival_id = current["arrival_id"] if current else None

                # Determine whether prior effective state was offline/absent
                if current is None:
                    was_offline = True
                else:
                    prev_eff = compute_effective_state(
                        current["status"], current["event"], current["at"], server_now
                    )
                    was_offline = prev_eff["effective_status"] == "offline"

                new_eff = compute_effective_state(
                    normalized["status"], normalized["event"], normalized["at"], server_now
                )
                is_now_seated = new_eff["effective_status"] in {"working", "standby"}

                if is_now_seated and was_offline:
                    arrival_seq = prev_arrival_seq + 1
                    arrival_id = f"{normalized['stream_id']}:{arrival_seq}"
                else:
                    arrival_seq = prev_arrival_seq
                    arrival_id = prev_arrival_id

                conn.execute(
                    """
                    INSERT INTO cw_current(
                        stream_id, max_seq, event_id, source, actor, project_key, status, event,
                        at, last_active_at, arrival_seq, arrival_id, source_page_id, snapshot_json, updated_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(stream_id) DO UPDATE SET
                        max_seq=excluded.max_seq,
                        event_id=excluded.event_id,
                        source=excluded.source,
                        actor=excluded.actor,
                        project_key=excluded.project_key,
                        status=excluded.status,
                        event=excluded.event,
                        at=excluded.at,
                        last_active_at=excluded.last_active_at,
                        arrival_seq=excluded.arrival_seq,
                        arrival_id=excluded.arrival_id,
                        source_page_id=COALESCE(excluded.source_page_id, cw_current.source_page_id),
                        snapshot_json=excluded.snapshot_json,
                        updated_at=excluded.updated_at
                    """,
                    (
                        normalized["stream_id"],
                        normalized["seq"],
                        normalized["event_id"],
                        normalized["source"],
                        normalized["actor"],
                        normalized["project_key"],
                        normalized["status"],
                        normalized["event"],
                        normalized["at"],
                        normalized["at"],
                        arrival_seq,
                        arrival_id,
                        source_page_id,
                        json.dumps(normalized, ensure_ascii=False),
                        ts,
                    ),
                )

            # Official task completion requires seen_history=1 and authorized responsibility
            if normalized["event"] == "task_result" and normalized["task_id"] and seen_history == 1:
                self._apply_task_result(conn, normalized, ts, tz_name=tz_name)

            # CW/1 2.4: Update persistent fixed-resident role & multi-task state
            self._update_resident_role_conn(conn, normalized, origin=origin, ts=ts)

            # Same-transaction dirty daily-summary enqueue whenever confirmed history receives a non-pulse event
            if newly_seen_in_history and normalized["event"] != "pulse":
                self._enqueue_daily_key_conn(
                    conn,
                    work_date=work_date,
                    project_key=normalized["project_key"],
                    stream_id=normalized["stream_id"],
                    reason="history_event",
                    ts=ts,
                )

        return {
            "accepted": True,
            "duplicate": duplicate,
            "conflict": False,
            "archive_version": event_archive_ver,
            "work_date": work_date,
            "record": normalized,
        }

    def _apply_task_result(
        self,
        conn: sqlite3.Connection,
        record: dict[str, Any],
        ts: str,
        *,
        tz_name: str = TZ_NAME,
    ) -> None:
        pk = record["project_key"]
        tid = record["task_id"]
        stream_id = record["stream_id"]
        existing = conn.execute(
            "SELECT * FROM cw_tasks WHERE project_key = ? AND task_id = ?",
            (pk, tid),
        ).fetchone()
        if existing is None:
            # CW/1: without a pre-registered responsibility record, display the desk but do not credit official count
            return
        if existing["frozen"]:
            return
        owner = existing["owner_stream"]
        runner_auth = existing["authorized_runner_stream"]
        authorized = stream_id == owner or (runner_auth and stream_id == runner_auth)
        if not authorized:
            return
        wd = work_date_from_iso(record["at"], tz_name=tz_name)
        if existing["terminal_result"] is not None:
            if (
                existing["result_event_id"] != record["event_id"]
                and existing["terminal_result"] != record["result"]
            ):
                conn.execute(
                    "UPDATE cw_tasks SET frozen = 1, updated_at = ? WHERE project_key = ? AND task_id = ?",
                    (ts, pk, tid),
                )
                self._record_issue_conn(
                    conn,
                    category="conflict",
                    error_code="task_result_conflict",
                    stream_id=stream_id,
                    event_id=record["event_id"],
                )
                # Re-enqueue previous result owner & current stream so conflicted count is withheld
                if existing["result_work_date"] and existing["result_stream_id"]:
                    self._enqueue_daily_key_conn(
                        conn,
                        work_date=existing["result_work_date"],
                        project_key=pk,
                        stream_id=existing["result_stream_id"],
                        reason="task_result_conflict",
                        ts=ts,
                    )
                self._enqueue_daily_key_conn(
                    conn,
                    work_date=wd,
                    project_key=pk,
                    stream_id=stream_id,
                    reason="task_result_conflict",
                    ts=ts,
                )
            return
        conn.execute(
            """
            UPDATE cw_tasks
            SET terminal_result = ?, result_at = ?, result_event_id = ?,
                result_stream_id = ?, result_work_date = ?, updated_at = ?
            WHERE project_key = ? AND task_id = ?
            """,
            (record["result"], record["at"], record["event_id"], stream_id, wd, ts, pk, tid),
        )
        self._sync_resident_verified_task_conn(
            conn, pk, tid, record["result"], record["event_id"], False, ts
        )

    def _sync_resident_verified_task_conn(
        self,
        conn: sqlite3.Connection,
        project_key: str,
        task_id: str,
        terminal_result: str | None,
        result_event_id: str | None,
        frozen: bool,
        ts: str,
    ) -> None:
        if not task_id:
            return
        verified_flag = (
            1 if (not frozen and terminal_result in VALID_RESULTS and result_event_id) else 0
        )
        task_key = f"task:{task_id}"
        rows = conn.execute(
            "SELECT role_id, event_id FROM cw_role_tasks WHERE task_key = ? AND project_key = ?",
            (task_key, project_key),
        ).fetchall()
        for r in rows:
            is_this_verified = 1 if (verified_flag and r["event_id"] == result_event_id) else 0
            conn.execute(
                "UPDATE cw_role_tasks SET verified_result = ?, updated_at = ? WHERE role_id = ? AND task_key = ?",
                (is_this_verified, ts, r["role_id"], task_key),
            )
            st = conn.execute(
                "SELECT last_task_json FROM cw_role_state WHERE role_id = ?", (r["role_id"],)
            ).fetchone()
            if st and st["last_task_json"]:
                lt = json.loads(st["last_task_json"])
                if lt.get("task_id") == task_id and lt.get("project_key") == project_key:
                    lt["verified_result"] = bool(is_this_verified)
                    if is_this_verified:
                        lt["result"] = terminal_result
                        lt["outcome_kind"] = "verified_result"
                    elif frozen:
                        lt["result"] = None
                        lt["outcome_kind"] = "handled"
                    conn.execute(
                        "UPDATE cw_role_state SET last_task_json = ?, updated_at = ? WHERE role_id = ?",
                        (json.dumps(lt, ensure_ascii=False), ts, r["role_id"]),
                    )

    def _update_resident_role_conn(
        self,
        conn: sqlite3.Connection,
        record: dict[str, Any],
        *,
        origin: str,
        ts: str,
    ) -> None:
        """Maintain persistent per-role state & independent per-task state for fixed Team residents (CW/1 2.4)."""
        roster_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM cw_roster WHERE enabled = 1 ORDER BY seat_order ASC"
            ).fetchall()
        ]
        if not roster_rows:
            return
        matched = _match_team_seat_from_roster(roster_rows, record["stream_id"], record["actor"])
        if matched is None:
            return
        # Require either source == 'team' or an explicit stream_id binding on the roster row
        bound_streams = json.loads(matched.get("streams_json") or "[]")
        if record["stream_id"] not in bound_streams:
            return

        role_id = matched["role_id"]
        if record["stream_id"] not in bound_streams:
            bound_streams.append(record["stream_id"])
            conn.execute(
                "UPDATE cw_roster SET streams_json = ?, updated_at = ? WHERE role_id = ?",
                (json.dumps(bound_streams, ensure_ascii=False), ts, role_id),
            )

        conn.execute(
            "INSERT OR IGNORE INTO cw_role_state(role_id, connected, updated_at) VALUES(?, 1, ?)",
            (role_id, ts),
        )
        role_state = conn.execute(
            "SELECT * FROM cw_role_state WHERE role_id = ?", (role_id,)
        ).fetchone()
        ev_at = record["at"]
        ev_dt = parse_iso_datetime(ev_at)

        prev_seen = role_state["last_seen_at"] if role_state else None
        prev_seen_dt = parse_iso_datetime(prev_seen)
        new_seen = (
            ev_at if (prev_seen_dt is None or (ev_dt and ev_dt >= prev_seen_dt)) else prev_seen
        )

        # Per-task key: independent per task_id; fallback to per-stream when task_id is absent
        task_key = (
            f"task:{record['task_id']}"
            if record.get("task_id")
            else f"stream:{record['stream_id']}"
        )
        existing_task = conn.execute(
            "SELECT * FROM cw_role_tasks WHERE role_id = ? AND task_key = ?",
            (role_id, task_key),
        ).fetchone()

        # Pulse proves liveness only — NEVER rewrites last_task, summary, or meaningful progress timestamp!
        if record["event"] == "pulse":
            conn.execute(
                "UPDATE cw_role_state SET connected = 1, last_seen_at = ?, updated_at = ? WHERE role_id = ?",
                (new_seen, ts, role_id),
            )
            if existing_task is not None:
                ex_seen_dt = parse_iso_datetime(existing_task["last_seen_at"])
                upd_seen = (
                    ev_at
                    if (ex_seen_dt is None or (ev_dt and ev_dt >= ex_seen_dt))
                    else existing_task["last_seen_at"]
                )
                if (
                    existing_task["stream_id"] == record["stream_id"]
                    and record["seq"] > existing_task["seq"]
                ):
                    conn.execute(
                        "UPDATE cw_role_tasks SET seq = ?, last_seen_at = ?, updated_at = ? WHERE role_id = ? AND task_key = ?",
                        (record["seq"], upd_seen, ts, role_id, task_key),
                    )
                else:
                    conn.execute(
                        "UPDATE cw_role_tasks SET last_seen_at = ?, updated_at = ? WHERE role_id = ? AND task_key = ?",
                        (upd_seen, ts, role_id, task_key),
                    )
            return

        # Determine whether this event is newer than the existing task state
        # Rule (Appendix A): compare seq ONLY within the SAME stream_id; across streams compare timestamp `at`!
        is_newer = True
        if existing_task is not None:
            if existing_task["stream_id"] == record["stream_id"]:
                if record["seq"] < existing_task["seq"]:
                    is_newer = False
            else:
                ex_at_dt = parse_iso_datetime(existing_task["at"])
                if ex_at_dt and ev_dt and ev_dt < ex_at_dt:
                    is_newer = False

        incoming_concrete = _clean_action_verb(record["summary"])
        prev_concrete = existing_task["last_concrete_summary"] if existing_task else None
        best_concrete = incoming_concrete or prev_concrete

        # Check trusted task verification from cw_tasks (requires seen_history & authorized responsibility)
        verified_result = 0
        if record["event"] == "task_result" and record.get("task_id"):
            trow = conn.execute(
                "SELECT terminal_result, result_event_id, frozen FROM cw_tasks WHERE project_key = ? AND task_id = ?",
                (record["project_key"], record["task_id"]),
            ).fetchone()
            if (
                trow
                and not trow["frozen"]
                and trow["terminal_result"] == record["result"]
                and trow["result_event_id"] == record["event_id"]
            ):
                verified_result = 1

        if existing_task is None:
            wait_since = ev_at if record["event"] == "wait" else None
            conn.execute(
                """
                INSERT INTO cw_role_tasks(
                    role_id, task_key, stream_id, seq, task_id, turn_id, project_key, event, status,
                    result, verified_result, summary, last_concrete_summary, at, last_seen_at,
                    wait_since, event_id, updated_at
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    role_id,
                    task_key,
                    record["stream_id"],
                    record["seq"],
                    record.get("task_id"),
                    record.get("turn_id"),
                    record["project_key"],
                    record["event"],
                    record["status"],
                    record.get("result"),
                    verified_result,
                    record["summary"],
                    best_concrete,
                    ev_at,
                    ev_at,
                    wait_since,
                    record["event_id"],
                    ts,
                ),
            )
        elif is_newer:
            ex_seen_dt = parse_iso_datetime(existing_task["last_seen_at"])
            upd_seen = (
                ev_at
                if (ex_seen_dt is None or (ev_dt and ev_dt >= ex_seen_dt))
                else existing_task["last_seen_at"]
            )
            if record["event"] == "wait":
                wait_since = existing_task["wait_since"] or ev_at
            else:
                wait_since = None
            eff_verified = (
                1
                if (
                    verified_result
                    or (
                        existing_task["verified_result"]
                        and existing_task["event_id"] == record["event_id"]
                    )
                )
                else 0
            )
            conn.execute(
                """
                UPDATE cw_role_tasks
                SET stream_id = ?, seq = ?, task_id = COALESCE(?, task_id), turn_id = COALESCE(?, turn_id),
                    project_key = ?, event = ?, status = ?, result = ?, verified_result = ?,
                    summary = ?, last_concrete_summary = ?, at = ?, last_seen_at = ?,
                    wait_since = ?, event_id = ?, updated_at = ?
                WHERE role_id = ? AND task_key = ?
                """,
                (
                    record["stream_id"],
                    record["seq"],
                    record.get("task_id"),
                    record.get("turn_id"),
                    record["project_key"],
                    record["event"],
                    record["status"],
                    record.get("result"),
                    eff_verified,
                    record["summary"],
                    best_concrete,
                    ev_at,
                    upd_seen,
                    wait_since,
                    record["event_id"],
                    ts,
                    role_id,
                    task_key,
                ),
            )
        else:
            # Older late event for this task: preserve concrete description if missing, never roll back newer state
            if incoming_concrete and not prev_concrete:
                conn.execute(
                    "UPDATE cw_role_tasks SET last_concrete_summary = ?, updated_at = ? WHERE role_id = ? AND task_key = ?",
                    (incoming_concrete, ts, role_id, task_key),
                )

        # Persist last_task_json on terminal / stopped task events (only if newer than prior last_task!)
        prev_lt_raw = role_state["last_task_json"] if role_state else None
        prev_lt = json.loads(prev_lt_raw) if prev_lt_raw else None
        new_lt = prev_lt
        if record["event"] in {"task_result", "checkout", "turn_end", "interrupt"}:
            # Look up any concrete summary already stored for this task_id in cw_events if still empty
            action_summary = best_concrete
            if not action_summary and record.get("task_id"):
                hist_ev = conn.execute(
                    """
                    SELECT summary FROM cw_events
                    WHERE stream_id = ? AND task_id = ? AND event != 'pulse'
                    ORDER BY seq DESC
                    """,
                    (record["stream_id"], record["task_id"]),
                ).fetchall()
                for he in hist_ev:
                    cand = _clean_action_verb(he["summary"])
                    if cand:
                        action_summary = cand
                        break
            outcome_kind = (
                "verified_result"
                if verified_result
                else ("interrupt" if record["event"] == "interrupt" else "handled")
            )
            candidate_lt = {
                "task_id": record.get("task_id"),
                "project_key": record["project_key"],
                "summary": action_summary or _clean_phrase(record["summary"]),
                "result": record.get("result") if verified_result else None,
                "outcome_kind": outcome_kind,
                "verified_result": bool(verified_result),
                "at": ev_at,
                "stream_id": record["stream_id"],
                "event_id": record["event_id"],
            }
            prev_lt_dt = (
                parse_iso_datetime(prev_lt.get("at")) if isinstance(prev_lt, dict) else None
            )
            same_task_upgrade = bool(
                isinstance(prev_lt, dict)
                and prev_lt.get("event_id") == record["event_id"]
                and verified_result
                and not prev_lt.get("verified_result")
            )
            prev_verified = bool(isinstance(prev_lt, dict) and prev_lt.get("verified_result"))
            strictly_newer = bool(ev_dt and prev_lt_dt and ev_dt > prev_lt_dt)
            same_time_not_downgrade = bool(
                ev_dt
                and prev_lt_dt
                and ev_dt == prev_lt_dt
                and (verified_result or not prev_verified)
            )
            if prev_lt_dt is None or same_task_upgrade or strictly_newer or same_time_not_downgrade:
                new_lt = candidate_lt

        prev_prog = role_state["last_progress_at"] if role_state else None
        prev_prog_dt = parse_iso_datetime(prev_prog)
        new_prog = (
            ev_at if (prev_prog_dt is None or (ev_dt and ev_dt >= prev_prog_dt)) else prev_prog
        )
        new_wait = (
            ev_at
            if record["event"] == "wait"
            else (
                None
                if record["event"] in {"activity", "task_result", "checkout", "interrupt"}
                else (role_state["wait_since"] if role_state else None)
            )
        )

        conn.execute(
            """
            UPDATE cw_role_state
            SET connected = 1,
                last_task_json = ?,
                last_progress_at = ?,
                wait_since = ?,
                last_seen_at = ?,
                updated_at = ?
            WHERE role_id = ?
            """,
            (
                json.dumps(new_lt, ensure_ascii=False) if new_lt is not None else None,
                new_prog,
                new_wait,
                new_seen,
                ts,
                role_id,
            ),
        )

    def list_roster(
        self, *, group_name: str = "residents", include_disabled: bool = False
    ) -> list[dict[str, Any]]:
        sql = "SELECT * FROM cw_roster WHERE group_name = ?"
        if not include_disabled:
            sql += " AND enabled = 1"
        sql += " ORDER BY seat_order ASC"
        with self.connect() as conn:
            rows = conn.execute(sql, (group_name,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["streams"] = json.loads(d.pop("streams_json") or "[]")
            d["resident"] = bool(d["resident"])
            d["enabled"] = bool(d["enabled"])
            d["service_paused"] = bool(d["service_paused"])
            d["role"] = d["role_desc"]
            out.append(d)
        return out

    def upsert_roster_member(
        self,
        *,
        role_id: str,
        name: str,
        role_desc: str = "",
        avatar: str | None = None,
        group_name: str = "residents",
        seat_id: str | None = None,
        position: str | None = None,
        streams: list[str] | None = None,
        resident: bool = True,
        enabled: bool = True,
        service_paused: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Add or update a fixed roster member without reordering existing seats or losing history."""
        rid = role_id.strip().lower()
        if not ID_PATTERN.fullmatch(rid):
            raise ValueError("invalid role_id")
        clean_name = name.strip()[:32]
        if not clean_name:
            raise ValueError("name is required")
        ts = to_business_iso(now or utc_now())

        with self.connect() as conn:
            existing = conn.execute("SELECT * FROM cw_roster WHERE role_id = ?", (rid,)).fetchone()
            if existing is not None:
                merged_streams = list(
                    dict.fromkeys(
                        streams
                        if streams is not None
                        else json.loads(existing["streams_json"] or "[]")
                    )
                )
                conn.execute(
                    """
                    UPDATE cw_roster
                    SET name = ?, role_desc = ?, avatar = ?, enabled = ?, service_paused = ?,
                        streams_json = ?, updated_at = ?
                    WHERE role_id = ?
                    """,
                    (
                        clean_name,
                        role_desc if role_desc != "" else existing["role_desc"],
                        avatar if avatar is not None else existing["avatar"],
                        1 if enabled else 0,
                        1 if service_paused else 0,
                        json.dumps(merged_streams, ensure_ascii=False),
                        ts,
                        rid,
                    ),
                )
            else:
                all_rows = conn.execute(
                    "SELECT position, seat_order FROM cw_roster WHERE group_name = ?", (group_name,)
                ).fetchall()
                used_positions = {r["position"] for r in all_rows}
                next_order = (max((int(r["seat_order"]) for r in all_rows), default=-1)) + 1
                chosen_pos = (
                    position
                    if (position and position not in used_positions)
                    else _next_unused_team_position(used_positions)
                )
                chosen_seat = seat_id or f"team.{rid}"
                chosen_streams = list(
                    dict.fromkeys(streams if streams is not None else [f"team.{rid}.slot1"])
                )
                conn.execute(
                    """
                    INSERT INTO cw_roster(
                        role_id, name, role_desc, avatar, group_name, seat_id, position,
                        seat_order, resident, enabled, service_paused, streams_json, updated_at
                    ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rid,
                        clean_name,
                        role_desc or "协作组成员",
                        avatar or clean_name[:2],
                        group_name,
                        chosen_seat,
                        chosen_pos,
                        next_order,
                        1 if resident else 0,
                        1 if enabled else 0,
                        1 if service_paused else 0,
                        json.dumps(chosen_streams, ensure_ascii=False),
                        ts,
                    ),
                )
                conn.execute(
                    "INSERT OR IGNORE INTO cw_role_state(role_id, connected, updated_at) VALUES(?, 0, ?)",
                    (rid, ts),
                )
            row = conn.execute("SELECT * FROM cw_roster WHERE role_id = ?", (rid,)).fetchone()
        d = dict(row)
        d["streams"] = json.loads(d.pop("streams_json") or "[]")
        d["resident"] = bool(d["resident"])
        d["enabled"] = bool(d["enabled"])
        d["service_paused"] = bool(d["service_paused"])
        d["role"] = d["role_desc"]
        return d

    def check_single_side_gaps(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """Detect non-pulse events seen only on one table for >5 minutes when stream did not advance."""
        server_now = now or utc_now()
        cutoff = server_now - timedelta(seconds=SINGLE_SIDE_GAP_SECONDS)
        gaps: list[dict[str, Any]] = []
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.event_id, e.stream_id, e.seq, e.event, e.seen_history, e.seen_state,
                       e.first_ingested_at, c.max_seq
                FROM cw_events e
                LEFT JOIN cw_current c ON c.stream_id = e.stream_id
                WHERE e.event != 'pulse' AND (e.seen_history = 0 OR e.seen_state = 0)
                """
            ).fetchall()
        for row in rows:
            ingested = parse_iso_datetime(row["first_ingested_at"])
            if not ingested or ingested > cutoff:
                continue
            # If state has naturally advanced past this seq, missing state snapshot is expected
            if (
                row["seen_state"] == 0
                and row["max_seq"] is not None
                and row["max_seq"] > row["seq"]
            ):
                continue
            code = "missing_history_row" if row["seen_history"] == 0 else "missing_state_row"
            self.record_issue(
                category="reconcile",
                error_code=code,
                stream_id=row["stream_id"],
                event_id=row["event_id"],
                now=server_now,
            )
            gaps.append({"event_id": row["event_id"], "stream_id": row["stream_id"], "code": code})
        return gaps

    def resolve_issues(
        self,
        *,
        categories: tuple[str, ...],
        page_id: str | None = None,
    ) -> int:
        if not categories:
            return 0
        placeholders = ",".join("?" for _ in categories)
        params: list[Any] = list(categories)
        sql = f"UPDATE cw_issues SET status = 'resolved' WHERE status = 'open' AND category IN ({placeholders})"
        if page_id:
            sql += " AND page_id = ?"
            params.append(page_id)
        with self.connect() as conn:
            cur = conn.execute(sql, tuple(params))
            return int(cur.rowcount or 0)

    def get_meta(self, key: str) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM cw_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO cw_meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    def update_sync_state(
        self,
        source_kind: str,
        *,
        data_source_id: str | None = None,
        cursor_at: str | None = None,
        allow_cursor_rewind: bool = False,
        ok: bool = True,
        error: str | None = None,
        backlog_count: int | None = None,
        delay_seconds: float | None = None,
        property_map: dict[str, str] | None = None,
        now: datetime | None = None,
    ) -> None:
        ts = to_business_iso(now or utc_now())
        with self.connect() as conn:
            current = conn.execute(
                "SELECT * FROM cw_sync WHERE source_kind = ?", (source_kind,)
            ).fetchone()
            retry_count = 0 if ok else ((current["retry_count"] if current else 0) + 1)
            max_delay = current["max_delay_seconds"] if current else 0.0
            if delay_seconds is not None and delay_seconds > max_delay:
                max_delay = round(delay_seconds, 2)
            # Keep cursor_at monotonic unless explicitly correcting a future clock-skewed cursor
            effective_cursor = cursor_at
            if not allow_cursor_rewind and cursor_at and current and current["cursor_at"]:
                new_dt = parse_iso_datetime(cursor_at)
                old_dt = parse_iso_datetime(current["cursor_at"])
                if new_dt and old_dt and new_dt < old_dt:
                    effective_cursor = current["cursor_at"]
            conn.execute(
                """
                UPDATE cw_sync
                SET data_source_id = COALESCE(?, data_source_id),
                    cursor_at = COALESCE(?, cursor_at),
                    last_ok_at = CASE WHEN ? THEN ? ELSE last_ok_at END,
                    last_attempt_at = ?,
                    backlog_count = COALESCE(?, backlog_count),
                    retry_count = ?,
                    last_error = ?,
                    degraded = ?,
                    max_delay_seconds = ?,
                    property_map_json = COALESCE(?, property_map_json)
                WHERE source_kind = ?
                """,
                (
                    data_source_id,
                    effective_cursor,
                    1 if ok else 0,
                    ts,
                    ts,
                    backlog_count,
                    retry_count,
                    None if ok else (error or "sync_failed")[:240],
                    0 if ok else 1,
                    max_delay,
                    json.dumps(property_map, ensure_ascii=False)
                    if property_map is not None
                    else None,
                    source_kind,
                ),
            )
            if ok and data_source_id:
                conn.execute(
                    "UPDATE cw_issues SET status = 'resolved' WHERE status = 'open' AND category IN ('schema', 'sync') AND page_id = ?",
                    (data_source_id,),
                )

    def get_sync_row(self, source_kind: str) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM cw_sync WHERE source_kind = ?", (source_kind,)
            ).fetchone()
        return dict(row) if row else {"source_kind": source_kind}

    def has_any_live_data(self) -> bool:
        with self.connect() as conn:
            cur = conn.execute("SELECT 1 FROM cw_current LIMIT 1").fetchone()
            if cur:
                return True
            ok = conn.execute(
                "SELECT 1 FROM cw_sync WHERE last_ok_at IS NOT NULL LIMIT 1"
            ).fetchone()
            return ok is not None

    def list_dirty_daily_keys(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT daily_key, work_date, project_key, stream_id, input_version, reason, enqueued_at, updated_at
                FROM cw_daily_queue
                WHERE dirty = 1
                ORDER BY work_date ASC, updated_at ASC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_daily_row(self, daily_key: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM cw_daily WHERE daily_key = ?", (daily_key,)
            ).fetchone()
        return dict(row) if row else None

    def compute_daily_for_key(
        self,
        daily_key: str,
        *,
        now: datetime | None = None,
        tz_name: str = TZ_NAME,
    ) -> tuple[dict[str, Any] | None, int]:
        """Compute deterministic CW/1 2.3 daily record for ``daily_key`` from confirmed archive."""
        parts = daily_key.split("|")
        if len(parts) != 3:
            raise ValueError(f"invalid daily_key: {daily_key}")
        work_date, project_key, stream_id = parts
        server_now = now or utc_now()

        with self.connect() as conn:
            q_row = conn.execute(
                "SELECT input_version FROM cw_daily_queue WHERE daily_key = ?",
                (daily_key,),
            ).fetchone()
            input_version = int(q_row["input_version"]) if q_row else 0

            # Exclude any event that has an unresolved conflict page
            events = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT e.*
                    FROM cw_events e
                    WHERE e.work_date = ? AND e.project_key = ? AND e.stream_id = ?
                      AND e.seen_history = 1 AND e.event != 'pulse'
                      AND NOT EXISTS (
                          SELECT 1 FROM cw_event_pages p
                          WHERE p.event_id = e.event_id AND p.conflict_flag = 1
                      )
                    ORDER BY e.seq ASC, e.event_id ASC
                    """,
                    (work_date, project_key, stream_id),
                ).fetchall()
            ]
            if not events:
                return None, input_version

            # Authorized non-frozen task outcomes credited specifically to THIS (work_date, project_key, stream_id)
            task_rows = conn.execute(
                """
                SELECT task_id, terminal_result, result_event_id, frozen
                FROM cw_tasks
                WHERE project_key = ? AND (
                    (result_stream_id = ? AND result_work_date = ?)
                    OR frozen = 1
                )
                """,
                (project_key, stream_id, work_date),
            ).fetchall()

            authorized_outcomes: dict[str, dict[str, Any]] = {}
            frozen_task_ids: set[str] = set()
            for tr in task_rows:
                if tr["frozen"]:
                    frozen_task_ids.add(str(tr["task_id"]))
                elif tr["terminal_result"] in VALID_RESULTS:
                    # Confirm result_event_id is present in history
                    ev_ok = conn.execute(
                        "SELECT 1 FROM cw_events WHERE event_id = ? AND seen_history = 1 LIMIT 1",
                        (tr["result_event_id"],),
                    ).fetchone()
                    if ev_ok:
                        authorized_outcomes[str(tr["task_id"])] = {
                            "terminal_result": tr["terminal_result"],
                            "result_event_id": tr["result_event_id"],
                        }

        record = compute_daily_record(
            work_date=work_date,
            project_key=project_key,
            stream_id=stream_id,
            events=events,
            authorized_task_outcomes=authorized_outcomes,
            frozen_task_ids=frozen_task_ids,
            now=server_now,
            tz_name=tz_name,
        )
        return record, input_version

    def save_daily_sync_result(
        self,
        *,
        record: dict[str, Any],
        input_version: int,
        revision: int,
        notion_page_id: str | None,
        sync_status: str,
        readback_verified: bool,
        last_error: str | None = None,
        clear_dirty_if_unchanged: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        ts = to_business_iso(now or utc_now())
        dkey = record["daily_key"]
        covered_ids_json = json.dumps(record.get("covered_event_ids") or [], ensure_ascii=False)
        covered_ver = int(record.get("covered_max_archive_version") or 0)
        is_fail = sync_status == "failed"

        with self.connect() as conn:
            prev = conn.execute(
                "SELECT fail_count, last_synced_at, notion_page_id FROM cw_daily WHERE daily_key = ?",
                (dkey,),
            ).fetchone()
            prev_fails = int(prev["fail_count"]) if prev else 0
            new_fails = prev_fails + 1 if is_fail else prev_fails
            synced_at = (
                ts
                if (sync_status == "verified" and readback_verified)
                else (prev["last_synced_at"] if prev else None)
            )
            effective_page_id = notion_page_id or (prev["notion_page_id"] if prev else None)

            payload_store = {k: v for k, v in record.items() if k not in {"covered_event_ids"}}
            payload_store["revision"] = revision
            conn.execute(
                """
                INSERT INTO cw_daily(
                    daily_key, work_date, project_key, stream_id, actor, source, summary, day_status,
                    completed_count, failed_count, cancelled_count, event_count, first_at, last_at,
                    refreshed_at, revision, content_hash, rule_version, notion_page_id,
                    input_version, covered_max_archive_version, covered_event_ids_json,
                    sync_status, readback_verified, last_synced_at, last_error, fail_count, content_json
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(daily_key) DO UPDATE SET
                    actor = excluded.actor,
                    source = excluded.source,
                    summary = excluded.summary,
                    day_status = excluded.day_status,
                    completed_count = excluded.completed_count,
                    failed_count = excluded.failed_count,
                    cancelled_count = excluded.cancelled_count,
                    event_count = excluded.event_count,
                    first_at = excluded.first_at,
                    last_at = excluded.last_at,
                    refreshed_at = excluded.refreshed_at,
                    revision = excluded.revision,
                    content_hash = excluded.content_hash,
                    rule_version = excluded.rule_version,
                    notion_page_id = COALESCE(excluded.notion_page_id, cw_daily.notion_page_id),
                    input_version = excluded.input_version,
                    covered_max_archive_version = excluded.covered_max_archive_version,
                    covered_event_ids_json = excluded.covered_event_ids_json,
                    sync_status = excluded.sync_status,
                    readback_verified = excluded.readback_verified,
                    last_synced_at = COALESCE(excluded.last_synced_at, cw_daily.last_synced_at),
                    last_error = excluded.last_error,
                    fail_count = excluded.fail_count,
                    content_json = excluded.content_json
                """,
                (
                    dkey,
                    record["work_date"],
                    record["project_key"],
                    record["stream_id"],
                    record["actor"],
                    record["source"],
                    record["summary"],
                    record["day_status"],
                    int(record["completed_count"]),
                    int(record["failed_count"]),
                    int(record["cancelled_count"]),
                    int(record["event_count"]),
                    record["first_at"],
                    record["last_at"],
                    record["refreshed_at"],
                    int(revision),
                    record["content_hash"],
                    record["rule_version"],
                    effective_page_id,
                    int(input_version),
                    covered_ver,
                    covered_ids_json,
                    sync_status,
                    1 if readback_verified else 0,
                    synced_at,
                    last_error[:240] if last_error else None,
                    new_fails,
                    json.dumps(payload_store, ensure_ascii=False),
                ),
            )
            if clear_dirty_if_unchanged:
                conn.execute(
                    "UPDATE cw_daily_queue SET dirty = 0, updated_at = ? WHERE daily_key = ? AND input_version = ?",
                    (ts, dkey, int(input_version)),
                )
            row = conn.execute("SELECT * FROM cw_daily WHERE daily_key = ?", (dkey,)).fetchone()
        return dict(row) if row else {}

    def clear_dirty_queue_if_unchanged(
        self, daily_key: str, expected_input_version: int, now: datetime | None = None
    ) -> None:
        ts = to_business_iso(now or utc_now())
        with self.connect() as conn:
            conn.execute(
                "UPDATE cw_daily_queue SET dirty = 0, updated_at = ? WHERE daily_key = ? AND input_version = ?",
                (ts, daily_key, int(expected_input_version)),
            )

    def get_archived_event(self, event_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM cw_events WHERE event_id = ?", (event_id,)).fetchone()
        return dict(row) if row else None

    def query_daily_summaries(
        self,
        *,
        work_date: str | None = None,
        project_key: str | None = None,
        stream_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if work_date:
            clauses.append("work_date = ?")
            params.append(work_date)
        if project_key:
            clauses.append("project_key = ?")
            params.append(project_key)
        if stream_id:
            clauses.append("stream_id = ?")
            params.append(stream_id)
        params.append(max(1, min(500, limit)))
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT daily_key, work_date, project_key, stream_id, actor, source, summary, day_status,
                       completed_count, failed_count, cancelled_count, event_count, first_at, last_at,
                       refreshed_at, revision, content_hash, notion_page_id, sync_status,
                       readback_verified, last_synced_at, last_error, fail_count
                FROM cw_daily
                WHERE {" AND ".join(clauses)}
                ORDER BY work_date DESC, last_at DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [dict(r) for r in rows]

    def query_archive_events(
        self,
        *,
        work_date: str | None = None,
        project_key: str | None = None,
        stream_id: str | None = None,
        include_pulse: bool = False,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses = ["seen_history = 1"]
        params: list[Any] = []
        if not include_pulse:
            clauses.append("event != 'pulse'")
        if work_date:
            clauses.append("work_date = ?")
            params.append(work_date)
        if project_key:
            clauses.append("project_key = ?")
            params.append(project_key)
        if stream_id:
            clauses.append("stream_id = ?")
            params.append(stream_id)
        params.append(max(1, min(1000, limit)))
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT event_id, stream_id, seq, source, actor, project_key, event, status, at,
                       work_date, summary, summary_kind, turn_id, task_id, result, parent_stream,
                       source_page_id, archive_version, protected_hold
                FROM cw_events
                WHERE {" AND ".join(clauses)}
                ORDER BY at DESC, seq DESC
                LIMIT ?
                """,
                tuple(params),
            ).fetchall()
        return [dict(r) for r in rows]

    def park_seat(self, stream, event_id):
        # A visual choice for this event only. A racing new event must remain visible.
        with self.connect() as conn:
            changed = conn.execute(
                """INSERT OR REPLACE INTO cw_parked(stream_id,event_id)
                SELECT stream_id,event_id FROM cw_current WHERE stream_id=? AND event_id=?""",
                (stream, event_id),
            )
            return changed.rowcount == 1

    def build_snapshot(
        self,
        *,
        now: datetime | None = None,
        configured: bool = False,
        enabled: bool = True,
        mode: str = "live",
        evidence=None,
    ) -> dict[str, Any]:
        server_now = now or utc_now()
        business_now = server_now.astimezone(BUSINESS_TZ)
        today_date = business_now.date()
        week_start_date = today_date - timedelta(days=today_date.weekday())

        with self.connect() as conn:
            projects_map = {
                row["project_key"]: dict(row)
                for row in conn.execute(
                    "SELECT project_key, display_name, color, dict_version, enabled FROM cw_projects"
                ).fetchall()
            }
            current_rows = [
                dict(row) for row in conn.execute("""SELECT c.*, p.event_id AS parked_eid,
                    CASE WHEN c.event IN ('pulse','wait') THEN
                    (SELECT e.at FROM cw_events e WHERE e.stream_id=c.stream_id
                      AND e.project_key=c.project_key AND e.seq<c.max_seq AND e.event!='pulse'
                      ORDER BY e.seq DESC LIMIT 1) END AS progress_at FROM cw_current c
                    LEFT JOIN cw_parked p ON p.stream_id=c.stream_id AND p.event_id=c.event_id""").fetchall()
            ]
            from . import journal

            for head in current_rows:
                payload = json.loads(head["snapshot_json"])
                head["progress"] = journal.recent(
                    conn, head["project_key"], head["stream_id"], payload.get("turn_id"), head["max_seq"]
                )
            task_rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM cw_tasks WHERE terminal_result = 'completed' AND frozen = 0 AND result_at IS NOT NULL"
                ).fetchall()
            ]
            sync_rows = {
                row["source_kind"]: dict(row)
                for row in conn.execute("SELECT * FROM cw_sync").fetchall()
            }
            issue_rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT fingerprint, page_id, category, error_code, stream_id, event_id, first_seen_at, last_seen_at, occurrences, status "
                    "FROM cw_issues WHERE status = 'open' ORDER BY last_seen_at DESC LIMIT 20"
                ).fetchall()
            ]
            recent_event_rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT event_id, stream_id, source, actor, project_key, event, status, at, summary, result "
                    "FROM cw_events WHERE event != 'pulse' ORDER BY at DESC, seq DESC LIMIT 18"
                ).fetchall()
            ]
            roster_rows = [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM cw_roster WHERE group_name = 'residents' AND enabled = 1 ORDER BY seat_order ASC"
                ).fetchall()
            ]
            role_state_map = {
                row["role_id"]: dict(row)
                for row in conn.execute("SELECT * FROM cw_role_state").fetchall()
            }
            role_tasks_by_role: dict[str, list[dict[str, Any]]] = {}
            for row in conn.execute(
                "SELECT * FROM cw_role_tasks ORDER BY at DESC, seq DESC"
            ).fetchall():
                role_tasks_by_role.setdefault(row["role_id"], []).append(dict(row))

        return self._project_snapshot(
            now=server_now,
            today_date=today_date,
            week_start_date=week_start_date,
            projects_map=projects_map,
            current_rows=current_rows,
            completed_tasks=task_rows,
            sync_rows=sync_rows,
            issue_rows=issue_rows,
            recent_events=recent_event_rows,
            evidence=evidence,
            roster_rows=roster_rows,
            role_state_map=role_state_map,
            role_tasks_by_role=role_tasks_by_role,
            configured=configured,
            enabled=enabled,
            mode=mode,
        )

    def _project_resident_member(
        self,
        *,
        member: dict[str, Any],
        role_state: dict[str, Any] | None,
        tasks: list[dict[str, Any]],
        runners_by_parent: dict[str, list[dict[str, Any]]],
        project_info,
        now: datetime,
        upstream_degraded: bool,
    ) -> dict[str, Any]:
        """Project one fixed Team resident according to CW/1 2.4 Appendix B/C/D."""
        role_id = str(member["role_id"])
        streams: list[str] = (
            list(member["streams"])
            if isinstance(member.get("streams"), list)
            else json.loads(member.get("streams_json") or "[]")
        )
        primary_stream = streams[0] if streams else f"team.{role_id}.slot1"
        connected = bool(role_state and role_state.get("connected"))
        service_paused = bool(member.get("service_paused"))

        lt_raw = role_state.get("last_task_json") if role_state else None
        last_task_obj: dict[str, Any] | None = None
        if isinstance(lt_raw, dict):
            last_task_obj = dict(lt_raw)
        elif isinstance(lt_raw, str) and lt_raw.strip():
            last_task_obj = json.loads(lt_raw)
        if last_task_obj:
            lt_pk = last_task_obj.get("project_key") or "unassigned"
            lt_pname, _ = project_info(lt_pk)
            last_task_obj["project_name"] = lt_pname

        # Collect attached runners across all streams bound to this role
        jobs: list[dict[str, Any]] = []
        for s in streams:
            jobs.extend(runners_by_parent.get(s, []))
        jobs.sort(key=lambda item: (item["last_active_at"], item["job_id"]), reverse=True)

        def age_sec(iso_str: str | None) -> int:
            dt = parse_iso_datetime(iso_str)
            if not dt:
                return OFFLINE_AGE_SECONDS + 1
            return max(
                0, int((now.astimezone(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds())
            )

        working_list: list[tuple[int, dict[str, Any]]] = []
        waiting_list: list[tuple[int, dict[str, Any]]] = []
        silent10_list: list[tuple[int, dict[str, Any]]] = []
        unverified_list: list[tuple[int, dict[str, Any]]] = []

        for t in tasks:
            t_status = str(t.get("status") or "")
            t_event = str(t.get("event") or "")
            seen_age = age_sec(t.get("last_seen_at") or t.get("at"))
            if t_status == "working":
                if upstream_degraded and seen_age >= DATA_DELAY_SECONDS:
                    unverified_list.append((seen_age, t))
                elif seen_age < STANDBY_AGE_SECONDS:
                    working_list.append((seen_age, t))
                elif seen_age < OFFLINE_AGE_SECONDS:
                    silent10_list.append((seen_age, t))
                else:
                    unverified_list.append((seen_age, t))
            elif t_event == "wait" and t_status == "standby":
                w_age = age_sec(t.get("wait_since") or t.get("at"))
                waiting_list.append((w_age, t))

        working_list.sort(key=lambda x: x[0])
        waiting_list.sort(key=lambda x: x[0])
        silent10_list.sort(key=lambda x: x[0])
        unverified_list.sort(key=lambda x: x[0])

        def format_task_detail(t: dict[str, Any], bucket: str, age: int) -> dict[str, Any]:
            pk = t.get("project_key") or "unassigned"
            pname, pcol = project_info(pk)
            ws = t.get("wait_since") or t.get("at")
            return {
                "task_id": t.get("task_id"),
                "stream_id": t.get("stream_id"),
                "project_key": pk,
                "project_name": pname,
                "project_color": pcol,
                "summary": t.get("summary") or "",
                "concrete_summary": t.get("last_concrete_summary")
                or _clean_action_verb(t.get("summary")),
                "event": t.get("event"),
                "status": "working" if bucket == "working" else "standby",
                "light": "red"
                if bucket == "working"
                else ("blue" if bucket in {"waiting", "silent_10m"} else "grey"),
                "bucket": bucket,
                "at": t.get("at"),
                "wait_since": ws if bucket == "waiting" else None,
                "stale_wait": bool(bucket == "waiting" and age >= OFFLINE_AGE_SECONDS),
                "age_seconds": age,
            }

        active_tasks_details = (
            [format_task_detail(t, "working", age) for age, t in working_list]
            + [format_task_detail(t, "waiting", age) for age, t in waiting_list]
            + [format_task_detail(t, "silent_10m", age) for age, t in silent10_list]
        )

        # Default neutral attire for idle/unconnected/unverified residents
        neutral_uniform = "#64748B"
        status = "standby"
        light = "blue"
        reason = "no_task_yet"
        reason_label = "待命"
        explicit_wait = False
        stale_wait = False
        pk = "unassigned"
        p_name = "协作组"
        p_color = neutral_uniform
        spotlight_project_key: str | None = None
        current_task: dict[str, Any] | None = None
        card_primary = "待命"
        card_secondary_prefix = "暂无任务记录"
        card_time_at: str | None = None
        card_time_mode = "none"
        task_summary = "暂无任务记录"
        last_active_at: str | None = None
        age_seconds: int | None = None
        seq = 0
        event_id = f"{primary_stream}:0"
        reported_status = "standby"
        ev_name = "turn_end"
        task_id: str | None = None
        turn_id: str | None = None
        result_val: str | None = None

        if working_list:
            age, t = working_list[0]
            pk = t.get("project_key") or "unassigned"
            p_name, p_color = project_info(pk)
            spotlight_project_key = pk
            status = "working"
            light = "red"
            reason = str(t.get("event") or "activity")
            reason_label = "工作中"
            card_primary = str(t.get("summary") or f"正在处理 {p_name}")
            card_secondary_prefix = p_name
            card_time_at = t.get("at")
            card_time_mode = "updated"
            task_summary = card_primary
            last_active_at = t.get("at")
            age_seconds = age_sec(t.get("at"))
            current_task = active_tasks_details[0]
            primary_stream = t.get("stream_id") or primary_stream
            seq = int(t.get("seq") or 0)
            event_id = str(t.get("event_id") or event_id)
            reported_status = str(t.get("status") or "working")
            ev_name = str(t.get("event") or "activity")
            task_id = t.get("task_id")
            turn_id = t.get("turn_id")
        elif waiting_list:
            w_age, t = waiting_list[0]
            pk = t.get("project_key") or "unassigned"
            p_name, p_color = project_info(pk)
            spotlight_project_key = pk
            status = "standby"
            light = "blue"
            reason = "wait"
            reason_label = "等你确认"
            explicit_wait = True
            stale_wait = w_age >= OFFLINE_AGE_SECONDS
            ws = t.get("wait_since") or t.get("at")
            card_primary = str(t.get("summary") or "等你确认")
            card_secondary_prefix = p_name
            card_time_at = ws
            card_time_mode = "waiting"
            task_summary = card_primary
            last_active_at = ws
            age_seconds = w_age
            current_task = format_task_detail(t, "waiting", w_age)
            primary_stream = t.get("stream_id") or primary_stream
            seq = int(t.get("seq") or 0)
            event_id = str(t.get("event_id") or event_id)
            reported_status = "standby"
            ev_name = "wait"
            task_id = t.get("task_id")
            turn_id = t.get("turn_id")
        elif silent10_list:
            age, t = silent10_list[0]
            pk = t.get("project_key") or "unassigned"
            p_name, p_color = project_info(pk)
            spotlight_project_key = pk
            status = "standby"
            light = "blue"
            reason = "idle_10m"
            reason_label = "暂无新进展"
            act = _clean_action_verb(t.get("last_concrete_summary") or t.get("summary"))
            card_primary = "暂无新进展"
            card_secondary_prefix = f"{p_name} · {act}" if act else p_name
            card_time_at = t.get("at")
            card_time_mode = "ago"
            task_summary = str(t.get("summary") or card_secondary_prefix)
            last_active_at = t.get("at")
            age_seconds = age_sec(t.get("at"))
            current_task = format_task_detail(t, "silent_10m", age)
            primary_stream = t.get("stream_id") or primary_stream
            seq = int(t.get("seq") or 0)
            event_id = str(t.get("event_id") or event_id)
            reported_status = "working"
            ev_name = str(t.get("event") or "activity")
            task_id = t.get("task_id")
            turn_id = t.get("turn_id")
        elif unverified_list:
            age, t = unverified_list[0]
            pk = t.get("project_key") or "unassigned"
            p_name, _ = project_info(pk)
            p_color = neutral_uniform
            spotlight_project_key = None
            status = "standby"
            light = "grey"
            reason = "upstream_degraded" if upstream_degraded else "progress_unverified"
            reason_label = "进度待核实"
            act = _clean_action_verb(t.get("last_concrete_summary") or t.get("summary"))
            card_primary = "进度待核实"
            card_secondary_prefix = f"上次上报{act}" if act else "上次上报进度待核实"
            card_time_at = t.get("at")
            card_time_mode = "ago"
            task_summary = card_secondary_prefix
            last_active_at = t.get("at")
            age_seconds = age_sec(t.get("at"))
            primary_stream = t.get("stream_id") or primary_stream
            seq = int(t.get("seq") or 0)
            event_id = str(t.get("event_id") or event_id)
            reported_status = str(t.get("status") or "working")
            ev_name = str(t.get("event") or "activity")
            task_id = t.get("task_id")
            turn_id = t.get("turn_id")
        elif service_paused:
            status = "standby"
            light = "grey"
            reason = "service_paused"
            reason_label = "暂停服务"
            card_primary = "暂停服务"
            card_secondary_prefix = "保留座位和姓名"
            task_summary = "服务已暂停 · 保留固定席位"
        elif not connected:
            status = "standby"
            light = "grey"
            reason = "not_connected"
            reason_label = "未接入"
            card_primary = "未接入"
            card_secondary_prefix = "保留座位和姓名"
            task_summary = "尚未接入事件上报 · 保留固定席位"
        elif last_task_obj:
            pk = last_task_obj.get("project_key") or "unassigned"
            p_name, _ = project_info(pk)
            p_color = neutral_uniform
            spotlight_project_key = None
            status = "standby"
            light = "blue"
            act = _clean_action_verb(last_task_obj.get("summary"))
            outcome_kind = last_task_obj.get("outcome_kind")
            if outcome_kind == "interrupt":
                reason = "idle_after_interrupt"
                reason_label = "上次中断"
                card_primary = "上次中断"
                card_secondary_prefix = f"上次中断{act}" if act else "上次异常中断"
            elif last_task_obj.get("verified_result"):
                reason = "idle_after_result"
                reason_label = "待命"
                card_primary = "待命"
                res_code = last_task_obj.get("result")
                prefix = (
                    "上次完成"
                    if res_code == "completed"
                    else ("上次失败" if res_code == "failed" else "上次取消")
                )
                card_secondary_prefix = f"{prefix}{act}" if act else f"{prefix}任务"
            else:
                reason = "idle_after_turn"
                reason_label = "待命"
                card_primary = "待命"
                card_secondary_prefix = f"上次处理{act}" if act else "上次处理过任务"
            card_time_at = last_task_obj.get("at")
            card_time_mode = "ago"
            task_summary = card_secondary_prefix
            last_active_at = last_task_obj.get("at")
            age_seconds = age_sec(last_active_at) if last_active_at else None
            primary_stream = last_task_obj.get("stream_id") or primary_stream
            event_id = str(last_task_obj.get("event_id") or event_id)
            task_id = last_task_obj.get("task_id")
            result_val = last_task_obj.get("result")
        else:
            status = "standby"
            light = "blue"
            reason = "no_task_yet"
            reason_label = "待命"
            card_primary = "待命"
            card_secondary_prefix = "暂无任务记录"
            task_summary = "暂无任务记录"

        return {
            "thread_id": primary_stream,
            "role_id": role_id,
            "resident": True,
            "connected": connected,
            "seat_order": int(member.get("seat_order") or 0),
            "position": member.get("position"),
            "streams": streams,
            "seq": seq,
            "event_id": event_id,
            "name": member["name"],
            "role_desc": member.get("role_desc") or member.get("role") or "",
            "group": "residents",
            "group_label": GROUP_LABELS["residents"],
            "source": "team",
            "seat_id": member["seat_id"],
            "registered": True,
            "project_key": pk,
            "project_name": p_name,
            "project_color": p_color,
            "spotlight_project_key": spotlight_project_key,
            "status": status,
            "reported_status": reported_status,
            "event": ev_name,
            "light": light,
            "reason": reason,
            "reason_label": reason_label,
            "explicit_wait": explicit_wait,
            "stale_wait": stale_wait,
            "active_task_count": len(active_tasks_details),
            "current_task": current_task,
            "last_task": last_task_obj,
            "active_tasks": active_tasks_details,
            "card_primary": card_primary,
            "card_secondary_prefix": card_secondary_prefix,
            "card_time_at": card_time_at,
            "card_time_mode": card_time_mode,
            "task_summary": task_summary,
            "summary_kind": "explicit",
            "turn_id": turn_id,
            "task_id": task_id,
            "result": result_val,
            "last_active_at": last_active_at,
            "age_seconds": age_seconds,
            "arrival_id": None,
            "project_path": None,
            "resume_note": None,
            "jobs": jobs,
            "has_active_job": any(j["status"]=="working" for j in jobs),
        }

    def _project_snapshot(
        self,
        *,
        now: datetime,
        today_date: date,
        week_start_date: date,
        projects_map: dict[str, dict[str, Any]],
        current_rows: list[dict[str, Any]],
        completed_tasks: list[dict[str, Any]],
        sync_rows: dict[str, dict[str, Any]],
        issue_rows: list[dict[str, Any]],
        recent_events: list[dict[str, Any]],
        evidence=None,
        roster_rows: list[dict[str, Any]] | None = None,
        role_state_map: dict[str, dict[str, Any]] | None = None,
        role_tasks_by_role: dict[str, list[dict[str, Any]]] | None = None,
        configured: bool,
        enabled: bool,
        mode: str,
    ) -> dict[str, Any]:
        # Sync status & staleness (computed upfront so resident unverified projection can see upstream outage)
        state_sync = sync_rows.get("state") or {}
        hist_sync = sync_rows.get("history") or {}
        state_ok_at = state_sync.get("last_ok_at")
        history_ok_at = hist_sync.get("last_ok_at")
        state_ok_dt = parse_iso_datetime(state_ok_at)
        state_age = (
            (now.astimezone(timezone.utc) - state_ok_dt.astimezone(timezone.utc)).total_seconds()
            if state_ok_dt
            else None
        )
        data_delay = bool(
            mode == "live" and configured and (state_age is None or state_age > DATA_DELAY_SECONDS)
        )
        degraded = bool(state_sync.get("degraded") or hist_sync.get("degraded"))
        stale = bool(data_delay or degraded)

        # Effective enabled Team roster (left-join anchor!)
        effective_roster = (
            list(roster_rows)
            if roster_rows is not None
            else [
                {
                    **m,
                    "resident": 1,
                    "enabled": 1,
                    "service_paused": 0,
                    "streams_json": json.dumps(m["streams"], ensure_ascii=False),
                }
                for m in DEFAULT_TEAM_RESIDENTS
            ]
        )
        eff_role_state = role_state_map or {}
        eff_role_tasks = role_tasks_by_role or {}

        # Separate runner streams from seated/queued primary streams
        runners_by_parent: dict[str, list[dict[str, Any]]] = {}
        orphan_runners: list[dict[str, Any]] = []
        primary_rows: list[tuple[dict[str, Any], dict[str, Any]]] = []
        stream_to_source: dict[str, str] = {}

        for row in current_rows:
            snap = (
                json.loads(row["snapshot_json"])
                if isinstance(row.get("snapshot_json"), str)
                else dict(row)
            )
            snap["progress_at"]=row.get("progress_at")
            stream_to_source[row["stream_id"]] = snap["source"]
            if snap["source"] == "runner":
                eff = presence.project(snap,now,evidence)
                job_entry = {
                    **presence.public(eff),
                    "job_id": snap["stream_id"],
                    "name": snap["actor"],
                    "parent_stream": snap.get("parent_stream"),
                    "project_key": snap["project_key"],
                    "status": eff["effective_status"],
                    "reported_status": snap["status"],
                    "light": eff["light"],
                    "reason": eff["reason"],
                    "reason_label": "进度未知"
                    if eff["reason"] == "timeout"
                    else eff["reason_label"],
                    "stale_progress": eff["reason"] in {"timeout","progress_unverified","idle_10m","wake_unverified"},
                    "summary": snap["summary"],
                    "task_id": snap.get("task_id"),
                    "result": snap.get("result"),
                    "last_active_at": snap["at"],
                    "age_seconds": eff["age_seconds"],
                }
                parent_id = snap.get("parent_stream")
                if parent_id:
                    runners_by_parent.setdefault(parent_id, []).append(job_entry)
                else:
                    orphan_runners.append(job_entry)
            else:
                primary_rows.append((row, snap))

        def project_info(key: str) -> tuple[str, str]:
            info = projects_map.get(key)
            if info:
                return info["display_name"], info["color"]
            if key == "unassigned":
                return "未归属项目", "#7E8B97"
            return key, deterministic_project_color(key)

        dynamic_workstations: list[dict[str, Any]] = []
        resident_workstations: list[dict[str, Any]] = []
        queues: dict[str, list[dict[str, Any]]] = {"codex": [], "antigravity": [], "claude": [], "agent": []}

        # Tracking stats
        group_stats: dict[str, dict[str, Any]] = {
            item["group"]: {
                "group": item["group"],
                "label": item["label"],
                "active": 0,
                "standby": 0,
                "offline": 0,
                "completed_today": 0,
                "completed_week": 0,
            }
            for item in GROUP_META
        }
        project_stats: dict[str, dict[str, Any]] = {}

        def ensure_project_stat(pk: str) -> dict[str, Any]:
            if pk not in project_stats:
                dname, col = project_info(pk)
                project_stats[pk] = {
                    "project_key": pk,
                    "display_name": dname,
                    "color": col,
                    "active": 0,
                    "standby": 0,
                    "offline": 0,
                    "completed_today": 0,
                    "completed_week": 0,
                    "unassigned": pk == "unassigned",
                }
            return project_stats[pk]

        # 1. Left-join fixed Team residents (ALWAYS seated in fixed seat_order, NEVER in queues.agent!)
        resident_total = 0
        resident_busy = 0
        resident_waiting = 0
        for member in effective_roster:
            if not member.get("enabled", 1) or not member.get("resident", 1):
                continue
            rid = str(member["role_id"])
            res_item = self._project_resident_member(
                member=member,
                role_state=eff_role_state.get(rid),
                tasks=eff_role_tasks.get(rid, []),
                runners_by_parent=runners_by_parent,
                project_info=project_info,
                now=now,
                upstream_degraded=degraded,
            )
            resident_workstations.append(res_item)
            resident_total += 1
            if res_item["status"] == "working":
                resident_busy += 1
                group_stats["residents"]["active"] += 1
                if res_item["spotlight_project_key"]:
                    ensure_project_stat(res_item["spotlight_project_key"])["active"] += 1
            elif res_item["current_task"] is not None:
                # Explicitly waiting or idle_10m on an active task
                if res_item["explicit_wait"]:
                    resident_waiting += 1
                group_stats["residents"]["standby"] += 1
                if res_item["spotlight_project_key"]:
                    ensure_project_stat(res_item["spotlight_project_key"])["standby"] += 1
            # Idle / unconnected / progress_unverified residents do NOT inflate working/project active stats!

        # 2. Project dynamic Codex, Antigravity, independent extensions, and unregistered bots
        for row, snap in primary_rows:
            source = snap["source"]
            # Skip any stream belonging to a registered fixed Team resident (already projected via left-join!)
            matched_resident = _match_team_seat_from_roster(
                effective_roster, snap["stream_id"], snap["actor"]
            )
            if matched_resident is not None and (
                snap["stream_id"] in json.loads(matched_resident.get("streams_json") or "[]")
            ):
                continue

            eff = presence.project(snap,now,evidence)
            group = source_to_group(source)
            pk = snap.get("project_key") or "unassigned"
            p_name, p_color = project_info(pk)

            seat_id: str | None = None
            registered = True
            if source == "team":
                seat_id, registered = (
                    None,
                    False,
                )  # Unregistered Team bot -> grey placeholder in queues.agent
            elif source == "work":
                seat_id, registered = match_independent_seat(
                    source, snap["stream_id"], snap["actor"]
                )

            jobs = sorted(
                runners_by_parent.get(snap["stream_id"], []),
                key=lambda item: (item["last_active_at"], item["job_id"]),
                reverse=True,
            )

            # CW/1 Section C: unregistered bot displays grey placeholder and is NOT counted as active
            counts_as_active = registered or source in {"codex", "antigravity","claude"}
            effective_status = eff["effective_status"] if counts_as_active else "offline"
            light = eff["light"] if counts_as_active else "grey"
            reason = eff["reason"] if counts_as_active else "unregistered_bot"
            reason_label = eff["reason_label"] if counts_as_active else "未登记 Bot（灰色占位）"

            item = {
                **presence.public(eff),
                "thread_id": snap["stream_id"],
                "role_id": None,
                "resident": False,
                "seq": snap["seq"],
                "event_id": snap["event_id"],
                "name": snap["actor"],
                "group": group,
                "group_label": GROUP_LABELS[group],
                "source": source,
                "seat_id": seat_id,
                "registered": registered,
                "project_key": pk,
                "project_name": p_name,
                "project_color": p_color,
                "spotlight_project_key": pk if effective_status in {"working", "standby"} else None,
                "status": effective_status,
                "reported_status": snap["status"],
                "event": snap["event"],
                "light": light,
                "reason": reason,
                "reason_label": reason_label,
                "explicit_wait": eff["explicit_wait"] if counts_as_active else False,
                "task_summary": snap["summary"],
                "summary_kind": snap["summary_kind"],
                "turn_id": snap.get("turn_id"),
                "task_id": snap.get("task_id"),
                "result": snap.get("result"),
                "last_active_at": snap["at"],
                "age_seconds": eff["age_seconds"],
                "arrival_id": row.get("arrival_id"),
                "project_path": None,
                "resume_note": snap.get("resume_note"),
                "jobs": jobs,
                "has_active_job": any(j["status"]=="working" for j in jobs),
            }

            item["progress"] = row.get("progress")
            # Stale desks move out of the 3D view without changing execution state.
            # A fresh observation can keep a long task visible even with no new CW/1 event.
            last_signal = parse_iso_datetime(eff.get("last_observed_at")) or now - timedelta(days=1)
            can_park = reason == "progress_unverified" and not item["has_active_job"] and not eff.get("wake_at")
            parked = can_park and (
                row.get("parked_eid") == snap["event_id"]
                or (eff["age_seconds"] >= 7200 and (now - last_signal).total_seconds() >= 7200)
            )
            item["parked"] = parked
            item["can_park"] = can_park and not parked
            pstat = ensure_project_stat(pk)
            if parked:
                queues[source_to_queue(source)].append(item)
                group_stats[group]["standby"] += 1
                pstat["standby"] += 1
            elif effective_status in {"working", "standby"}:
                dynamic_workstations.append(item)
                if effective_status == "working":
                    group_stats[group]["active"] += 1
                    pstat["active"] += 1
                else:
                    group_stats[group]["standby"] += 1
                    pstat["standby"] += 1
            else:
                queues[source_to_queue(source)].append(item)
                group_stats[group]["offline"] += 1
                pstat["offline"] += 1

        # Dynamic desks sorted deterministically; fixed residents NEVER re-sorted by activity!
        dynamic_workstations.sort(
            key=lambda x: (
                0 if x["status"] == "working" else 1,
                -(
                    parse_iso_datetime(x["last_active_at"]).timestamp()
                    if parse_iso_datetime(x["last_active_at"])
                    else 0
                ),
                x["thread_id"],
            )
        )
        workstations = dynamic_workstations + resident_workstations

        # Queues: last_active_at DESC, stable tie-break by thread_id ASC
        for q_key in queues:
            queues[q_key].sort(
                key=lambda x: (
                    -(
                        parse_iso_datetime(x["last_active_at"]).timestamp()
                        if parse_iso_datetime(x["last_active_at"])
                        else 0
                    ),
                    x["thread_id"],
                )
            )

        # Official completion statistics from confirmed history task keys (UTC, Monday week start)
        today_completed = 0
        week_completed = 0
        for task in completed_tasks:
            r_dt = parse_iso_datetime(task.get("result_at"))
            if not r_dt:
                continue
            r_date = r_dt.astimezone(BUSINESS_TZ).date()
            in_today = r_date == today_date
            in_week = week_start_date <= r_date < week_start_date + timedelta(days=7)
            if not (in_today or in_week):
                continue
            pk = task.get("project_key") or "unassigned"
            pstat = ensure_project_stat(pk)
            owner_stream = task.get("owner_stream") or ""
            owner_src = stream_to_source.get(owner_stream) or owner_stream.split(".", 1)[0]
            grp = source_to_group(owner_src if owner_src in VALID_SOURCES else "work")
            if in_today:
                today_completed += 1
                pstat["completed_today"] += 1
                group_stats[grp]["completed_today"] += 1
            if in_week:
                week_completed += 1
                pstat["completed_week"] += 1
                group_stats[grp]["completed_week"] += 1

        # Sort projects: assigned with activity/completions first, unassigned last
        by_project = sorted(
            project_stats.values(),
            key=lambda p: (
                1 if p["unassigned"] else 0,
                -(p["active"] + p["standby"]),
                -p["completed_week"],
                p["project_key"],
            ),
        )

        # Separate counts cleanly (Appendix D):
        # active_threads = busy working desks + busy residents (never idle residents)
        # standby_threads = dynamic standby desks + residents actively waiting/idle_10m
        active_threads = sum(1 for w in workstations if w["status"] == "working")
        standby_threads = sum(
            1
            for w in workstations
            if w["status"] == "standby"
            and (not w.get("resident") or w.get("current_task") is not None)
        )
        waiting_threads = sum(1 for w in workstations if w.get("explicit_wait"))

        parked_count = sum(1 for q in queues.values() for w in q if w.get("parked"))
        formatted_recent = []
        for ev in recent_events:
            p_name, p_color = project_info(ev.get("project_key") or "unassigned")
            formatted_recent.append(
                {
                    "event_id": ev["event_id"],
                    "thread_id": ev["stream_id"],
                    "actor": ev["actor"],
                    "source": ev["source"],
                    "group": source_to_group(ev["source"]),
                    "project_key": ev["project_key"],
                    "project_name": p_name,
                    "project_color": p_color,
                    "event": ev["event"],
                    "status": ev["status"],
                    "at": ev["at"],
                    "summary": ev["summary"],
                    "result": ev.get("result"),
                }
            )

        team_roster_payload = [
            {
                "role_id": m["role_id"],
                "seat_id": m["seat_id"],
                "name": m["name"],
                "role": m.get("role_desc") or m.get("role") or "",
                "avatar": m.get("avatar") or m["name"][:2],
                "position": m["position"],
                "seat_order": int(m.get("seat_order") or 0),
                "resident": bool(m.get("resident", 1)),
                "enabled": bool(m.get("enabled", 1)),
                "streams": m["streams"]
                if isinstance(m.get("streams"), list)
                else json.loads(m.get("streams_json") or "[]"),
            }
            for m in effective_roster
            if m.get("enabled", 1)
        ]

        return {
            "schema_version": CW_SCHEMA_VERSION,
            "server_time": to_business_iso(now),
            "workstations": workstations,
            "queues": queues,
            "orphan_runners": orphan_runners,
            "stats": {
                "today_completed": today_completed,
                "week_completed": week_completed,
                "active_threads": active_threads,
                "standby_threads": standby_threads + parked_count,
                "waiting_threads": waiting_threads,
                "sleeping_threads": sum(w["reason"] in ("scheduled_sleep","wake_pending") for w in workstations),
                "unverified_threads": parked_count + sum(w["reason"] in ("progress_unverified","wake_unverified") for w in workstations),
                "parked_threads": parked_count,
                "resident_total": resident_total,
                "resident_busy": resident_busy,
                "resident_waiting": resident_waiting,
                "offline_threads": sum(len(v) for v in queues.values()) - parked_count,
                "retention_days": RETENTION_DAYS,
                "by_project": by_project,
                "by_group": list(group_stats.values()),
            },
            "sync": {
                "mode": mode,
                "configured": configured,
                "enabled": enabled,
                "state_ok_at": state_ok_at,
                "history_ok_at": history_ok_at,
                "state_age_seconds": int(state_age) if state_age is not None else None,
                "stale": stale,
                "degraded": degraded,
                "data_delay": data_delay,
                "state_error": state_sync.get("last_error"),
                "history_error": hist_sync.get("last_error"),
                "duplicate_count": int(
                    (state_sync.get("duplicate_count") or 0)
                    + (hist_sync.get("duplicate_count") or 0)
                ),
                "conflict_count": int(
                    (state_sync.get("conflict_count") or 0) + (hist_sync.get("conflict_count") or 0)
                ),
                "issues": issue_rows,
            },
            "projects": [
                {
                    "project_key": k,
                    "display_name": v["display_name"],
                    "color": v["color"],
                    "enabled": bool(v.get("enabled", 1)),
                }
                for k, v in projects_map.items()
            ],
            "roster": {
                "team": team_roster_payload,
                "independent": list(INDEPENDENT_ROSTER),
            },
            "recent_events": formatted_recent,
        }
