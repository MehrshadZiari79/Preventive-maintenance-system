# database/admin_messages.py
"""
«پیام ادمین»: messages the system administrator shows to users right after
login (a large window in the middle of the screen; closing it = read).

No new table: everything is kept in the existing `settings` table.

    settings.key = "admin_messages"            JSON list of messages
    settings.key = "admin_msg_read:<user id>"  JSON list of "<id>:<rev>" read

A message:
    {"id": 3, "title": "پیام ادمین", "text": "...", "active": true,
     "roles": [] (= every user) or ["technician", ...],
     "rev": 1, "created_at": "2026-11-25T10:00:00", "created_by": "admin",
     "updated_at": "..."}

"rev" goes up when the admin chooses «نمایش دوباره به همه»: every user then
sees the message once more.
"""

from __future__ import annotations

import json

from database.models import Settings, User
from utils.date_helpers import tehran_now

MESSAGES_KEY = "admin_messages"
READ_PREFIX = "admin_msg_read:"
DEFAULT_TITLE = "پیام ادمین"


def _factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def _load_json(value, default):
    try:
        data = json.loads(value or "")
    except (TypeError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def _get_row(session, key):
    return session.query(Settings).filter(Settings.key == key).first()


def _set_value(session, key, value):
    row = _get_row(session, key)
    text = json.dumps(value, ensure_ascii=False)
    if row is None:
        session.add(Settings(key=key, value=text))
    else:
        row.value = text


def _read_key(user_id):
    return f"{READ_PREFIX}{int(user_id)}"


def _stamp(message):
    return f"{message.get('id')}:{message.get('rev', 1)}"


def _for_role(message, role):
    roles = message.get("roles") or []
    return not roles or str(role or "") in roles


# ---------------------------------------------------------------------------
# admin side
# ---------------------------------------------------------------------------

def list_messages(session_factory=None) -> list[dict]:
    """All messages, newest first."""
    session = _factory(session_factory)()
    try:
        row = _get_row(session, MESSAGES_KEY)
        messages = _load_json(row.value if row else "", [])
    finally:
        session.close()
    messages = [m for m in messages if isinstance(m, dict) and m.get("id") is not None]
    messages.sort(key=lambda m: int(m.get("id") or 0), reverse=True)
    return messages


def save_message(title, text, roles=None, active=True, message_id=None,
                 show_again=False, author="", session_factory=None) -> dict:
    """Create (message_id None) or update a message; returns it."""
    text = str(text or "").strip()
    if not text:
        raise ValueError("متن پیام خالی است.")
    title = str(title or "").strip() or DEFAULT_TITLE
    now = tehran_now().replace(microsecond=0).isoformat()
    session = _factory(session_factory)()
    try:
        row = _get_row(session, MESSAGES_KEY)
        messages = _load_json(row.value if row else "", [])
        if message_id is None:
            new_id = max([int(m.get("id") or 0) for m in messages] + [0]) + 1
            message = {"id": new_id, "rev": 1, "created_at": now, "created_by": author}
            messages.append(message)
        else:
            message = next((m for m in messages if m.get("id") == message_id), None)
            if message is None:
                raise ValueError("پیام پیدا نشد؛ شاید حذف شده است.")
            if show_again:
                message["rev"] = int(message.get("rev") or 1) + 1
        message.update({
            "title": title,
            "text": text,
            "roles": sorted({str(r) for r in (roles or []) if r}),
            "active": bool(active),
            "updated_at": now,
        })
        _set_value(session, MESSAGES_KEY, messages)
        session.commit()
        return dict(message)
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def set_active(message_id, active, session_factory=None) -> None:
    _change(message_id, lambda m: m.update(active=bool(active)), session_factory)


def show_again(message_id, session_factory=None) -> None:
    """Every user sees the message once more."""
    _change(message_id, lambda m: m.update(rev=int(m.get("rev") or 1) + 1), session_factory)


def delete_message(message_id, session_factory=None) -> None:
    session = _factory(session_factory)()
    try:
        row = _get_row(session, MESSAGES_KEY)
        messages = _load_json(row.value if row else "", [])
        messages = [m for m in messages if m.get("id") != message_id]
        _set_value(session, MESSAGES_KEY, messages)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _change(message_id, change, session_factory=None):
    session = _factory(session_factory)()
    try:
        row = _get_row(session, MESSAGES_KEY)
        messages = _load_json(row.value if row else "", [])
        message = next((m for m in messages if m.get("id") == message_id), None)
        if message is None:
            raise ValueError("پیام پیدا نشد؛ شاید حذف شده است.")
        change(message)
        message["updated_at"] = tehran_now().replace(microsecond=0).isoformat()
        _set_value(session, MESSAGES_KEY, messages)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def readers(message, session_factory=None) -> list[str]:
    """Full names of the users who have read this version of the message."""
    stamp = _stamp(message)
    session = _factory(session_factory)()
    try:
        rows = session.query(Settings.key, Settings.value).filter(
            Settings.key.like(READ_PREFIX + "%")).all()
        ids = []
        for key, value in rows:
            if stamp in _load_json(value, []):
                try:
                    ids.append(int(key[len(READ_PREFIX):]))
                except ValueError:
                    pass
        if not ids:
            return []
        users = session.query(User.full_name, User.username).filter(User.id.in_(ids)).all()
        return sorted((full or name or "") for full, name in users)
    finally:
        session.close()


def read_counts(messages, session_factory=None) -> dict:
    """{message id: number of users who read its current version}."""
    stamps = {_stamp(m): m.get("id") for m in messages}
    counts = {m.get("id"): 0 for m in messages}
    session = _factory(session_factory)()
    try:
        rows = session.query(Settings.value).filter(
            Settings.key.like(READ_PREFIX + "%")).all()
    finally:
        session.close()
    for (value,) in rows:
        for stamp in set(_load_json(value, [])):
            if stamp in stamps:
                counts[stamps[stamp]] += 1
    return counts


# ---------------------------------------------------------------------------
# user side
# ---------------------------------------------------------------------------

def unread_for(user_id, role, session_factory=None) -> list[dict]:
    """Active messages this user has not read yet, oldest first."""
    session = _factory(session_factory)()
    try:
        row = _get_row(session, MESSAGES_KEY)
        messages = _load_json(row.value if row else "", [])
        if not messages:
            return []
        read_row = _get_row(session, _read_key(user_id))
        read = set(_load_json(read_row.value if read_row else "", []))
    finally:
        session.close()
    result = [
        m for m in messages
        if isinstance(m, dict) and m.get("active") and str(m.get("text") or "").strip()
        and _for_role(m, role) and _stamp(m) not in read
    ]
    result.sort(key=lambda m: int(m.get("id") or 0))
    return result


def mark_read(user_id, message, session_factory=None) -> None:
    session = _factory(session_factory)()
    try:
        key = _read_key(user_id)
        row = _get_row(session, key)
        read = _load_json(row.value if row else "", [])
        stamp = _stamp(message)
        # keep only the newest version of each message
        prefix = f"{message.get('id')}:"
        read = [s for s in read if not str(s).startswith(prefix)] + [stamp]
        _set_value(session, key, read)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def known_roles(session_factory=None) -> list[str]:
    """Role names used by the users (for the «مخاطبان» check boxes)."""
    roles = ["admin", "manager", "technician", "production_expert"]
    session = _factory(session_factory)()
    try:
        for (role,) in session.query(User.role).distinct().all():
            role = str(getattr(role, "value", role) or "")
            if role and role not in roles:
                roles.append(role)
    except Exception:
        pass
    finally:
        session.close()
    return roles
