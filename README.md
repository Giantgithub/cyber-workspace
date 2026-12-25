# Cyber Workspace

**English** · [简体中文](README.zh-CN.md) · [Deployment guide](docs/hosting.md) · [Connectors](docs/connectors.md) · [Download v0.4.3](https://github.com/Giantgithub/cyber-workspace/archive/refs/tags/v0.4.3.zip)

> **New in v0.4.3** · [Progress and daily timeline](docs/progress.md). Open **Projects → Today’s timeline** to see what changed, review the steps behind a result and export a day of work. Reply excerpts are available on demand.

A self-hosted workspace for AI sessions that started in different tools, projects and weeks. Keep working in your usual client. Open the office to see who needs your attention, or return to a project to find the thread that produced a result.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace)

**Render uses a paid web service and persistent disk.** Review the cost before creating resources. For a local preview, Python alone is enough.

![The 3D office showing active sessions and requests for input, using demo data](docs/office-en.png)

## Try it

The source archive includes the built interface, the Python server and the device collector. You can use it without installing Node.js, configuring a model or connecting Notion.

| Where | Start | What to do next |
|---|---|---|
| Your computer | Run `python3 app.py` from the extracted folder. Requires Python 3.9+ on macOS or Linux. | Open [the local office](http://127.0.0.1:8765). Switch between **Office** and **Projects**. Demo activity stays separate from live sessions. |
| Docker Compose | Run `sh start-docker.sh` in the extracted folder. Requires Docker with Compose v2 and OpenSSL. | Open [localhost](http://127.0.0.1:8765). On first setup the helper saves a random owner key in a private `.env` and shows it in your terminal. |
| Your own HTTPS site | Click [Deploy to Render](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace). Review and approve the Blueprint. | Copy the generated `CW_ADMIN_TOKEN` from the service's **Environment** page. Sign in at the service URL and open **Settings**. |

A plain local preview binds only to loopback. For local connection management use `python3 app.py --manage` and enter a random owner key of at least 32 ASCII characters. See [deployment, storage, upgrades and recovery](docs/hosting.md).

## Find a session again

Each project keeps an index of current and past sessions. Select a portrait to filter its work. A completed turn, a running background job and a verified task result have different meanings. Counts of verified results use registered task ownership and history receipts.

![Five roles with multiple active and historical sessions in the project view](docs/projects-en.png)

- **Office** shows work as it happens. A character can sit down, work, ask for input or leave. Project colors are shared across tools.
- **Projects** groups registered roles and their sessions. A thread that moves to another project keeps its earlier activity under the original project.
- **Messages** opens the latest available final reply on demand. On supported sessions, you can send a follow-up from a phone or desktop and check its receipt.
- **Supervisor** is optional. Ask a question with up to eight selected updates or enable periodic checks in **Settings → Supervisor**. Reply access needs a separate grant. The supervisor cannot send instructions or approve actions.
- [Long-running work](docs/presence.md) tracks activity, execution evidence and scheduled wakes separately. Try **Demo → Long task demo** without a model.

## Review the day

Follow each turn from the initial description to the latest step. Filter by project and export Markdown or JSON Lines. Upgrade the dashboard and collector together.

![Progress and reply excerpts with synthetic data](docs/timeline-en.png)

## Connect real work

The hosted dashboard cannot see your computer by itself. Install the collector on each machine that runs agents. Use a fresh folder for a fresh device identity. Do not copy a live `.cwdata` directory to another device.

**Before pairing**, decide what can leave the computer. Recognized projects capture available final replies by default. A configured remote connection uploads them before you open the viewer. The server keeps replies for seven days. To exclude a private project, run `python3 cyberctl replies example off` using its actual project key before the first event. Your original client remains responsible for permissions.

1. On the agent computer, open the extracted folder and register an absolute project path. Replace the URL with your dashboard origin. For Docker on the same computer use `http://127.0.0.1:8765`.
   ```sh
   python3 cyberctl register "/absolute/path/to/project" example "Example"
   python3 cyberctl connect https://your-workspace.example
   ```
2. Copy the printed device ID into **Settings → Devices**. Create a device key, save it in a password manager and enter it at the hidden terminal prompt. Leave the collector running. It verifies the destination before sending pending events and replies.
3. In a second terminal in that same folder, print the hook configuration for the client you use.
   ```sh
   python3 cyberctl hooks codex
   python3 cyberctl hooks antigravity
   python3 cyberctl hooks claude
   ```
   These commands print JSON. Review and merge only the relevant configuration in your client. Do not overwrite existing hooks or install the same hook twice. See [client setup](docs/connectors.md#client-hooks).
4. Start a task in that project. Choose **Live**. Confirm the right project and device appear, then check a completed turn in **Messages**. For a single-machine Python setup, the local server already consumes its own queue. Skip remote pairing when the collector and server share a local data directory.

## What works in v0.4.3

| Client | Status and projects | Replies and control |
|---|---|---|
| Codex | Hooks and adaptive project routing | Final text when provided. Optional control for matching loaded threads. Tested with a real isolated App Server and a simulated model. See [requirements](docs/connectors.md#codex-control). |
| Antigravity | Hook-based activity and workspace routing | Final text only when supplied by the adapter. Native two-way control requires a host integration. |
| Claude Code | Experimental hooks, desks and queue | Tested with synthetic hook events. **No end-to-end test with a real Claude Code client.** |
| Other agents and tools | Event API, fixed roles or local adapter | Bind the adapter to its original turn to receive instructions and acknowledge them. |

Sending a message requires a compatible, online receiver. A device can receive a queued instruction without the agent accepting it. An accepted instruction is not evidence that the task succeeded. If a laptop sleeps, the server shows the last synchronized information.

## Monitor selected projects

In **Settings → Supervisor**, issue a dedicated key. Enable questions and start monitoring for the projects you choose. Run the connector from the release folder on an always-on machine, replacing the sample URL. Enter the key when prompted.

```sh
python3 -m extensions.supervisor --workspace https://workspace.example --monitor-only
```

Checks run immediately and then every 20 minutes. The live office shows alerts and the last check time. The [monitor guide](docs/monitor.md) covers custom connectors, permissions and alert rules.

## Connect other systems

Use **Settings** to issue and revoke device, supervisor, project-scoped reader and event writer keys. You can also control reply capture by project and import two existing Notion data sources. The bundled external supervisor connector can call a compatible Chat Completions endpoint on a trusted machine.

- [Setup examples and API contracts](docs/connectors.md) cover external systems, the supervisor, Notion and direct replies.
- [Security and privacy](SECURITY.md) covers the single-owner trust model, data retention and exposure limits.
- [Deployment check](https://github.com/Giantgithub/cyber-workspace/actions/workflows/deployment.yml) builds the Compose service and checks sign-in and persistence across container recreation.

## Customize

The server and collector are Python, and the interface uses React, TypeScript, Three.js and Vite. Source and prebuilt files are both included. Edit the source in `web/src` or `web/public`, then rebuild `static/`.

```sh
python3 -m unittest discover -s tests
python3 tests/smoke.py
python3 tests/console_smoke.py
cd web
npm ci
npm test
npm run build
```

For optional WebSocket and Codex integration tests, install `requirements-channel.txt` in a virtual environment. Use synthetic data and keep runtime credentials outside the repository.

[MIT License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
