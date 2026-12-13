# SentinelOps

**Server monitoring, security signals and controlled recovery, in one small platform.**

An agent on each server pushes metrics, logs and security signals to a central FastAPI
service. The platform keeps history and raises alerts. Each alert pins an incident: a copy
of what the server looked like at that moment, kept until a person reviews it. Operators
can fix the common failure, a service that died, from the dashboard. They do it through
an allowlisted, audited channel, not an SSH session.

![Fleet](docs/screenshots/02-fleet.png)

| Agents: only what needs a person | An incident, pinned until reviewed |
|---|---|
| ![Agents](docs/screenshots/08-agents.png) | ![Incident](docs/screenshots/07-incident.png) |
| **Restart a failed service, confirmed and audited** | **Security: who logged in, brute force, new ports** |
| ![Recovery](docs/screenshots/10-recovery-confirm.png) | ![Security](docs/screenshots/05-server-security.png) |

More screens in [docs/screenshots](docs/screenshots). Try it yourself: [docs/demo.md](docs/demo.md)
has six short scenarios.

## What it does

**Monitoring**
- An agent per server collects CPU, memory, disk, network, uptime, chosen processes and
  systemd units, and the heaviest processes, every 15 s. It also ships warnings and errors
  from journald and application log files.
- Push only, over HTTPS with a per-agent token, so monitored servers open no ports. If the
  API is down, the agent buffers (bounded) and backs off. Each batch says what is still
  waiting and what was lost.
- Servers in groups, for example an application on three web servers, with a minimum
  that must be up.

**Alerts and incidents**
- Threshold rules with a duration ("CPU > 90% for 5 min"), service down, process down,
  agent silent, error-log rate, and group below its minimum.
- Anomaly detection: a robust z-score (median and MAD) against the server's own last 24 h.
- One open alert per problem (enforced by a unique index), cooldowns, and automatic
  resolve. An optional webhook sends to Slack or Discord.
- Each alert **pins an incident**: load per component, heaviest processes, disks,
  services, sessions and the log lines around it. A database trigger refuses to delete it
  until someone reviews it.

**Host security**
- Who is logged in and from where, failed logins and brute force, sudo use, new listening
  ports compared with a baseline, and changes to `authorized_keys`, `shadow`, `sudoers` and
  `sshd_config`. Files are compared by hash only.

**Controlled recovery**
- Restart an allowlisted systemd unit from the dashboard, or straight from its "service
  is down" alert. Four checks must agree:
  1. the platform supports the action, for this role
  2. the server allows it
  3. the agent's local list allows it
  4. the agent checks again before running it
- Each action is handed out once (`FOR UPDATE SKIP LOCKED`) and runs at most once.
- No shell, no sudo: a polkit rule allows exactly `restart` on exactly those units
  ([ADR-0008](docs/adr/0008-recovery-at-most-once-polkit.md)).

**Following a fleet**
- The **Agents** page shows only the agents that need a person, worst first. For each:
  - reports received against what its interval promises
  - data lost
  - alerts, security events and incidents waiting
  - an outdated version

  One page per agent shows everything it watches, item by item.

**Access**
- Sign-in with Argon2id, server-side sessions in an HttpOnly cookie
  ([ADR-0007](docs/adr/0007-sessions-not-jwt.md)), and CSRF protection.
- Roles viewer < operator < admin, checked by the API on every request.
- An append-only audit trail of every change: who, what and from where.

## Architecture

```mermaid
flowchart LR
  subgraph S["Monitored servers"]
    A1["Agent<br/>(unprivileged)"]
    A2["Agent"]
  end
  subgraph P["SentinelOps"]
    C["Caddy / nginx<br/>TLS, /api proxy"]
    API["FastAPI<br/>ingestion · alert engine · incidents<br/>security · recovery · WebSocket hub"]
    J["Background jobs<br/>(advisory locks)"]
    DB[("PostgreSQL 16")]
  end
  UI["Dashboard<br/>React + TypeScript"]
  A1 -- "metrics, logs, security (push)" --> C
  A2 -- "claim recovery work (poll)" --> C
  UI <-- "REST + WebSocket" --> C
  C --> API
  API --> DB
  J --> DB
```

