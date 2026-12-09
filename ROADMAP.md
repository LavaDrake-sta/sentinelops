# Roadmap

Each phase ends with working code, passing tests and a short demo. A phase is closed only
after its checks pass on a real machine.

## ✅ Phase 1 — Requirements and architecture
- [x] Functional and non-functional requirements
- [x] Component design: agent, backend, database, dashboard
- [x] Key decisions recorded as ADRs (monolith, push model, command polling, probes)

## ✅ Phase 2 — Repository and development environment
- [x] Monorepo layout, `.editorconfig`, `.gitattributes` (LF line endings), `.gitignore`
- [x] Backend: app factory, typed settings, JSON logging, request IDs, error envelope
- [x] Backend: `/api/health` (liveness) and `/api/ready` (DB readiness with timeout)
- [x] Async SQLAlchemy + Alembic configured
- [x] Frontend: Vite + React + TS + Tailwind, live readiness badge
- [x] Dockerfiles (non-root, health checks) and Docker Compose
- [x] GitHub Actions CI: lint, types, tests with PostgreSQL, compose smoke test
- [x] Verified locally: ruff, pytest (14 passed), frontend typecheck and tests (4 passed)
- [x] Verified locally: Alembic connects to PostgreSQL
- [x] CI green on GitHub: mypy, integration test against real PostgreSQL, image builds, full-stack smoke test

## 🟡 Phase 3 — Monitoring agent
- [x] Agent package, YAML config with env overrides, token file support
- [x] Collectors: CPU, memory, disk, network, uptime, processes, systemd units
- [x] Wire schema (`MetricsBatch` v1) with per-snapshot timestamps for idempotent ingestion
- [x] HTTP transport (stdlib) with error classification: transient / auth / endpoint / rejected
- [x] Exponential backoff with jitter, `Retry-After` support
- [x] Bounded buffer: oldest dropped when full, survives API outages
- [x] Single-threaded scheduler loop with graceful shutdown (SIGTERM)
- [x] Hardened systemd unit, example config, install guide
- [x] 63 unit tests; CI on Ubuntu and Windows
- [x] `--once` dry run prints a real snapshot
- [x] Verified on Windows 11 (dev machine): found and fixed 2 platform bugs
- [ ] Verified on an Ubuntu VM as a systemd service (full end-to-end after Phase 5)

## ⬜ Phase 4 — Data model and PostgreSQL schema
- [ ] Models: users, servers, agents, cpu/memory/disk/network metrics, service status
- [ ] Models: alert rules, alerts, recovery catalog, recovery actions, audit logs
- [ ] Indexes, constraints, partial unique index for alert dedup
- [ ] First Alembic migration
- [ ] ERD in `docs/`
- [ ] Server CRUD API

## ⬜ Phase 5 — Metrics ingestion and storage
- [ ] Agent registration and token issuance (hashed at rest)
- [ ] `POST /api/agent/v1/metrics` with validation
- [ ] Heartbeat (`last_seen_at`)
- [ ] History queries with time-bucket downsampling
- [ ] Retention job
- [ ] End-to-end: agent → API → DB

## ⬜ Phase 6 — Dashboard
- [ ] Overview page: server counts by status, active alerts
- [ ] Server details: CPU, RAM, disk, network charts, services, uptime
- [ ] WebSocket live updates
- [ ] Component tests

## ⬜ Phase 7 — Alert engine
- [ ] Rule evaluator loop (threshold + duration)
- [ ] Heartbeat-missing and service-down rules
- [ ] Dedup, cooldown, lifecycle: open → acknowledged → resolved
- [ ] Recovery notifications
- [ ] Alerts UI: active list, history, ack/resolve, threshold editing
- [ ] Engine tests with realistic scenarios

## ⬜ Phase 8 — Authentication and security
- [ ] Users with Argon2id password hashing
- [ ] JWT auth and roles: viewer, operator, admin
- [ ] RBAC on every endpoint
- [ ] Rate limiting
- [ ] Audit logging of administrative actions
- [ ] TLS via reverse proxy

## ⬜ Phase 9 — Controlled recovery
- [ ] Recovery catalog (allowlist) and per-server enablement (off by default)
- [ ] Command queue with TTL and exactly-once dispatch (`SKIP LOCKED`)
- [ ] Agent-side local allowlist and least-privilege executor
- [ ] Confirmation flow in the UI
- [ ] Demo: stop nginx on a VM → alert → restart from dashboard → audit entry

## ⬜ Phase 10 — Testing, Docker, CI/CD, documentation
- [ ] Coverage report
- [ ] Screenshots and demo scenarios
- [ ] API documentation
- [ ] Final README polish and CV bullet points

## ⬜ Phase 11 — Cloud deployment (optional)
- [ ] Deploy to Azure or AWS
