"""Password hashing with Argon2id.

Argon2id is memory-hard: guessing costs memory as well as CPU, which makes GPU and
ASIC cracking of a stolen hash far more expensive than with bcrypt or PBKDF2. The
parameters are argon2-cffi's RFC 9106 "low memory" profile (64 MiB, 3 passes); they are
stored inside each hash, so raising them later rehashes users on their next login.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()  # Argon2id by default

MIN_PASSWORD_LENGTH = 12
# Verified when the email is unknown, so "no such user" takes as long as "wrong
# password" and response times do not reveal which accounts exist.
_DUMMY_HASH = _hasher.hash("not-a-real-password-just-for-timing")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def password_problem(password: str, *, email: str = "") -> str | None:
    """A readable reason the password is too weak, or None.

    Length beats composition rules (NIST SP 800-63B): no "one symbol" requirements, just
    long enough and not the account name itself.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if len(password) > 256:
        return "Use at most 256 characters."
    local = email.split("@", 1)[0].lower()
    if local and len(local) >= 4 and local in password.lower():
        return "Do not use your email address in the password."
    return None
