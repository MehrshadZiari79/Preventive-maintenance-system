"""
Database reads for the Qt pages.  Plain functions, safe to call from a
worker thread (each opens and closes its own session).  Uses the existing
repositories where they already compute the same numbers as the Tk pages.
"""

from __future__ import annotations

import datetime as dt

import jdatetime
from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from database.db import SessionLocal
from database.models import Department, Equipment, PMSchedule
from database.work_order import WorkOrder, WorkOrderStatus, WorkOrderType
from utils.date_helpers import tehran_now, to_jalali_date_str, to_jalali_datetime_str

STATUS_FA = {
    "PENDING_APPROVAL": "در انتظار تأیید", "PENDING": "در انتظار", "IN_PROGRESS": "در حال انجام",
    "FINISH_REQUESTED": "درخواست اتمام", "COMPLETED": "تکمیل شده", "APPROVED": "تأیید شده",
    "REJECTED": "رد شده",
}
TYPE_FA = {"CORRECTIVE": "CM", "PREVENTIVE": "PM", "EMERGENCY": "EM", "PM": "PM", "INSPECTION": "بازرسی"}
PRIORITY_FA = {"LOW": "کم", "MEDIUM": "متوسط", "HIGH": "بالا", "URGENT": "فوری"}
OPEN_STATUSES = (WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.PENDING,
                 WorkOrderStatus.IN_PROGRESS, WorkOrderStatus.FINISH_REQUESTED)
MONTHS_FA = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
             "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]

_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def fa(value) -> str:
    return str(value).translate(_FA)


def _name(value):
    return getattr(value, "name", None) or str(value or "")


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------

def dashboard():
    from database.pm_repository import PMRepository
    from database.report_repository import ReportRepository
    from database.spare_parts_repository import SparePartsRepository

    try:
        kpi = ReportRepository(SessionLocal).get_kpi_summary() or {}
    except Exception:
        # the report uses SQL Server functions; the local demo database
        # (SQLite) gets the same numbers computed here
        kpi = _simple_kpi()
    overdue_pm = int(PMRepository(SessionLocal).get_overdue_count() or 0)
    try:
        low_stock = len(SparePartsRepository(SessionLocal).get_low_stock() or [])
    except Exception:
        low_stock = 0
    try:                       # spare parts used in the last 30 days (database/wo_parts.py)
        from database.wo_parts import recent_summary
        parts_recent = recent_summary(30)
    except Exception:
        parts_recent = {"work_orders": 0, "lines": 0, "top": []}

    session = SessionLocal()
    try:
        # work orders per Jalali month, last 12 months, PM vs CM/EM
        today = jdatetime.date.fromgregorian(date=tehran_now().date())
        months = []
        y, m = today.year, today.month
        for _ in range(12):
            months.append((y, m))
            m -= 1
            if m == 0:
                y, m = y - 1, 12
        months.reverse()
        start = jdatetime.date(months[0][0], months[0][1], 1).togregorian()
        rows = (session.query(WorkOrder.created_at, WorkOrder.type)
                .filter(WorkOrder.created_at >= dt.datetime.combine(start, dt.time()))
                .all())
        index = {key: i for i, key in enumerate(months)}
        pm = [0] * 12
        cm = [0] * 12
        for created, wo_type in rows:
            if created is None:
                continue
            j = jdatetime.date.fromgregorian(date=created.date())
            i = index.get((j.year, j.month))
            if i is None:
                continue
            if _name(wo_type) in ("PM", "PREVENTIVE", "INSPECTION"):
                pm[i] += 1
            else:
                cm[i] += 1
        month_labels = [MONTHS_FA[mm - 1] for _, mm in months]

        status_counts = dict(
            (_name(st), n) for st, n in
            session.query(WorkOrder.status, func.count(WorkOrder.id)).group_by(WorkOrder.status))

        recent = (session.query(WorkOrder).options(joinedload(WorkOrder.equipment))
                  .filter(WorkOrder.status.in_(OPEN_STATUSES))
                  .order_by(WorkOrder.created_at.desc()).limit(7).all())
        recent_rows = [{
            "id": w.id, "title": w.title or "", "equipment": getattr(w.equipment, "name", "") or "",
            "status": _name(w.status), "date": to_jalali_date_str(w.created_at),
        } for w in recent]

        upcoming = (session.query(PMSchedule).options(joinedload(PMSchedule.equipment))
                    .filter(PMSchedule.is_active == True)   # noqa: E712
                    .order_by(PMSchedule.next_due.asc()).limit(7).all())
        now = tehran_now()
        pm_rows = [{
            "title": p.title or "", "equipment": getattr(p.equipment, "name", "") or "",
            "date": to_jalali_date_str(p.next_due),
            "days": (p.next_due.date() - now.date()).days if p.next_due else None,
        } for p in upcoming]
    finally:
        session.close()

    extra = _dashboard_sections()
    extra["low_stock_items"] = extra.pop("low_stock")
    return {
        "kpi": kpi, "overdue_pm": overdue_pm, "low_stock": low_stock, "parts_recent": parts_recent,
        "months": month_labels, "pm": pm, "cm": cm,
        "status_counts": status_counts, "recent": recent_rows, "upcoming": pm_rows,
        **extra,
    }


