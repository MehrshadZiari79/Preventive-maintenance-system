# database/equipment_files.py
"""
Equipment files and PM period extensions (v2.5.2.3)
---------------------------------------------------
Tables from deploy/add_equipment_files.sql (db_setup.bat), safe to run again:

    equipment_attachments     photos and files (PDF, Word, Excel, drawings ...)
                              of a machine, kept INSIDE the database (column
                              data, IMAGE), so every computer sees them and
                              they are in the database backup
    pm_schedule_extensions    «تمدید دوره»: a PM whose next due was moved one
                              period because an EM / CM / other work order on
                              the machine did its job (oil changed during a
                              repair ...)
    equipment.weight_text     the weight as free text («بدنه ۱۲۰۰ کیلو، موتور
                              ۳۵۰ کیلو»); the old number column «weight» is
                              kept and still filled when the text is one number

Without the tables / column (db_setup not run yet) everything works as
before: the weight is the old number, and the attachments and extension
windows say that db_setup.bat must be run first.
"""

from __future__ import annotations

import mimetypes
import os
import re

from sqlalchemy import Column, DateTime, ForeignKey, Integer, LargeBinary, Unicode, text

from database.models import Base
from utils.date_helpers import tehran_now

MAX_FILE_MB = 20
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
PHOTO_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
WEIGHT_MAX = 500


class FilesError(ValueError):
    """A file that cannot be saved; the message is for the user."""


class EquipmentAttachment(Base):
    __tablename__ = "equipment_attachments"
    id = Column(Integer, primary_key=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id", ondelete="CASCADE"), nullable=False)
    file_name = Column(Unicode(255), nullable=False)
    kind = Column(Unicode(10), nullable=False, default="file")      # "photo" / "file"
    content_type = Column(Unicode(100), nullable=True)
    size_bytes = Column(Integer, nullable=False, default=0)
    description = Column(Unicode(500), nullable=True)
    data = Column(LargeBinary, nullable=False)
    uploaded_by = Column(Unicode(100), nullable=True)
    uploaded_at = Column(DateTime, default=tehran_now)


class PMExtension(Base):
    __tablename__ = "pm_schedule_extensions"
    id = Column(Integer, primary_key=True)
    schedule_id = Column(Integer, ForeignKey("pm_schedules.id", ondelete="CASCADE"), nullable=False)
    work_order_id = Column(Integer, nullable=True)          # the EM / CM that did the job (may be empty)
    base_date = Column(DateTime, nullable=False)            # the day the period is counted from
    old_next_due = Column(DateTime, nullable=True)
    new_next_due = Column(DateTime, nullable=True)
    old_due_hours = Column(Unicode(30), nullable=True)      # hour PMs: hour-meter numbers (text)
    new_due_hours = Column(Unicode(30), nullable=True)
    reason = Column(Unicode(1000), nullable=True)
    created_by = Column(Unicode(100), nullable=True)
    created_at = Column(DateTime, default=tehran_now)


# ---------------------------------------------------------------------------
# is db_setup done?
# ---------------------------------------------------------------------------

_checked = {}


def _factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def _probe(key, sql, session_factory=None, refresh=False):
    if key in _checked and not refresh:
        return _checked[key]
    try:
        session = _factory(session_factory)()
    except Exception:
        return False
    try:
        session.execute(text(sql))
        ok = True
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        ok = False
    finally:
        session.close()
    _checked[key] = ok
    return ok


def files_available(session_factory=None, refresh=False) -> bool:
    return _probe("files", "SELECT COUNT(*) FROM equipment_attachments WHERE 1 = 0", session_factory, refresh)


def extensions_available(session_factory=None, refresh=False) -> bool:
    return _probe("ext", "SELECT COUNT(*) FROM pm_schedule_extensions WHERE 1 = 0", session_factory, refresh)


def weight_text_available(session_factory=None, refresh=False) -> bool:
    return _probe("weight", "SELECT weight_text FROM equipment WHERE 1 = 0", session_factory, refresh)


NOT_READY = ("این امکان بعد از اجرای db_setup.bat روی دیتابیس فعال می‌شود\n"
             "(جدول‌های تازه نسخه 2.5.2.3 هنوز ساخته نشده‌اند).")


def ensure_demo(engine):
    """The demo (SQLite) database: the text column of the weight."""
    with engine.begin() as con:
        try:
            con.execute(text("SELECT weight_text FROM equipment WHERE 1 = 0"))
        except Exception:
            con.execute(text("ALTER TABLE equipment ADD COLUMN weight_text NVARCHAR(500)"))
    _checked.clear()


# ---------------------------------------------------------------------------
# weight as text
# ---------------------------------------------------------------------------

def number_text(value) -> str:
    """1500.0 -> "1500", 12.5 -> "12.5", None -> ""."""
    if value in (None, ""):
        return ""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{f:,.3f}".rstrip("0").rstrip(".").replace(",", "")


_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")


def weight_number(text_value):
    """The old number column: the text when it is one plain number, else None."""
    t = str(text_value or "").strip().translate(_DIGITS).replace(",", "").replace("،", "")
    t = re.sub(r"\s*(کیلوگرم|کیلو|kg|KG|Kg)\s*$", "", t).strip()
    try:
        return float(t) if t else None
    except ValueError:
        return None


def clean_weight(value) -> str:
    t = str(value or "").strip()
    if isinstance(value, (int, float)):
        t = number_text(value)
    if len(t) > WEIGHT_MAX:
        raise FilesError(f"متن وزن حداکثر {WEIGHT_MAX} حرف است.")
    return t


def weights(session, equipment_ids, fallback=None) -> dict:
    """{equipment_id: weight text}; the old number when there is no text."""
    ids = [int(i) for i in equipment_ids if i is not None]
    out = {}
    if not ids:
        return out
    if weight_text_available():
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ", ".join(str(i) for i in chunk)        # ints only
            for eq_id, wt, wn in session.execute(text(
                    f"SELECT id, weight_text, weight FROM equipment WHERE id IN ({marks})")):
                out[eq_id] = (wt or "").strip() or number_text(wn)
    else:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ", ".join(str(i) for i in chunk)
            for eq_id, wn in session.execute(text(f"SELECT id, weight FROM equipment WHERE id IN ({marks})")):
                out[eq_id] = number_text(wn)
    return out


def weight_of(session, equipment) -> str:
    """Weight text of one Equipment object (inside an open session)."""
    if equipment is None:
        return ""
    return weights(session, [equipment.id]).get(equipment.id, number_text(getattr(equipment, "weight", None)))


def save_weight(session, equipment, value) -> None:
    """Inside the caller's session (committed by the caller)."""
    t = clean_weight(value)
    equipment.weight = weight_number(t)
    if weight_text_available() and equipment.id is not None:
        session.flush()
        session.execute(text("UPDATE equipment SET weight_text = :t WHERE id = :i"),
                        {"t": t or None, "i": int(equipment.id)})


# ---------------------------------------------------------------------------
# attachments
# ---------------------------------------------------------------------------

def _big_reads(session):
    """SQL Server sends at most 4 KB - 64 KB of an IMAGE column unless TEXTSIZE is raised."""
    try:
        if session.get_bind().dialect.name == "mssql":
            session.execute(text("SET TEXTSIZE 2147483647"))
    except Exception:
        pass


def kind_of(file_name) -> str:
    return "photo" if os.path.splitext(str(file_name))[1].lower() in PHOTO_EXT else "file"


def size_text(n) -> str:
    n = int(n or 0)
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    if n >= 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n} B"