- **A modular monolith:** one FastAPI service, layered `api → services → models`
  ([ADR-0001](docs/adr/0001-modular-monolith.md)).
- **Everything starts from the agent:** metrics are pushed and recovery work is polled
  ([ADR-0002](docs/adr/0002-push-based-metrics.md),
  [ADR-0003](docs/adr/0003-command-channel-polling.md)).
- **The database enforces the rules that matter:** partial unique indexes, triggers,
  `SKIP LOCKED` and advisory locks ([docs/database.md](docs/database.md)).

Further reading:
- [docs/architecture.md](docs/architecture.md)
- [docs/api.md](docs/api.md)
- [docs/security.md](docs/security.md) (threat model)
- [docs/adr](docs/adr) (decisions)

## Tech stack

| | |
|---|---|
| Agent | Python 3.12, psutil, Pydantic, standard-library HTTP. Runs on Linux (full) and Windows (metrics). |
| Backend | FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2, argon2-cffi |
| Database | PostgreSQL 16 |
| Dashboard | React 18, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Recharts |
| Ops | Docker Compose, GitHub Actions, Terraform (AWS), Caddy, nginx |
| Tests | pytest (against real PostgreSQL), Vitest, React Testing Library |

## Run it

**Windows, one click:** with Docker Desktop running, double-click `start-sentinelops.bat`.
It pulls the latest code and starts the stack. On first run it creates an admin with a
generated password and prints it. It also adds a demo fleet and monitors your own computer.

**Any OS:**

```bash
cp .env.example .env          # set POSTGRES_PASSWORD and BOOTSTRAP_ADMIN_PASSWORD
docker compose up -d --build
python scripts/seed_demo.py --password <BOOTSTRAP_ADMIN_PASSWORD>   # optional demo fleet
```

Then open http://127.0.0.1:8080 and sign in as `BOOTSTRAP_ADMIN_EMAIL`. The API reference
is at http://127.0.0.1:8080/api/docs.

**On real servers (AWS):** [infra/aws](infra/aws) is Terraform for `il-central-1`:
- a control plane with HTTPS (Caddy and Let's Encrypt)
- two web servers that enroll themselves
- no SSH (Session Manager instead), IMDSv2 required, and a budget alert

See [infra/aws/README.md](infra/aws/README.md), which includes the nginx restart demo.

**Install an agent** on any Linux server:
`curl -fsSL https://<api>/api/install.sh | sudo bash -s -- --api-url https://<api> --join-token sk_join_...`
([agent/README.md](agent/README.md)).

## Quality

| | |
|---|---|
| Backend | 149 tests, most against a real PostgreSQL; 91% line and branch coverage |
| Agent | 124 tests on Ubuntu and Windows; 85% line and branch coverage |
| Dashboard | 60 component tests; 70% line coverage |
| Every PR | ruff, mypy (strict), TypeScript, migrations applied, `alembic check`, downgrade/upgrade round trip, Terraform validate, shellcheck, Docker build and a full-stack smoke test |

Each CI run writes its coverage to the run summary.

## Repository

```
agent/        The monitoring agent, its systemd unit and installer docs
backend/      FastAPI app (api, services, models, alerts, auth), Alembic migrations, tests
frontend/     React dashboard and the nginx config for its image
infra/aws/    Terraform: VPC, EC2, IAM, Parameter Store, budget
scripts/      Demo fleet and "monitor this computer"
docs/         Architecture, API, database, security, ADRs, demo, screenshots
```

## Scope: portfolio vs. production

| Here | In production I would add |
|---|---|
| PostgreSQL in a container | Amazon RDS: automated backups, point-in-time restore, Multi-AZ |
| One API instance, short pause on deploy | Two or more behind a load balancer, rolling deploys on `/api/ready` |
| Metrics in plain tables with retention | TimescaleDB: compression, time partitions, continuous aggregates |
| In-process WebSocket hub | Redis pub/sub so several API instances share live events |
| Agent token over TLS | mTLS between agents and the API |
| Passwords and sessions | Two-factor sign-in for admins, SSO |

The roadmap, phase by phase: [ROADMAP.md](ROADMAP.md).
