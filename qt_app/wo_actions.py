"""
Work order actions of the new interface - the same steps, checks and
repository calls as views/work_order_view.py (and its dialogs).

    ➕ دستور کار  🚨 اضطراری  ✏️ ویرایش  ▶️ شروع کار  📤 ارسال گزارش اتمام
    👍 تأیید ایجاد  ✅ تأیید نهایی  ❌ رد اتمام  🔁 تغییر وضعیت  🗑️ حذف  🔄 تولید PM
"""

from __future__ import annotations

import json
import threading

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.forms import (Choice, DateTimeEdit, Field, FormDialog, Line, MultiPick, NumberEdit,
                          TextBox, ask, busy, error, format_duration, info, now, warn)
from qt_app.forms import parse_amount as parse_number
from qt_app.forms import parse_duration_minutes

TYPE_ITEMS = [("اصلاحی (CM)", "CORRECTIVE"), ("پیشگیرانه", "PREVENTIVE"), ("بازرسی", "INSPECTION")]
PRIORITY_ITEMS = [("کم", "LOW"), ("متوسط", "MEDIUM"), ("بالا", "HIGH"), ("فوری", "URGENT")]


def repo():
    from database.db import SessionLocal
    from database.work_order_repository import WorkOrderRepository
    return WorkOrderRepository(SessionLocal)


def equipment_items():
    from database.db import SessionLocal
    from database.models import Equipment
    s = SessionLocal()
    try:
        rows = s.query(Equipment.id, Equipment.code, Equipment.name).order_by(Equipment.code).all()
    finally:
        s.close()
    out = []
    for eq_id, code, name in rows:
        code, name = (code or "").strip(), (name or "").strip()
        out.append((f"{code} - {name}" if code and name else (name or code), eq_id))
    return out


def department_items():
    from database.db import SessionLocal
    from database.models import Department
    s = SessionLocal()
    try:
        return [(d.name, d.id) for d in s.query(Department).order_by(Department.name)]
    finally:
        s.close()


def _status(wo):
    st = getattr(wo, "status", None)
    return str(getattr(st, "name", None) or st or "").upper()


def _name(value):
    return str(getattr(value, "name", None) or value or "")


# permissions (views/work_order_view.py)
def can_create():
    return perm.allows(perm.ALL_ROLES, "work_orders", "write")


def can_approve_creation():
    return perm.allows(("admin", "manager", "production_expert"), "work_orders", "approve")


def can_approve():
    return perm.allows(perm.MANAGERS, "work_orders", "approve")


def can_delete():
    return perm.allows(perm.MANAGERS, "work_orders", "delete")


def can_edit():
    return perm.allows(perm.ALL_ROLES, "work_orders", "read")


def _bulk(page, title, items, step, label):
    """step(item) -> (ok, message), or None to skip it (the step notes why),
    for every item behind a wait window with «توقف». -> (done count, failure lines)."""
    from qt_app.progress import bulk, stop_note
    outcomes, left = bulk(page, title, items, step, describe=label)
    done, failures = 0, []
    for item, ok, msg in outcomes:
        if ok:
            done += 1
        elif msg is not None:
            failures.append(f"{label(item)}: {str(msg).splitlines()[0] if msg else 'خطا'}")
    if left:
        failures.insert(0, stop_note(left))
    return done, failures


def report(page, verb, done, failures, skipped=()):
    """Result of a bulk action (like views/ux.report_bulk)."""
    lines = []
    if done:
        lines.append(f"✅ {verb} برای {done} دستور کار انجام شد.")
    for title, items in (("انجام نشد", failures), ("رد شد", skipped)):
        if items:
            lines.append(f"\n{title}:")
            lines += [f"• {x}" for x in list(items)[:10]]
            if len(items) > 10:
                lines.append(f"… و {len(items) - 10} مورد دیگر")
    (info if done and not failures else warn)(page, "\n".join(lines) or "کاری انجام نشد.")


# ---------------------------------------------------------------------------
# create / edit
# ---------------------------------------------------------------------------

