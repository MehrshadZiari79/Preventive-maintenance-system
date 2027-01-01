# database/wo_parts.py
"""
Spare parts used in work orders (v2.5.2.4)
------------------------------------------
Only WHAT was used, HOW MUCH and IN WHICH work order - no stock (the
warehouse quantities are not known to this program; nothing is deducted).

    work_order_parts    one row per part of a work order (deploy/add_work_order_parts.sql)
                        quantity may have decimals (metres, litres, kg);
                        the code / name / unit are copied into the row so the
                        history stays right if the catalogue changes later.

The parts are chosen in «ارسال گزارش اتمام کار» (and can be corrected later
with «🔩 قطعات مصرفی» on the work-order list). Older work orders may have
parts in work_orders.parts_used (JSON [{part_id, quantity}]): the usage
report reads those too.

Also the import of the warehouse list (کد کالا، شرح کالا، واحد، محل استقرار)
from Excel (.xls / .xlsx) or CSV into spare_parts: new codes are added,
existing codes get the new name / unit / location; nothing is deleted.
"""

from __future__ import annotations

import csv
import json
import os
import re

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, Unicode, text

from database.models import Base, SparePart
from utils.date_helpers import tehran_now


class PartsError(ValueError):
    """The message is for the user."""


class WorkOrderPart(Base):
    __tablename__ = "work_order_parts"
    id = Column(Integer, primary_key=True)
    work_order_id = Column(Integer, ForeignKey("work_orders.id", ondelete="CASCADE"), nullable=False)
    part_id = Column(Integer, nullable=True)          # spare_parts.id (no constraint: the part may be deleted later)
    part_number = Column(Unicode(100), nullable=True)
    part_name = Column(Unicode(200), nullable=False)
    unit = Column(Unicode(20), nullable=True)
    quantity = Column(Float, nullable=False)
    note = Column(Unicode(200), nullable=True)
    created_by = Column(Unicode(100), nullable=True)
    created_at = Column(DateTime, default=tehran_now)


NOT_READY = ("ثبت قطعات مصرفی بعد از اجرای db_setup.bat روی دیتابیس فعال می‌شود\n"
             "(جدول work_order_parts هنوز ساخته نشده است).")

_checked = {}


def _factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def available(session_factory=None, refresh=False) -> bool:
    if "ok" in _checked and not refresh:
        return _checked["ok"]
    try:
        s = _factory(session_factory)()
    except Exception:
        return False
    try:
        s.execute(text("SELECT COUNT(*) FROM work_order_parts WHERE 1 = 0"))
        ok = True
    except Exception:
        try:
            s.rollback()
        except Exception:
            pass
        ok = False
    finally:
        s.close()
    _checked["ok"] = ok
    return ok


# ---------------------------------------------------------------------------
# texts
# ---------------------------------------------------------------------------

_FA = str.maketrans({"ي": "ی", "ك": "ک", "ى": "ی", "ۀ": "ه", "\u200f": "", "\u200e": ""})
_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")


def fa_text(value) -> str:
    """Persian letters (ی / ک instead of the Arabic ي / ك), single spaces."""
    t = str(value if value is not None else "").translate(_FA)
    return re.sub(r"\s+", " ", t).strip()


def unit_text(value) -> str:
    t = fa_text(value)
    return {"مترمربع": "متر مربع", "متر مربع": "متر مربع"}.get(t, t)


def qty_text(value) -> str:
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value or "")
    return f"{f:,.3f}".rstrip("0").rstrip(".")


def parse_qty(value) -> float:
    t = str(value if value is not None else "").strip().translate(_DIGITS).replace(",", "").replace("،", "")
    if not t:
        raise PartsError("مقدار را بنویسید.")
    try:
        q = float(t)
    except ValueError:
        raise PartsError(f"مقدار «{value}» عدد نیست (مثلاً 2 یا 1.5).")
    if q <= 0:
        raise PartsError("مقدار باید بیشتر از صفر باشد.")
    if q > 1_000_000:
        raise PartsError("مقدار خیلی بزرگ است.")
    return round(q, 3)


# ---------------------------------------------------------------------------
# catalogue
# ---------------------------------------------------------------------------

