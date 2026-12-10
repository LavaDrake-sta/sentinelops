# Security model

What SentinelOps protects against today, how, and what is still open. "Public" means
reachable from the internet in the AWS deployment; locally every port is bound to
`127.0.0.1`.

## Attack surface

| Entry point | Who can reach it | Protection |
|---|---|---|
| `/api/agent/*` | Public | Bearer token (256-bit, stored as SHA-256); IP lockout after repeated bad tokens; per-agent request budget; 5 MB body cap; strict schema with batch limits |
| `/api/install.sh`, `/api/health` | Public | Static / read-only; no secrets in the script |
| Dashboard, `/api/v1/*`, WebSocket | `admin_cidr` only (Caddy) | No user login until Phase 8, so network restriction is the control |
| SSH | Nobody (port 22 closed) | Shell access through SSM Session Manager: IAM-authorized and logged |
| PostgreSQL | Docker network only | Password generated on the instance, never in Terraform or git |
| Instance metadata | Instance only | IMDSv2 required (blocks SSRF credential theft) |

## Abuse limits on the agent endpoints

- **Body size:** refused above 5 MB at Caddy, nginx and the API. The API checks
  `Content-Length` first and counts chunked uploads as they stream, so a huge body is
  never held in memory. Validation such as "at most 500 snapshots" would otherwise run
  only after the whole body was parsed.
- **Bad credentials:** every 401 costs the client IP one attempt (10 per 5 minutes by
  default). When they run out, the IP gets `429` with `Retry-After` *before* the
  token is looked up, so a flood of guesses does not reach the database.
- **Per-agent budget:** 120 requests per minute per agent (a healthy agent sends about
  8). A leaked token cannot flood ingestion; other agents are unaffected.
- **Client IP:** taken from `X-Forwarded-For` only when the request came through a
  private-network proxy (Caddy → nginx → API). Caddy overwrites the header with the
  real peer address, so clients cannot spoof their IP to dodge the lockout.

Counters live in process memory (one API process). With several replicas they would
move to Redis; the interface stays the same.

## Out of scope

A large distributed DDoS saturates any single server whatever the code does. AWS
Shield Standard (free, automatic) absorbs basic network floods; stronger protection
would put CloudFront and AWS WAF rate rules in front, which costs money and is not
needed for this project.

## Still open

- User login, roles and audit trail: Phase 8.
- Host intrusion signals (sessions, failed logins, new listening ports, sensitive file
  changes): Phase 7b.
