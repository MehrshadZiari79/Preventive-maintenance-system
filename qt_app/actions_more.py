"""
Actions of: درخواست تعمیرات، تجهیزات، برنامه PM، قطعات یدکی.

Each one does what the Tk page does (views/repair_request_view.py,
equipment_view.py / equipment_dialog.py, pm_view.py / pm_dialog.py,
spare_parts_view.py) through the same repositories / services.
"""

from __future__ import annotations

import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.forms import (Choice, Field, FormDialog, NumberEdit, ask, error, info, jalali,
                          now, today, warn)
from qt_app.wo_actions import department_items, equipment_items


def _session():
    from database.db import SessionLocal
    return SessionLocal


def _bulk_report(page, verb, noun, done, failures):
    lines = []
    if done:
        lines.append(f"✅ {verb} برای {done} {noun} انجام شد.")
    if failures:
        lines.append("\nانجام نشد:")
        lines += [f"• {x}" for x in failures[:10]]
    (info if done and not failures else warn)(page, "\n".join(lines) or "کاری انجام نشد.")


def _bulk(page, title, rows, step, label):
    """step(row) -> (ok, message) for every row behind a wait window with «توقف».
    -> (done count, failure lines)."""
    from qt_app.progress import bulk, stop_note
    outcomes, left = bulk(page, title, rows, step, describe=label)
    failures = [f"{label(r)}: {msg}" for r, ok, msg in outcomes if not ok]
    if left:
        failures.insert(0, stop_note(left))
    return sum(1 for _r, ok, _m in outcomes if ok), failures


def _confirm_delete(page, noun, rows, label, warning="این کار قابل بازگشت نیست."):
    names = "\n".join(f"• {label(r)}" for r in rows[:10])
    more = f"\n… و {len(rows) - 10} مورد دیگر" if len(rows) > 10 else ""
    return ask(page, f"{len(rows)} {noun} حذف شود؟\n\n{names}{more}\n\n{warning}",
               title="تأیید حذف", yes="حذف", danger=True)


def _people_items(people):
    items = []
    for p in people or []:
        get = (lambda k: p.get(k)) if isinstance(p, dict) else (lambda k: getattr(p, k, None))
        pid, name, code = get("id"), str(get("full_name") or "").strip(), str(get("personnel_code") or "").strip()
        if pid is not None and name:
            items.append((f"{code} - {name}" if code else name, int(pid)))
    return items


# ===========================================================================
# repair requests
# ===========================================================================

def rr_repo():
    from database.repair_request_repository import RepairRequestRepository
    return RepairRequestRepository(_session())


def rr_can_write():
    return perm.allows(perm.ALL_ROLES, "repair_request", "write")


def rr_can_delete():
    return perm.allows(perm.MANAGERS, "repair_request", "delete")


def _rr_fields():
    return [
        Field("requesting_unit", "واحد متقاضی", required=True, max_length=200),
        Field("equipment_name", "دستگاه / وسیله", "suggest", required=True, items=equipment_items(),
              hint="از فهرست انتخاب کنید یا نام دستگاه را بنویسید."),
        Field("department_id", "دپارتمان انجام‌دهنده", "choice", required=True,
              items=[(d.name, d.id) for d in rr_repo().get_departments() or []], empty="— انتخاب کنید —",
              hint="در زمان ثبت درخواست فقط دپارتمان انتخاب می‌شود؛ پرسنل هنگام اتمام کار انتخاب می‌شوند."),
        Field("requester_name", "نام درخواست‌دهنده", required=True, max_length=100),
        Field("operator_name", "اپراتور", max_length=100),
        Field("breakdown", "تاریخ و ساعت اعلام خرابی", "datetime", required=True, default=now()),
        Field("description", "شرح درخواست", "multiline"),
    ]


def rr_new(page, _rows):
    def save(v):
        ok, msg, _rec = rr_repo().create(
            requesting_unit=v["requesting_unit"], equipment_name=v["equipment_name"],
            breakdown_datetime=v["breakdown"], operator_name=v["operator_name"],
            requester_name=v["requester_name"], request_description=v["description"] or None,
            created_by_user_id=perm.user_dict()["id"], department_id=v["department_id"])
        return ok, msg

    dlg = FormDialog(page, "📄 ثبت درخواست تعمیرات", _rr_fields(), on_save=save)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "درخواست تعمیرات ثبت شد.")
        return True
    return False


