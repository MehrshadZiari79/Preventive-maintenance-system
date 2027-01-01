"""
ساعت کار ماشین (views/machine_hours_view.py + views/machine_shift_sheet.py):

    برگه روزانه (شیفت)   every machine is a row: start, finish, output; the
                         stops of the selected machine on the side panel
    سوابق تجهیز          the daily totals (production_logs) with filters
    علل توقف (پارتو)     which stop reasons cost the most hours

Calculations: services/machine_time.py; saving: MachineShiftRepository.save_sheet
(the same code as the current program).
"""

from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from qt_app import perm, rtl
from qt_app.forms import Choice, DateEdit, Field, FormDialog, Line, ask, busy, error, info, warn
from qt_app.widgets import Card, Page, PageHeader

# (key, heading, width)
COLUMNS = (
    ("machine", "تجهیز", 220), ("start", "شروع", 70), ("end", "پایان", 70),
    ("pstop", "توقف برنامه‌ای", 100), ("ustop", "توقف خرابی", 90), ("pprod", "زمان تولید", 90),
    ("run", "کارکرد", 80), ("avail", "دسترس‌پذیری", 95), ("output", "تولید", 80), ("status", "وضعیت", 150),
)
KEYS = [c[0] for c in COLUMNS]
INACTIVE = {"inactive", "retired"}


def can_write():
    from auth.auth_manager import AuthManager
    if perm.role() == "technician":
        return True
    try:
        return bool(AuthManager.can_access("machine_hours", "write"))
    except Exception:
        return False


def can_delete():
    from auth.auth_manager import AuthManager
    try:
        return bool(AuthManager.can_access("machine_hours", "delete"))
    except Exception:
        return False


def _repo():
    from database.db import SessionLocal
    from database.machine_shift_repository import MachineShiftRepository
    return MachineShiftRepository(SessionLocal)


