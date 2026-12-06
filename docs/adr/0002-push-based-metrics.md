# ADR-0002: Agents push metrics (instead of the server pulling)

**Status:** Accepted

## Context
Prometheus-style pull requires every monitored server to expose an inbound port and the
central server to discover and reach each host.

## Decision
Agents push a batch to `POST /api/agent/v1/metrics` every 15 s over HTTPS, authenticated
by a per-agent token.

## Consequences
- Monitored servers open no inbound ports; works behind NAT and firewalls.
- Heartbeat comes for free: `last_seen_at` updates on every batch.
- The agent must handle backpressure itself: retries with exponential backoff + jitter and
  a bounded buffer that drops the oldest batch when full.
- A Prometheus exporter can still be added later as an optional integration.