def rr_edit(page, rows):
    repo = rr_repo()
    rec = repo.get_by_id(rows[0]["id"])
    if not rec:
        error(page, "رکورد موردنظر پیدا نشد.")
        return False
    c = getattr(rec, "completion", None)
    fields = _rr_fields()
    values = {"requesting_unit": rec.requesting_unit, "equipment_name": rec.equipment_name,
              "department_id": rec.department_id, "requester_name": rec.requester_name,
              "operator_name": rec.operator_name, "breakdown": rec.breakdown_datetime,
              "description": rec.request_description}
    if c is not None:
        fields += [
            Field("people", "پرسنل انجام‌دهنده", "multi", required=True,
                  items=_people_items(repo.get_personnel_for_department(rec.department_id) if rec.department_id else [])),
            Field("completion", "تاریخ و ساعت اتمام", "datetime", required=True),
            Field("cost", "هزینه", "number", minimum=0),
            Field("cost_description", "توضیح هزینه", "multiline", height=50),
            Field("delay", "تأخیر (دقیقه)", "int", minimum=0),
            Field("delay_reason", "علت تأخیر", "multiline", height=50),
            Field("notes", "شرح اقدامات", "multiline"),
        ]
        values.update({"people": [p.id for p in (c.personnel or [])], "completion": c.completion_datetime,
                       "cost": float(c.manual_cost or 0), "cost_description": c.cost_description,
                       "delay": c.delay_minutes or 0, "delay_reason": c.delay_reason, "notes": c.finish_notes})

    def save(v):
        completion = None
        if c is not None:
            completion = {
                "personnel_ids": sorted(v["people"]), "completion_datetime": v["completion"],
                "finish_notes": v["notes"] or None, "manual_cost": v["cost"] or 0.0,
                "cost_description": v["cost_description"] or None, "delay_minutes": v["delay"] or 0,
                "delay_reason": v["delay_reason"] or None,
            }
        return repo.update_full(
            document_id=rec.id, requesting_unit=v["requesting_unit"], equipment_name=v["equipment_name"],
            breakdown_datetime=v["breakdown"], operator_name=v["operator_name"],
            requester_name=v["requester_name"], request_description=v["description"] or None,
            department_id=v["department_id"], completion=completion)

    dlg = FormDialog(page, f"✏️ ویرایش کامل درخواست تعمیرات {rec.id}", fields, values=values, on_save=save)
    if c is not None:
        dep, people = dlg.widget("department_id"), dlg.widget("people")
        dep.currentIndexChanged.connect(lambda _i: people.set_items(
            _people_items(repo.get_personnel_for_department(dep.currentData()) if dep.currentData() else [])))
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def rr_finish(page, rows):
    repo = rr_repo()
    rec = repo.get_by_id(rows[0]["id"])
    if not rec:
        error(page, "رکورد موردنظر پیدا نشد.")
        return False
    if getattr(rec, "completion", None) is not None:
        warn(page, "این درخواست قبلاً انجام‌شده ثبت شده است. برای تغییر اطلاعات اتمام از «ویرایش کامل» استفاده کنید.")
        return False
    if not rec.department_id:
        warn(page, "این درخواست هنوز دپارتمان انجام‌دهنده ندارد. ابتدا آن را ویرایش و دپارتمان را انتخاب کنید.")
        return False
    fields = [
        Field("people", "پرسنل انجام‌دهنده", "multi", required=True,
              items=_people_items(repo.get_personnel_for_finish(rec.id))),
        Field("completion", "تاریخ و ساعت اتمام", "datetime", required=True, default=now()),
        Field("cost", "هزینه", "number", minimum=0, default=0),
        Field("cost_description", "توضیح هزینه", "multiline", height=50),
        Field("delay", "تأخیر (دقیقه)", "int", minimum=0, default=0),
        Field("delay_reason", "علت تأخیر", "multiline", height=50),
        Field("notes", "شرح اقدامات انجام‌شده", "multiline"),
    ]

    def save(v):
        ok, msg, _c = repo.request_finish(
            rec.id, personnel_ids=v["people"], completion_datetime=v["completion"],
            finish_notes=v["notes"] or None, manual_cost=v["cost"] or 0.0,
            cost_description=v["cost_description"] or None, delay_minutes=v["delay"] or 0,
            delay_reason=v["delay_reason"] or None, completed_by_user_id=perm.user_dict()["id"])
        return ok, msg

    dlg = FormDialog(page, f"✅ ثبت اتمام کار درخواست {rec.id}", fields, on_save=save,
                     intro=f"{rec.equipment_name or ''} · {rec.requesting_unit or ''}")
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "اتمام کار ثبت شد.")
        return True
    return False


def rr_delete(page, rows):
    if not _confirm_delete(page, "درخواست تعمیرات", rows, lambda r: f"#{r['id']} {r.get('equipment', '')}",
                           "اطلاعات اتمام کار این درخواست‌ها هم حذف می‌شود."):
        return False
    repo = rr_repo()
    done, failures = _bulk(page, "حذف درخواست‌های تعمیرات", rows, lambda r: repo.delete(r["id"]),
                           lambda r: f"#{r['id']}")
    _bulk_report(page, "حذف", "درخواست تعمیرات", done, failures)
    return True


def _rr_objects(rows):
    ids = {r["id"] for r in rows}
    order = {r["id"]: n for n, r in enumerate(rows)}
    return with_codes(sorted([r for r in rr_repo().get_all() if r.id in ids], key=lambda r: order.get(r.id, 0)))


def with_codes(requests):
    """Repair requests keep their machine as text: add the equipment code
    (record.equipment_code) for the Excel / PDF forms."""
    from database.db import SessionLocal
    from qt_app.sections import machine_codes
    s = SessionLocal()
    try:
        codes = machine_codes(s, [getattr(r, "equipment_name", "") for r in requests])
    except Exception:
        codes = {}
    finally:
        s.close()
    for r in requests:
        try:
            r.equipment_code = codes.get((getattr(r, "equipment_name", "") or "").strip(), "")
        except Exception:
            pass
    return requests


def rr_excel(rows, path):
    from services.export_service import export_repair_requests_excel
    return export_repair_requests_excel(_rr_objects(rows), path)


def rr_pdf(rows, path):
    from services.pdf_service import export_repair_requests_pdf
    return export_repair_requests_pdf(_rr_objects(rows), path)


# ===========================================================================
# equipment
# ===========================================================================

EQ_STATUS_ITEMS = [("عملیاتی", "operational"), ("در تعمیر", "maintenance"), ("خراب", "breakdown"),
                   ("غیرفعال", "inactive")]
EQ_NUMBERS = [("length", "طول (متر)"), ("width", "عرض (متر)"), ("height", "ارتفاع (متر)"),
              ("diameter", "قطر (متر)"), ("volume", "حجم (متر³)")]
WEIGHT_HINT = "متن آزاد؛ برای دستگاه چندتکه وزن هر تکه را جدا بنویسید (مثال: بدنه ۱۲۰۰ کیلو، موتور ۳۵۰ کیلو)"


def eq_repo():
    from database.equipment_repository import EquipmentRepository
    return EquipmentRepository(_session())


def eq_can_edit():
    return perm.allows(("admin", "manager", "technician"), "equipment", "write")


def eq_can_lists():
    return perm.allows(perm.MANAGERS, "equipment", "delete")


def eq_can_delete():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("equipment", "delete"))
    except Exception:
        return False