def catalog(session_factory=None) -> list:
    """[(label, part_id)] of every part: «code · name (unit)»."""
    s = _factory(session_factory)()
    try:
        rows = (s.query(SparePart.id, SparePart.part_number, SparePart.name, SparePart.unit)
                .order_by(SparePart.name, SparePart.part_number).all())
    finally:
        s.close()
    out = []
    for pid, code, name, unit in rows:
        label = f"{code} · {name}" if code else (name or f"#{pid}")
        if unit:
            label += f" ({unit})"
        out.append((label, pid))
    return out


def part_info(part_ids, session_factory=None) -> dict:
    ids = [int(i) for i in part_ids if i is not None]
    if not ids:
        return {}
    s = _factory(session_factory)()
    try:
        out = {}
        for start in range(0, len(ids), 500):
            for p in s.query(SparePart).filter(SparePart.id.in_(ids[start:start + 500])):
                out[p.id] = {"part_number": p.part_number or "", "name": p.name or "", "unit": p.unit or ""}
        return out
    finally:
        s.close()


HEADERS = {
    "code": ("کد کالا", "کد", "کد قطعه", "شماره قطعه", "part_number", "code"),
    "name": ("شرح کالا", "شرح", "نام کالا", "نام قطعه", "نام", "name", "description"),
    "unit": ("واحد", "unit"),
    "location": ("محل استقرار", "محل نگهداری", "محل", "location"),
    "category": ("دسته", "دسته‌بندی", "گروه", "category"),
}


