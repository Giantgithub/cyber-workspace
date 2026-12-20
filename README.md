# Cyber Workspace · 赛博工位

用一座可交互的 3D 办公室查看本机多个 AI 工作线程。点选桌边的人物可以看到它属于哪个项目、当前在做什么、上次活动是什么时候。切换项目可以找到跨工具协作的成员。

> **Claude Code 支持（实验性）**　已实现本地 Hooks 接入、项目识别、独立工位和队列。本机仅使用合成事件测试，尚未用真实 Claude Code 客户端完成端到端验证。详见[接入指南与验证范围](docs/claude-code.md)。
>
> **Experimental Claude Code support.** Tested with synthetic hook payloads only. No end-to-end test with a real Claude Code client has been run on the maintainer’s machine.

![用虚构数据运行的办公室](docs/office.png)

## 两步启动

需要 macOS 或 Linux、Python 3.9+ 和系统时区数据。建议使用 Python 3.11 或更新版本。发布包附带已构建的前端。直接运行本地版无需安装 Python 包、Node.js、Notion 或任何模型服务。

```sh
cd cyber-workspace
python3 app.py
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)，首次进入**沙盒演练**。试试让新成员入座、挥手待命、完工离座，或者切到夜灯和轴测视角。沙盒只使用合成数据，演练不会写入实际任务历史。点击 **实时工位** 可查看自己的记录。使用 Ctrl+C 停止服务。

## 接入一个真实项目

在另一个终端进入同一个解压目录，先登记项目根目录、稳定的项目键和显示名称。下面以当前开源项目本身为例。

```sh
python3 cyberctl register "$PWD" workspace "工作台"
python3 cyberctl hooks codex
python3 cyberctl hooks antigravity
python3 cyberctl hooks claude
```

最后三条命令只打印安装配置。确认脚本路径和权限后，按需合并进对应客户端的 Hooks 文件。也可以选择运行 `python3 cyberctl install-hook codex "$PWD"` 创建全新的项目配置。如果已有同类文件，程序会停止，保留用户配置。不会修改客户端信任设置。

- Codex 支持项目和用户两个作用域。项目级配置通常在 `.codex/hooks.json`，用户级通常为 `~/.codex/hooks.json`。只选一个作用域，按客户端要求审阅。详见 [Codex Hooks](https://learn.chatgpt.com/docs/hooks)。
- Antigravity 使用原生回调格式，可合并到 `.agents/hooks.json` 或 `~/.gemini/config/hooks.json`。详见 [Antigravity Hooks](https://antigravity.google/docs/hooks/)。
- Claude Code 支持生成本机 Hooks 配置，已有设置需保留并合并。使用 Notion 的用户请将两表 source 枚举加入 `claude`。详见 [Claude Code 接入指南](docs/claude-code.md)。
- 本地模式下 `app.py` 每约两秒消费本机队列。若单独使用上传端，执行 `./cyber-sync drain` 投递一个批次，`python3 cyberctl doctor` 查看积压、告警和回执。应用和钩子应使用同一个 CW_HOME。独立运行时可定时调用 drain，或在 macOS 用 `python3 cyberctl plist` 打印可审查的启动项模板。
- 只在**受信任的独立程序目录**部署采集器。安装命令会生成绝对路径，移动代码后需重新生成。不要将自己生成的 hooks.json、工程目录和凭据放进公共仓库。

## 自适应项目识别 · v0.2.0

Codex、Antigravity 和 Claude Code 都可以从同一个上级目录启动。登记多项目工作区后，采集器根据最近的工具路径更新工位归属。未经命名的子项目使用匿名标识，工作目录名不会随推断结果上传。

```sh
python3 cyberctl register "/path/to/projects" studio "工作区" --container
python3 cyberctl register "/path/to/projects/client" client "客户端"
python3 cyberctl doctor
```

支持显式子项目、Git 仓库及工作树、九种包与构建标记、普通子目录和跨项目活动。查看[匹配优先级、防抖、匿名化及回退规则](docs/adaptive-projects.md)。

## 最小数据流

```text
三个本机客户端 ── hooks ──► cyberctl ──► 本地 SQLite 队列
                                               │
                        ┌──────────────────────┼───────────────────┐
                        ▼                      ▼                   ▼
                 本地归档（默认）          HTTP 接收器         Notion 两表
                        │                      │                   │
                        └──────────────────────┴── 可选导入 ────────┘
                                               ▼
                            SQLite 归档、状态计算与每日摘要
                                               ▼
                     GET /api/cyber-workspace ──► 3D 办公室
```

**默认行为**　只处理已登记的本机目录，不扫描历史，不上传到外部。状态快照留在 `.cwdata/client/`，归档位于 `.cwdata/workspaces.sqlite3`。没有任何真实团队名册。首次使用时可以离线测试：

```sh
python3 -m unittest discover -s tests
python3 tests/smoke.py
```

第二项测试在随机回环端口创建临时服务器，使用一次性本机凭据，验证 HTTP 投递、重复提交、固定成员、实时入座及每日汇总。测试结束后自动清理自己的临时目录。

## 可选能力

| 需求 | 配置 |
|---|---|
| 只在本机使用 | 默认即可。实时页面在没有事件时保持空白工位 |
| 在多个设备汇总 | 上传端配置 `CW_TRANSPORT=http`，使用受保护的 HTTPS 接收入口 |
| 通过 Notion 中转 | 显式配置两张数据源和专用令牌，使用 `extensions.notion` 导入 |
| 固定成员或 Grok Bot | 用 `--roster` 提供自己的名册。可选的 `extensions.grok` 将外部事件映射为通用角色 |
| 自动识别未登记项目 | 选择启用 `CW_DISCOVER=1`。可识别的仓库使用匿名键，其他目录回退为 unassigned 或 temporary |
| 项目内查看当天状态 | 选择启用 `CW_PROJECT_MD=1`。每个工位每天写一份 Markdown，忽略目录与冲突保护见说明 |
| 旧会话补登 | 自行启用本地 Codex 轮次元数据扫描，默认关闭 |

详见 [接入与运维](docs/integrations.md)、[事件与接口](docs/protocol.md) 和 [隐私与安全](SECURITY.md)。

## 重新构建前端

使用 Node.js 22.12+ 和 npm。在独立开发目录运行：

```sh
cd web
npm ci
npm test
npm run build
```

前端使用 React、TypeScript、Three.js 和 Vite。构建结果位于上一级 `static/`。开发时可在 Python 服务运行期间执行 `npm run dev`，开发服务器会代理本机 API。仓库静态文件仅用于开箱体验，发布更新时应从本次构建依赖图重新收集文件，避免带上旧构建。

## 项目结构

- `app.py` / `manage.py` — 回环服务器、管理入口。
- `cyberctl` / `cyber-sync` — 事件适配、配对、投递、重试和可选补登。
- `cw/` — 数据校验、SQLite、状态机、常驻席位、后台作业、每日聚合。
- `web/src/` — 办公室建模、动画、交互、活动队列、项目和任务统计。
- `extensions/` — 可选的 Notion 同步和 Grok 事件转换。
- `examples/` / `tests/` — 示例名册和自动化测试。

## 许可

项目源代码采用 [MIT](LICENSE)。随包 Web 构建中的第三方组件保留各自的[版权和许可声明](THIRD_PARTY_NOTICES.md)。