def _eq_fields():
    repo = eq_repo()
    fields = [
        Field("code", "کد تجهیز", required=True, max_length=50),
        Field("name", "نام تجهیز", required=True, max_length=200),
        Field("category", "دسته‌بندی", "suggest", required=True, items=[(c, c) for c in repo.get_categories()]),
        Field("location", "موقعیت", "suggest", required=True, items=[(c, c) for c in repo.get_locations()]),
        Field("status", "وضعیت", "choice", required=True, items=EQ_STATUS_ITEMS, default="operational"),
        Field("manufacturer", "سازنده", max_length=100),
        Field("model", "مدل", max_length=100),
        Field("serial_number", "شماره سریال", max_length=100),
        Field("installation_date", "تاریخ نصب", "date"),
    ]
    fields += [Field(k, label, "number", minimum=0) for k, label in EQ_NUMBERS]
    fields += [Field("weight", "وزن", "multiline", height=48, hint=WEIGHT_HINT)]
    fields += [Field("specifications", "مشخصات فنی", "multiline", height=70),
               Field("notes", "یادداشت", "multiline", height=60)]
    return fields


def _eq_save_args(v):
    return (v["code"], v["name"], v["category"], v["manufacturer"], v["model"], v["serial_number"],
            v["location"], v["installation_date"], v["status"], v["specifications"], v["notes"])


def _weight(v):
    """The weight text (a longer text is refused by the repository with a message)."""
    return str(v.get("weight") or "").strip()


def eq_add(page, _rows):
    def save(v):
        return eq_repo().create_equipment(*_eq_save_args(v), weight=_weight(v),
                                          **{k: v[k] for k, _ in EQ_NUMBERS})

    dlg = FormDialog(page, "➕ تجهیز جدید", _eq_fields(), on_save=save, width=640)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "تجهیز ثبت شد.")
        return True
    return False


def eq_edit(page, rows):
    e = eq_repo().get_equipment_by_id(rows[0]["id"])
    if not e:
        error(page, "تجهیز یافت نشد.")
        return False
    values = dict(e)
    if isinstance(values.get("installation_date"), str):
        import datetime as dt
        try:
            values["installation_date"] = dt.date.fromisoformat(values["installation_date"][:10])
        except ValueError:
            values["installation_date"] = None

    def save(v):
        return eq_repo().update_equipment(e["id"], *_eq_save_args(v), weight=_weight(v),
                                          **{k: v[k] for k, _ in EQ_NUMBERS})

    dlg = FormDialog(page, f"✏️ ویرایش تجهیز {e.get('name', '')}", _eq_fields(), values=values,
                     on_save=save, width=640)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def eq_status(page, rows):
    e = eq_repo().get_equipment_by_id(rows[0]["id"])
    if not e:
        return False
    dlg = FormDialog(page, "🔄 تغییر وضعیت تجهیز", [
        Field("name", "تجهیز", "info", default=e.get("name")),
        Field("status", "وضعیت جدید", "choice", required=True, items=EQ_STATUS_ITEMS, default=e.get("status")),
    ], on_save=lambda v: eq_repo().update_status(e["id"], v["status"]), width=460)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "وضعیت تغییر کرد.")
        return True
    return False


def eq_delete(page, rows):
    repo = eq_repo()
    if len(rows) == 1:
        r = rows[0]
        if not ask(page, f"آیا از حذف تجهیز «{r.get('name', '')}» اطمینان دارید؟\n\n"
                         "تجهیزی که سابقه (دستورکار، بازرسی، ساعت کار) دارد حذف نمی‌شود "
                         "و می‌توانید آن را غیرفعال کنید.", title="تأیید حذف", yes="حذف", danger=True):
            return False
        ok, msg = repo.delete_equipment(r["id"])
        if ok:
            info(page, msg)
        elif "غیرفعال" in msg and r.get("_status") != "inactive":
            if ask(page, msg + "\n\nوضعیت تجهیز الان «غیرفعال» شود؟", title="حذف ممکن نیست"):
                ok2, msg2 = repo.update_status(r["id"], "inactive")
                if not ok2:
                    error(page, msg2)
        else:
            error(page, msg)
        return True
    if not _confirm_delete(page, "تجهیز", rows, lambda r: f"{r.get('code', '')} {r.get('name', '')}"):
        return False
    done, failures = _bulk(page, "حذف تجهیزات", rows, lambda r: repo.delete_equipment(r["id"]),
                           lambda r: f"{r.get('name', '')}")
    _bulk_report(page, "حذف", "تجهیز", done, failures)
    return True


class NameListDialog(QDialog):
    """«مدیریت دسته‌بندی‌ها / موقعیت‌ها»: rename or delete names that are not used."""

    def __init__(self, parent, title, load, rename, delete, is_used, noun):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(460, 480)
        self.load_names, self.rename, self.delete, self.is_used, self.noun = load, rename, delete, is_used, noun
        col = QVBoxLayout(self)
        head = QLabel(title)
        head.setObjectName("pageTitle")
        col.addWidget(head)
        self.list = QListWidget()
        col.addWidget(self.list, 1)
        row = QHBoxLayout()
        b1 = QPushButton("✏️ تغییر نام")
        b1.clicked.connect(self._rename)
        b2 = QPushButton("🗑️ حذف")
        b2.setObjectName("dangerSoft")
        b2.clicked.connect(self._delete)
        b3 = QPushButton("بستن")
        b3.clicked.connect(self.accept)
        row.addWidget(b1)
        row.addWidget(b2)
        row.addStretch(1)
        row.addWidget(b3)
        col.addLayout(row)
        self._fill()

    def _fill(self):
        self.list.clear()
        self.list.addItems([n for n in self.load_names() if n])

    def _current(self):
        item = self.list.currentItem()
        if not item:
            warn(self, f"لطفاً یک {self.noun} را انتخاب کنید.")
            return None
        return item.text()

    def _rename(self):
        old = self._current()
        if not old:
            return
        dlg = FormDialog(self, f"تغییر نام {self.noun}", [Field("name", "نام جدید", required=True, default=old)],
                         on_save=lambda v: self.rename(old, v["name"]), width=420)
        if dlg.exec() == QDialog.Accepted:
            info(self, dlg.result_message or "انجام شد.")
            self._fill()

    def _delete(self):
        name = self._current()
        if not name:
            return
        if self.is_used(name):
            error(self, f"{self.noun} «{name}» در حال استفاده است و قابل حذف نیست.")
            return
        if not ask(self, f"آیا از حذف {self.noun} «{name}» اطمینان دارید؟", yes="حذف", danger=True):
            return
        ok, msg = self.delete(name)
        (info if ok else error)(self, msg)
        self._fill()


