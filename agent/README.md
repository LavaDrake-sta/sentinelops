# SentinelOps Agent

Lightweight Python service that runs on each monitored Linux server.

Implemented in **Phase 3**: psutil collectors, batched HTTPS push with retry +
exponential backoff, bounded in-memory buffer, systemd unit, and a local
allowlist for recovery actions.
