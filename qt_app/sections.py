"""
The list pages: columns, filters and database reads of every section.

Read only.  Values are shown the way the current program shows them
(same date format, same Persian labels), so reading is the same.

SQL Server 2000 note: no OFFSET / ROW_NUMBER there, so a page is read with
TOP (offset + limit) and cut here (see _page).  Pages are 200 rows.
"""

from __future__ import annotations

import datetime as dt
from contextlib import contextmanager

from sqlalchemy import func, or_
from sqlalchemy.orm import joinedload

from database.db import SessionLocal
from database.models import (ActivityLog, Department, Equipment, Inspection, InspectionTemplate,
                             Personnel, PMSchedule, ProductionLog, RepairRequestCompletion,
                             RepairRequestDocument, SparePart, User, work_order_completers)
from database.work_order import WorkOrder, WorkOrderPriority, WorkOrderStatus, WorkOrderType
from qt_app import rtl
from qt_app.data import PRIORITY_FA, STATUS_FA, TYPE_FA
from qt_app.listing import Action, Check, Choice, Col, Dates, Search, Section
from utils.date_helpers import (jalali_weekday_name, tehran_now, to_jalali_date_str,
                                to_jalali_datetime_str)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _wo():
    from qt_app import wo_actions
    return wo_actions


def _m():
    from qt_app import actions_more
    return actions_more


def _ins():
    from qt_app import inspections
    return inspections


def _mh():
    from qt_app import machine_hours
    return machine_hours


def _adm():
    from qt_app import admin
    return admin


def _perm():
    from qt_app import perm
    return perm


@contextmanager
def _session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _name(value):
    return getattr(value, "name", None) or getattr(value, "value", None) or str(value or "")


def _like(columns, text):
    variants = rtl.search_variants(text)
    return or_(*[c.like(f"%{v}%") for c in columns for v in variants])


def _number(text):
    digits = rtl.latin_digits(text).strip().lstrip("#")
    return int(digits) if digits.isdigit() and len(digits) < 10 else None


def _between(query, column, span):
    if span:
        start, end = span
        if start:
            query = query.filter(column >= start)
        if end:
            query = query.filter(column < end)
    return query


def _same_column(a, b):
    if a is b:
        return True
    try:
        return bool(a.expression.compare(b.expression))
    except Exception:
        return False


def _order(query, filters, mapping, default_key, tiebreak):
    key, desc = filters.get("_sort") or (default_key, True)
    column = mapping.get(key) or mapping[default_key]
    order = [column.desc() if desc else column.asc()]
    # SQL Server rejects the same column twice in ORDER BY (error 169)
    if not _same_column(column, tiebreak):
        order.append(tiebreak.desc() if desc else tiebreak.asc())
    return query.order_by(*order)


def _page(query, offset, limit):
    return query.limit(offset + limit).all()[offset:]


def _dt(value):
    return to_jalali_datetime_str(value) if value else "—"


def _d(value):
    return to_jalali_date_str(value) if value else "—"


def _money(value):
    try:
        return f"{float(value or 0):,.0f}"
    except (TypeError, ValueError):
        return "—"


def _hours(value):
    try:
        value = float(value or 0)
    except (TypeError, ValueError):
        return "—"
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _departments():
    with _session() as s:
        return [(d.name, d.id) for d in s.query(Department).order_by(Department.name)]


def _distinct(column):
    def load():
        with _session() as s:
            values = [v for (v,) in s.query(column).distinct() if v and str(v).strip()]
        return [(str(v), v) for v in sorted(set(values), key=str)]
    return load


def _equipment_choices():
    with _session() as s:
        return [(f"{name} ({code})", eq_id) for eq_id, code, name in
                s.query(Equipment.id, Equipment.code, Equipment.name).order_by(Equipment.name)]


# ===========================================================================
# work orders
# ===========================================================================

TONE_STATUS = {k: k for k in STATUS_FA}
TONE_PRIORITY = {"LOW": "gray", "MEDIUM": "blue", "HIGH": "orange", "URGENT": "red"}
OPEN = [WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.PENDING, WorkOrderStatus.IN_PROGRESS]


def _wo_query(session, filters, base):
    q = base
    joined = False
    if filters.get("status"):
        q = q.filter(WorkOrder.status == WorkOrderStatus[filters["status"]])
    if filters.get("type"):
        names = ("PM", "PREVENTIVE") if filters["type"] == "PM" else (filters["type"],)
        q = q.filter(WorkOrder.type.in_([WorkOrderType[n] for n in names]))
    if filters.get("priority"):
        q = q.filter(WorkOrder.priority == WorkOrderPriority[filters["priority"]])
    if filters.get("source") == "pm":
        q = q.filter(WorkOrder.schedule_id != None)     # noqa: E711
    elif filters.get("source") == "manual":
        q = q.filter(WorkOrder.schedule_id == None)     # noqa: E711
    if filters.get("department_id"):
        q = q.filter(WorkOrder.department_id == filters["department_id"])
    if filters.get("category") or filters.get("location") or filters.get("text"):
        q = q.outerjoin(Equipment, WorkOrder.equipment_id == Equipment.id)
        joined = True
    if filters.get("category"):
        q = q.filter(Equipment.category == filters["category"])
    if filters.get("location"):
        q = q.filter(Equipment.location == filters["location"])
    q = _between(q, WorkOrder.created_at, filters.get("created"))
    if filters.get("overdue"):
        q = q.filter(WorkOrder.status.in_(OPEN), WorkOrder.deadline != None,   # noqa: E711
                     WorkOrder.deadline < tehran_now())
    text = filters.get("text")
    if text:
        q = q.filter(_wo_text_condition(text))
    return q, joined


# the texts the current program searched in (WorkOrderView._load)
_WO_TYPE_TEXT = {"CORRECTIVE": "CM", "PREVENTIVE": "PM", "EMERGENCY": "EM", "PM": "PM", "INSPECTION": "بازرسی"}
_WO_STATUS_TEXT = {"PENDING_APPROVAL": "در انتظار تأیید", "PENDING": "در انتظار", "IN_PROGRESS": "در حال انجام",
                   "FINISH_REQUESTED": "درخواست اتمام", "APPROVED": "تایید شده", "REJECTED": "رد شده"}
_WO_PRIORITY_TEXT = {"LOW": "کم", "MEDIUM": "متوسط", "HIGH": "بالا", "URGENT": "فوری"}


def _wo_text_condition(text):
    """Search box of the work orders: number, title, equipment (name, code,
    category), department, operator, requester, type / status / priority
    (English or Persian), description, notes, cost and delay texts, parent
    number and the personnel who did the work (name or personnel number)."""
    from sqlalchemy import select
    from database.models import Personnel, User, work_order_completers
    variants = [v.lower() for v in rtl.search_variants(text)]
    conds = [_like([WorkOrder.title, WorkOrder.description, WorkOrder.emergency_reported_by,
                    WorkOrder.operator_notes, WorkOrder.cost_description, WorkOrder.delay_reason,
                    Equipment.name, Equipment.code, Equipment.category], text)]
    conds.append(WorkOrder.department_id.in_(select(Department.id).where(_like([Department.name], text))))
    conds.append(WorkOrder.operator_id.in_(select(User.id).where(_like([User.full_name], text))))
    conds.append(WorkOrder.id.in_(
        select(work_order_completers.c.work_order_id)
        .where(work_order_completers.c.personnel_id.in_(
            select(Personnel.id).where(_like([Personnel.full_name, Personnel.personnel_code], text))))))

    def enum_hits(enum, texts, raw):
        hits = []
        for member in enum:
            words = [member.name.lower(), str(member.value).lower(), texts.get(member.name, "").lower()]
            if any(v and v in w for v in variants for w in words if w):
                hits.append(member)
        return hits

    statuses = enum_hits(WorkOrderStatus, _WO_STATUS_TEXT, True)
    if statuses:
        conds.append(WorkOrder.status.in_(statuses))
    types = enum_hits(WorkOrderType, _WO_TYPE_TEXT, True)
    if types:
        conds.append(WorkOrder.type.in_(types))
    priorities = enum_hits(WorkOrderPriority, _WO_PRIORITY_TEXT, True)
    if priorities:
        conds.append(WorkOrder.priority.in_(priorities))
    number = _number(text)
    if number is not None:
        conds += [WorkOrder.id == number, WorkOrder.root_parent_id == number, WorkOrder.delay_minutes == number]
    return or_(*conds)


def _wo_total_cost(wo, cache):
    """WorkOrderView._calculate_total_cost: parts at their price, 50 per hour of
    work (start to end), plus the manual cost."""
    import json
    total = 0.0
    if wo.parts_used:
        try:
            from database.spare_parts_repository import SparePartsRepository
            for item in json.loads(wo.parts_used):
                part_id = item.get("part_id")
                if part_id not in cache:
                    part = SparePartsRepository(SessionLocal).get_by_id(part_id)
                    cache[part_id] = float(part.unit_price or 0) if part else None
                price = cache[part_id]
                if price is not None:
                    total += price * float(item.get("quantity", 0) or 0)
        except Exception:
            pass
    if wo.start_time and wo.end_time:
        total += ((wo.end_time - wo.start_time).total_seconds() / 3600) * 50
    total += float(wo.manual_cost or 0)
    return total


WO_SORT = {"id": WorkOrder.id, "title": WorkOrder.title, "type": WorkOrder.type,
           "priority": WorkOrder.priority, "status": WorkOrder.status,
           "failure": WorkOrder.failure_report_time, "created": WorkOrder.created_at,
           "start": WorkOrder.start_time, "end": WorkOrder.end_time, "deadline": WorkOrder.deadline,
           "parent": WorkOrder.root_parent_id, "code": Equipment.code, "equipment": Equipment.name}


def wo_count(filters):
    with _session() as s:
        q, _ = _wo_query(s, filters, s.query(func.count(WorkOrder.id)))
        return q.scalar() or 0


def wo_page(filters, offset, limit):
    with _session() as s:
        q, joined = _wo_query(s, filters, s.query(WorkOrder))
        if not joined and (filters.get("_sort") or ("id",))[0] in ("code", "equipment"):
            q = q.outerjoin(Equipment, WorkOrder.equipment_id == Equipment.id)
        q = q.options(joinedload(WorkOrder.equipment), joinedload(WorkOrder.department),
                      joinedload(WorkOrder.completers))
        q = _order(q, filters, WO_SORT, "id", WorkOrder.id)
        now = tehran_now()
        rows = []
        price_cache = {}
        for w in _page(q, offset, limit):
            status = _name(w.status)
            parts = []
            for person in w.completers or []:
                code = str(getattr(person, "personnel_code", "") or "").strip()
                name = str(getattr(person, "full_name", "") or "").strip()
                parts.append(f"{code} - {name}" if code and name else (name or code or "—"))
            people = "، ".join(parts)
            late = status in ("PENDING_APPROVAL", "PENDING", "IN_PROGRESS") and w.deadline and w.deadline < now
            rows.append({
                "id": w.id, "title": w.title or "",
                "type": TYPE_FA.get(_name(w.type), _name(w.type)),
                "equipment": getattr(w.equipment, "name", "") or "",
                "code": getattr(w.equipment, "code", "") or "",
                "priority": PRIORITY_FA.get(_name(w.priority), _name(w.priority)),
                "status": STATUS_FA.get(status, status), "_status": status, "_dept": w.department_id,
                "failure": _dt(w.failure_report_time),
                "created": _dt(w.created_at),
                "department": getattr(w.department, "name", "") or "",
                "personnel": people,
                "requester": w.emergency_reported_by or "",
                "start": _dt(w.start_time), "end": _dt(w.end_time),
                "deadline": _dt(w.deadline),
                "cost": f"{_wo_total_cost(w, price_cache):,.0f}",
                "parent": w.root_parent_id or "",
                "_tone": {"status": status, "priority": TONE_PRIORITY.get(_name(w.priority)),
                          "deadline": "red" if late else None},
            })
        return rows