class DailySheet(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        from database.machine_shift import CATEGORY_LABEL, CATEGORY_PLANNED, DOWNTIME_CATEGORIES
        from database.machine_shift_repository import BASIC_SHIFT_NAME
        from utils.date_helpers import tehran_today
        self.LABEL, self.PLANNED = CATEGORY_LABEL, CATEGORY_PLANNED
        self.reasons = [(label + ("  (برنامه‌ریزی‌شده)" if planned else ""), code)
                        for code, label, planned in DOWNTIME_CATEGORIES]
        self.repo = _repo()
        self.can_write = can_write()
        self.can_configure = perm.role() in ("admin", "manager")
        self.user_name = perm.user_dict().get("username", "")
        self.full = self.repo.shift_tables_available()
        self.shifts = self.repo.get_shifts() if self.full else [dict(self.repo.get_shifts()[0], name=BASIC_SHIFT_NAME)]
        self.shift = self.shifts[0]
        self.day = tehran_today()
        self.rows = {}
        self.equipment = []
        self._filling = False
        self._selected = None

        col = QVBoxLayout(self)
        col.setContentsMargins(16, 12, 16, 12)
        col.setSpacing(8)
        from qt_app.widgets import AdaptiveBar, compact_combo
        bar = AdaptiveBar()
        prev_b = QPushButton("▶ روز قبل")
        prev_b.clicked.connect(lambda: self.change_day(self.day - dt.timedelta(days=1)))
        self.date = DateEdit()
        self.date.set(self.day)
        self.date.changed.connect(self._date_typed)
        next_b = QPushButton("روز بعد ◀")
        next_b.clicked.connect(lambda: self.change_day(self.day + dt.timedelta(days=1)))
        self.weekday = QLabel("")
        self.weekday.setStyleSheet("font-weight: bold;")
        self.shift_box = Choice([(self._shift_text(s), i) for i, s in enumerate(self.shifts)])
        compact_combo(self.shift_box, 16)
        self.shift_box.setMinimumWidth(180)
        self.shift_box.currentIndexChanged.connect(self._shift_changed)
        bar.group(prev_b, self.date, next_b, self.weekday, QLabel("شیفت:"), self.shift_box, stretch_after=True)
        self.dirty = QLabel("")
        self.dirty.setStyleSheet("color: #B45309; font-weight: bold;")
        tail = [self.dirty]
        if self.can_configure and self.full:
            cfg = QPushButton("⚙️ شیفت‌ها")
            cfg.clicked.connect(self._configure_shifts)
            tail.append(cfg)
        if self.can_write:
            save = QPushButton("💾 ذخیره برگه")
            save.setObjectName("primary")
            save.setToolTip("Ctrl+S")
            save.clicked.connect(self.save)
            tail.append(save)
            QShortcut(QKeySequence("Ctrl+S"), self, activated=lambda: self.isVisible() and self.save())
        bar.group(*tail)
        col.addWidget(bar)

        filt = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("🔍  نام یا کد تجهیز…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._fill_table())
        self.category = compact_combo(Choice([], empty="همه دسته‌ها"), 10)
        self.category.currentIndexChanged.connect(lambda _i: self._fill_table())
        self.only_filled = QCheckBox("فقط ردیف‌های ثبت‌شده")
        self.only_filled.toggled.connect(lambda _v: self._fill_table())
        filt.addWidget(self.search, 2)
        filt.addWidget(QLabel("دسته:"))
        filt.addWidget(self.category, 1)
        filt.addWidget(self.only_filled)
        col.addLayout(filt)
        hint = QLabel(rtl.t("ساعت شروع و پایان را مثل 07:00 و میزان تولید را بنویسید (دوبار کلیک یا F2 روی خانه). "
                            "توقف‌های تجهیز انتخاب‌شده را در پنل کنار جدول ثبت کنید."
                            if self.full else
                            "حالت ساده: توقف‌ها را به دقیقه در جدول وارد کنید (جدول‌های شیفت هنوز ساخته نشده‌اند)."))
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        col.addWidget(hint)

        split = QSplitter(Qt.Horizontal)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels([c[1] for c in COLUMNS])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setDefaultSectionSize(34)
        # fitted to the window, adjustable by the user (qt_app/columns.py)
        from qt_app import columns
        columns.fit(self.table, stretch=0, widths={i: w for i, (_k, _t, w) in enumerate(COLUMNS)}, key="mh/sheet",
                    minimums={0: 200})
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._selection_changed)
        split.addWidget(self.table)
        split.addWidget(self._build_stops())
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        # the table gets the room; the stops panel stays usable (drag the handle to change)
        split.setSizes([3000, 900])
        self.split = split
        col.addWidget(split, 1)
        self.totals = QLabel("")
        self.totals.setObjectName("countLabel")
        self.totals.setWordWrap(True)
        col.addWidget(self.totals)
        self._load_equipment()
        self.load()

    # ------------------------------------------------------------------ ui
    def _build_stops(self):
        from qt_app.widgets import compact_combo
        box = Card()
        lay = box.layout_
        lay.setSpacing(6)
        self.stops_title = QLabel("توقف‌ها")
        self.stops_title.setObjectName("sectionTitle")
        self.stops_sub = QLabel("یک تجهیز را در جدول انتخاب کنید")
        self.stops_sub.setObjectName("muted")
        self.stops_sub.setWordWrap(True)
        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(self.stops_title)
        head.addWidget(self.stops_sub, 1)
        lay.addLayout(head)
        self.stops = QTableWidget(0, 5)
        self.stops.setHorizontalHeaderLabels(["از", "تا", "مدت", "علت", "توضیح"])
        self.stops.verticalHeader().setVisible(False)
        self.stops.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.stops.setSelectionBehavior(QAbstractItemView.SelectRows)
        from qt_app import columns
        columns.fit(self.stops, stretch=4, widths={0: 55, 1: 55, 2: 55, 3: 120}, key="mh/stops")
        lay.addWidget(self.stops, 1)
        row = QHBoxLayout()
        self.stop_from = Line()
        self.stop_from.setPlaceholderText("از 09:15")
        self.stop_to = Line()
        self.stop_to.setPlaceholderText("تا 09:40")
        for w in (self.stop_from, self.stop_to):
            w.setFixedWidth(74)
            row.addWidget(w)
        self.reason = compact_combo(Choice(self.reasons, empty="— علت —"), 8)
        self.reason.setMinimumWidth(100)
        row.addWidget(self.reason, 1)
        lay.addLayout(row)
        self.detail = Line()
        self.detail.setPlaceholderText("توضیح (اختیاری)")
        lay.addWidget(self.detail)
        row2 = QHBoxLayout()
        self.add_btn = QPushButton("➕ افزودن توقف")
        self.add_btn.clicked.connect(self._add_stop)
        self.del_btn = QPushButton("🗑️ حذف توقف")
        self.del_btn.clicked.connect(self._delete_stop)
        self.clear_btn = QPushButton("🧹 کار نکرد (پاک کردن ردیف)")
        self.clear_btn.setObjectName("dangerSoft")
        self.clear_btn.clicked.connect(self._clear_row)
        row2.addWidget(self.add_btn)
        row2.addWidget(self.del_btn)
        lay.addLayout(row2)
        lay.addWidget(self.clear_btn)
        box.setMinimumWidth(max(290, box.minimumSizeHint().width()))
        self._stops_enabled(False)
        return box

    @staticmethod
    def _shift_text(s):
        return f"{s['name']}  ({s['start']}–{s['end']})"

    def _shift_minutes(self):
        from services.machine_time import parse_clock
        return parse_clock(self.shift["start"]), parse_clock(self.shift["end"])

    def _stops_enabled(self, on):
        on = bool(on and self.can_write and self.full)
        for w in (self.stop_from, self.stop_to, self.reason, self.detail, self.add_btn, self.del_btn):
            w.setEnabled(on)
        self.clear_btn.setEnabled(bool(self._selected is not None and self.can_write))

    # ---------------------------------------------------------------- data
    def _row(self, eq_id):
        return self.rows.setdefault(eq_id, {
            "start": None, "end": None, "output": None, "events": [], "pstop_typed": 0, "ustop_typed": 0,
            "dirty": False, "source": None, "daily": None, "other_shifts": 0, "notes": ""})

    def _calc(self, r):
        from services.machine_time import compute_shift
        if self.full:
            return compute_shift(r["start"], r["end"], [(f, t, c) for f, t, c, _d in r["events"]], self.PLANNED)
        res = compute_shift(r["start"], r["end"], [], self.PLANNED)
        if res["window"] is not None:
            p, u = r["pstop_typed"] or 0, r["ustop_typed"] or 0
            res["planned_stop"], res["unplanned_stop"] = p, u
            res["planned_production"] = res["window"] - p
            res["run"] = res["planned_production"] - u
            res["availability"] = (res["run"] / res["planned_production"] * 100 if res["planned_production"] > 0 else None)
            if p + u > res["window"]:
                res["errors"].append("مجموع توقف‌ها بیشتر از فاصله شروع تا پایان است.")
        return res

    @staticmethod
    def _empty(r):
        return r["start"] is None and r["end"] is None and r["output"] is None

    def _load_equipment(self):
        from database.db import SessionLocal
        from database.equipment_repository import EquipmentRepository
        eqs = EquipmentRepository(SessionLocal).get_all_equipment() or []
        self.equipment = [e for e in eqs if str(e.get("status") or "").lower() not in INACTIVE]
        cats = sorted({(e.get("category") or "").strip() for e in self.equipment if e.get("category")})
        self.category.set_items([(c, c) for c in cats])

    def load(self):
        from services.machine_time import clock_of
        from utils.date_helpers import jalali_weekday_name
        self.rows = {}
        try:
            data = self.repo.load_sheet(self.day, self.shift["name"])
        except Exception as exc:
            error(self, f"خطا در بارگذاری برگه:\n{exc}")
            data = {}
        for eq_id, d in data.items():
            r = self._row(eq_id)
            r["source"] = d["source"]
            r["other_shifts"] = d.get("other_shifts", 0)
            r["notes"] = d.get("notes", "")
            r["output"] = d.get("output")
            if d["source"] == "shift":
                r["start"], r["end"] = clock_of(d["start"]), clock_of(d["end"])
                r["events"] = [(clock_of(e["start"]), clock_of(e["end"]), e["category"], e["detail"]) for e in d["events"]]
            else:
                r["daily"] = d.get("daily")
        self.weekday.setText(jalali_weekday_name(self.day))
        self._selected = None
        self._fill_table()
        self._show_stops(None)
        self._update_dirty()

    def _visible(self):
        words = rtl.latin_digits(self.search.text()).casefold().split()
        cat = self.category.currentData()
        out = []
        for e in self.equipment:
            text = f"{e.get('code') or ''} {e.get('name') or ''}".casefold()
            if words and not all(w in text for w in words):
                continue
            if cat and (e.get("category") or "").strip() != cat:
                continue
            if self.only_filled.isChecked():
                r = self.rows.get(e["id"])
                if not r or (self._empty(r) and r["source"] != "daily"):
                    continue
            out.append(e)
        return out

    def _values(self, e):
        from services.machine_time import fmt_clock, fmt_hm
        r = self.rows.get(e["id"]) or self._row(e["id"])
        name = f"{e.get('name') or ''}  ·  {e.get('code') or ''}"
        if r["source"] == "daily" and not r["dirty"] and r["start"] is None:
            d = r["daily"] or {}
            planned, oper = d.get("planned", 0), d.get("operating", 0)
            return {"machine": name, "start": "", "end": "", "pstop": "", "ustop": fmt_hm((d.get("downtime") or 0) * 60),
                    "pprod": fmt_hm(planned * 60), "run": fmt_hm(oper * 60),
                    "avail": f"{oper / planned * 100:.1f}%" if planned else "—",
                    "output": "" if r["output"] is None else str(r["output"]), "status": "ثبت روزانه (قدیمی)"}, "legacy"
        c = self._calc(r)
        tone = ""
        if self._empty(r):
            status = "● کار نکرد / حذف" if r["dirty"] else "—"
        elif c["errors"]:
            status, tone = "⚠ " + c["errors"][0][:40], "error"
        else:
            status = "● ذخیره نشده" if r["dirty"] else "✓ ثبت شده"
        if r["other_shifts"]:
            status += f"  (+{r['other_shifts']} شیفت)"
        av = c["availability"]
        if not tone and av is not None:
            tone = "bad" if av < 75 else "low" if av < 90 else "ok"
        if r["dirty"] and tone != "error":
            tone = "dirty"
        return {
            "machine": name, "start": fmt_clock(r["start"]), "end": fmt_clock(r["end"]),
            "pstop": (fmt_hm(c["planned_stop"]) if c["window"] is not None else "") if self.full else
                     (str(r["pstop_typed"] or "") if r["start"] is not None else ""),
            "ustop": (fmt_hm(c["unplanned_stop"]) if c["window"] is not None else "") if self.full else
                     (str(r["ustop_typed"] or "") if r["start"] is not None else ""),
            "pprod": fmt_hm(c["planned_production"]) if c["planned_production"] is not None else "",
            "run": fmt_hm(c["run"]) if c["run"] is not None else "",
            "avail": f"{av:.1f}%" if av is not None else "",
            "output": "" if r["output"] is None else str(r["output"]), "status": status,
        }, tone

    def _editable(self):
        return {"start", "end", "output"} if self.full else {"start", "end", "pstop", "ustop", "output"}

    def _fill_table(self):
        self._filling = True
        keep = self._selected
        self.table.setRowCount(0)
        editable = self._editable() if self.can_write else set()
        for e in self._visible():
            r = self.table.rowCount()
            self.table.insertRow(r)
            self._paint_row(r, e, editable)
            if e["id"] == keep:
                self.table.setCurrentCell(r, 0)
        self._filling = False
        self._update_totals()

    def _paint_row(self, r, e, editable=None):
        editable = self._editable() if editable is None and self.can_write else (editable or set())
        vals, tone = self._values(e)
        colors = {"error": "#FDEDED", "bad": "#FDEDED", "low": "#FFF5E6", "dirty": "#FFF9DB", "legacy": "#EEF2F6"}
        for c, key in enumerate(KEYS):
            item = self.table.item(r, c)
            if item is None:
                item = QTableWidgetItem()
                self.table.setItem(r, c, item)
            item.setText(vals[key])
            item.setData(Qt.UserRole, e["id"])
            item.setTextAlignment(int(Qt.AlignVCenter | (Qt.AlignRight if key in ("machine", "status") else Qt.AlignHCenter)))
            flags = Qt.ItemIsSelectable | Qt.ItemIsEnabled
            if key in editable:
                flags |= Qt.ItemIsEditable
            item.setFlags(flags)
            if tone in colors and key in ("status", "avail"):
                item.setBackground(QBrush(QColor(colors[tone])))
            else:
                item.setBackground(QBrush())

    def _row_of(self, eq_id):
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.UserRole) == eq_id:
                return r
        return -1

    def _refresh(self, eq_id):
        r = self._row_of(eq_id)
        e = next((x for x in self.equipment if x["id"] == eq_id), None)
        if r >= 0 and e:
            self._filling = True
            self._paint_row(r, e)
            self._filling = False
        self._update_totals()
        self._update_dirty()

    def _update_totals(self):
        from services.machine_time import fmt_hm
        pprod = run = ustop = output = filled = 0
        for r in self.rows.values():
            if (r["source"] == "daily" and r["start"] is None and not r["dirty"]) or self._empty(r):
                continue
            c = self._calc(r)
            if c["window"] is None:
                continue
            filled += 1
            pprod += c["planned_production"] or 0
            run += c["run"] or 0
            ustop += c["unplanned_stop"] or 0
            output += int(r["output"] or 0)
        avail = f"{run / pprod * 100:.1f}%" if pprod else "—"
        self.totals.setText(rtl.t(
            f"ثبت‌شده: {filled} از {len(self.equipment)} تجهیز   •   زمان تولید برنامه: {fmt_hm(pprod)}   •   "
            f"کارکرد: {fmt_hm(run)}   •   توقف غیربرنامه: {fmt_hm(ustop)}   •   دسترس‌پذیری: {avail}   •   تولید: {output:,}"))

    def _update_dirty(self):
        n = sum(1 for r in self.rows.values() if r["dirty"])
        self.dirty.setText(f"● {n} ردیف ذخیره نشده" if n else "")

    # ------------------------------------------------------------- editing
    def _item_changed(self, item):
        if self._filling:
            return
        from services.machine_time import parse_clock
        eq_id = item.data(Qt.UserRole)
        key = KEYS[item.column()]
        r = self._row(eq_id)
        text = rtl.latin_digits(item.text()).strip()
        try:
            if key in ("start", "end"):
                value = parse_clock(text)
                if value is not None and value == 1440:
                    value = 0
                if r[key] != value:
                    r[key] = value
                    if value is not None:
                        other = "end" if key == "start" else "start"
                        if r[other] is None:
                            s, e = self._shift_minutes()
                            r[other] = e if other == "end" else s
                    r["dirty"] = True
            elif key == "output":
                value = None if text == "" else int(float(text.replace(",", "")))
                if value is not None and value < 0:
                    raise ValueError(text)
                if r["output"] != value:
                    r["output"] = value
                    if value is not None and r["start"] is None:
                        r["start"], r["end"] = self._shift_minutes()
                    r["dirty"] = True
            else:
                value = int(float(text)) if text else 0
                if value < 0:
                    raise ValueError(text)
                k = "pstop_typed" if key == "pstop" else "ustop_typed"
                if r[k] != value:
                    r[k] = value
                    if r["start"] is None:
                        r["start"], r["end"] = self._shift_minutes()
                    r["dirty"] = True
        except ValueError:
            warn(self, "مقدار درست نیست. ساعت را مثل 07:30 و تولید را عدد صحیح بنویسید.")
        self._refresh(eq_id)
        if self._selected == eq_id:
            self._show_stops(eq_id)

    def _selection_changed(self):
        items = self.table.selectedItems()
        self._show_stops(items[0].data(Qt.UserRole) if items else None)

    def _show_stops(self, eq_id):
        from services.machine_time import fmt_clock, fmt_hm
        self._selected = eq_id
        self.stops.setRowCount(0)
        if eq_id is None:
            self.stops_title.setText("توقف‌ها")
            self.stops_sub.setText("یک تجهیز را در جدول انتخاب کنید")
            self._stops_enabled(False)
            return
        e = next((x for x in self.equipment if x["id"] == eq_id), {})
        r = self._row(eq_id)
        self.stops_title.setText(rtl.t(f"توقف‌ها — {e.get('name', '')}"))
        if not self.full:
            self.stops_sub.setText("در حالت ساده، توقف‌ها را به دقیقه در جدول وارد کنید.")
            self._stops_enabled(False)
            return
        if r["start"] is None:
            s, en = self._shift_minutes()
            self.stops_sub.setText(rtl.t(f"ساعت کار ثبت نشده؛ با افزودن توقف، ساعت شیفت ({fmt_clock(s)}–{fmt_clock(en)}) در نظر گرفته می‌شود."))
        else:
            c = self._calc(r)
            self.stops_sub.setText(rtl.t(f"کار: {fmt_clock(r['start'])} تا {fmt_clock(r['end'])}  •  "
                                         f"توقف برنامه‌ای {fmt_hm(c['planned_stop'])}  •  خرابی {fmt_hm(c['unplanned_stop'])}"))
        r["events"].sort(key=lambda ev: (ev[0] - (r["start"] or 0)) % 1440)
        for f, t, cat, detail in r["events"]:
            i = self.stops.rowCount()
            self.stops.insertRow(i)
            for c, text in enumerate((fmt_clock(f), fmt_clock(t), fmt_hm((t - f) % 1440 or 1440),
                                      self.LABEL.get(cat, cat), detail or "")):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignCenter if c < 3 else int(Qt.AlignRight | Qt.AlignVCenter))
                if self.PLANNED.get(cat):
                    item.setForeground(QBrush(QColor("#1D4ED8")))
                self.stops.setItem(i, c, item)
        self._stops_enabled(True)

    def _add_stop(self):
        from services.machine_time import parse_clock
        eq_id = self._selected
        if eq_id is None:
            return
        r = self._row(eq_id)
        try:
            f, t = parse_clock(self.stop_from.text()), parse_clock(self.stop_to.text())
        except ValueError:
            warn(self, "ساعت «از» و «تا» را به شکل 09:15 وارد کنید.")
            return
        if f is None or t is None:
            warn(self, "ساعت «از» و «تا» توقف را وارد کنید.")
            return
        code = self.reason.currentData()
        if not code:
            warn(self, "علت توقف را انتخاب کنید.")
            return
        f, t = f % 1440, t % 1440
        if r["start"] is None:
            r["start"], r["end"] = self._shift_minutes()
        trial = dict(r, events=r["events"] + [(f, t, code, self.detail.text().strip())])
        c = self._calc(trial)
        if c["errors"]:
            warn(self, "\n".join(c["errors"]))
            return
        r["events"] = trial["events"]
        r["dirty"] = True
        self.stop_from.clear()
        self.stop_to.clear()
        self.detail.clear()
        self._refresh(eq_id)
        self._show_stops(eq_id)
        self.stop_from.setFocus()

    def _delete_stop(self):
        eq_id = self._selected
        i = self.stops.currentRow()
        if eq_id is None or i < 0:
            return
        r = self._row(eq_id)
        if 0 <= i < len(r["events"]):
            del r["events"][i]
            r["dirty"] = True
            self._refresh(eq_id)
            self._show_stops(eq_id)

    def _clear_row(self):
        eq_id = self._selected
        if eq_id is None:
            return
        r = self._row(eq_id)
        if self._empty(r) and r["source"] is None:
            return
        if r["events"] and not ask(self, "این تجهیز در این شیفت کار نکرده است؟\nساعات و توقف‌های آن پاک می‌شود.",
                                   title="پاک کردن ردیف"):
            return
        r.update(start=None, end=None, output=None, events=[], pstop_typed=0, ustop_typed=0, dirty=True)
        if r["source"] == "daily":
            r["source"] = "daily-cleared"
        self._refresh(eq_id)
        self._show_stops(eq_id)

    # --------------------------------------------------------- navigation
    def confirm_leave(self):
        if not any(r["dirty"] for r in self.rows.values()):
            return True
        from PySide6.QtWidgets import QMessageBox
        box = QMessageBox(self)
        box.setWindowTitle("تغییرات ذخیره نشده")
        box.setText("تغییرات این برگه ذخیره شود؟")
        yes = box.addButton("ذخیره", QMessageBox.YesRole)
        no = box.addButton("ذخیره نشود", QMessageBox.NoRole)
        box.addButton("انصراف", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is yes:
            return self.save()
        return box.clickedButton() is no

    def change_day(self, day):
        if day is None or day == self.day:
            self.date.set(self.day)
            return
        if not self.confirm_leave():
            self.date.set(self.day)
            return
        self.day = day
        self.date.set(day)
        self.load()

    def _date_typed(self):
        try:
            day = self.date.value()
        except ValueError:
            warn(self, "تاریخ درست نیست؛ مثل 1404/08/25 بنویسید.")
            self.date.set(self.day)
            return
        self.change_day(day)

    def _shift_changed(self, index):
        if index < 0 or index >= len(self.shifts) or self.shifts[index] is self.shift:
            return
        if not self.confirm_leave():
            self.shift_box.blockSignals(True)
            self.shift_box.setCurrentIndex(self.shifts.index(self.shift))
            self.shift_box.blockSignals(False)
            return
        self.shift = self.shifts[index]
        self.load()

    # ---------------------------------------------------------------- save
    def save(self):
        from services.machine_time import to_datetime
        if not self.can_write:
            return False
        changes = {}
        for eq_id, r in self.rows.items():
            if not r["dirty"]:
                continue
            if self._empty(r):
                changes[eq_id] = None
                continue
            c = self._calc(r)
            name = next((x.get("name") for x in self.equipment if x["id"] == eq_id), eq_id)
            if r["start"] is None or r["end"] is None:
                return self._save_error(eq_id, f"{name}: ساعت شروع و پایان کار را وارد کنید.")
            if c["errors"]:
                return self._save_error(eq_id, f"{name}: " + c["errors"][0])
            s = r["start"]
            changes[eq_id] = {
                "start": to_datetime(self.day, s, s), "end": to_datetime(self.day, s, r["end"], is_end=True),
                "output": r["output"], "notes": r["notes"],
                "planned_stop": c["planned_stop"], "unplanned_stop": c["unplanned_stop"],
                "events": [{"start": to_datetime(self.day, s, f), "end": to_datetime(self.day, s, t, is_end=True),
                            "category": cat, "detail": d} for f, t, cat, d in r["events"]],
            }
        if not changes:
            return True
        try:
            with busy():
                ok, msg = self.repo.save_sheet(self.day, self.shift["name"], changes, self.user_name)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            error(self, msg, title="خطا در ذخیره")
            return False
        self.load()
        self.dirty.setText(f"✓ {len(changes)} ردیف ذخیره شد")
        return True

    def _save_error(self, eq_id, text):
        r = self._row_of(eq_id)
        if r >= 0:
            self.table.setCurrentCell(r, 0)
            self.table.scrollToItem(self.table.item(r, 0))
        warn(self, text, title="بررسی برگه")
        return False

    def _configure_shifts(self):
        from database.machine_shift_repository import BASIC_SHIFT_NAME
        from services.machine_time import fmt_clock, parse_clock
        if not self.confirm_leave():
            return
        fields = []
        values = {}
        for i in range(3):
            s = self.shifts[i] if i < len(self.shifts) else {"name": "", "start": "", "end": ""}
            fields += [Field(f"n{i}", f"نام شیفت {i + 1}", max_length=30), Field(f"s{i}", "شروع"), Field(f"e{i}", "پایان")]
            values.update({f"n{i}": s["name"], f"s{i}": s["start"], f"e{i}": s["end"]})

        def check(v):
            out, names = [], set()
            for i in range(3):
                name, s_t, e_t = v[f"n{i}"], v[f"s{i}"], v[f"e{i}"]
                if not name and not s_t and not e_t:
                    continue
                try:
                    s, e = parse_clock(s_t), parse_clock(e_t)
                except ValueError:
                    s = e = None
                if not name or s is None or e is None:
                    return f"n{i}", f"شیفت «{name or '؟'}»: نام (حداکثر ۳۰ حرف) و ساعت شروع/پایان معتبر لازم است."
                if name in names or name == BASIC_SHIFT_NAME:
                    return f"n{i}", f"نام «{name}» تکراری یا رزرو است."
                names.add(name)
                out.append({"name": name, "start": fmt_clock(s), "end": fmt_clock(e)})
            if not out:
                return "n0", "حداقل یک شیفت لازم است."
            v["_out"] = out
            return None

        dlg = FormDialog(self, "⚙️ تنظیم شیفت‌ها", fields, values=values, check=check,
                         on_save=lambda v: self.repo.save_shifts(v["_out"]), width=520,
                         intro="۱ تا ۳ شیفت. مثال: صبح 06:00 تا 14:00 • عصر 14:00 تا 22:00 • شب 22:00 تا 06:00")
        if dlg.exec() != QDialog.Accepted:
            return
        self.shifts = self.repo.get_shifts()
        self.shift = self.shifts[0]
        self.shift_box.blockSignals(True)
        self.shift_box.set_items([(self._shift_text(s), i) for i, s in enumerate(self.shifts)])
        self.shift_box.setCurrentIndex(0)
        self.shift_box.blockSignals(False)
        self.load()


class ParetoTab(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        from utils.date_helpers import jalali_month_start, tehran_today
        from qt_app.wo_actions import equipment_items
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 12, 16, 12)
        bar = QHBoxLayout()
        self.start = DateEdit()
        self.start.set(jalali_month_start())
        self.end = DateEdit()
        self.end.set(tehran_today())
        self.eq = Choice(equipment_items(), search=True)
        self.eq.lineEdit().setPlaceholderText("همه تجهیزات")
        self.eq.setCurrentIndex(-1)
        show = QPushButton("نمایش")
        show.setObjectName("primary")
        show.clicked.connect(self.refresh)
        for w in (QLabel("از"), self.start, QLabel("تا"), self.end, QLabel("تجهیز"), self.eq, show):
            bar.addWidget(w)
        bar.addStretch(1)
        col.addLayout(bar)
        self.summary = QLabel("")
        self.summary.setObjectName("countLabel")
        col.addWidget(self.summary)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["علت توقف", "نوع", "دفعات", "مدت (ساعت:دقیقه)", "سهم", "تجمعی"])
        self.table.verticalHeader().setVisible(False)
        from qt_app import columns
        columns.fit(self.table, stretch=0, key="mh/pareto")
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        col.addWidget(self.table, 1)

    def refresh(self):
        from database.machine_shift import CATEGORY_LABEL, CATEGORY_PLANNED
        from services.machine_time import fmt_hm
        repo = _repo()
        self.table.setRowCount(0)
        if not repo.shift_tables_available():
            self.summary.setText("برای تحلیل علل توقف، اسکریپت deploy\\add_machine_shift_tables.sql باید اجرا شود.")
            return
        try:
            start, end = self.start.value(), self.end.value()
            eq_id = self.eq.value() if self.eq.currentText().strip() else None
        except ValueError:
            warn(self, "تاریخ یا تجهیز درست نیست.")
            return
        rows = repo.downtime_pareto(start, end, eq_id)
        unplanned = [r for r in rows if not CATEGORY_PLANNED.get(r[0])]
        planned = [r for r in rows if CATEGORY_PLANNED.get(r[0])]
        total_u, total_p = sum(r[2] for r in unplanned), sum(r[2] for r in planned)
        self.summary.setText(rtl.t(f"توقف غیربرنامه‌ای: {fmt_hm(total_u)}   •   توقف برنامه‌ریزی‌شده: {fmt_hm(total_p)}   •   "
                                   f"تعداد توقف‌ها: {sum(r[1] for r in rows)}"))
        for group, total in ((unplanned, total_u), (planned, total_p)):
            cum = 0
            for cat, count, minutes in group:
                cum += minutes
                i = self.table.rowCount()
                self.table.insertRow(i)
                cells = [CATEGORY_LABEL.get(cat, cat), "برنامه‌ریزی‌شده" if CATEGORY_PLANNED.get(cat) else "خرابی / غیربرنامه",
                         str(count), fmt_hm(minutes), f"{minutes * 100 / total:.0f}%" if total else "—",
                         f"{cum * 100 / total:.0f}%" if total else "—"]
                for c, text in enumerate(cells):
                    item = QTableWidgetItem(text)
                    item.setTextAlignment(int(Qt.AlignVCenter | (Qt.AlignRight if c == 0 else Qt.AlignHCenter)))
                    self.table.setItem(i, c, item)

    def apply_theme(self, dark):
        pass


