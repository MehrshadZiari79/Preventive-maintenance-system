# database/work_order_finish.py
"""
Finish report details of a work order (v2.5.0).

    work_order_finish   «شرح اقدامات» kept APART from the description of the
                        problem (before, the finish notes overwrote it), the
                        failure cause and the actual repair time
    work_order_labor    hours worked by each person

    settings "labor_rates"   {"<department id>": rial per hour}

The tables come from deploy/add_work_order_finish_tables.sql (db_setup.bat).
Without them the program behaves exactly as before: the finish notes go into
the description, no hours, no failure cause.
"""

from __future__ import annotations

import json
from decimal import Decimal

from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, Unicode, UnicodeText, text

from database.models import Base
from utils.date_helpers import tehran_now

RATES_KEY = "labor_rates"

# علت خرابی (CM / EM).  Stored as the code, shown as the Persian label.
FAILURE_CAUSES = [
    ("mechanical", "مکانیکی (سایش، شکستگی، لقی)"),
    ("electrical", "برقی (موتور، کابل، تابلو)"),
    ("instrument", "ابزار دقیق و کنترل (سنسور، PLC)"),
    ("lubrication", "روانکاری"),
    ("wear", "فرسودگی / پایان عمر قطعه"),
    ("adjustment", "تنظیمات و کالیبراسیون"),
    ("operator", "خطای اپراتور"),
    ("process", "مواد اولیه / فرآیند"),
    ("utility", "تأسیسات (آب، بخار، هوا، برق شبکه)"),
    ("other", "سایر"),
]
CAUSE_LABEL = dict(FAILURE_CAUSES)
CAUSE_SHORT = {code: label.split(" (")[0] for code, label in FAILURE_CAUSES}


class WorkOrderFinish(Base):
    __tablename__ = "work_order_finish"

    work_order_id = Column(Integer, ForeignKey("work_orders.id", ondelete="CASCADE"),
                           primary_key=True, autoincrement=False)
    finish_notes = Column(UnicodeText, nullable=True)
    failure_cause = Column(Unicode(50), nullable=True)
    repair_minutes = Column(Integer, nullable=True)
    updated_at = Column(DateTime, default=tehran_now, onupdate=tehran_now)