def wo_detail(row):
    from qt_app.data import work_order_detail
    fields = work_order_detail(row["id"])
    return (f"دستور کار {row['id']}", fields) if fields else None


WORK_ORDERS = Section(
    key="work_orders", title="دستور کارها", icon="📝",
    subtitle="همه دستور کارها؛ با فیلترها محدود کنید و برای جزئیات دوبار کلیک کنید",
    columns=[
        Col("id", "شناسه", 70), Col("title", "عنوان", 330, "right", stretch=True),
        Col("type", "نوع", 60), Col("code", "کد تجهیز", 90), Col("equipment", "تجهیز", 170, "right"),
        Col("priority", "اولویت", 80, badge=True), Col("status", "وضعیت", 120, badge=True),
        Col("failure", "اعلام خرابی", 125), Col("department", "دپارتمان مسئول", 120, sort=False),
        Col("personnel", "پرسنل انجام‌دهنده", 170, "right", sort=False),
        Col("requester", "درخواست‌دهنده", 120, sort=False),
        Col("start", "شروع", 125), Col("end", "اتمام", 125), Col("deadline", "ددلاین", 125, badge=True),
        Col("cost", "هزینه", 110, sort=False), Col("parent", "والد", 60),
    ],
    filters=[
        Search("شماره، عنوان، شرح، تجهیز، دپارتمان، پرسنل، درخواست‌دهنده، یادداشت…"),
        Choice("status", "وضعیت", [(v, k) for k, v in STATUS_FA.items()]),
        Choice("type", "نوع", [("PM (پیشگیرانه)", "PM"), ("CM", "CORRECTIVE"), ("EM (اضطراری)", "EMERGENCY"),
                               ("بازرسی", "INSPECTION")]),
        Choice("source", "منبع", [("از برنامه PM (خودکار)", "pm"), ("دستی", "manual")]),
        Choice("priority", "اولویت", [(v, k) for k, v in PRIORITY_FA.items()]),
        Choice("department_id", "دپارتمان مسئول", loader=_departments),
        Choice("category", "دسته تجهیز", loader=_distinct(Equipment.category)),
        Choice("location", "محل تجهیز", loader=_distinct(Equipment.location)),
        Dates("created", "تاریخ ثبت"),
        Check("overdue", "فقط کارهای معوق (مهلت گذشته)"),
    ],
    count=wo_count, page=wo_page, detail=wo_detail, default_sort=("id", True),
    actions=[
        Action("add", "➕ دستور کار", lambda p, r: _wo().add(p, r), need="none", primary=True,
               allowed=lambda: _wo().can_create(), shortcut="Ctrl+N"),
        Action("emergency", "🚨 اضطراری", lambda p, r: _wo().emergency(p, r), need="none", danger=True,
               allowed=lambda: _wo().can_create()),
        Action("start", "▶️ شروع کار", lambda p, r: _wo().start(p, r), need="many",
               allowed=lambda: _wo().can_create(), when=lambda r: r["_status"] == "PENDING"),
        Action("finish", "📤 ارسال گزارش اتمام", lambda p, r: _wo().finish(p, r),
               allowed=lambda: _wo().can_create(), when=lambda r: r["_status"] == "IN_PROGRESS"),
        Action("approve_creation", "👍 تأیید ایجاد", lambda p, r: _wo().approve_creation(p, r), need="many",
               allowed=lambda: _wo().can_approve_creation(), when=lambda r: r["_status"] == "PENDING_APPROVAL"),
        Action("approve", "✅ تأیید نهایی", lambda p, r: _wo().approve(p, r), need="many",
               allowed=lambda: _wo().can_approve(), when=lambda r: r["_status"] == "FINISH_REQUESTED"),
        Action("reject", "❌ رد اتمام", lambda p, r: _wo().reject(p, r),
               allowed=lambda: _wo().can_approve(), when=lambda r: r["_status"] == "FINISH_REQUESTED"),
        Action("edit", "✏️ ویرایش", lambda p, r: _wo().edit(p, r), allowed=lambda: _wo().can_edit(),
               shortcut="F2"),
        Action("parts", "🔩 قطعات مصرفی", lambda p, r: _parts().parts_action(p, r),
               allowed=lambda: _parts().parts_ready()),
        Action("change_status", "🔁 تغییر وضعیت", lambda p, r: _wo().change_status(p, r),
               allowed=lambda: _wo().can_edit(), toolbar=False),
        Action("delete", "🗑️ حذف", lambda p, r: _wo().delete(p, r), need="many", danger=True,
               allowed=lambda: _wo().can_delete(), toolbar=False, shortcut="Delete"),
        # «🔄 تولید PM» (manual) removed: due PM work orders are made automatically
    ],
    exports={"excel": lambda rows, path: _wo().export_excel(rows, path),
             "pdf": lambda rows, path: _wo().export_pdf(rows, path)},
    export_name="WorkOrders",
    on_refresh=lambda: _wo().auto_generate_pm(),
)


# ===========================================================================
# equipment
# ===========================================================================

EQ_STATUS = {"operational": ("عملیاتی", "green"), "maintenance": ("در تعمیر", "orange"),
             "breakdown": ("خراب", "red"), "inactive": ("غیرفعال", "gray")}
EQ_CRIT = {"low": ("کم", "gray"), "medium": ("متوسط", "blue"), "high": ("زیاد", "orange"),
           "critical": ("بحرانی", "red")}


def _eq_query(s, filters, base):
    q = base
    if filters.get("category"):
        q = q.filter(Equipment.category == filters["category"])
    if filters.get("location"):
        q = q.filter(Equipment.location == filters["location"])
    if filters.get("status"):
        q = q.filter(Equipment.status == filters["status"])
    if filters.get("criticality"):
        q = q.filter(Equipment.criticality_level == filters["criticality"])
    if filters.get("text"):
        q = q.filter(_like([Equipment.code, Equipment.name, Equipment.category, Equipment.location,
                            Equipment.manufacturer, Equipment.model, Equipment.serial_number],
                           filters["text"]))
    if filters.get("has_open"):
        open_ids = s.query(WorkOrder.equipment_id).filter(WorkOrder.status.in_(OPEN))
        q = q.filter(Equipment.id.in_(open_ids))
    return q


EQ_SORT = {"code": Equipment.code, "name": Equipment.name, "category": Equipment.category,
           "location": Equipment.location, "status": Equipment.status,
           "criticality": Equipment.criticality_level, "updated": Equipment.updated_at}


def eq_count(filters):
    with _session() as s:
        return _eq_query(s, filters, s.query(func.count(Equipment.id))).scalar() or 0


def eq_page(filters, offset, limit):
    with _session() as s:
        q = _order(_eq_query(s, filters, s.query(Equipment)), filters, EQ_SORT, "code", Equipment.id)
        items = _page(q, offset, limit)
        ids = [e.id for e in items]
        counts = {}
        if ids:
            counts = dict(s.query(WorkOrder.equipment_id, func.count(WorkOrder.id))
                          .filter(WorkOrder.equipment_id.in_(ids), WorkOrder.status.in_(OPEN))
                          .group_by(WorkOrder.equipment_id))
        rows = []
        for e in items:
            status = str(_name(e.status)).lower()
            crit = str(_name(e.criticality_level)).lower()
            open_n = counts.get(e.id, 0)
            rows.append({
                "id": e.id, "code": e.code or "", "name": e.name or "", "category": e.category or "",
                "location": e.location or "",
                "status": EQ_STATUS.get(status, (status, None))[0],
                "criticality": EQ_CRIT.get(crit, (crit, None))[0],
                "open": open_n or "—", "updated": _dt(e.updated_at), "_status": status,
                "_tone": {"status": EQ_STATUS.get(status, ("", "gray"))[1],
                          "criticality": EQ_CRIT.get(crit, ("", None))[1],
                          "open": "orange" if open_n else None},
            })
        return rows


def _parts():
    from qt_app import parts_usage
    return parts_usage


def _eq_file(page, rows, tab):
    """«پرونده تجهیز» (qt_app/equipment_file.py); the list reloads only when files changed."""
    from qt_app.equipment_file import open_equipment_file
    return open_equipment_file(page, rows[0]["id"], tab=tab)


def eq_detail(row):
    with _session() as s:
        e = s.get(Equipment, row["id"])
        if e is None:
            return None
        total = s.query(func.count(WorkOrder.id)).filter(WorkOrder.equipment_id == e.id).scalar() or 0
        last = (s.query(WorkOrder.created_at).filter(WorkOrder.equipment_id == e.id)
                .order_by(WorkOrder.created_at.desc()).first())
        open_n = (s.query(func.count(WorkOrder.id))
                  .filter(WorkOrder.equipment_id == e.id, WorkOrder.status.in_(OPEN)).scalar() or 0)
        status = str(_name(e.status)).lower()
        crit = str(_name(e.criticality_level)).lower()
        fields = {
            "کد": e.code, "نام": e.name, "دسته": e.category, "محل": e.location,
            "وضعیت": EQ_STATUS.get(status, (status,))[0], "اهمیت": EQ_CRIT.get(crit, (crit,))[0],
            "سازنده": e.manufacturer, "مدل": e.model, "شماره سریال": e.serial_number,
            "تاریخ نصب": _d(e.installation_date),
            **_eq_sizes(s, e),
            "دستور کار باز": open_n, "کل دستور کارها": total,
            "آخرین دستور کار": _dt(last[0]) if last else "—",
            "برنامه PM": s.query(func.count(PMSchedule.id)).filter(PMSchedule.equipment_id == e.id).scalar() or 0,
            "عکس و پیوست": _eq_files_text(e.id),
            "مشخصات فنی": e.specifications, "یادداشت": e.notes,
            "پرونده کامل": "دوبار کلیک روی ردیف یا «📂 پرونده تجهیز»",
        }
        return f"{e.name} ({e.code})", fields


def _eq_sizes(s, e):
    """Dimensions and weight that have a value."""
    from database.equipment_files import number_text, weight_of
    out = {}
    for label, value, unit in (("طول", e.length, "متر"), ("عرض", e.width, "متر"), ("ارتفاع", e.height, "متر"),
                               ("قطر", e.diameter, "متر"), ("حجم", e.volume, "متر³")):
        if value not in (None, ""):
            out[label] = f"{number_text(value)} {unit}"
    weight = weight_of(s, e)
    if weight:
        out["وزن"] = weight
    return out


def _eq_files_text(equipment_id):
    from database.equipment_files import attachment_counts, files_available
    if not files_available():
        return "—"
    photos, files = attachment_counts([equipment_id]).get(equipment_id, (0, 0))
    return f"{photos} عکس، {files} فایل" if photos or files else "ندارد"


