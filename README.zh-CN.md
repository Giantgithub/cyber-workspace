# 赛博工位

[English](README.md) · **简体中文** · [部署指南](docs/hosting.zh-CN.md) · [连接器与接口](docs/connectors.zh-CN.md) · [下载 v0.4.3](https://github.com/Giantgithub/cyber-workspace/archive/refs/tags/v0.4.3.zip)

> **v0.4.3 更新** · [任务进度与每日时间轴](docs/progress.zh-CN.md)。在「项目空间 → 今日时间轴」按项目和日期浏览本轮步骤。点开可查看结果摘录与待跟进事项，也能导出当天的工作记录。

不同软件里的 AI 线程，有些刚开始工作，有些上个月就已经交付。赛博工位让你继续在原客户端工作，回来时一眼看到谁在等你，也能按项目找回之前的成果和对应线程。

[![部署到 Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace)

**Render 方案使用付费实例和持久磁盘。** 创建前请核对平台报价。只想体验的话，本机有 Python 就能启动。

![使用演练数据展示的 3D 办公室](docs/office.png)

## 先跑起来

下载包已经包含构建好的网页、Python 服务端和本机采集器。直接使用无需安装 Node.js，也无需模型账号或 Notion。

| 部署位置 | 开始方式 | 打开工作台 |
|---|---|---|
| 本机体验 | 在解压目录执行 `python3 app.py`，适用于 macOS 或 Linux、Python 3.9 及以上 | 打开[本机工作台](http://127.0.0.1:8765)，在「实时工位」和「项目空间」之间切换。演练数据与真实数据隔离 |
| Docker Compose | 在解压目录执行 `sh start-docker.sh`，需要 Docker、Compose v2 和 OpenSSL | 打开[本机工作台](http://127.0.0.1:8765)。全新安装会生成随机管理员密钥，保存在私有 `.env`，首次在交互终端显示 |
| 自己的 HTTPS 网站 | 点击[部署到 Render](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace)，核对并确认部署配置 | 在服务的 Environment 页面找到自动生成的 `CW_ADMIN_TOKEN`，用它登录服务网址，进入「设置」 |

网页首次使用默认英文。点击右上角语言选择器切换到中文。本机普通预览只监听回环地址。要使用连接设置，改用 `python3 app.py --manage`，在隐藏输入提示下输入至少 32 个随机 ASCII 字符的管理员密钥。[部署、备份与升级说明](docs/hosting.zh-CN.md)

## 过几周再回来，也能找回原线程

点选项目，再点角色头像，可以同时看到这个角色负责的多条进程。项目汇总会区分本轮结束、后台作业仍在运行和已核验完成的任务。正式完成数依据责任方登记与历史回执计算。

![同一项目中不同角色的当前与历史进程](docs/projects.png)

- **实时工位**用小人的动作呈现工作状态。同一项目使用相同的工服颜色。
- **项目空间**按角色汇总当前及过往进程。线程中途切换项目，原项目仍保留此前的进展。
- **工位消息**按需展开最终回复。支持原线程接收的客户端可以从手机或电脑追加要求，查看发送回执。
- **主管**从外部接入，完全可选。你可以勾选最多 8 条进展提问，也可以在「设置 → 主管」开启巡检。读取正文需单独授权。主管不能派单或审批。
- [长任务与计划休眠](docs/presence.zh-CN.md)分别记录进展、运行证据与计划唤醒时间。打开「沙盒演练 → 长任务演练」即可体验。

## 一天里，各个线程做了什么

时间轴合并同一轮里的步骤，过滤重复进度和心跳。按项目筛选后可导出 Markdown 或 JSONL。升级时请同步更新工作台和采集器。

![使用模拟数据展示进度与回复摘录](docs/timeline.png)

## 接入真实工作

自行部署的网页看不到你电脑里的会话。每台运行 Agent 的电脑都要有自己的采集器。请用独立目录生成设备身份，避免跨设备复制已有的 `.cwdata`。

**先确认同步范围。** 具体项目默认采集客户端提供的最终回复。远端模式下先上传到服务器，点开时才读取。回复默认保存 7 天。私密项目请在首次采集前执行 `python3 cyberctl replies example off`，将 example 换成实际项目键。原客户端的权限审批仍然保留。

1. 在运行 Agent 的电脑上进入解压目录，登记项目绝对路径。把示例网址换成自己的工作台地址。同机 Docker 可以使用 `http://127.0.0.1:8765`。
   ```sh
   python3 cyberctl register "/absolute/path/to/project" example "示例项目"
   python3 cyberctl connect https://your-workspace.example
   ```
2. 把终端显示的设备 ID 填到「设置 → 设备」，创建密钥并保存到密码管理器。回终端隐藏输入密钥，保持程序运行。采集器先验证设备，再同步待发送的状态和回复。
3. 另开终端，进入同一解压目录，按实际客户端选一条命令。
   ```sh
   python3 cyberctl hooks codex
   python3 cyberctl hooks antigravity
   python3 cyberctl hooks claude
   ```
   命令只打印配置。请在原客户端按需合并并审阅，保留已有钩子，避免重复安装。[客户端接入步骤](docs/connectors.zh-CN.md)
4. 在这个项目里开始一轮任务，切换到「实时数据」，确认项目和设备，再到「工位消息」检查最终回复。若只在本机使用 Python 启动的服务且与采集器共用数据目录，本机服务会自动消费队列，可跳过远程配对。

## v0.4.3 支持情况

| 客户端 | 状态和项目识别 | 回复和控制 |
|---|---|---|
| Codex | 原生钩子、自适应项目识别 | 回调有最终文本时可查看。可选接入已加载原线程。验证使用真实的隔离 App Server 和模拟模型，详见[控制条件](docs/connectors.zh-CN.md) |
| Antigravity | 事件采集、工作区归属 | 最终文本取决于适配器。原生双向控制还需要宿主接入 |
| Claude Code | 实验性钩子、独立工位和队列 | 已验证模拟事件，**尚未使用真实 Claude Code 客户端端到端测试** |
| 其他 Agent 和系统 | 事件接口、固定角色或本机适配器 | 通过原会话绑定领取指令并确认接收 |

设备收到、Agent 接收、任务完成是三个不同阶段。工作电脑合盖后，手机可以查看服务器已经同步的信息，新的指令需要兼容的执行端在线才能处理。

## 连接其他系统

在「设置 → 主管」中创建专用密钥，按项目启用咨询并开启托管。在持续在线的主机上进入发行包目录，替换示例地址，按提示输入主管密钥。

```sh
python3 -m extensions.supervisor --workspace https://workspace.example --monitor-only
```

启动时立即检查，随后默认每 20 分钟巡检一次。工作台顶部显示最近巡检时间和提醒。详见[主管接入与巡检规则](docs/monitor.zh-CN.md)。

在「设置」中管理设备、主管、限定项目的只读连接、事件写入密钥、逐项目回复开关，以及 Notion 两张已有数据源的只读导入。随包提供外部主管连接器，可以在可信电脑上对接兼容 Chat Completions 的模型。

- [接入示例与接口](docs/connectors.zh-CN.md) · [隐私和安全边界](SECURITY.md)
- [Docker 自动检查](https://github.com/Giantgithub/cyber-workspace/actions/workflows/deployment.yml) 会构建服务，并检查登录与容器重建后的数据保留。

## 二次开发

服务端和采集器使用 Python，前端使用 React、TypeScript、Three.js 和 Vite。修改 `web/src` 或 `web/public` 后重新构建 `static/`。

```sh
python3 -m unittest discover -s tests
python3 tests/smoke.py
python3 tests/console_smoke.py
cd web
npm ci
npm test
npm run build
```

WebSocket 与 Codex 可选联调需要在独立 Python 环境中安装 `requirements-channel.txt`。请使用演练数据，勿提交实际密钥、队列和个人配置。

[MIT 许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