def eq_categories(page, _rows):
    repo = eq_repo()
    NameListDialog(page, "مدیریت دسته‌بندی‌ها", repo.get_categories, repo.rename_category,
                   repo.delete_category, repo.is_category_used, "دسته‌بندی").exec()
    return True


def eq_locations(page, _rows):
    repo = eq_repo()
    NameListDialog(page, "مدیریت موقعیت‌ها", repo.get_locations, repo.rename_location,
                   repo.delete_location, repo.is_location_used, "موقعیت").exec()
    return True


def _eq_objects(rows):
    ids = {r["id"] for r in rows}
    order = {r["id"]: n for n, r in enumerate(rows)}
    return sorted([e for e in eq_repo().get_all_equipment() if e.get("id") in ids],
                  key=lambda e: order.get(e.get("id"), 0))


def eq_excel(rows, path):
    from services.export_service import export_equipment_excel
    return export_equipment_excel(_eq_objects(rows), path)


# ===========================================================================
# PM schedules
# ===========================================================================

FREQ_ITEMS = [("روزانه", "daily"), ("هفتگی", "weekly"), ("ماهانه", "monthly"), ("سه‌ماهه", "quarterly"),
              ("شش‌ماهه", "biannual"), ("سالانه", "annual"), ("سفارشی", "custom")]
FREQ_DAYS = {"daily": 1, "weekly": 7, "monthly": 30, "quarterly": 90, "biannual": 180, "annual": 365}


def pm_repo():
    from database.pm_repository import PMRepository
    return PMRepository(_session())


def pm_can_write():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("pm_schedule", "write"))
    except Exception:
        return False


def pm_can_delete():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("pm_schedule", "delete"))
    except Exception:
        return False


def _meter_available():
    try:
        from database import pm_meter
        return pm_meter.available()
    except Exception:
        return False


def part_items():
    from database.spare_parts_repository import SparePartsRepository
    return [(f"{p.part_number} - {p.name}", p.id) for p in SparePartsRepository(_session()).get_all()]


class PartsEditor(QWidget):
    """Spare parts with quantity (stored as JSON [{part_id, quantity}])."""

    def __init__(self, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.items = part_items()
        self.names = dict((v, t) for t, v in self.items)
        self.pick = Choice(self.items, search=True)
        # the list was as wide as the longest part name and made the PM form
        # wider than its window (its fields were cut on the left)
        from qt_app.widgets import compact_combo
        compact_combo(self.pick, 12)
        self.pick.setMinimumWidth(140)
        self.qty = NumberEdit(0)
        self.qty.setFixedWidth(70)
        self.qty.setText("1")
        add = QPushButton("➕ افزودن")
        add.setToolTip("افزودن قطعه به فهرست")
        add.clicked.connect(self._add)
        row.addWidget(self.pick, 1)
        row.addWidget(QLabel("تعداد"))
        row.addWidget(self.qty)
        row.addWidget(add)
        col.addLayout(row)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["قطعه", "تعداد"])
        from qt_app import columns
        columns.fit(self.table, stretch=0)
        self.table.verticalHeader().setVisible(False)
        self.table.setMaximumHeight(130)
        col.addWidget(self.table)
        rm = QPushButton("🗑️ حذف قطعه انتخاب‌شده")
        rm.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()) if self.table.currentRow() >= 0 else None)
        col.addWidget(rm, 0, Qt.AlignRight | Qt.AlignAbsolute)
        self.parts = []

    def _add(self):
        try:
            pid = self.pick.value()
            qty = self.qty.value() or 1
        except ValueError:
            warn(self, "قطعه را از فهرست انتخاب کنید و تعداد را عدد صحیح بنویسید.")
            return
        if pid is None or qty <= 0:
            warn(self, "قطعه را از فهرست انتخاب کنید و تعداد را عدد صحیح بنویسید.")
            return
        self._append(pid, int(qty))

    def _append(self, pid, qty):
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == pid:
                self.table.item(r, 1).setText(str(qty))
                return
        r = self.table.rowCount()
        self.table.insertRow(r)
        name = QTableWidgetItem(self.names.get(pid, f"قطعه {pid}"))
        name.setData(Qt.UserRole, pid)
        name.setFlags(name.flags() & ~Qt.ItemIsEditable)
        self.table.setItem(r, 0, name)
        self.table.setItem(r, 1, QTableWidgetItem(str(qty)))

    def value(self):
        out = []
        for r in range(self.table.rowCount()):
            try:
                qty = int(float(rtl.latin_digits(self.table.item(r, 1).text())))
            except (TypeError, ValueError):
                raise ValueError("qty")
            out.append({"part_id": self.table.item(r, 0).data(Qt.UserRole), "quantity": qty})
        return json.dumps(out, ensure_ascii=False) if out else None

    def set(self, value):
        self.table.setRowCount(0)
        try:
            items = json.loads(value) if value else []
        except (TypeError, ValueError):
            items = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and item.get("part_id") is not None:
                self._append(item["part_id"], item.get("quantity", 1))

    def focus_widget(self):
        return self.pick