def list_attachments(equipment_id, session_factory=None) -> list:
    """[{id, file_name, kind, size, description, uploaded_by, uploaded_at}] without the data."""
    if not files_available(session_factory):
        return []
    s = _factory(session_factory)()
    try:
        rows = (s.query(EquipmentAttachment.id, EquipmentAttachment.file_name, EquipmentAttachment.kind,
                        EquipmentAttachment.size_bytes, EquipmentAttachment.description,
                        EquipmentAttachment.uploaded_by, EquipmentAttachment.uploaded_at,
                        EquipmentAttachment.content_type)
                .filter(EquipmentAttachment.equipment_id == int(equipment_id))
                .order_by(EquipmentAttachment.uploaded_at.desc(), EquipmentAttachment.id.desc()).all())
        return [{"id": r[0], "file_name": r[1], "kind": r[2] or kind_of(r[1]), "size": r[3] or 0,
                 "description": r[4] or "", "uploaded_by": r[5] or "", "uploaded_at": r[6],
                 "content_type": r[7] or ""} for r in rows]
    finally:
        s.close()


def attachment_counts(equipment_ids, session_factory=None) -> dict:
    """{equipment_id: (photos, files)}."""
    ids = [int(i) for i in equipment_ids if i is not None]
    if not ids or not files_available(session_factory):
        return {}
    from sqlalchemy import func
    s = _factory(session_factory)()
    try:
        out = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for eq_id, kind, n in (s.query(EquipmentAttachment.equipment_id, EquipmentAttachment.kind,
                                           func.count(EquipmentAttachment.id))
                                   .filter(EquipmentAttachment.equipment_id.in_(chunk))
                                   .group_by(EquipmentAttachment.equipment_id, EquipmentAttachment.kind)):
                photos, files = out.get(eq_id, (0, 0))
                out[eq_id] = (photos + n, files) if kind == "photo" else (photos, files + n)
        return out
    finally:
        s.close()


