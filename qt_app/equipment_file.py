"""
«پرونده تجهیز»: everything the program knows about one machine in one window
(equipment list: double-click or «📂 پرونده تجهیز»; reports: «پرونده کامل»).

Tabs: مشخصات (every field, dimensions, weight text, counts), عکس‌ها و پیوست‌ها
(photos / PDF / other files kept in the database: database/equipment_files.py),
برنامه‌های PM (with «تمدید دوره» history), دستور کارها, درخواست‌های تعمیر,
بازرسی‌ها, قطعات مصرفی, ساعت‌شمار.

The data is read in the background behind the wait window («انصراف» closes
it); files are read / written in the background too.
"""

from __future__ import annotations

import os
import tempfile

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.widgets import Card, section_title

NAVY = "#1A2A44"


# ===========================================================================
# data (background thread: database only, no widgets)
# ===========================================================================

def _d(value):
    from qt_app.sections import _d as fmt
    return fmt(value)


def _dt(value):
    from qt_app.sections import _dt as fmt
    return fmt(value)


def _num(value, unit=""):
    from database.equipment_files import number_text
    t = number_text(value)
    return f"{t} {unit}".strip() if t else ""


def machine_labels(name, code):
    """Texts a repair request may keep as its machine: name, code, «code - name»."""
    name, code = (name or "").strip(), (code or "").strip()
    out = {x for x in (name, code) if x}
    if name and code:
        out |= {f"{code} - {name}", f"{name} - {code}", f"{name} ({code})"}
    return out