EQUIPMENT = Section(
    key="equipment", title="تجهیزات", icon="⚙️",
    subtitle="فهرست دستگاه‌ها با وضعیت و تعداد دستور کار باز",
    columns=[
        Col("code", "کد", 100), Col("name", "نام تجهیز", 220, "right", stretch=True),
        Col("category", "دسته", 130), Col("location", "موقعیت", 140),
        Col("status", "وضعیت", 110, badge=True), Col("criticality", "اهمیت", 90, badge=True),
        Col("open", "دستور کار باز", 100, badge=True, sort=False),
        Col("updated", "آخرین بروزرسانی", 140),
    ],
    filters=[
        Search("کد، نام، دسته، موقعیت، سازنده، مدل یا سریال…"),
        Choice("category", "دسته", loader=_distinct(Equipment.category)),
        Choice("location", "موقعیت", loader=_distinct(Equipment.location)),
        Choice("status", "وضعیت", [(v[0], k) for k, v in EQ_STATUS.items()]),
        Choice("criticality", "اهمیت", [(v[0], k) for k, v in EQ_CRIT.items()]),
        Check("has_open", "فقط دارای دستور کار باز"),
    ],
    count=eq_count, page=eq_page, detail=eq_detail, default_sort=("code", False),
    open_action="file",
    actions=[
        Action("add", "➕ تجهیز جدید", lambda p, r: _m().eq_add(p, r), need="none", primary=True,
               allowed=lambda: _m().eq_can_edit(), shortcut="Ctrl+N"),
        Action("file", "📂 پرونده تجهیز", lambda p, r: _eq_file(p, r, 0), shortcut="Ctrl+I"),
        Action("attachments", "📎 عکس و پیوست", lambda p, r: _eq_file(p, r, 1)),
        Action("edit", "✏️ ویرایش", lambda p, r: _m().eq_edit(p, r), allowed=lambda: _m().eq_can_edit(),
               shortcut="F2"),
        Action("status", "🔄 تغییر وضعیت", lambda p, r: _m().eq_status(p, r), allowed=lambda: _m().eq_can_edit()),
        Action("delete", "🗑️ حذف", lambda p, r: _m().eq_delete(p, r), need="many", danger=True,
               allowed=lambda: _m().eq_can_delete(), shortcut="Delete"),
        Action("categories", "🗂️ دسته‌بندی‌ها", lambda p, r: _m().eq_categories(p, r), need="none",
               allowed=lambda: _m().eq_can_lists()),
        Action("locations", "📍 موقعیت‌ها", lambda p, r: _m().eq_locations(p, r), need="none",
               allowed=lambda: _m().eq_can_lists()),
    ],
    exports={"excel": lambda rows, path: _m().eq_excel(rows, path)},
    export_name="Equipment",
)


# ===========================================================================
# PM schedules
# ===========================================================================

FREQ_FA = {"daily": "روزانه", "weekly": "هفتگی", "monthly": "ماهانه", "quarterly": "سه‌ماهه",
           "biannual": "شش‌ماهه", "annual": "سالانه", "yearly": "سالانه", "custom": "سفارشی",
           "hours": "بر اساس ساعت کار"}


UNFINISHED = OPEN + [WorkOrderStatus.FINISH_REQUESTED]


def _pm_wo_ids(statuses, late=False):
    """SELECT schedule_id of the PM work orders in these statuses (a subquery)."""
    from sqlalchemy import select
    cond = [WorkOrder.schedule_id != None, WorkOrder.status.in_(list(statuses))]   # noqa: E711
    if late:
        cond += [WorkOrder.deadline != None, WorkOrder.deadline < tehran_now()]     # noqa: E711
    return select(WorkOrder.schedule_id).where(*cond)


def _pm_current(s, ids):
    """{schedule_id: (work order id, status name, deadline)} - the newest
    unfinished work order (open or finish requested) of each PM."""
    out = {}
    ids = [i for i in ids if i is not None]
    if not ids:
        return out
    rows = (s.query(WorkOrder.id, WorkOrder.schedule_id, WorkOrder.status, WorkOrder.deadline)
            .filter(WorkOrder.schedule_id.in_(ids), WorkOrder.status.in_(UNFINISHED))
            .order_by(WorkOrder.id).all())
    for wo_id, sid, status, deadline in rows:
        out[sid] = (wo_id, _name(status), deadline)
    return out


def _pm_current_wo(s, p):
    cur = _pm_current(s, [p.id]).get(p.id)
    if not cur:
        return {"دستور کار جاری": "ندارد"}
    wo_id, status, deadline = cur
    text = f"#{wo_id} · {STATUS_FA.get(status, status)}"
    if deadline is not None:
        text += f" · مهلت {_dt(deadline)}"
    return {"دستور کار جاری": text}


def _pm_query(s, filters, base):
    q = base.outerjoin(Equipment, PMSchedule.equipment_id == Equipment.id)
    now = tehran_now()
    status = filters.get("status")
    if status == "active":
        q = q.filter(PMSchedule.is_active == True)      # noqa: E712
    elif status == "inactive":
        q = q.filter(PMSchedule.is_active == False)     # noqa: E712
    elif status == "overdue":
        q = q.filter(PMSchedule.is_active == True, PMSchedule.next_due < now)   # noqa: E712
        from database import pm_meter
        early = pm_meter.not_overdue_ids()       # hour PMs only in their early 10 %
        if early:
            q = q.filter(~PMSchedule.id.in_(list(early)))
    elif status == "week":
        q = q.filter(PMSchedule.is_active == True, PMSchedule.next_due >= now,  # noqa: E712
                     PMSchedule.next_due < now + dt.timedelta(days=7))
    elif status == "late":
        # the same rule as «فقط کارهای معوق» of the work orders: its open work order is past its deadline
        q = q.filter(PMSchedule.id.in_(_pm_wo_ids(OPEN, late=True)))
    current = filters.get("current_wo")
    if current == "open":
        q = q.filter(PMSchedule.id.in_(_pm_wo_ids(OPEN)))
    elif current == "finish":
        q = q.filter(PMSchedule.id.in_(_pm_wo_ids([WorkOrderStatus.FINISH_REQUESTED])))
    elif current == "none":
        q = q.filter(~PMSchedule.id.in_(_pm_wo_ids(OPEN + [WorkOrderStatus.FINISH_REQUESTED])))
    if filters.get("category"):
        q = q.filter(Equipment.category == filters["category"])
    if filters.get("location"):
        q = q.filter(Equipment.location == filters["location"])
    if filters.get("department_id"):
        q = q.filter(PMSchedule.department_id == filters["department_id"])
    if filters.get("frequency"):
        q = q.filter(PMSchedule.frequency == filters["frequency"])
    if filters.get("history") == "done":
        q = q.filter(PMSchedule.last_done != None)      # noqa: E711
    elif filters.get("history") == "never":
        q = q.filter(PMSchedule.last_done == None)      # noqa: E711
    q = _between(q, PMSchedule.next_due, filters.get("due"))
    q = _between(q, PMSchedule.last_done, filters.get("done"))
    text = filters.get("text")
    if text:
        conds = [_like([PMSchedule.title, PMSchedule.notes, Equipment.name, Equipment.code], text)]
        number = _number(text)
        if number is not None:
            conds.append(PMSchedule.id == number)
        q = q.filter(or_(*conds))
    return q


PM_SORT = {"id": PMSchedule.id, "title": PMSchedule.title, "frequency": PMSchedule.frequency,
           "last": PMSchedule.last_done, "due": PMSchedule.next_due, "left": PMSchedule.next_due,
           "equipment": Equipment.name, "code": Equipment.code}


def _hour_plans(ids):
    """{schedule_id: plan status} of the hour-based PMs (database/pm_meter.py)."""
    try:
        from database import pm_meter
        return pm_meter.plans_info(ids)
    except Exception:
        return {}


def _hours_left(st, today):
    """«باقی‌مانده» of an hour-based PM: hours left (and days for «or every N days»)."""
    from database.pm_meter import hours_text
    remaining = st["remaining_hours"]
    if remaining <= 0:
        text_, tone = f"{hours_text(-remaining)} ساعت گذشته", "red"
    else:
        text_ = f"{hours_text(remaining)} ساعت"
        tone = "orange" if st["reached"] else "green"
    if st.get("reason") == "days" and st.get("time_due_day") is not None:
        tdays = (st["time_due_day"].date() - today).days
        text_ += f" · {tdays} روز" if tdays >= 0 else f" · {-tdays} روز گذشته"
        if tdays < 0:
            tone = "red"
        elif st["reached"]:
            tone = "orange"
    # (the estimated date itself is in «سررسید بعدی»)
    if not st.get("has_data"):
        text_ = "عدد ساعت‌شمار ثبت نشده"
        tone = "gray"
    return text_, tone


def pm_count(filters):
    with _session() as s:
        return _pm_query(s, filters, s.query(func.count(PMSchedule.id))).scalar() or 0


def pm_page(filters, offset, limit):
    with _session() as s:
        q = _pm_query(s, filters, s.query(PMSchedule)).options(
            joinedload(PMSchedule.equipment), joinedload(PMSchedule.department))
        items = _page(_order(q, filters, PM_SORT, "due", PMSchedule.id), offset, limit)
        hours = _hour_plans([p.id for p in items])
        current = _pm_current(s, [p.id for p in items])
        now = tehran_now()
        today = now.date()
        rows = []
        for p in items:
            freq = str(p.frequency or "").lower()
            st = hours.get(p.id) if freq == "hours" else None
            if freq == "hours":
                from database.pm_meter import frequency_label, hours_text
                if st:          # short for the list: «هر 2,000 ساعت یا 90 روز»
                    freq_text = f"هر {hours_text(st['interval_hours'])} ساعت" + (
                        f" یا {st['max_days']} روز" if st.get("max_days") else "")
                else:
                    freq_text = frequency_label(None)
            else:
                freq_text = FREQ_FA.get(freq, freq)
                if freq == "custom" and p.interval_days:
                    freq_text = f"هر {p.interval_days} روز"
            days = (p.next_due.date() - today).days if p.next_due else None
            if not p.is_active:
                left, tone = "غیرفعال", "gray"
            elif st:
                left, tone = _hours_left(st, today)
            elif days is None:
                left, tone = "—", None
            elif days < 0:
                left, tone = f"{-days} روز گذشته", "red"
            elif days == 0:
                left, tone = "امروز", "orange"
            else:
                left, tone = f"{days} روز مانده", "orange" if days <= 7 else "green"
            cur = current.get(p.id)
            cur_text, cur_tone = "—", None
            if cur:
                wo_id, wo_status, wo_deadline = cur
                cur_text = f"#{wo_id} · {STATUS_FA.get(wo_status, wo_status)}"
                late = wo_status != "FINISH_REQUESTED" and wo_deadline is not None and wo_deadline < now
                cur_tone = "red" if late else ("blue" if wo_status == "FINISH_REQUESTED" else "orange")
                if p.is_active and wo_status == "FINISH_REQUESTED":
                    # the work is done and waits for the final approval
                    left, tone = "انجام شد · منتظر تأیید", "blue"
                elif p.is_active and tone == "red" and not late and wo_deadline is not None:
                    left, tone = left + " · در مهلت دستورکار", "orange"
            rows.append({
                "id": p.id, "title": p.title or "",
                "equipment": getattr(p.equipment, "name", "") or "",
                "code": getattr(p.equipment, "code", "") or "",
                "department": getattr(p.department, "name", "") or "",
                "frequency": freq_text, "last": _d(p.last_done),
                # hours PM: next_due is the day its work order is made (10 % early);
                # the column shows the estimated day of the PM itself
                "due": _d(st.get("due_day") if st and st.get("due_day") else p.next_due), "left": left,
                "current": cur_text,
                "_tone": {"left": tone, "current": cur_tone, "_row": None if p.is_active else "muted"},
                "_active": bool(p.is_active),
            })
        return rows