def _wo_fields(wo=None):
    auto_pm = False
    types = list(TYPE_ITEMS)
    if wo is not None:
        tname = _name(getattr(wo, "type", None)).upper()
        auto_pm = tname == "PM" or str(wo.title or "").startswith("[A-PM]")
        if tname and tname not in [v for _t, v in types]:
            label = {"PM": "PM (برنامه)", "EMERGENCY": "اضطراری (EM)"}.get(tname, tname)
            types.append((label, tname))
    fields = [
        Field("title", "عنوان", required=True, max_length=200),
        Field("requester", "نام درخواست‌دهنده", required=not auto_pm, max_length=100),
        Field("equipment_id", "تجهیز", "search", required=True, items=equipment_items()),
        Field("department_id", "دپارتمان مسئول", "choice", required=True, items=department_items(),
              empty="— انتخاب کنید —", hint="دپارتمان مسئول انجام این دستور کار را انتخاب کنید."),
        Field("type", "نوع", "choice", items=types, default="CORRECTIVE"),
        Field("priority", "اولویت", "choice", items=PRIORITY_ITEMS, default="MEDIUM"),
        Field("failure", "زمان اعلام خرابی", "datetime"),
        Field("scheduled", "تاریخ و ساعت برنامه‌ریزی", "datetime", required=True, default=now()),
        Field("deadline", "تاریخ سررسید (ددلاین)", "date"),
        Field("description", "توضیحات تعمیر", "multiline"),
        Field("parts_used", "قطعات مصرفی (توضیح)", "multiline", height=60),
        Field("manual_cost", "هزینه دستی (ریال)", "number", minimum=0, default=0,
              hint="عدد را با یا بدون جداکننده بنویسید؛ مثلاً 1,500,000"),
        Field("cost_description", "توضیح هزینه", "multiline", height=60),
    ]
    completion = wo is not None and (_status(wo) in {"FINISH_REQUESTED", "COMPLETED", "APPROVED"}
                                      or getattr(wo, "end_time", None) is not None)
    if completion:
        from database.db import SessionLocal
        from database.personnel_repository import PersonnelRepository
        people = PersonnelRepository(SessionLocal).get_all() or []
        items = []
        for p in people:
            pid = getattr(p, "id", None) if not isinstance(p, dict) else p.get("id")
            name = (getattr(p, "full_name", "") if not isinstance(p, dict) else p.get("full_name")) or ""
            code = (getattr(p, "personnel_code", "") if not isinstance(p, dict) else p.get("personnel_code")) or ""
            if pid is not None and name:
                items.append((f"{code} - {name}" if code else name, int(pid)))
        fields.append(Field("completers", "پرسنل انجام‌دهنده (ویرایش اطلاعات اتمام)", "multi", items=items))
    return fields, completion


def _wo_values(wo):
    parts = getattr(wo, "parts_used", None) or ""
    try:
        json.loads(parts)          # the JSON list of used spare parts is not shown as text
        parts_text, parts_json = "", parts
    except (ValueError, TypeError):
        parts_text, parts_json = parts, None
    return {
        "title": wo.title or "", "requester": getattr(wo, "emergency_reported_by", "") or "",
        "equipment_id": wo.equipment_id, "department_id": wo.department_id,
        "type": _name(wo.type).upper() or "CORRECTIVE", "priority": _name(wo.priority).upper() or "MEDIUM",
        "failure": wo.failure_report_time, "scheduled": wo.scheduled_date, "deadline": wo.deadline,
        "description": wo.description or "", "parts_used": parts_text,
        "manual_cost": float(wo.manual_cost or 0), "cost_description": wo.cost_description or "",
        "completers": [p.id for p in (getattr(wo, "completers", None) or [])],
        "_parts_json": parts_json,
    }


def add(page, _rows):
    fields, _ = _wo_fields()

    def save(v):
        return repo().create_work_order(
            title=v["title"], equipment_id=v["equipment_id"], type_str=v["type"] or "CORRECTIVE",
            priority=v["priority"] or "MEDIUM", technician_id=None, scheduled_date=v["scheduled"],
            description=v["description"] or None, parts_used=v["parts_used"] or None, schedule_id=None,
            failure_report_time=v["failure"], manual_cost=v["manual_cost"] or 0.0,
            cost_description=v["cost_description"] or None, deadline=v["deadline"],
            additional_technician_ids=None, department_id=v["department_id"], requester_name=v["requester"])

    dlg = FormDialog(page, "➕ دستور کار جدید", fields, on_save=save, width=680)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "دستور کار ثبت شد.")
        return True
    return False


def edit(page, rows):
    wo = repo().get_by_id(rows[0]["id"])
    if not wo:
        error(page, "دستور کار یافت نشد.")
        return False
    fields, completion = _wo_fields(wo)
    start = _wo_values(wo)

    def save(v):
        parts = v["parts_used"] or start["_parts_json"] or None
        return repo().update_work_order(
            wo.id, v["title"], v["equipment_id"], v["type"] or "CORRECTIVE", v["priority"] or "MEDIUM",
            technician_id=None, scheduled_date=v["scheduled"], description=v["description"] or None,
            parts_used=parts, failure_report_time=v["failure"], manual_cost=v["manual_cost"] or 0.0,
            cost_description=v["cost_description"] or None, deadline=v["deadline"],
            additional_technician_ids=None, department_id=v["department_id"],
            completion_personnel_ids=sorted(v["completers"]) if completion else None,
            requester_name=v["requester"])

    dlg = FormDialog(page, f"✏️ ویرایش دستور کار {wo.id}", fields, values=start, on_save=save, width=680)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "دستور کار ذخیره شد.")
        return True
    return False