def load(equipment_id):
    """Everything about one machine, as plain values. None when it does not exist."""
    from sqlalchemy.orm import joinedload
    from database import equipment_files as ef
    from database.db import SessionLocal
    from database.models import (Equipment, Inspection, PMSchedule, RepairRequestCompletion,
                                 RepairRequestDocument)
    from database.work_order import WorkOrder
    from qt_app.sections import (EQ_CRIT, EQ_STATUS, FREQ_FA, INS_RESULT, INS_STATUS, OPEN, STATUS_FA,
                                 TYPE_FA, _name, _wo_total_cost)
    s = SessionLocal()
    try:
        e = s.get(Equipment, int(equipment_id))
        if e is None:
            return None
        status = str(_name(e.status) or "").lower()
        crit = str(_name(e.criticality_level) or "").lower()
        out = {"id": e.id, "code": e.code or "", "name": e.name or ""}
        out["status"] = EQ_STATUS.get(status, (status or "—",))[0]
        out["fields"] = [
            ("کد تجهیز", e.code), ("نام تجهیز", e.name), ("دسته‌بندی", e.category),
            ("محل تجهیز", e.location), ("وضعیت", out["status"]),
            ("اهمیت", EQ_CRIT.get(crit, (crit,))[0] if crit else ""),
            ("سازنده", e.manufacturer), ("مدل", e.model), ("شماره سریال", e.serial_number),
            ("تاریخ نصب", _d(e.installation_date) if e.installation_date else ""),
            ("طول", _num(e.length, "متر")), ("عرض", _num(e.width, "متر")),
            ("ارتفاع", _num(e.height, "متر")), ("قطر", _num(e.diameter, "متر")),
            ("حجم", _num(e.volume, "متر³")), ("وزن", ef.weight_of(s, e)),
            ("تاریخ ثبت", _dt(e.created_at) if e.created_at else ""),
            ("آخرین بروزرسانی", _dt(e.updated_at) if e.updated_at else ""),
        ]
        out["specifications"] = e.specifications or ""
        out["notes"] = e.notes or ""

        # ---- PM
        pms = (s.query(PMSchedule).options(joinedload(PMSchedule.department))
               .filter(PMSchedule.equipment_id == e.id).order_by(PMSchedule.next_due).all())
        ext = ef.extensions([p.id for p in pms])
        try:
            from database import pm_meter
            hours = pm_meter.plans_info([p.id for p in pms])
        except Exception:
            hours = {}
        out["pms"] = []
        for p in pms:
            freq = str(p.frequency or "").lower()
            if freq == "hours" and hours.get(p.id):
                st = hours[p.id]
                from database.pm_meter import hours_text
                freq_text = f"هر {hours_text(st['interval_hours'])} ساعت" + (
                    f" یا {st['max_days']} روز" if st.get("max_days") else "")
            else:
                freq_text = FREQ_FA.get(freq, freq)
                if freq == "custom" and p.interval_days:
                    freq_text = f"هر {p.interval_days} روز"
            last_ext = (ext.get(p.id) or [None])[0]
            out["pms"].append([p.id, p.title or "", freq_text, getattr(p.department, "name", "") or "",
                               _d(p.last_done) if p.last_done else "", _d(p.next_due) if p.next_due else "",
                               "فعال" if p.is_active else "غیرفعال",
                               (f"{_d(last_ext['created_at'])}: {last_ext['reason']}" if last_ext else "")])

        # ---- work orders
        wos = (s.query(WorkOrder).options(joinedload(WorkOrder.department), joinedload(WorkOrder.completers))
               .filter(WorkOrder.equipment_id == e.id).order_by(WorkOrder.id.desc()).all())
        cache, total_cost = {}, 0.0
        counts = {"PM": 0, "CM": 0, "EM": 0}
        out["wos"], parts = [], {}
        for w in wos:
            kind = _name(w.type)
            fa = TYPE_FA.get(kind, kind)
            if kind in ("PM", "PREVENTIVE"):
                counts["PM"] += 1
            elif kind == "CORRECTIVE":
                counts["CM"] += 1
            elif kind == "EMERGENCY":
                counts["EM"] += 1
            cost = _wo_total_cost(w, cache)
            total_cost += cost
            people = "، ".join(p.full_name for p in (w.completers or []) if getattr(p, "full_name", None))
            out["wos"].append([w.id, w.title or "", fa, STATUS_FA.get(_name(w.status), _name(w.status)),
                               _dt(w.created_at) if w.created_at else "", _dt(w.end_time) if w.end_time else "",
                               getattr(w.department, "name", "") or "", people, f"{cost:,.0f}"])
        open_n = sum(1 for w in wos if w.status in OPEN)
        # spare parts used on this machine (database/wo_parts.py: new records + older JSON lists)
        out["parts"] = []
        try:
            from database.wo_parts import qty_text, usage_records
            for r in usage_records(equipment_id=e.id):
                key = r["part_id"] if r["part_id"] is not None else (r["part_number"], r["part_name"])
                n, used, info = parts.get(key, (0.0, set(), r))
                used.add(r["wo_id"])
                parts[key] = (n + r["quantity"], used, info)
            for _key, (qty, used, r) in sorted(parts.items(), key=lambda kv: -len(kv[1][1])):
                out["parts"].append([r["part_number"] or "—", r["part_name"], qty_text(qty), r["unit"], len(used),
                                     "، ".join(f"#{i}" for i in sorted(used)[-6:])])
        except Exception as exc:          # noqa: BLE001
            print("equipment parts:", exc)

        # ---- repair requests (the machine is kept there as text)
        labels = machine_labels(e.name, e.code)
        rrs = []
        if labels:
            rrs = (s.query(RepairRequestDocument)
                   .options(joinedload(RepairRequestDocument.completion)
                            .joinedload(RepairRequestCompletion.personnel),
                            joinedload(RepairRequestDocument.department))
                   .filter(RepairRequestDocument.equipment_name.in_(sorted(labels)))
                   .order_by(RepairRequestDocument.id.desc()).all())
        out["rrs"] = []
        for r in rrs:
            c = r.completion
            out["rrs"].append([r.id, _dt(r.breakdown_datetime) if r.breakdown_datetime else "",
                               r.requesting_unit or "", r.requester_name or "",
                               "انجام شده" if c else "در انتظار انجام",
                               _dt(c.completion_datetime) if c and c.completion_datetime else "",
                               (r.request_description or "").replace("\n", " ")[:120]])

        # ---- inspections
        ins = (s.query(Inspection).options(joinedload(Inspection.template), joinedload(Inspection.inspector))
               .filter(Inspection.equipment_id == e.id).order_by(Inspection.id.desc()).all())
        out["inspections"] = []
        for i in ins:
            st = str(_name(i.status) or "").lower()
            res = str(_name(i.overall_result) or "").lower() if i.overall_result else ""
            out["inspections"].append([
                i.id, getattr(i.template, "name", "") or "",
                getattr(i.inspector, "full_name", "") or getattr(i.inspector, "username", "") or "",
                INS_STATUS.get(st, (st,))[0], INS_RESULT.get(res, (res,))[0] if res else "",
                _dt(i.started_at) if i.started_at else "", _dt(i.completed_at) if i.completed_at else ""])

        out["summary"] = [
            ("کل دستور کارها", f"{len(wos):,}"), ("دستور کار باز", f"{open_n:,}"),
            ("PM / CM / EM", f"{counts['PM']:,} / {counts['CM']:,} / {counts['EM']:,}"),
            ("آخرین دستور کار", _dt(wos[0].created_at) if wos and wos[0].created_at else "—"),
            ("هزینه کل (ریال)", f"{total_cost:,.0f}"),
            ("برنامه PM فعال", f"{sum(1 for p in pms if p.is_active):,}"),
            ("درخواست تعمیر", f"{len(rrs):,}"), ("بازرسی", f"{len(ins):,}"),
        ]
    finally:
        s.close()

    # ---- hour meter (own sessions)
    out["meter"] = []
    try:
        from database import pm_meter
        if pm_meter.available():
            for r in pm_meter.history(int(equipment_id), limit=200):
                out["meter"].append([_d(r["day"]), pm_meter.hours_text(r["counter"]),
                                     pm_meter.hours_text(r["gain"]) if r["gain"] is not None else "",
                                     "بله" if r["reset"] else "", r["by"], r["note"]])
    except Exception:
        pass
    out["attachments"] = ef.list_attachments(int(equipment_id))
    out["files_ready"] = ef.files_available()
    return out


