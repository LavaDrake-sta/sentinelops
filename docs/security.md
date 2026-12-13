# Security model

What SentinelOps protects against today, how, and what is still open. "Public" means
reachable from the internet in the AWS deployment; locally every port is bound to
`127.0.0.1`.

## Attack surface

| Entry point | Who can reach it | Protection |
|---|---|---|
| `/api/agent/*` | Public | Bearer token (256-bit, stored as SHA-256); IP lockout after repeated bad tokens; per-agent request budget; 5 MB body cap; strict schema with batch limits |
| `/api/install.sh`, `/api/health` | Public | Static / read-only; no secrets in the script |
| Dashboard, `/api/v1/*`, WebSocket | `admin_cidr` only (Caddy) | Sign-in (Argon2id, HttpOnly session cookie), roles, CSRF header, audit trail; the network restriction stays as a second lock |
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

## Host security monitoring (Phase 7b)

The agent's security module reports who is logged in and from where, which TCP ports
are listening, and SHA-256 hashes of sensitive files; it also reads logins and sudo
from the journal. The server keeps the latest state per server, treats the first one
as the baseline and records every later change as a security event. Three rules turn
events into alerts: many failed logins from one address (brute force), a new listening
port, a changed sensitive file. Every alert pins an incident for a person to review.

Least privilege: the agent runs as its own user with one extra capability,
`CAP_DAC_READ_SEARCH` (read any file, nothing else), so it can hash `/etc/shadow` and
sudoers without root. Which process owns a port is shown only when the agent may inspect
that process; granting `CAP_SYS_PTRACE` for it was judged too broad. Command lines of
processes are never collected (they can contain secrets).

## Sign-in, roles and audit (Phase 8)

- **Passwords:** Argon2id, at least 12 characters, not containing the email name.
  Unknown email and wrong password give the same answer in the same time.
- **Sessions:** a random token in an `HttpOnly`, `Secure`, `SameSite=Strict` cookie; the
  database stores its SHA-256. 7-day lifetime, 12-hour idle timeout. Why not JWTs:
  [ADR 0007](adr/0007-sessions-not-jwt.md).
- **CSRF:** SameSite=Strict, plus a required `X-Requested-With` header on every change.
- **Sign-in throttling:** 5 failures per account and 20 per address per 15 minutes. The
  account is throttled, never disabled, so nobody can lock the admin out by guessing.
- **Roles:** viewer reads; operator also acknowledges and resolves alerts and reviews
  incidents; admin also manages servers, agent tokens, rules, users and deletes reviewed
  incidents. The last active admin cannot be demoted or disabled.
- **Changes take effect now:** disabling a user, changing a role or resetting a password
  ends that user's sessions; changing your own password ends your other sessions.
- **Audit trail:** sign-ins (also failed ones), user and role changes, server, token,
  rule, alert and incident actions, with who, from where and the request id. Rows are
  append-only (a database trigger refuses updates and deletes).
- **First admin:** created once from `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD`,
  or with `python -m app.cli create-user`. On AWS the password is generated on the
  instance and stored encrypted in Parameter Store.

## Controlled recovery (Phase 9)

- **Four checks:** the catalog (with a minimum role), the server's allowlist (off by
  default, admins), what the agent offers (its local list in root-owned `agent.yaml`), and
  the agent checking that list again before it runs anything. Details and trade-offs:
  [ADR 0008](adr/0008-recovery-at-most-once-polkit.md).
- **No shell, no new privilege:** fixed argv with `--` before the unit name; unit names
  are validated by the API, the agent and the installer. `systemctl restart` is permitted
  by a polkit rule for exactly that verb, those units and the agent's user. The agent
  keeps `NoNewPrivileges`.
- **Changes are confirmed:** restarting needs an explicit confirmation in the request
  (the dashboard asks first); read-only checks do not.
- **At most once:** each action is handed out once (`SKIP LOCKED`) and never re-run; a
  lost result is shown as unknown. One open action per target.
- **Audited end to end:** request, hand-out, result, expiry and allowlist changes.

## Still open

- Two-factor sign-in (TOTP) for admins.
