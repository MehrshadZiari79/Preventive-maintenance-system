"""
Password hashing for the users table.

New format (from v2.4.9), salted PBKDF2-SHA256:

    pbkdf2_sha256$150000$<salt hex>$<hash hex>      (about 120 characters)

Old format: unsalted SHA-256, 64 hex characters.  Old hashes still work; on
the next successful login the program replaces them with the new format
(AuthManager.login), so nobody has to reset a password.

The master admin account (auth/master_admin.py) keeps its SHA-256 value from
the private db_secrets.py and is never converted.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re

ALGORITHM = "pbkdf2_sha256"
ITERATIONS = 150_000
_LEGACY = re.compile(r"^[0-9a-f]{64}$")


def _pbkdf2(password: str, salt: bytes, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt, iterations).hex()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return f"{ALGORITHM}${ITERATIONS}${salt.hex()}${_pbkdf2(password, salt, ITERATIONS)}"


def is_legacy(stored: str) -> bool:
    return bool(_LEGACY.match(str(stored or "").strip().lower()))


def verify_password(password: str, stored: str) -> bool:
    stored = str(stored or "").strip()
    if not stored:
        return False
    if stored.startswith(ALGORITHM + "$"):
        try:
            _, iterations, salt_hex, expected = stored.split("$", 3)
            actual = _pbkdf2(password, bytes.fromhex(salt_hex), int(iterations))
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(actual, expected.lower())
    if is_legacy(stored):
        actual = hashlib.sha256(str(password).encode("utf-8")).hexdigest()
        return hmac.compare_digest(actual, stored.lower())
    return False


def needs_upgrade(stored: str) -> bool:
    """True for an old SHA-256 hash or fewer iterations than ITERATIONS."""
    stored = str(stored or "").strip()
    if is_legacy(stored):
        return True
    try:
        algorithm, iterations, _salt, _hash = stored.split("$", 3)
        return algorithm != ALGORITHM or int(iterations) < ITERATIONS
    except (ValueError, TypeError):
        return False
