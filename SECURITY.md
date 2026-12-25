# Security and privacy

[简体中文](#安全与隐私) · [Deployment](docs/hosting.md) · [Connector permissions](docs/connectors.md)

Cyber Workspace is a single-owner dashboard. Use one isolated installation per trust boundary. The local Python preview is unauthenticated and binds only to loopback. Other processes on the same machine may have access. Never expose that preview with a public proxy.

## Hosting

- Hosted mode requires a unique, high-entropy CW_ADMIN_TOKEN of at least 32 non-space ASCII characters. Use a password manager. A signed-in owner can read replies, configure integrations and send instructions that may cause real work on a connected computer. Keep the device's existing approval policy.
- Use HTTPS outside loopback. Preserve Host and Origin. The owner session is stored in memory for up to eight hours with an HttpOnly, SameSite cookie. The cookie is Secure outside loopback. Requests using browser authority require a matching origin and a custom header. Sign out after use. Changing the owner key and restarting ends existing sessions but does not revoke independent connector keys.
- The settings console generates separate, revocable connector keys. Plain keys are displayed once. The server keeps their digests. Device keys are scoped to their device. Reader keys can read status and replies for selected projects. An event writer can create records across projects. Only trust authorized producers.
- Give the [external supervisor](docs/monitor.md) only its own key. Questions share selected summaries. Optional monitoring adds scoped state, milestone history and advisory alerts. Enabling reply access allows this connector to request the latest final reply for each session in that project. Keep it off unless needed. The role cannot send instructions or approve actions. Treat advice as untrusted text. External model providers may retain or bill submitted questions.
- The Notion token entered in Settings is retained in process memory only. Optional environment-supplied secrets are the deployer's responsibility. Do not log request bodies, headers, credentials or raw hook payloads.

The [timeline](docs/progress.md) and its exports contain project and stream identifiers, activity labels and shared summaries. Filenames in those summaries are opt-in. Reply capture and its permission checks remain separate. Review exports before sharing.

## Data on disk

Use a private CW_HOME, private backups and a trusted installation directory. SQLite data is not end-to-end encrypted. The server administrator can access stored content. Keep test and production directories separate.

Normal stop events can include a final reply. Supported recognized projects save this text by default and upload it when a remote destination is configured. On-demand viewing limits what the client retrieves, not what the paired server receives. Final replies and command records expire after seven days on the server. Consultations expire after 24 hours. The status archive and short summaries have separate retention. Secret matching can miss sensitive content. Disable a project locally before its first event if the content should not be stored. Setting changes cannot erase copies already made by another client, an integration or a backup.

Review published names, project aliases, summaries, screenshots and selected hook scopes. Never commit a live queue, project-specific hook file, credential or .env file. Use the hosting platform's private vulnerability reporting channel when available. Share sanitized steps and version information, never real credentials or private work.

## 安全与隐私

赛博工位按单一所有者设计。不同信任范围请分开部署。Python 普通预览无登录，仅限本机回环地址，不要通过公网代理开放。同机其他进程仍可能访问。使用连接设置请启动受保护模式。

- 托管服务必须使用独立的高强度管理员密钥（至少 32 个非空白 ASCII 字符），外网必须通过 HTTPS 访问。保留 Host 与 Origin。浏览器会话最长 8 小时，退出或重启服务时失效。管理员可读取正文、配置系统和发送可能导致实际操作及费用的指令。保留原生审批。
- 页面生成的连接密钥只显示一次，服务端仅保留摘要。更换管理员密钥不会撤销连接密钥，请分别撤销。设备按设备 ID 授权。只读密钥限制项目。事件写入密钥只授予可信程序。[主管](docs/monitor.zh-CN.md)使用专用密钥。除主动提问外，可按项目另外授权查看状态和里程碑、回写提醒。开启正文权限后主管可逐个请求该项目各进程最新一轮的最终回复。主管不能派单或审批。外部模型有独立的数据留存与计费政策。
- 网页输入的 Notion 密钥只在服务端内存保留。服务器的环境变量、数据目录与备份均需限制访问。不要记录请求正文或认证头。数据库没有端到端加密，服务器管理员可以接触内容。
- 具体项目默认保存客户端提供的最终可见回复，设置远端后先上传再按需查看。服务端正文和指令记录保留 7 天，咨询保留 24 小时，原状态历史和短摘要独立留存。敏感识别可能漏检。私密项目应在首次采集前于设备侧关闭。已交给外部程序或进入备份的数据无法通过工作台直接撤回。
- 仅在受信任的路径安装钩子，检查授权范围、项目别名、摘要和截图。不要提交真实配置、密钥、队列或日志。发现问题时通过私有安全报告渠道提供脱敏的复现步骤与版本。

[时间轴](docs/progress.zh-CN.md)和导出文件包含项目和进程标识、动作标签及共享摘要。文件名默认关闭。正文采集和读取单独授权，对外分享前请检查导出内容。
