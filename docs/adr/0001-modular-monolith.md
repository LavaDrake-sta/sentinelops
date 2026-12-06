# ADR-0001: Modular monolith instead of microservices

**Status:** Accepted

## Context
The platform has four logical areas (ingestion, alerting, recovery, user-facing API) and
targets ~100 monitored servers on a single host.

## Decision
One FastAPI process, split internally into modules by domain with a layered structure
(`api → services → repositories → models`). The alert evaluator runs as a background task
inside the same process.

## Consequences
- One deploy unit, one database, transactional consistency between alerts and audit logs.
- No network hops or distributed tracing needed between modules.
- Scaling out later needs: Redis pub/sub for WebSocket fan-out, and leader election (or a
  separate worker) so only one instance evaluates alerts. Module boundaries make that split
  mechanical rather than a rewrite.
