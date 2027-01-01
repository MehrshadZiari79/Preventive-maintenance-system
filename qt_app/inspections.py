"""
بازرسی‌ها: inspections and their templates (views/inspection_view.py and
views/inspection_dialog.py), through services/inspection_service.py.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QRadioButton, QScrollArea, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.forms import Field, FormDialog, TextBox, ask, busy, error, info, warn

FREQ_ITEMS = [("روزانه", "daily"), ("هفتگی", "weekly"), ("ماهانه", "monthly"), ("سه‌ماهه", "quarterly"),
              ("سالانه", "yearly")]
FREQ_FA = {v: t for t, v in FREQ_ITEMS}
TYPE_ITEMS = [("بصری", "visual"), ("اندازه‌گیری", "measurement"), ("عملکردی", "functional"), ("ایمنی", "safety")]
TYPE_FA = {v: t for t, v in TYPE_ITEMS}
RESULT_FA = {"pass": "✅ قبول", "fail": "❌ رد", "partial": "⚠️ جزئی", "na": "— N/A"}


class _Service:
    """InspectionService keeps one session; close it after each use."""

    def __enter__(self):
        from database.db import SessionLocal
        from services.inspection_service import InspectionService
        self.svc = InspectionService(SessionLocal)
        return self.svc

    def __exit__(self, *exc):
        try:
            self.svc.db.close()
        except Exception:
            pass
        return False


def can_write():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("inspection", "write"))
    except Exception:
        return False


def can_delete():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("inspection", "delete"))
    except Exception:
        return False


def _equipment(active_only=False):
    from database.db import SessionLocal
    from database.models import Equipment
    s = SessionLocal()
    try:
        q = s.query(Equipment.id, Equipment.code, Equipment.name)
        if active_only:
            q = q.filter(Equipment.status != "inactive")
        return [(f"{code} - {name}", eq_id) for eq_id, code, name in q.order_by(Equipment.code)]
    finally:
        s.close()


# ---------------------------------------------------------------------------
# inspections
# ---------------------------------------------------------------------------

def start(page, _rows):
    from schemas.inspection import InspectionCreate
    with _Service() as svc:
        templates = svc.get_active_templates() or []
        items = [(t.name, t.id) for t in templates]
        default_eq = {t.id: t.equipment_id for t in templates}
    if not items:
        error(page, "هیچ قالب فعالی یافت نشد.")
        return False
    fields = [
        Field("template_id", "قالب بازرسی", "choice", required=True, items=items, empty="— انتخاب کنید —"),
        Field("equipment_id", "تجهیز (اختیاری)", "search", items=_equipment(active_only=True),
              hint="خالی = تجهیز قالب"),
        Field("notes", "یادداشت", "multiline", height=70),
    ]
    created = {}

    def save(v):
        equipment_id = v["equipment_id"] or default_eq.get(v["template_id"])
        if not equipment_id:
            return False, "تجهیز مشخص نشده است."
        with _Service() as svc:
            ins = svc.create_inspection(InspectionCreate(
                template_id=v["template_id"], equipment_id=equipment_id,
                inspector_id=perm.user_dict()["id"], notes=v["notes"] or None))
            created["id"] = ins.id
        return True, f"بازرسی شماره {ins.id} شروع شد."

    dlg = FormDialog(page, "🔍 شروع بازرسی جدید", fields, on_save=save, save_text="شروع بازرسی", width=560)
    if dlg.exec() != QDialog.Accepted:
        return False
    ExecuteDialog(page, created["id"]).exec()
    return True


def resume(page, rows):
    if rows[0].get("_status") != "in_progress":
        info(page, "این بازرسی قابل ادامه نیست.")
        return False
    ExecuteDialog(page, rows[0]["id"]).exec()
    return True


def delete(page, rows):
    if not ask(page, f"{len(rows)} بازرسی حذف شود؟\nتمام نتایج آن نیز حذف خواهند شد.", title="حذف",
               yes="حذف", danger=True):
        return False
    from qt_app.progress import bulk, stop_note
    with _Service() as svc:
        outcomes, left = bulk(page, "حذف بازرسی‌ها", rows, lambda r: svc.delete_inspection(int(r["id"])),
                              describe=lambda r: f"#{r['id']}")
    done = sum(1 for _r, ok, _m in outcomes if ok)
    failures = [f"#{r['id']}: {msg}" for r, ok, msg in outcomes if not ok]
    if left:
        failures.insert(0, stop_note(left))
    (info if not failures else warn)(page, f"✅ {done} بازرسی حذف شد." + ("\n" + "\n".join(failures[:8]) if failures else ""))
    return True


class ExecuteDialog(QDialog):
    """Fill in the checkpoints: قبول / رد / N/A + توضیحات."""

    def __init__(self, parent, inspection_id):
        super().__init__(parent)
        self.inspection_id = inspection_id
        self.setWindowTitle("انجام بازرسی")
        self.resize(780, 720)
        with _Service() as svc:
            ins = svc.get_inspection(inspection_id)
            self.title_text = f"بازرسی {ins.id} — {getattr(ins.template, 'name', '')} — {getattr(ins.equipment, 'name', '')}"
            checkpoints = sorted(ins.template.checkpoints, key=lambda x: x.order_number or 0)
            existing = {r.checkpoint_id: (r.result, r.comment) for r in ins.results}
            self.cps = [(cp.id, cp.order_number, cp.title, cp.checkpoint_type, cp.description) for cp in checkpoints]
        col = QVBoxLayout(self)
        head = QLabel(rtl.t(self.title_text))
        head.setObjectName("pageTitle")
        head.setWordWrap(True)
        col.addWidget(head)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        lay = QVBoxLayout(body)
        self.items = {}
        for cp_id, order, title, kind, desc in self.cps:
            card = QFrame()
            card.setObjectName("card")
            c = QVBoxLayout(card)
            top = QHBoxLayout()
            t = QLabel(rtl.t(f"{order}. {title}"))
            t.setStyleSheet("font-weight: bold;")
            top.addWidget(t, 1)
            k = QLabel(f"[{TYPE_FA.get(kind, kind)}]")
            k.setObjectName("muted")
            top.addWidget(k)
            c.addLayout(top)
            if desc:
                d = QLabel(rtl.t(desc))
                d.setObjectName("muted")
                d.setWordWrap(True)
                c.addWidget(d)
            row = QHBoxLayout()
            group = QButtonGroup(card)
            for text, value in (("✅ قبول", "pass"), ("❌ رد", "fail"), ("— N/A", "na")):
                b = QRadioButton(text)
                b.setProperty("value", value)
                group.addButton(b)
                row.addWidget(b)
                if existing.get(cp_id, (None,))[0] == value:
                    b.setChecked(True)
            row.addStretch(1)
            c.addLayout(row)
            comment = TextBox(50)
            comment.setPlaceholderText("توضیحات")
            comment.set(existing.get(cp_id, (None, ""))[1] or "")
            c.addWidget(comment)
            lay.addWidget(card)
            self.items[cp_id] = (title, group, comment)
        lay.addStretch(1)
        scroll.setWidget(body)
        col.addWidget(scroll, 1)
        buttons = QHBoxLayout()
        done = QPushButton("✅ تکمیل بازرسی")
        done.setObjectName("primary")
        done.clicked.connect(self._complete)
        save = QPushButton("💾 ذخیره پیشرفت")
        save.clicked.connect(self._save_progress)
        cancel = QPushButton("⛔ لغو بازرسی")
        cancel.setObjectName("dangerSoft")
        cancel.clicked.connect(self._cancel)
        close = QPushButton("بستن")
        close.clicked.connect(self.reject)
        for b in (done, save, cancel):
            buttons.addWidget(b)
        buttons.addStretch(1)
        buttons.addWidget(close)
        col.addLayout(buttons)

    def _results(self):
        from schemas.inspection import InspectionResultCreate
        out = []
        for cp_id, (_t, group, comment) in self.items.items():
            b = group.checkedButton()
            if b is not None:
                out.append(InspectionResultCreate(inspection_id=self.inspection_id, checkpoint_id=cp_id,
                                                  result=b.property("value"), comment=comment.value() or None))
        return out

    def _save_progress(self):
        try:
            with busy(), _Service() as svc:
                svc.save_progress(self.inspection_id, self._results())
            info(self, "پیشرفت ذخیره شد.")
        except Exception as exc:
            error(self, f"خطا در ذخیره:\n{exc}")

    def _complete(self):
        missing = [t for _id, (t, g, _c) in self.items.items() if g.checkedButton() is None]
        if missing and not ask(self, "چک‌پوینت‌های زیر هنوز نتیجه ندارند:\n• " + "\n• ".join(missing)
                               + "\n\nآیا می‌خواهید ادامه دهید؟", title="هشدار"):
            return
        try:
            with busy(), _Service() as svc:
                ins = svc.save_results(self.inspection_id, self._results())
                result = RESULT_FA.get(ins.overall_result or "", ins.overall_result or "بدون نتیجه (همه موارد غیرقابل اجرا)")
            info(self, f"بازرسی با موفقیت ثبت شد.\nنتیجه کلی: {result}", title="بازرسی تکمیل شد")
            self.accept()
        except Exception as exc:
            error(self, f"خطا در تکمیل بازرسی:\n{exc}")

    def _cancel(self):
        if not ask(self, "آیا مطمئن هستید که می‌خواهید این بازرسی را لغو کنید؟\nاطلاعات ذخیره‌نشده از بین می‌رود.",
                   title="لغو بازرسی", danger=True):
            return
        with _Service() as svc:
            svc.cancel_inspection(self.inspection_id)
        self.reject()


def _to_dict(ins):
    """Same dict as views/export_dialog.InspectionExportDialog._inspection_to_dict (checkpoints + comments)."""
    from utils.date_helpers import to_jalali_datetime_str
    results = []
    for r in ins.results or []:
        code = getattr(r, "result", "")
        results.append({"checkpoint": getattr(r.checkpoint, "title", None) or "—",
                        "result": "قبول" if code == "pass" else "رد" if code == "fail" else "جزئی",
                        "comment": getattr(r, "comment", "") or ""})
    status = str(getattr(ins, "status", "") or "")
    status_text = {"in_progress": "در حال انجام", "completed": "تکمیل شده", "cancelled": "لغو شده"}.get(status, status)
    result_text = {"pass": "قبول", "fail": "رد", "partial": "جزئی"}.get(ins.overall_result or "", "—")
    return {
        "id": ins.id,
        "template_name": getattr(ins.template, "name", None) or "—",
        "equipment_name": getattr(ins.equipment, "name", None) or "—",
        "equipment_code": getattr(ins.equipment, "code", None) or "—",
        "inspector_name": (getattr(ins.inspector, "username", None) or getattr(ins.inspector, "full_name", None) or "—"),
        "status": status_text, "overall_result": result_text,
        "started_at": to_jalali_datetime_str(ins.started_at) if ins.started_at else "—",
        "completed_at": to_jalali_datetime_str(ins.completed_at) if ins.completed_at else "—",
        "notes": getattr(ins, "notes", "") or "",
        "results": results,
    }


def export_excel(rows, path):
    from services.export_service import export_inspections_excel
    out = []
    with _Service() as svc:
        for r in rows:
            ins = svc.get_inspection(r["id"])
            if ins is not None:
                out.append(_to_dict(ins))
    return export_inspections_excel(out, path)


# ---------------------------------------------------------------------------
# templates
# ---------------------------------------------------------------------------

class CheckpointsEditor(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["عنوان", "نوع", "توضیحات"])
        self.table.verticalHeader().setVisible(True)
        from qt_app import columns
        columns.fit(self.table, stretch=0, minimums={2: 160})
        self.table.setMinimumHeight(180)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.doubleClicked.connect(lambda _i: self._edit())
        col.addWidget(self.table)
        row = QHBoxLayout()
        for text, fn in (("➕ افزودن چک‌پوینت", self._add), ("✏️ ویرایش", self._edit), ("🗑️ حذف", self._remove),
                         ("⬆", lambda: self._move(-1)), ("⬇", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if text in ("⬆", "⬇"):
                b.setToolTip("انتقال چک‌پوینت انتخاب‌شده به بالا" if text == "⬆" else
                             "انتقال چک‌پوینت انتخاب‌شده به پایین")
            row.addWidget(b)
        row.addStretch(1)
        col.addLayout(row)

    def _ask(self, cp=None):
        dlg = FormDialog(self, "چک‌پوینت", [
            Field("title", "عنوان", required=True, max_length=200),
            Field("type", "نوع", "choice", required=True, items=TYPE_ITEMS, default="visual"),
            Field("description", "توضیحات", "multiline", height=60),
        ], values=cp or {}, save_text="تأیید", width=480)
        return dlg.result_values if dlg.exec() == QDialog.Accepted else None

    def _put(self, r, cp):
        for c, text in enumerate((cp["title"], TYPE_FA.get(cp["type"], cp["type"]), cp.get("description") or "")):
            item = QTableWidgetItem(text)
            if c == 0:
                item.setData(Qt.UserRole, dict(cp))
            self.table.setItem(r, c, item)

    def _add(self):
        cp = self._ask()
        if cp:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self._put(r, cp)

    def _edit(self):
        r = self.table.currentRow()
        if r < 0:
            return
        cp = self._ask(self.table.item(r, 0).data(Qt.UserRole))
        if cp:
            self._put(r, cp)

    def _remove(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)

    def _move(self, step):
        r = self.table.currentRow()
        to = r + step
        if r < 0 or not (0 <= to < self.table.rowCount()):
            return
        a, b = self.table.item(r, 0).data(Qt.UserRole), self.table.item(to, 0).data(Qt.UserRole)
        self._put(r, b)
        self._put(to, a)
        self.table.setCurrentCell(to, 0)

    def value(self):
        return [self.table.item(r, 0).data(Qt.UserRole) for r in range(self.table.rowCount())]

    def set(self, cps):
        self.table.setRowCount(0)
        for cp in cps or []:
            r = self.table.rowCount()
            self.table.insertRow(r)
            self._put(r, cp)

    def focus_widget(self):
        return self.table


def _template_dialog(page, template_id=None):
    from schemas.inspection import (InspectionCheckpointCreate, InspectionTemplateCreate,
                                    InspectionTemplateUpdate)
    values = {"frequency": "monthly", "duration": 30, "active": True}
    cps = []
    if template_id:
        with _Service() as svc:
            t = svc.get_template(template_id)
            values = {"name": t.name, "equipment_id": t.equipment_id, "frequency": t.frequency,
                      "duration": t.estimated_duration_minutes, "active": bool(t.is_active),
                      "description": t.description}
            cps = [{"title": c.title, "type": c.checkpoint_type, "description": c.description or ""}
                   for c in sorted(t.checkpoints, key=lambda c: c.order_number or 0)]
    fields = [
        Field("name", "نام قالب", required=True, max_length=200),
        Field("equipment_id", "تجهیز", "search", items=_equipment(), hint="خالی = عمومی"),
        Field("frequency", "دوره تناوب", "choice", required=True, items=FREQ_ITEMS),
        Field("duration", "مدت تخمینی (دقیقه)", "int", required=True, minimum=0),
        Field("active", "فعال", "check"),
        Field("description", "توضیحات", "multiline", height=60),
    ]
    editor = CheckpointsEditor()

    def save(v):
        points = editor.value()
        if not points:
            return False, "حداقل یک چک‌پوینت الزامی است."
        with _Service() as svc:
            if template_id:
                svc.update_template(template_id, InspectionTemplateUpdate(
                    name=v["name"], description=v["description"] or None, equipment_id=v["equipment_id"],
                    frequency=v["frequency"], estimated_duration_minutes=v["duration"], is_active=v["active"]))
                svc.replace_checkpoints(template_id, [{"title": p["title"], "description": p.get("description") or "",
                                                       "type": p["type"]} for p in points])
                return True, "قالب با موفقیت بروزرسانی شد."
            svc.create_template(InspectionTemplateCreate(
                name=v["name"], description=v["description"] or None, equipment_id=v["equipment_id"],
                frequency=v["frequency"], estimated_duration_minutes=v["duration"], is_active=v["active"],
                checkpoints=[InspectionCheckpointCreate(title=p["title"], description=p.get("description") or None,
                                                        checkpoint_type=p["type"], order_number=i)
                             for i, p in enumerate(points, start=1)]))
            return True, "قالب با موفقیت ایجاد شد."

    title = "✏️ ویرایش قالب بازرسی" if template_id else "➕ قالب بازرسی جدید"
    dlg = FormDialog(page, title, fields, values=values, on_save=save, width=720)
    grid = dlg.widget("description").parentWidget().layout()
    r = grid.rowCount()
    lab = QLabel("چک‌پوینت‌ها *:")
    lab.setObjectName("formLabel")
    lab.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignTop)
    grid.addWidget(lab, r, 0)
    grid.addWidget(editor, r, 1)
    editor.set(cps)
    dlg.resize(760, 760)
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message)
        return True
    return False


def template_add(page, _rows):
    return _template_dialog(page)


def template_edit(page, rows):
    return _template_dialog(page, rows[0]["id"])


def template_toggle(page, rows):
    with _Service() as svc:
        for r in rows:
            ok, msg = svc.toggle_template_active(r["id"])
            if not ok:
                error(page, msg)
    return True


def template_delete(page, rows):
    if not ask(page, f"{len(rows)} قالب حذف شود؟", title="حذف", yes="حذف", danger=True):
        return False
    from qt_app.progress import bulk, stop_note
    with _Service() as svc:
        outcomes, left = bulk(page, "حذف قالب‌ها", rows, lambda r: svc.delete_template(r["id"]),
                              describe=lambda r: f"{r.get('name', '')}")
    failures = [f"{r.get('name', '')}: {msg}" for r, ok, msg in outcomes if not ok]
    if left:
        failures.insert(0, stop_note(left))
    if failures:
        warn(page, "\n".join(failures[:8]))
    return True
