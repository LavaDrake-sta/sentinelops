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

If one collector fails, the snapshot is still sent and the failure is listed in
`collector_errors`.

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

## Install on Ubuntu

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