def _pm_dialog(page, schedule=None):
    meter = _meter_available()
    freq_items = list(FREQ_ITEMS) + ([("بر اساس ساعت کار ماشین", "hours")] if meter else [])
    fields = [
        Field("title", "عنوان", required=True, max_length=200),
        Field("equipment_id", "تجهیز", "search", required=True, items=equipment_items()),
        Field("department_id", "دپارتمان مسئول", "choice", required=True, items=department_items(),
              empty="— انتخاب کنید —"),
        Field("frequency", "دوره تناوب", "choice", required=True, items=freq_items, default="monthly"),
        Field("interval_days", "بازه تناوب (روز)", "int", minimum=1, default=30),
    ]
    if meter:
        fields += [
            Field("hours_interval", "هر چند ساعت کار", "int", minimum=1,
                  hint="فقط برای «بر اساس ساعت کار ماشین». مثال: هر 2000 ساعت؛ ساعت‌شمار امروز 2000 ← PM بعدی در 4000."),
            Field("hours_days", "یا هر چند روز (هر کدام زودتر)", "int", minimum=1, maximum=3650,
                  hint="خالی = فقط ساعت کار. مثال: 180 یعنی «هر 2000 ساعت یا هر شش ماه، هر کدام زودتر برسد»."),
            Field("hours_current", "عدد فعلی ساعت‌شمار دستگاه", "number", minimum=0,
                  hint="آخرین عدد ثبت‌شده‌ی دستگاه خودکار نوشته می‌شود. عدد تازه‌تر را اینجا بنویسید "
                       "(در «ساعت‌شمار دستگاه‌ها» هم ثبت می‌شود)."),
            Field("hours_next", "PM بعدی در عدد ساعت‌شمار", "number", minimum=0,
                  hint="خالی = عدد فعلی + بازه"),
            Field("hours_lead", "ساخت دستورکار در چند درصد پایانی", "int", minimum=0, maximum=50, default=10,
                  hint="10 یعنی برای PM هر 2000 ساعت، دستورکار در 1800 ساعت ساخته می‌شود "
                       "(و برای «هر 180 روز» 18 روز زودتر)."),
        ]
    fields += [
        Field("start_date", "تاریخ شروع / اولین سررسید", "date"),
        Field("checklist", "چک‌لیست / دستورالعمل", "multiline", height=80),
        Field("estimated_duration", "مدت مجاز (روز)", "int", minimum=1),
        Field("notes", "یادداشت", "multiline", height=60),
    ]
    values = {}
    loaded_meter = None
    if schedule:
        values = {"title": schedule.get("title"), "equipment_id": schedule.get("equipment_id"),
                  "department_id": schedule.get("department_id"), "frequency": schedule.get("frequency"),
                  "interval_days": schedule.get("interval_days"),
                  "start_date": schedule.get("next_due_dt"), "checklist": schedule.get("checklist"),
                  "estimated_duration": schedule.get("estimated_duration") or None, "notes": schedule.get("notes")}
        if meter and str(schedule.get("frequency") or "").lower() == "hours":
            from database import pm_meter
            plan = pm_meter.get_plan_info(schedule["id"], schedule.get("equipment_id")) or {}
            values.update({"hours_interval": plan.get("interval_hours"), "hours_current": plan.get("meter_hours"),
                           "hours_next": plan.get("next_due_hours"), "hours_days": plan.get("max_days"),
                           "hours_lead": plan.get("lead_percent", 10)})
            loaded_meter = plan.get("meter_hours")
    else:
        from qt_app.forms import today
        values["start_date"] = today()
        if meter:
            values["hours_lead"] = 10
    auto_meter = {"value": loaded_meter}       # number written in by the program (not typed)
    parts = PartsEditor()

    def check(v):
        freq = v["frequency"]
        if freq == "hours":
            if not v.get("hours_interval"):
                return "hours_interval", "تعداد ساعت بین دو PM را وارد کنید (مثلاً 2000)."
            if v.get("hours_current") is None:
                return "hours_current", "عدد فعلی ساعت‌شمار دستگاه را وارد کنید (اگر نو است 0)."
            if v.get("hours_next") is not None and v["hours_next"] <= v["hours_current"] and not schedule:
                return "hours_next", "«PM بعدی» باید بیشتر از عدد فعلی ساعت‌شمار باشد (یا خالی بگذارید)."
        elif not v.get("interval_days"):
            return "interval_days", "بازه تناوب باید یک عدد صحیح بزرگ‌تر از صفر باشد."
        elif freq != "hours" and v.get("start_date") is None:
            return "start_date", "تاریخ شروع / اولین سررسید را انتخاب کنید."
        return None

    def save(v):
        import datetime as dt
        try:
            parts_json = parts.value()
        except ValueError:
            return False, "تعداد قطعات را عدد صحیح بنویسید."
        freq = v["frequency"]
        interval_days = v.get("interval_days") or 30
        start = v.get("start_date")
        meter_plan = None
        if freq == "hours":
            current = float(v["hours_current"])
            next_due = v.get("hours_next")
            if next_due is None:
                next_due = current + v["hours_interval"]
            reading = current
            auto = auto_meter["value"]
            if auto is not None and abs(float(auto) - current) < 0.05:
                reading = None              # the number the program wrote in: no new reading
            lead = v.get("hours_lead")
            meter_plan = {"interval_hours": int(v["hours_interval"]), "reading": reading,
                          "next_due_hours": next_due, "lead_percent": 10 if lead is None else int(lead),
                          "max_days": v.get("hours_days") or None, "user_id": perm.user_dict().get("id")}
            start = (schedule or {}).get("next_due_dt") or start or now().replace(hour=0, minute=0)
        if isinstance(start, dt.date) and not isinstance(start, dt.datetime):
            start = dt.datetime.combine(start, dt.time())
        extra = {"meter_plan": meter_plan} if meter_plan else {}
        args = (v["title"], v["equipment_id"], None, freq, interval_days, start, v["checklist"] or None,
                v["estimated_duration"], v["notes"] or None, parts_json)
        if schedule:
            result = pm_repo().update(schedule["id"], *args, department_id=v["department_id"], **extra)
            ok_, message = (result if isinstance(result, tuple) else (bool(result), ""))[:2]
            if ok_ and freq != "hours" and start != schedule.get("next_due_dt"):
                try:
                    from database.pm_extension import open_work_orders
                    opened = open_work_orders(schedule["id"])
                except Exception:
                    opened = []
                if opened:
                    message = ((message or "برنامه PM ذخیره شد.") + "\n\nتوجه: این PM دستور کار باز دارد ("
                               + "، ".join(f"#{i}" for i, _s in opened)
                               + "). تا آن دستور کار بسته نشود، دستور کار تازه‌ای برای سررسید جدید ساخته نمی‌شود.")
                return ok_, message
            return result
        return pm_repo().create(*args, department_id=v["department_id"], **extra)

    title = f"✏️ ویرایش برنامه PM {schedule['id']}" if schedule else "➕ برنامه PM جدید"
    dlg = FormDialog(page, title, fields, values=values, on_save=save, check=check, width=680)
    # parts editor under the form fields
    grid = dlg.widget("notes").parentWidget().layout()
    r = grid.rowCount()
    lab = QLabel("قطعات مورد نیاز:")
    lab.setObjectName("formLabel")
    lab.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignTop)
    grid.addWidget(lab, r, 0)
    grid.addWidget(parts, r, 1)
    parts.set((schedule or {}).get("parts_required"))

    freq_box, interval = dlg.widget("frequency"), dlg.widget("interval_days")
    hour_keys = ("hours_interval", "hours_days", "hours_current", "hours_next", "hours_lead")

    def fill_meter(_i=None):
        """New PM: the machine's latest counter number (until one is typed)."""
        if schedule or "hours_current" not in dlg.widgets:
            return
        box = dlg.widgets["hours_current"]
        try:
            shown = box.value()
        except ValueError:
            return
        if shown is not None and (auto_meter["value"] is None or abs(shown - auto_meter["value"]) >= 0.05):
            return                      # typed by the user: keep it
        from database import pm_meter
        try:
            latest = pm_meter.latest_counter(dlg.widget("equipment_id").value())
        except Exception:
            latest = None
        auto_meter["value"] = latest[0] if latest else None
        box.set(latest[0] if latest else None)
    if meter and not schedule:
        dlg.widget("equipment_id").currentIndexChanged.connect(fill_meter)

    def on_freq(_i=None):
        f = freq_box.currentData()
        if f in FREQ_DAYS:
            interval.set(FREQ_DAYS[f])
            interval.setEnabled(False)
        else:
            interval.setEnabled(f != "hours")
        for k in hour_keys:
            if k in dlg.widgets:
                dlg.widgets[k].setEnabled(f == "hours")
        dlg.widget("start_date").setEnabled(f != "hours")
        if f == "hours" and meter and not schedule:
            fill_meter()
    freq_box.currentIndexChanged.connect(on_freq)
    on_freq()
    if schedule and schedule.get("frequency") == "custom":
        interval.set(schedule.get("interval_days"))
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "برنامه PM ذخیره شد.")
        return True
    return False


