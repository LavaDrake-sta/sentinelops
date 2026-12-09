# SentinelOps

**Server monitoring and controlled recovery platform.**

Lightweight agents on Linux servers stream infrastructure metrics to a central API. The
platform stores history, detects problems and raises alerts. Authorized operators can then
fix common failures — such as a crashed service — from the dashboard, through a locked-down,
audited command channel instead of an SSH session.

> **Status:** Phase 5 of 11: agents ship metrics and logs end to end; AWS deployment next. See [ROADMAP.md](ROADMAP.md).

---

## Why

Small teams usually end up with one of two setups: a heavyweight monitoring stack they
don't fully understand, or a few shell scripts and a lot of SSH. SentinelOps sits in between.
It's one deployable platform that answers three questions:

1. **What is happening on my servers right now?** Live and historical CPU, memory, disk,
   network, uptime, processes and systemd services.
2. **Is something wrong?** Configurable alert rules with severities, deduplication, cooldowns
   and a full lifecycle (open → acknowledged → resolved).
3. **Can I fix it safely?** Pre-approved recovery actions (restart a service, restart a
   container, run a health check) with role-based access, explicit confirmation and an audit
   trail. There is no arbitrary shell access, ever.

## What it does

### Monitoring
- An agent on each server collects metrics every 15 s with `psutil`. It's built to run with
  minimal overhead (target: < 1% CPU, < 50 MB RAM).
- Metrics are pushed over HTTPS with a per-agent token. If the network or the API is down, the
  agent buffers locally (bounded) and retries with exponential backoff.
- Collected metrics:
  - CPU: total and per core, plus load average
  - Memory and swap
  - Disk usage per mount point
  - Network throughput per interface
  - Uptime
  - Selected processes
  - Selected systemd units

### Alerting
- Example rules:
  - *CPU > 90% for 5 minutes*
  - *memory > 85%*
  - *disk > 90%*
  - *heartbeat missing*
  - *critical service stopped*
- **Warning** and **critical** severities, with thresholds you can configure per server or globally.
- **Deduplication:** one open alert per rule, server and resource, enforced by a unique index
  in the database.
- **Cooldowns:** prevent flapping alerts.
- **Recovery notifications:** sent when the condition clears.

### Controlled recovery
- Only actions from an **allowlist** can run. Every action is:
  - **Disabled by default** for each server
  - Checked against the user's **role**
  - **Confirmed** by the user before it runs
  - **Re-validated by the agent** against its own local, root-owned allowlist
  - Executed with **least privilege**: a fixed argv, no shell, and `sudo` limited to exact commands
  - Recorded in the **audit log**

### Dashboard
- **Overview:** total, healthy, warning and critical servers, plus active alerts.
- **Server details:** charts, disks, network, services and history.
- **Alert management:** acknowledge, resolve, edit thresholds.
- **Administration:** register servers, manage agents, user roles, recovery history.
- Live updates arrive over WebSocket.

## Architecture

```mermaid
flowchart LR
  subgraph S["Linux servers"]
    A1["Agent"]
    A2["Agent"]
  end
  subgraph P["SentinelOps platform"]
    API["FastAPI<br/>ingestion · alert engine<br/>recovery · WebSocket hub"]
    DB[("PostgreSQL")]
    UI["React dashboard<br/>(nginx)"]
  end
  A1 -- "push metrics (HTTPS)" --> API
  A2 -- "poll commands" --> API
  API --> DB
  UI <-- "REST + WebSocket" --> API
```

- **Modular monolith.** One FastAPI service, layered as `api → services → repositories → models`.
  It has no microservices, because nothing at this scale needs them ([ADR-0001](docs/adr/0001-modular-monolith.md)).
- **Push model.** Agents push their data, so monitored servers open no inbound ports
  ([ADR-0002](docs/adr/0002-push-based-metrics.md)).
- **Command channel by polling.** Every connection is outbound from the agent
  ([ADR-0003](docs/adr/0003-command-channel-polling.md)).

More detail: [docs/architecture.md](docs/architecture.md) · Database and ERD: [docs/database.md](docs/database.md)

## Tech stack

| Layer | Tech |
|---|---|
| Agent | Python 3.12, psutil, httpx |
| Backend | FastAPI, SQLAlchemy 2 (async), Alembic, Pydantic v2 |
| Database | PostgreSQL 16 |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS v4, TanStack Query, Recharts |
| Ops | Docker Compose, GitHub Actions, nginx |
| Testing | pytest, HTTPX, Vitest, React Testing Library |

## Quick start (Docker)

Requires Docker Desktop on Windows or macOS, or Docker Engine on Linux.

```bash
cp .env.example .env          # PowerShell: Copy-Item .env.example .env
# edit .env and set POSTGRES_PASSWORD
docker compose up --build
```

| URL | What |
|---|---|
| http://localhost:8080 | Dashboard |
| http://localhost:8000/api/docs | OpenAPI docs |
| http://localhost:8000/api/health | Liveness |
| http://localhost:8000/api/ready | Readiness (checks DB) |

## Deploy to AWS

[`infra/aws`](infra/aws) contains Terraform for a real deployment in `il-central-1`: a control
plane (HTTPS via Caddy and Let's Encrypt) and two monitored web servers that self-enroll
with a join token from Parameter Store. There is no SSH (SSM Session Manager), IMDSv2 is
required, and a budget alert is included. See [infra/aws/README.md](infra/aws/README.md).

## Local development

```bash
docker compose up -d db              # only PostgreSQL in Docker
```

**Backend**

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env          # use the same password as the root .env
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --reload
```

**Frontend**

```powershell
cd frontend
npm install
npm run dev                          # http://localhost:5173, proxies /api to :8000
```

On Windows, if PowerShell blocks `npm`, use `npm.cmd` instead.

## Tests and checks

```bash
# backend
cd backend
python -m ruff check . && python -m ruff format --check . && python -m mypy
python -m pytest                       # unit tests

# integration tests (needs `docker compose up -d db`)
RUN_INTEGRATION_TESTS=1 DATABASE_URL=postgresql+asyncpg://sentinel:<password>@localhost:5432/sentinelops python -m pytest

# frontend
cd frontend
npm run typecheck && npm test
```

CI runs all of the above against a real PostgreSQL service. It then builds both images and
smoke-tests the full stack.

## Repository layout

```
agent/       Monitoring agent (Phase 3)
backend/     FastAPI app: api/ core/ db/ models/ schemas/, Alembic migrations, tests
frontend/    React SPA and the nginx config for the production image
infra/aws/   Terraform: VPC, EC2, IAM, Parameter Store, budget
docs/        Architecture overview, database ERD and ADRs
```

## Production vs. portfolio scope

| Here | In a real production deployment |
|---|---|
| TLS terminated by a reverse proxy | mTLS between agents and API |
| PostgreSQL with a retention job | TimescaleDB or partitioning, continuous downsampling |
| In-process WebSocket hub | Redis pub/sub for multiple API replicas |
| Migrations run at container start | A separate migration job before rollout |
| Secrets in `.env` | A vault (Azure Key Vault, AWS Secrets Manager, HashiCorp Vault) |
