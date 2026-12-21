"""Shared ingestion for the local spool, HTTP and optional data-source adapters."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from .settings import DB
from .store import (
    EVENT_EXPECTED_STATUS,
    ID_PATTERN,
    CyberWorkspaceStore,
    _contains_secret,
    to_business_iso,
    utc_now,
    validate_cw_record,
)


def apply_roster(store, rows):
    if not isinstance(rows, list):
        raise ValueError("Expected a roster array")
    bound = set()
    for member in rows:
        streams = member.get("streams")
        if (
            not isinstance(streams, list)
            or not streams
            or not all(isinstance(x, str) and ID_PATTERN.fullmatch(x) for x in streams)
        ):
            raise ValueError("Invalid streams")
        if bound.intersection(streams):
            raise ValueError("Duplicate stream binding")
        bound.update(streams)
        store.upsert_roster_member(**member)


class Local:
    def __init__(self, path=DB):
        self.store = CyberWorkspaceStore(Path(path))
        self.store.initialize()

    def ingest(self, origin, event):
        if origin not in ("state", "history") or not isinstance(event, dict):
            raise ValueError("invalid_envelope")
        if type(event.get("seq")) is not int or not 0 < event["seq"] <= 9007199254740991:
            raise ValueError("invalid_seq")
        if event.get("event") == "pulse" and origin != "state":
            raise ValueError("pulse_has_no_history")
        if not isinstance(event.get("actor"), str) or _contains_secret(event["actor"]):
            raise ValueError("invalid_actor")
        body, err, _ = validate_cw_record(event)
        if not body or err:
            raise ValueError(err or "invalid_event")
        if body["source"] == "team":
            if not any(body["stream_id"] in m["streams"] for m in self.store.list_roster()):
                raise ValueError("unbound_member")
        return self.store.ingest_record(body, origin=origin)

    def send(self, dest, e, previous=None):
        result = self.ingest(dest, e)
        if not result.get("accepted") or result.get("conflict"):
            raise ValueError("event_conflict")
        return e["event_id"]

    def daily(self):
        for item in self.store.list_dirty_daily_keys(200):
            k = item["daily_key"]
            record, version = self.store.compute_daily_for_key(k)
            if not record:
                self.store.clear_dirty_queue_if_unchanged(k, version)
                continue
            existing = self.store.get_daily_row(k)
            if existing and existing["content_hash"] == record["content_hash"]:
                self.store.clear_dirty_queue_if_unchanged(k, version)
                continue
            rev = (existing["revision"] if existing else 0) + 1
            self.store.save_daily_sync_result(
                record=record,
                input_version=version,
                revision=rev,
                notion_page_id=None,
                sync_status="local",
                readback_verified=True,
                clear_dirty_if_unchanged=True,
            )

    def snapshot(self, mode="live", *, evidence=None):
        # A direct local read is fresh. Source age still comes from each worker.
        snap = self.store.build_snapshot(configured=False, mode=mode, evidence=evidence)
        snap["sync"].update(
            configured=True,
            state_ok_at=snap["server_time"],
            history_ok_at=snap["server_time"],
            state_age_seconds=0,
        )
        return snap


def demo(path):
    """Synthetic fixtures go to a temporary database, never the user's history."""
    app = Local(path)
    st = app.store
    for key, name, color in [
        ("studio", "设计系统", "#007F86"),
        ("atlas", "地图引擎", "#516AD4"),
        ("tools", "开发工具", "#CE762F"),
    ]:
        st.register_project(key, name, color)
    now = utc_now()

    def emit(stream, actor, project, what, summary, minutes=1, task=None, parent=None):
        src = stream.split(".")[0]
        state = EVENT_EXPECTED_STATUS[what]
        obj = {
            "v": 1,
            "source": src,
            "stream_id": stream,
            "event_id": stream + ":1",
            "seq": 1,
            "actor": actor,
            "project_key": project,
            "event": what,
            "status": state,
            "summary": summary,
            "summary_kind": "explicit",
            "at": to_business_iso(now - timedelta(minutes=minutes)),
            "turn_id": None,
            "task_id": task,
            "parent_stream": parent,
            "result": "completed" if task else None,
        }
        if task:
            st.register_task(project_key=project, task_id=task, owner_stream=stream)
        app.send("history", obj)

    for i, (name, description, what, summary) in enumerate(
        [
            ("协调", "协调发布流程", "activity", "整理版本发布清单。"),
            ("设计", "界面设计", "activity", "更新移动端的布局规范。"),
            ("文档", "开发文档", "wait", "等待确认教程的演示代码。"),
            ("测试", "质量保障", "activity", "运行浏览器兼容性测试。"),
            ("巡检", "运行监测", "turn_end", "完成接口延迟检查。"),
        ]
    ):
        role = ["lead", "planner", "writer", "tester", "observer"][i]
        channel = "team." + role
        st.upsert_roster_member(
            role_id=role,
            name=name,
            role_desc=description,
            streams=[channel],
            position=["head", "top-1", "top-3", "bottom-2", "bottom-4"][i],
        )
        emit(channel, name, ["studio", "atlas", "tools"][i % 3], what, summary, 2 + i)
    for values in [
        ("codex.01", "Codex 01", "atlas", "activity", "检查地图切片缓存命中率。", 1),
        ("codex.02", "Codex 02", "tools", "wait", "等待确认命令行参数。", 3),
        ("codex.03", "Codex 03", "studio", "activity", "添加组件交互测试。", 2),
        ("antigravity.01", "Agent 01", "atlas", "activity", "优化缩放时的标注位置。", 1),
        ("antigravity.02", "Agent 02", "studio", "activity", "调整侧栏的明暗配色。", 3),
        ("claude.01","Claude Code 01","atlas","activity","检查搜索索引的回归测试。",2),
        ("claude.02","Claude Code 02","tools","wait","等待确认测试范围。",3),
        ("claude.03","Claude Code 03","studio","checkout","已结束本轮样式检查。",15),
        ("agent.docs", "Docs", "tools", "activity", "生成接口文档索引。", 1),
        ("codex.04", "Codex 04", "studio", "task_result", "完成键盘导航测试。", 12, "keyboard"),
        ("antigravity.03", "Agent 03", "tools", "task_result", "完成安装向导。", 16, "wizard"),
        ("codex.05", "Codex 05", "tools", "checkout", "已整理命令行帮助示例。", 96),
        ("claude.04", "Claude Code 04", "tools", "task_result", "完成配置校验测试。", 1520, "config"),
        ("agent.ci", "CI", "atlas", "task_result", "完成地图渲染基准测试。", 21, "bench"),
        ("runner.map", "渲染作业", "atlas", "activity", "正在渲染示例区域。", 1, None, "codex.01"),
    ]:
        emit(*values)
    return app.snapshot("demo")
