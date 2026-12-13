# ADR-0003: Recovery commands are delivered by agent polling

**Status:** Accepted. Refined by [ADR-0008](0008-recovery-at-most-once-polkit.md): polkit instead of
sudo, one claim per report cycle, and "exactly once" means hand-out (execution is at most once).

## Context
Recovery actions (e.g. restart an approved systemd unit) must reach the agent without
giving anyone an unrestricted remote-execution interface.

## Decision
The agent polls `GET /api/agent/v1/commands` every 5–10 s. The backend hands out each
queued command exactly once (`SELECT … FOR UPDATE SKIP LOCKED`), with a TTL.
The agent re-validates every command against a **local, root-owned allowlist** and executes
a fixed argv (never `shell=True`), with sudo rights limited to those exact commands.

## Consequences
- All connections are outbound from the agent; nothing listens on the monitored server.
- Defense in depth: a compromised backend still cannot run anything outside the local allowlist.
- Up to ~10 s latency before a command starts — acceptable for recovery actions.
- Upgrade path: a persistent agent WebSocket for instant delivery.