def _hours_detail(p):
    """Hour-meter lines of the PM details (empty for PMs by date)."""
    if str(p.frequency or "").lower() != "hours":
        return {}
    st = _hour_plans([p.id]).get(p.id)
    if not st:
        return {}
    from database.pm_meter import hours_text
    out = {
        "عدد فعلی ساعت‌شمار": hours_text(st["meter_hours"]),
        "آخرین عدد ثبت‌شده": (f"{hours_text(st['last_reading_counter'])} در {_d(st['last_reading_day'])}"
                              if st.get("last_reading_day") is not None else "—"),
        "PM بعدی در ساعت‌شمار": hours_text(st["next_due_hours"]),
        "ساخت دستورکار از": f"{hours_text(st['trigger_counter'])} ({st['lead_percent']}٪ پایانی)",
        "کارکرد روزانه (میانگین)": f"{st['rate']:g} ساعت" if st["rate"] else "هنوز معلوم نیست",
    }
    if st.get("max_days"):
        out["سررسید زمانی (هر کدام زودتر)"] = _d(st.get("time_due_day"))
    if st.get("last_done_hours") is not None:
        out["آخرین انجام در ساعت‌شمار"] = hours_text(st["last_done_hours"])
    return out


def _pm_extensions(schedule_id):
    """«تمدید دوره» lines of the PM details (database/pm_extension.py)."""
    try:
        from database.equipment_files import extensions
        items = extensions([schedule_id]).get(schedule_id) or []
    except Exception:
        return {}
    if not items:
        return {}
    lines = []
    for e in items[:10]:
        moved = (f"{e['old_due_hours']} ← {e['new_due_hours']} ساعت" if e["new_due_hours"]
                 else f"{_d(e['old_next_due'])} ← {_d(e['new_next_due'])}")
        wo = f"دستور کار #{e['work_order_id']}" if e["work_order_id"] else "بدون دستور کار"
        lines.append(f"• {_d(e['created_at'])}: {wo} (انجام {_d(e['base_date'])}) · {moved} · {e['reason']}"
                     + (f" — {e['created_by']}" if e["created_by"] else ""))
    return {f"تمدیدهای دوره ({len(items)})": "\n".join(lines)}


def pm_detail(row):
    with _session() as s:
        p = (s.query(PMSchedule).options(joinedload(PMSchedule.equipment), joinedload(PMSchedule.department))
             .filter(PMSchedule.id == row["id"]).first())
        if p is None:
            return None
        done = (s.query(func.count(WorkOrder.id)).filter(WorkOrder.schedule_id == p.id).scalar() or 0)
        fields = {
            "شناسه": p.id, "عنوان": p.title,
            "تجهیز": getattr(p.equipment, "name", "") or "—",
            "کد تجهیز": getattr(p.equipment, "code", "") or "—",
            "محل تجهیز": getattr(p.equipment, "location", "") or "—",
            "دپارتمان مسئول": getattr(p.department, "name", "") or "—",
            "دوره": row["frequency"], "آخرین انجام": row["last"], "سررسید بعدی": row["due"],
            "وضعیت": row["left"], "مدت مجاز انجام (روز)": p.estimated_duration,
            **_hours_detail(p),
            "دستور کارهای ساخته‌شده": done,
            **_pm_current_wo(s, p),
            **_pm_extensions(p.id),
            "چک‌لیست": p.checklist, "قطعات لازم": p.parts_required, "یادداشت": p.notes,
        }
        return f"برنامه PM {p.id}", fields


PM_SCHEDULE = Section(
    key="pm_schedule", title="برنامه PM", icon="📅",
    subtitle="برنامه‌های نگهداری پیشگیرانه؛ ستون «باقی‌مانده» رنگی است (قرمز = گذشته)",
    columns=[
        Col("id", "شناسه", 60), Col("title", "عنوان برنامه", 230, "right", stretch=True),
        Col("code", "کد تجهیز", 90), Col("equipment", "تجهیز", 180, "right"),
        Col("department", "دپارتمان مسئول", 120, sort=False),
        Col("frequency", "دوره", 130), Col("last", "آخرین انجام", 100), Col("due", "سررسید بعدی", 100),
        Col("left", "باقی‌مانده", 165, badge=True),
        Col("current", "دستور کار جاری", 150, badge=True, sort=False),
    ],
    filters=[
        Search("شماره، عنوان برنامه، تجهیز یا کد تجهیز…"),
        Choice("status", "وضعیت", [("فعال", "active"), ("غیرفعال", "inactive"), ("معوق (سررسید گذشته)", "overdue"),
                                   ("مهلت دستورکار گذشته", "late"), ("سررسید ۷ روز آینده", "week")]),
        Choice("current_wo", "دستور کار جاری", [("دارد (باز)", "open"), ("انجام شده، منتظر تأیید", "finish"),
                                                 ("ندارد", "none")]),
        Choice("category", "دسته تجهیز", loader=_distinct(Equipment.category)),
        Choice("location", "محل تجهیز", loader=_distinct(Equipment.location)),
        Choice("department_id", "دپارتمان مسئول", loader=_departments),
        Choice("frequency", "دوره", [(v, k) for k, v in FREQ_FA.items() if k != "yearly"]),
        Choice("history", "سابقه انجام", [("انجام شده", "done"), ("هرگز انجام نشده", "never")]),
        Dates("due", "سررسید"),
        Dates("done", "آخرین انجام"),
    ],
    count=pm_count, page=pm_page, detail=pm_detail, default_sort=("due", False),
    actions=[
        Action("add", "➕ برنامه PM", lambda p, r: _m().pm_add(p, r), need="none", primary=True,
               allowed=lambda: _m().pm_can_write(), shortcut="Ctrl+N"),
        Action("edit", "✏️ ویرایش", lambda p, r: _m().pm_edit(p, r), allowed=lambda: _m().pm_can_write(),
               shortcut="F2"),
        Action("toggle", "⏯️ فعال / غیرفعال", lambda p, r: _m().pm_toggle(p, r), need="many",
               allowed=lambda: _m().pm_can_write()),
        Action("work_order", "📋 مشاهده دستورکار", lambda p, r: _m().pm_open_work_order(p, r),
               allowed=lambda: _m().pm_can_write()),
        Action("extend", "⏭️ تمدید دوره", lambda p, r: _m().pm_extend(p, r),
               allowed=lambda: _m().pm_can_write(), when=lambda r: r.get("_active", True)),
        Action("delete", "🗑️ حذف", lambda p, r: _m().pm_delete(p, r), need="many", danger=True,
               allowed=lambda: _m().pm_can_delete(), shortcut="Delete"),
    ],
    exports={"excel": lambda rows, path: _m().pm_excel(rows, path),
             "pdf": lambda rows, path: _m().pm_pdf(rows, path)},
    export_name="PM",
)


# ===========================================================================
# repair requests
# ===========================================================================

def _rr_query(s, filters, base):
    q = base.outerjoin(RepairRequestCompletion,
                       RepairRequestCompletion.repair_request_id == RepairRequestDocument.id)
    if filters.get("department_id"):
        q = q.filter(RepairRequestDocument.department_id == filters["department_id"])
    if filters.get("unit"):
        q = q.filter(RepairRequestDocument.requesting_unit == filters["unit"])
    if filters.get("state") == "open":
        q = q.filter(RepairRequestCompletion.id == None)     # noqa: E711
    elif filters.get("state") == "done":
        q = q.filter(RepairRequestCompletion.id != None)     # noqa: E711
    q = _between(q, RepairRequestDocument.breakdown_datetime, filters.get("breakdown"))
    text = filters.get("text")
    if text:
        conds = [_like([RepairRequestDocument.equipment_name, RepairRequestDocument.requesting_unit,
                        RepairRequestDocument.requester_name, RepairRequestDocument.operator_name,
                        RepairRequestDocument.request_description], text)]
        from sqlalchemy import select       # the code of the machine (the request keeps its name)
        conds.append(RepairRequestDocument.equipment_name.in_(
            select(Equipment.name).where(_like([Equipment.code], text))))
        number = _number(text)
        if number is not None:
            conds.append(RepairRequestDocument.id == number)
        q = q.filter(or_(*conds))
    return q


def machine_codes(s, texts):
    """{machine text of a repair request: equipment code}. A request keeps its
    machine as text: a name, a code or «code - name» (as the form fills it)."""
    texts = {(t or "").strip() for t in texts if (t or "").strip()}
    if not texts:
        return {}
    out = {}
    for code, name in s.query(Equipment.code, Equipment.name):
        code, name = (code or "").strip(), (name or "").strip()
        if not code:
            continue
        for key in (code, name, f"{code} - {name}", f"{name} - {code}", f"{name} ({code})"):
            if key in texts:
                out.setdefault(key, code)
    return out


RR_SORT = {"id": RepairRequestDocument.id, "unit": RepairRequestDocument.requesting_unit,
           "equipment": RepairRequestDocument.equipment_name,
           "breakdown": RepairRequestDocument.breakdown_datetime,
           "requester": RepairRequestDocument.requester_name,
           "completion": RepairRequestCompletion.completion_datetime}


def rr_count(filters):
    with _session() as s:
        return _rr_query(s, filters, s.query(func.count(RepairRequestDocument.id))).scalar() or 0


def rr_page(filters, offset, limit):
    with _session() as s:
        q = _rr_query(s, filters, s.query(RepairRequestDocument)).options(
            joinedload(RepairRequestDocument.department),
            joinedload(RepairRequestDocument.completion).joinedload(RepairRequestCompletion.personnel))
        rows = []
        items = _page(_order(q, filters, RR_SORT, "id", RepairRequestDocument.id), offset, limit)
        codes = machine_codes(s, [r.equipment_name for r in items])
        for r in items:
            c = r.completion
            rows.append({
                "id": r.id, "department": getattr(r.department, "name", "") or "",
                "unit": r.requesting_unit or "", "equipment": r.equipment_name or "",
                "code": codes.get((r.equipment_name or "").strip(), ""),
                "breakdown": _dt(r.breakdown_datetime), "requester": r.requester_name or "",
                "status": "انجام شده" if c else "در انتظار انجام", "_done": bool(c),
                "personnel": "، ".join(p.full_name for p in (c.personnel if c else []) if p.full_name),
                "completion": _dt(c.completion_datetime) if c else "—",
                "_tone": {"status": "green" if c else "orange"},
            })
        return rows


def rr_detail(row):
    with _session() as s:
        r = s.get(RepairRequestDocument, row["id"])
        if r is None:
            return None
        c = r.completion
        fields = {
            "شناسه": r.id, "دپارتمان": row["department"], "واحد متقاضی": r.requesting_unit,
            "دستگاه / وسیله": r.equipment_name,
            "کد تجهیز": machine_codes(s, [r.equipment_name]).get((r.equipment_name or "").strip()) or "—",
            "اعلام خرابی": row["breakdown"],
            "اپراتور": r.operator_name, "درخواست‌دهنده": r.requester_name, "وضعیت": row["status"],
            "شرح درخواست": r.request_description,
        }
        if c:
            fields.update({
                "اتمام": row["completion"], "پرسنل انجام‌دهنده": row["personnel"],
                "هزینه": _money(c.manual_cost), "تأخیر (دقیقه)": c.delay_minutes,
                "شرح اقدامات": c.finish_notes, "شرح تأخیر": c.delay_reason,
            })
        return f"درخواست تعمیرات {r.id}", fields


