"""
Master admin account: a fixed password that cannot be changed in the program.

Configured in the PRIVATE file database/db_secrets.py (never committed):

    MASTER_ADMIN_USERNAME = "admin"
    MASTER_ADMIN_PASSWORD_SHA256 = "<64 hex characters>"

Only the SHA-256 of the password is stored there, never the password itself.
To make the value:  python -c "import hashlib;print(hashlib.sha256(b'NEW PASSWORD').hexdigest())"

When both are set:
  * the account always exists, is active, has the role «admin» and has
    exactly this password (it is restored at start-up and at every login,
    so a change made directly in the database does not survive);
  * the program refuses to change its password, username or role, to
    deactivate it or to delete it.
When they are not set, nothing here does anything.
"""

from __future__ import annotations

import hashlib
import re

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _secrets():
    try:
        from database import db_secrets
        return db_secrets
    except Exception:
        return None


def master_username() -> str:
    """The protected username, or "" when no master account is configured."""
    sec = _secrets()
    name = str(getattr(sec, "MASTER_ADMIN_USERNAME", "") or "").strip()
    return name if name and master_hash() else ""


def master_hash() -> str:
    sec = _secrets()
    value = str(getattr(sec, "MASTER_ADMIN_PASSWORD_SHA256", "") or "").strip().lower()
    return value if _HEX64.match(value) else ""


def is_master_username(username) -> bool:
    name = master_username()
    return bool(name) and str(username or "").strip().lower() == name.lower()


def is_master_user(user) -> bool:
    """`user` is a User object or a dict with "username"."""
    if user is None:
        return False
    username = user.get("username") if isinstance(user, dict) else getattr(user, "username", None)
    return is_master_username(username)


def password_matches(password: str) -> bool:
    expected = master_hash()
    return bool(expected) and hashlib.sha256(str(password).encode("utf-8")).hexdigest() == expected


def ensure_master_admin(session) -> None:
    """Create or repair the master account (caller commits)."""
    name = master_username()
    if not name:
        return
    from database.models import User, UserRole
    user = session.query(User).filter(User.username == name).first()
    if user is None:
        session.add(User(
            username=name,
            password_hash=master_hash(),
            full_name="مدیر سیستم",
            role=UserRole.ADMIN.value,
            is_active=True,
        ))
        return
    if user.password_hash != master_hash():
        user.password_hash = master_hash()
    role = getattr(user.role, "value", user.role)
    if role != UserRole.ADMIN.value:
        user.role = UserRole.ADMIN.value
    if not user.is_active:
        user.is_active = True


PROTECTED_MESSAGE = (
    "این حساب، حساب اصلی مدیر سیستم است.\n"
    "رمز عبور، نام کاربری و نقش آن ثابت است و نمی‌توان آن را غیرفعال یا حذف کرد."
)
