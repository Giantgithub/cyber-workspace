# 部署赛博工位

[English](hosting.md) · [首页](../README.zh-CN.md) · [设备与外部系统接入](connectors.zh-CN.md)

网页已经打包。服务端保存工位、项目历史、最终回复和设置，采集器安装在实际运行 Agent 的电脑上。部署服务端不会自动挂载个人目录或运行模型。

## Docker Compose

使用支持 `--wait` 的 Docker Compose v2。首次启动脚本还需要 OpenSSL。可以[下载压缩包](https://github.com/Giantgithub/cyber-workspace/archive/refs/tags/v0.4.3.zip)进入解压目录，或者用以下命令获取指定版本。

```sh
git clone --branch v0.4.3 --depth 1 https://github.com/Giantgithub/cyber-workspace.git
cd cyber-workspace
sh start-docker.sh
```

打开[工作台](http://127.0.0.1:8765)。首次运行且没有现成配置时，脚本会生成随机管理员密钥并写入权限受限的 `.env`，只在首次交互终端显示。请存进密码管理器。已有文件不会被覆盖。若已有密钥管理系统，可直接注入至少 32 个非空白随机 ASCII 字符的 `CW_ADMIN_TOKEN`，然后执行 `docker compose up -d --build --wait`。

容器以 UID/GID 10001 运行，根文件系统只读，持久数据位于名为 workspace_data 的 Compose 卷内，挂载到 `/data`。默认只映射宿主机回环端口。双向传输可以使用同一个 HTTP 服务，无需再架设单独的 WebSocket 服务。

```sh
docker compose ps
curl -fsS http://127.0.0.1:8765/healthz
docker compose stop
docker compose start
```

健康检查返回 `{"ready": true}` 代表服务可用。真实设备连接请在「实时数据」另行核对。手机从外网访问时，给回环端口配置带认证的 HTTPS 网关，正确转发用户访问的 Host、Origin 和 Cookie。不要公开明文 HTTP 端口。配对时使用手机和电脑都能访问的 HTTPS 地址。

## 一键部署到 Render

[![部署到 Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace)

1. 登录 Render，核对[部署配置](../render.yaml)。该方案使用一个**付费 Starter 实例**和 1 GB 持久磁盘。确认账号、地区与费用后再创建资源。
2. Render 将构建仓库内的 Dockerfile，自动提供 PORT 和随机的 CW_ADMIN_TOKEN。健康检查路径为 `/healthz`。数据写入 `/data`。
3. 在该服务的 Environment 页面查看管理员密钥并私下保存。打开平台提供的 HTTPS 网址，登录后进入「设置 → 设备」。
4. 按[接入说明](connectors.zh-CN.md)分别配对各台电脑。直连不依赖 Notion，可选接入主管和其他系统。
5. 默认关闭自动部署。升级前先备份并检查新版本，通过 Render 手动部署，保持原磁盘挂载。SQLite 版本按单实例设计。

官方说明见 [Render 部署按钮](https://render.com/docs/deploy-to-render)、[Blueprint 配置](https://render.com/docs/blueprint-spec)和[持久磁盘](https://render.com/docs/disks)。

## 本机 Python 运行

`python3 app.py` 启动仅限本机的无登录预览。进入连接管理请执行 `python3 app.py --manage`，在本机交互终端隐藏输入密钥。每次重启可以输入同一密钥，也可在进程环境中注入 CW_ADMIN_TOKEN。新目录默认使用全新的本机数据目录，请让同一设备的采集器和 Hook 共用一个 CW_HOME。

| 配置 | 用途 |
|---|---|
| CW_ADMIN_TOKEN | 监听非回环地址时必填。浏览器登录最长 8 小时，重启服务后需要重新登录 |
| CW_HOME | 源码模式默认使用 .cwdata，容器默认使用 /data。目录应仅对本人开放 |
| CW_TIMEZONE | 统计时区，默认 UTC。导入记录前选定 IANA 时区 |
| PORT | HTTP 端口，默认 8765，云平台可以动态指定 |
| CW_NOTION_TOKEN | 选填。如果希望只读导入在重启后自动恢复，需将该令牌明确注入服务端 |
| CW_SUPERVISOR_PROJECTS | 可选的项目键白名单，以英文逗号分隔。每个项目仍需手动启用主管 |
| CW_SUPERVISOR_WAIT_MINUTES | 主管提示等待确认过久的阈值，默认 30 分钟 |
| CW_WAKE_GRACE_SECONDS | 计划唤醒后的宽限期，默认 300 秒 |
| CW_AGENT_ALIASES | 兼容旧版自定义来源，英文逗号分隔，按普通 agent 接收。默认关闭 |

升级到 v0.4.3 时，配套更新工作台和每台设备上的采集器，启用[进度详情](progress.zh-CN.md)。可选的外部连接器见[巡检指南](monitor.zh-CN.md)。原有咨询权限不会自动扩大。原先使用特定提供方启动脚本的常驻角色，可改用 `python3 -m extensions.agent`，在发送端用 `CW_TEAM_PREFIX` 保持原进程前缀，默认值为 team。

Compose 中新增环境配置时，按需在服务的 environment 或私有覆盖文件中指定。不要把宿主机整个环境和密钥目录交给容器。

## 备份、升级和恢复

1. 停止服务后完整备份数据目录或命名卷，包括 SQLite 辅助文件。备份含敏感信息，管理员密钥另外保存。
2. 升级时沿用原 Compose 项目名及数据卷。切换代码或解压到新目录后，明确指定复用原卷。重新构建并核对健康检查、登录、项目历史、设备连接和回复开关。移除卷会导致数据丢失。
3. 回滚时先停止服务，恢复对应快照并启动旧镜像。重新接入采集器前核对未完成指令。不要让两个服务实例共用一个数据库。
4. 管理员密钥丢失时，在宿主机更换 CW_ADMIN_TOKEN 并重启。已生成的连接密钥需要在设置中单独撤销。暂停主管会取消待答问题，已经发送到外部的内容无法收回。

## 常见问题

| 现象 | 检查位置 |
|---|---|
| 服务启动失败 | 管理员密钥缺失、太短或与其他权限共用。托管模式会拒绝启动 |
| 登录后回到登录页 | 确认使用 HTTPS 或本机回环地址，检查代理转发的 Host、Origin 与浏览器 Cookie |
| 实时数据为空 | 演练不会生成真实记录。检查项目目录、钩子审阅、设备 ID 和采集器运行状态 |
| 工位消息有数据，项目空间为空 | 仅运行 channel 不能同时写入 CW/1 历史。使用配对命令 connect 或已配置的事件同步方式 |
| 重启后找不到数据 | 确认沿用原数据卷并挂载到 /data |
| 数据目录权限不足 | 确保 UID 10001 可以写入 /data，推荐保留默认命名卷 |

上线前查看[安全与隐私说明](../SECURITY.md)。
