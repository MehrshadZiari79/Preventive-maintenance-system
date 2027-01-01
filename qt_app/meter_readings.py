"""
«ساعت‌شمار دستگاه‌ها» - hour-meter readings of the machines (every role).

Once a week (or every few days) the number on each machine's hour meter is
typed in the «عدد جدید» column and saved. PMs «بر اساس ساعت کار ماشین» use
these numbers (database/pm_meter.py): when a machine reaches the last 10 %
of its interval (or the days limit comes) the PM work order is made at once.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from qt_app import perm, rtl
from qt_app.forms import DateEdit, Field, FormDialog, ask, busy, error, info, parse_number, today, warn
from qt_app.widgets import Card, Page, PageHeader, run_async

RED, ORANGE, GREEN, GRAY = "#C0392B", "#B45309", "#15803D", "#64748B"
# most important first (right): the machine, the number to type, what it means
COLUMNS = [("machine", "دستگاه", 200), ("new", "عدد جدید ✏️", 105), ("last", "آخرین عدد", 95),
           ("days", "روز از آخرین ثبت", 105), ("state", "وضعیت", 150), ("next", "PM بعدی در", 95),
           ("left", "مانده (ساعت)", 95), ("last_day", "تاریخ آخرین ثبت", 110)]
C = {key: i for i, (key, _t, _w) in enumerate(COLUMNS)}
NEW_COL = C["new"]


def _jalali(value):
    from utils.date_helpers import to_jalali_date_str
    return to_jalali_date_str(value) if value else "—"


def _h(value):
    from database.pm_meter import hours_text
    return hours_text(value) if value is not None else "—"


class _Item(QTableWidgetItem):
    """Read-only cell that sorts by its number when it has one."""

    def __init__(self, text, key=None, colour=None, bold=False):
        super().__init__(rtl.t(str(text)))
        self._key = key
        self.setFlags(self.flags() & ~Qt.ItemIsEditable)
        self.setTextAlignment(Qt.AlignCenter)
        if colour:
            self.setForeground(QBrush(QColor(colour)))
        if bold:
            f = self.font()
            f.setBold(True)
            self.setFont(f)

    def __lt__(self, other):
        # (QTableWidgetItem.__lt__ of PySide calls back into this method and
        # crashed the program: compare here only)
        a, b = self._key, getattr(other, "_key", None)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                pass
        if (a is None) != (b is None):
            return a is None            # empty cells first
        return self.text() < other.text()


class MeterReadingsPage(Page):
    title = "ساعت‌شمار دستگاه‌ها"

    def __init__(self, parent=None):
        super().__init__(parent)
        from database import pm_meter
        self.meter = pm_meter
        self.rows = []
        self.selected_eq = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(PageHeader(
            "ساعت‌شمار دستگاه‌ها",
            "عدد ساعت‌شمار دستگاه‌ها را هر هفته (یا هر چند روز) وارد کنید؛ PMهای «بر اساس ساعت کار» "
            "با همین عددها خودکار دستورکار می‌شوند.", "🔢"))
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(20, 12, 20, 16)
        lay.setSpacing(10)
        col.addWidget(body, 1)
        if not pm_meter.available(refresh=True):
            card = Card()
            msg = QLabel("این بخش هنوز روی پایگاه داده فعال نشده است.\n\n"
                         "مدیر سیستم یک بار «db_setup.bat» را (روی رایانه‌ای که برنامه را می‌سازد) اجرا کند؛ "
                         "بعد از آن این صفحه و گزینه‌ی «بر اساس ساعت کار ماشین» در فرم PM فعال می‌شوند.")
            msg.setWordWrap(True)
            card.layout_.addWidget(msg)
            lay.addWidget(card)
            lay.addStretch(1)
            self.table = None
            return

        from qt_app.widgets import AdaptiveBar
        bar = AdaptiveBar()
        self.day = DateEdit()
        self.day.set(today())
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  جستجوی دستگاه (نام یا کد)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_search)
        self.only = QCheckBox("فقط دستگاه‌های دارای PM ساعتی")
        self.only.setChecked(True)
        self.only.toggled.connect(lambda _c: self.reload())
        bar.group(QLabel("تاریخ ثبت:"), self.day, self.search, self.only)
        self.save_b = QPushButton("💾 ذخیره عددهای واردشده")
        self.save_b.setObjectName("primary")
        self.save_b.clicked.connect(self.save)
        self.count = QLabel("")
        self.count.setObjectName("countLabel")
        self.hist_b = QPushButton("📜 سابقه و تعویض ساعت‌شمار")
        self.hist_b.setCheckable(True)
        self.hist_b.setToolTip("سابقه‌ی ثبت‌های دستگاه انتخاب‌شده، حذف ثبت، تعویض ساعت‌شمار")
        self.hist_b.toggled.connect(self._toggle_side)
        self.print_b = QPushButton("🖨️ برگه بازدید (PDF)")
        self.print_b.setToolTip("فهرست دستگاه‌های همین جدول با ستون خالی برای نوشتن عدد ساعت‌شمار در بازدید")
        self.print_b.clicked.connect(self.print_round)
        self._side_auto = True          # shown / hidden by the window width until the button is used
        bar.group(None, self.count, self.print_b, self.hist_b, self.save_b)
        lay.addWidget(bar)
        hint = QLabel("عدد روی ساعت‌شمار هر دستگاه را در ستون «عدد جدید» بنویسید و «ذخیره» را بزنید "
                      "(عدد خودِ ساعت‌شمار، نه ساعت‌های اضافه‌شده). اگر ساعت‌شمار عوض یا صفر شده، "
                      "دستگاه را انتخاب کنید و «🔁 تعویض ساعت‌شمار» را بزنید.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([c[1] for c in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.AllEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.itemSelectionChanged.connect(self._selected)
        from qt_app import columns
        columns.fit(self.table, stretch=0, widths={i: c[2] for i, c in enumerate(COLUMNS)}, key="meter/machines",
                    content=False)
        split.addWidget(self.table)

        side = Card()
        self.hist_title = QLabel("سابقه‌ی ثبت‌ها")
        self.hist_title.setStyleSheet("font-weight: bold;")
        side.layout_.addWidget(self.hist_title)
        self.hist = QTableWidget(0, 5)
        self.hist.setHorizontalHeaderLabels(["تاریخ", "عدد ساعت‌شمار", "کارکرد از ثبت قبلی", "ثبت‌کننده", "توضیح"])
        self.hist.verticalHeader().setVisible(False)
        self.hist.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.hist.setSelectionMode(QAbstractItemView.SingleSelection)
        self.hist.setEditTriggers(QAbstractItemView.NoEditTriggers)
        columns.fit(self.hist, stretch=4, key="meter/history", minimums={0: 95, 1: 90})
        side.layout_.addWidget(self.hist, 1)
        buttons = QHBoxLayout()
        self.del_b = QPushButton("🗑️ حذف ثبت")
        self.del_b.setToolTip("ثبتِ انتخاب‌شده در جدول سابقه حذف می‌شود")
        self.del_b.clicked.connect(self.delete_selected)
        self.reset_b = QPushButton("🔁 تعویض ساعت‌شمار")
        self.reset_b.setToolTip("ساعت‌شمار دستگاه عوض یا صفر شده است")
        self.reset_b.clicked.connect(self.replace_counter)
        buttons.addWidget(self.del_b)
        buttons.addWidget(self.reset_b)
        buttons.addStretch(1)
        side.layout_.addLayout(buttons)
        side.setMinimumWidth(280)
        self.side = side
        split.addWidget(side)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 2)
        split.setSizes([5000, 1900])
        lay.addWidget(split, 1)
        self._side_enabled(False)
        self._loading = False
        self._auto_switch = True        # not a click of the user
        try:
            self.hist_b.setChecked(True)
        finally:
            self._auto_switch = False

    # side panel: beside the table on wide windows; on a laptop the machines
    # table needs the room, so it opens with the button
    def _toggle_side(self, on):
        if self.sender() is self.hist_b and not getattr(self, "_auto_switch", False):
            self._side_auto = False
        self.side.setVisible(on)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "table", None) is None or not getattr(self, "_side_auto", False):
            return
        want = self.width() >= 1150
        if self.hist_b.isChecked() != want:
            self._auto_switch = True
            try:
                self.hist_b.setChecked(want)
            finally:
                self._auto_switch = False

    # ------------------------------------------------------------------ data
    def refresh(self):
        self.reload()

    def reload(self):
        if self.table is None or self._loading:
            return
        self._loading = True
        only = self.only.isChecked()
        run_async(lambda: self.meter.overview(only_with_plans=only), on_done=self._loaded,
                  on_fail=self._failed)

    def _failed(self, message):
        self._loading = False
        error(self, f"خواندن ساعت‌شمارها ممکن نشد:\n{message}")

    def _loaded(self, rows):
        self._loading = False
        typed = self._typed()          # keep numbers typed but not saved yet
        self.rows = rows or []
        t = self.table
        t.setSortingEnabled(False)
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(self.rows))
        for r, row in enumerate(self.rows):
            name = _Item(f"{row['name']}  ·  {row['code']}" if row["code"] else row["name"])
            name.setData(Qt.UserRole, row["equipment_id"])
            name.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            t.setItem(r, 0, name)
            t.setItem(r, C["last"], _Item(_h(row["last_counter"]), row["last_counter"], bold=True))
            t.setItem(r, C["last_day"], _Item(_jalali(row["last_day"]), row["last_day"]))
            days = row["days"]
            t.setItem(r, C["days"], _Item("—" if days is None else days, days,
                                          RED if row["stale"] else None))
            new = QTableWidgetItem(typed.get(row["equipment_id"], ""))
            new.setTextAlignment(Qt.AlignCenter)
            new.setBackground(QBrush(QColor(255, 250, 225)))
            new.setToolTip("عدد امروزِ ساعت‌شمار این دستگاه")
            t.setItem(r, NEW_COL, new)
            plans = row["plans"]
            if plans:
                first = min(plans, key=lambda p: p["remaining_hours"])
                nxt = _h(first["next_due_hours"]) + (f"  (+{len(plans) - 1})" if len(plans) > 1 else "")
                left = first["remaining_hours"]
                state, colour = self._state(row, plans)
                t.setItem(r, C["next"], _Item(nxt, first["next_due_hours"]))
                t.item(r, C["next"]).setToolTip("\n".join(
                    f"{p['title']}: PM در {_h(p['next_due_hours'])} (هر {_h(p['interval_hours'])} ساعت"
                    f"{' یا ' + str(p['max_days']) + ' روز' if p.get('max_days') else ''})" for p in plans))
                t.setItem(r, C["left"], _Item(_h(left), left, RED if left <= 0 else None))
                t.setItem(r, C["state"], _Item(state, None, colour))
                t.item(r, C["state"]).setToolTip(self._state_tip(row, plans))
            else:
                for key in ("next", "left"):
                    t.setItem(r, C[key], _Item("—"))
                t.setItem(r, C["state"], _Item("بدون PM ساعتی", None, GRAY))
        t.blockSignals(False)
        t.setSortingEnabled(True)
        self._apply_search()
        stale = sum(1 for r in self.rows if r["stale"])
        self.count.setText(rtl.t(f"{len(self.rows)} دستگاه" + (f"  ·  {stale} بدون ثبت اخیر" if stale else "")))
        if self.selected_eq is not None:
            for r in range(t.rowCount()):
                if t.item(r, 0).data(Qt.UserRole) == self.selected_eq:
                    t.setCurrentCell(r, 0)
                    break
        self._load_history()

    @staticmethod
    def _state(row, plans):
        from database.pm_meter import STALE_DAYS
        if any(p.get("reached") for p in plans):
            p = next(p for p in plans if p.get("reached"))
            why = "روز" if p.get("reason") == "days" and not p.get("reached_hours") else "ساعت"
            return f"⚠ {p['lead_percent']}٪ پایانی ({why})", ORANGE
        if row["days"] is None:
            return "بدون ثبت", RED
        if row["stale"]:
            return f"ثبت قدیمی (+{STALE_DAYS} روز)", RED
        return "عادی", GREEN

    @staticmethod
    def _state_tip(row, plans):
        from database.pm_meter import STALE_DAYS
        lines = []
        for p in plans:
            if p.get("reached"):
                why = ("مهلت زمانی PM نزدیک است" if p.get("reason") == "days" and not p.get("reached_hours")
                       else "ساعت کار به درصد پایانی دوره رسیده")
                lines.append(f"{p['title']}: {why}؛ دستورکار PM ساخته می‌شود (یا ساخته شده).")
            else:
                lines.append(f"{p['title']}: دستورکار در ساعت‌شمار {_h(p['trigger_counter'])} ساخته می‌شود.")
        if row["stale"]:
            lines.append(f"بیش از {STALE_DAYS} روز است که عدد ساعت‌شمار ثبت نشده.")
        return "\n".join(lines)

    def _apply_search(self):
        if self.table is None:
            return
        needle = self.search.text().strip().lower()
        variants = [v.lower() for v in rtl.search_variants(needle)] if needle else []
        for r in range(self.table.rowCount()):
            text = self.table.item(r, 0).text().lower()
            self.table.setRowHidden(r, bool(variants) and not any(v in text for v in variants))

    def _typed(self):
        out = {}
        if self.table is None:
            return out
        for r in range(self.table.rowCount()):
            item, name = self.table.item(r, NEW_COL), self.table.item(r, 0)
            if item is not None and name is not None and item.text().strip():
                out[name.data(Qt.UserRole)] = item.text().strip()
        return out

    # --------------------------------------------------------------- history
    def _side_enabled(self, on):
        for w in (self.del_b, self.reset_b):
            w.setEnabled(on)

    def _selected(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.table.item(rows[0].row(), 0)
        if item is None:
            return
        eq = item.data(Qt.UserRole)
        if eq != self.selected_eq:
            self.selected_eq = eq
            self._load_history()

    def _load_history(self):
        eq = self.selected_eq
        row = next((r for r in self.rows if r["equipment_id"] == eq), None)
        self._side_enabled(row is not None)
        if row is None:
            self.hist.setRowCount(0)
            self.hist_title.setText("سابقه‌ی ثبت‌ها (یک دستگاه را انتخاب کنید)")
            return
        self.hist_title.setText(rtl.t(f"سابقه‌ی ثبت‌های «{row['name']}»"))
        run_async(lambda: self.meter.history(eq), on_done=lambda items, e=eq: self._history(e, items))

    def _history(self, eq, items):
        if eq != self.selected_eq:
            return
        self.history_items = items or []
        h = self.hist
        h.setRowCount(len(self.history_items))
        for r, it in enumerate(self.history_items):
            day = _Item(_jalali(it["day"]))
            day.setData(Qt.UserRole, it["id"])
            h.setItem(r, 0, day)
            h.setItem(r, 1, _Item(_h(it["counter"]), bold=it["latest"],
                                  colour=ORANGE if it["reset"] else None))
            gain = "تعویض ساعت‌شمار" if it["reset"] else ("—" if it["gain"] is None else _h(it["gain"]))
            h.setItem(r, 2, _Item(gain))
            h.setItem(r, 3, _Item(it["by"] or "—"))
            note = _Item(it["note"] or "")
            note.setTextAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter)
            h.setItem(r, 4, note)

    # ----------------------------------------------------------------- save
    def save(self):
        try:
            day = self.day.value()
        except ValueError:
            day = None
        if day is None:
            warn(self, "تاریخ ثبت را درست وارد کنید (مثل 1405/09/21).")
            return
        entries, bad = [], []
        names = {r["equipment_id"]: r["name"] for r in self.rows}
        for eq, text in self._typed().items():
            try:
                value = parse_number(text)
            except ValueError:
                value = None
            if value is None:
                bad.append(f"• {names.get(eq, eq)}: «{text}» عدد نیست")
            else:
                entries.append((eq, day, value))
        if bad:
            warn(self, "این عددها درست نیستند (فقط رقم بنویسید):\n\n" + "\n".join(bad))
            return
        if not entries:
            info(self, "عددی وارد نشده است.\n\nعدد ساعت‌شمار هر دستگاه را در ستون «عدد جدید ✏️» بنویسید.")
            return
        uid = perm.user_dict().get("id")
        with busy():
            saved, errors = self.meter.save_readings(entries, user_id=uid)
            for eq, value in saved:
                perm.log("CREATE", "meter_reading", eq, f"ساعت‌شمار {names.get(eq, eq)}: {_h(value)} ({_jalali(day)})")
            made = self._make_work_orders([eq for eq, _v in saved])
        done = {eq for eq, _v in saved}
        for r in range(self.table.rowCount()):
            name = self.table.item(r, 0)
            if name is not None and name.data(Qt.UserRole) in done:
                self.table.item(r, NEW_COL).setText("")
        lines = [f"✅ {len(saved)} عدد ذخیره شد."]
        if made:
            lines.append(f"\n📋 {made} دستورکار PM ساعتی ساخته شد (دستگاه‌هایی که به درصد پایانی دوره‌ی PM رسیدند).")
        if errors:
            lines.append("\nاین عددها ذخیره نشدند:")
            lines += [f"• {names.get(eq, eq)}: {msg}" for eq, msg in errors]
        (warn if errors else info)(self, "\n".join(lines))
        self.reload()

    def _make_work_orders(self, equipment_ids):
        """Due PMs become work orders now (as the automatic PM service does).
        Returns how many hour-based PM work orders of these machines were made."""
        if not equipment_ids:
            return 0
        try:
            from sqlalchemy import func
            from database.db import SessionLocal
            from database.models import PMSchedule
            from database.work_order import WorkOrder
            from services.pm_service import PMService

            def count():
                s = SessionLocal()
                try:
                    ids = [i for (i,) in s.query(PMSchedule.id).filter(
                        PMSchedule.equipment_id.in_(list(equipment_ids)),
                        PMSchedule.frequency == self.meter.HOURS)]
                    if not ids:
                        return 0
                    return s.query(func.count(WorkOrder.id)).filter(WorkOrder.schedule_id.in_(ids)).scalar() or 0
                finally:
                    s.close()
            before = count()
            self.meter.sync_schedules(equipment_ids=equipment_ids)
            PMService(SessionLocal).generate_due_work_orders(days_ahead=1)
            return max(0, count() - before)
        except Exception as exc:
            print("meter readings: PM generation failed:", exc)
            return 0

    # ------------------------------------------------------------- printing
    def print_round(self):
        """«برگه بازدید»: the machines shown in the table (search and checkbox apply)."""
        from PySide6.QtWidgets import QFileDialog
        from qt_app.listing import ask_open, open_file
        from utils.date_helpers import jalali_stamp
        shown = []
        for r in range(self.table.rowCount()):
            if self.table.isRowHidden(r):
                continue
            eq = self.table.item(r, 0).data(Qt.UserRole)
            row = next((x for x in self.rows if x["equipment_id"] == eq), None)
            if row is not None:
                nxt = min((p["next_due_hours"] for p in row["plans"]), default=None)
                shown.append({"name": row["name"], "code": row["code"], "last_counter": row["last_counter"],
                              "last_day": row["last_day"], "next": nxt})
        if not shown:
            warn(self, "دستگاهی در جدول نیست.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره برگه بازدید", f"Meter_round_{jalali_stamp(False)}.pdf",
                                              "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        from qt_app.progress import save_file
        from services.pdf_service import export_meter_round_pdf
        if not save_file(self, f"برگه بازدید ({len(shown)} دستگاه)",
                         lambda out: export_meter_round_pdf(shown, out), path,
                         on_error=lambda msg: error(self, f"برگه ساخته نشد:\n{msg}")):
            return
        if ask_open(self, f"برگه بازدید ({len(shown)} دستگاه) ذخیره شد:\n{path}"):
            open_file(path)

    # ------------------------------------------------------ delete / replace
    def _history_selected(self):
        rows = self.hist.selectionModel().selectedRows() if self.hist.selectionModel() else []
        if not rows:
            return None
        r = rows[0].row()
        return self.history_items[r] if 0 <= r < len(getattr(self, "history_items", [])) else None

    def delete_selected(self):
        item = self._history_selected()
        if item is None:
            warn(self, "یک ثبت را از جدول «سابقه» انتخاب کنید.")
            return
        if not ask(self, f"ثبت {_h(item['counter'])} در {_jalali(item['day'])} حذف شود؟", title="حذف ثبت",
                   danger=True):
            return
        from database.db import SessionLocal
        s = SessionLocal()
        try:
            self.meter.delete_reading(s, item["id"])
            s.commit()
        except self.meter.MeterError as exc:
            s.rollback()
            warn(self, str(exc))
            return
        except Exception as exc:
            s.rollback()
            error(self, f"حذف نشد:\n{exc}")
            return
        finally:
            s.close()
        perm.log("DELETE", "meter_reading", self.selected_eq,
                 f"حذف ساعت‌شمار {_h(item['counter'])} ({_jalali(item['day'])})")
        self.meter.sync_schedules(equipment_ids=[self.selected_eq])
        self.reload()

    def replace_counter(self):
        eq = self.selected_eq
        row = next((r for r in self.rows if r["equipment_id"] == eq), None)
        if row is None:
            warn(self, "اول دستگاه را از جدول انتخاب کنید.")
            return
        fields = [
            Field("day", "تاریخ تعویض / صفر شدن", "date", required=True),
            Field("old", "آخرین عدد ساعت‌شمار قدیم", "number", minimum=0,
                  hint="اگر نمی‌دانید خالی بگذارید (از آخرین عدد ثبت‌شده حساب می‌شود)."),
            Field("new", "عدد ساعت‌شمار جدید", "number", required=True, minimum=0, default=0,
                  hint="معمولاً 0. کارکرد دستگاه و PMها از عدد قدیم ادامه پیدا می‌کنند."),
            Field("note", "توضیح", "text", max_length=150),
        ]

        def save(v):
            from database.db import SessionLocal
            s = SessionLocal()
            try:
                self.meter.add_reading(s, eq, v["day"], v["new"], user_id=perm.user_dict().get("id"),
                                       note=v["note"] or "تعویض / صفر شدن ساعت‌شمار", reset=True,
                                       old_counter_final=v["old"])
                s.commit()
                return True, "تعویض ساعت‌شمار ثبت شد."
            except self.meter.MeterError as exc:
                s.rollback()
                return False, str(exc)
            finally:
                s.close()

        dlg = FormDialog(self, f"🔁 تعویض / صفر شدن ساعت‌شمار «{row['name']}»", fields,
                         values={"day": today(), "new": 0, "old": row["last_counter"]}, on_save=save,
                         intro=f"آخرین عدد ثبت‌شده: {_h(row['last_counter'])} ({_jalali(row['last_day'])})")
        if dlg.exec() == QDialog.Accepted:
            perm.log("UPDATE", "meter_reading", eq, f"تعویض ساعت‌شمار {row['name']}")
            self.meter.sync_schedules(equipment_ids=[eq])
            info(self, dlg.result_message or "ثبت شد.")
            self.reload()
