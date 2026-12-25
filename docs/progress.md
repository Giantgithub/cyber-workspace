# Progress and the daily timeline

[简体中文](progress.zh-CN.md) · [Home](../README.md) · [Runtime evidence](presence.md)

In **Projects → Today’s timeline**, choose a date or project, expand a session and follow its recent steps. Select a project name to return to its sessions. The office drawer and project details show the same steps. A session that ran tests and then stopped still shows the test step. Only a separate task result can count as a verified completion.

![Timeline with a reported goal, test step and owner-requested reply excerpt from synthetic data](timeline-en.png)

## What the collector sends

Install the matching collector on each device and restart the service and connector. Existing CW/1 records remain usable. The collector recognizes common file, search, test, build and Git operations from supported tool callbacks. It emits fixed activity labels when steps change. Repeated signals from the same step can still show that a session is running. A command label describes an action, never its exit status.

- Command lines, arguments, search terms, tool output and user prompts are excluded from automatic progress labels. A tool callback without usable metadata can still produce a generic status.
- The optional collector setting `CW_PROGRESS_FILES=1` allows selected source filenames in activity summaries. It defaults to off. Only the basename of a recognized file type is eligible. The filename becomes part of the status archive, including any configured mirrors. Keep this off for sensitive filenames.
- A trusted adapter can explicitly provide `cw_progress` in the local hook or `agent-event` input. Use a short, shareable description of up to 80 characters. The first explicit start or activity description in a turn labels the work. Do not put secrets or conversation text in this field.
- For direct HTTP events use the existing [CW/1](protocol.md) fields `summary`, `summary_kind: "explicit"`, and a stable `turn_id`. The collector automatically maps accepted adapter notes to those fields.

For example, register a test directory and run these two commands from the collector folder. Replace the path with the same registered absolute path in both calls. Leave the normal collector connection running.

```sh
printf '%s\n' '{"cwd":"/absolute/path/to/project","session_id":"map-ui","turn_id":"rev-1","event":"start","cw_progress":"Fix map labels after zooming"}' | python3 cyberctl agent-event --stdin
printf '%s\n' '{"cwd":"/absolute/path/to/project","session_id":"map-ui","turn_id":"rev-1","event":"activity","cw_progress":"Adjusted collision detection and started regression tests"}' | python3 cyberctl agent-event --stdin
```

Use a new turn ID for each request. Report a normal stop with `event: "turn_end"`. Use `final_text` only for a final reply that may be stored under your project's [reply policy](../SECURITY.md).

## Timeline and exports

The timeline groups events by server day, project, stream and turn. Each day of a multi-day turn gets its own activity slice. Without a turn ID each event stays separate. Sequence numbers establish ordering even when deliveries arrive late. Pulses are skipped. The compact display keeps up to eight recent steps and combines adjacent duplicates. The displayed time span covers the first and last events in the slice, including any gaps. The office and project views separately show current runtime evidence.

A visible timeline refreshes every 30 seconds. The date follows `CW_TIMEZONE`, which defaults to UTC. Download Markdown or JSON Lines for the selected day and project. These exports contain status metadata and summaries only. The dashboard uses `GET /api/cyber-workspace/journal` with optional `date=YYYY-MM-DD`, `project_key` and `format=json|jsonl|md`. A protected instance requires the owner session. The local unprotected preview is accessible to other processes on that computer.

## Private results

Select **View reply excerpt** in an owner session to extract a result and a possible follow-up from a retained final reply. This is a rule-based excerpt. Check important details in the original message. No model is called. No extra copy of the excerpt is stored. Missing, expired, cleared or filtered replies may have no excerpt. Old records containing only a stop signal cannot reconstruct missing work.

The owner uses `POST /api/cyber-workspace/channel/digest` with `project_key`, `stream_id` and the end-of-turn `event_id`. The general timeline, status polls and exports never include reply excerpts. A [supervisor](monitor.md) receives status steps only within monitored projects. Its existing restricted `reply` operation also returns a digest when allowed. It still cannot fetch prior replies or use the owner digest endpoint.

## Fixes in v0.4.3

- After two hours without a fresh activity or observation, an unverified dynamic desk moves to the queue. Owners can move an eligible desk earlier. This does not cancel work, approve anything or record a completion. A new event supersedes the manual choice. Explicit waits, planned rest and active background jobs keep their seats.
- New progress while browsing older history restarts pagination at the latest event. Moving a session between projects keeps task IDs and progress from the previous project out of the new one.
- Antigravity stop callbacks accept the final text in either `lastAssistantMessage` or `last_assistant_message`. This compatibility path uses synthetic tests. Actual callback fields depend on the host.
