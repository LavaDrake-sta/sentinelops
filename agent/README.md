# SentinelOps Agent

A lightweight Python service that runs on each monitored Linux server. Every 15 s it
collects host metrics and pushes them to the SentinelOps API over HTTPS.

```
collect ─► bounded buffer ─► send in chunks ─► API
   ▲              │  (oldest dropped       │
   │              │   when full)           ├─ 2xx      → remove from buffer
   └── every 15 s ┘                        ├─ 5xx/429/network → keep, back off (exp. + jitter)
                                           ├─ 401/403/404     → keep, retry slowly, log error
                                           └─ 400/413/422     → drop batch (would never succeed)
```

## What it collects

| Metric | Details |
|---|---|
| CPU | total and per core %, load average (1/5/15 min) |
| Memory | used, available, swap |
| Disks | usage per real filesystem (tmpfs, overlay and similar are skipped) |
| Network | bytes and packets per second per interface, error and drop counters |
| Uptime | seconds since boot |
| Processes | per watched name: running?, instance count, CPU %, RSS |
| systemd units | load, active and sub state per watched unit |
| **Logs** | warnings and errors from journald (all units and the kernel), application log files (rotation-aware tailing), and the agent itself |

If one collector fails, the snapshot is still sent and the failure is listed in
`collector_errors`.

## One agent per machine

- **Machine identity:** the agent reports a stable machine id (`/etc/machine-id` on
  Linux, `MachineGuid` on Windows). The API binds the token to the first machine that uses
  it and refuses a second machine presenting the same token, for example a cloned VM. It
  also raises a critical alert when that happens.
- **Single instance:** the agent takes an OS file lock at start-up, so a second copy on
  the same machine exits immediately (exit code 3).

## Joining a group automatically

```bash
sentinel-agent enroll --api-url https://ops.example.com \
    --join-token sk_join_... --token-file /etc/sentinelops/agent.token
```

A *join token* can be shared, for example baked into a cloud-init script for an
auto-scaling group. Each machine trades it for its own permanent token. The token file
is created with mode `0600`.

## Recovery actions (off by default)

The dashboard can ask the agent to restart a service, but only what this host allows:

```bash
curl -fsSL https://<api>/api/install.sh | sudo bash -s -- --api-url https://<api> \
  --join-token sk_join_... --services nginx --allow-restart nginx
```

- The agent stays unprivileged. `--allow-restart` writes a polkit rule that lets the
  `sentinel-agent` user run `systemctl restart` on exactly those units, and nothing else
  (no `stop`, `disable` or `mask`, no other unit). Re-running without the flag removes it.
- The agent reports its list with every batch, so the dashboard only offers what it
  allows, and checks the list again before it runs anything.
- Each action is taken once and runs at most once; the result (exit code, output, the
  unit's state afterwards) goes back to the dashboard and the audit log.

## Design choices

- **Minimal dependencies:** `psutil`, `pydantic`, `PyYAML`. HTTP uses the standard library
  ([ADR-0005](../docs/adr/0005-agent-minimal-dependencies.md)).
- **Non-blocking measurements:** CPU and network are measured as deltas between cycles,
  with no `sleep` inside a collection.
- **Single-threaded loop:** no locks. `SIGTERM` interrupts the wait immediately.
- **Safe command execution:** `systemctl` runs with a fixed argv and no shell. Unit names are
  validated on load, and `--` ends option parsing.
- **Locked-down unit:** the systemd unit is hardened (`ProtectSystem=strict`,
  `NoNewPrivileges`, empty capability set) and capped at 100 MB RAM / 10% CPU.

## Try it (any OS)

```powershell
cd agent
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -m sentinel_agent --once
```

`--once` collects one snapshot and prints the JSON batch the agent would send. It needs no
API or config. To watch processes or services:

```powershell
$env:SENTINEL_AGENT_PROCESSES="python,code"
.venv\Scripts\python.exe -m sentinel_agent --once
```

## Install on Ubuntu (one line)

The dashboard (or `POST /api/v1/servers/{id}/agent-token`) gives you the full command:

```bash
curl -fsSL https://ops.example.com/api/install.sh | sudo bash -s -- \
  --api-url https://ops.example.com --token sk_agent_... \
  --services nginx,ssh --log-files /var/log/nginx/error.log
```

Use `--join-token sk_join_...` instead of `--token` to self-enroll into a group. The script
does everything listed below, and is safe to re-run.

## Install on Ubuntu (manually)

```bash
# 1. service user and code
sudo useradd --system --no-create-home --shell /usr/sbin/nologin sentinel-agent
sudo python3 -m venv /opt/sentinelops-agent/venv
sudo /opt/sentinelops-agent/venv/bin/pip install \
  "git+https://github.com/LavaDrake-sta/sentinelops.git#subdirectory=agent"

# 2. config and token (the token is issued by the API when you register the server, Phase 5)
sudo install -d -m 0755 /etc/sentinelops
sudo install -m 0644 agent/deploy/agent.example.yaml /etc/sentinelops/agent.yaml
sudoedit /etc/sentinelops/agent.yaml
printf '%s' 'PASTE-TOKEN-HERE' | sudo install -m 0640 -o root -g sentinel-agent /dev/stdin /etc/sentinelops/agent.token

# 3. service
sudo install -m 0644 agent/deploy/sentinel-agent.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now sentinel-agent
journalctl -u sentinel-agent -f        # JSON logs
```

## Development

```bash
python -m pytest          # 57 tests: collectors, config, buffer, backoff, transport, agent loop
python -m ruff check . && python -m ruff format --check . && python -m mypy
```

Transport tests use a real local HTTP server, not mocks. CI runs the suite on both Ubuntu
and Windows.
