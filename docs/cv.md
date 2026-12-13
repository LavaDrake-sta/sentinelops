# SentinelOps: CV material

Every claim below can be checked in this repository. Pick 3–5 bullets for a CV, and keep
the rest for the interview.

## One line

**SentinelOps**: a server monitoring and controlled-recovery platform (Python agent,
FastAPI, PostgreSQL, React/TypeScript, Docker, GitHub Actions, Terraform on AWS).
github.com/LavaDrake-sta/sentinelops

## Bullets (for Backend / DevOps / Cloud roles)

- Built a monitoring platform end to end:
  - a Python agent that pushes metrics, logs and host-security signals
  - a FastAPI + PostgreSQL backend with an alert engine
  - a React/TypeScript dashboard with live WebSocket updates
- Designed a **controlled recovery channel**:
  - operators restart failed services from the dashboard, behind four independent allowlist checks
  - hand-out is exactly once via `SELECT … FOR UPDATE SKIP LOCKED`, and execution at most once
  - the agent stays unprivileged; a polkit rule permits exactly one verb on named units
- Implemented an **alert engine** with duration-based thresholds and group health rules,
  plus anomaly detection (robust z-score, median/MAD).
  - Deduplication is enforced by partial unique indexes.
  - Each alert snapshots server state into an incident that cannot be deleted before human
    review (a DB trigger enforces this).
- Added **host security monitoring**:
  - SSH sessions, brute-force detection, new listening ports against a baseline, and hash-based
    change detection on sensitive files
  - granting the agent a single Linux capability
- Secured the platform:
  - Argon2id passwords and server-side sessions in HttpOnly/SameSite cookies, with CSRF protection
  - role-based access checked on every endpoint, sign-in and agent rate limiting
  - an append-only audit trail
- Shipped with **CI/CD on GitHub Actions**:
  - 330+ automated tests (backend integration tests against real PostgreSQL, 91% coverage)
  - strict mypy, migration up/down checks, and a Docker full-stack smoke test on every PR
- Wrote **Terraform for AWS** (il-central-1):
  - a TLS control plane and agents that enroll themselves
  - Session Manager instead of SSH, IMDSv2, least-privilege IAM, and a budget alert

## Short version (3 bullets)

- Built SentinelOps, a server monitoring and controlled-recovery platform: Python agent,
  FastAPI, PostgreSQL, React/TypeScript, Docker, Terraform on AWS.
- Designed exactly-once command hand-out (`SKIP LOCKED`), an alert engine with anomaly
  detection, and incident snapshots enforced by DB triggers.
- 330+ tests in CI (91% backend coverage), role-based access, and an append-only audit trail.

## Interview talking points

| Question | Where the answer lives |
|---|---|
| Why PostgreSQL? | Rules enforced by the database (partial unique indexes, triggers, `SKIP LOCKED`); TimescaleDB as the growth path. [database.md](database.md) |
| Why sessions, not JWT? | Immediate revocation, an HttpOnly cookie. [ADR-0007](adr/0007-sessions-not-jwt.md) |
| What does "exactly once" really mean here? | Hand-out exactly once, execution at most once; a lost result is shown as unknown. [ADR-0008](adr/0008-recovery-at-most-once-polkit.md) |
| How would it scale to 1,000 servers? | Grouped queries, downsampling and retention today; next: TimescaleDB, several API instances behind a load balancer, Redis for live events. [README](../README.md#scope-portfolio-vs-production) |
| How is it secured? | Layers: network, identity, roles on every request, CSRF, rate limits, least privilege, audit. [security.md](security.md) |
| A bug you found and fixed | The coverage tool missed code inside SQLAlchemy's greenlets (62% shown, 91% real); an advisory lock taken on a pooled connection could leak; the served installer's systemd unit had drifted from the agent's own (now kept in step by a test). |
