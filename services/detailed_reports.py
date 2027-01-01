# services/detailed_reports.py
"""
Data, tables and Excel of Reports › «📋 دستورکارها» and «🔧 احکام تعمیرات».

These are the functions of the old Tk page views/detailed_report_tabs.py,
copied WITHOUT CHANGES (only the Tk window code was left out when the Tk
interface was removed in v2.5.2), so the numbers, the filter texts and the
Excel / PDF files stay exactly the same. Used by qt_app/report_tabs.py.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Border, Side, Alignment
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import joinedload, subqueryload

from database.db import SessionLocal
from database.models import Department, Equipment, RepairRequestDocument, RepairRequestCompletion, Personnel
from database.work_order import WorkOrder
from utils.date_helpers import to_jalali_date_str, to_jalali_datetime_str
from utils.date_helpers import tehran_now

WO_TYPE_FA = {
    "PREVENTIVE": "پیشگیرانه",
    "CORRECTIVE": "اصلاحی",
    "EMERGENCY": "اضطراری",
    "INSPECTION": "بازرسی",
    "PM": "PM",
}

WO_STATUS_FA = {
    "PENDING_APPROVAL": "در انتظار تأیید",
    "PENDING": "در انتظار",
    "IN_PROGRESS": "در حال انجام",
    "FINISH_REQUESTED": "درخواست اتمام",
    "COMPLETED": "تکمیل شده",
    "APPROVED": "تأیید شده",
    "REJECTED": "رد شده",
}

WO_PRIORITY_FA = {
    "LOW": "کم",
    "MEDIUM": "متوسط",
    "HIGH": "بالا",
    "URGENT": "فوری",
}

WO_TYPE_REVERSE = {v: k for k, v in WO_TYPE_FA.items()}

WO_STATUS_REVERSE = {v: k for k, v in WO_STATUS_FA.items()}

WO_PRIORITY_REVERSE = {v: k for k, v in WO_PRIORITY_FA.items()}

WO_COMPLETED_STATUSES = {"APPROVED", "COMPLETED"}

WO_ACTIVE_STATUSES = {"IN_PROGRESS", "FINISH_REQUESTED"}

WO_PENDING_STATUSES = {"PENDING", "PENDING_APPROVAL"}

def _jdate(value: Any, with_time: bool = False) -> str:
    if value is None:
        return "—"
    try:
        if with_time:
            return to_jalali_datetime_str(value) or "—"
        return to_jalali_date_str(value) or "—"
    except Exception:
        return str(value)

def _safe(value: Any, default: str = "—") -> str:
    if value is None:
        return default
    s = str(value).strip()
    return s if s else default

def _enum_name(value: Any) -> str:
    if value is None:
        return ""
    name = getattr(value, "name", None) or getattr(value, "value", None) or str(value)
    return str(name).upper()

def _enum_fa(value: Any, mapping: dict[str, str]) -> str:
    name = _enum_name(value)
    return mapping.get(name, name or "—")

def _money(value: Any) -> float:
    try:
        return float(value or 0)
    except Exception:
        return 0.0

def _pct(part: int | float, total: int | float) -> str:
    if not total:
        return "۰٪"
    return f"{(float(part) / float(total) * 100):.1f}٪"

def _month_key(value: Any):
    if value is None:
        return None
    if isinstance(value, datetime):
        return (value.year, value.month)
    if hasattr(value, "year") and hasattr(value, "month"):
        return (value.year, value.month)
    return None

def _month_label(key) -> str:
    if not key:
        return "—"
    try:
        return to_jalali_date_str(datetime(key[0], key[1], 1))[:7]
    except Exception:
        return f"{key[0]:04d}/{key[1]:02d}"

def _excel_text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip()
    return text if text else default

def _excel_dt(value: Any) -> str:
    if value is None:
        return ""
    try:
        return to_jalali_datetime_str(value) or ""
    except Exception:
        return str(value)

def _excel_money(value: Any):
    try:
        return float(value or 0)
    except Exception:
        return 0.0

def _excel_personnel_text(people) -> str:
    """Return Personnel text without triggering lazy loads on detached ORM objects."""
    result = []
    for person in list(people or []):
        code = _excel_text(getattr(person, "personnel_code", ""))
        name = _excel_text(getattr(person, "full_name", ""))

        department_name = ""
        try:
            department = getattr(person, "department", None)
            department_name = _excel_text(getattr(department, "name", ""))
        except Exception:
            # The report loaders eagerly load Personnel.department.  This
            # fallback is deliberately defensive so an old/detached object
            # can never crash the report; code/name remain useful.
            department_name = ""

        parts = [p for p in (code, name, department_name) if p]
        if parts:
            result.append(" - ".join(parts))
    return "، ".join(result)

def _excel_user_name(user) -> str:
    if user is None:
        return ""
    return _excel_text(
        getattr(user, "full_name", None)
        or getattr(user, "username", None)
    )

def _wo_text(wo):
    """Problem description + «شرح اقدامات» (database/work_order_finish.py)."""
    try:
        from database.work_order_finish import full_description
        return full_description(wo)
    except Exception:
        return getattr(wo, "description", "") or ""

def _work_order_detail_row(wo: WorkOrder) -> list[Any]:
    equipment = getattr(wo, "equipment", None)
    department = getattr(wo, "department", None)
    schedule = getattr(wo, "schedule", None)
    completers = getattr(wo, "completers", None) or []

    start = getattr(wo, "start_time", None)
    end = getattr(wo, "end_time", None)
    duration_hours = ""
    if start and end:
        try:
            seconds = (end - start).total_seconds()
            if seconds >= 0:
                duration_hours = round(seconds / 3600.0, 2)
        except Exception:
            duration_hours = ""

    return [
        getattr(wo, "id", ""),
        _excel_text(getattr(wo, "title", "")),
        _excel_text(getattr(equipment, "code", "")),
        _excel_text(getattr(equipment, "name", "")),
        _excel_text(getattr(department, "name", "")),
        _enum_fa(getattr(wo, "type", None), WO_TYPE_FA),
        _enum_fa(getattr(wo, "status", None), WO_STATUS_FA),
        _enum_fa(getattr(wo, "priority", None), WO_PRIORITY_FA),
        getattr(wo, "equipment_id", ""),
        getattr(wo, "department_id", ""),
        getattr(wo, "schedule_id", ""),
        _excel_text(getattr(schedule, "title", "")),
        getattr(wo, "parent_work_order_id", ""),
        getattr(wo, "root_parent_id", ""),
        _excel_user_name(getattr(wo, "technician", None)),
        _excel_user_name(getattr(wo, "supervisor", None)),
        _excel_user_name(getattr(wo, "operator", None)),
        _excel_text(getattr(wo, "emergency_reported_by", "")),
        _excel_personnel_text(completers),
        _excel_dt(getattr(wo, "failure_report_time", None)),
        _excel_dt(getattr(wo, "scheduled_date", None)),
        _excel_dt(getattr(wo, "deadline", None)),
        _excel_dt(start),
        _excel_dt(end),
        duration_hours,
        getattr(wo, "delay_minutes", "") if getattr(wo, "delay_minutes", None) is not None else "",
        _excel_text(getattr(wo, "delay_reason", "")),
        _excel_money(getattr(wo, "manual_cost", 0)),
        _excel_text(getattr(wo, "cost_description", "")),
        _excel_text(_wo_text(wo)),
        _excel_text(getattr(wo, "_parts_text", None) or getattr(wo, "parts_used", "")),
        _excel_text(getattr(wo, "operator_notes", "")),
        _excel_text(getattr(wo, "operator_signature", "")),
        _excel_text(getattr(wo, "supervisor_notes", "")),
        _excel_text(getattr(wo, "attachments", "")),
        _excel_dt(getattr(wo, "created_at", None)),
        _excel_dt(getattr(wo, "updated_at", None)),
    ]

WORK_ORDER_DETAIL_HEADERS = [
    "شناسه دستورکار", "عنوان دستورکار", "کد تجهیز", "نام تجهیز",
    "دپارتمان", "نوع فعالیت", "وضعیت", "اولویت", "شناسه تجهیز",
    "شناسه دپارتمان", "شناسه برنامه PM", "عنوان برنامه PM",
    "دستورکار والد", "دستورکار ریشه", "کاربر تکنسین (قدیمی)",
    "سرپرست (کاربر)", "اپراتور (کاربر)", "نام درخواست‌دهنده",
    "پرسنل انجام‌دهنده", "زمان اعلام خرابی", "زمان برنامه‌ریزی",
    "مهلت", "شروع کار", "پایان کار", "مدت انجام (ساعت)",
    "تاخیر (دقیقه)", "علت تاخیر", "هزینه دستی (ریال)",
    "شرح هزینه", "شرح دستورکار", "قطعات مصرفی", "یادداشت اپراتور",
    "امضای اپراتور", "یادداشت سرپرست", "پیوست‌ها", "تاریخ ایجاد",
    "آخرین ویرایش",
]

def _repair_request_detail_row(rr: RepairRequestDocument) -> list[Any]:
    completion = getattr(rr, "completion", None)
    department = getattr(rr, "department", None)
    assigned = getattr(rr, "assigned_personnel", None)
    completion_people = getattr(completion, "personnel", None) if completion else None
    created_by = getattr(rr, "created_by", None)

    return [
        getattr(rr, "id", ""),
        _excel_text(getattr(rr, "requesting_unit", "")),
        _excel_text(getattr(department, "name", "")),
        _excel_text(getattr(rr, "equipment_name", "")),
        _excel_dt(getattr(rr, "breakdown_datetime", None)),
        _excel_text(getattr(rr, "operator_name", "")),
        _excel_text(getattr(rr, "requester_name", "")),
        _excel_text(getattr(rr, "request_description", "")),
        _excel_personnel_text([assigned] if assigned else []),
        "انجام شده" if completion else "در انتظار انجام",
        _excel_personnel_text(completion_people),
        _excel_dt(getattr(completion, "completion_datetime", None)) if completion else "",
        _excel_text(getattr(completion, "finish_notes", "")) if completion else "",
        _excel_money(getattr(completion, "manual_cost", 0)) if completion else 0.0,
        _excel_text(getattr(completion, "cost_description", "")) if completion else "",
        getattr(completion, "delay_minutes", "") if completion and getattr(completion, "delay_minutes", None) is not None else "",
        _excel_text(getattr(completion, "delay_reason", "")) if completion else "",
        _excel_user_name(created_by),
        _excel_dt(getattr(rr, "created_at", None)),
        _excel_dt(getattr(rr, "updated_at", None)),
    ]

REPAIR_REQUEST_DETAIL_HEADERS = [
    "شناسه درخواست", "واحد متقاضی", "دپارتمان انجام‌دهنده",
    "نام دستگاه/وسیله", "زمان اعلام خرابی", "اپراتور (قدیمی)",
    "نام درخواست‌دهنده", "شرح درخواست", "پرسنل مسئول قدیمی",
    "وضعیت", "پرسنل انجام‌دهنده", "تاریخ و ساعت اتمام",
    "گزارش انجام کار", "هزینه دستی (ریال)", "شرح هزینه",
    "تاخیر (دقیقه)", "علت تاخیر", "ثبت‌کننده درخواست",
    "تاریخ ایجاد", "آخرین ویرایش",
]

def _excel_fill(color: str):
    return PatternFill(fill_type="solid", fgColor=color)

def _excel_border(color="D5DCE5", style="thin"):
    side = Side(style=style, color=color)
    return Border(left=side, right=side, top=side, bottom=side)

def _excel_section_header(ws, row: int, start_col: int, end_col: int, title: str):
    start = get_column_letter(start_col)
    end = get_column_letter(end_col)
    ws.merge_cells(f"{start}{row}:{end}{row}")
    cell = ws.cell(row=row, column=start_col, value=title)
    cell.fill = _excel_fill("17365D")
    cell.font = Font(name="Tahoma", size=11, bold=True, color="FFFFFF")
    cell.alignment = Alignment(horizontal="right", vertical="center")
    cell.border = _excel_border("17365D", "medium")
    ws.row_dimensions[row].height = 24

def _excel_kpi_card(ws, row: int, start_col: int, end_col: int, title: str, value, subtitle: str = ""):
    start = get_column_letter(start_col)
    end = get_column_letter(end_col)
    ws.merge_cells(f"{start}{row}:{end}{row}")
    ws.merge_cells(f"{start}{row+1}:{end}{row+1}")
    ws.merge_cells(f"{start}{row+2}:{end}{row+2}")

    c1 = ws.cell(row=row, column=start_col, value=title)
    c2 = ws.cell(row=row+1, column=start_col, value=value)
    c3 = ws.cell(row=row+2, column=start_col, value=subtitle or "")

    for cell in (c1, c2, c3):
        cell.fill = _excel_fill("F4F7FA")
        cell.border = _excel_border("D7DEE7")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    c1.font = Font(name="Tahoma", size=9, bold=True, color="64748B")
    c2.font = Font(name="Tahoma", size=14, bold=True, color="17365D")
    c3.font = Font(name="Tahoma", size=8, color="64748B")

    ws.row_dimensions[row].height = 20
    ws.row_dimensions[row+1].height = 27
    ws.row_dimensions[row+2].height = 20

def _excel_summary_table(ws, start_row: int, start_col: int, headers, rows, title: str):
    if not headers:
        return start_row

    end_col = start_col + len(headers) - 1
    _excel_section_header(ws, start_row, start_col, end_col, title)
    header_row = start_row + 1

    for offset, header in enumerate(headers):
        cell = ws.cell(header_row, start_col + offset, header)
        cell.fill = _excel_fill("DCE6F1")
        cell.font = Font(name="Tahoma", size=9, bold=True, color="17365D")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _excel_border()
    ws.row_dimensions[header_row].height = 28

    body_start = header_row + 1
    for ridx, data_row in enumerate(rows):
        excel_row = body_start + ridx
        for cidx, value in enumerate(data_row):
            cell = ws.cell(excel_row, start_col + cidx, value)
            cell.fill = _excel_fill("FFFFFF" if ridx % 2 == 0 else "F8FAFC")
            cell.font = Font(name="Tahoma", size=9, color="1F2937")
            cell.alignment = Alignment(
                horizontal="right" if isinstance(value, str) else "center",
                vertical="center",
                wrap_text=True,
            )
            cell.border = _excel_border()
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.number_format = "#,##0.00" if isinstance(value, float) and not float(value).is_integer() else "#,##0"
        ws.row_dimensions[excel_row].height = 22

    return body_start + len(rows)

def _excel_summary_work_orders(ws, source_records, start_row: int) -> int:
    records = list(source_records or [])
    total = len(records)
    completed = sum(_enum_name(getattr(x, "status", None)) in WO_COMPLETED_STATUSES for x in records)
    active = sum(_enum_name(getattr(x, "status", None)) in WO_ACTIVE_STATUSES for x in records)
    pending = sum(_enum_name(getattr(x, "status", None)) in WO_PENDING_STATUSES for x in records)
    rejected = sum(_enum_name(getattr(x, "status", None)) == "REJECTED" for x in records)
    em_count = sum(_enum_name(getattr(x, "type", None)) in {"EMERGENCY", "EM"} for x in records)
    pm_count = sum(_enum_name(getattr(x, "type", None)) in {"PREVENTIVE", "PM"} for x in records)
    high_priority = sum(_enum_name(getattr(x, "priority", None)) in {"HIGH", "URGENT"} for x in records)
    total_cost = sum(_money(getattr(x, "manual_cost", 0)) for x in records)
    total_delay = sum(_money(getattr(x, "delay_minutes", 0)) for x in records)

    durations = []
    for wo in records:
        start = getattr(wo, "start_time", None)
        end = getattr(wo, "end_time", None)
        if start and end:
            try:
                hours = (end - start).total_seconds() / 3600.0
                if 0 <= hours <= 24 * 365:
                    durations.append(hours)
            except Exception:
                pass
    avg_duration = sum(durations) / len(durations) if durations else 0.0

    last_summary_col = len(WORK_ORDER_DETAIL_HEADERS)
    _excel_section_header(ws, start_row, 1, last_summary_col, "خلاصه مدیریتی گزارش دستورکارها")
    kpi_row = start_row + 1
    card_width = 6
    kpis = [
        ("کل دستورکارها", f"{total:,}", "رکورد منطبق با فیلتر"),
        # rejected rows are continued by their «(اصلاحی)» copy: not in the rate
        ("تکمیل‌شده", f"{completed:,}", f"نرخ تکمیل: {_pct(completed, total - rejected)}"),
        ("در حال انجام", f"{active:,}", "در حال اجرا / درخواست اتمام"),
        ("در انتظار", f"{pending:,}", "در انتظار تأیید یا شروع"),
        ("اضطراری (EM)", f"{em_count:,}", "تعداد دستورکار اضطراری"),
        ("هزینه کل", f"{total_cost:,.0f}", "ریال"),
    ]
    for i, (title, value, sub) in enumerate(kpis):
        s_col = 1 + i * card_width
        _excel_kpi_card(ws, kpi_row, s_col, s_col + card_width - 1, title, value, sub)

    meta_row = kpi_row + 4
    ws.merge_cells(start_row=meta_row, start_column=1, end_row=meta_row, end_column=last_summary_col)
    meta = ws.cell(
        meta_row,
        1,
        f"PM: {pm_count:,} | اولویت بالا/فوری: {high_priority:,} | ردشده: {rejected:,} | تاخیر ثبت‌شده: {total_delay:,.0f} دقیقه | میانگین زمان انجام: {avg_duration:.1f} ساعت",
    )
    meta.fill = _excel_fill("F8FAFC")
    meta.font = Font(name="Tahoma", size=9, bold=True, color="64748B")
    meta.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    meta.border = _excel_border()
    ws.row_dimensions[meta_row].height = 25

    dep_data = defaultdict(lambda: {"total": 0, "done": 0, "active": 0, "open": 0, "cost": 0.0})
    type_data = defaultdict(lambda: {"total": 0, "done": 0, "cost": 0.0})
    eq_data = defaultdict(lambda: {"total": 0, "done": 0, "em": 0, "cost": 0.0})
    priority_data = defaultdict(lambda: {"total": 0, "done": 0})
    months = defaultdict(lambda: {"total": 0, "done": 0, "active": 0, "open": 0})
    people_data = defaultdict(lambda: {"total": 0, "em": 0})

    for wo in records:
        dep = getattr(getattr(wo, "department", None), "name", "") or "بدون دپارتمان"
        status = _enum_name(getattr(wo, "status", None))
        typ = _enum_name(getattr(wo, "type", None)) or "OTHER"
        eq = getattr(getattr(wo, "equipment", None), "name", "") or "بدون تجهیز"
        priority = _enum_name(getattr(wo, "priority", None)) or "OTHER"
        cost = _money(getattr(wo, "manual_cost", 0))

        b = dep_data[dep]
        b["total"] += 1; b["done"] += status in WO_COMPLETED_STATUSES; b["active"] += status in WO_ACTIVE_STATUSES; b["open"] += status in WO_PENDING_STATUSES; b["cost"] += cost
        b = type_data[typ]
        b["total"] += 1; b["done"] += status in WO_COMPLETED_STATUSES; b["cost"] += cost
        b = eq_data[eq]
        b["total"] += 1; b["done"] += status in WO_COMPLETED_STATUSES; b["em"] += typ in {"EMERGENCY", "EM"}; b["cost"] += cost
        b = priority_data[priority]
        b["total"] += 1; b["done"] += status in WO_COMPLETED_STATUSES

        key = _month_key(getattr(wo, "scheduled_date", None))
        if key:
            b = months[key]
            b["total"] += 1; b["done"] += status in WO_COMPLETED_STATUSES; b["active"] += status in WO_ACTIVE_STATUSES; b["open"] += status in WO_PENDING_STATUSES

        is_em = typ in {"EMERGENCY", "EM"}
        for person in list(getattr(wo, "completers", None) or []):
            label = _personnel_label(person)
            if label:
                people_data[label]["total"] += 1
                people_data[label]["em"] += is_em

    dep_rows = [
        (name, b["total"], b["done"], b["active"], b["open"], _pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
        for name, b in sorted(dep_data.items(), key=lambda x: (-x[1]["total"], x[0]))
    ]
    type_rows = [
        (WO_TYPE_FA.get(key, key), b["total"], b["done"], _pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
        for key, b in sorted(type_data.items(), key=lambda x: (-x[1]["total"], x[0]))
    ]
    eq_rows = [
        (name, b["total"], b["done"], b["em"], f"{b['cost']:,.0f}")
        for name, b in sorted(eq_data.items(), key=lambda x: (-x[1]["total"], x[0]))[:15]
    ]
    trend_rows = [
        (_month_label(key), b["total"], b["done"], b["active"], b["open"], _pct(b["done"], b["total"]))
        for key, b in sorted(months.items(), reverse=True)[:12]
    ]
    priority_rows = [
        (WO_PRIORITY_FA.get(key, key), b["total"], b["done"], _pct(b["done"], b["total"]))
        for key, b in sorted(priority_data.items(), key=lambda x: (-x[1]["total"], x[0]))
    ]
    people_rows = [
        (name, b["total"], b["em"])
        for name, b in sorted(people_data.items(), key=lambda x: (-x[1]["total"], x[0]))[:15]
    ]

    summary_row = meta_row + 2
    _excel_summary_table(ws, summary_row, 1, ["دپارتمان", "کل", "تکمیل", "فعال", "باز", "درصد تکمیل", "هزینه"], dep_rows, "خلاصه عملکرد بر اساس دپارتمان")
    _excel_summary_table(ws, summary_row, 9, ["نوع", "کل", "تکمیل", "درصد تکمیل", "هزینه"], type_rows, "خلاصه بر اساس نوع فعالیت")

    second_row = summary_row + max(len(dep_rows), len(type_rows)) + 4
    _excel_summary_table(ws, second_row, 1, ["تجهیز", "کل", "تکمیل", "EM", "هزینه"], eq_rows, "تجهیزات با بیشترین دستورکار")
    _excel_summary_table(ws, second_row, 8, ["ماه", "کل", "تکمیل", "فعال", "باز", "درصد تکمیل"], trend_rows, "روند ماهانه دستورکارها")
    _excel_summary_table(ws, second_row, 15, ["اولویت", "کل", "تکمیل", "درصد تکمیل"], priority_rows, "خلاصه بر اساس اولویت")

    third_row = second_row + max(len(eq_rows), len(trend_rows), len(priority_rows)) + 4
    if people_rows:
        _excel_summary_table(ws, third_row, 1, ["پرسنل انجام‌دهنده", "دستورکار", "EM"], people_rows, "پرسنل انجام‌دهنده — خلاصه عملکرد")
        return third_row + len(people_rows) + 5
    return third_row + 3

def _excel_summary_repair_requests(ws, source_records, start_row: int) -> int:
    records = list(source_records or [])
    total = len(records)
    completed = sum(getattr(rr, "completion", None) is not None for rr in records)
    pending = total - completed
    total_cost = sum(_money(getattr(getattr(rr, "completion", None), "manual_cost", 0)) for rr in records)
    total_delay = sum(_money(getattr(getattr(rr, "completion", None), "delay_minutes", 0)) for rr in records)

    repair_hours = []
    for rr in records:
        completion = getattr(rr, "completion", None)
        if completion:
            start = getattr(rr, "breakdown_datetime", None)
            finish = getattr(completion, "completion_datetime", None)
            if start and finish:
                try:
                    hours = (finish - start).total_seconds() / 3600.0
                    if 0 <= hours <= 24 * 365:
                        repair_hours.append(hours)
                except Exception:
                    pass
    avg_repair = sum(repair_hours) / len(repair_hours) if repair_hours else 0.0

    _excel_section_header(ws, start_row, 1, len(REPAIR_REQUEST_DETAIL_HEADERS), "خلاصه مدیریتی گزارش درخواست‌های تعمیرات")
    kpi_row = start_row + 1
    card_width = 4
    kpis = [
        ("کل درخواست‌ها", f"{total:,}", "رکورد منطبق با فیلتر"),
        ("انجام‌شده", f"{completed:,}", f"نرخ تکمیل: {_pct(completed, total)}"),
        ("در انتظار", f"{pending:,}", "باز"),
        ("میانگین زمان رفع", f"{avg_repair:.1f} ساعت", "رکوردهای دارای زمان معتبر"),
        ("هزینه کل", f"{total_cost:,.0f}", "ریال"),
    ]
    for i, (title, value, sub) in enumerate(kpis):
        s_col = 1 + i * card_width
        _excel_kpi_card(ws, kpi_row, s_col, s_col + card_width - 1, title, value, sub)

    meta_row = kpi_row + 4
    ws.merge_cells(start_row=meta_row, start_column=1, end_row=meta_row, end_column=len(REPAIR_REQUEST_DETAIL_HEADERS))
    meta = ws.cell(meta_row, 1, f"تاخیر ثبت‌شده: {total_delay:,.0f} دقیقه | نرخ تکمیل: {_pct(completed, total)} | تعداد سوابق دارای زمان رفع معتبر: {len(repair_hours):,}")
    meta.fill = _excel_fill("F8FAFC")
    meta.font = Font(name="Tahoma", size=9, bold=True, color="64748B")
    meta.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    meta.border = _excel_border()
    ws.row_dimensions[meta_row].height = 24

    dep_data = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0, "cost": 0.0})
    unit_data = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0})
    eq_data = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0, "cost": 0.0})
    months = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0})
    people_data = defaultdict(int)

    for rr in records:
        completion = getattr(rr, "completion", None)
        done = completion is not None
        dep = getattr(getattr(rr, "department", None), "name", "") or "بدون دپارتمان"
        unit = str(getattr(rr, "requesting_unit", "") or "بدون واحد")
        eq = str(getattr(rr, "equipment_name", "") or "بدون تجهیز")
        cost = _money(getattr(completion, "manual_cost", 0)) if completion else 0.0

        b = dep_data[dep]; b["total"] += 1; b["done"] += done; b["pending"] += not done; b["cost"] += cost
        b = unit_data[unit]; b["total"] += 1; b["done"] += done; b["pending"] += not done
        b = eq_data[eq]; b["total"] += 1; b["done"] += done; b["pending"] += not done; b["cost"] += cost

        key = _month_key(getattr(rr, "breakdown_datetime", None))
        if key:
            b = months[key]; b["total"] += 1; b["done"] += done; b["pending"] += not done

        if completion:
            for person in list(getattr(completion, "personnel", None) or []):
                label = _personnel_label(person)
                if label:
                    people_data[label] += 1

    dep_rows = [
        (name, b["total"], b["done"], b["pending"], _pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
        for name, b in sorted(dep_data.items(), key=lambda x: (-x[1]["total"], x[0]))
    ]
    unit_rows = [
        (name, b["total"], b["done"], b["pending"], _pct(b["done"], b["total"]))
        for name, b in sorted(unit_data.items(), key=lambda x: (-x[1]["total"], x[0]))[:20]
    ]
    eq_rows = [
        (name, b["total"], b["done"], b["pending"], f"{b['cost']:,.0f}")
        for name, b in sorted(eq_data.items(), key=lambda x: (-x[1]["total"], x[0]))[:15]
    ]
    trend_rows = [
        (_month_label(key), b["total"], b["done"], b["pending"], _pct(b["done"], b["total"]))
        for key, b in sorted(months.items(), reverse=True)[:12]
    ]
    people_rows = [
        (name, count)
        for name, count in sorted(people_data.items(), key=lambda x: (-x[1], x[0]))[:15]
    ]

    summary_row = meta_row + 2
    _excel_summary_table(ws, summary_row, 1, ["دپارتمان", "کل", "انجام", "باز", "درصد تکمیل", "هزینه"], dep_rows, "خلاصه بر اساس دپارتمان انجام‌دهنده")
    _excel_summary_table(ws, summary_row, 8, ["واحد متقاضی", "کل", "انجام", "باز", "درصد تکمیل"], unit_rows, "خلاصه بر اساس واحد متقاضی")

    second_row = summary_row + max(len(dep_rows), len(unit_rows)) + 4
    _excel_summary_table(ws, second_row, 1, ["تجهیز", "کل", "انجام", "باز", "هزینه"], eq_rows, "تجهیزات با بیشترین درخواست تعمیر")
    _excel_summary_table(ws, second_row, 8, ["ماه", "کل", "انجام", "باز", "درصد تکمیل"], trend_rows, "روند ماهانه احکام تعمیرات")
    if people_rows:
        _excel_summary_table(ws, second_row, 14, ["پرسنل انجام‌دهنده", "موارد انجام"], people_rows, "پرسنل انجام‌دهنده — خلاصه عملکرد")

    return second_row + max(len(eq_rows), len(trend_rows), len(people_rows)) + 5

def _write_detail_body_slow(ws, header_row: int, headers: list[str], rows: list[list[Any]]):
    """Reference implementation: every cell gets its own style objects."""
    for ridx, row_values in enumerate(rows, start=header_row + 1):
        for cidx, value in enumerate(row_values, start=1):
            cell = ws.cell(ridx, cidx, value)
            cell.fill = _excel_fill("FFFFFF" if (ridx - header_row) % 2 else "F8FAFC")
            cell.font = Font(name="Tahoma", size=9, color="1F2937")
            cell.alignment = Alignment(
                horizontal="right" if isinstance(value, str) else "center",
                vertical="top",
                wrap_text=True,
            )
            cell.border = _excel_border("E1E7EF")
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                cell.number_format = "#,##0.00" if isinstance(value, float) and not float(value).is_integer() else "#,##0"
        ws.row_dimensions[ridx].height = 42

    # Useful status emphasis without conditional formatting or tables.
    status_columns = [i + 1 for i, h in enumerate(headers) if h in {"وضعیت", "وضعیت اتمام"}]
    for col_idx in status_columns:
        for row_idx in range(header_row + 1, header_row + 1 + len(rows)):
            cell = ws.cell(row_idx, col_idx)
            text = str(cell.value or "")
            if "انجام" in text or "تکمیل" in text or "تأیید" in text:
                cell.fill = _excel_fill("E9F7EF")
                cell.font = Font(name="Tahoma", size=9, bold=True, color="146C43")
            elif "رد" in text:
                cell.fill = _excel_fill("FDECEC")
                cell.font = Font(name="Tahoma", size=9, bold=True, color="B42318")
            elif "در انتظار" in text or "درخواست اتمام" in text:
                cell.fill = _excel_fill("FFF7E6")
                cell.font = Font(name="Tahoma", size=9, bold=True, color="9A6700")

def _status_kind(text: str) -> int:
    """0 = no emphasis, 1 = done (green), 2 = rejected (red), 3 = waiting (amber)."""
    if "انجام" in text or "تکمیل" in text or "تأیید" in text:
        return 1
    if "رد" in text:
        return 2
    if "در انتظار" in text or "درخواست اتمام" in text:
        return 3
    return 0

def _write_detail_body_fast(ws, header_row: int, headers: list[str], rows: list[list[Any]]):
    """Same cells as _write_detail_body_slow.

    A detailed report has ~40 columns; the reference version creates four
    style objects for each cell (4,000 rows: 600,000 objects, ~20 s).  Here
    each distinct look is built once, with the same steps, and its style
    record is copied to the other cells that share it.
    """
    from copy import copy as _copy

    status_columns = {i + 1 for i, h in enumerate(headers) if h in {"وضعیت", "وضعیت اتمام"}}
    protos: dict = {}

    def _style_slow(cell, zebra, value, status):
        cell.fill = _excel_fill("FFFFFF" if zebra else "F8FAFC")
        cell.font = Font(name="Tahoma", size=9, color="1F2937")
        cell.alignment = Alignment(
            horizontal="right" if isinstance(value, str) else "center",
            vertical="top",
            wrap_text=True,
        )
        cell.border = _excel_border("E1E7EF")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cell.number_format = "#,##0.00" if isinstance(value, float) and not float(value).is_integer() else "#,##0"
        if status == 1:
            cell.fill = _excel_fill("E9F7EF")
            cell.font = Font(name="Tahoma", size=9, bold=True, color="146C43")
        elif status == 2:
            cell.fill = _excel_fill("FDECEC")
            cell.font = Font(name="Tahoma", size=9, bold=True, color="B42318")
        elif status == 3:
            cell.fill = _excel_fill("FFF7E6")
            cell.font = Font(name="Tahoma", size=9, bold=True, color="9A6700")

    for ridx, row_values in enumerate(rows, start=header_row + 1):
        zebra = (ridx - header_row) % 2
        for cidx, value in enumerate(row_values, start=1):
            cell = ws.cell(ridx, cidx, value)
            status = _status_kind(str(cell.value or "")) if cidx in status_columns else 0
            if cell.has_style:
                # A date value already has a number format: style it the
                # normal way so that format is kept.
                _style_slow(cell, zebra, value, status)
                continue
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                number = 2 if isinstance(value, float) and not float(value).is_integer() else 1
            else:
                number = 0
            key = (zebra, isinstance(value, str), number, status)
            proto = protos.get(key)
            if proto is None:
                _style_slow(cell, zebra, value, status)
                protos[key] = _copy(cell._style)
            else:
                cell._style = _copy(proto)
        ws.row_dimensions[ridx].height = 42

    # A status column outside a short row still exists as an (empty) cell in
    # the reference version; keep the sheet's cell set the same.
    for col_idx in status_columns:
        for row_idx in range(header_row + 1, header_row + 1 + len(rows)):
            ws.cell(row_idx, col_idx)

def _write_detail_rows(ws, header_row: int, headers: list[str], rows: list[list[Any]]):
    last_col = len(headers)
    last_col_letter = get_column_letter(last_col)
    for col_idx, header in enumerate(headers, start=1):
        cell = ws.cell(header_row, col_idx, header)
        cell.fill = _excel_fill("17365D")
        cell.font = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _excel_border("17365D", "medium")
    ws.row_dimensions[header_row].height = 36

    try:
        from services.export_service import _fast_styles_ok
        fast = _fast_styles_ok()
    except Exception:
        fast = False
    if fast:
        _write_detail_body_fast(ws, header_row, headers, rows)
    else:
        _write_detail_body_slow(ws, header_row, headers, rows)

    detail_ref = f"A{header_row}:{last_col_letter}{header_row + len(rows)}"
    # IMPORTANT: use a normal worksheet AutoFilter, not an Excel Table.
    # The previous table+autofilter combination produced Excel repair warnings
    # and caused Excel to remove the table on open.
    ws.auto_filter.ref = detail_ref
    return detail_ref

def _set_detail_widths(ws, headers: list[str], rows: list[list[Any]]):
    long_keywords = ("شرح", "یادداشت", "گزارش", "علت", "پیوست", "امضا")
    for col_idx, header in enumerate(headers, start=1):
        max_len = min(42, len(str(header)) + 2)
        for row_values in rows[:200]:
            if col_idx - 1 >= len(row_values):
                continue
            value = row_values[col_idx - 1]
            if value is None:
                continue
            for line in str(value).splitlines() or [""]:
                max_len = max(max_len, min(42, len(line) + 2))
        width = min(38, max(12, max_len))
        if any(k in str(header) for k in long_keywords):
            width = min(42, max(width, 28))
        if "شناسه" in str(header):
            width = min(width, 15)
        if "تاریخ" in str(header) or "زمان" in str(header):
            width = min(max(width, 19), 24)
        if "هزینه" in str(header):
            width = min(max(width, 18), 20)
        ws.column_dimensions[get_column_letter(col_idx)].width = width

def _export_detailed_single_sheet(
    path: str,
    report_title: str,
    headers: list[str],
    rows: list[list[Any]],
    filter_summary: str = "",
    source_records=None,
    report_kind: str = "generic",
) -> str:
    """Create one professional single-sheet report with summary + all details.

    Design rules:
      * one visible worksheet only;
      * management summary at the top;
      * complete filtered data below it;
      * normal worksheet AutoFilter (no Excel Table XML, so no repair warning);
      * stable Persian/RTL layout and print settings;
      * navigation links between summary and detail section.
    """
    if not rows:
        raise ValueError("رکوردی برای خروجی تفصیلی وجود ندارد.")

    wb = Workbook()
    ws = wb.active
    ws.title = "گزارش تفصیلی"
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    ws.sheet_properties.tabColor = "17365D"
    ws.sheet_format.defaultRowHeight = 20

    last_detail_col = max(1, len(headers))
    last_col_letter = get_column_letter(last_detail_col)

    # ------------------------------------------------------------------
    # Cover / metadata
    # ------------------------------------------------------------------
    ws.merge_cells(f"A1:{last_col_letter}1")
    title = ws["A1"]
    title.value = report_title
    title.fill = _excel_fill("17365D")
    title.font = Font(name="Tahoma", size=16, bold=True, color="FFFFFF")
    title.alignment = Alignment(horizontal="right", vertical="center")
    title.border = _excel_border("17365D", "medium")
    ws.row_dimensions[1].height = 34

    ws.merge_cells(f"A2:{last_col_letter}2")
    meta = ws["A2"]
    meta.value = (
        f"شرکت گلا | تعداد رکورد فیلترشده: {len(rows):,}"
        + (f" | {filter_summary}" if filter_summary else "")
    )
    meta.fill = _excel_fill("EAF0F6")
    meta.font = Font(name="Tahoma", size=9, bold=True, color="17365D")
    meta.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    meta.border = _excel_border()
    ws.row_dimensions[2].height = 34

    ws.merge_cells(f"A3:{last_col_letter}3")
    stamp = ws["A3"]
    stamp.value = "تاریخ تهیه: " + _jdate(tehran_now(), True) + " | خلاصه مدیریتی و جزئیات کامل رکوردهای منطبق با فیلتر در همین Sheet قرار دارد."
    stamp.fill = _excel_fill("F8FAFC")
    stamp.font = Font(name="Tahoma", size=9, color="64748B")
    stamp.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    stamp.border = _excel_border()
    ws.row_dimensions[3].height = 26

    # Summary starts at row 5.  Row 4 is reserved for navigation.
    summary_start = 5
    if report_kind == "work_orders":
        detail_section_row = _excel_summary_work_orders(ws, source_records or [], summary_start)
    elif report_kind == "repair_requests":
        detail_section_row = _excel_summary_repair_requests(ws, source_records or [], summary_start)
    else:
        detail_section_row = summary_start

    # ------------------------------------------------------------------
    # Navigation row after the summary is known.
    # ------------------------------------------------------------------
    _excel_nav_button(ws, 4, 1, 6, "📌 خلاصه مدیریتی", f"#'گزارش تفصیلی'!A{summary_start}", "FFF7E6")
    _excel_nav_button(ws, 4, 7, 13, "🔽 رفتن به جزئیات کامل", f"#'گزارش تفصیلی'!A{detail_section_row}", "EAF0F6")
    _excel_nav_button(ws, 4, 14, min(last_detail_col, 21), "ℹ فیلترهای فعال در ردیف 2 ثبت شده‌اند", None, "F8FAFC")
    ws.row_dimensions[4].height = 25

    _excel_section_header(ws, detail_section_row, 1, last_detail_col, "جزئیات کامل رکوردهای فیلترشده")
    detail_header_row = detail_section_row + 1

    _write_detail_rows(ws, detail_header_row, headers, rows)
    last_row = detail_header_row + len(rows)

    # ------------------------------------------------------------------
    # Detail usability
    # ------------------------------------------------------------------
    _set_detail_widths(ws, headers, rows)
    ws.freeze_panes = "A5"
    ws.sheet_view.zoomScale = 72 if len(headers) >= 30 else 82
    ws.auto_filter.ref = f"A{detail_header_row}:{last_col_letter}{last_row}"

    # Print as a proper management report: summary pages first, then detail
    # pages with only the detail header repeated.
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 2 if len(headers) >= 30 else 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.45
    ws.page_margins.bottom = 0.45
    ws.page_margins.header = 0.2
    ws.page_margins.footer = 0.2
    ws.print_title_rows = f"{detail_header_row}:{detail_header_row}"
    ws.print_area = f"A1:{last_col_letter}{last_row}"
    ws.oddHeader.center.text = report_title
    ws.oddHeader.center.size = 9
    ws.oddHeader.center.font = "Tahoma,Regular"
    ws.oddFooter.right.text = "صفحه &[Page] از &N"
    ws.oddFooter.right.size = 8
    ws.oddFooter.right.font = "Tahoma,Regular"
    ws.oddFooter.left.text = "شرکت گلا"
    ws.oddFooter.left.size = 8
    ws.oddFooter.left.font = "Tahoma,Regular"

    footer_row = last_row + 2
    ws.merge_cells(f"A{footer_row}:{last_col_letter}{footer_row}")
    footer = ws.cell(
        footer_row,
        1,
        "راهنما: ردیف عنوان جزئیات دارای فیلتر و مرتب‌سازی استاندارد Excel است. برای مشاهده همه سوابق، فیلتر ستون‌ها را روی «همه» قرار دهید. این فایل عمداً Excel Table ندارد تا در نسخه‌های مختلف Excel بدون خطای Repair باز شود.",
    )
    footer.fill = _excel_fill("F8FAFC")
    footer.font = Font(name="Tahoma", size=8, italic=True, color="64748B")
    footer.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
    footer.border = _excel_border()
    ws.row_dimensions[footer_row].height = 34

    wb.active = 0
    wb.save(path)
    return path

def _excel_nav_button(ws, row: int, start_col: int, end_col: int, text: str, hyperlink: str | None, fill_color: str):
    """Render a compact navigation cell range without creating Excel tables."""
    if start_col > end_col:
        return
    ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
    cell = ws.cell(row, start_col, text)
    cell.fill = _excel_fill(fill_color)
    cell.font = Font(name="Tahoma", size=9, bold=True, color="17365D", underline="single" if hyperlink else None)
    cell.alignment = Alignment(horizontal="right", vertical="center")
    cell.border = _excel_border()
    if hyperlink:
        cell.hyperlink = hyperlink

def _safe_filter_text(value: Any) -> str:
    text = str(value or "").strip()
    return text.replace(" | ", " / ")

def _read_global_report_dates(view):
    """Read the single global date range used by the ReportsView."""
    try:
        start = view.start_date.get_date()
    except Exception:
        start = None
    try:
        end = view.end_date.get_date()
    except Exception:
        end = None
    return start, end

def _format_date_filter(start, end) -> str:
    if start and end:
        return f"{_jdate(start)} تا {_jdate(end)}"
    if start:
        return f"از {_jdate(start)}"
    if end:
        return f"تا {_jdate(end)}"
    return "همه تاریخ‌ها"

def _text_filter_match(selected: str, actual: Any, all_value: str = "همه") -> bool:
    """Case-insensitive contains filter for searchable report fields."""
    if not selected or selected == all_value:
        return True
    wanted = str(selected).strip().casefold()
    actual_text = str(actual or "").strip().casefold()
    return bool(wanted and wanted in actual_text)

def _personnel_label(person) -> str:
    code = _excel_text(getattr(person, "personnel_code", ""))
    name = _excel_text(getattr(person, "full_name", ""))
    if code and name:
        return f"{code} - {name}"
    return name or code

def _collect_wo_personnel_options(records) -> list[str]:
    labels = set()
    for wo in records or []:
        for person in list(getattr(wo, "completers", None) or []):
            label = _personnel_label(person)
            if label:
                labels.add(label)
    return sorted(labels, key=lambda x: x.casefold())

def _collect_rr_personnel_options(records) -> list[str]:
    labels = set()
    for rr in records or []:
        completion = getattr(rr, "completion", None)
        for person in list(getattr(completion, "personnel", None) or []) if completion else []:
            label = _personnel_label(person)
            if label:
                labels.add(label)
    return sorted(labels, key=lambda x: x.casefold())

def _personnel_filter_match(people, selected: str) -> bool:
    if not selected or selected == "همه":
        return True
    wanted = str(selected).strip().casefold()
    if not wanted:
        return True
    for person in list(people or []):
        label = _personnel_label(person).casefold()
        name = _excel_text(getattr(person, "full_name", "")).casefold()
        code = _excel_text(getattr(person, "personnel_code", "")).casefold()
        if wanted in label or wanted in name or (code and wanted in code):
            return True
    return False

def _current_filter_summary_work_order(tab) -> str:
    f = tab._filters
    start, end = _read_global_report_dates(tab._view)
    values = [
        ("بازه", _format_date_filter(start, end)),
        ("دپارتمان", f["dept"].get()),
        ("تجهیز", f["selector"].get()),
        ("نوع", f["type"].get()),
        ("اولویت", f["priority"].get()),
        ("پرسنل انجام‌دهنده", f["personnel"].get()),
        ("وضعیت", f["status"].get()),
    ]
    return " | ".join(
        f"{key}: {_safe_filter_text(value)}"
        for key, value in values
        if _safe_filter_text(value) and _safe_filter_text(value) not in {"همه", "همه دپارتمان‌ها", "همه انواع", "همه اولویت‌ها", "همه وضعیت‌ها", "همه تاریخ‌ها"}
    ) or "همه رکوردها"

def _current_filter_summary_repair(tab) -> str:
    f = tab._filters
    start, end = _read_global_report_dates(tab._view)
    values = [
        ("بازه", _format_date_filter(start, end)),
        ("دپارتمان", f["dept"].get()),
        ("واحد متقاضی", f["selector"].get()),
        ("تجهیز", f["extra"].get()),
        ("پرسنل انجام‌دهنده", f["personnel"].get()),
        ("وضعیت", f["status"].get()),
    ]
    return " | ".join(
        f"{key}: {_safe_filter_text(value)}"
        for key, value in values
        if _safe_filter_text(value) and _safe_filter_text(value) not in {"همه", "همه دپارتمان‌ها", "همه وضعیت‌ها", "همه تاریخ‌ها"}
    ) or "همه رکوردها"

def _fetch_wo_report_data():
    """Load only the relations needed by the report/export workflow."""
    session = SessionLocal()
    try:
        records = (
            session.query(WorkOrder)
            .options(
                joinedload(WorkOrder.equipment),
                joinedload(WorkOrder.department),
                joinedload(WorkOrder.operator),
                joinedload(WorkOrder.technician),
                joinedload(WorkOrder.supervisor),
                joinedload(WorkOrder.schedule),
                subqueryload(WorkOrder.completers).joinedload(Personnel.department),
            )
            .order_by(
                WorkOrder.created_at.desc(),
                WorkOrder.id.desc(),
            )
            .all()
        )

        dept_names = [
            row[0]
            for row in session.query(Department.name)
            .order_by(Department.name)
            .all()
            if row[0]
        ]
        eq_names = [
            row[0]
            for row in session.query(Equipment.name)
            .order_by(Equipment.name)
            .all()
            if row[0]
        ]

        session.expunge_all()
        return records, dept_names, eq_names
    finally:
        session.close()

def _fetch_rr_report_data():
    """Load repair requests plus completion information in one background job."""
    session = SessionLocal()
    try:
        records = (
            session.query(RepairRequestDocument)
            .options(
                joinedload(RepairRequestDocument.department),
                joinedload(RepairRequestDocument.assigned_personnel)
                .joinedload(Personnel.department),
                joinedload(RepairRequestDocument.completion)
                .subqueryload(RepairRequestCompletion.personnel)
                .joinedload(Personnel.department),
                joinedload(RepairRequestDocument.created_by),
            )
            .order_by(
                RepairRequestDocument.created_at.desc(),
                RepairRequestDocument.id.desc(),
            )
            .all()
        )

        dept_names = [
            row[0]
            for row in session.query(Department.name)
            .order_by(Department.name)
            .all()
            if row[0]
        ]
        equipment_names = sorted({
            str(getattr(row, "equipment_name", "") or "")
            for row in records
            if getattr(row, "equipment_name", None)
        })
        unit_names = sorted({
            str(getattr(row, "requesting_unit", "") or "")
            for row in records
            if getattr(row, "requesting_unit", None)
        })

        session.expunge_all()
        return records, dept_names, unit_names, equipment_names
    finally:
        session.close()

def _work_order_detail_table_rows(records):
    rows = []
    for wo in records:
        equipment = getattr(wo, "equipment", None)
        department = getattr(wo, "department", None)
        completers = getattr(wo, "completers", None) or []
        rows.append((
            getattr(wo, "id", ""),
            _safe(getattr(wo, "title", ""), "—"),
            _safe(getattr(equipment, "code", ""), "—"),
            _safe(getattr(equipment, "name", ""), "—"),
            _safe(getattr(department, "name", ""), "—"),
            _enum_fa(getattr(wo, "type", None), WO_TYPE_FA),
            _enum_fa(getattr(wo, "status", None), WO_STATUS_FA),
            _enum_fa(getattr(wo, "priority", None), WO_PRIORITY_FA),
            _jdate(getattr(wo, "scheduled_date", None), True),
            _jdate(getattr(wo, "start_time", None), True),
            _jdate(getattr(wo, "end_time", None), True),
            _excel_personnel_text(completers) or "—",
            f"{_money(getattr(wo, 'manual_cost', 0)):,.0f}",
        ))
    return rows

def _repair_request_detail_table_rows(records):
    rows = []
    for rr in records:
        completion = getattr(rr, "completion", None)
        department = getattr(rr, "department", None)
        people = getattr(completion, "personnel", None) if completion else []
        rows.append((
            getattr(rr, "id", ""),
            _safe(getattr(rr, "requesting_unit", ""), "—"),
            _safe(getattr(department, "name", ""), "—"),
            _safe(getattr(rr, "equipment_name", ""), "—"),
            _jdate(getattr(rr, "breakdown_datetime", None), True),
            _safe(getattr(rr, "requester_name", ""), "—"),
            "انجام شده" if completion else "در انتظار انجام",
            _jdate(getattr(completion, "completion_datetime", None), True) if completion else "—",
            _excel_personnel_text(people) or "—",
            f"{_money(getattr(completion, 'manual_cost', 0)):,.0f}" if completion else "0",
        ))
    return rows
