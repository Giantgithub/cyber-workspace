# 长任务与计划休眠

[English](presence.md) · [中文首页](../README.zh-CN.md)

满两小时仍没有新的进展或观测时，无活跃作业和唤醒计划的动态待核实工位移入队列。详见[时间轴与工位规则](progress.zh-CN.md)。

## 先体验

在 v0.4.3 解压目录中执行 `python3 app.py`。打开[本机工作台](http://127.0.0.1:8765)，切换到中文，进入「沙盒演练 → 长任务演练」。依次选择持续运行一小时、计划休眠、唤醒逾期和确认恢复。点击对应小人可以检查各时间点。演练只修改画面中的示例数据。

## 界面如何判定

| 观察到的事实 | 显示和行为 |
|---|---|
| 最近一次工作事件之外没有新证据 | 10 分钟内工作中，满 10 分钟显示暂无进度上报，满 30 分钟显示状态待核实 |
| 宿主持续确认同一轮仍在运行 | 即使一小时没有输出，也能显示持续运行；连续 3 个核查周期缺少确认则改为待核实 |
| 用户确实需要回答或审批 | 一直保留等你确认，不能因超时自动消失。静默补登不再产生 wait |
| 有明确休眠起点和计划唤醒时间 | 显示计划休眠与倒计时。到点先等恢复信号，宽限期满仍无证据则标记唤醒待核实 |
| 真实恢复、取消、换轮或结束 | 同轮恢复才重新确认活跃。取消计划后先待核实。更新的业务事件或结束事件覆盖旧观测 |
| Agent 休眠而计算任务继续 | 线程与后台作业各自计时。作业退出不能自动计入正式交付 |

详情分开显示最近进展、最近观测、设备连接、休眠起点和唤醒时间。证据不足时不从设备在线、进程名、窗口或旧 PID 推断工作情况。图中时间按浏览器时区显示。

## 真正启用只读存活核查

在运行采集器的电脑上，用同一 Python 环境执行 `python3 -m pip install -r requirements-channel.txt`。设置 `CW_CODEX_SOCKET` 为本人可信的、正在运行的 Codex App Server Unix 套接字绝对路径。以下两种方式任选其一。

```sh
# 本机工作台
python3 app.py --observe-codex

# 或用当前设备连接远端工作台，替换实际 HTTPS 根地址
python3 cyberctl connect https://your-workspace.example --observe-codex
```

只读模式不发送任务、不替用户审批。已主动启用 `--codex` 的用户同时拥有核查与控制能力，两种参数不能同时使用。不要运行重复的同步器。核查仅匹配登记过的本机目录、已加载线程和最近一轮的 ID，以无结束时间的 inProgress 为运行证据。只取元数据，不读取聊天、模型回复或工具日志，不产生模型调用。后台补登不能替代这个核查。

设备端 `CW_OBSERVE_SECONDS` 默认为 60 秒，可设 30–300 秒。服务端 `CW_WAKE_GRACE_SECONDS` 默认为 300 秒，可设 0–3600 秒。设备与服务器应校准时钟。普通工具回调仅提供单次观测，未启用周期检测时仍按 10 和 30 分钟规则回退。

## 如何识别计划休眠

先执行 `python3 cyberctl hooks codex` 查看生成的完整配置。已有七项钩子时只合并缺少的 PreToolUse 项，保留其他配置并在客户端审阅。新配置只匹配 clock.sleep、clock__sleep 或 mcp__clock__sleep，要求同一轮次和调用编号，以及整数毫秒的 duration_ms 或 durationMs。匹配的 PostToolUse 表示工具返回。真实客户端是否产生这组回调仍需实机确认。不会从“等半小时”这样的聊天文字猜测唤醒时间。

若客户端不提供该回调，可信的调度器可使用本机适配接口。通过 `agent-event` 的返回值或成功的 `bind` 获取当前匿名 event_id、turn_id。不要向通道发送原始会话号、绑定凭证、命令、对话或日志。

```sh
# 以下为字段示例。替换为真实业务事件号、匿名轮次号，以及计划唤醒的 Unix 秒时间戳。
wake_at=$(( $(date +%s) + 1800 ))
python3 cyberctl observe --stdin <<JSON
{"event_id":"agent.example.worker:2","turn_id":"t123","kind":"sleeping","wake_at":$wake_at}
JSON
```

wake_at 必须是观测之后一年内的具体时间，上例演示 30 分钟的计划。延迟转发时用 observed_at 保留原始观测秒数。运行期间按核查周期上报 running，只有在调度器确认实际运行时才发。真实恢复用 resumed，取消计划用 cancelled。普通 running 不会覆盖已有的休眠计划。业务事件变更后重新取得最新事件号。对话停止仍使用正常的 Stop 或终止事件。

## 后台作业如何接入

作业由父线程所在设备的可信适配器登记，实际计算可在远端。适配器应先核对调度器作业编号。在注册前取得该父线程当前 event_id。

```sh
python3 cyberctl runner --stdin <<'JSON'
{"parent_event_id":"agent.example.worker:2","job_id":"run-42","event":"start","summary":"正在计算第四组场景。"}
JSON
```

后续用返回的作业 event_id、turn_id 独立上报 running。出现新里程碑才提交 activity。结束时用同一个原始 parent_event_id 和 job_id 提交 checkout 或 interrupt 以及一句话说明。新作业使用新运行编号。正式交付继续走任务登记与结果核验。

## 升级和回退

先备份部署数据和旧 Hook 配置，再升级服务端，最后升级设备采集器。CW/1、Notion 列和业务事件号保持兼容。新通道在独立 SQLite 表里保留每条流的最新观测，按设备、项目、工位、轮次、业务事件与观测序号校验。单纯的存活观测不写入 Notion 流水，不刷新交付数，也不会让原有指令因事件号变化失效。计划休眠时不允许从网页直接追加指令。

仅升级网页或只使用 Notion 的设备可以得到保守的静默显示，但精确的持续运行和休眠状态还需要配套通道。回滚时恢复配套软件和旧配置。测试覆盖虚拟时钟、模拟 Hook、HTTP、WebSocket 和隔离 Codex App Server 加模拟模型，未验证真实生产账号、外部作业调度器和原生休眠回调。可运行 `python3 -m unittest discover -s tests -p test_presence.py` 复查时间边界。