def _dashboard_sections():
    """DashboardView._refresh_worker: activity distribution, risky equipment
    and the four «آخرین رویدادها» lists of the current dashboard."""
    from database.inspection_repository import InspectionRepository
    from database.pm_repository import PMRepository
    from database.report_repository import ReportRepository
    from database.spare_parts_repository import SparePartsRepository
    from database.work_order_repository import WorkOrderRepository
    out = {"pm_cm": {}, "risk": [], "recent_wos": [], "low_stock": [], "upcoming_pms": [], "recent_ins": [],
           "hour_pms": None, "meter_stale": 0}
    report = ReportRepository(SessionLocal)
    try:
        out["pm_cm"] = report.get_pm_cm_ratio() or {}
    except Exception:
        pass
    try:
        out["risk"] = list(report.get_equipment_risk_score() or [])[:6]
    except Exception:
        pass
    try:
        for wo in (WorkOrderRepository(SessionLocal).get_all(status_filter=None, type_filter=None, limit=6) or [])[:6]:
            out["recent_wos"].append({"id": wo.id, "equipment": eq_label(getattr(wo, "equipment", None)),
                                      "title": wo.title, "status": _name(wo.status)})
    except Exception:
        pass
    try:
        for part in (SparePartsRepository(SessionLocal).get_low_stock() or [])[:6]:
            out["low_stock"].append({"name": part.name, "current": part.current_stock or 0,
                                     "minimum": part.min_stock or 0})
    except Exception:
        pass
    try:
        out["upcoming_pms"] = list(PMRepository(SessionLocal).get_upcoming_pms_dict(days=7) or [])[:6]
    except Exception:
        pass
    try:
        # PMs by running hours nearest their target (database/pm_meter.py); None = feature not set up
        from database import pm_meter
        if pm_meter.available():
            rows = pm_meter.overview(only_with_plans=True)
            plans = []
            for r in rows:
                for p in r["plans"]:
                    plans.append({"title": p["title"],
                                  "equipment": f"{r['name']} ({r['code']})" if r.get("code") else r["name"],
                                  "remaining": p["remaining_hours"],
                                  "interval": p["interval_hours"], "max_days": p.get("max_days"),
                                  "reached": p["reached"], "reason": p.get("reason"),
                                  "time_due_day": p.get("time_due_day"), "stale": r["stale"]})
            plans.sort(key=lambda p: (not p["reached"], p["remaining"]))
            out["hour_pms"] = plans[:6]
            out["meter_stale"] = sum(1 for r in rows if r["stale"])
    except Exception:
        pass
    try:
        for ins in (InspectionRepository(SessionLocal).get_all_inspections(limit=6) or [])[:6]:
            out["recent_ins"].append({"equipment": eq_label(getattr(ins, "equipment", None)),
                                      "template": getattr(getattr(ins, "template", None), "name", None),
                                      "result": getattr(ins, "overall_result", None),
                                      "status": str(_name(getattr(ins, "status", None)) or "").lower()})
    except Exception:
        pass
    return out


def _simple_kpi():
    session = SessionLocal()
    try:
        counts = dict((_name(st), n) for st, n in session.query(
            WorkOrder.status, func.count(WorkOrder.id)).group_by(WorkOrder.status))
        total = sum(counts.values())
        done = counts.get("APPROVED", 0) + counts.get("COMPLETED", 0)
        emergency = session.query(func.count(WorkOrder.id)).filter(
            WorkOrder.type == WorkOrderType.EMERGENCY).scalar() or 0
        equipment = session.query(func.count(Equipment.id)).scalar() or 0
        pm_types = [WorkOrderType.PM, WorkOrderType.PREVENTIVE]
        pm_all = session.query(func.count(WorkOrder.id)).filter(
            WorkOrder.type.in_(pm_types), WorkOrder.status != WorkOrderStatus.REJECTED).scalar() or 0
        pm_done = session.query(func.count(WorkOrder.id)).filter(
            WorkOrder.type.in_(pm_types),
            WorkOrder.status.in_([WorkOrderStatus.APPROVED, WorkOrderStatus.COMPLETED])).scalar() or 0
    finally:
        session.close()
    return {
        "total_work_orders": total, "completed_work_orders": done,
        "pending_work_orders": counts.get("PENDING", 0) + counts.get("PENDING_APPROVAL", 0),
        "in_progress_work_orders": counts.get("IN_PROGRESS", 0) + counts.get("FINISH_REQUESTED", 0),
        "open_work_orders": sum(counts.get(k, 0) for k in
                                ("PENDING_APPROVAL", "PENDING", "IN_PROGRESS", "FINISH_REQUESTED")),
        "emergency_work_orders": emergency, "total_equipment": equipment,
        "pm_compliance_rate": round(pm_done * 100.0 / pm_all, 1) if pm_all else 0,
    }