def _same_day_open(equipment_id, title):
    """Open work orders of this machine with the same title made today
    [(id, title, status)] - a second emergency for the same breakdown?"""
    from database.db import SessionLocal
    from database.work_order import WorkOrder, WorkOrderStatus
    from utils.date_helpers import tehran_now
    if not equipment_id or not (title or "").strip():
        return []
    today = tehran_now().replace(hour=0, minute=0, second=0, microsecond=0)
    closed = [WorkOrderStatus.APPROVED, WorkOrderStatus.REJECTED, WorkOrderStatus.COMPLETED]
    s = SessionLocal()
    try:
        rows = (s.query(WorkOrder.id, WorkOrder.title, WorkOrder.status)
                .filter(WorkOrder.equipment_id == equipment_id,
                        WorkOrder.title == title.strip(),
                        WorkOrder.created_at >= today,
                        ~WorkOrder.status.in_(closed))
                .order_by(WorkOrder.id.desc()).all())
        from qt_app.data import STATUS_FA
        return [(i, t, STATUS_FA.get(getattr(st, "name", st), getattr(st, "name", st))) for i, t, st in rows]
    except Exception as exc:
        print("emergency duplicate check:", exc)
        return []
    finally:
        s.close()


def emergency(page, _rows):
    fields = [
        Field("equipment_id", "تجهیز", "search", required=True, items=equipment_items()),
        Field("department_id", "دپارتمان مسئول", "choice", required=True, items=department_items(),
              empty="— انتخاب کنید —"),
        Field("title", "عنوان", required=True, max_length=200),
        Field("description", "شرح", "multiline"),
        Field("priority", "اولویت", "choice", items=PRIORITY_ITEMS, default="URGENT"),
        Field("deadline", "تاریخ سررسید", "date"),
        Field("requester", "نام درخواست‌دهنده", required=True, max_length=100),
    ]

    def save(v):
        from utils.date_helpers import tehran_now
        u = perm.user()
        if not u:
            return False, "کاربر فعلی یافت نشد."
        same = _same_day_open(v["equipment_id"], v["title"])
        if same and not ask(dlg, "امروز برای همین تجهیز یک دستور کار باز با همین عنوان ثبت شده است:\n\n"
                                 + "\n".join(f"• #{i}  {t}  ({s})" for i, t, s in same[:5])
                                 + "\n\nباز هم دستور کار اضطراری جدید ثبت شود؟",
                                 title="دستور کار تکراری؟"):
            return False, "ثبت نشد. اگر همان خرابی است، از دستور کار قبلی استفاده کنید یا عنوان را دقیق‌تر بنویسید."
        return repo().create_work_order(
            title=v["title"], equipment_id=v["equipment_id"], type_str="EMERGENCY",
            priority=v["priority"] or "URGENT", technician_id=None, scheduled_date=tehran_now(),
            description=v["description"] or None, parts_used=None, schedule_id=None,
            operator_id=getattr(u, "id", None), failure_report_time=tehran_now(),
            operator_notes=v["description"] or None, operator_signature=None, manual_cost=0.0,
            cost_description=None, deadline=v["deadline"], additional_technician_ids=None,
            department_id=v["department_id"], requester_name=v["requester"])

    dlg = FormDialog(page, "🚨 دستور کار اضطراری", fields, on_save=save, save_text="🚨  ثبت دستور کار",
                     intro="زمان اعلام خرابی و برنامه‌ریزی، همین لحظه ثبت می‌شود.")
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "دستور کار اضطراری ثبت شد.")
        return True
    return False


# ---------------------------------------------------------------------------
# start / finish
# ---------------------------------------------------------------------------

def pick_time(page, title, default=None, label="زمان"):
    dlg = FormDialog(page, title, [Field("when", label, "datetime", required=True, default=default or now())],
                     save_text="تأیید", width=520)
    if dlg.exec() == QDialog.Accepted:
        return dlg.result_values["when"]
    return None