# ===========================================================================
# window
# ===========================================================================

def _info_grid(pairs, columns=2):
    from qt_app.report_details import _info_grid as grid
    return grid([(f"{k}:", v) for k, v in pairs], columns=columns)


def _scroll(widget):
    from qt_app.report_details import _scroll as sc
    return sc(widget)


def _table(headers, rows, stretch):
    from qt_app.reports import table
    return table(headers, rows, stretch=stretch, sortable=True)


def _empty(text):
    lab = QLabel(rtl.t(text))
    lab.setObjectName("muted")
    lab.setAlignment(Qt.AlignCenter)
    lab.setWordWrap(True)
    return lab


def fit_to_screen(window, width, height):
    """Start size: the wanted size, never more than 92 % of the screen."""
    screen = window.screen() or (window.parent().screen() if window.parent() else None)
    if screen is not None:
        area = screen.availableGeometry()
        width = min(width, int(area.width() * 0.92))
        height = min(height, int(area.height() * 0.92))
    window.resize(width, height)


class EquipmentFileDialog(QDialog):
    TAB_FILES = 1

    def __init__(self, parent, data, tab=0):
        super().__init__(parent)
        self.data = data
        self.equipment_id = data["id"]
        self.changed = False
        self.setWindowTitle(f"پرونده تجهیز — {data['name']} ({data['code']})")
        self.setSizeGripEnabled(True)
        fit_to_screen(self, 1150, 800)
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 10, 10, 10)
        head = QLabel(rtl.t(f"📂  {data['name']}   |   کد: {data['code'] or '—'}   |   {data['status']}"))
        head.setStyleSheet(f"background: {NAVY}; color: white; font-size: 13pt; font-weight: bold; "
                           "padding: 10px; border-radius: 8px;")
        head.setWordWrap(True)
        col.addWidget(head)
        self.tabs = QTabWidget()
        col.addWidget(self.tabs, 1)
        self._build_info()
        self.files = AttachmentsPanel(self, self.equipment_id, data["attachments"], data["files_ready"])
        self.files.changed.connect(self._files_changed)
        self.tabs.addTab(self.files, self._files_title())
        self._add_table("برنامه‌های PM", data["pms"],
                        ["شناسه", "عنوان", "دوره", "دپارتمان", "آخرین انجام", "سررسید بعدی", "وضعیت", "آخرین تمدید دوره"],
                        1, "برای این تجهیز برنامه PM تعریف نشده است.")
        tw = self._add_table("دستور کارها", data["wos"],
                             ["شناسه", "عنوان", "نوع", "وضعیت", "ثبت", "اتمام", "دپارتمان", "پرسنل انجام‌دهنده",
                              "هزینه (ریال)"], 1, "دستور کاری برای این تجهیز ثبت نشده است.")
        if tw is not None:
            tw.setToolTip("برای دیدن جزئیات دستور کار دوبار کلیک کنید")
            tw.doubleClicked.connect(lambda idx, t=tw: self._open_wo(t, idx))
        self._add_table("درخواست‌های تعمیر", data["rrs"],
                        ["شناسه", "اعلام خرابی", "واحد متقاضی", "درخواست‌دهنده", "وضعیت", "اتمام", "شرح"],
                        6, "درخواست تعمیری با نام یا کد این دستگاه ثبت نشده است.")
        self._add_table("بازرسی‌ها", data["inspections"],
                        ["شناسه", "قالب", "بازرس", "وضعیت", "نتیجه", "شروع", "پایان"], 1,
                        "بازرسی‌ای برای این تجهیز ثبت نشده است.")
        self._add_table("قطعات مصرفی", data["parts"],
                        ["کد قطعه", "نام قطعه", "مقدار کل", "واحد", "تعداد دستور کار", "آخرین دستور کارها"], 1,
                        "در دستور کارهای این تجهیز قطعه‌ای ثبت نشده است.")
        if data["meter"]:
            self._add_table("ساعت‌شمار", data["meter"],
                            ["روز", "عدد ساعت‌شمار", "کارکرد از قبلی", "ریست", "ثبت‌کننده", "یادداشت"], 5, "")
        self.tabs.setCurrentIndex(tab)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("✕  بستن")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        col.addLayout(bottom)

    def _files_title(self):
        n = len(self.files.items)
        return f"عکس‌ها و پیوست‌ها ({n})" if n else "عکس‌ها و پیوست‌ها"

    def _files_changed(self):
        self.changed = True
        self.tabs.setTabText(self.TAB_FILES, self._files_title())

    def _build_info(self):
        data = self.data
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setSpacing(10)
        top = QHBoxLayout()
        card = Card()
        card.layout_.addWidget(section_title("📋  مشخصات"))
        card.layout_.addWidget(_info_grid(data["fields"], columns=2))
        top.addWidget(card, 3)
        photo = next((a for a in data["attachments"] if a["kind"] == "photo"), None)
        if photo is not None:
            pcard = Card()
            pcard.layout_.addWidget(section_title("🖼️  عکس"))
            self.cover = QLabel("…")
            self.cover.setAlignment(Qt.AlignCenter)
            self.cover.setMinimumSize(220, 180)
            pcard.layout_.addWidget(self.cover, 1)
            top.addWidget(pcard, 2)
            _show_photo_later(self.cover, photo["id"], 320)
        lay.addLayout(top)
        card = Card()
        card.layout_.addWidget(section_title("📊  خلاصه سوابق"))
        card.layout_.addWidget(_info_grid(data["summary"], columns=4))
        lay.addWidget(card)
        for title, key in (("🔧  مشخصات فنی", "specifications"), ("📝  یادداشت", "notes")):
            card = Card()
            card.layout_.addWidget(section_title(title))
            text = QLabel(rtl.t(data[key] or "—"))
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            card.layout_.addWidget(text)
            lay.addWidget(card)
        lay.addStretch(1)
        self.tabs.addTab(_scroll(body), "مشخصات")

    def _add_table(self, title, rows, headers, stretch, empty_text):
        if not rows:
            if empty_text:
                self.tabs.addTab(_empty(empty_text), title)
            return None
        tw = _table(headers, rows, stretch)
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(4, 4, 4, 4)
        v.addWidget(tw)
        self.tabs.addTab(box, f"{title} ({len(rows)})")
        return tw

    def _open_wo(self, tw, index):
        item = tw.item(index.row(), 0)
        if item is None:
            return
        row = self.data["wos"][int(item.data(Qt.UserRole))]
        from qt_app.report_details import show_work_order
        show_work_order(self, int(row[0]))