def pm_add(page, _rows):
    return _pm_dialog(page)


def pm_edit(page, rows):
    record = pm_repo().get_by_id(rows[0]["id"])
    if not record:
        error(page, "برنامه یافت نشد.")
        return False
    return _pm_dialog(page, record)


def pm_toggle(page, rows):
    repo = pm_repo()
    done, failures = 0, []
    for r in rows:
        ok, msg = repo.toggle_active(r["id"])
        if ok:
            done += 1
        else:
            failures.append(f"#{r['id']}: {msg}")
    if failures:
        error(page, "\n".join(failures[:8]))
    return True


def pm_delete(page, rows):
    if not _confirm_delete(page, "برنامه PM", rows, lambda r: f"#{r['id']} {r.get('title', '')}"):
        return False
    repo = pm_repo()
    done, failures = _bulk(page, "حذف برنامه‌های PM", rows, lambda r: repo.delete(int(r["id"])),
                           lambda r: f"#{r['id']}")
    _bulk_report(page, "حذف", "برنامه PM", done, failures)
    return True


def pm_extend(page, rows):
    """«⏭️ تمدید دوره»: an EM / CM / other work order on the machine did the PM's
    job, so the PM is counted again from that day (database/pm_extension.py)."""
    from database import pm_extension as px
    record = pm_repo().get_by_id(rows[0]["id"])
    if not record:
        error(page, "برنامه یافت نشد.")
        return False
    schedule_id = int(record["id"])
    if not record.get("is_active", True):
        warn(page, "این برنامه PM غیرفعال است.")
        return False
    options = px.candidates(schedule_id)
    days = {wo_id: day for _t, wo_id, day in options}
    now_due = record.get("next_due_dt")
    intro = ("وقتی یک دستور کار دیگر (مثلاً EM یا CM) روی همین دستگاه کار این PM را هم انجام داده است "
             "(مثل تعویض روغن هنگام تعمیر)، سررسید بعدی از تاریخ انجام آن دستور کار به‌اندازه یک دوره "
             "جلو می‌رود. «آخرین انجام» تغییر نمی‌کند و علت در یادداشت PM و سابقه تمدیدها ثبت می‌شود.")
    fields = [
        Field("pm", "برنامه PM", "info", default=f"#{schedule_id} · {record.get('title') or ''}"),
        Field("equipment", "تجهیز", "info",
              default=f"{record.get('equipment_name') or ''} ({record.get('equipment_code') or ''})"),
        Field("due", "سررسید فعلی", "info", default=jalali(now_due) if now_due else "—"),
        Field("work_order", "به‌خاطر دستور کار", "search", items=[(t, i) for t, i, _d in options],
              empty="— بدون دستور کار (فقط توضیح) —",
              hint="دستور کارهای این دستگاه در یک سال اخیر؛ با نوشتن شماره یا عنوان جستجو کنید."),
        Field("base_date", "تاریخ انجام کار", "date", required=True, default=today(),
              hint="دوره بعدی از این روز شمرده می‌شود (با انتخاب دستور کار، تاریخ اتمام آن گذاشته می‌شود)."),
        Field("preview", "سررسید جدید", "info", default="—"),
        Field("reason", "علت / توضیح", "multiline", required=True, height=70,
              hint="مثال: روغن گیربکس در EM شماره 1234 تعویض شد."),
    ]
    opened = px.open_work_orders(schedule_id)

    def save(v):
        try:
            result = px.extend(schedule_id, v["base_date"], v["reason"], v.get("work_order"),
                               perm.user_dict().get("full_name") or "")
        except px.ExtensionError as exc:
            return False, str(exc)
        if result["hours"]:
            text = f"PM بعدی در ساعت‌شمار از {result['old_hours']} به {result['new_hours']} رفت."
        else:
            text = f"سررسید از {jalali(result['old_due']) or '—'} به {jalali(result['new_due'])} رفت."
        if opened:
            text += ("\n\nتوجه: این PM دستور کار باز دارد (" + "، ".join(f"#{i}" for i, _s in opened)
                     + "). تا آن دستور کار بسته نشود دستور کار تازه‌ای برای این PM ساخته نمی‌شود؛ "
                       "اگر دیگر لازم نیست، آن را حذف یا رد کنید.")
        return True, text

    dlg = FormDialog(page, "⏭️ تمدید دوره PM", fields, on_save=save, save_text="⏭️ تمدید دوره", width=640,
                     intro=intro)
    wo_box, day_box, prev_box = dlg.widget("work_order"), dlg.widget("base_date"), dlg.widget("preview")

    def show_preview(*_a):
        try:
            day = day_box.value()
        except (ValueError, TypeError):
            day = None
        if day is None:
            prev_box.set("—")
            return
        try:
            info_ = px.preview(schedule_id, day)
        except px.ExtensionError as exc:
            prev_box.set(f"⚠ {exc}")
            return
        except Exception as exc:          # noqa: BLE001 - only a preview
            prev_box.set(f"⚠ {exc}")
            return
        if info_["hours"]:
            prev_box.set(f"PM بعدی در ساعت‌شمار: {info_['old_hours']} ← {info_['new_hours']}"
                         + (f" (حدود {jalali(info_['new_due'])})" if info_["new_due"] else ""))
        else:
            prev_box.set(f"{jalali(info_['old_due']) if info_['old_due'] else '—'} ← {jalali(info_['new_due'])}")

    def picked(*_a):
        try:
            wo_id = wo_box.value()
        except ValueError:
            return
        day = days.get(wo_id)
        if day is not None:
            day_box.set(day.date() if hasattr(day, "date") else day)
        show_preview()

    wo_box.currentIndexChanged.connect(picked)
    if hasattr(day_box, "changed"):
        day_box.changed.connect(show_preview)
    show_preview()
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "تمدید شد.")
        return True
    return False


