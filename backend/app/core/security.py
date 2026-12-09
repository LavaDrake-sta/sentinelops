"""Opaque tokens for agents and enrollment.

A token is 32 random bytes (256 bits) behind a readable prefix:
    sk_agent_3q2+7w...   - a server's permanent agent credential
    sk_join_Xk9b...      - a group join token for self-enrollment

Only SHA-256(token) is stored. A slow hash (Argon2, bcrypt) is needed for *passwords*,
which have little entropy and can be brute-forced. A 256-bit random token cannot be
guessed, so a fast hash is enough, and it keeps every authenticated request cheap.
"""

import hashlib
import secrets

AGENT_TOKEN_PREFIX = "sk_agent_"  # noqa: S105 - a public prefix, not a secret
JOIN_TOKEN_PREFIX = "sk_join_"  # noqa: S105
DISPLAY_PREFIX_LENGTH = 16


def generate_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def display_prefix(token: str) -> str:
    """Enough to recognise a token in the UI and in logs, useless for authentication."""
    return token[:DISPLAY_PREFIX_LENGTH]
