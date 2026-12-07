# ADR-0005: Agent uses the standard library for HTTP

**Status:** Accepted

## Context
The agent is installed on every monitored server, often next to production workloads.
Each dependency adds install size, supply-chain risk and upgrade churn on machines we do
not own. The agent's HTTP needs are simple: one JSON `POST` with a bearer token, a timeout
and TLS verification.

## Decision
Use `urllib.request` with an explicit `ssl.SSLContext` instead of `httpx`/`requests`.
The only runtime dependencies are `psutil` (metrics), `pydantic` (schema and config
validation) and `PyYAML` (config file).

## Consequences
- Smaller footprint and attack surface on monitored hosts.
- We classify HTTP errors ourselves (transient / auth / endpoint / rejected). That logic
  is explicit and tested against a real local HTTP server.
- No connection pooling or HTTP/2. At one request every 15 s per host this has no
  measurable cost.
- If needs grow (gzip bodies, mTLS client certificates, streaming), `httpx` is a drop-in
  upgrade behind the existing `Sender` protocol.
