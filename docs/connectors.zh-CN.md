# 接入设备、主管与外部系统

[English](connectors.md) · [中文首页](../README.zh-CN.md) · [部署指南](hosting.zh-CN.md)

用管理员身份进入「设置」。平台生成的连接密钥只显示一次，撤销前一直有效。数据库仅保留密钥摘要。请用密码管理器保存，各连接只拿到自己的密钥。通过服务器环境变量配置的密钥会单独标注，需在服务器轮换。

| 设置页 | 作用 |
|---|---|
| 设备 | 每台电脑使用独立 ID 和密钥，上报状态、最终回复、领取本机指令并回传回执 |
| 主管 | 回答主动提问。可单独授权托管巡检和按需读取正文。不能派单或审批 |
| 其他系统 → 读取指定项目 | 只读限定项目的状态与最终回复，填写项目键 |
| 其他系统 → 上报事件 | 允许可信程序跨项目写入 CW/1 状态，不能读取回复、下发指令 |
| 回复 | 按项目关闭最终回复并确认清除已存正文 |
| Notion | 从已存在的状态和历史两张表只读导入 |

## 本机采集器

在运行 Agent 的 macOS 或 Linux 电脑上解压发布包。需要 Python 3.9 或更新版本。每个项目登记一次，使用稳定项目键和展示名。包含多个项目的父目录可追加 `--container`，根据近期操作自动判断子项目。详见[自适应项目识别](adaptive-projects.md)。

```sh
python3 cyberctl register "/absolute/path/to/project" example "示例项目"
python3 cyberctl channel-info
python3 cyberctl connect https://your-workspace.example
```

网址替换为实际工作台根地址。在「设置 → 设备」填入终端显示的设备 ID，创建密钥，在终端隐藏输入。无人值守时可向进程注入 CW_DEVICE_TOKEN。配对通过后才会同步队列里的状态、历史和回复。保持进程运行，Ctrl+C 可停止。重新运行时沿用同一目录、地址和密钥。同一份队列只运行一个投递进程。

另开终端进入同一目录。第一条命令只展示配置。对尚无配置的独立测试项目，可使用第二条命令创建项目级 Hook 文件。

```sh
python3 cyberctl hooks codex
python3 cyberctl install-hook codex "/absolute/path/to/project"
```

根据客户端将 codex 换成 antigravity 或 claude。已有配置请按需合并并在原客户端审阅，避免用户级和项目级重复安装。[Claude Code 接入说明](claude-code.md)

默认只处理已登记项目。正常停止时客户端如果提供最终可见回复，采集器最多保留 128 KiB，正文与 CW/1 短摘要分开存放。敏感内容识别可能漏检。私密项目请先在本机关闭采集，注意使用实际归属的项目键。服务器开关在设备下次交换时生效，设备侧关闭优先。关闭回复不会自动关闭指令权限。

```sh
python3 cyberctl replies example off
python3 cyberctl replies example status
python3 cyberctl doctor
```

## Codex 原线程控制

在采集器所在环境安装可选依赖，将 CW_CODEX_SOCKET 设为本机本人可控的 Codex App Server Unix 套接字绝对路径。以下命令替代普通 connect 循环，不要另开第二份投递进程。

```sh
python3 -m pip install -r requirements-channel.txt
python3 cyberctl connect https://your-workspace.example --codex
```

只有已加载且身份匹配的已登记线程能收到输入。运行中可用 steer 追加要求，正常结束后用 next 开始下一轮。不会按最近活跃时间猜目标。审批仍由原客户端处理，避免两端同时续接。隔离测试使用 Codex CLI 0.177.4 和本机模拟模型。详见[消息协议与能力范围](channel.md)。

## 外部主管

只需要免模型巡检时，见[项目授权与巡检](monitor.zh-CN.md)，涵盖 `projects`、`milestones`、`reply`、`scan` 和 `alerts`。下方问答连接器也会默认每 20 分钟巡检托管项目。

在「设置 → 主管」为外部程序创建独立密钥，按项目启用。已有主管的用户可以直接对接[主管协议](supervisor.md)。没有现成转接程序时，可在可信电脑上使用随包提供的连接器，连接支持 Chat Completions 的外部模型。

```sh
python3 -m extensions.supervisor --workspace https://your-workspace.example \
  --endpoint https://model.example.org/v1/chat/completions --model your-model
```

替换两个示例地址和模型名。终端分别提示输入主管密钥和模型提供方的 API 密钥。无需认证的本机模型可以留空后者。无人值守时只向连接器注入 CW_SUPERVISOR_TOKEN 和 CW_MODEL_API_KEY。远端请用 HTTPS。用户提交问题时可能产生模型费用，空闲轮询不会调用模型。

处理主动咨询时，自有 Agent 通过 Bearer 主管密钥访问 `/api/cyber-workspace/channel/supervisor/` 下的两个接口。

- 每 10–30 秒向 take 提交空 JSON 对象。request 为 null 表示无任务。只转交项目键、问题和选定摘要给模型。
- 向 answer 提交 id、claim、text，领取凭证仅一次有效。每项目最多一个未答问题，15 分钟过期，咨询记录保存 24 小时。
- 每个问题最多附带 8 条选中摘要。主管无法派单或审批。暂停后取消未答问题。

## 外部系统和 Notion

所有外部连接使用 JSON POST 和 `Authorization: Bearer <连接密钥>`。只读连接调用 `/api/cyber-workspace/channel/workers` 获取列表，再用 project_key、stream_id 调用 replies 获取一条正文。按需用 before_seq 和 limit 向前分页。写入连接使用 `/api/cyber-workspace/events`，参见 [CW/1 契约](protocol.md) 和[请求示例](connectors.md#http-api)。自定义执行端可使用 agent-event、bind 和 adapter 实现领取及回执，参考[可运行的完整测试](../tests/channel_smoke.py)。

需要接入 Notion 时，为专用连接授予两张既有数据源的读取权限。按[字段规范](../examples/notion-fields.json)检查列，在「设置 → Notion」输入状态与历史数据源 ID 和集成令牌。首次导入最近 7 天，随后每约 2 分钟检查更新。只导入结构化属性，不写入 Notion 或读取页面正文。网页输入的令牌只保存在服务端内存。需要重启自动恢复时，将 CW_NOTION_TOKEN 注入服务端并在页面保存两个 ID。断开后停止导入，已导入的本地归档保留。

进阶配置见[运维说明](integrations.md)。验证脚本包括[配对与撤销](../tests/console_smoke.py)和[主管往返](../tests/supervisor_smoke.py)。
