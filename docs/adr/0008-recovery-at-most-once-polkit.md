# ADR-0008: Recovery actions run at most once, with polkit instead of sudo

**Status:** Accepted (Phase 9, 2026-12-13). Refines [ADR-0003](0003-command-channel-polling.md).

## Context

Operators should be able to fix the common case ("nginx is down") from the dashboard,
without the dashboard becoming a remote shell. ADR-0003 fixed the direction (agents pull
work; nothing listens on the monitored host). Three questions were still open: who may
ask for what, what "exactly once" can honestly mean, and how an unprivileged agent gets
permission to restart a unit.

## Decision

**Four independent checks, any one of which can say no:**

1. The catalog of action kinds (`restart_service`, `health_check`), each with a minimum role.
2. The server's allowlist, set by an admin. Off by default.
3. What the agent offers. The agent reports its local allowlist with every metrics batch,
   and the API refuses to queue anything the agent did not offer.
4. The agent checks its local list again before running anything, and refuses actions
   that expired on the way.

The local list lives in `/etc/sentinelops/agent.yaml`. It is root-owned, and the agent
cannot write to it because of `ProtectSystem=strict`. A compromised dashboard or
database can therefore only ask for what the host already allows.

**Hand-out exactly once, execution at most once.** The agent claims work with
`UPDATE … WHERE id IN (SELECT … FOR UPDATE SKIP LOCKED LIMIT 1)`. The status moves from
`queued` to `dispatched` in the same statement, so two concurrent claims (a duplicated
agent, two API replicas) never receive the same action, and neither waits for the other.

What happens after the hand-out crosses a network. If the agent's result is lost, the
action may or may not have run. The system says exactly that: after a deadline it shows
"no result, may or may not have run, check the server". It never hands the action out
again. Restarting a service twice is worse than reporting a restart late. The agent
keeps unacknowledged results and re-sends them, and it never re-runs the action. A
result that arrives after the deadline still replaces "no result", because it is the
truth.

A partial unique index allows one open action per (server, action, target). A double
click, or two operators at once, cannot queue the same restart twice.

**polkit, not sudo.** The agent runs as `sentinel-agent` with `NoNewPrivileges=yes`, which
also blocks sudo, since sudo is setuid. Instead, `systemctl restart <unit>` asks
systemd over D-Bus. The installer (`--allow-restart nginx`) writes a polkit rule that
answers yes only for:

- `org.freedesktop.systemd1.manage-units`
- from user `sentinel-agent`
- with verb `restart`
- on exactly the listed units

No other verb (`stop`, `disable`, `mask`), no other unit, and no shell anywhere. The
agent's own service unit gains nothing.

**Polling.** There is one claim per report cycle (15 s by default), and only on hosts
where recovery is turned on. A separate 5-second poll would cost one request per host
every 5 seconds to save a few seconds on a rare action.

## Consequences

- An action can wait up to one report interval before it starts. The dashboard shows
  "Waiting for the agent", then "Running", then the result.
- Every step is audited: the request (who, from where), the hand-out and the result
  (the agent), and expiry (the system).
- Restarting containers is not offered. It would require membership of the `docker`
  group, which is root in all but name. It left the catalog (migration 0005).
- Requires polkit with JavaScript rules (≥ 0.106: Ubuntu 23.10+, Debian 12+, RHEL 8+).
  Ubuntu 22.04 ships 0.105, where `--allow-restart` stops with an error rather than
  silently doing nothing.
