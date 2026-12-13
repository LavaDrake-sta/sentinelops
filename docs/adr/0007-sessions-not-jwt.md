# ADR 0007: Server-side sessions in an HttpOnly cookie, not JWTs

- Status: accepted (Phase 8)
- Date: 2026-12-13

## Context

The dashboard needs sign-in, roles (viewer, operator, admin) and an audit trail. The
original plan said "JWT". The only client is our own single-page app on the same origin,
and the API is also reached by agents, which already have their own bearer tokens.

## Decision

Sign-in creates a random 256-bit session token. The browser keeps it in a cookie that is
`HttpOnly` (not readable by JavaScript), `Secure` (HTTPS only) and `SameSite=Strict`
(never sent with a request started by another site). The database stores only the
token's SHA-256 with the user, an absolute expiry (7 days) and an idle timeout (12 h).
Passwords are hashed with Argon2id.

State-changing requests must also carry `X-Requested-With: SentinelOps`. A custom header
cannot be added by a cross-site form, and a cross-site script would need a CORS preflight
the API does not allow - a second CSRF guard next to SameSite.

## Why not JWTs

- **Revocation.** A JWT stays valid until it expires. Disabling a user, changing a role
  or resetting a password must take effect now; with sessions it is a `DELETE`.
  Making JWTs revocable means a server-side deny list - a session store with extra steps.
- **Storage.** A JWT the SPA can read lives in `localStorage` or memory, where any XSS can
  steal it. An `HttpOnly` cookie cannot be read by scripts at all.
- **No benefit to give up.** JWTs shine when many services must verify a token without
  calling the issuer. Here one API verifies its own sessions with one indexed lookup,
  and `last_seen_at` is written at most once a minute.

## Consequences

- One small table (`user_sessions`) and one query per request (cached per request).
- The WebSocket handshake carries the same cookie, so live updates need no extra token.
- Scripts sign in through `/api/v1/auth/login` and keep the cookie (see `scripts/`).
- Not chosen now, worth adding: TOTP two-factor sign-in for admins.