def start(page, rows):
    from database.db import SessionLocal
    from database.work_order import WorkOrder, WorkOrderStatus
    r = repo()
    ready, skipped = [], []
    for row in rows:
        wo = r.get_by_id(row["id"])
        if not wo:
            skipped.append(f"#{row['id']}: یافت نشد")
        elif wo.status != WorkOrderStatus.PENDING:
            skipped.append(f"#{wo.id}: فقط کارهای «در انتظار» قابل شروع هستند")
        elif not wo.department_id:
            skipped.append(f"#{wo.id}: دپارتمان مسئول مشخص نشده است")
        else:
            ready.append(wo.id)
    if not ready:
        warn(page, "هیچ‌کدام از دستور کارهای انتخاب‌شده قابل شروع نیست.\n\n" + "\n".join(skipped[:8]))
        return False
    title = "زمان شروع کار" if len(ready) == 1 else f"زمان شروع {len(ready)} دستور کار"
    when = pick_time(page, "▶️ " + title, label="زمان شروع")
    if when is None:
        return False
    def step(wo_id):
        ok, msg = r.start_work(wo_id)
        if not ok:
            return False, msg
        s = SessionLocal()
        try:
            obj = s.query(WorkOrder).filter_by(id=wo_id).first()
            if obj:
                obj.start_time = when
                s.commit()
            return True, ""
        except Exception as exc:
            s.rollback()
            return False, str(exc)
        finally:
            s.close()
    done, failures = _bulk(page, "شروع دستور کارها", ready, step, lambda wo_id: f"#{wo_id}")
    report(page, "شروع کار", done, failures, skipped)
    return True


def finish(page, rows):
    from database.work_order import WorkOrderStatus
    r = repo()
    wo = r.get_by_id(rows[0]["id"])
    if not wo:
        error(page, "دستور کار یافت نشد.")
        return False
    if wo.status != WorkOrderStatus.IN_PROGRESS:
        warn(page, "فقط کارهای در حال انجام قابل ارسال هستند.")
        return False
    if not wo.department_id:
        error(page, "دپارتمان مسئول این دستورکار مشخص نشده است.")
        return False
    dlg = FinishDialog(page, r, wo)
    if dlg.exec() != QDialog.Accepted:
        return False
    info(page, dlg.message or "گزارش اتمام ارسال شد.")
    return True