REPAIR_REQUESTS = Section(
    key="repair_request", title="درخواست تعمیرات", icon="🛠️",
    subtitle="درخواست‌های تعمیر واحدها؛ در انتظار انجام یا انجام شده",
    columns=[
        Col("id", "شناسه", 60), Col("department", "دپارتمان", 110, sort=False),
        Col("unit", "واحد متقاضی", 130), Col("code", "کد تجهیز", 90, sort=False),
        Col("equipment", "دستگاه / وسیله", 200, "right", stretch=True),
        Col("breakdown", "اعلام خرابی", 125), Col("requester", "درخواست‌دهنده", 130),
        Col("status", "وضعیت", 120, badge=True, sort=False),
        Col("personnel", "پرسنل انجام‌دهنده", 170, "right", sort=False), Col("completion", "اتمام", 125),
    ],
    filters=[
        Search("شماره، دستگاه، کد تجهیز، واحد متقاضی، درخواست‌دهنده یا شرح…"),
        Choice("state", "وضعیت", [("در انتظار انجام", "open"), ("انجام شده", "done")]),
        Choice("department_id", "دپارتمان", loader=_departments),
        Choice("unit", "واحد متقاضی", loader=_distinct(RepairRequestDocument.requesting_unit)),
        Dates("breakdown", "تاریخ اعلام خرابی"),
    ],
    count=rr_count, page=rr_page, detail=rr_detail, default_sort=("id", True),
    actions=[
        Action("new", "➕ ثبت درخواست", lambda p, r: _m().rr_new(p, r), need="none", primary=True,
               allowed=lambda: _m().rr_can_write(), shortcut="Ctrl+N"),
        Action("finish", "✅ ثبت اتمام کار", lambda p, r: _m().rr_finish(p, r),
               allowed=lambda: _m().rr_can_write(), when=lambda r: not r["_done"]),
        Action("edit", "✏️ ویرایش کامل", lambda p, r: _m().rr_edit(p, r),
               allowed=lambda: _m().rr_can_write(), shortcut="F2"),
        Action("delete", "🗑️ حذف", lambda p, r: _m().rr_delete(p, r), need="many", danger=True,
               allowed=lambda: _m().rr_can_delete(), shortcut="Delete"),
    ],
    exports={"excel": lambda rows, path: _m().rr_excel(rows, path),
             "pdf": lambda rows, path: _m().rr_pdf(rows, path)},
    export_name="RepairRequests",
)


# ===========================================================================
# inspections
# ===========================================================================

INS_STATUS = {"in_progress": ("در حال انجام", "blue"), "completed": ("تکمیل شده", "green"),
              "cancelled": ("لغو شده", "gray")}
INS_RESULT = {"pass": ("قبول", "green"), "fail": ("رد", "red"), "partial": ("جزئی", "orange"),
              "na": ("N/A", "gray")}


def _ins_query(s, filters, base):
    q = (base.outerjoin(InspectionTemplate, Inspection.template_id == InspectionTemplate.id)
         .outerjoin(Equipment, Inspection.equipment_id == Equipment.id))
    if filters.get("status"):
        q = q.filter(Inspection.status == filters["status"])
    if filters.get("result"):
        q = q.filter(Inspection.overall_result == filters["result"])
    if filters.get("category"):
        q = q.filter(Equipment.category == filters["category"])
    q = _between(q, Inspection.started_at, filters.get("started"))
    text = filters.get("text")
    if text:
        conds = [_like([InspectionTemplate.name, Equipment.name, Equipment.code, Inspection.notes], text)]
        number = _number(text)
        if number is not None:
            conds.append(Inspection.id == number)
        q = q.filter(or_(*conds))
    return q


INS_SORT = {"id": Inspection.id, "template": InspectionTemplate.name, "equipment": Equipment.name,
            "code": Equipment.code,
            "status": Inspection.status, "result": Inspection.overall_result,
            "started": Inspection.started_at, "completed": Inspection.completed_at}


def ins_count(filters):
    with _session() as s:
        return _ins_query(s, filters, s.query(func.count(Inspection.id))).scalar() or 0


def ins_page(filters, offset, limit):
    with _session() as s:
        q = _ins_query(s, filters, s.query(Inspection)).options(
            joinedload(Inspection.template), joinedload(Inspection.equipment), joinedload(Inspection.inspector))
        rows = []
        for i in _page(_order(q, filters, INS_SORT, "id", Inspection.id), offset, limit):
            status = str(_name(i.status)).lower()
            result = str(_name(i.overall_result)).lower() if i.overall_result else ""
            rows.append({
                "id": i.id, "template": getattr(i.template, "name", "") or "",
                "equipment": getattr(i.equipment, "name", "") or "",
                "code": getattr(i.equipment, "code", "") or "",
                "inspector": getattr(i.inspector, "full_name", "") or getattr(i.inspector, "username", "") or "",
                "status": INS_STATUS.get(status, (status, None))[0],
                "result": INS_RESULT.get(result, (result, None))[0] if result else "—",
                "started": _dt(i.started_at), "completed": _dt(i.completed_at), "_status": status,
                "_tone": {"status": INS_STATUS.get(status, ("", None))[1],
                          "result": INS_RESULT.get(result, ("", None))[1]},
            })
        return rows


def ins_detail(row):
    with _session() as s:
        i = s.get(Inspection, row["id"])
        if i is None:
            return None
        lines = []
        for r in sorted(i.results or [], key=lambda r: getattr(r.checkpoint, "order_number", 0) or 0):
            res = str(_name(r.result)).lower() if r.result else ""
            lines.append(f"• {getattr(r.checkpoint, 'title', '')}: {INS_RESULT.get(res, (res or '—',))[0]}"
                         + (f" - {r.comment}" if r.comment else ""))
        fields = {
            "شناسه": i.id, "قالب": row["template"], "تجهیز": row["equipment"], "کد تجهیز": row.get("code") or "—",
            "بازرس": row["inspector"],
            "وضعیت": row["status"], "نتیجه": row["result"], "شروع": row["started"], "پایان": row["completed"],
            "شرح نتایج": "\n".join(lines), "یادداشت": i.notes,
        }
        return f"بازرسی {i.id}", fields


INSPECTIONS = Section(
    key="inspection", title="بازرسی‌ها", icon="🔍",
    subtitle="بازرسی‌های انجام‌شده و در حال انجام",
    columns=[
        Col("id", "شناسه", 60), Col("template", "قالب", 200, "right", stretch=True),
        Col("code", "کد تجهیز", 90), Col("equipment", "تجهیز", 180, "right"),
        Col("inspector", "بازرس", 130, sort=False),
        Col("status", "وضعیت", 110, badge=True), Col("result", "نتیجه", 100, badge=True),
        Col("started", "شروع", 125), Col("completed", "پایان", 125),
    ],
    filters=[
        Search("شماره، قالب، تجهیز یا یادداشت…"),
        Choice("status", "وضعیت", [(v[0], k) for k, v in INS_STATUS.items()]),
        Choice("result", "نتیجه", [(v[0], k) for k, v in INS_RESULT.items()]),
        Choice("category", "دسته تجهیز", loader=_distinct(Equipment.category)),
        Dates("started", "تاریخ شروع"),
    ],
    count=ins_count, page=ins_page, detail=ins_detail, default_sort=("id", True),
    actions=[
        Action("start", "🔍 شروع بازرسی", lambda p, r: _ins().start(p, r), need="none", primary=True,
               allowed=lambda: _ins().can_write(), shortcut="Ctrl+N"),
        Action("resume", "▶️ ادامه بازرسی", lambda p, r: _ins().resume(p, r), allowed=lambda: _ins().can_write(),
               when=lambda r: r["_status"] == "in_progress"),
        Action("view", "🔍 مشاهده جزئیات", lambda p, r: (p.open_row(r[0]), False)[1]),
        Action("delete", "🗑️ حذف", lambda p, r: _ins().delete(p, r), need="many", danger=True,
               allowed=lambda: _ins().can_delete(), shortcut="Delete"),
    ],
    exports={"excel": lambda rows, path: _ins().export_excel(rows, path)},
    export_name="Inspections",
)


# ---------------------------------------------------------------------------
# inspection templates
# ---------------------------------------------------------------------------

TPL_FREQ = {"daily": "روزانه", "weekly": "هفتگی", "monthly": "ماهانه", "quarterly": "سه‌ماهه", "yearly": "سالانه"}


def _tpl_query(s, filters, base):
    from database.models import InspectionTemplate as T
    q = base.outerjoin(Equipment, T.equipment_id == Equipment.id)
    if filters.get("active") == "yes":
        q = q.filter(T.is_active == True)        # noqa: E712
    elif filters.get("active") == "no":
        q = q.filter(T.is_active == False)       # noqa: E712
    if filters.get("frequency"):
        q = q.filter(T.frequency == filters["frequency"])
    if filters.get("text"):
        q = q.filter(_like([T.name, T.description, Equipment.name, Equipment.code], filters["text"]))
    return q


def tpl_count(filters):
    with _session() as s:
        return _tpl_query(s, filters, s.query(func.count(InspectionTemplate.id))).scalar() or 0


def tpl_page(filters, offset, limit):
    from database.models import InspectionCheckpoint
    with _session() as s:
        sort = {"id": InspectionTemplate.id, "name": InspectionTemplate.name}
        q = _order(_tpl_query(s, filters, s.query(InspectionTemplate)), filters, sort, "name", InspectionTemplate.id)
        items = _page(q, offset, limit)
        ids = [t.id for t in items]
        counts = dict(s.query(InspectionCheckpoint.template_id, func.count(InspectionCheckpoint.id))
                      .filter(InspectionCheckpoint.template_id.in_(ids)).group_by(InspectionCheckpoint.template_id)) if ids else {}
        names, codes = {}, {}
        if items:
            for eq_id, eq_name, eq_code in s.query(Equipment.id, Equipment.name, Equipment.code).filter(
                    Equipment.id.in_([t.equipment_id for t in items if t.equipment_id])):
                names[eq_id], codes[eq_id] = eq_name, eq_code
        return [{
            "id": t.id, "name": t.name or "", "equipment": names.get(t.equipment_id, "عمومی"),
            "code": codes.get(t.equipment_id, "") or "",
            "frequency": TPL_FREQ.get(t.frequency, t.frequency or ""),
            "duration": t.estimated_duration_minutes or "—", "points": counts.get(t.id, 0),
            "active": "فعال" if t.is_active else "غیرفعال",
            "_tone": {"active": "green" if t.is_active else "gray"},
        } for t in items]


INSPECTION_TEMPLATES = Section(
    key="inspection_templates", title="قالب‌های بازرسی", icon="📋",
    subtitle="قالب و چک‌پوینت‌های هر بازرسی",
    columns=[
        Col("id", "شناسه", 60), Col("name", "نام قالب", 220, "right", stretch=True),
        Col("code", "کد تجهیز", 90, sort=False), Col("equipment", "تجهیز", 180, "right", sort=False),
        Col("frequency", "دوره", 100, sort=False),
        Col("duration", "مدت (دقیقه)", 100, sort=False), Col("points", "چک‌پوینت", 90, sort=False),
        Col("active", "وضعیت", 90, badge=True, sort=False),
    ],
    filters=[
        Search("نام قالب یا تجهیز…"),
        Choice("active", "وضعیت", [("فعال", "yes"), ("غیرفعال", "no")]),
        Choice("frequency", "دوره", [(v, k) for k, v in TPL_FREQ.items()]),
    ],
    count=tpl_count, page=tpl_page, default_sort=("name", False),
    actions=[
        Action("add", "➕ قالب جدید", lambda p, r: _ins().template_add(p, r), need="none", primary=True,
               allowed=lambda: _ins().can_write()),
        Action("edit", "✏️ ویرایش", lambda p, r: _ins().template_edit(p, r), allowed=lambda: _ins().can_write()),
        Action("toggle", "⏯️ فعال / غیرفعال", lambda p, r: _ins().template_toggle(p, r), need="many",
               allowed=lambda: _ins().can_write()),
        Action("delete", "🗑️ حذف", lambda p, r: _ins().template_delete(p, r), need="many", danger=True,
               allowed=lambda: _ins().can_delete()),
    ],
    open_action="edit",
)


