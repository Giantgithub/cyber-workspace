"""Deterministic CW/1 2.3 daily work summary aggregator, Chinese text builder, and Notion codec.

No LLM is invoked. All statistics come strictly from structured, history-confirmed,
non-conflicting CW/1 events and authorized task responsibility records.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .settings import TZ_NAME

DAILY_RULE_VERSION = "cw-daily/2.3.2"
DAILY_SUMMARY_MAX_CHARS = 160

CW_EVENT_SELECT_OPTIONS: dict[str, tuple[str, ...]] = {
    "source": ("codex", "antigravity", "claude", "agent", "team", "dot", "work", "runner"),
    "event": (
        "start",
        "activity",
        "pulse",
        "wait",
        "turn_end",
        "interrupt",
        "checkout",
        "task_result",
    ),
    "status": ("working", "standby", "offline"),
    "summary_kind": ("explicit", "rule", "fallback"),
    "result": ("completed", "failed", "cancelled"),
}

CW_DAILY_PROPERTIES: dict[str, str] = {
    "daily_key": "title",
    "work_date": "date",
    "project_key": "rich_text",
    "stream_id": "rich_text",
    "actor": "rich_text",
    "source": "select",
    "summary": "rich_text",
    "day_status": "select",
    "completed_count": "number",
    "failed_count": "number",
    "cancelled_count": "number",
    "event_count": "number",
    "first_at": "date",
    "last_at": "date",
    "refreshed_at": "date",
    "revision": "number",
    "content_hash": "rich_text",
}

VALID_DAY_STATUSES: tuple[str, ...] = (
    "in_progress",
    "waiting",
    "completed",
    "failed",
    "cancelled",
    "mixed",
    "unknown",
)

CW_DAILY_SELECT_OPTIONS: dict[str, tuple[str, ...]] = {
    "source": CW_EVENT_SELECT_OPTIONS["source"],
    "day_status": VALID_DAY_STATUSES,
}

DAILY_HASH_FIELDS: tuple[str, ...] = (
    "daily_key",
    "work_date",
    "project_key",
    "stream_id",
    "actor",
    "source",
    "summary",
    "day_status",
    "completed_count",
    "failed_count",
    "cancelled_count",
    "event_count",
    "first_at",
    "last_at",
)

_SUMMARY_KIND_RANK = {"explicit": 0, "rule": 1, "fallback": 2}

# Generic lifecycle / boilerplate phrases that carry no concrete task action.
_GENERIC_PHRASES = {
    "开工",
    "上工",
    "入座上工",
    "开始工作",
    "开始任务",
    "开始执行",
    "开始处理",
    "恢复执行",
    "继续执行",
    "继续工作",
    "工作中",
    "推进中",
    "处理中",
    "运行中",
    "后台步骤仍在运行",
    "后台步骤运行中",
    "本轮已停止等待下一步",
    "等待中",
    "等待确认",
    "等你确认",
    "待命",
    "暂停",
    "本轮结束",
    "已结束",
    "停止",
    "已停止",
    "本轮中断",
    "已中断",
    "签退",
    "已签退",
    "签退离座",
    "完工签退",
    "离线",
    "已离线",
    "状态说明已脱敏（检测到敏感片段）",
}

_GENERIC_TEMPLATE_PATTERNS = (
    re.compile(r"^(?:当前)?(?:正在)?处理.+?的工作请求$"),
    re.compile(r"^收到.+?的新请求$"),
    re.compile(r"^本轮已停止(?:[，,]\s*等待下一步)?$"),
    re.compile(r"^后台步骤仍在运行$"),
)

_GENERIC_PREFIX_RE = re.compile(
    r"^(?:当前正在|正在|当前正|目前正在|已开始|开始(?:进行|执行)?|继续(?:进行|执行)?|恢复(?:进行|执行)?)\s*"
)
_TRAILING_PUNCT_RE = re.compile(r"[。；;，,！!？?\s]+$")
_WHITESPACE_RE = re.compile(r"\s+")
_WAIT_TEMPLATE_RE = re.compile(
    r"^(?:等待|等你|待)(?:用户|你|老板|人工)?(?:确认|审批|授权|回复|指示)[:：]?\s*"
)
_SAFE_CUT_CHARS = set("，,；;。、：: ")
_NEGATION_OR_NUM_GUARD = re.compile(r"(?:\d+|[A-Za-z0-9.%+-]+|[未不无非没别莫])")


def resolve_tz(tz_name: str = TZ_NAME):
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


def parse_iso_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    raw = value.strip()
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt


def normalize_business_minute(value: str | datetime, tz_name: str = TZ_NAME) -> str:
    """Normalize an ISO timestamp into business timezone at minute precision."""
    tz = resolve_tz(tz_name)
    dt = value if isinstance(value, datetime) else parse_iso_dt(value)
    if dt is None:
        return str(value or "")
    local = dt.astimezone(tz).replace(second=0, microsecond=0)
    return local.isoformat(timespec="minutes")


def work_date_from_iso(value: str | datetime, tz_name: str = TZ_NAME) -> str:
    tz = resolve_tz(tz_name)
    dt = value if isinstance(value, datetime) else parse_iso_dt(value)
    if dt is None:
        raise ValueError("invalid timestamp")
    return dt.astimezone(tz).date().isoformat()


def make_daily_key(work_date: str, project_key: str, stream_id: str) -> str:
    if "|" in project_key or "|" in stream_id or "|" in work_date:
        raise ValueError("daily_key components must not contain '|'")
    return f"{work_date}|{project_key}|{stream_id}"


def compute_daily_content_hash(record: dict[str, Any], tz_name: str = TZ_NAME) -> str:
    """Compute canonical SHA-256 over the 14 business fields (CW/1 2.3 Section 4)."""
    canonical = {
        "daily_key": str(record["daily_key"]),
        "work_date": str(record["work_date"]),
        "project_key": str(record["project_key"]),
        "stream_id": str(record["stream_id"]),
        "actor": str(record["actor"]),
        "source": str(record["source"]),
        "summary": str(record["summary"]),
        "day_status": str(record["day_status"]),
        "completed_count": int(record["completed_count"]),
        "failed_count": int(record["failed_count"]),
        "cancelled_count": int(record["cancelled_count"]),
        "event_count": int(record["event_count"]),
        "first_at": normalize_business_minute(record["first_at"], tz_name=tz_name),
        "last_at": normalize_business_minute(record["last_at"], tz_name=tz_name),
    }
    encoded = json.dumps(
        canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _clean_phrase(text: str) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", (text or "").strip())
    cleaned = _TRAILING_PUNCT_RE.sub("", cleaned)
    return cleaned


def _is_generic_phrase(phrase: str) -> bool:
    if not phrase:
        return True
    cleaned = _clean_phrase(phrase)
    compact = re.sub(r"[\s，,。；;：:·\-—]+", "", cleaned)
    if compact in _GENERIC_PHRASES:
        return True
    if any(pat.fullmatch(cleaned) for pat in _GENERIC_TEMPLATE_PATTERNS):
        return True
    if len(compact) <= 4 and compact in {
        "开工了",
        "已开工",
        "在工作",
        "待确认",
        "已完成",
        "结束了",
        "已停止",
    }:
        return True
    return False


def _normalize_action_phrase(phrase: str) -> str:
    text = _clean_phrase(phrase)
    # Strip present-progressive "正在/当前正在" so yesterday's progress does not read as live-running
    stripped = _GENERIC_PREFIX_RE.sub("", text).strip()
    if stripped and not _is_generic_phrase(stripped):
        return stripped
    return text


def _safe_truncate_cn(text: str, max_len: int) -> str:
    """Truncate text cleanly to <= max_len Unicode chars without cutting numbers/units/negations."""
    if max_len <= 0:
        return ""
    if len(text) <= max_len:
        return text
    if max_len <= 2:
        return text[:max_len]

    budget = max_len - 1  # reserve 1 char for '…'
    candidate = text[:budget]

    # Prefer cutting at natural punctuation if it keeps at least 60% of budget
    for idx in range(len(candidate) - 1, int(budget * 0.6), -1):
        if candidate[idx] in _SAFE_CUT_CHARS:
            candidate = candidate[:idx].rstrip("，,；;：:、 ")
            return candidate + "…"

    # Avoid splitting inside an ASCII token/number or ending right on a bare negation char
    while len(candidate) > 1:
        tail = candidate[-1]
        next_ch = text[len(candidate)] if len(candidate) < len(text) else ""
        if tail.isalnum() and next_ch.isalnum():
            candidate = candidate[:-1]
            continue
        if tail in {".", "%", "-", "/", "未", "不", "无", "非", "没"}:
            candidate = candidate[:-1]
            continue
        break
    return candidate.rstrip("，,；;：:、 ") + "…"


def build_daily_summary_text(
    events: list[dict[str, Any]],
    *,
    day_status: str,
    completed_count: int,
    failed_count: int,
    cancelled_count: int,
    unresolved_waits: list[str],
) -> str:
    """Deterministic Chinese summary (1..160 Unicode chars) with zero LLM calls."""
    # Group non-wait concrete actions by priority (explicit > rule > fallback) while keeping chronological order.
    concrete_candidates: list[tuple[int, int, str, str]] = []  # (kind_rank, seq, norm_key, phrase)
    for ev in events:
        ev_type = ev.get("event")
        if ev_type == "wait":
            continue
        raw_text = _clean_phrase(str(ev.get("summary") or ""))
        if _is_generic_phrase(raw_text):
            continue
        phrase = _normalize_action_phrase(raw_text)
        if _is_generic_phrase(phrase):
            continue
        rank = _SUMMARY_KIND_RANK.get(str(ev.get("summary_kind") or "fallback"), 2)
        norm_key = re.sub(r"[\s，,。；;：:]+", "", phrase).lower()
        concrete_candidates.append((rank, int(ev.get("seq") or 0), norm_key, phrase))

    selected_actions: list[str] = []
    if concrete_candidates:
        best_rank = min(item[0] for item in concrete_candidates)
        # Prefer highest-priority concrete kinds; fall back to all concrete if only one exists
        preferred = [item for item in concrete_candidates if item[0] <= best_rank + 1]
        # Deduplicate by normalized key keeping the latest phrasing, then order chronologically
        latest_by_key: dict[str, tuple[int, str]] = {}
        for _, seq, norm_key, phrase in preferred:
            latest_by_key[norm_key] = (seq, phrase)
        ordered = [phrase for _, phrase in sorted(latest_by_key.values(), key=lambda x: x[0])]
        # Keep the latest concrete action; if multiple distinct actions occurred, keep up to 2 in order
        if len(ordered) == 1:
            selected_actions = ordered
        else:
            selected_actions = ordered[-2:]

    # Build result clause strictly from verified structured counts
    count_parts: list[str] = []
    if completed_count > 0:
        count_parts.append(f"{completed_count}项已完成")
    if failed_count > 0:
        count_parts.append(f"{failed_count}项失败")
    if cancelled_count > 0:
        count_parts.append(f"{cancelled_count}项已取消")
    result_clause = "、".join(count_parts)

    # Deduplicate unresolved wait items
    wait_clause = ""
    dedup_waits: list[str] = []
    seen_wait_keys: set[str] = set()
    for w in unresolved_waits:
        cleaned = _clean_phrase(w)
        if not cleaned:
            continue
        key = re.sub(r"[\s，,。；;：:]+", "", _WAIT_TEMPLATE_RE.sub("", cleaned)).lower()
        if key and key not in seen_wait_keys:
            seen_wait_keys.add(key)
            dedup_waits.append(cleaned)
    if dedup_waits:
        latest_wait = dedup_waits[-1]
        if _is_generic_phrase(latest_wait):
            wait_clause = "待确认事项未解决"
        elif latest_wait.startswith(("等待", "等你", "待")):
            wait_clause = latest_wait
        else:
            wait_clause = f"待确认：{latest_wait}"

    # Fallback wording when no concrete work action was reported
    if not selected_actions:
        event_types = {str(ev.get("event") or "") for ev in events}
        if event_types == {"checkout"}:
            base = "本轮已结束，结果待核验"
        else:
            base = "有工作记录，具体进度未上报"
        parts = [base]
        if result_clause:
            parts.append(result_clause)
        if wait_clause:
            parts.append(wait_clause)
        combined = "；".join(parts) + "。"
        return _safe_truncate_cn(combined, DAILY_SUMMARY_MAX_CHARS)

    # Combine with strict priority: preserve result_clause and wait_clause first!
    suffix_parts = [p for p in (result_clause, wait_clause) if p]
    suffix = ("；" + "；".join(suffix_parts)) if suffix_parts else ""
    ending = "。"

    action_text = "；".join(selected_actions)
    full = f"{action_text}{suffix}{ending}"
    if len(full) <= DAILY_SUMMARY_MAX_CHARS:
        return full

    # If 2 actions overflow, try keeping only the latest action first
    if len(selected_actions) > 1:
        single = f"{selected_actions[-1]}{suffix}{ending}"
        if len(single) <= DAILY_SUMMARY_MAX_CHARS:
            return single
        action_text = selected_actions[-1]

    # Reserve exact room for suffix + ending so numbers/results/waiting items are preserved intact
    reserved = len(suffix) + len(ending)
    avail_for_action = DAILY_SUMMARY_MAX_CHARS - reserved
    if avail_for_action >= 12:
        short_action = _safe_truncate_cn(action_text, avail_for_action)
        return f"{short_action}{suffix}{ending}"

    # Extreme edge case: very long wait_clause + result_clause
    if result_clause and wait_clause:
        res_prefix = f"{result_clause}；"
        avail_wait = DAILY_SUMMARY_MAX_CHARS - len(res_prefix) - len(ending)
        return f"{res_prefix}{_safe_truncate_cn(wait_clause, avail_wait)}{ending}"
    return _safe_truncate_cn(f"{action_text}{suffix}{ending}", DAILY_SUMMARY_MAX_CHARS)


def compute_daily_record(
    *,
    work_date: str,
    project_key: str,
    stream_id: str,
    events: list[dict[str, Any]],
    authorized_task_outcomes: dict[str, dict[str, Any]],
    frozen_task_ids: set[str],
    now: datetime,
    tz_name: str = TZ_NAME,
) -> dict[str, Any] | None:
    """Aggregate one `(work_date, project_key, stream_id)` group into a CW/1 2.3 daily row.

    ``events`` must already be filtered to confirmed history (`seen_history=1`), non-pulse,
    and conflict-free rows for this key; we still enforce defensive filtering & seq ordering here.
    ``authorized_task_outcomes`` maps ``task_id`` -> ``{terminal_result, result_event_id}`` for
    tasks whose official outcome belongs to THIS ``(work_date, project_key, stream_id)``.
    """
    dedup: dict[str, dict[str, Any]] = {}
    for ev in events:
        if ev.get("event") == "pulse":
            continue
        if not ev.get("seen_history"):
            continue
        eid = str(ev.get("event_id") or "")
        if eid and eid not in dedup:
            dedup[eid] = ev

    if not dedup:
        return None

    ordered = sorted(dedup.values(), key=lambda e: (int(e["seq"]), str(e["event_id"])))
    event_count = len(ordered)
    last_ev = ordered[-1]
    actor = str(last_ev["actor"])
    source = str(last_ev["source"])

    # Compute earliest/latest event timestamps normalized to business timezone minutes
    parsed_dts = [dt for dt in (parse_iso_dt(e.get("at")) for e in ordered) if dt is not None]
    if parsed_dts:
        first_at = normalize_business_minute(min(parsed_dts), tz_name=tz_name)
        last_at = normalize_business_minute(max(parsed_dts), tz_name=tz_name)
    else:
        first_at = normalize_business_minute(ordered[0]["at"], tz_name=tz_name)
        last_at = normalize_business_minute(ordered[-1]["at"], tz_name=tz_name)

    # Counts strictly from authorized, non-frozen task outcomes assigned to this (date, project, stream)
    completed_count = sum(
        1 for t in authorized_task_outcomes.values() if t.get("terminal_result") == "completed"
    )
    failed_count = sum(
        1 for t in authorized_task_outcomes.values() if t.get("terminal_result") == "failed"
    )
    cancelled_count = sum(
        1 for t in authorized_task_outcomes.values() if t.get("terminal_result") == "cancelled"
    )

    # Map turn_id -> task_id when the same turn unambiguously belongs to one task
    turn_tasks: dict[str, set[str]] = {}
    for ev in ordered:
        tid = ev.get("task_id")
        turn_id = ev.get("turn_id")
        if tid and turn_id:
            turn_tasks.setdefault(str(turn_id), set()).add(str(tid))

    has_any_task_unit = any(bool(ev.get("task_id")) for ev in ordered)

    units: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for ev in ordered:
        tid = ev.get("task_id")
        turn_id = ev.get("turn_id")
        ev_type = str(ev.get("event") or "")
        if tid:
            ukey = ("task", str(tid))
        elif turn_id and len(turn_tasks.get(str(turn_id), ())) == 1:
            only_task = next(iter(turn_tasks[str(turn_id)]))
            ukey = ("task", only_task)
        elif turn_id:
            ukey = ("turn", str(turn_id))
        else:
            # Bare session-level lifecycle events without task_id/turn_id do not fabricate a
            # conflicting phantom unit when explicit task units exist on the same stream/day.
            if has_any_task_unit and ev_type in {"start", "checkout", "turn_end"}:
                continue
            ukey = ("unscoped", "")
        units.setdefault(ukey, []).append(ev)

    if not units:
        units[("unscoped", "")] = ordered

    unit_statuses: set[str] = set()
    unresolved_waits: list[str] = []

    for (ukind, uid), u_events in units.items():
        if ukind == "task":
            if uid in frozen_task_ids:
                unit_statuses.add("unknown")
                continue
            auth_outcome = authorized_task_outcomes.get(uid)
            if auth_outcome and auth_outcome.get("terminal_result") in {
                "completed",
                "failed",
                "cancelled",
            }:
                # Terminal outcome is NOT overwritten by subsequent ordinary stops (turn_end/checkout/interrupt)
                unit_statuses.add(str(auth_outcome["terminal_result"]))
                continue

        # No authorized terminal outcome for this unit: inspect the last event in seq order
        u_last = u_events[-1]
        u_ev_type = str(u_last.get("event") or "")
        if u_ev_type in {"start", "activity"}:
            unit_statuses.add("in_progress")
        elif u_ev_type == "wait":
            unit_statuses.add("waiting")
            unresolved_waits.append(str(u_last.get("summary") or ""))
        else:
            # turn_end, checkout, interrupt, or unauthorized/unregistered task_result -> unknown
            unit_statuses.add("unknown")

    if not unit_statuses:
        day_status = "unknown"
    elif len(unit_statuses) == 1:
        day_status = next(iter(unit_statuses))
    else:
        day_status = "mixed"

    summary = build_daily_summary_text(
        ordered,
        day_status=day_status,
        completed_count=completed_count,
        failed_count=failed_count,
        cancelled_count=cancelled_count,
        unresolved_waits=unresolved_waits,
    )

    daily_key = make_daily_key(work_date, project_key, stream_id)
    refreshed_at = normalize_business_minute(now, tz_name=tz_name)
    record: dict[str, Any] = {
        "daily_key": daily_key,
        "work_date": work_date,
        "project_key": project_key,
        "stream_id": stream_id,
        "actor": actor,
        "source": source,
        "summary": summary,
        "day_status": day_status,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "cancelled_count": cancelled_count,
        "event_count": event_count,
        "first_at": first_at,
        "last_at": last_at,
        "refreshed_at": refreshed_at,
        "revision": 1,
        "rule_version": DAILY_RULE_VERSION,
        "covered_event_ids": [str(e["event_id"]) for e in ordered],
        "covered_max_archive_version": max(int(e.get("archive_version") or 0) for e in ordered),
    }
    record["content_hash"] = compute_daily_content_hash(record, tz_name=tz_name)
    return record


def encode_daily_notion_properties(record: dict[str, Any]) -> dict[str, Any]:
    """Encode a CW/1 2.3 daily record into Notion API v2026-12-01 page properties."""

    def rt(val: str) -> dict[str, Any]:
        return {"rich_text": [{"type": "text", "text": {"content": val}}] if val else []}

    return {
        "daily_key": {"title": [{"type": "text", "text": {"content": str(record["daily_key"])}}]},
        "work_date": {"date": {"start": str(record["work_date"])}},
        "project_key": rt(str(record["project_key"])),
        "stream_id": rt(str(record["stream_id"])),
        "actor": rt(str(record["actor"])),
        "source": {"select": {"name": str(record["source"])}},
        "summary": rt(str(record["summary"])[:DAILY_SUMMARY_MAX_CHARS]),
        "day_status": {"select": {"name": str(record["day_status"])}},
        "completed_count": {"number": int(record["completed_count"])},
        "failed_count": {"number": int(record["failed_count"])},
        "cancelled_count": {"number": int(record["cancelled_count"])},
        "event_count": {"number": int(record["event_count"])},
        "first_at": {"date": {"start": str(record["first_at"])}},
        "last_at": {"date": {"start": str(record["last_at"])}},
        "refreshed_at": {"date": {"start": str(record["refreshed_at"])}},
        "revision": {"number": int(record["revision"])},
        "content_hash": rt(str(record["content_hash"])),
    }


def extract_daily_record_from_notion_page(
    page: dict[str, Any], tz_name: str = TZ_NAME
) -> dict[str, Any]:
    """Decode Notion page properties from the 3rd table (`赛博工位_每日工作摘要`)."""
    props = page.get("properties") or {}

    def read_text(name: str) -> str:
        prop = props.get(name) or {}
        kind = prop.get("type")
        if kind in {"title", "rich_text"}:
            return "".join(str(item.get("plain_text") or "") for item in (prop.get(kind) or []))
        return ""

    def read_number(name: str) -> int:
        prop = props.get(name) or {}
        if prop.get("type") == "number" and prop.get("number") is not None:
            return int(prop["number"])
        return 0

    def read_select(name: str) -> str:
        prop = props.get(name) or {}
        if prop.get("type") == "select":
            sel = prop.get("select")
            return str(sel.get("name") or "") if isinstance(sel, dict) else ""
        return ""

    def read_date(name: str, *, minute_norm: bool = False) -> str:
        prop = props.get(name) or {}
        if prop.get("type") == "date":
            dt = prop.get("date")
            start = str(dt.get("start") or "") if isinstance(dt, dict) else ""
            if minute_norm and start:
                return normalize_business_minute(start, tz_name=tz_name)
            return start[:10] if not minute_norm and len(start) >= 10 else start
        return ""

    return {
        "page_id": page.get("id"),
        "in_trash": bool(page.get("in_trash") or page.get("archived")),
        "parent": page.get("parent") or {},
        "daily_key": read_text("daily_key"),
        "work_date": read_date("work_date", minute_norm=False),
        "project_key": read_text("project_key"),
        "stream_id": read_text("stream_id"),
        "actor": read_text("actor"),
        "source": read_select("source"),
        "summary": read_text("summary"),
        "day_status": read_select("day_status"),
        "completed_count": read_number("completed_count"),
        "failed_count": read_number("failed_count"),
        "cancelled_count": read_number("cancelled_count"),
        "event_count": read_number("event_count"),
        "first_at": read_date("first_at", minute_norm=True),
        "last_at": read_date("last_at", minute_norm=True),
        "refreshed_at": read_date("refreshed_at", minute_norm=True),
        "revision": read_number("revision"),
        "content_hash": read_text("content_hash"),
    }


def encode_history_notion_properties(record: dict[str, Any]) -> dict[str, Any]:
    """Encode an archived CW/1 event back into Notion properties (used ONLY for backup recovery)."""

    def rt(val: str | None) -> dict[str, Any]:
        return {"rich_text": [{"type": "text", "text": {"content": val}}] if val else []}

    props: dict[str, Any] = {
        "v": {"number": int(record["v"])},
        "event_id": {"title": [{"type": "text", "text": {"content": str(record["event_id"])}}]},
        "stream_id": rt(str(record["stream_id"])),
        "seq": {"number": int(record["seq"])},
        "source": {"select": {"name": str(record["source"])}},
        "actor": rt(str(record["actor"])),
        "project_key": rt(str(record["project_key"])),
        "event": {"select": {"name": str(record["event"])}},
        "status": {"select": {"name": str(record["status"])}},
        "at": {"date": {"start": str(record["at"])}},
        "summary": rt(str(record["summary"])),
        "summary_kind": {"select": {"name": str(record["summary_kind"])}},
        "turn_id": rt(record.get("turn_id")),
        "task_id": rt(record.get("task_id")),
        "parent_stream": rt(record.get("parent_stream")),
    }
    if record.get("result"):
        props["result"] = {"select": {"name": str(record["result"])}}
    else:
        props["result"] = {"select": None}
    return props
