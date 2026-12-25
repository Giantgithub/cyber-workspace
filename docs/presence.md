# Long-running work and scheduled rest

[简体中文](presence.zh-CN.md) · [Home](../README.md)

A session may stop producing visible output while a job is still running. The office, project view and messages now use the same execution evidence. Device contact, the last recorded progress, the latest execution observation and the planned wake time are separate fields.

After two hours with no new activity or observation, an unverified dynamic desk with no active job or wake plan moves to the queue. See [timeline and desk rules](progress.md).

## Try it locally

In the extracted release folder, run `python3 app.py`. Open the local office, choose **Demo → Long task demo**, and try running for an hour, resting, an overdue wake and confirmed recovery. The sample session with a background job keeps the job active while the worker rests. Click its name for the timestamps. The controls affect sample data only.

| Evidence for a dynamic session | Display |
|---|---|
| Recent start or activity, no continuing observer | Working. At 10 minutes without activity, No recent update. At 30 minutes, Unverified. |
| Current host confirms the same loaded turn is still in progress | Working or Still running. If three observer intervals pass without confirmation, Unverified. |
| Explicit request for user input | Needs input, even after 30 minutes. Recovery no longer emits wait for a quiet session. |
| Explicit rest, with a wake deadline | Sleeping until the deadline, then Awaiting wake. After the grace period, Wake unverified. A timer alone never resumes work. |
| Matching resume, cancellation, new turn or terminal event | Resume confirms execution. A cancellation alone leaves the session unverified. A new business event supersedes the previous observation. |
| Background job | Separate stream and clock. The worker can sleep while its job runs. Job checkout is not a verified project result. |

## Enable read-only Codex checks

Install `requirements-channel.txt` in the collector environment. Set `CW_CODEX_SOCKET` to the absolute path of your own running Codex App Server Unix socket. Use exactly one of the following on the machine running the agent.

```sh
# Local office and local agent
python3 app.py --observe-codex

# Or a paired remote office
python3 cyberctl connect https://your-workspace.example --observe-codex
```

The read-only option sends no instructions or approval decisions. Existing users who explicitly enable `--codex` get the same checks plus command control. Do not run both options or duplicate the collector. The read-only probe checks loaded thread IDs against registered local bindings and reads only the newest turn with itemsView=notLoaded. It requires a matching turn ID and inProgress status with no completion timestamp. It does not open chat files or issue model requests. A different device, an idle process or an old directory listing cannot refresh a turn. The separate metadata backfill is not an execution monitor.

A new, narrowly matched PreToolUse hook can recognize an explicit clock sleep. Run `python3 cyberctl hooks codex`, review the generated entry and merge only the missing part into your chosen scope. Review it in the native client. A matching PostToolUse clears that plan. The adapter accepts clock.sleep, clock__sleep or mcp__clock__sleep with an integer duration_ms or durationMs and a matching tool_use_id. Hook availability and names vary. Real client sleep callback delivery has not been verified. Without these callbacks, use the scheduler adapter below. The system never infers a wake deadline from a text prompt, an apparent pause or an OS process.

## Scheduler contract

Use the collector's private device directory. A trusted launcher can get the anonymous event_id and turn_id from an agent-event response or a successful bind. Never send a bind handle, native IDs, a shell command, an output log or transcript as an observation. For a scheduled pause, supply an explicit future Unix time in **seconds**. Substitute the actual active event, turn and timestamp.

```sh
wake_at=$(( $(date +%s) + 1800 ))
python3 cyberctl observe --stdin <<JSON
{"event_id":"agent.example.worker:2","turn_id":"t123","kind":"sleeping","wake_at":$wake_at}
JSON
```

This example schedules a 30-minute rest. Use a time within one year of the observation. If the scheduler queues a report locally, pass its original observed_at timestamp in seconds. Omit it only for a live check. A scheduler should report running once per configured interval while it has reliable evidence. Use resumed when the same execution has actually woken and cancelled when its sleep plan is withdrawn. A routine running report never erases sleep. Use the latest business event ID after each real progress change. Send Stop or the normal terminal event when the turn has ended.

For an independent execution, register the job once on the parent device. A trusted adapter on that device should verify the remote scheduler's run ID before reporting it.

```sh
python3 cyberctl runner --stdin <<'JSON'
{"parent_event_id":"agent.example.worker:2","job_id":"run-42","event":"start","summary":"Running scenario four."}
JSON
```

Use the returned runner event_id and turn_id for its own running observations. Send activity only for a new milestone. Send checkout or interrupt with the same original parent_event_id and job_id and a short summary at the end. A new job must have a new run ID. Only the existing task result protocol can award a verified completion.

## Transport, compatibility and tests

- The existing authenticated channel exchange gains an optional observations array. Each element is scoped to device, stream, project, turn and event with a revision, observation time, kind, cadence and optional wake time. The device keeps the latest pending observation; only the matching revision is acknowledged. An old observation cannot supersede a new turn. Observations do not change the event ID, generate Notion activity, refresh task counts or invalidate a pending command. Sleeping workers cannot be steered through the dashboard.
- CW_OBSERVE_SECONDS controls device checks, default 60, range 30–300. CW_WAKE_GRACE_SECONDS controls server grace, default 300, range 0–3600. Use synchronized clocks. Ordinary tool callbacks are individual samples. They do not promise ongoing periodic monitoring.
- Update both ends. Deploy the dashboard before updating the collector. The schema changes add separate SQLite tables. Existing CW/1 payloads, Notion columns and delivery queues remain compatible. Notion-only clients retain the conservative inactivity rules and cannot carry precise sleep observations. Keep a backup of the deployment data and the former hook configuration when upgrading. A rollback should use the matching previous components and configuration.
- Verification uses virtual timestamps, synthetic hooks, loopback HTTP and WebSocket tests, and a real isolated Codex App Server with a simulated model. These tests do not verify your own account, production scheduler or native sleep callbacks. Run `python3 -m unittest discover -s tests -p test_presence.py` for the timing cases.

Protocol references: [Codex App Server](https://learn.chatgpt.com/docs/app-server) and [Codex hooks](https://learn.chatgpt.com/docs/hooks).