# ===========================================================================
# spare parts
# ===========================================================================

def _sp_query(s, filters, base):
    q = base
    if filters.get("category"):
        q = q.filter(SparePart.category == filters["category"])
    if filters.get("location"):
        q = q.filter(SparePart.location == filters["location"])
    if filters.get("unit"):
        q = q.filter(SparePart.unit == filters["unit"])
    used = filters.get("used")
    if used in ("yes", "no"):
        try:
            from database.wo_parts import WorkOrderPart, available
            if available():
                from sqlalchemy import select
                sub = select(WorkOrderPart.part_id).where(WorkOrderPart.part_id != None)   # noqa: E711
                q = q.filter(SparePart.id.in_(sub) if used == "yes" else ~SparePart.id.in_(sub))
        except Exception:
            pass
    stock = filters.get("stock")
    if stock == "low":
        q = q.filter(SparePart.current_stock <= SparePart.min_stock)
    elif stock == "zero":
        q = q.filter(SparePart.current_stock <= 0)
    elif stock == "ok":
        q = q.filter(SparePart.current_stock > SparePart.min_stock)
    if filters.get("text"):
        q = q.filter(_like([SparePart.part_number, SparePart.name, SparePart.description,
                            SparePart.category, SparePart.supplier, SparePart.equipment_codes,
                            SparePart.location],
                           filters["text"]))
    return q


SP_SORT = {"id": SparePart.id, "part_number": SparePart.part_number, "name": SparePart.name,
           "category": SparePart.category, "stock": SparePart.current_stock,
           "min": SparePart.min_stock, "price": SparePart.unit_price, "location": SparePart.location}


def sp_count(filters):
    with _session() as s:
        return _sp_query(s, filters, s.query(func.count(SparePart.id))).scalar() or 0


def sp_page(filters, offset, limit):
    with _session() as s:
        rows = []
        items = _page(_order(_sp_query(s, filters, s.query(SparePart)), filters, SP_SORT, "name",
                             SparePart.id), offset, limit)
        try:
            from database.wo_parts import usage_counts
            uses = usage_counts([p.id for p in items])
        except Exception:
            uses = {}
        for p in items:
            n, last = uses.get(p.id, (0, None))
            rows.append({
                "id": p.id, "part_number": p.part_number or "", "name": p.name or "",
                "category": p.category or "", "unit": p.unit or "", "location": p.location or "",
                "uses": f"{n:,}" if n else "—", "last": _d(last) if last else "—",
                "_tone": {"uses": "blue" if n else None},
            })
        return rows


def sp_detail(row):
    with _session() as s:
        p = s.get(SparePart, row["id"])
        if p is None:
            return None
        fields = {
            "کد کالا": p.part_number, "شرح کالا": p.name, "واحد": p.unit, "دسته‌بندی": p.category,
            "محل استقرار": p.location, "تأمین‌کننده": p.supplier,
            "دستور کارهای مصرف‌کننده": row.get("uses") or "—", "آخرین مصرف": row.get("last") or "—",
            "تجهیزات مرتبط": p.equipment_codes, "توضیحات": p.description, "یادداشت": p.notes,
            "سوابق مصرف": "«📋 سوابق مصرف» در نوار ابزار",
        }
        return f"{p.name} ({p.part_number})", fields


SPARE_PARTS = Section(
    key="spare_parts", title="قطعات یدکی", icon="🔩",
    subtitle="فهرست اقلام انبار و مصرف آن‌ها در دستور کارها (موجودی انبار در این برنامه نگه داشته نمی‌شود)",
    columns=[
        Col("id", "شناسه", 60), Col("part_number", "کد کالا", 110),
        Col("name", "شرح کالا", 260, "right", stretch=True), Col("unit", "واحد", 70),
        Col("location", "محل استقرار", 120), Col("category", "دسته‌بندی", 110),
        Col("uses", "دستور کارهای مصرف", 120, badge=True, sort=False), Col("last", "آخرین مصرف", 100, sort=False),
    ],
    filters=[
        Search("کد کالا، شرح، دسته، محل استقرار یا تأمین‌کننده…"),
        Choice("used", "مصرف", [("مصرف‌شده در دستور کار", "yes"), ("هنوز مصرف نشده", "no")]),
        Choice("unit", "واحد", loader=_distinct(SparePart.unit)),
        Choice("category", "دسته‌بندی", loader=_distinct(SparePart.category)),
    ],
    count=sp_count, page=sp_page, detail=sp_detail, default_sort=("name", False),
    actions=[
        Action("add", "➕ قطعه جدید", lambda p, r: _m().sp_add(p, r), need="none", primary=True,
               allowed=lambda: _m().sp_can_manage(), shortcut="Ctrl+N"),
        Action("import", "📥 ورود فهرست اقلام", lambda p, r: _parts().import_action(p, r), need="none",
               allowed=lambda: _m().sp_can_manage()),
        Action("edit", "✏️ ویرایش", lambda p, r: _m().sp_edit(p, r), allowed=lambda: _m().sp_can_manage(),
               shortcut="F2"),
        Action("usage", "📋 سوابق مصرف", lambda p, r: _parts().usage_action(p, r)),
        # «ورود / خروج انبار» and the stock history are not shown: no stock is kept (v2.5.2.4)
        Action("delete", "🗑️ حذف", lambda p, r: _m().sp_delete(p, r), need="many", danger=True,
               allowed=lambda: _m().sp_can_delete(), shortcut="Delete"),
    ],
    exports={"excel": lambda rows, path: _m().sp_excel(rows, path)},
    export_name="SpareParts",
)


# ===========================================================================
# machine hours (daily totals from production_logs)
# ===========================================================================

def _mh_query(s, filters, base):
    q = base.join(Equipment, ProductionLog.equipment_id == Equipment.id)
    if filters.get("equipment_id"):
        q = q.filter(ProductionLog.equipment_id == filters["equipment_id"])
    if filters.get("category"):
        q = q.filter(Equipment.category == filters["category"])
    q = _between(q, ProductionLog.log_date, filters.get("day"))
    if filters.get("downtime"):
        q = q.filter(ProductionLog.downtime_hours > 0)
    if filters.get("text"):
        q = q.filter(_like([Equipment.name, Equipment.code], filters["text"]))
    return q


MH_SORT = {"date": ProductionLog.log_date, "equipment": Equipment.name,
           "planned": ProductionLog.planned_hours, "operating": ProductionLog.operating_hours,
           "downtime": ProductionLog.downtime_hours, "output": ProductionLog.output_units}


def mh_count(filters):
    with _session() as s:
        return _mh_query(s, filters, s.query(func.count(ProductionLog.id))).scalar() or 0


def mh_page(filters, offset, limit):
    with _session() as s:
        q = _mh_query(s, filters, s.query(ProductionLog, Equipment.name, Equipment.code))
        rows = []
        for log, name, code in _page(_order(q, filters, MH_SORT, "date", ProductionLog.id), offset, limit):
            planned = float(log.planned_hours or 0)
            operating = float(log.operating_hours or 0)
            avail = operating * 100.0 / planned if planned > 0 else None
            rows.append({
                "id": log.id, "date": _d(log.log_date),
                "weekday": jalali_weekday_name(log.log_date.date()) if log.log_date else "",
                "equipment": f"{name} ({code})", "planned": _hours(planned), "operating": _hours(operating),
                "downtime": _hours(log.downtime_hours), "output": log.output_units if log.output_units is not None else "—",
                "availability": f"{avail:.1f}%" if avail is not None else "—",
                "_planned": planned, "_operating": operating, "_downtime": float(log.downtime_hours or 0),
                "_output": float(log.output_units or 0), "_day": log.log_date, "_equipment": name,
                # MachineHoursView: >= 90 good, >= 75 warning, below: danger
                "_tone": {"availability": None if avail is None else
                          ("green" if avail >= 90 else "orange" if avail >= 75 else "red"),
                          "downtime": "red" if (log.downtime_hours or 0) > 0 else None},
            })
        return rows


def mh_detail(row):
    fields = {"تجهیز": row["equipment"], "تاریخ": f"{row['date']} ({row['weekday']})",
              "برنامه‌ریزی (ساعت)": row["planned"], "کارکرد (ساعت)": row["operating"],
              "توقف (ساعت)": row["downtime"], "دسترس‌پذیری": row["availability"], "تولید (واحد)": row["output"]}
    try:
        from database import machine_shift
        with _session() as s:
            log = s.get(ProductionLog, row["id"])
            day = log.log_date.replace(hour=0, minute=0, second=0, microsecond=0)
            shifts = (s.query(machine_shift.MachineShiftLog)
                      .filter(machine_shift.MachineShiftLog.equipment_id == log.equipment_id,
                              machine_shift.MachineShiftLog.log_date >= day,
                              machine_shift.MachineShiftLog.log_date < day + dt.timedelta(days=1)).all())
            lines = []
            for sh in shifts:
                lines.append(f"• شیفت {sh.shift_name}: توقف برنامه‌ریزی‌شده {sh.planned_stop_minutes or 0} دقیقه، "
                             f"توقف خرابی {sh.unplanned_stop_minutes or 0} دقیقه")
                for ev in getattr(sh, "events", []) or []:
                    label = machine_shift.CATEGORY_LABEL.get(getattr(ev, "category", ""), getattr(ev, "category", ""))
                    lines.append(f"    - {label}: {ev.duration_minutes or 0} دقیقه "
                                 f"({_dt(ev.start_time)} تا {_dt(ev.end_time)}) {ev.detail or ''}")
            if lines:
                fields["شرح شیفت‌ها"] = "\n".join(lines)
    except Exception:
        pass
    return f"ساعت کار {row['equipment']}", fields


MACHINE_HOURS = Section(
    key="machine_hours", title="ساعت کار ماشین", icon="⏱️",
    subtitle="جمع روزانه هر دستگاه: برنامه‌ریزی، کارکرد، توقف و دسترس‌پذیری",
    columns=[
        Col("date", "تاریخ", 100), Col("weekday", "روز", 80, sort=False),
        Col("equipment", "تجهیز", 220, "right", stretch=True),
        Col("planned", "برنامه‌ریزی (ساعت)", 130), Col("operating", "کارکرد (ساعت)", 120),
        Col("downtime", "توقف (ساعت)", 110, badge=True), Col("availability", "دسترس‌پذیری", 110, badge=True, sort=False),
        Col("output", "تولید (واحد)", 110),
    ],
    filters=[
        Search("نام یا کد تجهیز…"),
        Choice("equipment_id", "تجهیز", loader=_equipment_choices),
        Choice("category", "دسته تجهیز", loader=_distinct(Equipment.category)),
        Dates("day", "تاریخ", default="month"),
        Check("downtime", "فقط روزهای دارای توقف"),
    ],
    count=mh_count, page=mh_page, detail=mh_detail, default_sort=("date", True),
    actions=[
        Action("sheet", "📋 باز کردن برگه این روز", lambda p, r: _mh().open_in_sheet(p, r)),
        Action("edit", "✏️ ویرایش", lambda p, r: _mh().edit_log(p, r), allowed=lambda: _mh().can_write()),
        Action("delete", "🗑️ حذف", lambda p, r: _mh().delete_logs(p, r), need="many", danger=True,
               allowed=lambda: _mh().can_delete(), shortcut="Delete"),
    ],
)