class FinishDialog(QDialog):
    """«ارسال گزارش اتمام کار» (views/parts_selection_dialog.py)."""

    def __init__(self, parent, wo_repo, wo):
        super().__init__(parent)
        from database import work_order_finish as finish_store
        self.repo, self.wo = wo_repo, wo
        self.message = ""
        self.setWindowTitle("ارسال گزارش اتمام کار")
        self.setMinimumSize(720, 640)
        self.finish_enabled = False
        self.finish_info = {}
        try:
            self.finish_enabled = finish_store.available()
            if self.finish_enabled:
                self.finish_info = finish_store.finish_map([wo.id]).get(wo.id) or {}
        except Exception:
            pass
        self.type_name = _name(wo.type).upper()
        self.needs_cause = self.type_name in ("CORRECTIVE", "EMERGENCY")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 14)
        head = QLabel(rtl.t(f"📤 گزارش اتمام دستور کار {wo.id}"))
        head.setObjectName("pageTitle")
        outer.addWidget(head)
        sub = QLabel(rtl.t(f"{wo.title or ''}  ·  {getattr(wo.equipment, 'name', '') or ''}"
                           f"  ·  {getattr(wo.department, 'name', '') or ''}"))
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        outer.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("formBody")
        self.grid = QGridLayout(body)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(8)
        self.grid.setColumnStretch(1, 1)
        self._row = 0
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        # personnel of the work order department
        people = wo_repo.get_personnel_for_finish(wo.id) or []
        items = []
        for p in people:
            pid = p.get("id") if isinstance(p, dict) else getattr(p, "id", None)
            name = str((p.get("full_name") if isinstance(p, dict) else getattr(p, "full_name", "")) or "").strip()
            code = str((p.get("personnel_code") if isinstance(p, dict) else getattr(p, "personnel_code", "")) or "").strip()
            if pid is not None and name:
                items.append((f"{code} - {name}" if code else name, int(pid)))
        self.people_names = dict((v, t) for t, v in items)
        self.people = MultiPick(items, height=140)
        self.people.set([p.id for p in (getattr(wo, "completers", None) or [])])
        self._add("پرسنل انجام‌دهنده *", self.people,
                  "یک یا چند نفر از پرسنل دپارتمان مسئول این دستورکار را انتخاب کنید.")

        self.start = DateTimeEdit(with_now=False)
        self.start.set(wo.start_time)
        self.end = DateTimeEdit()
        self.end.set(now())
        if self.finish_enabled:
            self._add("زمان شروع کار", self.start, "اگر دکمه «شروع» دیر زده شده، زمان واقعی شروع را اینجا اصلاح کنید.")
        self._add("زمان اتمام کار *", self.end)

        self.labor = {}
        if self.finish_enabled:
            self.repair = Line()
            self.repair.setFixedWidth(110)
            self._add("مدت واقعی تعمیر (ساعت:دقیقه)", self.repair,
                      "زمانی که واقعاً روی تعمیر کار شد (بدون شب و انتظار قطعه)؛ مثلاً 2:30")
            self.labor_box = QWidget()
            self.labor_grid = QGridLayout(self.labor_box)
            self.labor_grid.setContentsMargins(0, 0, 0, 0)
            if self.finish_info.get("repair_minutes") is not None:
                self.repair.setText(format_duration(self.finish_info["repair_minutes"]))
            else:
                self._default_repair()
            self.start.changed.connect(self._default_repair)
            self.end.changed.connect(self._default_repair)
            self.repair.editingFinished.connect(self._refresh_labor)
            self._add("ساعت کار هر نفر", self.labor_box, "برای هر نفر انتخاب‌شده، ساعتی که روی این کار گذاشت را بنویسید.")
            self.people.changed.connect(self._refresh_labor)
            self._refresh_labor()
            if self.needs_cause:
                self.cause = Choice([(label, code) for code, label in finish_store.FAILURE_CAUSES],
                                    empty="— انتخاب کنید —")
                self.cause.set(self.finish_info.get("cause") or None)
                self._add("علت خرابی *", self.cause, "اگر معلوم نیست «سایر» را انتخاب کنید.")

        # spare parts used (database/wo_parts.py): what and how much, no stock
        self.parts = None
        try:
            from database import wo_parts
            if wo_parts.available():
                from qt_app.parts_usage import UsedPartsEditor
                self.parts = UsedPartsEditor(self)
                self.parts.set(wo_parts.parts_for(wo.id))
                self._add("قطعات مصرفی", self.parts,
                          "قطعات یدکی که در این کار مصرف شد را با کد یا نام پیدا کنید و مقدار را بنویسید "
                          "(فقط ثبت مصرف است؛ از موجودی انبار کم نمی‌شود).")
        except Exception as exc:          # noqa: BLE001 - the finish report still works without it
            print("parts editor:", exc)
            self.parts = None

        self.cost = NumberEdit(0)
        self.cost.set(int(wo.manual_cost) if wo.manual_cost else 0)
        note = "عدد را با یا بدون جداکننده بنویسید؛ مثلاً 1,500,000"
        parent_note = self._parent_cost_note()
        self._add("هزینه دستی (ریال)", self.cost, note + ("\n" + parent_note if parent_note else ""))
        self.cost_desc = TextBox(60)
        self.cost_desc.set(wo.cost_description or "")
        self._add("توضیح هزینه", self.cost_desc)
        self.delay = NumberEdit(0)
        self.delay.set(0)
        self.delay.setFixedWidth(110)
        self._add("دقیقه تأخیر", self.delay, "اگر تأخیر نداشت 0")
        self.delay_reason = TextBox(50)
        self._add("علت تأخیر", self.delay_reason)
        self.notes = TextBox(110)
        self.notes.set(self.finish_info.get("notes") or "")
        self._add("شرح اقدامات انجام‌شده", self.notes,
                  "شرح اصلی مشکل دستور کار تغییر نمی‌کند؛ این متن جداگانه ذخیره می‌شود."
                  if self.finish_enabled else "")
        self.grid.setRowStretch(self._row, 1)

        self.error_label = QLabel("")
        self.error_label.setObjectName("formError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        outer.addWidget(self.error_label)
        buttons = QHBoxLayout()
        send = QPushButton("📤  ارسال گزارش اتمام")
        send.setObjectName("primary")
        send.setMinimumHeight(42)
        send.setMinimumWidth(190)
        send.clicked.connect(self._submit)
        cancel = QPushButton("انصراف")
        cancel.setMinimumHeight(42)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(send)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        outer.addLayout(buttons)
        self.resize(760, 820)

    # ------------------------------------------------------------------
    def _add(self, label, widget, hint=""):
        lab = QLabel(label + ":")
        lab.setObjectName("formLabel")
        lab.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignTop)
        lab.setContentsMargins(0, 6, 0, 0)
        self.grid.addWidget(lab, self._row, 0)
        self.grid.addWidget(widget, self._row, 1)
        self._row += 1
        if hint:
            h = QLabel(rtl.t(hint))
            h.setObjectName("muted")
            h.setWordWrap(True)
            self.grid.addWidget(h, self._row, 1)
            self._row += 1

    def _parent_cost_note(self):
        parent_id = getattr(self.wo, "parent_work_order_id", None)
        if not parent_id:
            return ""
        try:
            parent = self.repo.get_by_id(parent_id)
            cost = float(getattr(parent, "manual_cost", 0) or 0)
        except Exception:
            return ""
        if cost <= 0:
            return ""
        return (f"هزینه {int(cost):,} ریال قبلاً در دستور کار #{parent_id} (رد شده) ثبت شده است. "
                "اینجا فقط هزینه اضافه همین بار را بنویسید.")

    def _default_repair(self):
        if self.finish_info.get("repair_minutes") is not None:
            return
        try:
            s, e = self.start.value(), self.end.value()
        except ValueError:
            return
        if s and e and e >= s and (e - s).total_seconds() <= 12 * 3600:
            self.repair.setText(format_duration((e - s).total_seconds() / 60))
            self._refresh_labor()

    def _refresh_labor(self):
        old = {pid: w.text() for pid, w in self.labor.items()}
        while self.labor_grid.count():
            item = self.labor_grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.labor = {}
        saved = self.finish_info.get("labor") or {}
        default = ""
        try:
            minutes = parse_duration_minutes(self.repair.text())
            if minutes:
                default = f"{minutes / 60:.2f}".rstrip("0").rstrip(".")
        except ValueError:
            pass
        chosen = self.people.value()
        if not chosen:
            hint = QLabel("ابتدا پرسنل را از فهرست بالا انتخاب کنید.")
            hint.setObjectName("muted")
            self.labor_grid.addWidget(hint, 0, 0)
            return
        previous_default = getattr(self, "_labor_default", None)
        self._labor_default = default
        for r, pid in enumerate(chosen):
            value = old.get(pid)
            if value is not None and value == previous_default:
                value = None                  # not typed by the person: follow the repair time
            if value is None:
                value = f"{saved[pid]:g}" if pid in saved else default
            edit = Line()
            edit.setFixedWidth(90)
            edit.setText(value)
            self.labor[pid] = edit
            self.labor_grid.addWidget(QLabel(self.people_names.get(pid, str(pid))), r, 0)
            self.labor_grid.addWidget(edit, r, 1)
            self.labor_grid.addWidget(QLabel("ساعت"), r, 2)
        self.labor_grid.setColumnStretch(3, 1)

    def _bad(self, widget, message):
        self.error_label.setText("⚠  " + rtl.t(message))
        self.error_label.show()
        target = widget.focus_widget() if hasattr(widget, "focus_widget") else widget
        target.setFocus()

    def _submit(self):
        ids = self.people.value()
        if not ids:
            return self._bad(self.people, "لطفاً حداقل یک پرسنل انجام‌دهنده را از فهرست دپارتمان مسئول انتخاب کنید.")
        try:
            end_time = self.end.value()
        except ValueError:
            return self._bad(self.end, "زمان اتمام را کامل و درست بنویسید (مثل 1404/08/25 و 14:30).")
        if end_time is None:
            return self._bad(self.end, "زمان اتمام کار را وارد کنید.")
        try:
            manual_cost = parse_number(self.cost.text())
            if manual_cost < 0:
                raise ValueError
        except (TypeError, ValueError):
            return self._bad(self.cost, "مبلغ هزینه نامعتبر است. فقط عدد بنویسید؛ مثلاً 1,500,000")
        try:
            delay = parse_number(self.delay.text())
            if delay < 0 or delay != int(delay):
                raise ValueError
            delay = int(delay)
        except (TypeError, ValueError):
            return self._bad(self.delay, "دقیقه تأخیر باید عدد صحیح باشد (اگر تأخیر نداشت 0).")
        start_time = labor = cause = repair_minutes = None
        if self.finish_enabled:
            try:
                start_time = self.start.value()
            except ValueError:
                return self._bad(self.start, "زمان شروع را کامل و درست بنویسید.")
            if start_time is not None and start_time == self.wo.start_time:
                start_time = None             # unchanged
            if start_time and start_time > end_time:
                return self._bad(self.start, "زمان شروع نمی‌تواند بعد از زمان اتمام باشد.")
            try:
                repair_minutes = parse_duration_minutes(self.repair.text())
            except (TypeError, ValueError):
                return self._bad(self.repair, "مدت تعمیر را مثل 2:30 (ساعت:دقیقه) یا 2.5 (ساعت) بنویسید.")
            labor = {}
            for pid in ids:
                edit = self.labor.get(pid)
                if edit is None:
                    continue
                try:
                    hours = parse_number(edit.text())
                    if hours < 0 or hours > 336:
                        raise ValueError
                except (TypeError, ValueError):
                    return self._bad(edit, "ساعت کار هر نفر باید عدد باشد؛ مثلاً 2 یا 1.5")
                labor[pid] = hours
            if self.needs_cause:
                cause = self.cause.value()
                if not cause:
                    return self._bad(self.cause, "علت خرابی را انتخاب کنید (اگر معلوم نیست «سایر»).")
        parts_clean = None
        if self.parts is not None:
            from database import wo_parts
            try:
                parts_clean = wo_parts.check(self.parts.value())
            except wo_parts.PartsError as exc:
                return self._bad(self.parts, f"قطعات مصرفی: {exc}")
        used_parts = None
        try:
            parsed = json.loads(self.wo.parts_used) if self.wo.parts_used else None
            if isinstance(parsed, list):
                used_parts = [{"part_id": p["part_id"], "quantity": p["quantity"]} for p in parsed]
        except (ValueError, TypeError, KeyError):
            used_parts = None
        with busy():
            ok, msg = self.repo.request_finish(
                self.wo.id, personnel_id=ids[0], personnel_ids=ids, end_time=end_time,
                used_parts_list=used_parts or [], manual_cost=manual_cost,
                cost_description=self.cost_desc.value() or None,
                technician_notes=self.notes.value() or None,
                start_time=start_time, labor_hours=labor, failure_cause=cause,
                repair_minutes=repair_minutes, delay_minutes=delay,
                delay_reason=self.delay_reason.value() or None)
        if not ok:
            return self._bad(self.notes, msg or "ارسال نشد.")
        if parts_clean is not None:
            from database import wo_parts
            try:
                wo_parts.save_for(self.wo.id, parts_clean, perm.user_dict().get("full_name") or "")
                if parts_clean:
                    msg = (msg or "") + f"\n{len(parts_clean)} قطعه مصرفی ثبت شد."
            except Exception as exc:          # noqa: BLE001
                msg = ((msg or "") + "\n\n⚠ گزارش اتمام ارسال شد ولی قطعات مصرفی ذخیره نشد؛ از «🔩 قطعات مصرفی» "
                       f"دوباره ثبت کنید.\n{exc}")
        self.message = msg
        self.accept()