def pm_open_work_order(page, rows):
    from qt_app.wo_actions import repo as wo_repo
    record = pm_repo().get_by_id(rows[0]["id"])
    if not record:
        return False
    next_due = record.get("next_due_dt")
    if not next_due:
        warn(page, "برای این PM تاریخ سررسید مشخص نشده است.")
        return False
    wo = wo_repo().find_by_schedule_and_date(record["id"], next_due)
    if not wo:
        info(page, "برای این برنامه هنوز دستورکار PM ایجاد نشده است.\n\n"
                   "دستورکار زمانی ایجاد می‌شود که سرویس PM برنامه را به دستورکار تبدیل کند.")
        return False
    window = page.window()
    if hasattr(window, "open_work_order"):
        # find_by_schedule_and_date returns a dict ({"id": ..., "title": ...});
        # the whole dict was passed on and the work order never opened
        wo_id = wo.get("id") if isinstance(wo, dict) else getattr(wo, "id", wo)
        window.open_work_order(wo_id)
    return False


def _pm_objects(rows):
    ids = {r["id"] for r in rows}
    order = {r["id"]: n for n, r in enumerate(rows)}
    records = [p for p in pm_repo().get_all() if p.get("id") in ids]
    try:
        from database import pm_meter
        pm_meter.attach_info(records)
    except Exception:
        pass
    return sorted(records, key=lambda p: order.get(p.get("id"), 0))


def pm_excel(rows, path):
    from services.export_service import export_pm_excel
    return export_pm_excel(_pm_objects(rows), path)


def pm_pdf(rows, path):
    from services.pdf_service import export_pm_pdf
    return export_pm_pdf(_pm_objects(rows), path)


# ===========================================================================
# spare parts
# ===========================================================================

def sp_service():
    from services.spare_parts_service import SparePartsService
    return SparePartsService(_session())


def sp_can_manage():
    return perm.allows(("admin", "manager", "technician"), "spare_parts", "write")


def sp_can_delete():
    return perm.allows(("admin", "manager", "technician"), "spare_parts", "delete")


def _sp_fields():
    return [
        Field("part_number", "کد کالا", required=True, max_length=100),
        Field("name", "شرح کالا", required=True, max_length=200),
        Field("description", "توضیحات", "multiline", height=50),
        Field("category", "دسته‌بندی", max_length=100),
        Field("unit", "واحد", max_length=20, hint="مثل عدد، متر، لیتر، کیلوگرم، دست"),
        # stock fields left out: the warehouse quantities are not kept in this program (v2.5.2.4)
        Field("location", "محل استقرار", max_length=100),
        Field("supplier", "تامین‌کننده", max_length=200),
        Field("equipment_codes", "کد تجهیزات مرتبط", max_length=500),
        Field("notes", "یادداشت", "multiline", height=50),
    ]