# ===========================================================================
# personnel
# ===========================================================================

def _pe_query(s, filters, base):
    q = base
    if filters.get("department_id"):
        q = q.filter(Personnel.department_id == filters["department_id"])
    if filters.get("text"):
        q = q.filter(_like([Personnel.full_name, Personnel.personnel_code], filters["text"]))
    return q


PE_SORT = {"id": Personnel.id, "code": Personnel.personnel_code, "name": Personnel.full_name}


def pe_count(filters):
    with _session() as s:
        return _pe_query(s, filters, s.query(func.count(Personnel.id))).scalar() or 0


def pe_page(filters, offset, limit):
    with _session() as s:
        q = _pe_query(s, filters, s.query(Personnel)).options(joinedload(Personnel.department))
        items = _page(_order(q, filters, PE_SORT, "name", Personnel.id), offset, limit)
        ids = [p.id for p in items]
        done = {}
        if ids:
            done = dict(s.query(work_order_completers.c.personnel_id, func.count(work_order_completers.c.work_order_id))
                        .filter(work_order_completers.c.personnel_id.in_(ids))
                        .group_by(work_order_completers.c.personnel_id))
        return [{
            "id": p.id, "code": p.personnel_code or "", "name": p.full_name or "",
            "department": getattr(p.department, "name", "") or "", "done": done.get(p.id, 0),
        } for p in items]


def pe_detail(row):
    with _session() as s:
        last = (s.query(WorkOrder.id, WorkOrder.title, WorkOrder.end_time)
                .join(work_order_completers, work_order_completers.c.work_order_id == WorkOrder.id)
                .filter(work_order_completers.c.personnel_id == row["id"])
                .order_by(WorkOrder.id.desc()).limit(8).all())
    lines = [f"• {wid} - {title or ''}  ({_dt(end)})" for wid, title, end in last]
    return row["name"], {"شماره پرسنلی": row["code"], "نام": row["name"], "دپارتمان": row["department"],
                         "کارهای انجام‌شده": row["done"], "شرح آخرین کارها": "\n".join(lines)}


PERSONNEL = Section(
    key="personnel_management", title="پرسنل و دپارتمان‌ها", icon="👥",
    subtitle="پرسنل فنی و دپارتمان هر نفر",
    columns=[
        Col("id", "شناسه", 60), Col("code", "شماره پرسنلی", 120),
        Col("name", "نام و نام خانوادگی", 220, "right", stretch=True),
        Col("department", "دپارتمان", 150, sort=False), Col("done", "کارهای انجام‌شده", 120, sort=False),
    ],
    filters=[
        Search("نام یا شماره پرسنلی…"),
        Choice("department_id", "دپارتمان", loader=_departments),
    ],
    count=pe_count, page=pe_page, detail=pe_detail, default_sort=("name", False),
    actions=[
        Action("add", "➕ پرسنل جدید", lambda p, r: _adm().personnel_add(p, r), need="none", primary=True,
               allowed=lambda: _adm().pe_can_write(), shortcut="Ctrl+N"),
        Action("edit", "✏️ ویرایش", lambda p, r: _adm().personnel_edit(p, r), allowed=lambda: _adm().pe_can_write(),
               shortcut="F2"),
        Action("delete", "🗑️ حذف", lambda p, r: _adm().personnel_delete(p, r), need="many", danger=True,
               allowed=lambda: _adm().pe_can_delete(), shortcut="Delete"),
    ],
)


# ---------------------------------------------------------------------------
# departments
# ---------------------------------------------------------------------------

def dep_count(filters):
    with _session() as s:
        q = s.query(func.count(Department.id))
        if filters.get("text"):
            q = q.filter(_like([Department.name], filters["text"]))
        return q.scalar() or 0


def dep_page(filters, offset, limit):
    with _session() as s:
        q = s.query(Department)
        if filters.get("text"):
            q = q.filter(_like([Department.name], filters["text"]))
        items = _page(_order(q, filters, {"name": Department.name}, "name", Department.id), offset, limit)
        ids = [d.id for d in items]
        people = dict(s.query(Personnel.department_id, func.count(Personnel.id))
                      .filter(Personnel.department_id.in_(ids)).group_by(Personnel.department_id)) if ids else {}
        pms = dict(s.query(PMSchedule.department_id, func.count(PMSchedule.id))
                   .filter(PMSchedule.department_id.in_(ids)).group_by(PMSchedule.department_id)) if ids else {}
        wos = dict(s.query(WorkOrder.department_id, func.count(WorkOrder.id))
                   .filter(WorkOrder.department_id.in_(ids)).group_by(WorkOrder.department_id)) if ids else {}
    try:
        from database import work_order_finish
        rates = work_order_finish.get_rates() if work_order_finish.available() else {}
    except Exception:
        rates = {}
    return [{"id": d.id, "name": d.name or "", "people": people.get(d.id, 0), "pm": pms.get(d.id, 0),
             "wo": wos.get(d.id, 0), "rate": f"{rates[d.id]:,.0f}" if d.id in rates else "—"} for d in items]


DEPARTMENTS = Section(
    key="departments", title="دپارتمان‌ها", icon="🏢",
    subtitle="دپارتمان‌های فنی؛ دپارتمانی که استفاده شده حذف نمی‌شود",
    columns=[
        Col("id", "شناسه", 60), Col("name", "نام دپارتمان", 220, "right", stretch=True),
        Col("people", "پرسنل", 90, sort=False), Col("pm", "برنامه PM", 90, sort=False),
        Col("wo", "دستورکار", 90, sort=False), Col("rate", "نرخ ساعتی (ریال)", 130, sort=False),
    ],
    filters=[Search("نام دپارتمان…")],
    count=dep_count, page=dep_page, default_sort=("name", False),
    actions=[
        Action("add", "➕ دپارتمان جدید", lambda p, r: _adm().department_add(p, r), need="none", primary=True,
               allowed=lambda: _adm().pe_can_write()),
        Action("edit", "✏️ تغییر نام", lambda p, r: _adm().department_edit(p, r), allowed=lambda: _adm().pe_can_write()),
        Action("delete", "🗑️ حذف", lambda p, r: _adm().department_delete(p, r), danger=True,
               allowed=lambda: _adm().pe_can_delete()),
        Action("rates", "💰 نرخ ساعتی", lambda p, r: _adm().labor_rates(p, r), need="none"),
    ],
    open_action="edit",
)


# ===========================================================================
# users
# ===========================================================================

def _role_fa(role):
    try:
        from auth.auth_manager import BUILTIN_ROLE_FA
        return BUILTIN_ROLE_FA.get(role, role)
    except Exception:
        return role


def _roles():
    with _session() as s:
        roles = sorted({r for (r,) in s.query(User.role).distinct() if r})
    return [(_role_fa(r), r) for r in roles]


def _us_query(s, filters, base):
    q = base
    if filters.get("role"):
        q = q.filter(User.role == filters["role"])
    if filters.get("active") == "yes":
        q = q.filter(User.is_active == True)     # noqa: E712
    elif filters.get("active") == "no":
        q = q.filter(User.is_active == False)    # noqa: E712
    if filters.get("text"):
        q = q.filter(_like([User.username, User.full_name, User.personnel_code, User.service_unit],
                           filters["text"]))
    return q


US_SORT = {"id": User.id, "username": User.username, "full_name": User.full_name, "role": User.role,
           "created": User.created_at, "last_login": User.last_login}


def us_count(filters):
    with _session() as s:
        return _us_query(s, filters, s.query(func.count(User.id))).scalar() or 0


def us_page(filters, offset, limit):
    with _session() as s:
        items = _page(_order(_us_query(s, filters, s.query(User)), filters, US_SORT, "username", User.id),
                      offset, limit)
        return [{
            "id": u.id, "username": u.username or "", "full_name": u.full_name or "",
            "role": _role_fa(u.role), "personnel_code": u.personnel_code or "",
            "service_unit": u.service_unit or "", "status": "فعال" if u.is_active else "غیرفعال",
            "created": _dt(u.created_at), "last_login": _dt(u.last_login),
            "_tone": {"status": "green" if u.is_active else "gray", "_row": None if u.is_active else "muted"},
        } for u in items]


def us_detail(row):
    fields = {k: row[key] for k, key in (("نام کاربری", "username"), ("نام کامل", "full_name"), ("نقش", "role"),
                                         ("شماره پرسنلی", "personnel_code"), ("واحد خدمت", "service_unit"),
                                         ("وضعیت", "status"), ("تاریخ ثبت", "created"),
                                         ("آخرین ورود", "last_login"))}
    return f"کاربر {row['username']}", fields


USERS = Section(
    key="users", title="مدیریت کاربران", icon="🔐",
    subtitle="کاربران برنامه و نقش هر کدام",
    columns=[
        Col("id", "#", 50), Col("username", "نام کاربری", 140), Col("full_name", "نام کامل", 180, "right", stretch=True),
        Col("role", "نقش", 110), Col("personnel_code", "شماره پرسنلی", 110, sort=False),
        Col("service_unit", "واحد خدمت", 120, sort=False), Col("status", "وضعیت", 90, badge=True, sort=False),
        Col("created", "تاریخ ثبت", 125), Col("last_login", "آخرین ورود", 125),
    ],
    filters=[
        Search("نام کاربری، نام، شماره پرسنلی یا واحد…"),
        Choice("role", "نقش", loader=_roles),
        Choice("active", "وضعیت", [("فعال", "yes"), ("غیرفعال", "no")]),
    ],
    count=us_count, page=us_page, detail=us_detail, default_sort=("username", False),
    actions=[
        Action("add", "➕ کاربر جدید", lambda p, r: _adm().user_add(p, r), need="none", primary=True,
               shortcut="Ctrl+N"),
        Action("edit", "✏️ ویرایش", lambda p, r: _adm().user_edit(p, r), shortcut="F2"),
        Action("toggle", "⏯️ فعال / غیرفعال", lambda p, r: _adm().user_toggle(p, r)),
        Action("delete", "🗑️ حذف", lambda p, r: _adm().user_delete(p, r), danger=True, shortcut="Delete"),
        Action("roles", "🛡️ مدیریت نقش‌ها", lambda p, r: _adm().manage_roles(p, r), need="none",
               allowed=lambda: _perm().is_admin()),
        Action("messages", "📢 پیام ادمین", lambda p, r: _adm().admin_messages(p, r), need="none",
               allowed=lambda: _perm().is_admin()),
        Action("errors", "🧯 گزارش خطاها", lambda p, r: _adm().error_reports(p, r), need="none",
               allowed=lambda: _perm().is_admin()),
    ],
    open_action="edit",
)


# ===========================================================================
# activity log
# ===========================================================================

ENTITY_FA = {"work_order": "دستور کار", "equipment": "تجهیز", "pm_schedule": "برنامه PM", "user": "کاربر",
             "spare_part": "قطعه یدکی", "inspection": "بازرسی", "role": "نقش",
             "repair_request": "درخواست تعمیرات", "personnel": "پرسنل", "department": "دپارتمان",
             "settings": "تنظیمات", "meter_reading": "ساعت‌شمار"}


