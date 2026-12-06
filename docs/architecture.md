# SentinelOps architecture

## Components

```
 Linux servers                     Central platform
┌──────────────┐  HTTPS push   ┌──────────────────────────────┐       ┌────────────┐
│ Agent        │──────────────▶│ FastAPI (modular monolith)   │──────▶│ PostgreSQL │
│ (psutil,     │  poll cmds    │  ingestion · alert engine    │       └────────────┘
│  systemd)    │◀──────────────│  recovery · WebSocket hub    │
└──────────────┘               └──────────────┬───────────────┘
                                              │ REST + WebSocket (via nginx /api)
                                       ┌──────▼──────┐
                                       │ React SPA   │
                                       └─────────────┘
```

| Component | Responsibility |
|---|---|
| **Agent** | Collects CPU, RAM, disk, network, uptime, processes, systemd units every 15 s; pushes batches; polls for allowlisted recovery commands. Runs as an unprivileged systemd service. |
| **Backend** | Authenticates agents and users, validates and stores metrics, evaluates alert rules, queues recovery commands, writes the audit log, streams updates over WebSocket. |
| **PostgreSQL** | All durable state: metric history, rules, alerts, recovery actions, audit log. |
| **Frontend** | Dashboard: REST for history, WebSocket for live updates. Served by nginx, which also proxies `/api`. |

## Backend layering

```
api/        HTTP concerns only: routing, request/response schemas, dependencies
services/   business rules (ingestion, alerting, recovery, audit)
repositories/  SQL access, one per aggregate
models/     SQLAlchemy ORM tables
core/       config, logging, middleware, error handling
```

Dependencies point downward only. Services raise `AppError` subclasses; the API layer
turns them into the standard error envelope.

## Cross-cutting concerns (in place since Phase 2)

- **Configuration**: `pydantic-settings`, environment only, required secrets have no defaults.
- **Logging**: one JSON object per line, `request_id` on every line inside a request.
- **Correlation id**: `X-Request-ID` accepted (validated) or generated, echoed on every response.
- **Errors**: one envelope `{"error": {code, message, request_id, details}}` for 4xx/5xx;
  unhandled exceptions return a generic 500 and are logged with the stack trace.
- **Probes**: `/api/health` (liveness, no dependencies), `/api/ready` (DB check with timeout, 503 on failure).

## Decisions

See [`adr/`](adr/) for the reasoning behind each major choice.