def _rows_of_file(path):
    """Rows (lists of cell texts) of the first sheet (.xls / .xlsx / .csv).
    A workbook with a sheet named «Total» (the warehouse report) uses that sheet."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".csv":
        with open(path, encoding="utf-8-sig", newline="") as fh:
            return [list(r) for r in csv.reader(fh)]
    if ext == ".xls":
        try:
            import xlrd
        except ImportError:
            raise PartsError("خواندن فایل .xls در این نسخه ممکن نیست؛ فایل را در Excel با «Save As» به .xlsx تبدیل کنید.")
        book = xlrd.open_workbook(path)
        names = [n.strip().lower() for n in book.sheet_names()]
        sheet = book.sheet_by_index(names.index("total")) if "total" in names else book.sheet_by_index(0)
        rows = []
        for r in range(sheet.nrows):
            out = []
            for c in sheet.row(r):
                v = c.value
                if isinstance(v, float) and v == int(v):
                    v = int(v)
                out.append(str(v))
            rows.append(out)
        return rows
    if ext in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        names = [n.strip().lower() for n in wb.sheetnames]
        ws = wb.worksheets[names.index("total")] if "total" in names else wb.worksheets[0]
        rows = []
        for row in ws.iter_rows(values_only=True):
            out = []
            for v in row:
                if isinstance(v, float) and v == int(v):
                    v = int(v)
                out.append("" if v is None else str(v))
            rows.append(out)
        wb.close()
        return rows
    raise PartsError("فقط فایل Excel (.xls یا .xlsx) یا CSV.")


def read_catalog_file(path) -> list:
    """[{part_number, name, unit, location, category}] from the warehouse list.
    The header row is found by its titles (کد کالا، شرح کالا، واحد، محل استقرار)."""
    rows = _rows_of_file(path)
    head_at, cols = None, {}
    for i, row in enumerate(rows[:30]):
        titles = [fa_text(c).replace("\u200c", "") for c in row]
        found = {}
        for key, names in HEADERS.items():
            wanted = {fa_text(n).replace("\u200c", "") for n in names}
            for j, t in enumerate(titles):
                if t in wanted and key not in found:
                    found[key] = j
        if "code" in found and "name" in found:
            head_at, cols = i, found
            break
    if head_at is None:
        raise PartsError("ستون‌های «کد کالا» و «شرح کالا» در فایل پیدا نشد.")
    out, seen = [], set()
    for row in rows[head_at + 1:]:
        def cell(key):
            j = cols.get(key)
            return row[j] if j is not None and j < len(row) else ""
        code = fa_text(cell("code"))
        name = fa_text(cell("name"))
        if not code or not name or code in seen:
            continue
        seen.add(code)
        out.append({"part_number": code[:100], "name": name[:200], "unit": unit_text(cell("unit"))[:20],
                    "location": fa_text(cell("location"))[:100], "category": fa_text(cell("category"))[:100]})
    if not out:
        raise PartsError("در فایل ردیفی با کد و شرح کالا پیدا نشد.")
    return out


def import_catalog(items, session_factory=None, progress=None) -> dict:
    """Add new codes, update name / unit / location (category only when the
    file has one) of existing codes. Nothing is deleted, stock is not touched.
    -> {"added", "updated", "same"}"""
    s = _factory(session_factory)()
    added = updated = same = 0
    try:
        existing = {p.part_number: p for p in s.query(SparePart)}
        now = tehran_now()
        for n, item in enumerate(items, 1):
            p = existing.get(item["part_number"])
            if p is None:
                p = SparePart(part_number=item["part_number"], name=item["name"], unit=item["unit"] or None,
                              location=item["location"] or None, category=item["category"] or None,
                              min_stock=0, current_stock=0, unit_price=0, created_at=now, updated_at=now)
                s.add(p)
                existing[item["part_number"]] = p
                added += 1
            else:
                changed = False
                for attr, key in (("name", "name"), ("unit", "unit"), ("location", "location"), ("category", "category")):
                    value = item[key] or None
                    if key == "category" and not value:
                        continue
                    if value and (getattr(p, attr) or None) != value:
                        setattr(p, attr, value)
                        changed = True
                if changed:
                    p.updated_at = now
                    updated += 1
                else:
                    same += 1
            if n % 500 == 0:
                s.flush()
                if progress:
                    progress(n)
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
    try:
        from utils.logger import log_action
        log_action("IMPORT", "spare_parts", 0, f"catalogue: {added} new, {updated} updated")
    except Exception:
        pass
    return {"added": added, "updated": updated, "same": same}


# ---------------------------------------------------------------------------
# parts of one work order
# ---------------------------------------------------------------------------

def parts_for(work_order_id, session_factory=None) -> list:
    """[{part_id, part_number, name, unit, quantity, note}] of one work order."""
    if not available(session_factory):
        return []
    s = _factory(session_factory)()
    try:
        return [{"part_id": r.part_id, "part_number": r.part_number or "", "name": r.part_name or "",
                 "unit": r.unit or "", "quantity": r.quantity, "note": r.note or ""}
                for r in s.query(WorkOrderPart).filter(WorkOrderPart.work_order_id == int(work_order_id))
                .order_by(WorkOrderPart.id)]
    finally:
        s.close()


def parts_map(work_order_ids, session_factory=None) -> dict:
    """{work_order_id: [parts]} (new table only)."""
    ids = [int(i) for i in work_order_ids if i is not None]
    if not ids or not available(session_factory):
        return {}
    s = _factory(session_factory)()
    try:
        out = {}
        for start in range(0, len(ids), 500):
            for r in (s.query(WorkOrderPart).filter(WorkOrderPart.work_order_id.in_(ids[start:start + 500]))
                      .order_by(WorkOrderPart.id)):
                out.setdefault(r.work_order_id, []).append(
                    {"part_id": r.part_id, "part_number": r.part_number or "", "name": r.part_name or "",
                     "unit": r.unit or "", "quantity": r.quantity, "note": r.note or ""})
        return out
    finally:
        s.close()


def parts_line(parts) -> str:
    """«code name × 2 عدد، …» for lists and Excel cells."""
    return "، ".join(f"{p['part_number']} {p['name']} × {qty_text(p['quantity'])} {p['unit']}".strip()
                     for p in parts)


def check(items):
    """Check the chosen parts before anything is saved. -> clean list."""
    clean, seen = [], {}
    info = part_info([i.get("part_id") for i in items if i.get("part_id") is not None])
    for item in items or []:
        pid = item.get("part_id")
        if pid is None or int(pid) not in info:
            raise PartsError("قطعه انتخاب‌شده در فهرست قطعات یدکی پیدا نشد.")
        pid = int(pid)
        qty = parse_qty(item.get("quantity"))
        note = fa_text(item.get("note"))[:200]
        if pid in seen:                          # the same part twice: one line
            clean[seen[pid]]["quantity"] = round(clean[seen[pid]]["quantity"] + qty, 3)
            continue
        seen[pid] = len(clean)
        clean.append({"part_id": pid, "part_number": info[pid]["part_number"], "name": info[pid]["name"],
                      "unit": info[pid]["unit"], "quantity": qty, "note": note})
    return clean


def save_for(work_order_id, items, user_name="", session_factory=None) -> list:
    """Replace the parts of one work order (no stock is deducted)."""
    if not available(session_factory):
        raise PartsError(NOT_READY)
    clean = check(items)
    s = _factory(session_factory)()
    try:
        s.query(WorkOrderPart).filter(WorkOrderPart.work_order_id == int(work_order_id)).delete(
            synchronize_session=False)
        now = tehran_now()
        for p in clean:
            s.add(WorkOrderPart(work_order_id=int(work_order_id), part_id=p["part_id"],
                                part_number=p["part_number"][:100] or None, part_name=p["name"][:200] or "—",
                                unit=p["unit"][:20] or None, quantity=p["quantity"], note=p["note"] or None,
                                created_by=str(user_name or "")[:100] or None, created_at=now))
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
    try:
        from utils.logger import log_action
        log_action("PARTS", "work_order", int(work_order_id), parts_line(clean)[:400] or "بدون قطعه")
    except Exception:
        pass
    return clean


# ---------------------------------------------------------------------------
# usage (report, spare-part history, equipment file)
# ---------------------------------------------------------------------------

def _legacy(parts_used):
    """[{part_id, quantity}] of the old JSON column (free text gives nothing)."""
    try:
        raw = json.loads(parts_used) if parts_used else None
    except (TypeError, ValueError):
        return []
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            pid, qty = int(item.get("part_id")), float(item.get("quantity") or 0)
        except (TypeError, ValueError):
            continue
        if qty > 0:
            out.append((pid, qty))
    return out


def usage_records(session_factory=None, equipment_id=None, part_id=None) -> list:
    """Every use of a part, newest first, as plain dicts:
    {date, wo_id, wo_title, wo_type, wo_status, equipment_id, equipment, code, category,
     location, department, part_id, part_number, part_name, unit, quantity, note, source}
    date = when the work order was finished (else when the parts were recorded)."""
    from sqlalchemy.orm import joinedload
    from database.work_order import WorkOrder
    s = _factory(session_factory)()
    try:
        out = []
        new_ids = set()
        if available(session_factory):
            q = (s.query(WorkOrderPart, WorkOrder).join(WorkOrder, WorkOrder.id == WorkOrderPart.work_order_id)
                 .options(joinedload(WorkOrder.equipment), joinedload(WorkOrder.department)))
            if equipment_id is not None:
                q = q.filter(WorkOrder.equipment_id == int(equipment_id))
            if part_id is not None:
                q = q.filter(WorkOrderPart.part_id == int(part_id))
            for r, w in q:
                new_ids.add(w.id)
                out.append(_record(w, r.part_id, r.part_number, r.part_name, r.unit, r.quantity, r.note,
                                   w.end_time or r.created_at, "new"))
            # every work order that has rows (also those without this part / machine):
            # their old JSON column is not read again
            new_ids |= {wid for (wid,) in s.query(WorkOrderPart.work_order_id).distinct()}
        # older work orders: parts in the JSON column (only those without rows in the new table)
        q = (s.query(WorkOrder).options(joinedload(WorkOrder.equipment), joinedload(WorkOrder.department))
             .filter(WorkOrder.parts_used != None))          # noqa: E711
        if equipment_id is not None:
            q = q.filter(WorkOrder.equipment_id == int(equipment_id))
        legacy = []
        for w in q:
            if w.id in new_ids:
                continue
            for pid, qty in _legacy(w.parts_used):
                if part_id is None or pid == int(part_id):
                    legacy.append((w, pid, qty))
        info = part_info({pid for _w, pid, _q in legacy}, session_factory)
        for w, pid, qty in legacy:
            p = info.get(pid, {"part_number": "", "name": f"قطعه #{pid}", "unit": ""})
            out.append(_record(w, pid, p["part_number"], p["name"], p["unit"], qty, "", w.end_time or w.created_at,
                               "old"))
        out.sort(key=lambda r: (r["date"] is not None, r["date"] or 0, r["wo_id"]), reverse=True)
        return out
    finally:
        s.close()


def _record(w, pid, code, name, unit, qty, note, day, source):
    eq = getattr(w, "equipment", None)
    dept = getattr(w, "department", None)
    return {"date": day, "wo_id": w.id, "wo_title": w.title or "", "wo_type": getattr(w.type, "name", str(w.type)),
            "wo_status": getattr(w.status, "name", str(w.status)), "equipment_id": w.equipment_id,
            "equipment": getattr(eq, "name", "") or "", "code": getattr(eq, "code", "") or "",
            "category": getattr(eq, "category", "") or "", "location": getattr(eq, "location", "") or "",
            "department": getattr(dept, "name", "") or "", "part_id": pid, "part_number": code or "",
            "part_name": name or "", "unit": unit or "", "quantity": float(qty or 0), "note": note or "",
            "source": source}


def usage_counts(part_ids, session_factory=None) -> dict:
    """{part_id: (number of work orders, last date)} from the new table."""
    ids = [int(i) for i in part_ids if i is not None]
    if not ids or not available(session_factory):
        return {}
    from sqlalchemy import func
    s = _factory(session_factory)()
    try:
        out = {}
        for start in range(0, len(ids), 500):
            for pid, n, last in (s.query(WorkOrderPart.part_id, func.count(func.distinct(WorkOrderPart.work_order_id)),
                                         func.max(WorkOrderPart.created_at))
                                 .filter(WorkOrderPart.part_id.in_(ids[start:start + 500]))
                                 .group_by(WorkOrderPart.part_id)):
                out[pid] = (n, last)
        return out
    finally:
        s.close()


def describe(parts_used, rows=None, separator="\n") -> str:
    """The parts of a work order as text for details / Excel:
    the recorded parts (rows from parts_map / parts_for), then the old part
    list (JSON) or the free text typed in «قطعات مصرفی (توضیح)»."""
    lines = [f"• {p['part_number']} {p['name']}: {qty_text(p['quantity'])} {p['unit']}".replace("  ", " ").strip()
             for p in rows or []]
    raw = str(parts_used or "").strip()
    if raw:
        old = _legacy(raw)
        if old:
            if not rows:                       # the old list only when nothing new was recorded
                info = part_info({pid for pid, _q in old})
                for pid, qty in old:
                    p = info.get(pid, {"part_number": "", "name": f"قطعه #{pid}", "unit": ""})
                    lines.append(f"• {p['part_number']} {p['name']}: {qty_text(qty)} {p['unit']}".strip())
        else:
            try:
                json.loads(raw)                # other JSON: not for people
            except (TypeError, ValueError):
                lines.append(raw if not lines else f"توضیح: {raw}")
    return separator.join(lines)


def recent_summary(days=30, top=6, session_factory=None) -> dict:
    """Dashboard: parts recorded in the last `days` days (new table only).
    {"work_orders": n, "lines": n, "top": [{part_number, name, unit, quantity, work_orders}]}"""
    out = {"work_orders": 0, "lines": 0, "top": []}
    if not available(session_factory):
        return out
    from datetime import timedelta
    s = _factory(session_factory)()
    try:
        since = tehran_now() - timedelta(days=days)
        rows = (s.query(WorkOrderPart.work_order_id, WorkOrderPart.part_id, WorkOrderPart.part_number,
                        WorkOrderPart.part_name, WorkOrderPart.unit, WorkOrderPart.quantity)
                .filter(WorkOrderPart.created_at >= since).all())
    finally:
        s.close()
    out["lines"] = len(rows)
    out["work_orders"] = len({r[0] for r in rows})
    agg = {}
    for wo_id, pid, code, name, unit, qty in rows:
        key = pid if pid is not None else (code, name)
        a = agg.setdefault(key, {"part_number": code or "", "name": name or "", "unit": unit or "",
                                 "quantity": 0.0, "wos": set()})
        a["quantity"] += float(qty or 0)
        a["wos"].add(wo_id)
    top_ = sorted(agg.values(), key=lambda a: (-len(a["wos"]), -a["quantity"]))[:top]
    out["top"] = [dict(a, work_orders=len(a.pop("wos"))) for a in top_]
    return out
