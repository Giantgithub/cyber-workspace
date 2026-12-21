# Claude Code 接入指南（实验性）

**本机尚未使用真实 Claude Code 客户端做端到端测试。** 实现参考 [Claude Code 官方 Hooks 规范](https://code.claude.com/docs/en/hooks)。我们用合成 JSON 检查了命令行采集、状态转换、匿名项目识别、SQLite、HTTP、模拟 Notion 写入和 Web 界面。真实版本的回调时机、权限提示及退出超时仍待验证。

本适配器仅接收运行采集器的机器上执行的 Claude Code 命令钩子。普通 Claude 网页聊天、Claude 云端会话列表和跨设备同步不在采集范围内。不会启动 Claude、要求模型 API 密钥或读取会话文件。

## 安装

在 Cyber Workspace 源码根目录，用实际项目路径替换示例路径。建议先用空白测试项目。采集器和大屏使用相同的 `CW_HOME`。

```sh
python3 cyberctl register "/path/to/project" demo "示例项目"
python3 cyberctl hooks claude
```

第二条命令只打印配置。核对命令路径和权限后，选择一个作用域：

- **项目级**　若尚无用户或项目设置，可运行 `python3 cyberctl install-hook claude "/path/to/project"`，它只在已登记目录下新建 `.claude/settings.local.json`。若有现成设置，程序会拒绝覆盖。把打印的各项追加到对应的 `hooks` 事件数组，保留原有权限和钩子。
- **用户级**　按需合并至 `~/.claude/settings.json`。若配置了 `CLAUDE_CONFIG_DIR`，使用相应设置目录。不要同时在多个作用域重复安装。默认仍只接收登记过的项目。

生成的命令包含本机绝对路径，勿提交生成的个人设置文件。按客户端要求在受信任项目中检查钩子。用 `/hooks` 核对已加载的处理器。旧版若不支持某个事件，可先保留本机支持的事件并重新检查。使用方式见 [官方接入说明](https://code.claude.com/docs/en/hooks-guide)。

在另一个终端启动 `python3 app.py`，切到“实时工位”。在 Claude Code 中发出一次实际请求，再查看 `python3 cyberctl doctor`。沙盒里出现 Claude Code 人物只证明界面可以展示示例数据。

## 事件映射

| 原生事件 | CW/1 行为 |
|---|---|
| SessionStart | 建立映射，打开历史会话不会单独计作开工 |
| UserPromptSubmit | 开工。优先采用 prompt_id 区分轮次 |
| PreToolUse | 只匹配 AskUserQuestion，转为等待回答 |
| PermissionRequest | 标记等待操作确认。采集器不替用户作决定 |
| PostToolUse | 恢复工作、更新阶段、按需发送心跳。已有会话缺少首次开工时可恢复登记 |
| PostToolUseFailure | 记录工具出错的通用状态。仅明确中断时离座 |
| Stop | 结束本轮，工位待命，不增加任务完成数 |
| StopFailure | 本轮因服务错误停止，标为中断 |
| Interrupt | 本轮中断，任务结果未知 |
| SessionEnd | 工位签退。若宿主未送达退出事件，仍按已有超时规则处理 |

接入后使用 `source=claude`、`group=claude`、`queues.claude`。同一会话在相同项目下保留工位号，工具回调按可用的 tool_use_id 去重，携带 agent_id 的子代理和队友回调不单独开工位。缺少 prompt_id 时采用本地执行段号，无法完全分辨不带 ID 的乱序或重复事件。工具失败和普通回复结束都不能证明整项任务是否通过验收。

仅选择必要的 ID、工作目录、事件和工具类型。路径证据只供本地自适应项目识别使用。CW/1 不包含对话、工具原文或会话路径。v0.4 的独立消息通道默认保存主线程正常 Stop 事件中的 last_assistant_message（若提供）。见[按项目关闭](channel.md)。观察型命令不输出授权或阻断决定，失败时可检查本机诊断信息。Codex 专用的轮次补登接口不用于 Claude Code。

## 升级与验证

- SQLite 用户直接更新程序与前端。旧版 HTTP 接收端应和上传端同时升级。
- 使用 Notion 时，需要在状态表和历史表的 source 下拉选项中增加 `claude`，保留原有选项。检查 [字段清单](../examples/notion-fields.json)，再执行 `python3 cyberctl check`。若有自建的每日摘要表，记得同步来源枚举。
- 模拟测试可运行 `python3 -m unittest discover -s tests` 和 `python3 tests/smoke.py`。无需装 Claude Code。
- 真机验证建议覆盖发起请求、读文件、请求确认、用户中断、恢复对话和退出。核对重复工具事件不会重复登记，停止回答不会计入完成。反馈时只提供版本、操作步骤、脱敏后的事件名和预期状态，不附聊天或日志原文。
