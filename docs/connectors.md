# Connect agents and external systems

[简体中文](connectors.zh-CN.md) · [Home](../README.md) · [Deployment](hosting.md)

Sign in to the owner console. **Settings** is the place to issue credentials. Each generated key is displayed once, remains usable until revoked and is stored as a digest. Give the recipient only its own key. Environment-managed credentials are marked separately and must be rotated on the server.

| Settings tab | Access granted |
|---|---|
| Devices | One computer's status events, final replies, command delivery and receipts. Keys are bound to the device ID. |
| Supervisor | Answer submitted questions. Optional project monitoring and separate final reply access. No instructions or approvals. |
| Other systems → Read | Status and final replies for the specified project keys only. |
| Other systems → Post events | A trusted writer may post CW/1 events across projects. No reply reads or command access. |
| Replies | Turn off a project's final replies and clear stored bodies after confirmation. |
| Notion | Optional read-only import of existing state and history sources. |

## Client hooks

On macOS or Linux, use a trusted copy of the release folder on the computer running the agent. The collector requires Python 3.9 or newer. Register each project once. Use a short stable key and a display name. For a directory containing multiple projects add `--container`. The collector uses local path evidence to group subprojects, without uploading their absolute paths.

```sh
python3 cyberctl register "/absolute/path/to/project" example "Example"
python3 cyberctl channel-info
python3 cyberctl connect https://your-workspace.example
```

Enter the device ID under **Settings → Devices**. Issue the key and paste it into the collector prompt. For unattended use, inject CW_DEVICE_TOKEN into the process environment. The key is never a command-line argument. The collector pairs first and then drains pending CW/1 status, history and replies. Keep it running, and stop it with Ctrl+C. On restart use the same data directory, origin and key. A device directory should have one destination and one delivery process.

In another terminal in the same folder, generate the configuration for the client you use. If a new project has no existing hooks or conflicting global configuration, the installer can create a fresh project file. It intentionally refuses to replace existing files.

```sh
python3 cyberctl hooks codex
python3 cyberctl install-hook codex "/absolute/path/to/project"
```

Replace codex with antigravity or claude as appropriate. Review the generated command and trust it in the native client if you choose. For an existing setup merge only the relevant entries. Choose a single scope. See [Codex hooks](https://learn.chatgpt.com/docs/hooks), [Antigravity hooks](https://antigravity.google/docs/hooks/) and [Claude Code hooks](https://code.claude.com/docs/en/hooks).

Registered projects are the default. Adaptive routing uses the latest consistent file and directory signals. Final text is captured only when supplied by a supported top-level stop event. It is separate from the short CW/1 event summary. A recognized project can upload up to 128 KiB per final reply. Secret detection is best effort. To exclude a project, use its effective key before collection.

```sh
python3 cyberctl replies example off
python3 cyberctl replies example status
python3 cyberctl doctor
```

Devices learn remote changes at the next exchange. Local exclusion wins. Disabling replies does not disable command permissions. Device status reporting does not require the optional control adapter.

## Codex control

Install the optional dependency in the environment used by the collector. Set CW_CODEX_SOCKET to the absolute path of your own trusted, already-running Codex App Server Unix socket. Use the command below **instead of** the ordinary connect loop.

```sh
python3 -m pip install -r requirements-channel.txt
python3 cyberctl connect https://your-workspace.example --codex
```

Only a matching registered, loaded native thread can receive input. The adapter checks device, workspace, stream, latest turn and status. A working turn accepts steer. A normally ended turn accepts next. Existing client approvals still apply. The adapter never chooses a thread by its recent activity. Avoid concurrent follow-ups from two clients. See [Codex App Server](https://learn.chatgpt.com/docs/app-server). The isolated test used CLI 0.177.4 with a disposable home and a simulated model; permissions and socket availability on your host still matter.

## External supervisor

For checks without a model, follow the [project monitoring guide](monitor.md). It covers `projects`, `milestones`, `reply`, `scan` and `alerts`. The question connector below can also check monitored projects every 20 minutes.

Issue the supervisor key in **Settings → Supervisor**. Enable only the projects you need. The dashboard does not run an internal model. The bundled connector runs on a computer you trust and forwards only questions submitted by an owner to a Chat Completions-compatible service.

```sh
python3 -m extensions.supervisor --workspace https://your-workspace.example \
  --endpoint https://model.example.org/v1/chat/completions --model your-model
```

Replace both example URLs and the model ID. The process prompts for the supervisor key and the separate model credential. An unauthenticated loopback model can use an empty provider key. For unattended execution use CW_SUPERVISOR_TOKEN and CW_MODEL_API_KEY in the connector environment only. Use HTTPS for remote providers. A submitted question may incur a provider charge. Idle polling makes no model requests.

If you already have an assistant, skip the bundled connector. Use JSON POST under `/api/cyber-workspace/channel/supervisor/` with the supervisor bearer key.

- POST `take` with `{}` every 10–30 seconds. A null request means idle. Otherwise retain id and claim locally and pass only project_key, question and summaries to your assistant.
- POST `answer` with `{"id":"…","claim":"…","text":"…"}`. Claims are single use. Never forward the claim or workspace credentials to a model. Each project allows one open request. It expires after 15 minutes. Consultations are retained for 24 hours.
- A question includes up to eight selected summaries. Monitoring and reply access require additional permissions. It cannot call send, change settings or approve actions. Pausing cancels outstanding requests.

## HTTP API

Use `Content-Type: application/json` and `Authorization: Bearer <connector-key>`. Read-only client keys are scoped to projects. Use the settings-generated writer key only in a trusted backend. The placeholder IDs below are examples.

- POST `/api/cyber-workspace/channel/workers` with `{}` or a project_key. Results have metadata only.
- POST `/api/cyber-workspace/channel/replies` with project_key and stream_id. Default limit is 1. Use before_seq and limit 1–10 for older replies.
- POST `/api/cyber-workspace/events` with the envelope below. Replace at with a current timestamp including offset. Reuse the same event ID and sequence for retries. For a state projection send the same event with origin set to state. Post pulse only as state.

```json
{
  "origin": "history",
  "event": {
    "v": 1, "source": "agent", "actor": "Builder",
    "project_key": "example", "stream_id": "agent.builder",
    "seq": 1, "event_id": "agent.builder:1", "event": "start",
    "status": "working", "at": "2026-01-01T12:00:00Z",
    "summary": "Running the build checks.", "summary_kind": "explicit"
  }
}
```

The owner sends instructions in Messages. They expire after 10 minutes. A receipt progresses through queued, delivered, claimed and accepted. Rejected, expired, stale or uncertain requests need review. Never blindly replay an uncertain request. A custom host can use `cyberctl agent-event --stdin`, `bind agent` and `adapter --stdin` to report status, take input and acknowledge it. See the complete [working protocol test](../tests/channel_smoke.py).

## Notion

For an existing CW/1 deployment, grant a dedicated integration read access to two data sources matching [the field specification](../examples/notion-fields.json). Enter the state and history data source IDs and integration token in **Settings → Notion**. The importer checks the schema, reads an initial seven-day window, then looks for updates about every two minutes. It never writes to Notion or reads page bodies. A token entered in the UI stays in server memory until restart. To resume automatically, inject CW_NOTION_TOKEN on the server and save the two IDs in Settings. Disconnect stops future imports. Imported history remains in the local archive. Use one delivery route per collector.

For tested wire examples see [device pairing](../tests/console_smoke.py) and [supervisor handoff](../tests/supervisor_smoke.py). Additional CW/1 and native adapter notes are available in [Chinese](connectors.zh-CN.md).
