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

## ✅ Phase 3 — Monitoring agent
- [x] Agent package, YAML config with env overrides, token file support
- [x] Collectors: CPU, memory, disk, network, uptime, processes, systemd units
- [x] Wire schema (`MetricsBatch` v1) with per-snapshot timestamps for idempotent ingestion
- [x] HTTP transport (stdlib) with error classification: transient / auth / endpoint / rejected
- [x] Exponential backoff with jitter, `Retry-After` support
- [x] Bounded buffer: oldest dropped when full, survives API outages
- [x] Single-threaded scheduler loop with graceful shutdown (SIGTERM)
- [x] Hardened systemd unit, example config, install guide
- [x] 63 unit tests; CI on Ubuntu and Windows
- [x] Verified on Windows 11 (dev machine): found and fixed 2 platform bugs

## ✅ Phase 4 — Data model and PostgreSQL schema
- [x] 19 tables: users, server groups, servers, agents, enrollment tokens, 7 metric tables,
      log entries, alert rules, alerts, recovery catalog/targets/actions, audit logs
- [x] Server groups, environments and JSONB labels for multi-server fleets
- [x] One active agent per server and per machine — enforced by partial unique indexes
- [x] Idempotent ingestion keys for metrics and logs
- [x] Alert dedup by partial unique index; rule scope and completeness CHECKs
- [x] Append-only audit log (trigger)
- [x] First Alembic migration, verified up/down/up; `alembic check` in CI
- [x] ERD and design notes: [docs/database.md](docs/database.md), ADR-0006
- [x] Server and server-group CRUD API with filters (group, environment, status, labels, name)
- [x] 45 backend tests, 30 of them integration tests against real PostgreSQL

## 🟡 Phase 5 — Ingestion, onboarding and logs
- [x] Register a server → per-server agent token (shown once, stored hashed); rotation revokes the old one
- [x] Join tokens for groups: self-enrollment with expiry and use limit (race-free claim)
- [x] `install.sh`: one-line agent install on a new server, served by the API
- [x] `POST /api/agent/v1/metrics` with validation and idempotent storage
- [x] Heartbeat (`last_seen_at`), server status pending → healthy → offline → healthy
- [x] Agent: stable machine id + single-instance lock; API rejects duplicated agents
      and raises a `system` alert
- [x] Agent: log shipping from journald, application log files (rotation-aware) and its own logs;
      warnings and errors only
- [x] `POST /api/agent/v1/logs` with dedup; full-text search (Hebrew too), keyset pagination
- [x] History queries with time-bucket downsampling (`date_bin`); latest state; fleet summary
- [x] Retention job; background jobs guarded by PostgreSQL advisory locks
- [x] End-to-end run: real agent → real API → PostgreSQL (enroll, metrics, logs, offline detection)
- [ ] On AWS: control plane + 2 monitored servers, provisioned with Terraform

## ✅ Phase 6 — Dashboard
- [x] Fleet overview: servers as status lamps, grouped by application, with group health
      ("2 of 3 healthy. Needs at least 2.") — active alerts count arrives with Phase 7
- [x] Server page: CPU, RAM, disk, network charts (1h/6h/24h/7d); disks, processes, services; uptime
- [x] Server page: **logs tab** with level, source and full-text filters; newest first by log time,
      cursor paging on (logged_at, id)
- [x] "Add server" wizard: create, copy the one-line install command, wait for first contact
- [x] Group health on the fleet page (a separate groups page was not needed)
- [x] WebSocket live updates (`/api/v1/live`): events invalidate exactly the affected queries
- [x] Component tests: 21 frontend tests; 78 backend tests
- [x] `scripts/seed_demo.py`: a realistic demo fleet through the real agent API
- [x] Visual check of every page against real data, desktop and mobile; found and fixed a
      heartbeat bug (advisory lock leaked across pooled connections, so servers never went offline)

## ✅ Hardening (between phases 6 and 7)
- [x] Request body cap (5 MB) at every layer: Caddy, nginx and the API (413, also for chunked bodies)
- [x] Rate limits on `/api/agent/*`: an IP that keeps sending bad tokens is locked out (429 +
      `Retry-After`) before any database work; each agent has a request budget
- [x] Client IPs taken from `X-Forwarded-For` only through private-network proxies (no spoofing)
- [x] Threat model: [docs/security.md](docs/security.md)

## ✅ Phase 7 — Alert engine
- [x] Threshold rules with duration (CPU > 90% for 5 min, disk > 85%, …): every sample in the window
      must breach and the window must be covered, so one hot sample never fires
- [x] Heartbeat missing, service down, process down, error-log rate
- [x] Group rule: an application below its minimum of servers up
- [x] **Anomaly detection**: robust z-score (median/MAD) against the server's own last 24 h,
      with floors so quiet servers do not alert on tiny changes