# ---------------------------------------------------------------------------
# work orders (paged)
# ---------------------------------------------------------------------------

def departments():
    session = SessionLocal()
    try:
        return [(d.id, d.name) for d in session.query(Department).order_by(Department.name)]
    finally:
        session.close()


def _wo_filter(query, filters):
    status = filters.get("status")
    if status:
        query = query.filter(WorkOrder.status == WorkOrderStatus[status])
    wo_type = filters.get("type")
    if wo_type:
        names = ("PM", "PREVENTIVE") if wo_type == "PM" else (wo_type,)
        query = query.filter(WorkOrder.type.in_([WorkOrderType[n] for n in names]))
    dep = filters.get("department_id")
    if dep:
        query = query.filter(WorkOrder.department_id == dep)
    text = (filters.get("text") or "").strip()
    if text:
        like = f"%{text}%"
        conds = [WorkOrder.title.like(like), WorkOrder.description.like(like),
                 WorkOrder.emergency_reported_by.like(like), Equipment.name.like(like),
                 Equipment.code.like(like)]
        digits = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
        if digits.isdigit():
            conds.append(WorkOrder.id == int(digits))
        query = query.outerjoin(Equipment, WorkOrder.equipment_id == Equipment.id).filter(or_(*conds))
    return query


def work_orders_count(filters) -> int:
    session = SessionLocal()
    try:
        return _wo_filter(session.query(func.count(WorkOrder.id)), filters).scalar() or 0
    finally:
        session.close()


def work_orders_page(filters, offset, limit):
    """One page of rows for the table (newest first)."""
    session = SessionLocal()
    try:
        query = _wo_filter(session.query(WorkOrder), filters).options(
            joinedload(WorkOrder.equipment), joinedload(WorkOrder.department))
        # SQL Server 2000 has no OFFSET: read TOP (offset + limit), cut in Python
        rows = query.order_by(WorkOrder.id.desc()).limit(offset + limit).all()[offset:]
        return [{
            "id": w.id,
            "title": w.title or "",
            "type": TYPE_FA.get(_name(w.type), _name(w.type)),
            "equipment": getattr(w.equipment, "name", "") or "",
            "priority": PRIORITY_FA.get(_name(w.priority), _name(w.priority)),
            "status": _name(w.status),
            "reported_by": w.emergency_reported_by or "—",
            "department": getattr(w.department, "name", "") or "—",
            "date": to_jalali_date_str(w.created_at),
        } for w in rows]
    finally:
        session.close()


def _parts_text(w):
    """The parts of a work order (database/wo_parts.describe)."""
    try:
        from database import wo_parts
        return wo_parts.describe(w.parts_used, wo_parts.parts_for(w.id))
    except Exception:
        return w.parts_used or ""


def eq_label(equipment):
    """«name (code)» of an Equipment object, None without one."""
    if equipment is None:
        return None
    name = str(getattr(equipment, "name", "") or "").strip()
    code = str(getattr(equipment, "code", "") or "").strip()
    return f"{name} ({code})" if name and code else (name or code or None)


