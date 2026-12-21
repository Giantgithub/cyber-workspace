# 接入与运维

[English setup](connectors.md) · [中文设置指南](connectors.zh-CN.md) · [Docker 与 Render](hosting.zh-CN.md)

> 本页保留手动接入和高级配置。使用托管版时，先登录「设置」生成设备、主管或其他系统密钥，已登录的所有者使用浏览器会话操作，无需再提供单独的控制令牌。

## 默认安装

采集器、同步器与仪表盘使用同一套事件协议。首次启动自动创建本地目录和 SQLite 文件。服务默认使用 Python 标准库，前端预构建版本不需要下载字体、模型或脚本。

| 配置项 | 默认值 | 用法 |
|---|---|---|
| CW_HOME | 源码根目录下 .cwdata | 目录需对当前用户可写；建议放在仓库之外的私有目录 |
| CW_TRANSPORT | local | local、off、http、notion 四选一 |
| CW_TIMEZONE | UTC | 服务器日、周统计的 IANA 时区，浏览器时间戳用本地时区 |
| CW_DISCOVER | 0 | 设为 1 后自动接收未登记目录及空工作区 |
| CW_ADAPTIVE | 1 | 在已允许的范围内识别项目边界，设为 0 可关闭自适应 |
| CW_PROJECT_MD | 0 | 设为 1 后将 Markdown 快照保存到项目目录 |
| CW_CODEX_CLI | codex | 可选补登查询的 Codex 可执行文件 |
| CW_ENDPOINT | http://127.0.0.1:8765 | HTTP 目标站点，不含接口路径、口令和查询串 |
| CW_WRITE_TOKEN | 空 | HTTP 写入授权。空值或少于 32 个字符时拒绝写入 |
| CW_STATE_DATA_SOURCE_ID、CW_HISTORY_DATA_SOURCE_ID | 空 | Notion 专用数据源 |
| CW_NOTION_TOKEN | 空 | 只在 Notion 模式的受控同步进程中提供 |
| CW_NOTION_VERSION | 2026-12-01 | Notion API 版本，切换版本后需重新核对字段行为 |

`.env.example` 仅作参考。程序不自动读取 .env 文件。终端和桌面应用的环境可能不同，设置 CW_HOME 时须确保 Hook 和服务解析到同一路径。不要通过把密钥复制进钩子命令的方式共享环境。不同目的地建议使用不同的 CW_HOME，以免将旧队列投递到另一个环境。

### 采集与目录识别

Claude Code 的实验性接入方式见[单独说明](claude-code.md)。该适配器仅使用模拟事件验证。Notion 用户升级时需为两张表的 source 增加 `claude` 选项。

同一项目可以多次登记不同工作树，使用相同项目键。最长路径优先匹配。没有手工登记时，显式启用 CW_DISCOVER 后，可识别的仓库使用匿名键，未归类项目使用 unassigned，无有效工作区时使用 temporary。Antigravity 在 cwd 为空时可使用唯一挂载目录，多目录歧义时按临时工位处理。多项目父目录可以用 [--container](adaptive-projects.md) 启用子目录识别。

Hook 收到真实请求或实际执行证据后才建立工作记录。Codex 子线程不单独抢占主工位。Antigravity 的多次模型调用会合并。回答结束进入待命，任务成功需要执行器提供独立验收回执。相同工位、同一自然日写同一个 Markdown 快照，项目快照目录内创建单独的 Git 忽略规则。程序拒绝覆盖手改的快照。无权限写入项目目录时可降级保存到本机运行目录。

```sh
# 查看可用命令和当前待发量
python3 cyberctl --help
python3 cyberctl doctor
# 处理一个批次，检查不可重试错误后可解除暂停
./cyber-sync drain
python3 cyberctl retry
```

### 本机运行和旧线程补登

只有 local 模式下，app.py 自动从本机队列投递到归档。HTTP / Notion 模式在上传端另行定时调用 `./cyber-sync drain`，建议每 30 秒一次。off 模式只记录本地待发事件。修改模式前先核对待发队列，历史确认记录不会自动投递给新目的地。

