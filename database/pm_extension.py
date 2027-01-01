# database/pm_extension.py
"""
«تمدید دوره» of a PM schedule (v2.5.2.3)
---------------------------------------
An EM / CM (or any other work order) on the machine already did what the PM
would do - for example the oil was changed during a repair. The PM is then
counted again from the day of that work:

    PM by days    next due = that day + one period (the same rule as after a
                  PM is completed: PMRepository.update_after_completion)
    PM by hours   next due hours = the machine's hours on that day + one
                  interval; «or every N days» counts from that day
                  (database/pm_meter.py)

«آخرین انجام» is not changed (the PM itself was not done). The reason, the
work order and the old / new due are written:
    * in the PM's notes (always), and
    * in pm_schedule_extensions (after db_setup.bat; shown in the PM details)
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from utils.date_helpers import tehran_now
from utils.date_helpers import to_jalali_date_str as _jalali

OPEN_NAMES = ("PENDING_APPROVAL", "PENDING", "IN_PROGRESS", "FINISH_REQUESTED")
FREQ_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 90, "biannual": 180, "annual": 365,
             "yearly": 365}
TYPE_TEXT = {"EMERGENCY": "EM", "CORRECTIVE": "CM", "PREVENTIVE": "PM", "PM": "PM", "INSPECTION": "بازرسی"}


def to_jalali_date_str(value):
    """1405/10/06 (as the forms show dates)."""
    return (_jalali(value) or "").replace("-", "/") if value else ""


class ExtensionError(ValueError):
    """The message is for the user."""


def _factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def _name(value):
    return getattr(value, "name", value) or ""


def work_order_date(wo):
    """The day a work order did its job: its end, else its start, else when it was made."""
    return getattr(wo, "end_time", None) or getattr(wo, "start_time", None) or getattr(wo, "created_at", None)


def work_order_text(wo):
    when = work_order_date(wo)
    kind = TYPE_TEXT.get(_name(wo.type), _name(wo.type))
    return f"#{wo.id} · {kind} · {wo.title or ''}" + (f" · {to_jalali_date_str(when)}" if when else "")


def candidates(schedule_id, session_factory=None, days=400) -> list:
    """Work orders on the PM's machine that can be the reason: newest first,
    not the PM's own work orders, of the last `days` days.
    [(text, work_order_id, day)]"""
    from database.models import PMSchedule
    from database.work_order import WorkOrder
    s = _factory(session_factory)()
    try:
        p = s.get(PMSchedule, int(schedule_id))
        if p is None or not p.equipment_id:
            return []
        since = tehran_now() - timedelta(days=days)
        rows = (s.query(WorkOrder).filter(WorkOrder.equipment_id == p.equipment_id,
                                          WorkOrder.created_at >= since)
                .order_by(WorkOrder.id.desc()).limit(300).all())
        out = []
        for w in rows:
            if w.schedule_id == p.id:
                continue
            status = _name(w.status)
            if status == "REJECTED":
                continue
            out.append((work_order_text(w) + ("" if status in ("APPROVED", "FINISH_REQUESTED") else " · (باز)"),
                        w.id, work_order_date(w)))
        return out
    finally:
        s.close()


def _interval_days(schedule):
    try:
        days = int(schedule.interval_days or 0)
    except (TypeError, ValueError):
        days = 0
    if days <= 0:
        days = FREQ_DAYS.get(str(schedule.frequency or "").lower(), 0)
    return days


def _as_datetime(day, keep_time=None):
    if isinstance(day, datetime):
        return day
    if day is None:
        return None
    return datetime.combine(day, (keep_time or time(8, 0)))


def _plan(session, schedule):
    try:
        from database import pm_meter
        if pm_meter.is_hours(schedule.frequency) and pm_meter.available():
            return session.get(pm_meter.PMMeterPlan, schedule.id)
    except Exception:
        return None
    return None


def _compute(session, schedule, base):
    """(new_next_due, old_hours_text, new_hours_text, plan) without saving.
    For hour PMs the plan is changed in the session (flush only)."""
    plan = _plan(session, schedule)
    if plan is not None:
        from database import pm_meter
        old = pm_meter.plan_status(session, plan, schedule)
        day = pm_meter.day_start(base)
        life = pm_meter.life_at(session, schedule.equipment_id, day, plan)
        plan.next_due_hours = pm_meter._dec(life + int(plan.interval_hours or 0))
        plan.time_base_date = day
        session.flush()
        new = pm_meter.plan_status(session, plan, schedule)
        if new["next_due_hours"] <= old["next_due_hours"]:
            raise ExtensionError(
                f"با این تاریخ، PM بعدی در ساعت‌شمار ({pm_meter.hours_text(new['next_due_hours'])}) از عدد فعلی "
                f"({pm_meter.hours_text(old['next_due_hours'])}) جلوتر نمی‌رود؛ تمدید لازم نیست.")
        return (pm_meter._next_due(new), pm_meter.hours_text(old["next_due_hours"]),
                pm_meter.hours_text(new["next_due_hours"]), plan)
    days = _interval_days(schedule)
    if days <= 0:
        raise ExtensionError("دوره تناوب این PM معلوم نیست (بازه روز را در ویرایش PM وارد کنید).")
    return base + timedelta(days=days), "", "", None


def preview(schedule_id, base_day, session_factory=None) -> dict:
    """What «تمدید دوره» would do (nothing is saved)."""
    from database.models import PMSchedule
    s = _factory(session_factory)()
    try:
        p = s.get(PMSchedule, int(schedule_id))
        if p is None:
            raise ExtensionError("برنامه PM یافت نشد.")
        base = _as_datetime(base_day, p.next_due.time() if p.next_due else None)
        new_due, old_h, new_h, _plan_ = _compute(s, p, base)
        return {"old_due": p.next_due, "new_due": new_due,
                "old_hours": old_h, "new_hours": new_h, "hours": _plan_ is not None}
    finally:
        s.rollback()
        s.close()


def open_work_orders(schedule_id, session_factory=None) -> list:
    """[(id, status)] of the PM's work orders that are not finished yet."""
    from database.work_order import WorkOrder, WorkOrderStatus
    s = _factory(session_factory)()
    try:
        names = [WorkOrderStatus[n] for n in OPEN_NAMES if n in WorkOrderStatus.__members__]
        return [(i, _name(st)) for i, st in s.query(WorkOrder.id, WorkOrder.status)
                .filter(WorkOrder.schedule_id == int(schedule_id), WorkOrder.status.in_(names))
                .order_by(WorkOrder.id)]
    finally:
        s.close()