class WorkOrderLabor(Base):
    __tablename__ = "work_order_labor"

    id = Column(Integer, primary_key=True)
    work_order_id = Column(Integer, ForeignKey("work_orders.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    personnel_id = Column(Integer, nullable=False, index=True)
    hours = Column(Numeric(8, 2), nullable=False)
    created_at = Column(DateTime, default=tehran_now)


# ---------------------------------------------------------------------------

_available = None


def _factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def available(session_factory=None, refresh=False) -> bool:
    """True when deploy/add_work_order_finish_tables.sql has been run."""
    global _available
    if _available is not None and not refresh:
        return _available
    try:
        session = _factory(session_factory)()
    except Exception:
        return False
    try:
        session.execute(text("SELECT COUNT(*) FROM work_order_finish WHERE 1 = 0"))
        session.execute(text("SELECT COUNT(*) FROM work_order_labor WHERE 1 = 0"))
        ok = True
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        ok = False
    finally:
        session.close()
    _available = ok
    return ok


# ---------------------------------------------------------------------------
# write (inside the caller's session; the caller commits)
# ---------------------------------------------------------------------------

def save_finish(session, work_order_id, finish_notes=None, failure_cause=None,
                repair_minutes=None, labor=None):
    """
    labor: {personnel_id: hours} - replaces the previous hours of this work
    order (a finish report sent again after «بازگردانی» replaces the old one).
    """
    row = session.get(WorkOrderFinish, work_order_id)
    if row is None:
        row = WorkOrderFinish(work_order_id=work_order_id)
        session.add(row)
    row.finish_notes = finish_notes or None
    row.failure_cause = failure_cause or None
    row.repair_minutes = int(repair_minutes) if repair_minutes is not None else None
    row.updated_at = tehran_now()
    if labor is not None:
        session.query(WorkOrderLabor).filter(
            WorkOrderLabor.work_order_id == work_order_id).delete(synchronize_session=False)
        for personnel_id, hours in labor.items():
            if hours is None or float(hours) <= 0:
                continue
            session.add(WorkOrderLabor(work_order_id=work_order_id, personnel_id=int(personnel_id),
                                       hours=Decimal(f"{float(hours):.2f}"),
                                       created_at=tehran_now()))


# ---------------------------------------------------------------------------
# read
# ---------------------------------------------------------------------------

def finish_map(work_order_ids, session=None, session_factory=None) -> dict:
    """{work_order_id: {"notes", "cause", "repair_minutes", "labor": {pid: hours}}}"""
    ids = [int(i) for i in work_order_ids if i is not None]
    if not ids or not available(session_factory):
        return {}
    own = session is None
    if own:
        session = _factory(session_factory)()
    try:
        result = {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for row in session.query(WorkOrderFinish).filter(WorkOrderFinish.work_order_id.in_(chunk)):
                result[row.work_order_id] = {
                    "notes": row.finish_notes or "", "cause": row.failure_cause or "",
                    "repair_minutes": row.repair_minutes, "labor": {},
                }
            for row in session.query(WorkOrderLabor).filter(WorkOrderLabor.work_order_id.in_(chunk)):
                entry = result.setdefault(row.work_order_id, {
                    "notes": "", "cause": "", "repair_minutes": None, "labor": {}})
                entry["labor"][row.personnel_id] = entry["labor"].get(row.personnel_id, 0.0) + float(row.hours or 0)
        return result
    except Exception as exc:
        print("work order finish read:", exc)
        return {}
    finally:
        if own:
            session.close()


def attach(work_orders, session_factory=None):
    """Set wo._finish (dict or None) on each work order object; returns them."""
    items = [w for w in (work_orders or []) if w is not None]
    data = finish_map([getattr(w, "id", None) for w in items], session_factory=session_factory)
    for w in items:
        try:
            w._finish = data.get(getattr(w, "id", None))
        except Exception:
            pass
    return work_orders


def _finish_of(wo):
    info = getattr(wo, "_finish", "missing")
    if info == "missing":
        info = finish_map([getattr(wo, "id", None)]).get(getattr(wo, "id", None))
        try:
            wo._finish = info
        except Exception:
            pass
    return info


def finish_notes(wo) -> str:
    info = _finish_of(wo)
    return (info or {}).get("notes", "") if info else ""


def full_description(wo) -> str:
    """
    The text the program showed as «شرح» before v2.5.0: problem description
    and, when the finish report has its own notes, those notes under it.
    """
    description = getattr(wo, "description", "") or ""
    notes = finish_notes(wo).strip() if available() else ""
    if not notes:
        return description            # exactly as before
    if not description.strip():
        return notes
    return f"{description.rstrip()}\n\nشرح اقدامات: {notes}"


def cause_label(code) -> str:
    return CAUSE_SHORT.get(code or "", code or "")


# ---------------------------------------------------------------------------
# hourly labour rates per department
# ---------------------------------------------------------------------------

def get_rates(session_factory=None) -> dict:
    """{department_id (int): rate per hour (float)}"""
    from database.models import Settings
    session = _factory(session_factory)()
    try:
        row = session.query(Settings).filter(Settings.key == RATES_KEY).first()
        raw = json.loads(row.value) if row and row.value else {}
    except Exception:
        raw = {}
    finally:
        session.close()
    rates = {}
    for key, value in (raw.items() if isinstance(raw, dict) else []):
        try:
            if float(value) > 0:
                rates[int(key)] = float(value)
        except (TypeError, ValueError):
            pass
    return rates


def save_rates(rates: dict, session_factory=None) -> None:
    from database.models import Settings
    session = _factory(session_factory)()
    try:
        value = json.dumps({str(int(k)): float(v) for k, v in rates.items() if v and float(v) > 0})
        row = session.query(Settings).filter(Settings.key == RATES_KEY).first()
        if row is None:
            session.add(Settings(key=RATES_KEY, value=value))
        else:
            row.value = value
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