class MachineHoursPage(Page):
    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTabWidget
        from qt_app.listing import ListPage
        from qt_app.sections import MACHINE_HOURS
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(PageHeader("ساعت کار ماشین",
                                 "ثبت شیفتی ساعات کار، توقف‌ها (با علت) و تولید هر تجهیز  •  محاسبه خودکار دسترس‌پذیری",
                                 "⏱️"))
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.sheet = DailySheet()
        self.history = ListPage(MACHINE_HOURS)
        self.history.header.hide()
        self.pareto = ParetoTab()
        self.tabs.addTab(self.sheet, "برگه روزانه (شیفت)")
        self.tabs.addTab(self.history, "سوابق تجهیز")
        self.tabs.addTab(self.pareto, "علل توقف (پارتو)")
        self._last = 0
        self.tabs.currentChanged.connect(self._tab)
        from qt_app.widgets import size_by_current_tab
        size_by_current_tab(self.tabs)
        col.addWidget(self.tabs, 1)

    def _tab(self, i):
        if self._last == 0 and i != 0 and not self.sheet.confirm_leave():
            self.tabs.blockSignals(True)
            self.tabs.setCurrentIndex(0)
            self.tabs.blockSignals(False)
            return
        self._last = i
        if i == 1:
            self.history.refresh()
        elif i == 2:
            self.pareto.refresh()

    def open_day(self, day):
        self.tabs.setCurrentIndex(0)
        self.sheet.change_day(day)

    def refresh(self):
        i = self.tabs.currentIndex()
        if i == 0:
            if self.sheet.confirm_leave():
                self.sheet.load()
        elif i == 1:
            self.history.refresh()
        else:
            self.pareto.refresh()

    def confirm_leave(self):
        return self.sheet.confirm_leave()

    def apply_theme(self, dark):
        self.history.apply_theme(dark)

    def focus_search(self):
        if self.tabs.currentIndex() == 1:
            self.history.focus_search()
        else:
            self.sheet.search.setFocus()