def _sp_data(v):
    from database.wo_parts import fa_text, unit_text
    data = dict(v)
    for key in ("part_number", "name", "category", "location"):
        if data.get(key):
            data[key] = fa_text(data[key])
    if data.get("unit"):
        data["unit"] = unit_text(data["unit"])
    if "min_stock" in v:
        data["min_stock"] = int(v["min_stock"] or 0)
    if "current_stock" in v:
        data["current_stock"] = int(v["current_stock"] or 0)
    if "unit_price" in v:
        data["unit_price"] = float(v["unit_price"] or 0)
    return data


def _service_call(fn):
    try:
        fn()
        return True, ""
    except ValueError as exc:
        text = str(exc)
        if "already exists" in text:
            text = "این شماره قطعه قبلاً ثبت شده است."
        return False, text


def sp_add(page, _rows):
    dlg = FormDialog(page, "🔧 قطعه جدید", _sp_fields(),
                     on_save=lambda v: _service_call(lambda: sp_service().create_part(_sp_data(v))))
    if dlg.exec() == QDialog.Accepted:
        info(page, "قطعه با موفقیت اضافه شد.")
        return True
    return False


def sp_edit(page, rows):
    part = sp_service().get_part_by_id(rows[0]["id"])
    if not part:
        error(page, "قطعه یافت نشد.")
        return False
    values = {f.key: getattr(part, f.key, None) for f in _sp_fields()}
    dlg = FormDialog(page, f"✏️ ویرایش قطعه {part.part_number}", _sp_fields(), values=values,
                     on_save=lambda v: _service_call(lambda: sp_service().update_part(part.id, _sp_data(v))))
    if dlg.exec() == QDialog.Accepted:
        info(page, "قطعه با موفقیت ویرایش شد.")
        return True
    return False


def sp_delete(page, rows):
    if not _confirm_delete(page, "قطعه", rows, lambda r: f"{r.get('part_number', '')} {r.get('name', '')}"):
        return False
    svc = sp_service()

    def step(r):
        svc.delete_part(int(r["id"]))
        return True, ""
    done, failures = _bulk(page, "حذف قطعات", rows, step, lambda r: f"{r.get('name', '')}")
    _bulk_report(page, "حذف", "قطعه", done, failures)
    return True


def _stock(page, rows, kind):
    part = sp_service().get_part_by_id(rows[0]["id"])
    if not part:
        return False
    title = ("📥 ورود به انبار" if kind == "IN" else "📤 خروج از انبار") + f" — {part.name}"
    fields = [
        Field("stock", "موجودی فعلی", "info", default=f"{part.current_stock} {part.unit or ''}"),
        Field("qty", "تعداد", "int", required=True, minimum=1),
    ]
    if kind == "IN":
        fields.append(Field("price", "قیمت واحد این خرید (تومان)", "number", minimum=0,
                            hint="خالی بماند اگر قیمت تغییری نکرده است."))
    fields += [Field("reference", "شماره مرجع / سند", max_length=100),
               Field("notes", "یادداشت", "multiline", height=60)]

    def check(v):
        if kind == "OUT" and v["qty"] > (part.current_stock or 0):
            return "qty", f"موجودی ناکافی. موجودی فعلی: {part.current_stock}"
        return None

    def save(v):
        data = {"part_id": part.id, "transaction_type": kind, "quantity": int(v["qty"]),
                "reference": v["reference"], "notes": v["notes"]}
        sp_service().add_stock_transaction(data, work_order_id=None,
                                           batch_price=v.get("price") if kind == "IN" else None)
        return True, ""

    dlg = FormDialog(page, title, fields, on_save=save, check=check, width=520)
    if dlg.exec() == QDialog.Accepted:
        info(page, "عملیات انبار با موفقیت ثبت شد.")
        return True
    return False


def sp_in(page, rows):
    return _stock(page, rows, "IN")


def sp_out(page, rows):
    return _stock(page, rows, "OUT")


def sp_history(page, rows):
    from utils.date_helpers import to_jalali_datetime_str
    part = sp_service().get_part_by_id(rows[0]["id"])
    if not part:
        return False
    items = sp_service().get_part_transactions(part.id) or []
    dlg = QDialog(page)
    dlg.setWindowTitle(f"تاریخچه {part.name}")
    dlg.resize(760, 520)
    col = QVBoxLayout(dlg)
    head = QLabel(rtl.t(f"📜 تاریخچه ورود و خروج — {part.part_number} {part.name}"))
    head.setObjectName("pageTitle")
    col.addWidget(head)
    table = QTableWidget(len(items), 5)
    table.setHorizontalHeaderLabels(["تاریخ", "نوع", "تعداد", "مرجع", "یادداشت"])
    table.verticalHeader().setVisible(False)
    from qt_app import columns
    columns.fit(table, stretch=4)
    table.setEditTriggers(QTableWidget.NoEditTriggers)
    for r, t in enumerate(items):
        cells = [to_jalali_datetime_str(t.created_at), "ورود" if t.transaction_type == "IN" else "خروج",
                 str(t.quantity), t.reference or "—", t.notes or "—"]
        for c, text in enumerate(cells):
            item = QTableWidgetItem(text)
            item.setTextAlignment(Qt.AlignCenter if c < 4 else int(Qt.AlignRight | Qt.AlignVCenter))
            table.setItem(r, c, item)
    col.addWidget(table, 1)
    close = QPushButton("بستن")
    close.clicked.connect(dlg.accept)
    col.addWidget(close)
    dlg.exec()
    return False


def _sp_objects(rows):
    ids = {r["id"] for r in rows}
    order = {r["id"]: n for n, r in enumerate(rows)}
    return sorted([p for p in sp_service().get_all_parts() if p.id in ids], key=lambda p: order.get(p.id, 0))


def sp_excel(rows, path):
    from services.export_service import export_spare_parts_excel
    return export_spare_parts_excel(_sp_objects(rows), path)


__all__ = ["jalali"]