# ---------------------------------------------------------------------------
# approvals
# ---------------------------------------------------------------------------

def approve_creation(page, rows):
    from database.work_order import WorkOrderStatus
    r = repo()
    ids = [row["id"] for row in rows]
    if len(ids) > 1 and not ask(page, f"ایجاد {len(ids)} دستور کار تأیید شود؟\n\n"
                                + "\n".join(f"• #{row['id']} {row.get('title', '')}" for row in rows[:8]),
                                title="تأیید ایجاد گروهی"):
        return False
    skipped = []
    uid = perm.user_dict()["id"]

    def step(wo_id):
        wo = r.get_by_id(wo_id)
        if wo and wo.status != WorkOrderStatus.PENDING_APPROVAL:
            skipped.append(f"#{wo_id}: در انتظار تأیید نیست")
            return None
        return r.approve_creation(wo_id, uid)
    done, failures = _bulk(page, "تأیید ایجاد دستور کارها", ids, step, lambda wo_id: f"#{wo_id}")
    if len(ids) == 1 and not skipped:
        if done:
            info(page, "ایجاد دستور کار تأیید شد.")
        else:
            error(page, failures[0].split(": ", 1)[-1])
        return True
    report(page, "تأیید ایجاد", done, failures, skipped)
    return True


def approve(page, rows):
    from database.work_order import WorkOrderStatus
    r = repo()
    ready, skipped = [], []
    for row in rows:
        wo = r.get_by_id(row["id"])
        if not wo:
            skipped.append(f"#{row['id']}: یافت نشد")
        elif wo.status != WorkOrderStatus.FINISH_REQUESTED:
            skipped.append(f"#{wo.id}: فقط کارهای «درخواست اتمام» قابل تأیید هستند")
        else:
            ready.append(row)
    if not ready:
        warn(page, "هیچ‌کدام از دستور کارهای انتخاب‌شده قابل تأیید نهایی نیست.\n\n" + "\n".join(skipped[:8]))
        return False
    text = ("آیا از تأیید این کار اطمینان دارید؟" if len(ready) == 1 else
            f"تأیید نهایی {len(ready)} دستور کار انجام شود؟\n\n"
            + "\n".join(f"• #{row['id']} {row.get('title', '')}" for row in ready[:8]))
    if not ask(page, text, title="تأیید نهایی"):
        return False
    uid = perm.user_dict()["id"]
    done, failures = _bulk(page, "تأیید نهایی دستور کارها", ready, lambda row: r.approve(row["id"], uid),
                           lambda row: f"#{row['id']}")
    report(page, "تأیید نهایی", done, failures, skipped)
    return True