旧轮次补登默认关闭，需要支持本地 App Server 的 Codex CLI。先运行 `python3 cyberctl backfill verify` 检查可发现性，再由本机管理员决定是否使用 `python3 cyberctl backfill enable`。后续以定时调用 `./cyber-sync drain` 驱动扫描，停用用 `python3 cyberctl backfill disable`。普通的实时页面刷新不会触发扫描。

补登按当前账户和近期活动筛选，默认观察最近 24 小时更新的主线程，上限 600 个索引条目。查询只处理身份、目录、状态和起止时间，不打开对话、发送消息或恢复任务。列表接口可能附带预览，程序不将它用于摘要或持久保存。对于无法判断是否仍在执行的旧轮次，程序保守跳过。长时间无新证据时，显示状态仍会衰减。独立作业需有独立的上报器。

## 扩展 1 · HTTP 直传

在接收端将 CW_WRITE_TOKEN 设置为足够长的私有随机值。用操作系统或部署平台的密钥管理传给接收端和上传端，避免在命令历史留下密钥。接收端运行 `python3 app.py`，上报端设置 `CW_TRANSPORT=http`、CW_ENDPOINT 与同一密钥，再执行 `./cyber-sync drain`。

服务只监听回环地址，静态网页和读 API 仅供受信任的本机使用。跨机器汇总时，建议只反向代理 `POST /api/cyber-workspace/events`，前置 TLS、访问控制、速率与请求大小限制，转发 Host 设置为 `127.0.0.1:8765`。浏览器跨域写入被拒绝。此示例采用单一写入身份，不适合不互信的多租户环境。

## 扩展 2 · Notion 中转

没有 Notion 时无需做任何配置。选择此模式时，建立两个独立数据源，并按 `examples/notion-fields.json` 预设属性与 select 枚举。文件是结构清单，不含工作区 ID，也不是建表请求体。

1. 上传端设置 CW_TRANSPORT=notion、两个数据源 ID 和专用令牌。只对这两表授予必要的读取、插入和更新权限。运行 `python3 cyberctl check` 验证读取与字段。
2. 执行 `./cyber-sync drain`。状态表按 stream_id 更新，历史表按 event_id 追加，pulse 仅更新状态。失败时两路分别重试。相同键冲突或重复页面会暂停，需核对数据后再重试。
3. 大屏所在的机器使用自己的只读连接，指向同两张表。仅为导入进程设置对应变量，运行 `python3 -m extensions.notion --days 7`。可周期执行，首次拉取最近 7 天，之后按持久游标增量读取。大屏进程本身可保持 local。
4. 导入过程使用分页、重叠时间窗、截断时拆窗和事件去重。每日摘要保留在本地。开源版没有自动清理线上页面、第三张表回写或删除权限。

参考 [Notion 数据源查询](https://developers.notion.com/reference/query-a-data-source)、[能力授权](https://developers.notion.com/reference/capabilities) 与 [限流](https://developers.notion.com/reference/request-limits)。

## 扩展 3 · 常驻成员与通用 Agent

固定席位来自名册。通用 source 值 team 可供任何受信任的报告程序使用。每个 stream_id 只能归属一个角色，常驻成员空闲时保留座位。省略 --roster 并在全新数据目录启动，实时页面就没有默认成员。名册写入本机 SQLite，已登记成员跨重启保留。

```sh
python3 app.py --roster examples/team.json
```

另开终端进入同一目录，使用下列合成事件验证：

```sh
printf '{"seq":1,"at":"%s","event":"start","project_key":"demo","summary":"正在检查发布清单。"}\n' "$(date -u +%FT%TZ)" | CW_BOT_ROLE=reviewer python3 -m extensions.agent
```

再次发送同一事实时复用全部原始字段，包含时间和序号。新事件递增 seq。每个角色使用独立的持久计数器，示例从 1 开始仅适合空库。HTTP 方式由接收服务器加载名册；Notion 方式在导入前加载名册。

适配器只读取已明确提供的事件 JSON，无需提供模型服务密钥。接入自己的执行器时，令报告服务从受信任的身份映射角色，限制普通 Bot 的权限，并在发送失败时保留原事件。需要不同来源时，可参考 `extensions/agent.py` 自行转换。
