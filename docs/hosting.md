# Deploy Cyber Workspace

[简体中文](hosting.zh-CN.md) · [Home](../README.md) · [Connect a device](connectors.md)

The dashboard ships with a built frontend. One server stores the office, project index, final replies and settings. Collectors run on the computers where agents work. The hosted container does not mount your home directory or start models.

## Docker Compose

Use a current Docker installation with Compose v2 supporting `--wait`. On a new macOS or Linux checkout, the helper also needs OpenSSL. [Download the release archive](https://github.com/Giantgithub/cyber-workspace/archive/refs/tags/v0.4.3.zip) or use Git.

```sh
git clone --branch v0.4.3 --depth 1 https://github.com/Giantgithub/cyber-workspace.git
cd cyber-workspace
sh start-docker.sh
```

Open [the dashboard](http://127.0.0.1:8765). The helper creates a private `.env` once if no key or file exists. Save the displayed key in a password manager. Existing configuration is left intact. If you already use a secret manager, supply a random `CW_ADMIN_TOKEN` (32 or more printable non-space ASCII characters) and run `docker compose up -d --build --wait` instead. Keep the key out of chat, shell history, issue reports and builds.

The container runs as UID/GID 10001 with a read-only root filesystem, a temporary directory and a persistent named volume at `/data`. Compose publishes the port on the host's loopback interface only. The packaged HTTP transport handles both directions. No separate WebSocket service is required.

```sh
docker compose ps
curl -fsS http://127.0.0.1:8765/healthz
docker compose stop
docker compose start
```

A healthy server returns `{"ready": true}`. Check **Live** separately for device activity. When exposing the service to a phone, put an authenticated HTTPS gateway in front of the loopback port and preserve the original Host, Origin and cookies. Do not publish a plain HTTP port to the internet. Use the public HTTPS origin in the pairing command.

## One-click Render Blueprint

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https%3A%2F%2Fgithub.com%2FGiantgithub%2Fcyber-workspace)

1. Sign in to Render and review the [Blueprint](../render.yaml). It creates one Docker web service on the **paid Starter plan** with a 1 GB persistent disk. Confirm the account, region and charges. You can cancel before creating resources.
2. Approve deployment. Render builds the included Dockerfile, supplies PORT and generates CW_ADMIN_TOKEN. The service checks `/healthz` and stores runtime data under `/data`.
3. In the web service's **Environment** page, reveal the generated owner key and store it privately. Open the HTTPS URL and sign in. Go to **Settings → Devices**.
4. Pair each collector from [the device guide](connectors.md). No other cloud credentials are required for direct pairing. The Supervisor and Notion integrations are optional.
5. Automatic deployment is off. Review changes and back up before deploying a newer revision through Render. Keep the original disk attached. This service uses SQLite and is designed for a single instance.

See Render's [deploy button](https://render.com/docs/deploy-to-render), [Blueprint configuration](https://render.com/docs/blueprint-spec) and [disk limits](https://render.com/docs/disks).

## Local Python

Run `python3 app.py` for a local-only preview with no login. For owner controls use `python3 app.py --manage` in an interactive terminal. Reuse your owner key at each restart or inject CW_ADMIN_TOKEN in the server environment. The same device and its hooks must use the same CW_HOME. A new checkout uses a new local directory by default.

| Variable | When you need it |
|---|---|
| CW_ADMIN_TOKEN | Required for any non-loopback bind. Grants owner access. Browser sessions last up to eight hours and end on server restart. |
| CW_HOME | Data path. Defaults to .cwdata in the checkout and /data in Docker. Use a private location. |
| CW_TIMEZONE | Reporting timezone. Defaults to UTC. Select an IANA name before importing history. |
| PORT | HTTP port, 8765 by default. The host platform can set it. |
| CW_NOTION_TOKEN | Optional server secret if the read-only mirror should resume after restarts. Pass it explicitly to the container if used. |
| CW_SUPERVISOR_PROJECTS | Optional comma-separated server allowlist of project keys. Project-level activation is still required. |
| CW_SUPERVISOR_WAIT_MINUTES | Overdue input threshold, default 30 minutes. |
| CW_WAKE_GRACE_SECONDS | Grace period after a planned wake, default 300 seconds. |
| CW_AGENT_ALIASES | Optional comma-separated legacy custom CW/1 source names to accept as agent. Off by default. |

For v0.4.3, upgrade the dashboard and each collector to receive [step details](progress.md). See [supervisor monitoring](monitor.md) for optional checks. Existing question permissions do not expand on upgrade. Migrate any provider-specific team wrapper to `python3 -m extensions.agent`. Set `CW_TEAM_PREFIX` on the sender to preserve the existing stream prefix if needed. It defaults to team.

For optional environment settings in Compose, add only those names to the service's environment section or a private Compose override. Do not mount a credential directory or forward the entire host environment.

## Backup, upgrade and recovery

1. Stop the application for a consistent copy. Back up the whole data directory or named volume, including SQLite sidecar files. Protect the backup as private data. Store your deployment secret separately.
2. Keep the same Compose project name and volume across versions. Check out the intended revision or unpack into a new folder, then explicitly reuse the previous volume. Rebuild the container and check the health endpoint, login, project history, device pairing and reply settings. Removing a named volume destroys its data.
3. To roll back, stop the service, restore the matching data snapshot and start the previous image. Review any pending instructions before reconnecting collectors. Avoid running two schedulers against the same directory.
4. If the owner key is lost, replace CW_ADMIN_TOKEN on the host and restart. Revoke connector keys separately under Settings. Turning off a supervisor cancels open requests but cannot recall data previously delivered.

## Troubleshooting

| Symptom | First check |
|---|---|
| Startup rejected | Owner key missing, too short, or reused for another role. A hosted service fails closed. |
| Login redirects repeatedly | Use HTTPS or local loopback. Check that the proxy preserves the public Host and Origin. Check the browser allows same-site cookies. |
| Live view empty | Demo never creates real records. Check the registered directory, reviewed hooks, the correct device ID and a running collector. |
| Messages appear but history is missing | A channel-only client does not also publish CW/1 history. Use the paired connect command or your configured event transport. |
| Data gone after restart | Check the same volume is mounted at /data. Do not initialize a second instance against the same database. |
| Permissions on the data folder | The container must be able to write /data as UID 10001. Prefer the supplied named volume. |

For a public installation, review the [privacy and access boundaries](../SECURITY.md) first.
