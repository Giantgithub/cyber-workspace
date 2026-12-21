# CW/1 事件与接口

## 单个事件

以下是结构示例。实际使用时换成带时区的当前时间，保证每个工位的序号持久、单调递增，重试使用相同的数据和序号。

```json
{
  "v": 1,
  "stream_id": "codex.demo.alpha",
  "seq": 1,
  "event_id": "codex.demo.alpha:1",
  "source": "codex",
  "actor": "Worker A",
  "project_key": "demo",
  "event": "start",
  "status": "working",
  "at": "2026-01-01T09:00:00Z",
  "summary": "正在检查发布清单。",
  "summary_kind": "explicit",
  "turn_id": "first",
  "task_id": null,
  "result": null,
  "parent_stream": null
}
```

`source` 取 codex、antigravity、claude、agent、team、work、dot、runner。agent 用作普通扩展，team 用作名册绑定的固定成员，runner 表示挂在父工位旁边的独立作业。只有 runner 提供 parent_stream。summary_kind 取 explicit、rule 或 fallback。项目、会话和任务标识只使用 ASCII 字母、数字、下划线、点和短横线。工位显示名不超过 32 字，摘要不超过 80 字。

| event | status | 含义 |
|---|---|---|
| start、activity、pulse | working | 开始、进展、有证据的心跳。pulse 只写状态 |
| wait、turn_end | standby | 等待条件、回复停止 |
| interrupt、checkout | offline | 中断或签退，不计成功 |
| task_result | offline | 同时提交 task_id 和 result，结果可为 completed、failed、cancelled |

同一工位的 event_id 等于 stream_id、英文冒号和 seq 的拼接。最大 seq 决定当前展示。迟到事件可补入历史，不能覆盖更新的状态。重复 ID 内容冲突时需复核。v0.4.1 中，工作事件满 10 分钟没有新证据时显示暂无进度上报，满 30 分钟显示状态待核实。明确的等待确认保持到收到后续事件。独立观察信息按[运行状态协议](presence.zh-CN.md)处理。常驻成员保留席位。时间由事件实际发生时刻决定。

任务结果按项目和任务编号去重。要统计正式完成数，先在接收端登记负责的工位，再由责任方发出 task_result。只签退或只上报了状态表的结果不计完成。

```sh
python3 manage.py project demo "示例项目"
python3 manage.py task demo release-01 codex.demo.alpha
```

## HTTP

所有接口均以 `/api/cyber-workspace` 为前缀。读取演示态时指定 `?mode=demo`。演示数据在临时数据库里生成，不出现在实时归档中。

| 请求 | 功能 |
|---|---|
| GET /api/cyber-workspace | 实时工位、离线队列、统计、最近事件与项目颜色 |
| GET /api/cyber-workspace/contract | 事件、来源和字段说明 |
| GET /api/cyber-workspace/health | 本机服务及投递处理状态 |
| GET /api/cyber-workspace/archive | 最近的非心跳事件，可按 work_date、project_key、stream_id 过滤 |
| GET /api/cyber-workspace/daily | 每日汇总，过滤字段同上 |
| POST /api/cyber-workspace/events | 授权客户端投递，默认禁用。使用 Bearer 身份与 application/json，最大请求体 16 KiB |

写请求是一个包含 origin 和 event 的对象，例如 `{"origin":"history","event":{...}}`，event 使用上面的完整结构。origin 为 history 或 state。成功后核对 accepted 和 event_id。对同一非心跳事件，先后投递 history 和 state 两份内容相同的记录。服务端独立确认，不依赖两者到达顺序。pulse 只发送 state。客户端 outbox 允许合并被更新版本替代的状态快照。

本机命令 `python3 cyberctl doctor` 展示待发队列、确认数、暂停项和最后错误。连接恢复后对间歇错误自动重试。只有在解决字段或权限错误后才使用 retry。
