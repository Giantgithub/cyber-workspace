# 双向消息通道 · v0.4.3

[主管巡检与权限](monitor.zh-CN.md)使用独立凭据。不要将控制、设备或通用只读密钥交给主管。

[English setup](connectors.md) · [中文设置指南](connectors.zh-CN.md) · [Docker 与 Render](hosting.zh-CN.md)

> 本页保留手动接入和高级配置。使用托管版时，先登录「设置」生成设备、主管或其他系统密钥，已登录的所有者使用浏览器会话操作，无需再提供单独的控制令牌。

工位状态仍走 CW/1。新增的通道独立收发最终回复、操作指令和回执，适用于任意模型供应商。服务不调用模型生成额外摘要。远端模式下，回复在设备联网时上传，手机和程序按需请求正文。设备离线期间只能看到上一次同步的结果。

## 1. 本地试用

在独立目录使用本版本。先按 README 注册项目，再接入有最终回复字段的 Hook 或下文的通用 Agent。已有 v0.3 的状态数据可以继续使用，过去的正文不会补采。

- 只看状态仍可直接运行 `python3 app.py`。手机页和消息接口要求独立的访问令牌。
- 在本机密码管理器中分别生成至少 32 个随机 ASCII 字符的令牌。通过进程环境提供 `CW_CONTROL_TOKEN`（查看、发送和设置）或 `CW_READ_TOKEN`（只读）。各令牌必须不同。不要复用 `CW_WRITE_TOKEN`、Notion 密钥或模型密钥。
- 以 zsh 为例，可用下列方式在当前终端隐藏输入控制令牌。令牌不会成为命令行参数。

```sh
read -rs 'CW_CONTROL_TOKEN?Control token: '
export CW_CONTROL_TOKEN
python3 app.py
```