def work_order_detail(wo_id):
    """Fields of the details window - WorkOrderView._show_work_order_detail
    (the same rows, in the same order, with the same texts)."""
    session = SessionLocal()
    try:
        w = (session.query(WorkOrder).options(
            joinedload(WorkOrder.equipment), joinedload(WorkOrder.department),
            joinedload(WorkOrder.operator), joinedload(WorkOrder.completers)).filter(WorkOrder.id == wo_id).first())
        if w is None:
            return None

        def when(value):
            return to_jalali_datetime_str(value) if value else "—"

        people = list(w.completers or [])
        parts = []
        for person in people:
            code = str(getattr(person, "personnel_code", "") or "").strip()
            name = str(getattr(person, "full_name", "") or "").strip()
            parts.append(f"{code} - {name}" if code and name else (name or code or "—"))
        fields = {
            "شناسه": w.id,
            "عنوان": w.title or "—",
            "نام درخواست‌دهنده": w.emergency_reported_by or "—",
            "تجهیز": getattr(w.equipment, "name", None) or "—",
            "کد تجهیز": getattr(w.equipment, "code", None) or "—",
            "محل تجهیز": getattr(w.equipment, "location", None) or "—",
            "برنامه PM": f"#{w.schedule_id}" if w.schedule_id else "—",
            "نوع": TYPE_FA.get(_name(w.type), _name(w.type)),
            "اولویت": PRIORITY_FA.get(_name(w.priority), _name(w.priority)),
            "وضعیت": STATUS_FA.get(_name(w.status), _name(w.status)),
            "تاریخ برنامه": to_jalali_date_str(w.scheduled_date) if w.scheduled_date else "—",
            "شروع": when(w.start_time),
            "پایان": when(w.end_time),
            "دپارتمان مسئول": getattr(w.department, "name", None) or "—",
            "پرسنل انجام‌دهنده": "، ".join(parts) if parts else "—",
            "اپراتور": getattr(w.operator, "full_name", None) or "—",
            "ددلاین": when(w.deadline),
            "اعلام خرابی": when(w.failure_report_time),
            "دستور کار اصلی": w.root_parent_id or "—",
            "هزینه دستی (ریال)": f"{w.manual_cost:,.0f}" if w.manual_cost else "0",
            "توضیح هزینه": w.cost_description or "—",
            "یادداشت اپراتور": w.operator_notes or "—",
        }
        info = None
        tables = False
        try:
            from database import work_order_finish as finish
            tables = finish.available()
            if tables:
                info = finish.finish_map([w.id], session=session).get(w.id)
        except Exception:
            info = None
        if info is not None or tables:
            info = info or {}
            fields["شرح مشکل / کار"] = w.description or "—"
            fields["شرح اقدامات (تکنسین)"] = info.get("notes") or "—"
            if info.get("cause"):
                fields["علت خرابی"] = finish.cause_label(info["cause"])
            if info.get("repair_minutes") is not None:
                m = int(info["repair_minutes"])
                fields["مدت واقعی تعمیر"] = f"{m // 60}:{m % 60:02d}"
            labor = info.get("labor") or {}
            if labor:
                names = {getattr(p, "id", None): getattr(p, "full_name", "") for p in people}
                text = "، ".join(f"{names.get(pid, '#' + str(pid))}: {h:g} ساعت" for pid, h in labor.items())
                fields["ساعت کار"] = f"{text}  (جمع {sum(labor.values()):g} ساعت)"
        else:
            fields["توضیحات تکنسین"] = w.description or "—"
        fields["قطعات مصرفی"] = _parts_text(w) or "—"
        fields["تأخیر (دقیقه)"] = str(w.delay_minutes) if w.delay_minutes else "—"
        fields["علت تأخیر"] = w.delay_reason or "—"
        return fields
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Ctrl+K search
# ---------------------------------------------------------------------------

def search(text, limit=8):
    from qt_app.rtl import latin_digits, search_variants
    variants = search_variants(text)
    if not variants:
        return []

    def like(*columns):
        return or_(*[c.like(f"%{v}%") for c in columns for v in variants])

    digits = latin_digits(text).strip().lstrip("#")
    session = SessionLocal()
    try:
        results = []
        cond = like(WorkOrder.title)
        if digits.isdigit() and len(digits) < 10:
            cond = or_(cond, WorkOrder.id == int(digits))
        for wo_id, title, status in (session.query(WorkOrder.id, WorkOrder.title, WorkOrder.status)
                                     .filter(cond).order_by(WorkOrder.id.desc()).limit(limit)):
            results.append(("work_order", wo_id, f"دستور کار {wo_id}: {title}",
                            STATUS_FA.get(_name(status), "")))
        for eq_id, code, name, location in (
                session.query(Equipment.id, Equipment.code, Equipment.name, Equipment.location)
                .filter(like(Equipment.name, Equipment.code)).limit(limit)):
            results.append(("equipment", eq_id, f"{name} ({code})", location or ""))
        for pm_id, title, due in (
                session.query(PMSchedule.id, PMSchedule.title, PMSchedule.next_due)
                .filter(like(PMSchedule.title)).limit(limit)):
            results.append(("pm", pm_id, title, "سررسید " + to_jalali_date_str(due)))
        return results
    finally:
        session.close()


def equipment_detail(eq_id):
    session = SessionLocal()
    try:
        e = session.query(Equipment).get(eq_id)
        if e is None:
            return None
        open_wos = session.query(func.count(WorkOrder.id)).filter(
            WorkOrder.equipment_id == eq_id, WorkOrder.status.in_(OPEN_STATUSES)).scalar()
        total = session.query(func.count(WorkOrder.id)).filter(WorkOrder.equipment_id == eq_id).scalar()
        return {"کد": e.code, "نام": e.name, "دسته": e.category or "", "محل": e.location or "",
                "دستور کار باز": fa(open_wos or 0), "کل دستور کارها": fa(total or 0)}
    finally:
        session.close()
