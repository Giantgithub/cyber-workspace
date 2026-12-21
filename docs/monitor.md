# Project monitoring with an external supervisor

[简体中文](monitor.zh-CN.md) · [Home](../README.md) · [Consultations](connectors.md#external-supervisor)

The supervisor is optional. It can flag work for a person to review. Only a person with owner access can send instructions. Approvals stay in the original tool. Monitoring works without a model, an external database or access to session transcripts.

## Start a monitor

1. Use [a protected workspace](hosting.md). In **Settings → Supervisor**, issue a dedicated key for one trusted external connector. Keep the owner, device, event and reader credentials separate. Protect the dashboard with HTTPS outside loopback.
2. Choose a project that has reported activity. Click **Enable questions**, then **Start monitoring**. Existing question permissions stay unchanged on upgrade. Both monitoring and reading final replies start off. A server administrator can limit eligible projects with `CW_SUPERVISOR_PROJECTS=design,docs`.
3. From the release folder on an always-on host, run the command below. Replace the sample origin. Enter the supervisor key when prompted or provide it through the connector's private environment as `CW_SUPERVISOR_TOKEN`. Do not pass keys on the command line.

```sh
python3 -m extensions.supervisor --workspace https://workspace.example --monitor-only --interval-minutes 20
```

The first check runs immediately. Keep the process running under your service manager or run it with `--once` from an external timer every 15–30 minutes. The dashboard alone does not start a scheduler. For a remote host, use the externally reachable origin. For a local Compose instance run the connector on the host with `http://127.0.0.1:8765`.

4. Return to **Live**. The owner sees the last check and alerts above the office and project views. **View project** opens the project. **Mark read** only dismisses the alert. A visible dashboard refreshes its inbox every 30 seconds. If checks stop, inspect the external connector and its credentials. A sleeping collector may leave the server with only its last observations.

The bundled monitor never asks for reply bodies or calls a model. To also answer explicit questions, run the [model connector](connectors.md#external-supervisor) instead of a second monitor. Only submitted questions and their selected summaries go to that model. The consultation connection indicator reflects mailbox polls in the last 60 seconds. A monitoring-only process updates the last check independently.

## Permissions and privacy

| Owner action | Effect |
|---|---|
| Enable questions | The connector can claim a submitted question and up to eight selected summaries. |
| Start monitoring | Adds read access to project status, runner jobs and brief milestone history, plus checks and alert publishing. The initial history position prevents a flood of old completions. Current unresolved risks can appear immediately. |
| Allow on demand | Also requires monitoring and enabled reply capture. A trusted connector can request the latest final reply of any individual session in this project. There is no further prompt per request. |
| Revoke access | Immediately blocks new supervisor reads. The owner's copy remains available. |
| Disable capture and clear replies | After confirmation, deletes stored server replies for the project, disables capture and resets supervisor reply access. A paired device learns the change at its next sync. Turning capture back on requires a separate supervisor grant. |
| Stop monitoring | Clears project alerts, check position and supervisor reply access. Questions still work. |
| Pause supervisor | Also cancels unanswered questions. Revoking the generated supervisor key pauses all projects. |

The server may already hold final replies for up to seven days under its separate [capture policy](../SECURITY.md). An on-demand request uses the stored reply. It never searches client logs. Revocation cannot recall data already sent to another system or backed up. Keep summaries, IDs and custom advice free of credentials and private details. Treat all text as untrusted data.

## What triggers an alert

| Kind | Evidence on the server |
|---|---|
| `waiting` | An explicit request for input has remained current for at least 30 minutes. Override with `CW_SUPERVISOR_WAIT_MINUTES` (1–1440). A quiet session alone never qualifies. |
| `wake_overdue` | A scheduled wake has passed its grace period without a matching resume signal. Default grace is 300 seconds, set with `CW_WAKE_GRACE_SECONDS`. Check the host before assuming failure. |
| `runner_failed` | A runner's current event reports interruption or failure. Missing updates alone cannot establish failure. |
| `result_ready` | A newly archived `task_result` reports `completed`. Regular `turn_end` events do not qualify. This is a request for human review. Verified completion statistics still use the task registry. |

For the first three kinds, the next scan resolves stale alerts automatically. A new completion remains available for review even if a new turn has started. Alerts with the same project, event, kind and wake plan are deduplicated across restarts. Staff can expect up to one scan interval of delay after a threshold is reached. See [execution evidence](presence.md).

## Custom connector protocol

Use JSON POST under `/api/cyber-workspace/channel/supervisor/` with `Authorization: Bearer <supervisor-key>` and `Content-Type: application/json`. Do not forward tokens to a model. Examples use a sample project and session. Use the actual IDs returned by the server.

| Operation | Example request | Response and restrictions |
|---|---|---|
| `projects` | `{}` or `{"project_key":"design"}` | `enabled_projects` and current `items`. Each item includes project, stream, actor, source, event, summary, effective state, reason and timing evidence. The scope is the intersection of owner grants and the server allowlist. It always excludes unassigned, temporary and multi-project sessions. |
| `milestones` | `{"project_key":"design","stream_id":"agent.dev.a","limit":10}` | `items` newest first, excluding pulses, plus `more`. Set `before_seq` to the previous page's last sequence for older entries. Limit 1–30. Only this project's historical segment is returned. |
| `reply` | `{"project_key":"design","stream_id":"agent.dev.a"}` | `item` contains `event_id`, `created` and `text`. Only a matching current end-of-turn event with a retained reply qualifies. A new turn, stale device, missing or expired reply yields no fallback to older text. No history or bulk parameters. |
| `scan` | `{}` | Returns `scanned_at` and up to 100 pending `items` with server-issued IDs. Empty means no action. Pending items survive retries. |
| `alerts` | `{"id":"<id from scan>","advice":"Check the latest job status."}` | Publishes one pending case. Plain text advice is optional, up to 1,200 UTF-8 bytes. The dashboard offers a localized suggestion by default. Duplicate open IDs return `created:false`. |

For each pending case, send its ID to `alerts` once. Retry after transient failures. Skip closed or changed cases (404/409). A 403 signals insufficient permission and a 401 requires a valid key. A custom connector can forward a minimal notice to a separately authorized destination only when `created:true`. The bundled connector sends nothing to third-party messaging services.

Only the owner can POST `settings` with `{"project_key":"design","enabled":true,"monitor":true,"read_replies":false}`, `inbox` with `{}` or `dismiss` with `{"id":"…"}`. The dashboard also uses the owner-session GET `/api/cyber-workspace/supervisor/alerts`. The supervisor role cannot use these operations, the general replies API, device exchange, instruction delivery or approvals.

Run `python3 tests/supervisor_smoke.py` for a disposable local round trip. See [rule and permission tests](../tests/test_monitor.py) for timing boundaries, revocation and retry cases.