def reject(page, rows):
    dlg = FormDialog(page, "❌ رد اتمام", [Field("notes", "دلیل رد درخواست", "multiline")],
                     save_text="❌  رد درخواست", width=540,
                     intro="یک نسخه «(اصلاحی)» از این دستور کار برای انجام دوباره ساخته می‌شود.")
    if dlg.exec() != QDialog.Accepted:
        return False
    with busy():
        ok, msg = repo().reject_finish(rows[0]["id"], perm.user_dict()["id"], dlg.result_values["notes"] or "")
    (info if ok else error)(page, msg)
    return ok


def change_status(page, rows):
    r = repo()
    wo = r.get_by_id(rows[0]["id"])
    if not wo:
        error(page, "دستور کار یافت نشد.")
        return False
    options = r.backward_status_options(wo.status)
    if not options:
        info(page, "برای این وضعیت، مرحله قبلی قابل بازگردانی وجود ندارد.", title="تغییر وضعیت")
        return False
    current = r.status_label(wo.status)
    items = [(r.status_label(o), o) for o in options]
    dlg = FormDialog(page, "🔁 تغییر وضعیت دستور کار", [
        Field("now", "وضعیت فعلی", "info", default=current),
        Field("target", "بازگردانی به مرحله", "choice", required=True, items=items, empty="— انتخاب کنید —"),
        Field("reason", "دلیل", "multiline", height=70),
    ], save_text="ادامه", width=540)
    if dlg.exec() != QDialog.Accepted:
        return False
    target = dlg.result_values["target"]
    if not ask(page, f"وضعیت «{current}» به «{r.status_label(target)}» بازگردانده شود؟\n\n"
                     "اطلاعات وابسته به مرحله نیز همگام خواهد شد.", title="تأیید تغییر مرحله"):
        return False
    with busy():
        ok, msg = r.change_status(wo.id, target, changed_by_user_id=perm.user_dict()["id"],
                                  reason=dlg.result_values["reason"] or "")
    (info if ok else error)(page, msg)
    return ok