打开 [本机工位消息](http://127.0.0.1:8765/channel.html)，也可以从工作台右上角进入。网页只把令牌保存在当前页面内存，刷新后需重新输入。语言设置保存在本地，只有中文和 English。沙盒数据不连接真实设备，也不能接收真实指令。

在默认 local 模式且未指定远端地址时，app.py 每两秒交换一次消息。设备的采集器、适配器和同步进程必须使用同一私有 `CW_HOME`。不要在两个设备间复制该目录。将服务端和设备端分开部署时，各用各的目录。远程服务端可以直接运行 app.py，无须安装任何模型客户端。

## 2. 回复范围

- 默认开启按需读取。仅限识别到具体项目、主线程正常停止且提供最终文本的事件。没有正文就显示状态。临时、未归类和跨项目工位不采集正文。未注册项目的自动发现仍默认关闭。
- 只采集最终可见文本，跳过空值、超过 128 KiB 的正文及命中常见凭据格式的整条消息。过滤规则可能误判或漏检。最终回复中也可能含敏感资料，私密项目请在接入前关闭。服务没有端到端加密，服务器管理员能接触存储的正文。
- CW/1、Notion、Markdown 和每日摘要都不存放新通道的正文。设备端 `client/channel.sqlite` 保存待发正文和收件箱。服务端 `channel.sqlite3` 存放工位索引、最终回复及指令。收到确认后设备移除待发正文。服务端回复和指令记录保留 7 天，在交换或维护时清理。关闭项目后重新开启只接收新内容。
- 在手机页选择“关闭项目回复”可立即关闭该项目的服务端读取，并清除该项目已同步的正文。在线设备下次交换会收到开关。离线设备在连回服务器前不知道远端设置，所以私密项目优先在设备侧关闭。设备开关独立生效，关闭后清空本机待发正文并在下次交换时通知服务器清理该设备的同项目正文。日常状态和控制权限独立于此开关。
- 指令最多 8 KiB。设备收到并确认后服务端清空指令原文，设备交给执行端后清空本地指令原文。客户端可能按自身策略保留后续对话。备份保留策略由部署者管理。

```sh
python3 cyberctl replies example off
python3 cyberctl replies example status
python3 cyberctl replies example on
python3 cyberctl channel-info
```

使用实际 `project_key`，包括自适应识别后的子项目键。父目录的键不会替代所有子项目键。

## 3. 跨设备部署

| 位置 | 设置 |
|---|---|
| 设备 | 用 `python3 cyberctl channel-info` 取得随机设备 ID。在设备环境设置独立的 `CW_DEVICE_TOKEN` 和 `CW_CHANNEL_URL` |
| 服务器 | `CW_CHANNEL_DEVICES` 是设备 ID 到专用令牌的 JSON 对象。服务端独立保管每个设备的令牌，禁止将整个对象发给设备 |
| 观察程序 | 只提供 `CW_READ_TOKEN`。服务端用 `CW_READ_PROJECTS` 设置逗号分隔的项目白名单，留空表示该令牌可读全部项目 |
| 所有者 | 控制令牌拥有全项目权限。发送前核对用户、项目、设备、工位和最新事件 |

普通 HTTPS 交换使用 Python 标准库。WebSocket 传输或 Codex 控制需要在运行对应进程的 Python 环境中安装 `python3 -m pip install -r requirements-channel.txt`。建议使用独立虚拟环境。

```sh
# 服务端。HTTP 接口仍在 8765，WebSocket 监听 8766。
python3 app.py --channel-ws-port 8766

# 设备端。单独交换一次也可用 ./cyber-sync channel --once。
./cyber-sync channel --with-drain
```

`CW_CHANNEL_URL` 只填站点根地址，例如 `wss://workspace.example.org` 或 `https://workspace.example.org`。只有 localhost 或 127.0.0.1 可以使用 ws/http。连接由设备发起，默认约两秒一个同步周期，中断时退避重连。页面可见时每五秒刷新状态，不轮询完整回复。使用 WebSocket 时同一连接负责上行和下行。

- 使用受保护的 HTTPS 入口和用户身份验证。将 WebSocket 升级请求的 `/api/cyber-workspace/channel/exchange` 转发到回环 8766，保留 Authorization。将网页和普通 API 转发到 8765，回源 Host 设为 `127.0.0.1:8765`。禁用请求体、凭据和回复正文日志。不要直接暴露服务端口。原版状态读取接口没有登录层。
- `CW_TRANSPORT` 仍单独控制 CW/1 的 local、http、notion、off。若要远程 3D 大屏实时入座，仍需配置原有 HTTP 上报或 Notion 导入。通道的 workers 列表独立可用。`--with-drain` 在同一个设备进程内兼管原上报队列；已有独立投递计划时可省略。
- 每个设备数据目录只选一个消息投递端。设备也运行 app.py 时，要让该进程同时知道 `CW_CHANNEL_URL`，以免本地页面先消费远端消息。切换远端前先核对待发队列、接收端和项目授权。
- 设备端不需要接收公网连接。常驻执行器与设备必须在线才能执行指令，单独部署观察服务器无法唤醒已休眠的电脑。

## 4. 手机和第三方客户端

统一使用 `POST /api/cyber-workspace/channel/{操作}`、`Authorization: Bearer <token>` 和 JSON 请求体，禁止把令牌放到 URL 中。读操作同样走 POST，避免把工位键写到访问 URL 中。响应均不缓存。

| 操作 | 最低权限 | 请求内容与行为 |
|---|---|---|
| workers | 只读 | 空对象或 project_key。返回 items、can_control、version。每个工位含 CW/1 最新事件、device、last_seen、replies_enabled、server_enabled、latest_reply_id，不含最终正文 |
| replies | 只读 | project_key、stream_id。默认一条，limit 取 1–10，before_seq 向前分页。返回 items，含 event_id、seq、created 和 text。新轮还在执行时，上一轮回复不能标成本轮结果 |
| send | 控制 | 见下方示例。返回 id、state。未开始或等待权限审批的工位不能直接执行 |
| receipts | 控制 | project_key、stream_id。最近 20 条回执。按 id 匹配，禁止用列表第一条推断特定指令的状态 |
| policy | 控制 | project_key、enabled。false 将清除服务器该项目已保存的回复，界面需要确认 |
| exchange | 专用设备 | 设备同步器内部协议 v1。设备令牌无法调用观察和控制接口。HTTP 与 WebSocket 共用同一校验逻辑 |

```json
{
  "id": "new-random-uuid-per-action",
  "project_key": "example",
  "stream_id": "agent.demo.worker",
  "expected_event_id": "agent.demo.worker:7",
  "mode": "next",
  "text": "列出还需要复核的项目。"
}
```

请使用 workers 返回的实际项目、工位和最新 event_id。新操作生成至少 16 字符的唯一随机 ID。网络重试须复用原 ID 和相同内容。工作中选择 steer，正常结束后选择 next。每个目标事件只能有一条有效指令。状态已变、操作重复或 ID 冲突会返回 409。重新读取后由用户决定是否再次发送。未认证返回 401，权限不足返回 403。

queued 表示排队，delivered 表示设备已收到，claimed 表示执行端已取走，accepted 表示已接收输入。rejected、stale、expired 分别表示被拒、目标已变化、过期。uncertain 需要人工核实，不能自动重发。指令有效期 10 分钟。已接收指令后通过后续事件和回复了解执行结果。审批仍在原客户端进行。turn_end 仅代表本轮停止，正式任务结果继续使用 CW/1 task_result。

## 5. 模型无关的设备适配器

适配器由可信的本地集成程序调用。无需模型服务密钥，不扫描对话文件。向命令标准输入写入 JSON，读取标准输出 JSON。

1. 在已注册项目内，用 `python3 cyberctl agent-event --stdin` 报告事件，输入包含 session_id、turn_id、cwd 和 event。event 支持 start、activity、wait、turn_end、interrupt。每个新轮次使用稳定且唯一的 ID，只有 turn_end 提供 final_text。原生 ID 和 cwd 仅用于本机绑定。
2. 用 `python3 cyberctl bind agent` 输入 session、turn、cwd，取得仅本轮有效的短期 handle。本机已接入的客户端也可选各自 source，沿用已有绑定规则。
3. 通过 `python3 cyberctl adapter --stdin` 输入 `{"op":"take","handle":"..."}`。无任务返回 command 为 null。有任务时返回 id、mode、text、expected_event_id。接入方要在原会话中核对轮次，按自然语言输入处理，禁止拼接成 Shell 命令。
4. 在切换到新一轮之前，通过同一命令输入 `{"op":"ack","handle":"...","id":"...","state":"accepted"}`。失败时填 rejected 或 uncertain。领取后崩溃不会自动再执行。下一轮继续从步骤 1 上报。

### 原生客户端边界

- Codex 的 [Stop Hook](https://learn.chatgpt.com/docs/hooks) 若带 last_assistant_message，可保存最终文本。开启原线程控制需要在**设备进程**中显式指定 `CW_CODEX_SOCKET` 为本人受控的 App Server Unix 套接字绝对路径，远端模式运行 `./cyber-sync channel --codex --with-drain`，本机模式运行 `python3 app.py --codex`。只向已加载、登记根目录与绑定匹配、最近轮次 ID 和状态一致的线程发送。查不到线程时不自动恢复。使用 [Codex App Server](https://learn.chatgpt.com/docs/app-server) 的 turn/steer 和 turn/start。后者的核对与提交分两步，不提供跨客户端的事务锁，避免两端同时续接。
- Claude Code 只处理正常主线程 Stop 提供的 last_assistant_message。Antigravity 可接收适配器明确提供的 lastAssistantMessage。缺字段时不上报正文。两者的真实客户端收发仍需各自联调，专用控制端由宿主实现。不会读取 transcript_path。
- 办公室的固定成员使用 `extensions.agent` 和 team 事件。旧接入可用通用适配器指定原有名册前缀。远端观察、通用设备适配器、常驻角色上报是三个独立的权限边界。

## 6. 验证

```sh
python3 -m unittest discover -s tests
python3 tests/smoke.py
python3 tests/channel_smoke.py
python3 tests/codex_channel_smoke.py /absolute/path/to/codex
cd web && npm ci && npm test && npm run build
```

WebSocket 联调需安装上面的可选依赖。只测 HTTP 可添加 --http-only。最后一个 Python 脚本使用临时 HOME、独立的真实 Codex App Server、模拟 Hook 和本机模型响应服务，不连接已有线程，不验证生产账号或真实客户端 Hook 投递。测试版本为 Codex CLI 0.177.4。