def _log_users():
    with _session() as s:
        names = sorted({u for (u,) in s.query(ActivityLog.username).distinct() if u})
    return [(n, n) for n in names]


def _log_actions():
    with _session() as s:
        names = sorted({a for (a,) in s.query(ActivityLog.action).distinct() if a})
    return [(n, n) for n in names]


def _log_entities():
    with _session() as s:
        names = sorted({e for (e,) in s.query(ActivityLog.entity_type).distinct() if e})
    return [(ENTITY_FA.get(n, n), n) for n in names]


def _al_query(s, filters, base):
    q = base
    if filters.get("user"):
        q = q.filter(ActivityLog.username == filters["user"])
    if filters.get("action"):
        q = q.filter(ActivityLog.action == filters["action"])
    if filters.get("entity"):
        q = q.filter(ActivityLog.entity_type == filters["entity"])
    q = _between(q, ActivityLog.created_at, filters.get("when"))
    text = filters.get("text")
    if text:
        conds = [_like([ActivityLog.details, ActivityLog.action, ActivityLog.username], text)]
        number = _number(text)
        if number is not None:
            conds.append(ActivityLog.entity_id == number)
        q = q.filter(or_(*conds))
    return q


AL_SORT = {"time": ActivityLog.created_at, "user": ActivityLog.username, "action": ActivityLog.action,
           "entity": ActivityLog.entity_type, "entity_id": ActivityLog.entity_id}


def al_count(filters):
    with _session() as s:
        return _al_query(s, filters, s.query(func.count(ActivityLog.id))).scalar() or 0


def al_page(filters, offset, limit):
    with _session() as s:
        items = _page(_order(_al_query(s, filters, s.query(ActivityLog)), filters, AL_SORT, "time",
                             ActivityLog.id), offset, limit)
        return [{
            "id": a.id, "time": _dt(a.created_at), "user": a.username or "", "action": a.action or "",
            "entity": ENTITY_FA.get(a.entity_type, a.entity_type or ""),
            "entity_id": a.entity_id if a.entity_id is not None else "—",
            "details": (a.details or "").replace("\n", " "), "_full": a.details or "",
        } for a in items]


def al_detail(row):
    return f"رویداد {row['id']}", {"زمان": row["time"], "کاربر": row["user"], "عملیات": row["action"],
                                    "نوع موجودیت": row["entity"], "شناسه": row["entity_id"],
                                    "جزئیات": row["_full"]}


ACTIVITY_LOG = Section(
    key="activity_log", title="لاگ فعالیت", icon="🧾",
    subtitle="هر تغییر در برنامه: چه کسی، چه زمانی، روی چه چیزی",
    columns=[
        Col("time", "زمان", 130), Col("user", "کاربر", 120), Col("action", "عملیات", 110),
        Col("entity", "نوع موجودیت", 120), Col("entity_id", "شناسه", 70),
        Col("details", "جزئیات", 320, "right", stretch=True, sort=False),
    ],
    filters=[
        Search("متن جزئیات، عملیات یا شناسه…"),
        Choice("user", "کاربر", loader=_log_users),
        Choice("action", "عملیات", loader=_log_actions),
        Choice("entity", "نوع موجودیت", loader=_log_entities),
        Dates("when", "تاریخ"),
    ],
    count=al_count, page=al_page, detail=al_detail, default_sort=("time", True),
)


SECTIONS = {s.key: s for s in (WORK_ORDERS, EQUIPMENT, PM_SCHEDULE, REPAIR_REQUESTS, INSPECTIONS,
                               SPARE_PARTS, MACHINE_HOURS, PERSONNEL, USERS, ACTIVITY_LOG)}


# ---------------------------------------------------------------------------
# summary cards above the lists (the stats bars of the current program)
# ---------------------------------------------------------------------------

def _equipment_stats(_filters=None):
    """EquipmentView._update_stats."""
    from database.equipment_repository import EquipmentRepository
    st = EquipmentRepository(SessionLocal).get_stats()
    return [("کل تجهیزات", st.get("total", 0), "#1A2A44", "⚙️"),
            ("عملیاتی", st.get("operational", 0), "#16A34A", "✅"),
            ("در تعمیر", st.get("maintenance", 0), "#D97706", "🔧"),
            ("خراب", st.get("breakdown", 0), "#DC2626", "🔴")]


def _pm_stats(_filters=None):
    """PMView._refresh_stats."""
    from database.pm_repository import PMRepository
    st = PMRepository(SessionLocal).get_stats() or {}
    return [("برنامه‌های فعال", st.get("total", 0), "#1A2A44", "📋"),
            ("عقب‌افتاده", st.get("overdue", 0), "#DC2626", "🔴"),
            ("این هفته", st.get("upcoming", 0), "#D97706", "🟡")]


def _inspection_stats(_filters=None):
    """InspectionView._refresh_stats."""
    from qt_app.inspections import _Service
    with _Service() as svc:
        st = svc.get_stats()
    return [("کل بازرسی‌ها", st["total"], "#1A2A44", "📋"),
            ("در حال انجام", st["in_progress"], "#D97706", "🔄"),
            ("قبول شده", st["passed"], "#16A34A", "✅"),
            ("رد شده", st["failed"], "#DC2626", "❌"),
            ("نرخ قبولی", f"{st['pass_rate']:.1f}%", "#1A2A44", "📊")]


def _spare_stats(_filters=None):
    """SparePartsView._update_stats."""
    # no stock is kept (v2.5.2.4): the list and its use in work orders
    with _session() as s_:
        total = s_.query(func.count(SparePart.id)).scalar() or 0
        used = wos = month = 0
        try:
            from database.wo_parts import WorkOrderPart, available
            if available():
                used = s_.query(func.count(func.distinct(WorkOrderPart.part_id))).scalar() or 0
                wos = s_.query(func.count(func.distinct(WorkOrderPart.work_order_id))).scalar() or 0
                month = (s_.query(func.count(WorkOrderPart.id))
                         .filter(WorkOrderPart.created_at >= tehran_now() - dt.timedelta(days=30)).scalar() or 0)
        except Exception:
            pass
    return [("اقلام فهرست", f"{total:,}", "#1A2A44", "📦"),
            ("اقلام مصرف‌شده", f"{used:,}", "#2563EB", "🔩"),
            ("دستور کار با قطعه", f"{wos:,}", "#16A34A", "📋"),
            ("ثبت مصرف ۳۰ روز اخیر", f"{month:,}", "#D97706", "🗓️")]


EQUIPMENT.stats = _equipment_stats
PM_SCHEDULE.stats = _pm_stats
INSPECTIONS.stats = _inspection_stats
SPARE_PARTS.stats = _spare_stats


def _mh_stats(filters=None):
    """MachineHoursView._update_metrics, over the rows of the current filters."""
    filters = filters or {}
    with _session() as s:
        q = _mh_query(s, filters, s.query(func.sum(ProductionLog.planned_hours), func.sum(ProductionLog.operating_hours),
                                          func.sum(ProductionLog.downtime_hours), func.sum(ProductionLog.output_units),
                                          func.count(ProductionLog.id)))
        planned, operating, downtime, output, days = q.one()
    planned, operating = float(planned or 0), float(operating or 0)
    downtime, output, days = float(downtime or 0), float(output or 0), int(days or 0)
    avail = operating / planned * 100.0 if planned > 0 else None
    colour = "#1A2A44" if avail is None else "#16A34A" if avail >= 90 else "#D97706" if avail >= 75 else "#DC2626"

    def fmt(v):
        return f"{v:,.2f}".rstrip("0").rstrip(".")

    return [("دسترس‌پذیری دوره", "—" if avail is None else f"{avail:.1f}%", colour, "◔"),
            ("مجموع ساعات کارکرد", fmt(operating) + (f"  (میانگین روزانه {fmt(operating / days)})" if days else ""),
             "#2563EB", "◷"),
            ("مجموع ساعات برنامه‌ریزی", f"{fmt(planned)}  ({days} روز ثبت‌شده)", "#0EA5E9", "▦"),
            ("مجموع ساعات توقف", fmt(downtime) + (f"  ({downtime / planned * 100:.1f}% از برنامه)" if planned else ""),
             "#DC2626", "⏸"),
            ("مجموع تولید", fmt(output) + (f"  ({fmt(output / operating)} در ساعت)" if operating else ""),
             "#D97706", "▤")]


def _mh_export_excel(rows, path):
    """MachineHoursView._export_excel (the same sheet; an «تجهیز» column is
    added only when the rows are of more than one machine)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    names = sorted({r.get("_equipment") or "" for r in rows})
    days = [r["_day"] for r in rows if r.get("_day")]
    start, end = (min(days), max(days)) if days else (None, None)
    wb = Workbook()
    ws = wb.active
    ws.title = "ساعات کارکرد"
    ws.sheet_view.rightToLeft = True
    ws.append([f"ساعات کارکرد تجهیز: {names[0] if len(names) == 1 else '، '.join(names)}"])
    ws.append([f"بازه: {to_jalali_date_str(start) if start else '—'} تا {to_jalali_date_str(end) if end else '—'}"])
    ws.append([])
    many = len(names) > 1
    head = ["تاریخ", "روز", "برنامه‌ریزی (ساعت)", "کارکرد (ساعت)", "توقف (ساعت)", "دسترس‌پذیری", "تولید (واحد)"]
    ws.append(head + (["تجهیز"] if many else []))
    for r in rows:
        planned, operating = r.get("_planned") or 0.0, r.get("_operating") or 0.0
        avail = operating / planned * 100.0 if planned > 0 else None
        line = [r["date"], r["weekday"], planned, operating, r.get("_downtime") or 0.0,
                None if avail is None else round(max(0.0, avail) / 100, 4), int(r.get("_output") or 0)]
        ws.append(line + ([r.get("_equipment")] if many else []))
    ws["A1"].font = Font(bold=True, size=13)
    head_fill = PatternFill("solid", fgColor="1A2A44")
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center")
    for row in ws.iter_rows(min_row=5, min_col=6, max_col=6):
        for cell in row:
            cell.number_format = "0.0%"
    for col, width in zip("ABCDEFGH", (14, 12, 18, 16, 14, 14, 16, 24)):
        ws.column_dimensions[col].width = width
    wb.save(path)
    return path


MACHINE_HOURS.stats = _mh_stats
MACHINE_HOURS.exports = {"excel": _mh_export_excel}
MACHINE_HOURS.export_name = "machine_hours"


# ---------------------------------------------------------------------------
# column order on screen: the most important columns first (on the right).
# Only the display; exports and sorting keep the column definitions above.
# The user can still move / hide / resize columns (right-click a title).
# ---------------------------------------------------------------------------
WORK_ORDERS.order = ["id", "title", "status", "priority", "code", "equipment", "type", "department", "personnel",
                     "failure", "deadline", "start", "end", "requester", "cost", "parent"]
EQUIPMENT.order = ["code", "name", "status", "criticality", "open", "category", "location", "updated"]
PM_SCHEDULE.order = ["id", "title", "code", "equipment", "due", "left", "current", "frequency", "department", "last"]
REPAIR_REQUESTS.order = ["id", "code", "equipment", "status", "breakdown", "department", "unit", "requester",
                         "personnel", "completion"]
SPARE_PARTS.order = ["id", "part_number", "name", "stock", "min", "unit", "location", "category", "price"]
MACHINE_HOURS.order = ["date", "equipment", "availability", "operating", "downtime", "planned", "output", "weekday"]
INSPECTIONS.order = ["id", "template", "code", "equipment", "status", "result", "inspector", "started", "completed"]