# ---------------------------------------------------------------------------
# «سوابق تجهیز» actions
# ---------------------------------------------------------------------------

def _log_day(log):
    return log.log_date.date() if isinstance(log.log_date, dt.datetime) else log.log_date


def open_in_sheet(page, rows):
    from database.db import SessionLocal
    from database.production_log_repository import ProductionLogRepository
    log = ProductionLogRepository(SessionLocal).get_log(rows[0]["id"])
    if not log:
        return False
    host = page.parent()
    while host is not None and not isinstance(host, MachineHoursPage):
        host = host.parent()
    if host is not None:
        host.open_day(_log_day(log))
    return False


def edit_log(page, rows):
    from database.db import SessionLocal
    from database.production_log_repository import ProductionLogRepository
    repo = ProductionLogRepository(SessionLocal)
    log = repo.get_log(rows[0]["id"])
    if not log:
        return False
    if _repo().has_shift_logs(log.equipment_id, _log_day(log)):
        if ask(page, "ساعات این روز از «برگه روزانه (شیفت)» ثبت شده است و باید همان‌جا ویرایش شود.\n\nبرگه این روز باز شود؟"):
            open_in_sheet(page, rows)
        return False
    fields = [
        Field("planned", "برنامه‌ریزی (ساعت)", "number", required=True, minimum=0, maximum=24),
        Field("operating", "کارکرد (ساعت)", "number", required=True, minimum=0, maximum=24),
        Field("downtime", "توقف (ساعت)", "number", required=True, minimum=0, maximum=24),
        Field("output", "تولید (واحد)", "int", minimum=0),
    ]
    values = {"planned": float(log.planned_hours or 0), "operating": float(log.operating_hours or 0),
              "downtime": float(log.downtime_hours or 0), "output": log.output_units or 0}

    def check(v):
        if v["operating"] + v["downtime"] > v["planned"] + 0.001 and not ask(
                page, "مجموع کارکرد و توقف از ساعات برنامه‌ریزی بیشتر است.\nذخیره شود؟", title="بررسی ساعات"):
            return "operating", "مقادیر را بررسی کنید."
        return None

    dlg = FormDialog(page, f"✏️ ویرایش ساعت کار {rows[0]['equipment']} — {rows[0]['date']}", fields, values=values,
                     check=check, width=480,
                     on_save=lambda v: repo.update_log(log.id, v["planned"], v["operating"], int(v["output"] or 0),
                                                       downtime_hours=v["downtime"], log_date=_log_day(log)))
    if dlg.exec() == QDialog.Accepted:
        info(page, dlg.result_message or "ذخیره شد.")
        return True
    return False


def delete_logs(page, rows):
    from database.db import SessionLocal
    from database.production_log_repository import ProductionLogRepository
    repo = ProductionLogRepository(SessionLocal)
    shift = _repo()
    blocked, ok_rows = [], []
    for r in rows:
        log = repo.get_log(r["id"])
        if log and shift.has_shift_logs(log.equipment_id, _log_day(log)):
            blocked.append(f"{r['equipment']} {r['date']}")
        elif log:
            ok_rows.append(r)
    if blocked:
        warn(page, "این روزها از «برگه روزانه (شیفت)» ثبت شده‌اند و باید همان‌جا (با «کار نکرد») پاک شوند:\n• "
             + "\n• ".join(blocked[:8]))
    if not ok_rows or not ask(page, f"{len(ok_rows)} رکورد ساعت کار حذف شود؟", title="حذف", yes="حذف", danger=True):
        return bool(blocked)
    failures = []
    for r in ok_rows:
        ok, msg = repo.delete_log(r["id"])
        if not ok:
            failures.append(msg)
    if failures:
        error(page, "\n".join(failures[:5]))
    return True
