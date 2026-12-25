"""Idempotent SQLite schema for the standalone service."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from .settings import LOCAL_TZ as BUSINESS_TZ

CW_SCHEMA_VERSION = "cw/2.4"
CW_MIGRATION_VERSION = 3

DEFAULT_TEAM_RESIDENTS = ()

CW_BASE_TABLES_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS cw_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cw_events (
    event_id TEXT PRIMARY KEY,
    stream_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    v INTEGER NOT NULL,
    source TEXT NOT NULL,
    actor TEXT NOT NULL,
    project_key TEXT NOT NULL,
    event TEXT NOT NULL,
    status TEXT NOT NULL,
    at TEXT NOT NULL,
    summary TEXT NOT NULL,
    summary_kind TEXT NOT NULL,
    turn_id TEXT,
    task_id TEXT,
    result TEXT,
    parent_stream TEXT,
    seen_history INTEGER NOT NULL DEFAULT 0,
    seen_state INTEGER NOT NULL DEFAULT 0,
    first_ingested_at TEXT NOT NULL,
    source_page_id TEXT,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    work_date TEXT,
    source_data_source_id TEXT,
    notion_created_time TEXT,
    notion_last_edited_time TEXT,
    archive_batch_id TEXT,
    archive_version INTEGER NOT NULL DEFAULT 0,
    raw_committed INTEGER NOT NULL DEFAULT 1,
    protected_hold INTEGER NOT NULL DEFAULT 0,
    UNIQUE(stream_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_cw_events_project_at ON cw_events(project_key, at);
CREATE INDEX IF NOT EXISTS idx_cw_events_at ON cw_events(at DESC);
CREATE INDEX IF NOT EXISTS idx_cw_events_stream_seq ON cw_events(stream_id, seq DESC);

CREATE TABLE IF NOT EXISTS cw_current (
    stream_id TEXT PRIMARY KEY,
    max_seq INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    source TEXT NOT NULL,
    actor TEXT NOT NULL,
    project_key TEXT NOT NULL,
    status TEXT NOT NULL,
    event TEXT NOT NULL,
    at TEXT NOT NULL,
    last_active_at TEXT NOT NULL,
    arrival_seq INTEGER NOT NULL DEFAULT 0,
    arrival_id TEXT,
    source_page_id TEXT,
    snapshot_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cw_tasks (
    project_key TEXT NOT NULL,
    task_id TEXT NOT NULL,
    owner_stream TEXT,
    authorized_runner_stream TEXT,
    acceptance_note TEXT,
    terminal_result TEXT,
    result_at TEXT,
    result_event_id TEXT,
    result_stream_id TEXT,
    result_work_date TEXT,
    frozen INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(project_key, task_id)
);

CREATE TABLE IF NOT EXISTS cw_projects (
    project_key TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    color TEXT NOT NULL,
    dict_version TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cw_sync (
    source_kind TEXT PRIMARY KEY,
    data_source_id TEXT NOT NULL DEFAULT '',
    cursor_at TEXT,
    last_ok_at TEXT,
    last_attempt_at TEXT,
    backlog_count INTEGER NOT NULL DEFAULT 0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    degraded INTEGER NOT NULL DEFAULT 0,
    max_delay_seconds REAL NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    conflict_count INTEGER NOT NULL DEFAULT 0,
    property_map_json TEXT
);

CREATE TABLE IF NOT EXISTS cw_issues (
    fingerprint TEXT PRIMARY KEY,
    page_id TEXT,
    category TEXT NOT NULL,
    error_code TEXT NOT NULL,
    stream_id TEXT,
    event_id TEXT,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    occurrences INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS cw_event_pages (
    page_id TEXT PRIMARY KEY,
    origin TEXT NOT NULL,
    data_source_id TEXT NOT NULL DEFAULT '',
    event_id TEXT,
    stream_id TEXT,
    seq INTEGER,
    work_date TEXT,
    project_key TEXT,
    payload_hash TEXT,
    notion_created_time TEXT,
    notion_last_edited_time TEXT,
    received_at TEXT NOT NULL,
    archive_batch_id TEXT,
    archive_version INTEGER NOT NULL DEFAULT 0,
    conflict_flag INTEGER NOT NULL DEFAULT 0,
    is_duplicate_page INTEGER NOT NULL DEFAULT 0,
    cleanup_state TEXT NOT NULL DEFAULT 'active',
    cleanup_batch_id TEXT,
    cleaned_at TEXT,
    restored_at TEXT,
    restored_new_page_id TEXT,
    protected_hold INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_cw_event_pages_event ON cw_event_pages(event_id);
CREATE INDEX IF NOT EXISTS idx_cw_event_pages_origin_state ON cw_event_pages(origin, cleanup_state);
CREATE INDEX IF NOT EXISTS idx_cw_event_pages_daily ON cw_event_pages(work_date, project_key, stream_id);

CREATE TABLE IF NOT EXISTS cw_archive_batches (
    batch_id TEXT PRIMARY KEY,
    source_kind TEXT NOT NULL,
    data_source_id TEXT NOT NULL DEFAULT '',
    window_start TEXT,
    window_end TEXT,
    pages_fetched INTEGER NOT NULL DEFAULT 0,
    accepted_count INTEGER NOT NULL DEFAULT 0,
    rejected_count INTEGER NOT NULL DEFAULT 0,
    conflict_count INTEGER NOT NULL DEFAULT 0,
    incomplete_flag INTEGER NOT NULL DEFAULT 0,
    committed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cw_archive_batches_kind_win ON cw_archive_batches(source_kind, window_start, window_end);

CREATE TABLE IF NOT EXISTS cw_daily_queue (
    daily_key TEXT PRIMARY KEY,
    work_date TEXT NOT NULL,
    project_key TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    input_version INTEGER NOT NULL DEFAULT 1,
    reason TEXT NOT NULL DEFAULT 'history_event',
    dirty INTEGER NOT NULL DEFAULT 1,
    enqueued_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cw_daily_queue_dirty ON cw_daily_queue(dirty, work_date);

CREATE TABLE IF NOT EXISTS cw_daily (
    daily_key TEXT PRIMARY KEY,
    work_date TEXT NOT NULL,
    project_key TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    source TEXT NOT NULL,
    summary TEXT NOT NULL,
    day_status TEXT NOT NULL,
    completed_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    cancelled_count INTEGER NOT NULL DEFAULT 0,
    event_count INTEGER NOT NULL DEFAULT 0,
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    refreshed_at TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    content_hash TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    notion_page_id TEXT,
    input_version INTEGER NOT NULL DEFAULT 0,
    covered_max_archive_version INTEGER NOT NULL DEFAULT 0,
    covered_event_ids_json TEXT NOT NULL DEFAULT '[]',
    sync_status TEXT NOT NULL DEFAULT 'pending',
    readback_verified INTEGER NOT NULL DEFAULT 0,
    last_synced_at TEXT,
    last_error TEXT,
    fail_count INTEGER NOT NULL DEFAULT 0,
    content_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cw_daily_date_proj ON cw_daily(work_date DESC, project_key);
CREATE INDEX IF NOT EXISTS idx_cw_daily_status ON cw_daily(sync_status, readback_verified);

CREATE TABLE IF NOT EXISTS cw_backups (
    backup_id TEXT PRIMARY KEY,
    file_path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    event_count INTEGER NOT NULL DEFAULT 0,
    page_map_count INTEGER NOT NULL DEFAULT 0,
    max_archive_version INTEGER NOT NULL DEFAULT 0,
    verified INTEGER NOT NULL DEFAULT 0,
    verified_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cw_cleanup_batches (
    batch_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    data_source_id TEXT NOT NULL,
    cutoff_at TEXT NOT NULL,
    retention_days INTEGER NOT NULL,
    backup_id TEXT,
    manifest_hash TEXT NOT NULL,
    candidate_count INTEGER NOT NULL DEFAULT 0,
    kept_count INTEGER NOT NULL DEFAULT 0,
    anomaly_count INTEGER NOT NULL DEFAULT 0,
    trashed_count INTEGER NOT NULL DEFAULT 0,
    skipped_exec_count INTEGER NOT NULL DEFAULT 0,
    restored_count INTEGER NOT NULL DEFAULT 0,
    max_batch_limit INTEGER NOT NULL DEFAULT 50,
    approved_by TEXT,
    approved_at TEXT,
    report_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    executed_at TEXT,
    finished_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS cw_cleanup_items (
    batch_id TEXT NOT NULL,
    page_id TEXT NOT NULL,
    data_source_id TEXT NOT NULL,
    event_id TEXT,
    stream_id TEXT,
    seq INTEGER,
    work_date TEXT,
    project_key TEXT,
    daily_key TEXT,
    payload_hash TEXT,
    notion_created_time TEXT,
    notion_last_edited_time TEXT,
    daily_revision INTEGER,
    backup_id TEXT,
    eligible INTEGER NOT NULL DEFAULT 0,
    skip_reasons_json TEXT NOT NULL DEFAULT '[]',
    exec_status TEXT NOT NULL DEFAULT 'pending',
    cleanup_verified INTEGER NOT NULL DEFAULT 0,
    exec_error TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(batch_id, page_id)
);

CREATE INDEX IF NOT EXISTS idx_cw_cleanup_items_batch_elig ON cw_cleanup_items(batch_id, eligible, exec_status);

CREATE TABLE IF NOT EXISTS cw_roster (
    role_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    role_desc TEXT NOT NULL DEFAULT '',
    avatar TEXT NOT NULL DEFAULT '',
    group_name TEXT NOT NULL DEFAULT 'residents',
    seat_id TEXT NOT NULL UNIQUE,
    position TEXT NOT NULL,
    seat_order INTEGER NOT NULL,
    resident INTEGER NOT NULL DEFAULT 1,
    enabled INTEGER NOT NULL DEFAULT 1,
    service_paused INTEGER NOT NULL DEFAULT 0,
    streams_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cw_roster_group_order ON cw_roster(group_name, seat_order);

CREATE TABLE IF NOT EXISTS cw_role_state (
    role_id TEXT PRIMARY KEY,
    connected INTEGER NOT NULL DEFAULT 0,
    last_task_json TEXT,
    last_progress_at TEXT,
    wait_since TEXT,
    last_seen_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cw_role_tasks (
    role_id TEXT NOT NULL,
    task_key TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    task_id TEXT,
    turn_id TEXT,
    project_key TEXT NOT NULL,
    event TEXT NOT NULL,
    status TEXT NOT NULL,
    result TEXT,
    verified_result INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL,
    last_concrete_summary TEXT,
    at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    wait_since TEXT,
    event_id TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(role_id, task_key)
);

CREATE INDEX IF NOT EXISTS idx_cw_role_tasks_role ON cw_role_tasks(role_id, at DESC);
"""

