"""
Spare parts used in work orders (v2.5.2.4) - the windows.

* UsedPartsEditor: the part list of «ارسال گزارش اتمام کار» and of
  «🔩 قطعات مصرفی» (work-order list): search a part by code or name, the
  amount (decimals allowed: متر، لیتر، کیلوگرم), add; amounts can be changed
  in the table; nothing is taken from the stock.
* parts_action: «🔩 قطعات مصرفی» on the work-order list (see / correct).
* import_action: «📥 ورود فهرست اقلام» on the spare-parts list (the warehouse
  list from Excel: کد کالا، شرح کالا، واحد، محل استقرار).
* usage_action: «📋 سوابق مصرف» of one spare part.

Data: database/wo_parts.py. The report tab is qt_app/parts_report.py.
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.forms import Choice, Line, error, info, warn


class UsedPartsEditor(QWidget):
    """Parts with amounts: value() -> [{part_id, quantity, note}] (checked by wo_parts.check)."""
    changed = Signal()

    def __init__(self, parent=None, read_only=False):
        super().__init__(parent)
        from database import wo_parts
        self.read_only = read_only
        self.items = wo_parts.catalog()
        self.labels = dict((v, t) for t, v in self.items)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        if not read_only:
            row = QHBoxLayout()
            self.pick = Choice(self.items, search=True)
            from qt_app.widgets import compact_combo
            compact_combo(self.pick, 14)
            self.pick.setMinimumWidth(160)
            self.pick.lineEdit().setPlaceholderText("کد کالا یا نام قطعه را بنویسید…")
            self.qty = Line()
            self.qty.setFixedWidth(80)
            self.qty.setText("1")
            self.qty.setPlaceholderText("مقدار")
            self.qty.setToolTip("مقدار مصرف؛ اعشار هم مجاز است (مثلاً 1.5 متر)")
            add = QPushButton("➕ افزودن")
            add.setToolTip("افزودن قطعه به فهرست (Enter در خانه مقدار هم اضافه می‌کند)")
            add.clicked.connect(self._add)
            self.qty.returnPressed.connect(self._add)
            self.pick.lineEdit().returnPressed.connect(lambda: self.qty.setFocus())
            row.addWidget(self.pick, 1)
            row.addWidget(QLabel("مقدار"))
            row.addWidget(self.qty)
            row.addWidget(add)
            col.addLayout(row)
            if not self.items:
                note = QLabel(rtl.t("فهرست قطعات یدکی خالی است؛ ابتدا در «قطعات یدکی» با «📥 ورود فهرست اقلام» "
                                    "فهرست انبار را وارد کنید."))
                note.setObjectName("muted")
                note.setWordWrap(True)
                col.addWidget(note)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["کد کالا", "شرح", "مقدار", "واحد"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(110)
        self.table.setMaximumHeight(230)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (0, 2, 3):
            head.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        if read_only:
            self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        col.addWidget(self.table)
        if not read_only:
            rm = QPushButton("🗑️ حذف قطعه انتخاب‌شده")
            rm.clicked.connect(self._remove)
            col.addWidget(rm, 0, Qt.AlignRight | Qt.AlignAbsolute)
        self._info = {}

    # ------------------------------------------------------------------
    def _add(self):
        from database.wo_parts import PartsError, parse_qty
        try:
            pid = self.pick.value()
        except ValueError:
            pid = None
        if pid is None:
            warn(self, "قطعه را از فهرست انتخاب کنید (کد یا بخشی از نام را بنویسید و از فهرست بزنید).")
            self.pick.setFocus()
            return
        try:
            qty = parse_qty(self.qty.text())
        except PartsError as exc:
            warn(self, str(exc))
            self.qty.setFocus()
            return
        self._append(pid, qty, add=True)
        self.pick.set(None)
        self.qty.setText("1")
        self.pick.setFocus()
        self.changed.emit()

    def _remove(self):
        r = self.table.currentRow()
        if r >= 0:
            self.table.removeRow(r)
            self.changed.emit()

    def _append(self, pid, qty, add=False, code=None, name=None, unit=None):
        from database.wo_parts import parse_qty, qty_text
        if pid is not None and pid not in self._info:
            from database.wo_parts import part_info
            self._info.update(part_info([pid]))
        p = self._info.get(pid) or {"part_number": code or "", "name": name or f"قطعه #{pid}", "unit": unit or ""}
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == pid and pid is not None:
                old = 0.0
                try:
                    old = parse_qty(self.table.item(r, 2).text())
                except ValueError:
                    pass
                self.table.item(r, 2).setText(qty_text(old + qty if add else qty))
                return
        r = self.table.rowCount()
        self.table.insertRow(r)
        for c, value in enumerate((p["part_number"], p["name"], qty_text(qty), p["unit"])):
            item = QTableWidgetItem(rtl.t(str(value)))
            if c != 2:
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            if c == 0:
                item.setData(Qt.UserRole, pid)
            self.table.setItem(r, c, item)

    def value(self):
        """[{part_id, quantity}] - quantity as typed (wo_parts.check turns it into a number)."""
        out = []
        for r in range(self.table.rowCount()):
            out.append({"part_id": self.table.item(r, 0).data(Qt.UserRole),
                        "quantity": self.table.item(r, 2).text()})
        return out

    def set(self, parts):
        self.table.setRowCount(0)
        for p in parts or []:
            self._append(p.get("part_id"), float(p.get("quantity") or 0), code=p.get("part_number"),
                         name=p.get("name"), unit=p.get("unit"))

    def focus_widget(self):
        return getattr(self, "pick", self.table)


# ===========================================================================
# «🔩 قطعات مصرفی» on the work-order list
# ===========================================================================

def can_edit(row):
    """Who may correct the parts: those who approve work orders always; the
    others (who may write work orders) until the work order is approved / rejected."""
    from qt_app import wo_actions
    if wo_actions.can_approve():
        return True
    return row.get("_status") not in ("APPROVED", "REJECTED") and wo_actions.can_create()


def parts_action(page, rows):
    from database import wo_parts
    if not wo_parts.available():
        warn(page, wo_parts.NOT_READY)
        return False
    row = rows[0]
    wo_id = int(row["id"])
    editable = can_edit(row)
    dlg = QDialog(page)
    dlg.setWindowTitle(f"قطعات مصرفی دستور کار {wo_id}")
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 14, 18, 14)
    head = QLabel(rtl.t(f"🔩 قطعات مصرفی دستور کار #{wo_id}"))
    head.setObjectName("pageTitle")
    head.setWordWrap(True)
    lay.addWidget(head)
    sub = QLabel(rtl.t(f"{row.get('title') or ''}  ·  {row.get('equipment') or ''}"
                       + (f" ({row.get('code')})" if row.get("code") else "")))
    sub.setObjectName("muted")
    sub.setWordWrap(True)
    lay.addWidget(sub)
    note = QLabel(rtl.t("فقط ثبت مصرف است؛ از موجودی انبار چیزی کم نمی‌شود."
                        + ("" if editable else "\nفقط مدیر می‌تواند قطعات دستور کار تأییدشده را تغییر دهد.")))
    note.setObjectName("muted")
    note.setWordWrap(True)
    lay.addWidget(note)
    editor = UsedPartsEditor(dlg, read_only=not editable)
    editor.set(wo_parts.parts_for(wo_id))
    lay.addWidget(editor, 1)
    err = QLabel("")
    err.setObjectName("formError")
    err.setWordWrap(True)
    err.hide()
    lay.addWidget(err)
    buttons = QHBoxLayout()
    if editable:
        save = QPushButton("💾 ذخیره")
        save.setObjectName("primary")
        buttons.addWidget(save)

        def do_save():
            try:
                clean = wo_parts.save_for(wo_id, editor.value(), perm.user_dict().get("full_name") or "")
            except wo_parts.PartsError as exc:
                err.setText("⚠  " + rtl.t(str(exc)))
                err.show()
                return
            dlg.message = f"{len(clean)} قطعه برای دستور کار #{wo_id} ثبت شد." if clean else \
                f"قطعات دستور کار #{wo_id} پاک شد."
            dlg.accept()
        save.clicked.connect(do_save)
    close = QPushButton("انصراف" if editable else "✕  بستن")
    close.clicked.connect(dlg.reject)
    buttons.addWidget(close)
    buttons.addStretch(1)
    lay.addLayout(buttons)
    dlg.resize(760, 520)
    dlg.message = ""
    if dlg.exec() == QDialog.Accepted and dlg.message:
        info(page, dlg.message)
        return True
    return False


# ===========================================================================
# spare-parts list: import the warehouse list, usage of one part
# ===========================================================================

def import_action(page, _rows):
    from database import wo_parts
    from qt_app.progress import run_task
    path, _ = QFileDialog.getOpenFileName(
        page, "فهرست اقلام انبار (Excel)", "", "Excel / CSV (*.xls *.xlsx *.csv);;همه فایل‌ها (*)")
    if not path:
        return False
    status, items = run_task(page, "خواندن فهرست اقلام", wo_parts.read_catalog_file, path,
                             message=f"«{os.path.basename(path)}» خوانده می‌شود…")
    if status == "cancelled":
        return False
    if status == "failed":
        error(page, f"فایل خوانده نشد:\n{items}")
        return False
    from qt_app.forms import ask
    sample = "\n".join(f"• {i['part_number']} · {i['name']} ({i['unit']}) · {i['location']}" for i in items[:5])
    if not ask(page, f"{len(items):,} قلم در فایل پیدا شد. نمونه:\n{sample}\n\n"
                     "کدهای تازه اضافه می‌شوند و کدهای موجود با شرح، واحد و محل جدید به‌روز می‌شوند.\n"
                     "چیزی حذف نمی‌شود و به موجودی دست زده نمی‌شود. ادامه می‌دهید؟",
               title="ورود فهرست اقلام", yes="📥 ورود", no="انصراف"):
        return False
    status, result = run_task(page, "ورود فهرست اقلام", wo_parts.import_catalog, items,
                              message=f"{len(items):,} قلم در دیتابیس ثبت می‌شود…", cancellable=False)
    if status != "done":
        error(page, f"فهرست وارد نشد (چیزی تغییر نکرد):\n{result}")
        return False
    info(page, f"فهرست اقلام وارد شد:\n\n"
               f"قلم تازه: {result['added']:,}\nبه‌روزشده: {result['updated']:,}\nبدون تغییر: {result['same']:,}")
    return True


def usage_action(page, rows):
    from database import wo_parts
    from qt_app.progress import run_task
    part = rows[0]
    status, records = run_task(page, "سوابق مصرف", wo_parts.usage_records, None, None, int(part["id"]),
                               message="دستور کارهایی که این قطعه در آن‌ها مصرف شده خوانده می‌شود…")
    if status == "cancelled":
        return False
    if status == "failed":
        error(page, f"سوابق خوانده نشد:\n{records}")
        return False
    from qt_app.reports import table
    from qt_app.sections import _dt
    from database.wo_parts import qty_text
    from qt_app.data import STATUS_FA, TYPE_FA
    total = sum(r["quantity"] for r in records)
    dlg = QDialog(page)
    dlg.setWindowTitle(f"سوابق مصرف {part.get('part_number') or ''}")
    lay = QVBoxLayout(dlg)
    lay.setContentsMargins(18, 14, 18, 14)
    head = QLabel(rtl.t(f"📋 {part.get('part_number') or ''} · {part.get('name') or ''}"))
    head.setObjectName("pageTitle")
    head.setWordWrap(True)
    lay.addWidget(head)
    sub = QLabel(rtl.t(f"{len({r['wo_id'] for r in records}):,} دستور کار · مجموع مصرف "
                       f"{qty_text(total)} {part.get('unit') or ''}" if records else "این قطعه هنوز در دستور کاری ثبت نشده است."))
    sub.setObjectName("muted")
    lay.addWidget(sub)
    rows_ = [[r["wo_id"], _dt(r["date"]) if r["date"] else "—", TYPE_FA.get(r["wo_type"], r["wo_type"]),
              STATUS_FA.get(r["wo_status"], r["wo_status"]), r["code"] or "—", r["equipment"] or "—",
              r["department"] or "—", qty_text(r["quantity"]), r["unit"]] for r in records]
    tw = table(["دستور کار", "تاریخ", "نوع", "وضعیت", "کد تجهیز", "تجهیز", "دپارتمان", "مقدار", "واحد"],
               rows_, stretch=5, sortable=True)
    tw.setToolTip("برای دیدن جزئیات دستور کار دوبار کلیک کنید")

    def open_wo(index):
        item = tw.item(index.row(), 0)
        if item is not None:
            from qt_app.report_details import show_work_order
            show_work_order(dlg, int(records[int(item.data(Qt.UserRole))]["wo_id"]))
    tw.doubleClicked.connect(open_wo)
    lay.addWidget(tw, 1)
    close = QPushButton("✕  بستن")
    close.clicked.connect(dlg.accept)
    lay.addWidget(close, 0, Qt.AlignLeft | Qt.AlignAbsolute)
    dlg.resize(980, 560)
    dlg.exec()
    return False


def parts_ready():
    """The work-order list shows «🔩 قطعات مصرفی» only after db_setup made the table."""
    try:
        from database import wo_parts
        return wo_parts.available()
    except Exception:
        return False