def delete(page, rows):
    names = "\n".join(f"• #{row['id']} {row.get('title', '')}" for row in rows[:10])
    more = f"\n… و {len(rows) - 10} مورد دیگر" if len(rows) > 10 else ""
    if not ask(page, f"{len(rows)} دستور کار حذف شود؟\n\n{names}{more}\n\nاین کار قابل بازگشت نیست.",
               title="حذف", yes="حذف", danger=True):
        return False
    r = repo()
    done, failures = _bulk(page, "حذف دستور کارها", rows, lambda row: r.delete(row["id"]),
                           lambda row: f"#{row['id']}")
    report(page, "حذف", done, failures)
    return True


# ---------------------------------------------------------------------------
# PM work orders
# ---------------------------------------------------------------------------

_PM_LOCK = threading.Lock()


def generate_pm(page, _rows):
    from database.db import SessionLocal
    from services.pm_service import PMService
    if not _PM_LOCK.acquire(blocking=False):
        info(page, "تولید PM در حال انجام است؛ چند لحظه بعد دوباره امتحان کنید.")
        return False
    from qt_app.progress import run_task
    try:
        status, value = run_task(page, "تولید دستور کارهای PM",
                                 lambda: PMService(SessionLocal).generate_due_work_orders(days_ahead=1),
                                 message="دستور کارهای PM سررسیدشده در حال ساخته شدن هستند…",
                                 cancellable=False)
    finally:
        _PM_LOCK.release()
    if status != "done":
        error(page, f"تولید PM انجام نشد:\n{value}")
        return True
    created, skipped, errors = value
    text = f"✅ {created} دستور کار ایجاد شد.\n"
    if skipped:
        text += f"⏭️ {skipped} مورد تکراری بود.\n"
    if errors:
        text += "\n".join(errors[:5])
    info(page, text, title="نتیجه تولید PM")
    return True


def auto_generate_pm():
    """When the page opens (managers): create the due PM work orders quietly. -> created count."""
    if not can_approve() or not _PM_LOCK.acquire(blocking=False):
        return 0
    try:
        from database.db import SessionLocal
        from services.pm_service import PMService
        created, _skipped, errors = PMService(SessionLocal).generate_due_work_orders(days_ahead=1)
        for e in errors or []:
            print("Auto PM generation:", e)
        return created
    except Exception as exc:
        print("Auto PM generation failed:", exc)
        return 0
    finally:
        _PM_LOCK.release()


# ---------------------------------------------------------------------------
# exports (same files as the current program)
# ---------------------------------------------------------------------------

def _objects(rows):
    ids = [row["id"] for row in rows]
    objs = list(repo().get_by_ids(ids))
    order = {i: n for n, i in enumerate(ids)}
    return sorted(objs, key=lambda w: order.get(w.id, 0))


def export_excel(rows, path):
    from services.export_service import export_work_orders_excel
    return export_work_orders_excel(_objects(rows), path)


def export_pdf(rows, path):
    from services.pdf_service import export_work_orders_pdf
    return export_work_orders_pdf(_objects(rows), path)