- [x] Dedup (partial unique index), cooldown, lifecycle open → acknowledged → resolved,
      automatic resolve; alerts of an offline server are kept (missing data is not recovery)
- [x] Server status follows the worst active alert; optional Slack/Discord-compatible webhook
- [x] Alerts UI: active and resolved views, acknowledge/resolve, rule editing, alerts on the server page
- [x] Engine tests with realistic scenarios: 103 backend tests in total

## ✅ Incidents (extension of Phase 7)
- [x] Agent 0.3.0 reports the heaviest processes (top N by CPU and by memory; no command lines)
- [x] Every alert on a server pins an incident: load per component, disks, network, heaviest and
      watched processes, services, log lines from 5 min before to 2 min after
- [x] Pending until a person reviews it with a note; only then deletable (enforced by a DB trigger)
- [x] Charts: rule limits as lines, points over the limit marked, incidents in range linked

## ✅ Phase 7b — Host security monitoring
A security module inside the existing agent (0.4.0; one agent per server; can be turned off).
- [x] Who is logged in and from where: sessions with user, source address and start time
- [x] Failed logins and brute force per source address; accepted logins; `sudo` use and refusals
- [x] New listening ports: compared with the server's previous state (first report = baseline)
- [x] Sensitive file changes: `authorized_keys`, `passwd`, `shadow` (hash only), `group`, sudoers, `sshd_config`
- [x] Security events table, a **Security** tab per server and a fleet-wide Security page
- [x] Alert rules for each detection; incidents pin sessions, ports and the security events before
- [x] Least privilege: only `CAP_DAC_READ_SEARCH` added to the agent's service
- [x] Demo: brute force from a documentation address, a new port 4444 (`nc`), a changed `authorized_keys`

## ✅ Phase 8 — Authentication and security
- [x] Users with Argon2id password hashing (rehashed on sign-in when the parameters change)
- [x] Server-side sessions in an HttpOnly, Secure, SameSite=Strict cookie, not JWT
      ([ADR-0007](docs/adr/0007-sessions-not-jwt.md)); 7-day lifetime, 12-hour idle timeout
- [x] Roles viewer < operator < admin, checked on every endpoint and the live WebSocket
- [x] CSRF: changes require a custom header; sessions end when a role changes or a user is turned off
- [x] Sign-in throttling per account and per address (agent endpoints: done in Hardening)
- [x] Append-only audit trail of sign-ins and every change, with who, what, from where; an Audit log page
- [x] First admin from environment variables or `python -m app.cli create-user`; Users page for the rest
- [x] TLS via reverse proxy (Caddy + Let's Encrypt, see infra/aws)

## ✅ Phase 9 — Controlled recovery
- [x] Per-server allowlist of actions and targets; off by default (admins)
- [x] Queue with TTL; exactly-once hand-out (`SKIP LOCKED`), at-most-once execution
      ([ADR-0008](docs/adr/0008-recovery-at-most-once-polkit.md)); one open action per target
- [x] Agent 0.5.0: local allowlist (reported, then re-checked), fixed argv, no shell;
      privilege through a polkit rule for exactly `restart` on exactly those units
- [x] Dashboard: Recovery tab, confirmation step, history with output; restart from an alert
- [x] Every step audited: request, hand-out, result, expiry, allowlist changes
- [ ] Demo on AWS: stop nginx on a web server → alert → restart from the dashboard → audit entry
      (the web servers install with `--allow-restart nginx`)

## ✅ Agents page (between phases 9 and 10)
- [x] Agent 0.6.0 reports what it watches and its delivery state (waiting, lost)
- [x] `/agents`: only what needs a person by default, worst first; reports received against
      the agent's own interval; views, search, paging; a handful of grouped queries
- [x] One page per agent: what it found, what it watches item by item, the agent itself

## ✅ Phase 10 — Testing, CI/CD, documentation
- [x] Multi-server demo: `scripts/seed_demo.py` runs a fleet of five servers through the real
      agent API (a Compose profile was not needed); `start-sentinelops.bat` for Windows
- [x] Coverage in CI, summarised on every run: backend 91%, agent 85% (line + branch),
      dashboard 70% (lines)
- [x] Screenshots of every main screen and six demo scenarios ([docs/demo.md](docs/demo.md))
- [x] API documentation: generated reference at `/api/docs` plus [docs/api.md](docs/api.md)
- [x] Final README and CV bullet points ([docs/cv.md](docs/cv.md))

## 🟡 Phase 11 — Deployment on AWS
- [x] Terraform for `il-central-1`: control plane (HTTPS via Caddy), two web servers that
      enroll themselves, Session Manager instead of SSH, IMDSv2, budget alert; validated in CI
- [ ] `terraform apply` on a real account (run by the owner, with their own credentials)
- [ ] Recovery demo on a real host: stop nginx → alert → restart from the dashboard
- [ ] Screenshots from the live deployment, then `terraform destroy`