def _show_photo_later(label, attachment_id, size):
    """Read a photo in the background and show it scaled in label."""
    from database.equipment_files import attachment_data
    from qt_app.widgets import run_async

    def done(result):
        try:
            if result is None:
                label.setText("—")
                return
            pix = QPixmap()
            if not pix.loadFromData(result[1]):
                label.setText(rtl.t("پیش‌نمایش این عکس ممکن نیست"))
                return
            label.setPixmap(pix.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            label.setToolTip(result[0])
        except RuntimeError:          # the window was closed meanwhile
            pass

    def failed(_msg):
        try:
            label.setText(rtl.t("عکس خوانده نشد"))
        except RuntimeError:
            pass

    run_async(attachment_data, attachment_id, on_done=done, on_fail=failed)


# ===========================================================================
# attachments
# ===========================================================================

class AttachmentsPanel(QWidget):
    """Photos and files of one machine: add (several at once), open, save a copy,
    description, delete; photos are previewed beside the list."""
    changed = Signal()

    def __init__(self, parent, equipment_id, items, ready=True):
        super().__init__(parent)
        self.equipment_id = equipment_id
        self.items = list(items)
        self.ready = ready
        can_edit = _can_edit()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        if not ready:
            from database.equipment_files import NOT_READY
            lay.addWidget(_empty(NOT_READY))
            return
        from database.equipment_files import MAX_FILE_MB
        note = QLabel(rtl.t(f"عکس، PDF، نقشه، Word، Excel و هر فایل دیگر تا {MAX_FILE_MB} MB؛ "
                            "فایل‌ها در دیتابیس نگه داشته می‌شوند و همه کاربران آن‌ها را می‌بینند."))
        note.setObjectName("muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        bar = QHBoxLayout()
        self.add_b = QPushButton("➕ افزودن عکس / فایل")
        self.add_b.setObjectName("primary")
        self.open_b = QPushButton("👁️ باز کردن")
        self.save_b = QPushButton("💾 ذخیره نسخه")
        self.desc_b = QPushButton("✏️ توضیح")
        self.del_b = QPushButton("🗑️ حذف")
        self.del_b.setObjectName("danger")
        for b in (self.add_b, self.open_b, self.save_b, self.desc_b, self.del_b):
            bar.addWidget(b)
        bar.addStretch(1)
        lay.addLayout(bar)
        self.add_b.setVisible(can_edit)
        self.desc_b.setVisible(can_edit)
        self.del_b.setVisible(can_edit)
        self.add_b.clicked.connect(self.add_files)
        self.open_b.clicked.connect(self.open_selected)
        self.save_b.clicked.connect(self.save_selected)
        self.desc_b.clicked.connect(self.edit_description)
        self.del_b.clicked.connect(self.delete_selected)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        from qt_app.reports import table
        self.table = table(["", "نام فایل", "توضیح", "حجم", "ثبت‌کننده", "تاریخ"], [], stretch=2)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.doubleClicked.connect(lambda _i: self.open_selected())
        self.table.itemSelectionChanged.connect(self._preview)
        split.addWidget(self.table)
        side = QFrame()
        side.setObjectName("card")
        sv = QVBoxLayout(side)
        self.preview = QLabel(rtl.t("برای پیش‌نمایش، یک عکس را انتخاب کنید"))
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumSize(200, 200)
        sv.addWidget(self.preview, 1)
        split.addWidget(side)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        lay.addWidget(split, 1)
        self._fill()

    # ------------------------------------------------------------------
    def _fill(self):
        from database.equipment_files import size_text
        from qt_app.reports import fill_table
        rows = [["🖼️" if a["kind"] == "photo" else "📄", a["file_name"], a["description"], size_text(a["size"]),
                 a["uploaded_by"], _dt(a["uploaded_at"]) if a["uploaded_at"] else ""] for a in self.items]
        fill_table(self.table, rows, stretch=2)
        self._buttons()

    def _buttons(self):
        n = len(self.selected())
        self.open_b.setEnabled(n == 1)
        self.save_b.setEnabled(n >= 1)
        self.desc_b.setEnabled(n == 1)
        self.del_b.setEnabled(n >= 1)

    def selected(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        out = []
        for r in rows:
            item = self.table.item(r, 0)
            if item is not None and item.data(Qt.UserRole) is not None:
                out.append(self.items[int(item.data(Qt.UserRole))])
        return out

    def _preview(self):
        self._buttons()
        sel = self.selected()
        if len(sel) == 1 and sel[0]["kind"] == "photo":
            self.preview.setText("…")
            _show_photo_later(self.preview, sel[0]["id"], 420)
        elif len(sel) == 1:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(rtl.t(f"📄 {sel[0]['file_name']}\n\nبرای دیدن، «باز کردن» را بزنید."))
        else:
            self.preview.setPixmap(QPixmap())
            self.preview.setText(rtl.t("برای پیش‌نمایش، یک عکس را انتخاب کنید"))

    # ------------------------------------------------------------------
    def add_files(self):
        from qt_app.forms import Field, FormDialog, error, info
        from qt_app.progress import bulk, stop_note
        from database.equipment_files import add_attachment
        paths, _ = QFileDialog.getOpenFileNames(
            self, "انتخاب عکس یا فایل", "",
            "همه فایل‌ها (*);;عکس (*.jpg *.jpeg *.png *.bmp *.gif *.webp *.tif *.tiff);;PDF (*.pdf)")
        if not paths:
            return
        dlg = FormDialog(self, f"افزودن {len(paths)} فایل",
                         [Field("description", "توضیح (اختیاری)", "multiline", height=60,
                                hint="برای همه فایل‌های انتخاب‌شده؛ بعداً برای هر فایل جدا قابل تغییر است.")],
                         save_text="📎 افزودن", width=480)
        if dlg.exec() != QDialog.Accepted:
            return
        description = (dlg.result_values or {}).get("description") or ""
        user = perm.user_dict().get("full_name") or perm.user_dict().get("username") or ""
        outcomes, left = bulk(self, "افزودن فایل‌ها", paths,
                              lambda p: (True, add_attachment(self.equipment_id, p, description, user)),
                              describe=lambda p: os.path.basename(p))
        added = [msg for _p, ok, msg in outcomes if ok]
        for a in added:
            self.items.insert(0, a)
        failed = [f"{os.path.basename(p)}: {msg}" for p, ok, msg in outcomes if not ok]
        if left:
            failed.insert(0, stop_note(left))
        if added:
            self._fill()
            self.changed.emit()
        if failed:
            error(self, (f"{len(added)} فایل اضافه شد.\n\n" if added else "") + "اضافه نشد:\n• "
                  + "\n• ".join(failed[:10]))
        elif added:
            info(self, f"{len(added)} فایل اضافه شد.")

    def _read(self, item):
        """(name, bytes) read in the background, or None (cancelled / failed, already said)."""
        from qt_app.forms import error
        from qt_app.progress import run_task
        from database.equipment_files import attachment_data
        status, value = run_task(self, "خواندن فایل", attachment_data, item["id"],
                                 message=f"«{item['file_name']}» از دیتابیس خوانده می‌شود…")
        if status == "done" and value:
            return value
        if status == "failed":
            error(self, f"فایل خوانده نشد:\n{value}")
        elif status == "done":
            error(self, "این فایل دیگر وجود ندارد.")
        return None

    def open_selected(self):
        sel = self.selected()
        if len(sel) != 1:
            return
        got = self._read(sel[0])
        if got is None:
            return
        name, data = got
        folder = os.path.join(tempfile.gettempdir(), "GelaPM_files")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{sel[0]['id']}_{_safe_name(name)}")
        try:
            with open(path, "wb") as fh:
                fh.write(data)
        except OSError as exc:
            from qt_app.forms import error
            error(self, f"فایل موقت ساخته نشد (شاید همین فایل باز است):\n{exc}")
            return
        from qt_app.listing import open_file
        open_file(path)

    def save_selected(self):
        from qt_app.forms import info
        sel = self.selected()
        if not sel:
            return
        if len(sel) == 1:
            path, _ = QFileDialog.getSaveFileName(self, "ذخیره نسخه فایل", sel[0]["file_name"])
            if not path:
                return
            targets = [(sel[0], path)]
        else:
            folder = QFileDialog.getExistingDirectory(self, "پوشه ذخیره فایل‌ها")
            if not folder:
                return
            targets = [(a, os.path.join(folder, _safe_name(a["file_name"]))) for a in sel]
        saved = 0
        for item, path in targets:
            got = self._read(item)
            if got is None:
                break
            from qt_app.progress import save_file
            if not save_file(self, "ذخیره فایل", lambda out, d=got[1]: open(out, "wb").write(d), path):
                break
            saved += 1
        if saved:
            info(self, f"{saved} فایل ذخیره شد.")

    def edit_description(self):
        from qt_app.forms import Field, FormDialog
        from database.equipment_files import update_description
        sel = self.selected()
        if len(sel) != 1:
            return
        item = sel[0]

        def save(v):
            update_description(item["id"], v["description"])
            return True, "ذخیره شد."
        dlg = FormDialog(self, f"توضیح «{item['file_name']}»",
                         [Field("description", "توضیح", "multiline", height=80)],
                         values={"description": item["description"]}, on_save=save, width=480)
        if dlg.exec() == QDialog.Accepted and dlg.result_values is not None:
            item["description"] = str(dlg.result_values.get("description") or "").strip()
            self._fill()

    def delete_selected(self):
        from qt_app.forms import ask, error
        from database.equipment_files import delete_attachment
        sel = self.selected()
        if not sel:
            return
        names = "\n".join(f"• {a['file_name']}" for a in sel[:8]) + ("\n…" if len(sel) > 8 else "")
        if not ask(self, f"{len(sel)} فایل از پرونده این تجهیز حذف شود؟\n\n{names}\n\nاین کار قابل بازگشت نیست.",
                   title="حذف فایل", yes="حذف", no="انصراف", danger=True):
            return
        failed = []
        for a in sel:
            try:
                delete_attachment(a["id"])
                self.items = [x for x in self.items if x["id"] != a["id"]]
            except Exception as exc:
                failed.append(f"{a['file_name']}: {exc}")
        self._fill()
        self.preview.setPixmap(QPixmap())
        self.preview.setText("")
        self.changed.emit()
        if failed:
            error(self, "حذف نشد:\n• " + "\n• ".join(failed))


def _safe_name(name):
    keep = "".join(ch if ch not in '<>:"/\\|?*' else "_" for ch in str(name or "file"))
    return keep.strip() or "file"


def _can_edit():
    try:
        return perm.allows(("admin", "manager", "technician"), "equipment", "write")
    except Exception:
        return False


# ===========================================================================
# open it
# ===========================================================================

def open_equipment_file(parent, equipment_id, tab=0) -> bool:
    """Read in the background (wait window with «انصراف»), then show. True when files changed."""
    from qt_app.forms import error
    from qt_app.progress import run_task
    status, data = run_task(parent, "پرونده تجهیز", load, int(equipment_id),
                            message="همه اطلاعات این تجهیز در حال خواندن است…")
    if status == "cancelled":
        return False
    if status == "failed":
        error(parent, f"پرونده تجهیز خوانده نشد:\n{data}")
        return False
    if data is None:
        error(parent, "تجهیز یافت نشد.")
        return False
    dlg = EquipmentFileDialog(parent, data, tab=tab)
    dlg.exec()
    return dlg.changed