def add_attachment(equipment_id, path, description="", user_name="", session_factory=None) -> dict:
    """Read the file from disk and keep it in the database. Returns its row (without data)."""
    if not files_available(session_factory):
        raise FilesError(NOT_READY)
    if not os.path.isfile(path):
        raise FilesError("فایل پیدا نشد.")
    size = os.path.getsize(path)
    if size <= 0:
        raise FilesError("فایل خالی است.")
    if size > MAX_FILE_BYTES:
        raise FilesError(f"حجم فایل {size_text(size)} است؛ حداکثر {MAX_FILE_MB} MB مجاز است.\n"
                         "عکس‌ها را کوچک‌تر کنید یا PDF را فشرده ذخیره کنید.")
    with open(path, "rb") as fh:
        data = fh.read()
    name = os.path.basename(path)[:255]
    description = str(description or "").strip()[:500]
    s = _factory(session_factory)()
    try:
        row = EquipmentAttachment(equipment_id=int(equipment_id), file_name=name, kind=kind_of(name),
                                  content_type=(mimetypes.guess_type(name)[0] or "")[:100], size_bytes=size,
                                  description=description or None, data=data,
                                  uploaded_by=str(user_name or "")[:100] or None, uploaded_at=tehran_now())
        s.add(row)
        s.commit()
        out = {"id": row.id, "file_name": name, "kind": row.kind, "size": size, "description": description,
               "uploaded_by": row.uploaded_by or "", "uploaded_at": row.uploaded_at}
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
    try:
        from utils.logger import log_action
        log_action("ATTACH", "equipment", int(equipment_id), f"{name} ({size_text(size)})")
    except Exception:
        pass
    return out


def attachment_data(attachment_id, session_factory=None):
    """(file_name, bytes) or None."""
    if not files_available(session_factory):
        return None
    s = _factory(session_factory)()
    try:
        _big_reads(s)
        row = (s.query(EquipmentAttachment.file_name, EquipmentAttachment.data, EquipmentAttachment.size_bytes)
               .filter(EquipmentAttachment.id == int(attachment_id)).first())
        if row is None:
            return None
        data = bytes(row[1] or b"")
        if row[2] and len(data) != int(row[2]):
            raise FilesError(f"فایل کامل خوانده نشد ({size_text(len(data))} از {size_text(row[2])}).")
        return row[0], data
    finally:
        s.close()


def update_description(attachment_id, description, session_factory=None) -> None:
    s = _factory(session_factory)()
    try:
        row = s.get(EquipmentAttachment, int(attachment_id))
        if row is not None:
            row.description = str(description or "").strip()[:500] or None
            s.commit()
    finally:
        s.close()


def delete_attachment(attachment_id, session_factory=None) -> str:
    s = _factory(session_factory)()
    try:
        row = (s.query(EquipmentAttachment.id, EquipmentAttachment.equipment_id, EquipmentAttachment.file_name)
               .filter(EquipmentAttachment.id == int(attachment_id)).first())
        if row is None:
            return ""
        s.query(EquipmentAttachment).filter(EquipmentAttachment.id == int(attachment_id)).delete(
            synchronize_session=False)
        s.commit()
    finally:
        s.close()
    try:
        from utils.logger import log_action
        log_action("DETACH", "equipment", int(row[1]), row[2])
    except Exception:
        pass
    return row[2]


def delete_for_equipment(session, equipment_id) -> None:
    """Before an equipment is deleted (inside the caller's session)."""
    if files_available():
        session.query(EquipmentAttachment).filter(
            EquipmentAttachment.equipment_id == int(equipment_id)).delete(synchronize_session=False)


# ---------------------------------------------------------------------------
# PM period extensions
# ---------------------------------------------------------------------------

def extensions(schedule_ids, session_factory=None) -> dict:
    """{schedule_id: [extension dicts, newest first]}."""
    ids = [int(i) for i in schedule_ids if i is not None]
    if not ids or not extensions_available(session_factory):
        return {}
    s = _factory(session_factory)()
    try:
        out = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for e in (s.query(PMExtension).filter(PMExtension.schedule_id.in_(chunk))
                      .order_by(PMExtension.created_at.desc(), PMExtension.id.desc())):
                out.setdefault(e.schedule_id, []).append({
                    "id": e.id, "work_order_id": e.work_order_id, "base_date": e.base_date,
                    "old_next_due": e.old_next_due, "new_next_due": e.new_next_due,
                    "old_due_hours": e.old_due_hours or "", "new_due_hours": e.new_due_hours or "",
                    "reason": e.reason or "", "created_by": e.created_by or "", "created_at": e.created_at})
        return out
    finally:
        s.close()
