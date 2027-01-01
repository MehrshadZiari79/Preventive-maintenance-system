"""
Reports > «📋 دستورکارها» and «🔧 احکام تعمیرات» (the logic of the old Tk page).

The filters, the summaries and the three outputs (Excel تفصیلی, Excel, PDF)
use the functions of services/detailed_reports.py (copied unchanged from the old Tk page) (data loading,
filter matching, table rows, filter summary, detailed Excel) and
services/export_service.py / pdf_service.py, so the numbers and the files are
the same as in the current program.  Only the widgets are Qt.
"""

from __future__ import annotations

from collections import defaultdict

from PySide6.QtCore import QStringListModel, Qt
from PySide6.QtWidgets import (QComboBox, QCompleter, QDialog, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from qt_app import rtl
from qt_app.forms import error, info, warn
from qt_app.widgets import Card, run_async, section_title

ALL = "همه"
ALL_DEPTS = "همه دپارتمان‌ها"
ALL_TYPES = "همه انواع"
ALL_PRIORITIES = "همه اولویت‌ها"
ALL_STATUSES = "همه وضعیت‌ها"
ALL_CATEGORIES = "همه دسته‌ها"
ALL_LOCATIONS = "همه محل‌ها"

# Work-order kinds of the report. «PM» and «پیشگیرانه» (PREVENTIVE) are the
# same kind of work, as everywhere else in the program (the list filter,
# dashboard and reports): automatic PMs are saved as PREVENTIVE.
T_PM_ALL = "PM / پیشگیرانه"
T_PM_AUTO = "   فقط PM خودکار (از برنامه PM)"
T_PM_MANUAL = "   فقط PM دستی"
T_CM = "اصلاحی (CM)"
T_EM = "اضطراری (EM)"
T_INS = "بازرسی"
WO_KIND_OPTIONS = [T_PM_ALL, T_PM_AUTO, T_PM_MANUAL, T_CM, T_EM, T_INS]
KIND_LABEL = {"PM_AUTO": "PM خودکار", "PM_MANUAL": "PM دستی", "CM": T_CM, "EM": T_EM, "INS": T_INS}
KIND_FILTER = {T_PM_ALL: {"PM_AUTO", "PM_MANUAL"}, T_PM_AUTO: {"PM_AUTO"}, T_PM_MANUAL: {"PM_MANUAL"},
               T_CM: {"CM"}, T_EM: {"EM"}, T_INS: {"INS"}}


def wo_kind(wo):
    """PM_AUTO / PM_MANUAL / CM / EM / INS / OTHER of a work order.
    Automatic PM: made from a PM schedule (schedule_id, title «[A-PM]», or the
    old type «PM» - the same rule as the work-order screen)."""
    value = getattr(wo, "type", None)
    name = str(getattr(value, "name", None) or getattr(value, "value", None) or value or "").upper()
    if name in ("PM", "PREVENTIVE"):
        auto = (getattr(wo, "schedule_id", None) is not None or name == "PM"
                or str(getattr(wo, "title", "") or "").startswith("[A-PM]"))
        return "PM_AUTO" if auto else "PM_MANUAL"
    return {"CORRECTIVE": "CM", "CM": "CM", "EMERGENCY": "EM", "EM": "EM", "INSPECTION": "INS"}.get(name, "OTHER")


def choice_match(selected, actual_values, options, all_value=ALL):
    """A value picked from the list matches exactly (equipment «X 1» is not
    also «X 10»); typed text that is not in the list matches by «contains»."""
    if not selected or selected == all_value:
        return True
    wanted = str(selected).strip().casefold()
    if not wanted:
        return True
    actual = [str(a or "").strip().casefold() for a in actual_values]
    if wanted in options:
        return wanted in actual
    return any(wanted in a for a in actual)


def _machine_places():
    """{machine text: location}: a repair request keeps its machine as text
    (name, code or «code - name»), so its location comes from this map."""
    from database.db import SessionLocal
    from database.models import Equipment
    s = SessionLocal()
    try:
        out = {}
        for name, code, place in s.query(Equipment.name, Equipment.code, Equipment.location):
            name, code, place = (name or "").strip(), (code or "").strip(), (place or "").strip()
            for key in (name, code, f"{code} - {name}" if code and name else ""):
                if key:
                    out.setdefault(key, place)
        return out
    finally:
        s.close()


def _machine_codes(texts):
    """{machine text of a repair request: equipment code} (qt_app/sections.machine_codes)."""
    from database.db import SessionLocal
    from qt_app.sections import machine_codes
    s = SessionLocal()
    try:
        return machine_codes(s, texts)
    except Exception:
        return {}
    finally:
        s.close()


def _labels(people):
    m = drt()
    out = []
    for person in list(people or []):
        out.append(m._personnel_label(person))
        out.append(m._excel_text(getattr(person, "full_name", "")))
        code = m._excel_text(getattr(person, "personnel_code", ""))
        if code:
            out.append(code)
    return out

NAVY, NAVY_LIGHT = "#1A2A44", "#2C3E6B"
SUCCESS, WARNING, RED = "#16A34A", "#D97706", "#DC2626"


def drt():
    import services.detailed_reports as module
    return module


class _Var:
    """tk.StringVar stand-in for the filter-summary functions."""

    def __init__(self, getter):
        self.get = getter


class _DateField:
    def __init__(self, getter):
        self.get_date = getter


class _ViewAdapter:
    """The two date fields of the report page, as the Tk functions read them."""

    def __init__(self, page):
        self.start_date = _DateField(lambda: page.dates()[0])
        self.end_date = _DateField(lambda: page.dates()[1])


class SearchCombo(QComboBox):
    """_ReportSearchCombobox: free text, the list shows what contains it."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(18)
        completer = QCompleter(self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self._names = QStringListModel(self)
        completer.setModel(self._names)
        self.setCompleter(completer)
        from qt_app.forms import open_list_on_click
        open_list_on_click(self)

    def set_values(self, values):
        text = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(list(values))
        self._names.setStringList(list(values))
        self.setEditText(text)
        self.blockSignals(False)

    def get(self):
        return self.currentText()

    def set(self, value):
        i = self.findText(value)
        if i >= 0:
            self.setCurrentIndex(i)
        self.setEditText(value)


class PlainCombo(QComboBox):
    def set_values(self, values):
        text = self.currentText()
        self.blockSignals(True)
        self.clear()
        self.addItems(list(values))
        i = self.findText(text)
        self.setCurrentIndex(i if i >= 0 else 0)
        self.blockSignals(False)

    def get(self):
        return self.currentText()

    def set(self, value):
        i = self.findText(value)
        if i >= 0:
            self.setCurrentIndex(i)


class _WaitDialog(QDialog):
    """_OutputWaitDialog."""

    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QVBoxLayout(self)
        t = QLabel("لطفاً صبر کنید")
        t.setStyleSheet("font-weight: bold; font-size: 12pt;")
        lay.addWidget(t)
        n = QLabel("این عملیات ممکن است کمی زمان ببرد. لطفاً تا پایان عملیات صبر کنید.")
        n.setWordWrap(True)
        lay.addWidget(n)
        bar = QProgressBar()
        bar.setRange(0, 0)
        lay.addWidget(bar)
        self.setMinimumWidth(380)

    def reject(self):          # cannot be closed while the file is written
        pass


def kpi_tile(title, value, note, color):
    """detailed_report_tabs._kpi_card."""
    card = Card(accent=color)
    card.setMinimumHeight(104)
    t = QLabel(title)
    t.setObjectName("kpiTitle")
    card.layout_.addWidget(t)
    v = QLabel(rtl.t(str(value)))
    v.setStyleSheet(f"font-size: 17pt; font-weight: bold; color: {color};")
    card.layout_.addWidget(v)
    if note:
        n = QLabel(rtl.t(str(note)))
        n.setObjectName("muted")
        n.setWordWrap(True)
        card.layout_.addWidget(n)
    return card


class _LoadError:
    def __init__(self, message):
        self.message = message


class _ReportTab(QWidget):
    kind = ""
    loading_text = ""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self._view = _ViewAdapter(page)
        self._all_records, self._records = [], []
        self._loading = False
        self._loaded_once = False
        self._quiet = False
        from PySide6.QtCore import QTimer
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(700)
        self._typing.timeout.connect(self._auto_apply)
        self._output_running = False
        self.combos = {}
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._build_filters())
        col.addWidget(self._build_toolbar())
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        col.addWidget(self.scroll, 1)
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.status.setContentsMargins(14, 2, 14, 4)
        col.addWidget(self.status)
        self.load_data()

    # ---------------------------------------------------------- filters
    def filter_spec(self):
        """[(key, label, widget class, row)]"""
        raise NotImplementedError

    def _build_filters(self):
        from qt_app.widgets import WrapGrid, compact_combo
        box = QFrame()
        box.setObjectName("card")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(6)
        # as many filters in a row as fit; more rows when the window is narrow
        grid = WrapGrid(cell=250, most=4, spacing=(8, 6))
        for key, label, cls, _row, values in self.filter_spec():
            holder = QWidget()
            h = QHBoxLayout(holder)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            lab = QLabel(label)
            lab.setObjectName("filterLabel")
            w = cls()
            compact_combo(w, 10)
            w.set_values(values)
            w.setMinimumWidth(150)
            if isinstance(w, SearchCombo):
                w.lineEdit().returnPressed.connect(self._auto_apply)
                w.activated.connect(lambda _i: self._auto_apply())       # picked from the list
                w.lineEdit().textEdited.connect(lambda _t: self._typing.start())  # typed: after a pause
            else:
                w.currentIndexChanged.connect(lambda _i: self._auto_apply())
            self.combos[key] = w
            h.addWidget(lab)
            h.addWidget(w, 1)
            grid.add(holder)
        outer.addWidget(grid)
        apply_b = QPushButton("🔍  اعمال فیلتر")
        apply_b.setObjectName("primary")
        apply_b.clicked.connect(self.apply_filters)
        apply_b.setToolTip("فیلترها با انتخاب از لیست (و چند لحظه بعد از تایپ) خودکار اعمال می‌شوند؛\n"
                           "این دکمه یا Enter همان لحظه اعمال می‌کند.")
        reset_b = QPushButton("↺  بازنشانی")
        reset_b.clicked.connect(self.reset_filters)
        note = QLabel("بازه زمانی از فیلتر تاریخ گزارش اصلی خوانده می‌شود.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.addWidget(apply_b)
        buttons.addWidget(reset_b)
        buttons.addWidget(note, 1)
        outer.addLayout(buttons)
        self._filters = {key: _Var(w.get) for key, w in self.combos.items()}
        return box

    def show_date_error(self, message):
        """The period is wrong: no records instead of records without a date limit."""
        self._records = []
        self._last_state = None
        self.render_summary()
        self.status.setText(f"  {message}")

    def _state(self):
        return (tuple(w.get() for w in self.combos.values()), self.page.dates(), id(self._all_records))

    def _auto_apply(self):
        """A value chosen in a filter list (or typed, after a pause) applies at
        once; the same filters are not applied twice in a row."""
        self._typing.stop()
        if self._quiet or not self._loaded_once:
            return
        if self._state() == getattr(self, "_last_state", None):
            return
        self.apply_filters()

    def reset_filters(self):
        self._quiet = True
        try:
            self._reset_values()
        finally:
            self._quiet = False
        self.apply_filters()

    def _reset_values(self):
        for key, w in self.combos.items():
            w.set({"dept": ALL_DEPTS, "type": ALL_TYPES, "priority": ALL_PRIORITIES,
                   "status": ALL_STATUSES, "category": ALL_CATEGORIES,
                   "location": ALL_LOCATIONS}.get(key, ALL))

    def _build_toolbar(self):
        bar = QFrame()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 6, 12, 6)
        for text, slot, name in (("📊  Excel تفصیلی", self.export_detailed_excel, "primary"),
                                 ("📥  خروجی Excel", self.export_excel, "success"),
                                 ("🖨️  خروجی PDF", self.export_pdf, "")):
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(slot)
            lay.addWidget(b)
        lay.addStretch(1)
        return bar

    # ------------------------------------------------------------- data
    def fetch(self):
        raise NotImplementedError

    def load_data(self):
        if self._loading:
            return
        self._loading = True
        self.status.setText(self.loading_text)
        run_async(self._fetch_safe, on_done=self._after_load)

    def _fetch_safe(self):
        try:
            return self.fetch()
        except Exception as exc:
            import logging
            logging.getLogger(__name__).exception("report data")
            return _LoadError(str(exc))

    def _after_load(self, result):
        self._loading = False
        if isinstance(result, _LoadError):
            # keep what is on screen; say why it is not new (it was silently empty before)
            self.status.setText(f"  خطا در بارگذاری داده‌ها از پایگاه داده: {result.message}")
            return
        keep = {k: w.get() for k, w in self.combos.items()} if self._loaded_once else None
        self.set_options(result)
        self._loaded_once = True
        if keep:
            # «بروزرسانی»: new data from the database, the same filters
            self._quiet = True
            try:
                for key, value in keep.items():
                    self.combos[key].set(value)
            finally:
                self._quiet = False
            self.apply_filters()
        else:
            self.reset_filters()

    def _options(self, key):
        w = self.combos[key]
        return {w.itemText(i).strip().casefold() for i in range(w.count())}

    def refresh(self):
        # the old records stay on screen until the new ones are loaded
        self.load_data()

    # ------------------------------------------------------------ render
    def _new_content(self):
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(10)
        old = self.scroll.takeWidget()
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(holder)
        return lay

    @staticmethod
    def _kpis(lay, cards):
        from qt_app.widgets import WrapGrid
        box = WrapGrid(cell=170, most=len(cards), spacing=(10, 10))
        for title, value, note, color in cards:
            box.add(kpi_tile(title, value, note, color))
        lay.addWidget(box)

    @staticmethod
    def _meta(lay, text):
        lab = QLabel(rtl.t(text))
        lab.setObjectName("muted")
        lay.addWidget(lab)

    @staticmethod
    def _summary_grid(lay, sections):
        """[(title, headers, rows[, stretch column])] in a 2 x 2 grid."""
        from qt_app.reports import table
        from qt_app.widgets import WrapGrid
        box = WrapGrid(cell=420, most=2, spacing=(10, 10))
        for title, headers, rows, *rest in sections:
            card = Card()
            card.layout_.addWidget(section_title(title))
            card.layout_.addWidget(table(headers, rows, stretch=rest[0] if rest else 0, height=290, sortable=True))
            box.add(card)
        lay.addWidget(box)

    @staticmethod
    def _detail(lay, title, headers, rows):
        from qt_app.reports import table
        card = Card()
        card.layout_.addWidget(section_title(title))
        tw = table(headers, rows, stretch=None, height=430, sortable=True)
        card.layout_.addWidget(tw)
        lay.addWidget(card)

    # ----------------------------------------------------------- outputs
    def _run_output(self, title, worker, on_success, on_error, path):
        """_run_output_in_background: worker(file) writes the file in the
        background behind a wait window with «انصراف»; a cancelled output leaves
        no file (it is written to a temporary name and renamed when complete)."""
        if self._output_running:
            return
        self._output_running = True
        try:
            from qt_app.progress import save_file
            saved = save_file(self, title, worker, path, on_error=on_error)
        finally:
            self._output_running = False
        if saved:
            on_success()

    def _ask_path(self, title, name, ext):
        from utils.date_helpers import jalali_stamp
        filt = "Excel (*.xlsx)" if ext == ".xlsx" else "PDF (*.pdf)"
        path, _ = QFileDialog.getSaveFileName(self, title, f"{name}_{jalali_stamp(False)}{ext}", filt)
        if path and not path.lower().endswith(ext):
            path += ext
        return path

    def _pdf_done(self, records):
        from services.pdf_service import ROWS_PER_PAGE
        pages = (len(records) + ROWS_PER_PAGE - 1) // ROWS_PER_PAGE
        info(self, f"فایل PDF با موفقیت ذخیره شد.\n\nتعداد رکورد: {len(records):,}\nتعداد صفحات: {pages:,}", "موفق")


class WorkOrderReportTab(_ReportTab):
    """_WorkOrderReportTab."""

    kind = "wo"
    loading_text = "  در حال بارگذاری گزارش کلی دستورکارها..."

    def filter_spec(self):
        m = drt()
        return [("dept", "دپارتمان:", PlainCombo, 0, [ALL_DEPTS]),
                ("category", "دسته تجهیز:", PlainCombo, 0, [ALL_CATEGORIES]),
                ("location", "محل تجهیز:", PlainCombo, 0, [ALL_LOCATIONS]),
                ("selector", "تجهیز:", SearchCombo, 0, [ALL]),
                ("type", "نوع:", PlainCombo, 0, [ALL_TYPES] + WO_KIND_OPTIONS),
                ("priority", "اولویت:", PlainCombo, 0, [ALL_PRIORITIES] + list(m.WO_PRIORITY_FA.values())),
                ("personnel", "پرسنل انجام‌دهنده:", SearchCombo, 1, [ALL]),
                ("status", "وضعیت:", PlainCombo, 1, [ALL_STATUSES] + list(m.WO_STATUS_FA.values()))]

    def fetch(self):
        m = drt()
        records, departments, equipment = m._fetch_wo_report_data()
        return records, sorted(set(departments)), sorted(set(equipment)), m._collect_wo_personnel_options(records)

    def set_options(self, result):
        records, depts, equipment, people = result or ([], [], [], [])
        self._all_records = records
        categories = sorted({str(getattr(getattr(wo, "equipment", None), "category", "") or "").strip()
                             for wo in records} - {""})
        self.combos["category"].set_values([ALL_CATEGORIES] + categories)
        places = sorted({str(getattr(getattr(wo, "equipment", None), "location", "") or "").strip()
                         for wo in records} - {""})
        self.combos["location"].set_values([ALL_LOCATIONS] + places)
        self.combos["dept"].set_values([ALL_DEPTS] + depts)
        self.combos["selector"].set_values([ALL] + equipment)
        self.combos["personnel"].set_values([ALL] + people)

    def apply_filters(self):
        m = drt()
        start, end = self.page.dates()
        message = self.page.date_error()
        if message:
            self.show_date_error(message)
            return
        f = {k: w.get() for k, w in self.combos.items()}
        kinds = KIND_FILTER.get(f["type"])
        target_priority = m.WO_PRIORITY_REVERSE.get(f["priority"], "")
        target_status = m.WO_STATUS_REVERSE.get(f["status"], "")
        equipment_options = self._options("selector")
        people_options = self._options("personnel")
        filtered = []
        for wo in self._all_records:
            value = getattr(wo, "scheduled_date", None)
            d = value.date() if hasattr(value, "date") else value
            if start and (d is None or d < start):
                continue
            if end and (d is None or d > end):
                continue
            dep = getattr(getattr(wo, "department", None), "name", "")
            if f["dept"] and f["dept"] != ALL_DEPTS and dep != f["dept"]:
                continue
            equipment = getattr(wo, "equipment", None)
            if (f["category"] and f["category"] != ALL_CATEGORIES
                    and str(getattr(equipment, "category", "") or "").strip() != f["category"]):
                continue
            if (f["location"] and f["location"] != ALL_LOCATIONS
                    and str(getattr(equipment, "location", "") or "").strip() != f["location"]):
                continue
            if not choice_match(f["selector"], [getattr(equipment, "name", "")], equipment_options):
                continue
            if f["type"] and f["type"] != ALL_TYPES and (kinds is None or wo_kind(wo) not in kinds):
                continue
            if (f["priority"] and f["priority"] != ALL_PRIORITIES
                    and m._enum_name(getattr(wo, "priority", None)) != target_priority):
                continue
            if (f["status"] and f["status"] != ALL_STATUSES
                    and m._enum_name(getattr(wo, "status", None)) != target_status):
                continue
            if not choice_match(f["personnel"], _labels(getattr(wo, "completers", None)), people_options):
                continue
            filtered.append(wo)
        self._records = filtered
        self._last_state = self._state()
        self.render_summary()

    def render_summary(self):
        m = drt()
        en, pct, money = m._enum_name, m._pct, m._money
        done_s, active_s, pending_s = m.WO_COMPLETED_STATUSES, m.WO_ACTIVE_STATUSES, m.WO_PENDING_STATUSES
        lay = self._new_content()
        records = self._records
        total = len(records)
        completed = sum(en(getattr(x, "status", None)) in done_s for x in records)
        active = sum(en(getattr(x, "status", None)) in active_s for x in records)
        pending = sum(en(getattr(x, "status", None)) in pending_s for x in records)
        rejected = sum(en(getattr(x, "status", None)) == "REJECTED" for x in records)
        kinds = [wo_kind(x) for x in records]
        em_count = kinds.count("EM")
        pm_auto, pm_manual = kinds.count("PM_AUTO"), kinds.count("PM_MANUAL")
        pm_count = pm_auto + pm_manual
        total_cost = sum(money(getattr(x, "manual_cost", 0)) for x in records)
        total_delay = sum(money(getattr(x, "delay_minutes", 0)) for x in records)
        self._kpis(lay, [("کل دستورکارها", f"{total:,}", "رکوردهای منطبق با فیلتر", NAVY),
                         ("تکمیل‌شده", f"{completed:,}", pct(completed, total), SUCCESS),
                         ("در حال انجام", f"{active:,}", "در حال اجرا / درخواست اتمام", WARNING),
                         ("در انتظار", f"{pending:,}", "در انتظار تأیید یا شروع", NAVY_LIGHT),
                         ("PM", f"{pm_count:,}", f"خودکار {pm_auto:,}  ·  دستی {pm_manual:,}", SUCCESS),
                         ("اضطراری (EM)", f"{em_count:,}", f"سهم از کل: {pct(em_count, total)}", RED),
                         ("هزینه کل", f"{total_cost:,.0f}", "ریال", SUCCESS)])
        self._meta(lay, f"نرخ تکمیل: {pct(completed, total)}   |   PM: {pm_count:,} (خودکار {pm_auto:,}، دستی {pm_manual:,})   |   "
                        f"تاخیر ثبت‌شده: {total_delay:,.0f} دقیقه   |   ردشده: {rejected:,}")

        dep = defaultdict(lambda: {"total": 0, "done": 0, "active": 0, "open": 0, "cost": 0.0})
        typ = defaultdict(lambda: {"total": 0, "done": 0, "cost": 0.0})
        eqd = defaultdict(lambda: {"total": 0, "done": 0, "em": 0, "cost": 0.0})
        months = defaultdict(lambda: {"total": 0, "done": 0, "active": 0, "open": 0})
        for wo in records:
            status = en(getattr(wo, "status", None))
            cost = money(getattr(wo, "manual_cost", 0))
            b = dep[getattr(getattr(wo, "department", None), "name", "") or "بدون دپارتمان"]
            b["total"] += 1
            b["done"] += status in done_s
            b["active"] += status in active_s
            b["open"] += status in pending_s
            b["cost"] += cost
            b = typ[wo_kind(wo)]
            b["total"] += 1
            b["done"] += status in done_s
            b["cost"] += cost
            equipment = getattr(wo, "equipment", None)
            b = eqd[(getattr(equipment, "code", "") or "", getattr(equipment, "name", "") or "بدون تجهیز")]
            b["total"] += 1
            b["done"] += status in done_s
            b["em"] += wo_kind(wo) == "EM"
            b["cost"] += cost
            key = m._month_key(getattr(wo, "scheduled_date", None))
            if key:
                b = months[key]
                b["total"] += 1
                b["done"] += status in done_s
                b["active"] += status in active_s
                b["open"] += status in pending_s

        def by_total(d):
            return sorted(d.items(), key=lambda item: (-item[1]["total"], item[0]))

        self._summary_grid(lay, [
            ("خلاصه عملکرد بر اساس دپارتمان", ["دپارتمان", "کل", "تکمیل", "فعال", "باز", "درصد تکمیل", "هزینه"],
             [(n, b["total"], b["done"], b["active"], b["open"], pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
              for n, b in by_total(dep)]),
            ("خلاصه بر اساس نوع فعالیت", ["نوع", "کل", "تکمیل", "درصد تکمیل", "هزینه"],
             [(KIND_LABEL.get(k, "سایر"), b["total"], b["done"], pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
              for k, b in by_total(typ)]),
            ("تجهیزات با بیشترین دستورکار", ["کد تجهیز", "تجهیز", "کل", "تکمیل", "EM", "هزینه"],
             [(n[0] or "—", n[1], b["total"], b["done"], b["em"], f"{b['cost']:,.0f}")
              for n, b in by_total(eqd)[:10]]),
            ("روند ماهانه دستورکارها", ["ماه", "کل", "تکمیل", "فعال", "باز", "درصد"],
             [(m._month_label(k), months[k]["total"], months[k]["done"], months[k]["active"], months[k]["open"],
               pct(months[k]["done"], months[k]["total"])) for k in sorted(months.keys(), reverse=True)[:12]]),
        ])
        self._detail(lay, "جزئیات دستورکارهای فیلترشده",
                     ["شناسه", "عنوان", "کد تجهیز", "تجهیز", "دپارتمان", "نوع", "وضعیت", "اولویت", "برنامه", "شروع",
                      "پایان", "پرسنل انجام‌دهنده", "هزینه"],
                     [row[:5] + (KIND_LABEL.get(wo_kind(wo), row[5]),) + row[6:]
                      for wo, row in zip(records, m._work_order_detail_table_rows(records))])
        lay.addStretch(1)
        self.status.setText(f"  گزارش کلی: {total:,} دستور کار | تکمیل: {completed:,} | "
                            f"نرخ تکمیل: {pct(completed, total)}")

    def filter_summary(self):
        """_current_filter_summary_work_order + the category filter."""
        m = drt()
        text = m._current_filter_summary_work_order(self)
        for key, every, label in (("category", ALL_CATEGORIES, "دسته تجهیز"),
                                  ("location", ALL_LOCATIONS, "محل تجهیز")):
            value = self.combos[key].get()
            if value and value != every:
                extra = f"{label}: {value}"
                text = extra if text == "همه رکوردها" else f"{text} | {extra}"
        return text

    def export_excel(self):
        if not self._records:
            warn(self, "رکوردی برای خروجی وجود ندارد.")
            return
        path = self._ask_path("ذخیره Excel دستور کار", "work_orders", ".xlsx")
        if not path:
            return
        from services.export_service import export_work_orders_excel
        records = list(self._records)
        self._run_output("خروجی Excel دستورکارها", lambda out: export_work_orders_excel(records, out),
                         lambda: info(self, "فایل Excel با موفقیت ذخیره شد!", "موفق"),
                         lambda exc: error(self, f"خطا در ایجاد Excel:\n{exc}"),
                         path)

    def export_detailed_excel(self):
        m = drt()
        if not self._records:
            warn(self, "رکوردی با فیلترهای فعلی برای خروجی تفصیلی وجود ندارد.")
            return
        path = self._ask_path("ذخیره Excel تفصیلی دستورکارها", "work_orders_detailed", ".xlsx")
        if not path:
            return
        records = list(self._records)
        filter_summary = self.filter_summary()
        try:
            from database.work_order_finish import attach
            attach(records)
        except Exception:
            pass
        try:                                   # the recorded spare parts as text
            from services.export_service import _parts_texts
            texts = _parts_texts(records)
            for wo in records:
                wo._parts_text = texts.get(wo.id) or None
        except Exception:
            pass
        rows = [m._work_order_detail_row(wo) for wo in records]
        self._run_output("Excel تفصیلی دستورکارها",
                         lambda out: m._export_detailed_single_sheet(out, "گزارش تفصیلی دستورکارها",
                                                                 m.WORK_ORDER_DETAIL_HEADERS, rows, filter_summary,
                                                                 source_records=records, report_kind="work_orders"),
                         lambda: info(self, f"Excel تفصیلی ایجاد شد.\nتعداد رکورد: {len(records):,}", "موفق"),
                         lambda exc: error(self, f"خطا در ایجاد Excel تفصیلی:\n{exc}"),
                         path)

    def export_pdf(self):
        if not self._records:
            warn(self, "رکوردی برای خروجی وجود ندارد.")
            return
        path = self._ask_path("ذخیره PDF دستور کار", "work_orders", ".pdf")
        if not path:
            return
        from services.pdf_service import export_work_orders_pdf
        records = list(self._records)
        self._run_output("خروجی PDF دستورکارها", lambda out: export_work_orders_pdf(records, out),
                         lambda: self._pdf_done(records),
                         lambda exc: error(self, f"خطا در ایجاد PDF:\n{exc}"),
                         path)


class RepairRequestReportTab(_ReportTab):
    """_RepairRequestReportTab."""

    kind = "rr"
    loading_text = "  در حال بارگذاری گزارش کلی احکام تعمیرات..."
    _places = {}          # {machine text: location} (set_options)

    def filter_spec(self):
        return [("dept", "دپارتمان:", PlainCombo, 0, [ALL_DEPTS]),
                ("selector", "واحد متقاضی:", SearchCombo, 0, [ALL]),
                ("location", "محل تجهیز:", PlainCombo, 0, [ALL_LOCATIONS]),
                ("extra", "تجهیز:", SearchCombo, 0, [ALL]),
                ("personnel", "پرسنل انجام‌دهنده:", SearchCombo, 1, [ALL]),
                ("status", "وضعیت:", PlainCombo, 1, [ALL_STATUSES, "انجام شده", "در انتظار انجام"])]

    def fetch(self):
        m = drt()
        records, departments, units, equipment = m._fetch_rr_report_data()
        return (records, sorted(set(departments)), sorted(set(units)), sorted(set(equipment)),
                m._collect_rr_personnel_options(records), _machine_places())

    def set_options(self, result):
        records, depts, units, equipment, people, places = result or ([], [], [], [], [], {})
        self._all_records = records
        self._places = places
        self.combos["location"].set_values([ALL_LOCATIONS] + sorted(set(places.values()) - {""}))
        self.combos["dept"].set_values([ALL_DEPTS] + depts)
        self.combos["selector"].set_values([ALL] + units)
        self.combos["extra"].set_values([ALL] + equipment)
        self.combos["personnel"].set_values([ALL] + people)

    def apply_filters(self):
        start, end = self.page.dates()
        message = self.page.date_error()
        if message:
            self.show_date_error(message)
            return
        f = {k: w.get() for k, w in self.combos.items()}
        unit_options, equipment_options = self._options("selector"), self._options("extra")
        people_options = self._options("personnel")
        filtered = []
        for rr in self._all_records:
            value = getattr(rr, "breakdown_datetime", None)
            d = value.date() if hasattr(value, "date") else value
            if start and (d is None or d < start):
                continue
            if end and (d is None or d > end):
                continue
            dep = getattr(getattr(rr, "department", None), "name", "")
            if f["dept"] and f["dept"] != ALL_DEPTS and dep != f["dept"]:
                continue
            if not choice_match(f["selector"], [getattr(rr, "requesting_unit", "")], unit_options):
                continue
            if not choice_match(f["extra"], [getattr(rr, "equipment_name", "")], equipment_options):
                continue
            if (f["location"] and f["location"] != ALL_LOCATIONS
                    and self._places.get(str(getattr(rr, "equipment_name", "") or "").strip()) != f["location"]):
                continue
            completion = getattr(rr, "completion", None)
            if f["status"] and f["status"] != ALL_STATUSES:
                if f["status"] == "انجام شده" and completion is None:
                    continue
                if f["status"] == "در انتظار انجام" and completion is not None:
                    continue
            people = getattr(completion, "personnel", None) if completion else []
            if not choice_match(f["personnel"], _labels(people), people_options):
                continue
            filtered.append(rr)
        self._records = filtered
        self._last_state = self._state()
        self.render_summary()

    def render_summary(self):
        m = drt()
        pct, money = m._pct, m._money
        lay = self._new_content()
        records = self._records
        total = len(records)
        completed = sum(getattr(x, "completion", None) is not None for x in records)
        pending = total - completed
        total_cost = total_delay = 0.0
        repair_hours = []
        for rr in records:
            completion = getattr(rr, "completion", None)
            if completion is not None:
                total_cost += money(getattr(completion, "manual_cost", 0))
                total_delay += money(getattr(completion, "delay_minutes", 0))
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
        self._kpis(lay, [("کل احکام تعمیرات", f"{total:,}", "رکوردهای منطبق با فیلتر", NAVY),
                         ("انجام‌شده", f"{completed:,}", pct(completed, total), SUCCESS),
                         ("در انتظار انجام", f"{pending:,}", "نیازمند پیگیری", WARNING),
                         ("نرخ تکمیل", pct(completed, total), "بر اساس درخواست‌های فیلترشده", NAVY_LIGHT),
                         ("میانگین زمان رفع", f"{avg_repair:.1f} ساعت", "رکوردهای دارای زمان معتبر", RED),
                         ("هزینه کل", f"{total_cost:,.0f}", "ریال", SUCCESS)])
        self._meta(lay, f"تاخیر ثبت‌شده: {total_delay:,.0f} دقیقه")

        dep = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0, "cost": 0.0})
        unit = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0})
        eqd = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0, "cost": 0.0})
        months = defaultdict(lambda: {"total": 0, "done": 0, "pending": 0})
        codes = _machine_codes([getattr(rr, "equipment_name", "") for rr in records])
        for rr in records:
            completion = getattr(rr, "completion", None)
            flag = completion is not None
            cost = money(getattr(completion, "manual_cost", 0)) if completion else 0.0
            b = dep[getattr(getattr(rr, "department", None), "name", "") or "بدون دپارتمان"]
            b["total"] += 1
            b["done"] += flag
            b["pending"] += not flag
            b["cost"] += cost
            b = unit[str(getattr(rr, "requesting_unit", "") or "بدون واحد")]
            b["total"] += 1
            b["done"] += flag
            b["pending"] += not flag
            b = eqd[str(getattr(rr, "equipment_name", "") or "بدون تجهیز")]
            b["total"] += 1
            b["done"] += flag
            b["pending"] += not flag
            b["cost"] += cost
            key = m._month_key(getattr(rr, "breakdown_datetime", None))
            if key:
                b = months[key]
                b["total"] += 1
                b["done"] += flag
                b["pending"] += not flag

        def by_total(d):
            return sorted(d.items(), key=lambda item: (-item[1]["total"], item[0]))

        self._summary_grid(lay, [
            ("خلاصه بر اساس دپارتمان انجام‌دهنده", ["دپارتمان", "کل", "انجام", "باز", "درصد", "هزینه"],
             [(n, b["total"], b["done"], b["pending"], pct(b["done"], b["total"]), f"{b['cost']:,.0f}")
              for n, b in by_total(dep)]),
            ("خلاصه بر اساس واحد متقاضی", ["واحد متقاضی", "کل", "انجام", "باز", "درصد"],
             [(n, b["total"], b["done"], b["pending"], pct(b["done"], b["total"])) for n, b in by_total(unit)[:15]]),
            ("تجهیزات با بیشترین درخواست تعمیر", ["کد تجهیز", "تجهیز", "کل", "انجام", "باز", "هزینه"],
             [(codes.get(n.strip(), "—"), n, b["total"], b["done"], b["pending"], f"{b['cost']:,.0f}")
              for n, b in by_total(eqd)[:10]]),
            ("روند ماهانه احکام تعمیرات", ["ماه", "کل", "انجام", "باز", "درصد"],
             [(m._month_label(k), months[k]["total"], months[k]["done"], months[k]["pending"],
               pct(months[k]["done"], months[k]["total"])) for k in sorted(months.keys(), reverse=True)[:12]]),
        ])
        self._detail(lay, "جزئیات درخواست‌های تعمیرات فیلترشده",
                     ["شناسه", "واحد متقاضی", "دپارتمان", "کد تجهیز", "دستگاه/وسیله", "اعلام خرابی", "درخواست‌دهنده",
                      "وضعیت", "اتمام", "پرسنل انجام‌دهنده", "هزینه"],
                     [row[:3] + (codes.get(str(row[3]).strip(), "—"),) + row[3:]
                      for row in m._repair_request_detail_table_rows(records)])
        lay.addStretch(1)
        self.status.setText(f"  گزارش کلی: {total:,} حکم تعمیرات | انجام‌شده: {completed:,} | "
                            f"نرخ تکمیل: {pct(completed, total)}")

    def export_excel(self):
        if not self._records:
            warn(self, "رکوردی برای خروجی وجود ندارد.")
            return
        path = self._ask_path("ذخیره Excel حکم تعمیرات", "repair_requests", ".xlsx")
        if not path:
            return
        from services.export_service import export_repair_requests_excel
        from qt_app.actions_more import with_codes
        records = with_codes(list(self._records))
        self._run_output("خروجی Excel احکام تعمیرات", lambda out: export_repair_requests_excel(records, out),
                         lambda: info(self, "فایل Excel با موفقیت ذخیره شد!", "موفق"),
                         lambda exc: error(self, f"خطا در ایجاد Excel:\n{exc}"),
                         path)

    def export_detailed_excel(self):
        m = drt()
        if not self._records:
            warn(self, "رکوردی با فیلترهای فعلی برای خروجی تفصیلی وجود ندارد.")
            return
        path = self._ask_path("ذخیره Excel تفصیلی درخواست تعمیرات", "repair_requests_detailed", ".xlsx")
        if not path:
            return
        records = list(self._records)
        filter_summary = m._current_filter_summary_repair(self)
        place = self.combos["location"].get()
        if place and place != ALL_LOCATIONS:
            filter_summary = (f"محل تجهیز: {place}" if filter_summary == "همه رکوردها"
                              else f"{filter_summary} | محل تجهیز: {place}")
        rows = [m._repair_request_detail_row(rr) for rr in records]
        self._run_output("Excel تفصیلی درخواست تعمیرات",
                         lambda out: m._export_detailed_single_sheet(out, "گزارش تفصیلی درخواست‌های تعمیرات",
                                                                 m.REPAIR_REQUEST_DETAIL_HEADERS, rows, filter_summary,
                                                                 source_records=records,
                                                                 report_kind="repair_requests"),
                         lambda: info(self, f"Excel تفصیلی ایجاد شد.\nتعداد رکورد: {len(records):,}", "موفق"),
                         lambda exc: error(self, f"خطا در ایجاد Excel تفصیلی:\n{exc}"),
                         path)

    def export_pdf(self):
        if not self._records:
            warn(self, "رکوردی برای خروجی وجود ندارد.")
            return
        path = self._ask_path("ذخیره PDF حکم تعمیرات", "repair_requests", ".pdf")
        if not path:
            return
        from services.pdf_service import export_repair_requests_pdf
        from qt_app.actions_more import with_codes
        records = with_codes(list(self._records))
        self._run_output("خروجی PDF احکام تعمیرات", lambda out: export_repair_requests_pdf(records, out),
                         lambda: self._pdf_done(records),
                         lambda exc: error(self, f"خطا در ایجاد PDF:\n{exc}"),
                         path)