_CW_EVENTS_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("work_date", "TEXT"),
    ("source_data_source_id", "TEXT"),
    ("notion_created_time", "TEXT"),
    ("notion_last_edited_time", "TEXT"),
    ("archive_batch_id", "TEXT"),
    ("archive_version", "INTEGER NOT NULL DEFAULT 0"),
    ("raw_committed", "INTEGER NOT NULL DEFAULT 1"),
    ("protected_hold", "INTEGER NOT NULL DEFAULT 0"),
)

_CW_TASKS_MIGRATION_COLUMNS: tuple[tuple[str, str], ...] = (
    ("result_stream_id", "TEXT"),
    ("result_work_date", "TEXT"),
)


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def _business_date_from_iso(iso_val: str | None) -> str | None:
    if not iso_val:
        return None
    try:
        dt = datetime.fromisoformat(str(iso_val).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return None
        return dt.astimezone(BUSINESS_TZ).date().isoformat()
    except ValueError:
        return None


def apply_cw_migrations(conn: sqlite3.Connection) -> dict[str, Any]:
    """Apply idempotent CW/1 2.3 schema creation & column upgrades on an open connection."""
    conn.executescript(CW_BASE_TABLES_SQL)

    added_columns: list[str] = []
    event_cols = _table_columns(conn, "cw_events")
    for col, ddl in _CW_EVENTS_MIGRATION_COLUMNS:
        if col not in event_cols:
            conn.execute(f"ALTER TABLE cw_events ADD COLUMN {col} {ddl}")
            added_columns.append(f"cw_events.{col}")

    task_cols = _table_columns(conn, "cw_tasks")
    for col, ddl in _CW_TASKS_MIGRATION_COLUMNS:
        if col not in task_cols:
            conn.execute(f"ALTER TABLE cw_tasks ADD COLUMN {col} {ddl}")
            added_columns.append(f"cw_tasks.{col}")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cw_events_daily_key ON cw_events(work_date, project_key, stream_id, seq)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cw_events_archive_ver ON cw_events(archive_version)"
    )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cw_events_project_ver ON cw_events(project_key,archive_version)"
    )

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_cw_progress ON cw_events(stream_id,project_key,turn_id,seq)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cw_parked(stream_id TEXT PRIMARY KEY,event_id TEXT NOT NULL)"
    )

    # Backfill work_date and archive_version on upgraded v1.0 rows
    rows = conn.execute(
        "SELECT rowid, event_id, at, work_date, archive_version FROM cw_events WHERE work_date IS NULL OR archive_version = 0"
    ).fetchall()
    max_ver_row = conn.execute("SELECT COALESCE(MAX(archive_version), 0) FROM cw_events").fetchone()
    next_ver = int(max_ver_row[0] if max_ver_row else 0)
    backfilled = 0
    for row in rows:
        wd = row[3] or _business_date_from_iso(row[2])
        ver = int(row[4] or 0)
        if ver == 0:
            next_ver += 1
            ver = next_ver
        conn.execute(
            "UPDATE cw_events SET work_date = ?, archive_version = ? WHERE event_id = ?",
            (wd, ver, row[1]),
        )
        backfilled += 1

    # Backfill cw_tasks.result_work_date and result_stream_id if upgraded
    t_rows = conn.execute(
        "SELECT project_key, task_id, owner_stream, result_at, result_event_id, result_stream_id, result_work_date "
        "FROM cw_tasks WHERE terminal_result IS NOT NULL AND (result_work_date IS NULL OR result_stream_id IS NULL)"
    ).fetchall()
    for trow in t_rows:
        r_wd = trow[6] or _business_date_from_iso(trow[3])
        r_stream = trow[5]
        if not r_stream and trow[4]:
            ev = conn.execute(
                "SELECT stream_id FROM cw_events WHERE event_id = ?", (trow[4],)
            ).fetchone()
            r_stream = ev[0] if ev else trow[2]
        conn.execute(
            "UPDATE cw_tasks SET result_stream_id = ?, result_work_date = ? WHERE project_key = ? AND task_id = ?",
            (r_stream or trow[2], r_wd, trow[0], trow[1]),
        )

    for kind in ("state", "history", "daily", "cleanup"):
        conn.execute("INSERT OR IGNORE INTO cw_sync(source_kind) VALUES(?)", (kind,))

    now_iso = datetime.now(BUSINESS_TZ).isoformat(timespec="seconds")
    for member in DEFAULT_TEAM_RESIDENTS:
        conn.execute(
            """
            INSERT OR IGNORE INTO cw_roster(
                role_id, name, role_desc, avatar, group_name, seat_id, position,
                seat_order, resident, enabled, service_paused, streams_json, updated_at
            ) VALUES(?, ?, ?, ?, 'residents', ?, ?, ?, 1, 1, 0, ?, ?)
            """,
            (
                member["role_id"],
                member["name"],
                member["role_desc"],
                member["avatar"],
                member["seat_id"],
                member["position"],
                member["seat_order"],
                json.dumps(member["streams"], ensure_ascii=False),
                now_iso,
            ),
        )
        conn.execute(
            "INSERT OR IGNORE INTO cw_role_state(role_id, connected, updated_at) VALUES(?, 0, ?)",
            (member["role_id"], now_iso),
        )

    conn.execute(
        "INSERT INTO cw_meta(key, value) VALUES('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (CW_SCHEMA_VERSION,),
    )
    conn.execute(
        "INSERT INTO cw_meta(key, value) VALUES('migration_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(CW_MIGRATION_VERSION),),
    )
    conn.execute(
        "INSERT OR IGNORE INTO cw_meta(key, value) VALUES('archive_version_seq', ?)",
        (str(next_ver),),
    )
    return {
        "schema_version": CW_SCHEMA_VERSION,
        "migration_version": CW_MIGRATION_VERSION,
        "added_columns": added_columns,
        "backfilled_events": backfilled,
    }