def extend(schedule_id, base_day, reason, work_order_id=None, user_name="", session_factory=None) -> dict:
    """Move the PM one period from base_day. Returns {old_due, new_due, old_hours, new_hours, note}."""
    from database.equipment_files import PMExtension, extensions_available
    from database.models import PMSchedule
    from database.work_order import WorkOrder
    reason = str(reason or "").strip()
    if not reason:
        raise ExtensionError("علت تمدید دوره را بنویسید.")
    if len(reason) > 900:
        raise ExtensionError("علت تمدید حداکثر 900 حرف است.")
    s = _factory(session_factory)()
    try:
        p = s.get(PMSchedule, int(schedule_id))
        if p is None:
            raise ExtensionError("برنامه PM یافت نشد.")
        if not p.is_active:
            raise ExtensionError("این برنامه PM غیرفعال است.")
        wo = None
        if work_order_id:
            wo = s.get(WorkOrder, int(work_order_id))
            if wo is None:
                raise ExtensionError(f"دستور کار #{work_order_id} یافت نشد.")
            if wo.equipment_id != p.equipment_id:
                raise ExtensionError("این دستور کار مربوط به تجهیز این PM نیست.")
        base = _as_datetime(base_day, p.next_due.time() if p.next_due else None)
        if base is None:
            raise ExtensionError("تاریخ انجام را وارد کنید.")
        if base > tehran_now() + timedelta(days=1):
            raise ExtensionError("تاریخ انجام نمی‌تواند در آینده باشد.")
        old_due = p.next_due
        new_due, old_h, new_h, plan = _compute(s, p, base)
        if old_due is not None and new_due is not None and plan is None and new_due <= old_due:
            raise ExtensionError(
                f"با این تاریخ، سررسید جدید ({to_jalali_date_str(new_due)}) از سررسید فعلی "
                f"({to_jalali_date_str(old_due)}) جلوتر نمی‌رود؛ تمدید لازم نیست.")
        p.next_due = new_due
        if hasattr(p, "updated_at"):
            p.updated_at = tehran_now()
        what = work_order_text(wo) if wo is not None else "بدون دستور کار"
        moved = (f"سررسید از {to_jalali_date_str(old_due) or '—'} به {to_jalali_date_str(new_due) or '—'}"
                 if plan is None else f"PM بعدی در ساعت‌شمار از {old_h} به {new_h}")
        note = (f"[تمدید دوره {to_jalali_date_str(tehran_now())}] به‌خاطر {what} "
                f"(انجام در {to_jalali_date_str(base)}): {moved}. علت: {reason}"
                + (f" — {user_name}" if user_name else ""))
        p.notes = (p.notes.rstrip() + "\n" + note) if (p.notes or "").strip() else note
        if extensions_available(session_factory):
            s.add(PMExtension(schedule_id=p.id, work_order_id=wo.id if wo is not None else None,
                              base_date=base, old_next_due=old_due, new_next_due=new_due,
                              old_due_hours=old_h or None, new_due_hours=new_h or None,
                              reason=reason, created_by=str(user_name or "")[:100] or None,
                              created_at=tehran_now()))
        s.commit()
        result = {"old_due": old_due, "new_due": new_due, "old_hours": old_h, "new_hours": new_h,
                  "note": note, "hours": plan is not None}
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
    try:
        from utils.logger import log_action
        log_action("EXTEND", "pm_schedule", int(schedule_id), note[:400])
    except Exception:
        pass
    return result
