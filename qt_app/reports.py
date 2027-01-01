"""
تحلیل و گزارشات - the same report as views/reports_view.py (current program).

The same tabs, the same numbers, the same filters and the same Excel files;
only the look is new.  Every figure comes from database/report_repository.py,
scorecard_repository.py and the personnel / trend calculations of
ReportsView, copied here line by line.

    📊 داشبورد کلی  📐 شاخص‌های استاندارد  🛠️ تجهیزات  📈 KPI  💰 هزینه
    👷 پرسنل  ⚠️ خرابی‌ها  📋 دستورکارها  🔧 احکام تعمیرات

The last two tabs are views/detailed_report_tabs.py (qt_app/report_tabs.py).
"""

from __future__ import annotations

import datetime as dt

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from qt_app import rtl
from qt_app.forms import DateEdit, busy, error, info, warn
from qt_app.widgets import Card, Page, PageHeader, run_async, section_title

# views/reports_view.py
STATUS_FA = {"operational": "عملیاتی", "maintenance": "در تعمیر", "breakdown": "خراب", "inactive": "غیرفعال"}
# «PM» and «پیشگیرانه» (PREVENTIVE, the type of automatic PMs) are one kind of work
WO_TYPE_FA = {"PREVENTIVE": "PM (پیشگیرانه)", "CORRECTIVE": "اصلاحی", "EMERGENCY": "اضطراری", "INSPECTION": "بازرسی",
              "PM": "PM (پیشگیرانه)"}
WO_STATUS_FA = {"PENDING": "در انتظار", "IN_PROGRESS": "در حال انجام", "FINISH_REQUESTED": "درخواست اتمام",
                "APPROVED": "تأیید شده", "REJECTED": "رد شده", "PENDING_APPROVAL": "در انتظار تأیید",
                "COMPLETED": "تکمیل شده"}

NAVY = "#1A2A44"
SUCCESS = "#16A34A"
ACCENT_TEAL = "#0D9488"
ACCENT_AMBER = "#D97706"
ACCENT_ROSE = "#DC2626"
ACCENT_BLUE = "#1D4ED8"
ACCENT_PURP = "#7C3AED"

TABS = [("overview", "📊 داشبورد کلی"), ("scorecard", "📐 شاخص‌های استاندارد"), ("equipment", "🛠️ تجهیزات"),
        ("kpi", "📈 KPI"), ("cost", "💰 هزینه"), ("tech", "👷 پرسنل"), ("failure", "⚠️ خرابی‌ها"),
        ("wo_detail", "📋 دستورکارها"), ("rr_detail", "🔧 احکام تعمیرات"), ("parts_detail", "🔩 قطعات مصرفی")]
# ReportsView._add_export_buttons: Excel only on these four tabs
EXPORT_TITLE = {"equipment": "عملکرد تجهیزات", "kpi": "تحلیل KPI", "tech": "عملکرد پرسنل",
                "failure": "تحلیل خرابی‌ها"}

EQ_ALL = "همه"
EQ_NONE_CATEGORY = "بدون دسته"
EQ_NONE_LOCATION = "بدون محل"


def _repo():
    from database.db import SessionLocal
    from database.report_repository import ReportRepository
    return ReportRepository(SessionLocal)


def tree_value(value):
    """What a Tk Treeview gives back for a value (ttk _convert_stringval):
    the text, or an int when the text is an integer.  The Excel files of the
    current program are written from these values."""
    text = str(value)
    try:
        return int(text)
    except (TypeError, ValueError):
        return text


# ---------------------------------------------------------------------------
# data (background thread) - ReportsView._load_tab_data
# ---------------------------------------------------------------------------

def personnel_performance(start_date, end_date):
    """ReportsView._get_personnel_performance."""
    from database.db import SessionLocal
    from database.models import Personnel, work_order_completers
    from database.work_order import WorkOrder
    try:
        rr_work = repair_request_work(start_date, end_date)
    except Exception:
        rr_work = {}
    session = SessionLocal()
    try:
        people = session.query(Personnel).order_by(Personnel.full_name.asc()).all()
        results = []
        for person in people:
            q = (session.query(WorkOrder)
                 .join(work_order_completers, work_order_completers.c.work_order_id == WorkOrder.id)
                 .filter(work_order_completers.c.personnel_id == person.id))
            if start_date:
                q = q.filter(WorkOrder.created_at >= start_date)
            if end_date:
                q = q.filter(WorkOrder.created_at < end_date + dt.timedelta(days=1))
            work_orders = q.all()
            total, completed, hours = len(work_orders), 0, []
            try:
                from database.work_order_finish import finish_map
                labor = {wid: (info_.get("labor") or {}).get(person.id)
                         for wid, info_ in finish_map([w.id for w in work_orders], session=session).items()}
            except Exception:
                labor = {}
            for wo in work_orders:
                own = bool(labor.get(wo.id))
                if own:
                    hours.append(float(labor[wo.id]))
                if (getattr(wo.status, "name", "") or "").upper() in {"APPROVED", "COMPLETED"}:
                    completed += 1
                if not own and wo.start_time and wo.end_time:
                    try:
                        h = (wo.end_time - wo.start_time).total_seconds() / 3600.0
                        if h >= 0:
                            hours.append(h)
                    except Exception:
                        pass
            code = getattr(person, "personnel_code", "") or ""
            name = getattr(person, "full_name", "") or "—"
            department = getattr(person, "department", None)
            rr = rr_work.get(person.id) or {}
            results.append({
                "wo_hours": sum(hours),
                "rr_done": int(rr.get("done", 0)), "rr_open": int(rr.get("assigned", 0)),
                "rr_hours": float(rr.get("hours", 0.0)),
                "personnel_id": person.id, "personnel_code": code,
                "personnel_name": f"{code} - {name}" if code else name,
                "department_name": getattr(department, "name", "") or "بدون دپارتمان",
                "total_tasks": total, "completed_tasks": completed,
                "completion_rate": completed / total * 100.0 if total else 0.0,
                "avg_completion_hours": sum(hours) / len(hours) if hours else 0.0,
            })
        for item in results:
            item["all_done"] = item["completed_tasks"] + item["rr_done"]
            item["all_hours"] = item["wo_hours"] + item["rr_hours"]
        results.sort(key=lambda i: (-i["all_done"], -i["completed_tasks"], -i["total_tasks"], i["personnel_name"]))
        return results
    finally:
        session.close()


def monthly_trend(start_date, end_date):
    """ReportsView._get_kpi_trend_for_period."""
    try:
        if start_date and end_date and start_date > end_date:
            return []
        import jdatetime
        from utils.date_helpers import jalali_month_start, tehran_now
        now = tehran_now()
        months_back = 6
        if start_date:
            months_back = max(6, (now.year - start_date.year) * 12 + (now.month - start_date.month) + 2)
        trend = _repo().get_monthly_trends(months_back) or []
        if not start_date and not end_date:
            return trend
        out = []
        for item in trend:
            try:
                year, month = int(item.get("year")), int(item.get("month"))
            except (TypeError, ValueError):
                continue
            first = jdatetime.date(year, month, 1).togregorian()
            if start_date and first < jalali_month_start(start_date):
                continue
            if end_date and first > jalali_month_start(end_date):
                continue
            out.append(item)
        return out
    except Exception:
        return []


def failure_events(start_date, end_date):
    """Every finished corrective / emergency work order that
    ReportRepository.get_top_failure_modes counts (the same rule and the same
    grouping text: «علت: …» or the title), with the facts to filter by."""
    from database import report_engine as engine
    from database.db import SessionLocal
    from database.models import Equipment
    from database.work_order import WorkOrder
    from database.work_order_finish import cause_label
    session = SessionLocal()
    try:
        data = engine.Data(session, start_date, end_date)
        done = [r for r in data.all_rows
                if r.type in engine.REACTIVE and r.status in engine.DONE and data.job_created_in_period(r)]
        info = {}
        ids = [r.id for r in done]
        for i in range(0, len(ids), 500):
            q = (session.query(WorkOrder).outerjoin(Equipment, WorkOrder.equipment_id == Equipment.id)
                 .filter(WorkOrder.id.in_(ids[i:i + 500])))
            for wo in q:
                info[wo.id] = wo
        events = []
        for r in done:
            wo = info.get(r.id)
            title = ((getattr(wo, "title", "") or "").replace("(اصلاحی)", "").strip()) if wo else ""
            cause = (data.finish.get(r.id) or {}).get("cause")
            eq = getattr(wo, "equipment", None)
            when = getattr(wo, "end_time", None) or data.job_created(r)
            events.append({
                "id": r.id,
                "description": f"علت: {cause_label(cause)}" if cause else (title or "بدون عنوان"),
                "cause": cause_label(cause) if cause else "",
                "title": title or "بدون عنوان",
                "equipment": getattr(eq, "name", None) or "بدون تجهیز",
                "code": getattr(eq, "code", None) or "",
                "category": getattr(eq, "category", None) or EQ_NONE_CATEGORY,
                "location": getattr(eq, "location", None) or EQ_NONE_LOCATION,
                "department": getattr(getattr(wo, "department", None), "name", None) or "بدون دپارتمان",
                "type": "EM" if getattr(r.type, "name", "") == "EMERGENCY" else "CM",
                "date": when,
            })
        return events
    finally:
        session.close()


def repair_request_work(start_date, end_date):
    """Repair requests («احکام تعمیرات» - work outside work orders) per person:
    {personnel_id: {"assigned", "done", "hours"}} for requests whose breakdown
    time is in the period (as in the «🔧 احکام تعمیرات» report tab).
    hours = breakdown -> completion, only 0 … 1 year (same rule as that tab)."""
    from database.db import SessionLocal
    from database.models import RepairRequestDocument
    from sqlalchemy.orm import joinedload
    session = SessionLocal()
    out = {}
    try:
        q = session.query(RepairRequestDocument).options(joinedload(RepairRequestDocument.completion))
        if start_date:
            q = q.filter(RepairRequestDocument.breakdown_datetime >= start_date)
        if end_date:
            q = q.filter(RepairRequestDocument.breakdown_datetime < end_date + dt.timedelta(days=1))
        for rr in q.all():
            completion = rr.completion
            people = set()
            if completion is not None:
                hours = None
                if rr.breakdown_datetime and completion.completion_datetime:
                    try:
                        h = (completion.completion_datetime - rr.breakdown_datetime).total_seconds() / 3600.0
                        if 0 <= h <= 24 * 365:
                            hours = h
                    except Exception:
                        hours = None
                for person in completion.personnel or []:
                    people.add(person.id)
                    item = out.setdefault(person.id, {"assigned": 0, "done": 0, "hours": 0.0})
                    item["done"] += 1
                    if hours is not None:
                        item["hours"] += hours
            if rr.assigned_personnel_id and rr.assigned_personnel_id not in people:
                item = out.setdefault(rr.assigned_personnel_id, {"assigned": 0, "done": 0, "hours": 0.0})
                item["assigned"] += 1
        return out
    finally:
        session.close()


def load(tag, start, end):
    r = _repo()
    if tag == "overview":
        return {"summary": r.get_kpi_summary(start, end), "backlog": r.get_backlog_analysis(start, end),
                "rejection": r.get_rejection_percentage(start, end), "delay": r.get_delay_summary(start, end)}
    if tag == "scorecard":
        from database.scorecard_repository import ScorecardRepository
        return ScorecardRepository(r.Session).build(start, end, r)
    if tag == "equipment":
        return r.get_all_equipment_performance(start, end)
    if tag == "kpi":
        return {"trend": monthly_trend(start, end), "compliance": r.get_schedule_compliance(start, end),
                "risk": r.get_equipment_risk_score(), "pm_cm": r.get_pm_cm_ratio(start, end)}
    if tag == "cost":
        return r.get_cost_analysis(start, end)
    if tag == "tech":
        return personnel_performance(start, end)
    if tag == "failure":
        return failure_events(start, end)
    return None


# ---------------------------------------------------------------------------
# widgets
# ---------------------------------------------------------------------------

def kpi_tile(title, value, note, color, icon=""):
    """ReportsView._kpi_card: coloured strip, title, big value, note."""
    card = Card(accent=color)
    card.setMinimumHeight(110)
    t = QLabel(f"{icon}  {title}".strip())
    t.setObjectName("kpiTitle")
    card.layout_.addWidget(t)
    v = QLabel(rtl.t(str(value)))
    v.setObjectName("kpiValue")
    v.setStyleSheet(f"font-size: 19pt; color: {color};")
    card.layout_.addWidget(v)
    if note:
        n = QLabel(rtl.t(str(note)))
        n.setObjectName("muted")
        n.setWordWrap(True)
        card.layout_.addWidget(n)
    return card


def grid_of(widgets, per_row=4):
    box = QWidget()
    g = QGridLayout(box)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(12)
    for i, w in enumerate(widgets):
        g.addWidget(w, i // per_row, i % per_row)
    for c in range(min(per_row, max(1, len(widgets)))):
        g.setColumnStretch(c, 1)
    return box


class SortItem(QTableWidgetItem):
    """Sorts numbers as numbers (ReportsView._sort_column)."""

    def __init__(self, text, key=None):
        super().__init__(text)
        self.key = key

    def __lt__(self, other):
        a, b = self.key, getattr(other, "key", None)
        num_a, num_b = isinstance(a, (int, float)), isinstance(b, (int, float))
        if num_a and num_b:
            return a < b
        if num_a != num_b:
            return num_a
        return self.text() < other.text()


def _sort_key(value):
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return value
    text = str(value).replace(",", "").replace("٪", "").replace("%", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def table(headers, rows, stretch=0, colours=None, height=None, sortable=False):
    """rows: list of lists.  colours: {row: text colour}."""
    tw = QTableWidget(len(rows), len(headers))
    tw.setHorizontalHeaderLabels(headers)
    tw.verticalHeader().setVisible(False)
    tw.setEditTriggers(QAbstractItemView.NoEditTriggers)
    tw.setSelectionBehavior(QAbstractItemView.SelectRows)
    tw.setSelectionMode(QAbstractItemView.SingleSelection)
    tw.setAlternatingRowColors(True)
    tw.verticalHeader().setDefaultSectionSize(32)
    fill_table(tw, rows, stretch, colours)
    if sortable:
        # sortable by clicking a column title; keeps the report's own order until then
        tw.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        tw.setSortingEnabled(True)
    # columns sized from their text, fitted to the window, adjustable (qt_app/columns.py)
    from qt_app import columns
    columns.fit(tw, stretch=stretch if stretch is not None and 0 <= stretch < len(headers) else None)
    if height:
        tw.setMinimumHeight(height)
    return tw


def fill_table(tw, rows, stretch=0, colours=None):
    from PySide6.QtGui import QBrush, QColor
    sorting = tw.isSortingEnabled()
    tw.setSortingEnabled(False)
    tw.clearContents()
    tw.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            text = "—" if value in (None, "") else str(value)
            item = SortItem(rtl.t(text), _sort_key(value))
            item.setTextAlignment(int(Qt.AlignVCenter | (Qt.AlignRight if c == stretch else Qt.AlignHCenter)))
            colour = (colours or {}).get(r)
            if colour:
                item.setForeground(QBrush(QColor(colour)))
            if c == 0:
                item.setData(Qt.UserRole, r)
            tw.setItem(r, c, item)
    tw.setSortingEnabled(sorting)


def displayed_order(tw):
    """Original row numbers in the order shown (after sorting by a column)."""
    out = []
    for r in range(tw.rowCount()):
        item = tw.item(r, 0)
        if item is not None and item.data(Qt.UserRole) is not None:
            out.append(int(item.data(Qt.UserRole)))
    return out


def empty_label(text):
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setAlignment(Qt.AlignCenter)
    lab.setMinimumHeight(90)
    lab.setWordWrap(True)
    return lab


def _charts():
    try:
        from PySide6 import QtCharts
        return QtCharts
    except ImportError:
        return None


def _chart_view(chart, height):
    from PySide6.QtGui import QPainter
    view = _charts().QChartView(chart)
    view.setRenderHint(QPainter.Antialiasing)
    view.setMinimumHeight(height)
    view.setLayoutDirection(Qt.LeftToRight)
    return view


def bar_chart(categories, series, height=280, title="", y_title="", value_labels=False):
    """[(name, values, colour)] -> grouped bars, or None without QtCharts."""
    charts = _charts()
    if charts is None:
        return None
    from PySide6.QtGui import QColor
    chart = charts.QChart()
    chart.setBackgroundVisible(False)
    if title:
        chart.setTitle(rtl.t(title))
    chart.legend().setAlignment(Qt.AlignBottom)
    bars = charts.QBarSeries()
    top = 1.0
    for name, values, colour in series:
        s = charts.QBarSet(rtl.t(name))
        s.append([float(v or 0) for v in values])
        s.setColor(QColor(colour))
        s.setBorderColor(QColor("white"))
        bars.append(s)
        top = max([top] + [float(v or 0) for v in values])
    chart.addSeries(bars)
    ax = charts.QBarCategoryAxis()
    ax.append([rtl.t(c) for c in categories])
    ay = charts.QValueAxis()
    ay.setRange(0, top * 1.15)
    ay.setLabelFormat("%.0f" if top >= 10 else "%.1f")
    if y_title:
        ay.setTitleText(y_title)
    chart.addAxis(ax, Qt.AlignBottom)
    chart.addAxis(ay, Qt.AlignLeft)
    bars.attachAxis(ax)
    bars.attachAxis(ay)
    if value_labels:
        bars.setLabelsVisible(True)
        bars.setLabelsFormat("@value")
        bars.setLabelsPosition(charts.QAbstractBarSeries.LabelsOutsideEnd)
    if len(series) == 1:
        chart.legend().setVisible(False)
    return _chart_view(chart, height)


def pie_chart(labels, values, colours, title="", height=300):
    """Pie with percentages (matplotlib autopct="%1.1f%%"), or None."""
    charts = _charts()
    if charts is None:
        return None
    from PySide6.QtGui import QColor, QPen
    chart = charts.QChart()
    chart.setBackgroundVisible(False)
    if title:
        chart.setTitle(rtl.t(title))
    chart.legend().setAlignment(Qt.AlignRight)
    pie = charts.QPieSeries()
    total = sum(float(v or 0) for v in values) or 1.0
    for label, value, colour in zip(labels, values, colours):
        sl = pie.append(f"{rtl.t(str(label))}  {float(value or 0) / total * 100:.1f}%", float(value or 0))
        sl.setColor(QColor(colour))
        sl.setPen(QPen(QColor("white"), 1.5))
        sl.setLabelVisible(float(value or 0) > 0)
    chart.addSeries(pie)
    return _chart_view(chart, height)


# ---------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------

class ReportsPage(Page):
    title = "تحلیل و گزارشات"

    def __init__(self, parent=None):
        super().__init__(parent)
        from utils.date_helpers import tehran_now
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(PageHeader("تحلیل و گزارشات", "شاخص‌های نگهداری و تعمیرات در بازه انتخاب‌شده", "📈"))
        from qt_app.widgets import AdaptiveBar
        bar_box = QWidget()
        outer = QVBoxLayout(bar_box)
        outer.setContentsMargins(20, 10, 20, 6)
        bar = AdaptiveBar()
        outer.addWidget(bar)
        self.start = DateEdit()
        self.start.set((tehran_now() - dt.timedelta(days=30)).date())
        self.end = DateEdit()
        self.end.set(tehran_now().date())
        # no «بروزرسانی» button: a changed date applies at once (Enter, leaving the
        # field or the calendar); the data is read again every time the page is
        # opened and with F5
        self.start.changed.connect(self._dates_changed)
        self.end.changed.connect(self._dates_changed)
        self.date_msg = QLabel("")
        self.date_msg.setStyleSheet("color: #C0392B; font-weight: bold;")
        bar.group(QLabel("از تاریخ:"), self.start, QLabel("تا تاریخ:"), self.end, self.date_msg)
        quick = [QLabel("بازه سریع:")]
        for text, days in (("۷ روز", 7), ("۳۰ روز", 30), ("۹۰ روز", 90), ("امسال", None)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, d=days: self._quick(d))
            quick.append(b)
        hint = QLabel("  (F5: خواندن دوباره)")
        hint.setObjectName("muted")
        hint.setToolTip("گزارش‌ها هر بار که این صفحه باز شود یا تاریخ عوض شود، دوباره از پایگاه داده خوانده می‌شوند.")
        quick.append(hint)
        bar.group(*quick, stretch_after=True)
        col.addWidget(bar_box)
        self._applied_dates = self.dates()
        self._shown = False

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.frames, self.loaded, self.data = {}, {}, {}
        self.detail_tabs = {}
        for tag, label in TABS:
            page = QWidget()
            page_lay = QVBoxLayout(page)
            page_lay.setContentsMargins(0, 0, 0, 0)
            page_lay.setSpacing(0)
            if tag in EXPORT_TITLE:
                tb = QFrame()
                tl = QHBoxLayout(tb)
                tl.setContentsMargins(20, 8, 20, 8)
                b = QPushButton("📊 خروجی Excel این گزارش")
                b.setObjectName("success")
                b.clicked.connect(lambda _=False, t=tag: self.export(t))
                note = QLabel("بازه زمانی انتخاب‌شده در خروجی اعمال می‌شود")
                note.setObjectName("muted")
                tl.addWidget(note)
                tl.addStretch(1)
                tl.addWidget(b)
                page_lay.addWidget(tb)
            if tag in ("wo_detail", "rr_detail", "parts_detail"):
                holder = QWidget()
                lay = QVBoxLayout(holder)
                lay.setContentsMargins(0, 0, 0, 0)
                page_lay.addWidget(holder, 1)
            else:
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setFrameShape(QFrame.NoFrame)
                holder = QWidget()
                lay = QVBoxLayout(holder)
                lay.setContentsMargins(20, 12, 20, 12)
                lay.setSpacing(12)
                scroll.setWidget(holder)
                page_lay.addWidget(scroll, 1)
            self.tabs.addTab(page, label)
            self.frames[tag] = lay
            self.loaded[tag] = False
        self.tabs.currentChanged.connect(lambda _i: self._ensure())
        from qt_app.widgets import size_by_current_tab
        size_by_current_tab(self.tabs)
        col.addWidget(self.tabs, 1)
        self.dark = False
        self.eq_filters = {}
        self.equipment_table = None
        self.tech_table = None
        self._eq_rows = []
        self._tech_rows = []

    # ------------------------------------------------------------------
    def dates(self):
        """The Gregorian dates of the two fields (JalaliDateEntry.get_date)."""
        try:
            s = self.start.value()
        except ValueError:
            s = None
        try:
            e = self.end.value()
        except ValueError:
            e = None
        return s, e

    def _quick(self, days):
        """ReportsView._set_period."""
        import jdatetime
        from utils.date_helpers import tehran_now
        today = tehran_now().date()
        if days is None:
            j = jdatetime.date.fromgregorian(date=today)
            start = jdatetime.date(j.year, 1, 1).togregorian()
        else:
            start = today - dt.timedelta(days=days)
        self.start.set(start)
        self.end.set(today)
        self._dates_changed()

    def _tag(self):
        return TABS[self.tabs.currentIndex()][0]

    def refresh(self):
        """Opening the page (and F5): the first time load the tab on screen,
        afterwards read everything again (new work orders, automatic PMs, …)."""
        if self._shown:
            self.refresh_all()
        else:
            self._shown = True
            self._ensure()

    def date_error(self):
        """A message when a date field holds text that is not a date
        (it was silently ignored: the report then had no date limit)."""
        bad = []
        for label, field in (("از تاریخ", self.start), ("تا تاریخ", self.end)):
            text = field.edit.text().strip()
            ok = True
            if text:
                try:
                    ok = field.value() is not None
                except ValueError:
                    ok = False
            field.edit.setStyleSheet("" if ok else "border: 2px solid #C0392B;")
            if not ok:
                bad.append(label)
        if bad:
            return f"تاریخ نامعتبر در «{' و '.join(bad)}» (مثال درست: 1405/09/15)"
        s, e = self.dates()
        if s and e and s > e:
            return "«از تاریخ» نمی‌تواند بعد از «تا تاریخ» باشد."
        return ""

    def _dates_changed(self):
        """A new period: the report tabs load again for it, the two detail tabs
        filter their records again (their records do not depend on the period)."""
        message = self.date_error()
        self.date_msg.setText(message)
        if message:
            for tab in self.detail_tabs.values():
                tab.show_date_error(message)
            return
        if self.dates() == self._applied_dates:
            return
        self._applied_dates = self.dates()
        for tag in self.loaded:
            if tag not in ("wo_detail", "rr_detail", "parts_detail"):
                self.loaded[tag] = False
        for tab in self.detail_tabs.values():
            tab.apply_filters()
        self._ensure()

    def refresh_all(self):
        """Read everything again: the report tabs and the work orders / repair
        requests of the two detail tabs (which keep their filters)."""
        message = self.date_error()
        self.date_msg.setText(message)
        if message:
            return
        self._applied_dates = self.dates()
        for tag in self.loaded:
            if tag not in ("wo_detail", "rr_detail", "parts_detail"):
                self.loaded[tag] = False
        for tab in self.detail_tabs.values():
            # read the work orders / repair requests again (new ones, auto PMs, changes);
            # the tab keeps its filters (qt_app/report_tabs._ReportTab._after_load)
            try:
                tab.refresh()
            except Exception:
                pass
        self._ensure()

    def _ensure(self):
        tag = self._tag()
        if tag in ("wo_detail", "rr_detail", "parts_detail"):
            if tag not in self.detail_tabs:
                from qt_app.parts_report import PartsUsageReportTab
                from qt_app.report_tabs import RepairRequestReportTab, WorkOrderReportTab
                cls = {"wo_detail": WorkOrderReportTab, "rr_detail": RepairRequestReportTab,
                       "parts_detail": PartsUsageReportTab}[tag]
                tab = cls(self)
                self.frames[tag].addWidget(tab)
                self.detail_tabs[tag] = tab
                self.loaded[tag] = True
            return
        if self.loaded.get(tag):
            return
        self.loaded[tag] = True
        self._clear(tag)
        s, e = self.dates()
        if s and e and s > e:
            self._failed(tag, "«از تاریخ» بعد از «تا تاریخ» است. بازه را اصلاح کنید.")
            self.loaded[tag] = False
            return
        wait = QLabel("⏳ در حال بارگذاری...")
        wait.setObjectName("muted")
        wait.setAlignment(Qt.AlignCenter)
        wait.setMinimumHeight(120)
        self.frames[tag].addWidget(wait)
        run_async(load, tag, s, e,
                  on_done=lambda data, t=tag: self._render(t, data),
                  on_fail=lambda msg, t=tag: self._failed(t, f"❌ خطا: {msg}"))

    def _clear(self, tag):
        lay = self.frames[tag]
        while lay.count():
            item = lay.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                _delete_layout(item.layout())

    def _failed(self, tag, message):
        self._clear(tag)
        lab = QLabel(rtl.t(message))
        lab.setStyleSheet(f"color: {ACCENT_ROSE};")
        lab.setWordWrap(True)
        lab.setAlignment(Qt.AlignCenter)
        lab.setMinimumHeight(120)
        self.frames[tag].addWidget(lab)

    def _render(self, tag, data):
        self._clear(tag)
        self.data[tag] = data
        lay = self.frames[tag]
        try:
            getattr(self, "_r_" + tag)(lay, data)
        except Exception as exc:          # noqa: BLE001
            try:
                from utils.error_log import log_error
                log_error("qt report " + tag, exc)
            except Exception:
                pass
            self._failed(tag, f"❌ خطا: {exc}")
            return
        lay.addStretch(1)

    # ------------------------------------------------------- 📊 overview
    def _r_overview(self, lay, data):
        """ReportsView._render_overview."""
        summary, backlog = data["summary"], data["backlog"]
        rejection, delay = data["rejection"], data["delay"]
        lay.addWidget(section_title("📌  شاخص‌های اصلی عملکرد"))
        total = summary.get("total_work_orders", 0)
        done = summary.get("completed_work_orders", 0)
        prog = summary.get("in_progress_work_orders", 0)
        overdue = summary.get("overdue_work_orders", 0)
        comp_pct = (done / max(1, total)) * 100 if total else 0
        lay.addWidget(grid_of([
            kpi_tile("کل دستورات کار", total, "تمام دستورات ثبت شده", ACCENT_BLUE, "📋"),
            kpi_tile("تکمیل شده", done, f"{comp_pct:.1f}٪ از کل", SUCCESS, "✅"),
            kpi_tile("در حال انجام", prog, "دستورات فعال", ACCENT_AMBER, "🔄"),
            kpi_tile("معوق", overdue, "نیاز به توجه فوری", ACCENT_ROSE, "🚨"),
            kpi_tile("درصد رد کارها", f"{rejection['percentage']:.1f}٪",
                     f"{rejection['rejected']} از {rejection['total']}", ACCENT_ROSE, "🚫"),
            kpi_tile("مجموع تأخیر", f"{delay['total_minutes']} دقیقه",
                     f"{delay['delayed_count']} کار دارای تأخیر", ACCENT_AMBER, "⏳"),
        ], per_row=6))
        total_eq = summary.get("total_equipment", 0)
        op_eq = summary.get("operational_equipment", 0)
        avg_t = summary.get("avg_completion_time_hours", 0)
        pm_comp = summary.get("pm_compliance_rate", 0)
        op_pct = (op_eq / max(1, total_eq)) * 100 if total_eq else 0
        lay.addWidget(grid_of([
            kpi_tile("کل تجهیزات", total_eq, "تجهیزات ثبت شده", ACCENT_PURP, "⚙️"),
            kpi_tile("عملیاتی", op_eq, f"{op_pct:.1f}٪ آماده", ACCENT_TEAL, "✅"),
            kpi_tile("میانگین زمان تعمیر", f"{avg_t:.1f} ساعت", "میانگین تعمیر", "#795548", "⏱️"),
            kpi_tile("انطباق PM", f"{pm_comp:.1f}٪", "نگهداری پیشگیرانه", NAVY, "🎯"),
        ], per_row=4))
        lay.addWidget(section_title("📂  تحلیل کارهای معوق"))
        lay.addWidget(grid_of([
            kpi_tile("در انتظار", backlog.get("pending", 0), "دستورات معلق", "#FFC107", "⏸️"),
            kpi_tile("در حال انجام", backlog.get("in_progress", 0), "در دست اقدام", "#03A9F4", "🔄"),
            kpi_tile("سررسید گذشته", backlog.get("overdue", 0), "نیاز به اقدام فوری", "#E91E63", "❗"),
            kpi_tile("کل معوقات", backlog.get("total_backlog", 0), "مجموع کارهای باز", "#673AB7", "📋"),
        ], per_row=4))

    # ---------------------------------------------- 📐 scorecard
    def _r_scorecard(self, lay, data):
        from qt_app.report_scorecard import render_scorecard
        render_scorecard(lay, data)

    # ---------------------------------------------- 🛠️ equipment
    def _r_equipment(self, lay, performance_data):
        """ReportsView._render_equipment: filters, group summary, table."""
        self._eq_data = [row for row in (performance_data or []) if isinstance(row, dict)]
        data = self._eq_data
        lay.addWidget(section_title("🛠️  عملکرد تجهیزات"))

        def values(items, empty):
            return [EQ_ALL, *sorted({(v or empty) for v in items})]

        statuses = [EQ_ALL] + [STATUS_FA.get(s, s) for s in sorted({str(r.get("equipment_status") or "")
                                                                   for r in data if r.get("equipment_status")})]
        from qt_app.widgets import WrapGrid, compact_combo
        box = WrapGrid(cell=160, most=6, spacing=(10, 6))
        self.eq_filters = {}
        search = QLineEdit()
        search.textChanged.connect(lambda _t: self._refresh_equipment_table())
        self.eq_filters["search"] = search
        cells = [("🔍  جستجو (نام، کد، دسته، محل)", search)]
        for key, label, items in (
                ("category", "دسته تجهیز", values((r.get("equipment_category") for r in data), EQ_NONE_CATEGORY)),
                ("location", "محل (Location)", values((r.get("equipment_location") for r in data), EQ_NONE_LOCATION)),
                ("status", "وضعیت تجهیز", statuses),
                ("wo", "دستورکار در این بازه", [EQ_ALL, "دارای دستورکار", "بدون دستورکار"]),
                ("prod", "ساعت کار ثبت‌شده", [EQ_ALL, "دارای ساعت کار", "بدون ساعت کار"])):
            combo = compact_combo(QComboBox(), 10)
            combo.addItems(items)
            combo.currentIndexChanged.connect(lambda _i: self._refresh_equipment_table())
            self.eq_filters[key] = combo
            cells.append((label, combo))
        for label, widget in cells:
            holder = QWidget()
            v = QVBoxLayout(holder)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)
            lab = QLabel(label)
            lab.setObjectName("filterLabel")
            v.addWidget(lab)
            v.addWidget(widget)
            box.add(holder)
        lay.addWidget(box)
        tools = QHBoxLayout()
        hint = QLabel("برای جزئیات هر تجهیز روی ردیف آن دوبار کلیک کنید.")
        hint.setObjectName("muted")
        tools.addWidget(hint)
        tools.addStretch(1)
        clear = QPushButton("✖ پاک کردن فیلترها")
        clear.clicked.connect(self._clear_equipment_filters)
        tools.addWidget(clear)
        self.eq_count = QLabel("")
        self.eq_count.setObjectName("countLabel")
        tools.addWidget(self.eq_count)
        lay.addLayout(tools)
        self.eq_summary = QWidget()
        self.eq_summary_lay = QGridLayout(self.eq_summary)
        self.eq_summary_lay.setContentsMargins(0, 0, 0, 0)
        self.eq_summary_lay.setSpacing(8)
        lay.addWidget(self.eq_summary)
        headers = ["شناسه", "کد تجهیز", "نام تجهیز", "دسته", "محل", "وضعیت", "کل WO", "تکمیل شده", "PM", "CM", "EM",
                   "MTBF (h)", "MTTR (h)", "دسترسی٪", "توقف (h)", "هزینه کل (ریال)"]
        self.equipment_table = table(headers, [], stretch=2, height=540, sortable=True)
        self.equipment_table.doubleClicked.connect(self._open_equipment_detail)
        lay.addWidget(self.equipment_table, 1)
        self._refresh_equipment_table()

    def _clear_equipment_filters(self):
        for w in self.eq_filters.values():
            w.blockSignals(True)
            if isinstance(w, QLineEdit):
                w.clear()
            else:
                w.setCurrentIndex(0)
            w.blockSignals(False)
        self._refresh_equipment_table()

    def _eq_get(self, key):
        w = self.eq_filters.get(key)
        if w is None:
            return "" if key == "search" else EQ_ALL
        return w.text() if isinstance(w, QLineEdit) else w.currentText()

    def _equipment_rows_filtered(self):
        """ReportsView._equipment_rows_filtered."""
        data = getattr(self, "_eq_data", None) or []
        search = self._eq_get("search").strip().lower()
        category, location = self._eq_get("category"), self._eq_get("location")
        status, has_wo, has_prod = self._eq_get("status"), self._eq_get("wo"), self._eq_get("prod")
        rows = []
        for eq in data:
            cat = eq.get("equipment_category") or EQ_NONE_CATEGORY
            loc = eq.get("equipment_location") or EQ_NONE_LOCATION
            if search:
                haystack = " ".join(str(v or "") for v in (eq.get("equipment_name"), eq.get("equipment_code"),
                                                           cat, loc)).lower()
                if search not in haystack:
                    continue
            if category not in ("", EQ_ALL) and cat != category:
                continue
            if location not in ("", EQ_ALL) and loc != location:
                continue
            status_text = STATUS_FA.get(eq.get("equipment_status") or "", eq.get("equipment_status") or "")
            if status not in ("", EQ_ALL) and status_text != status:
                continue
            total_wo = int(eq.get("total_work_orders") or 0)
            if has_wo == "دارای دستورکار" and total_wo == 0:
                continue
            if has_wo == "بدون دستورکار" and total_wo > 0:
                continue
            planned = float(eq.get("planned_hours") or 0)
            if has_prod == "دارای ساعت کار" and planned <= 0:
                continue
            if has_prod == "بدون ساعت کار" and planned > 0:
                continue
            rows.append(eq)
        return rows

    def _refresh_equipment_summary(self, rows):
        lay = self.eq_summary_lay
        while lay.count():
            item = lay.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        planned = sum(float(r.get("planned_hours") or 0) for r in rows)
        operating = sum(float(r.get("operating_hours") or 0) for r in rows)
        availability = f"{operating / planned * 100:,.1f}٪" if planned > 0 else "—"
        items = (("تعداد تجهیز", f"{len(rows):,}"),
                 ("کل دستورکارها", f"{sum(int(r.get('total_work_orders') or 0) for r in rows):,}"),
                 ("تکمیل‌شده", f"{sum(int(r.get('completed_work_orders') or 0) for r in rows):,}"),
                 ("PM / CM / EM", "{:,} / {:,} / {:,}".format(sum(int(r.get("pm_work_orders") or 0) for r in rows),
                                                             sum(int(r.get("cm_work_orders") or 0) for r in rows),
                                                             sum(int(r.get("em_work_orders") or 0) for r in rows))),
                 ("دسترسی کل گروه", availability),
                 ("کل توقف (ساعت)", f"{sum(float(r.get('total_downtime_hours') or 0) for r in rows):,.1f}"),
                 ("کل هزینه (ریال)", f"{sum(float(r.get('total_cost') or 0) for r in rows):,.0f}"))
        for i, (label, value) in enumerate(items):
            box = QFrame()
            box.setObjectName("card")
            v = QVBoxLayout(box)
            v.setContentsMargins(10, 6, 10, 6)
            v.setSpacing(0)
            t = QLabel(label)
            t.setObjectName("muted")
            t.setAlignment(Qt.AlignCenter)
            n = QLabel(rtl.t(value))
            n.setAlignment(Qt.AlignCenter)
            n.setStyleSheet(f"font-weight: bold; color: {NAVY};")
            v.addWidget(t)
            v.addWidget(n)
            lay.addWidget(box, 0, i)
            lay.setColumnStretch(i, 1)

    def _refresh_equipment_table(self):
        """ReportsView._refresh_equipment_table."""
        if self.equipment_table is None:
            return
        rows = self._equipment_rows_filtered()
        total = len(getattr(self, "_eq_data", None) or [])
        if not rows:
            text = "بدون نتیجه"
        elif len(rows) == total:
            text = f"{len(rows)} تجهیز"
        else:
            text = f"{len(rows)} از {total} تجهیز"
        self.eq_count.setText(rtl.t(text))
        self._refresh_equipment_summary(rows)
        values = []
        for eq in rows:
            has_logs = float(eq.get("planned_hours") or 0) > 0
            values.append([
                eq.get("equipment_id", 0), eq.get("equipment_code") or "—", eq.get("equipment_name", "—"),
                eq.get("equipment_category") or "—",
                eq.get("equipment_location") or "—",
                STATUS_FA.get(eq.get("equipment_status", ""), eq.get("equipment_status", "—")),
                eq.get("total_work_orders", 0), eq.get("completed_work_orders", 0), eq.get("pm_work_orders", 0),
                eq.get("cm_work_orders", 0), eq.get("em_work_orders", 0),
                eq.get("mtbf_hours", 0) if has_logs else "—", eq.get("mttr_hours", 0),
                eq.get("availability", 0) if has_logs else "—", eq.get("total_downtime_hours", 0),
                f"{float(eq.get('total_cost', 0) or 0):,.0f}"])
        self._eq_rows = values
        fill_table(self.equipment_table, values, stretch=2)

    def _open_equipment_detail(self, index):
        item = self.equipment_table.item(index.row(), 0)
        if item is None:
            return
        values = self._eq_rows[int(item.data(Qt.UserRole))]
        try:
            equipment_id = int(values[0])
        except (TypeError, ValueError):
            error(self, "شناسه تجهیز نامعتبر است.")
            return
        from qt_app.report_details import EquipmentReportDialog
        s, e = self.dates()
        try:
            with busy():
                dialog = EquipmentReportDialog(self, equipment_id, s, e)
        except LookupError:
            error(self, "تجهیز یافت نشد.")
            return
        dialog.exec()

    # ---------------------------------------------------- 📈 KPI
    def _r_kpi(self, lay, data):
        """ReportsView._render_kpi."""
        trend_data, compliance, risk_data = data["trend"], data["compliance"], data["risk"]
        card = Card()
        card.layout_.addWidget(section_title("📅  روند ماهانه PM / CM / EM"))
        if trend_data and any(item["count"] > 0 for item in trend_data):
            months = {}
            for item in trend_data:
                key = f"{item['year']}-{item['month']:02d}"
                months.setdefault(key, {"PM": 0, "CM": 0, "EM": 0})
                typ = item["type"]
                if typ in ("PREVENTIVE", "PM"):
                    months[key]["PM"] += item["count"]
                elif typ == "CORRECTIVE":
                    months[key]["CM"] += item["count"]
                elif typ == "EMERGENCY":
                    months[key]["EM"] += item["count"]
            keys = sorted(months.keys())
            rev = list(reversed(keys))           # right to left: the oldest month on the right
            chart = bar_chart(rev, [("PM", [months[m]["PM"] for m in rev], ACCENT_TEAL),
                                    ("CM", [months[m]["CM"] for m in rev], ACCENT_ROSE),
                                    ("EM", [months[m]["EM"] for m in rev], ACCENT_AMBER)],
                              height=320, title="مقایسه ماهانه PM / CM / EM", y_title="تعداد")
            if chart is not None:
                card.layout_.addWidget(chart)
            else:
                card.layout_.addWidget(table(["ماه", "PM", "CM", "EM"],
                                             [[m, months[m]["PM"], months[m]["CM"], months[m]["EM"]] for m in keys],
                                             stretch=None, height=60 + 32 * min(len(keys), 8)))
        else:
            card.layout_.addWidget(empty_label("داده‌ای برای نمایش ماهانه وجود ندارد."))
        lay.addWidget(card)

        card = Card()
        card.layout_.addWidget(section_title("🎯  انطباق برنامه (به موقع / دیرکرد)"))
        if compliance.get("on_time", 0) > 0 or compliance.get("late", 0) > 0:
            title = f"انطباق برنامه: {compliance.get('compliance_rate', 0):.1f}%"
            chart = pie_chart(["به موقع", "دیرکرد"], [compliance["on_time"], compliance["late"]],
                              [SUCCESS, ACCENT_ROSE], title=title)
            if chart is not None:
                card.layout_.addWidget(chart)
            else:
                card.layout_.addWidget(QLabel(rtl.t(f"{title}  —  به موقع {compliance['on_time']}  /  "
                                                    f"دیرکرد {compliance['late']}")))
        else:
            card.layout_.addWidget(empty_label("داده‌ای وجود ندارد"))
        lay.addWidget(card)

        if risk_data:
            card = Card()
            card.layout_.addWidget(section_title("⚠️  تجهیزات با ریسک بالا"))
            rows, colours = [], {}
            for i, item in enumerate(risk_data[:10]):
                score = item.get("risk_score", 0)
                level = item.get("risk_level", "")
                tag = ("high" if score >= 70 or level == "HIGH"
                       else "medium" if score >= 40 or level == "MEDIUM" else "low")
                colours[i] = {"high": ACCENT_ROSE, "medium": ACCENT_AMBER, "low": SUCCESS}[tag]
                rows.append([item.get("equipment_code") or "—", item.get("equipment_name", "—"), f"{score:.1f}",
                             "بالا" if tag == "high" else "متوسط" if tag == "medium" else "پایین",
                             item.get("failure_count", 0), f"{item.get('avg_downtime_hours', 0):.1f}"])
            card.layout_.addWidget(table(["کد تجهیز", "تجهیز", "امتیاز ریسک", "سطح ریسک", "تعداد خرابی",
                                          "متوسط توقف (h)"],
                                         rows, stretch=1, colours=colours, height=60 + 32 * len(rows)))
            lay.addWidget(card)

    # ---------------------------------------------------- 💰 cost
    def _r_cost(self, lay, cost_data):
        """ReportsView._render_cost."""
        card = Card()
        card.layout_.addWidget(section_title("💰  توزیع هزینه‌ها"))
        breakdown = cost_data.get("breakdown") or []
        if breakdown:
            total = cost_data.get("total_cost", 0)
            title = f"توزیع هزینه (جمع: {total:,.0f} ریال)"
            palette = [ACCENT_BLUE, ACCENT_TEAL, ACCENT_AMBER, ACCENT_PURP, ACCENT_ROSE]
            chart = pie_chart([d["type"] for d in breakdown], [d["total_cost"] for d in breakdown],
                              palette[:len(breakdown)], title=title, height=380)
            if chart is not None:
                card.layout_.addWidget(chart)
            else:
                card.layout_.addWidget(QLabel(rtl.t(title)))
                card.layout_.addWidget(table(["نوع", "هزینه (ریال)"],
                                             [[d["type"], f"{d['total_cost']:,.0f}"] for d in breakdown]))
        else:
            card.layout_.addWidget(empty_label("داده‌ای برای نمایش وجود ندارد"))
        lay.addWidget(card)

    # ---------------------------------------------------- 👷 personnel
    # ------------------------------------------------- shared filter row
    def _filter_row(self, lay, specs, on_change, store):
        """specs: [(key, label, widget)] -> labelled filters, as many in a row
        as fit the width (more rows when the window is narrow)."""
        from qt_app.widgets import WrapGrid
        box = WrapGrid(cell=160, most=len(specs), spacing=(10, 6))
        for key, label, widget in specs:
            holder = QWidget()
            v = QVBoxLayout(holder)
            v.setContentsMargins(0, 0, 0, 0)
            v.setSpacing(3)
            lab = QLabel(label)
            lab.setObjectName("filterLabel")
            v.addWidget(lab)
            v.addWidget(widget)
            store[key] = widget
            if isinstance(widget, QLineEdit):
                widget.textChanged.connect(lambda _t: on_change())
            elif isinstance(widget, QComboBox):
                widget.currentIndexChanged.connect(lambda _i: on_change())
            else:
                widget.toggled.connect(lambda _c: on_change())
            box.add(holder)
        lay.addWidget(box)

    @staticmethod
    def _combo(values):
        from qt_app.widgets import compact_combo
        c = compact_combo(QComboBox(), 10)
        c.addItems(list(values))
        return c

    @staticmethod
    def _clear_filters(store, refresh):
        from PySide6.QtWidgets import QCheckBox
        for w in store.values():
            w.blockSignals(True)
            if isinstance(w, QLineEdit):
                w.clear()
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(0)
            elif isinstance(w, QCheckBox):
                w.setChecked(False)
            w.blockSignals(False)
        refresh()

    # ---------------------------------------------------- 👷 personnel
    def _r_tech(self, lay, personnel_data):
        """ReportsView._render_tech + filters, and the repair requests
        («احکام تعمیرات» - work outside work orders) of every person, so the
        whole work of each person is in one row."""
        from PySide6.QtWidgets import QCheckBox
        card = Card()
        card.layout_.addWidget(section_title("👷  عملکرد پرسنل انجام‌دهنده"))
        note = QLabel("دستور کارها: پرسنلی که هنگام درخواست اتمام انتخاب شده‌اند.   "
                      "احکام تعمیرات: پرسنل انجام‌دهندهٔ حکم (بر اساس زمان اعلام خرابی در همین بازه).")
        note.setObjectName("muted")
        note.setWordWrap(True)
        card.layout_.addWidget(note)
        self._personnel_data = personnel_data or []
        self.tech_table = None
        self._tech_rows = []
        if not personnel_data:
            card.layout_.addWidget(empty_label(
                "داده‌ای برای نمایش وجود ندارد.\n\nبرای ثبت عملکرد پرسنل، ابتدا دستورکار باید با انتخاب دپارتمان "
                "ایجاد و سپس هنگام درخواست اتمام، پرسنل همان دپارتمان انتخاب شود."))
            lay.addWidget(card)
            return
        self.tech_filters = {}
        depts = sorted({i.get("department_name") or "—" for i in personnel_data})
        only = QCheckBox("فقط پرسنل دارای کار")
        only.setChecked(True)
        self._filter_row(card.layout_, [
            ("search", "🔍  جستجو (نام یا شماره پرسنلی)", QLineEdit()),
            ("dept", "دپارتمان", self._combo([EQ_ALL] + depts)),
            ("kind", "نوع کار", self._combo([EQ_ALL, "دارای دستور کار", "دارای حکم تعمیرات"])),
            ("only", " ", only),
        ], self._refresh_tech_table, self.tech_filters)
        tools = QHBoxLayout()
        tools.addStretch(1)
        clear = QPushButton("✖ پاک کردن فیلترها")
        clear.clicked.connect(lambda: (self._clear_filters(self.tech_filters, self._refresh_tech_table),
                                       self.tech_filters["only"].setChecked(True)))
        tools.addWidget(clear)
        self.tech_count = QLabel("")
        self.tech_count.setObjectName("countLabel")
        tools.addWidget(self.tech_count)
        card.layout_.addLayout(tools)
        self.tech_summary = QLabel("")
        self.tech_summary.setStyleSheet(f"font-weight: bold; color: {NAVY};")
        self.tech_summary.setWordWrap(True)
        card.layout_.addWidget(self.tech_summary)
        self.tech_table = table(["پرسنل", "دپارتمان", "کل\nدستور کار", "دستور کار\nتکمیل", "نرخ\nتکمیل٪",
                                 "میانگین\nزمان (h)", "احکام تعمیرات\nانجام‌شده", "احکام باز\n(ارجاع‌شده)",
                                 "جمع کارهای\nانجام‌شده", "جمع ساعت\nکار (h)"],
                                [], stretch=0, height=520, sortable=True)
        card.layout_.addWidget(self.tech_table, 1)
        lay.addWidget(card, 1)
        self._refresh_tech_table()

    def _tech_filtered(self):
        f = getattr(self, "tech_filters", {})
        text = f["search"].text().strip().lower() if "search" in f else ""
        dept = f["dept"].currentText() if "dept" in f else EQ_ALL
        kind = f["kind"].currentText() if "kind" in f else EQ_ALL
        only = f["only"].isChecked() if "only" in f else False
        variants = [v.lower() for v in rtl.search_variants(text)] if text else []
        out = []
        for item in self._personnel_data:
            name = f"{item.get('personnel_name', '')} {item.get('personnel_code', '')}".lower()
            if variants and not any(v in name for v in variants):
                continue
            if dept != EQ_ALL and (item.get("department_name") or "—") != dept:
                continue
            if kind == "دارای دستور کار" and not item.get("total_tasks"):
                continue
            if kind == "دارای حکم تعمیرات" and not (item.get("rr_done") or item.get("rr_open")):
                continue
            if only and not (item.get("total_tasks") or item.get("rr_done") or item.get("rr_open")):
                continue
            out.append(item)
        return out

    def _refresh_tech_table(self):
        if self.tech_table is None:
            return
        items = self._tech_filtered()
        rows = [[i.get("personnel_name", "—"), i.get("department_name", "—"), i.get("total_tasks", 0),
                 i.get("completed_tasks", 0), f"{i.get('completion_rate', 0):.1f}",
                 f"{i.get('avg_completion_hours', 0):.1f}", i.get("rr_done", 0), i.get("rr_open", 0),
                 i.get("all_done", 0), f"{i.get('all_hours', 0):.1f}"] for i in items]
        self._tech_rows = rows
        fill_table(self.tech_table, rows, stretch=0)
        total = len(self._personnel_data)
        self.tech_count.setText(rtl.t(f"{len(items)} از {total} نفر" if len(items) != total else f"{total} نفر"))
        wo = sum(i.get("completed_tasks", 0) for i in items)
        rr = sum(i.get("rr_done", 0) for i in items)
        hours = sum(i.get("all_hours", 0) for i in items)
        self.tech_summary.setText(rtl.t(f"جمع: دستور کار تکمیل‌شده {wo:,}   ·   احکام تعمیرات انجام‌شده {rr:,}   ·   "
                                        f"کل کارهای انجام‌شده {wo + rr:,}   ·   ساعت کار {hours:,.1f}"))

    # ---------------------------------------------------- ⚠️ failures
    def _r_failure(self, lay, events):
        """«پرتکرارترین خرابی‌ها» (the same counting as ReportsView._render_failure)
        with filters to look closer: equipment, category, location,
        department, type and text; per equipment; and the work orders."""
        self._failure_events = events or []
        card = Card()
        card.layout_.addWidget(section_title("⚠️  پرتکرارترین خرابی‌ها"))
        if not events:
            card.layout_.addWidget(empty_label("هیچ خرابی ثبت نشده است."))
            self.failure_table = None
            lay.addWidget(card, 1)
            return

        def values(key):
            return [EQ_ALL] + sorted({e[key] for e in events})

        self.failure_filters = {}
        self._filter_row(card.layout_, [
            ("search", "🔍  جستجو (علت، عنوان، تجهیز)", QLineEdit()),
            ("equipment", "تجهیز", self._combo(values("equipment"))),
            ("category", "دسته تجهیز", self._combo(values("category"))),
            ("location", "محل", self._combo(values("location"))),
            ("department", "دپارتمان", self._combo(values("department"))),
            ("type", "نوع", self._combo([EQ_ALL, "CM", "EM"])),
            ("group", "گروه‌بندی", self._combo(["علت / عنوان", "فقط علت ثبت‌شده", "فقط عنوان"])),
        ], self._refresh_failure, self.failure_filters)
        tools = QHBoxLayout()
        hint = QLabel("روی هر خرابی کلیک کنید تا دستور کارهای آن پایین دیده شود؛ دوبار کلیک روی دستور کار جزئیات آن را باز می‌کند.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        tools.addWidget(hint, 1)
        clear = QPushButton("✖ پاک کردن فیلترها")
        clear.clicked.connect(lambda: self._clear_filters(self.failure_filters, self._refresh_failure))
        tools.addWidget(clear)
        self.failure_count = QLabel("")
        self.failure_count.setObjectName("countLabel")
        tools.addWidget(self.failure_count)
        card.layout_.addLayout(tools)
        self.failure_table = table(["توضیحات خرابی", "تعداد تکرار", "تعداد تجهیز", "CM", "EM", "آخرین مورد"],
                                   [], stretch=0, height=360, sortable=True)
        self.failure_table.itemSelectionChanged.connect(self._failure_selected)
        card.layout_.addWidget(self.failure_table)
        lay.addWidget(card)

        from qt_app.widgets import WrapGrid
        row = WrapGrid(cell=460, most=2, spacing=(10, 10))
        eq_card = Card()
        eq_card.layout_.addWidget(section_title("🛠️  تجهیزات با بیشترین خرابی"))
        self.failure_eq_table = table(["کد تجهیز", "تجهیز", "دسته", "تعداد خرابی", "تعداد نوع خرابی"], [], stretch=1,
                                      height=300, sortable=True)
        eq_card.layout_.addWidget(self.failure_eq_table)
        row.add(eq_card)
        wo_card = Card()
        self.failure_wo_title = section_title("📋  دستور کارها")
        wo_card.layout_.addWidget(self.failure_wo_title)
        self.failure_wo_table = table(["شناسه", "تاریخ", "کد تجهیز", "تجهیز", "دپارتمان", "نوع", "عنوان"], [], stretch=6,
                                      height=300, sortable=True)
        self.failure_wo_table.doubleClicked.connect(self._failure_open_wo)
        wo_card.layout_.addWidget(self.failure_wo_table)
        row.add(wo_card)
        lay.addWidget(row)
        self._refresh_failure()

    def _failure_filtered(self):
        f = self.failure_filters
        text = f["search"].text().strip().lower()
        variants = [v.lower() for v in rtl.search_variants(text)] if text else []
        group = f["group"].currentText()
        out = []
        for e in self._failure_events:
            if variants and not any(v in f"{e['description']} {e['title']} {e['equipment']}".lower()
                                    for v in variants):
                continue
            skip = False
            for key in ("equipment", "category", "location", "department", "type"):
                value = f[key].currentText()
                if value != EQ_ALL and e[key] != value:
                    skip = True
                    break
            if skip:
                continue
            if group == "فقط علت ثبت‌شده":
                if not e["cause"]:
                    continue
                e = dict(e, description=f"علت: {e['cause']}")
            elif group == "فقط عنوان":
                e = dict(e, description=e["title"])
            out.append(e)
        return out

    def _refresh_failure(self):
        from collections import defaultdict
        from utils.date_helpers import to_jalali_date_str
        if getattr(self, "failure_table", None) is None:
            return
        events = self._failure_filtered()
        self._failure_shown = events
        groups = defaultdict(list)
        for e in events:
            groups[e["description"]].append(e)
        ordered = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        self._failure_groups = ordered
        rows = []
        for key, items in ordered:
            last = max((i["date"] for i in items if i["date"]), default=None)
            rows.append([key, len(items), len({i["equipment"] for i in items}),
                         sum(i["type"] == "CM" for i in items), sum(i["type"] == "EM" for i in items),
                         to_jalali_date_str(last) if last else "—"])
        fill_table(self.failure_table, rows, stretch=0)
        by_eq = defaultdict(list)
        for e in events:
            by_eq[e["equipment"]].append(e)
        eq_rows = [[items[0].get("code") or "—", name, items[0]["category"], len(items),
                    len({i["description"] for i in items})]
                   for name, items in sorted(by_eq.items(), key=lambda kv: (-len(kv[1]), kv[0]))]
        fill_table(self.failure_eq_table, eq_rows, stretch=1)
        total = len(self._failure_events)
        self.failure_count.setText(rtl.t(f"{len(events)} از {total} خرابی" if len(events) != total
                                         else f"{total} خرابی"))
        self._show_failure_wos(events, "📋  دستور کارها (همه خرابی‌های فیلترشده)")

    def _show_failure_wos(self, events, title):
        from utils.date_helpers import to_jalali_date_str
        self.failure_wo_title.setText(rtl.t(title))
        ordered = sorted(events, key=lambda e: e["date"] or dt.datetime.min, reverse=True)
        self._failure_wo_ids = [e["id"] for e in ordered]
        fill_table(self.failure_wo_table, [[e["id"], to_jalali_date_str(e["date"]) if e["date"] else "—",
                                            e.get("code") or "—", e["equipment"], e["department"], e["type"],
                                            e["title"]]
                                           for e in ordered], stretch=6)

    def _failure_selected(self):
        rows = self.failure_table.selectionModel().selectedRows()
        if not rows:
            return
        item = self.failure_table.item(rows[0].row(), 0)
        if item is None or item.data(Qt.UserRole) is None:
            return
        key, items = self._failure_groups[int(item.data(Qt.UserRole))]
        self._show_failure_wos(items, f"📋  دستور کارهای «{key}»")

    def _failure_open_wo(self, index):
        item = self.failure_wo_table.item(index.row(), 0)
        if item is None or item.data(Qt.UserRole) is None:
            return
        from qt_app.report_details import show_work_order
        show_work_order(self, self._failure_wo_ids[int(item.data(Qt.UserRole))])

    # ------------------------------------------------------------ export
    def collect_tab_data(self, tag):
        """ReportsView._collect_tab_data: the rows the Excel file gets."""
        if tag == "equipment":
            tw = self.equipment_table
            if tw is None:
                return []
            headers = ["شناسه", "کد تجهیز", "نام تجهیز", "دسته", "محل", "وضعیت", "کل WO", "تکمیل شده", "PM", "CM", "EM",
                       "MTBF (ساعت)", "MTTR (ساعت)", "دسترسی (%)", "توقف (ساعت)", "هزینه کل (ریال)"]
            return [{h: tree_value(v) for h, v in zip(headers, self._eq_rows[i])} for i in displayed_order(tw)]
        if tag == "tech":
            tw = self.tech_table
            if tw is None:
                return []
            heads = ["پرسنل", "دپارتمان", "کل وظایف", "تکمیل شده", "نرخ تکمیل (%)", "میانگین زمان (ساعت)",
                     "احکام تعمیرات انجام‌شده", "احکام باز (ارجاع‌شده)", "جمع کارهای انجام‌شده",
                     "جمع ساعت کار (ساعت)"]
            return [{h: tree_value(v) for h, v in zip(heads, self._tech_rows[i])} for i in displayed_order(tw)]
        if tag == "failure":
            tw = getattr(self, "failure_table", None)
            if tw is None:
                return []
            out = []
            for i in displayed_order(tw):
                key, items = self._failure_groups[i]
                out.append({"توضیحات خرابی": key, "تعداد تکرار": len(items),
                            "تعداد تجهیز": len({e["equipment"] for e in items}),
                            "CM": sum(e["type"] == "CM" for e in items), "EM": sum(e["type"] == "EM" for e in items)})
            return out
        if tag == "kpi":
            return kpi_rows(self.data.get("kpi") or {})
        return []

    def export(self, tag):
        """ReportsView._export_tab_to_excel."""
        title = EXPORT_TITLE[tag]
        start_date, end_date = self.dates()
        if start_date is None or end_date is None:
            warn(self, "لطفاً تاریخ شروع و پایان گزارش را مشخص کنید.", "بازه گزارش")
            return
        if start_date > end_date:
            warn(self, "تاریخ شروع نمی‌تواند بعد از تاریخ پایان باشد.", "بازه گزارش")
            return
        data = self.collect_tab_data(tag)
        if not data:
            warn(self, "داده‌ای برای خروجی وجود ندارد!")
            return
        from utils.date_helpers import jalali_stamp
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره خروجی", f"{title}_{jalali_stamp()}.xlsx",
                                              "Excel files (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        from qt_app.progress import save_file
        if not save_file(self, f"خروجی Excel «{title}»",
                         lambda out: write_tab_excel(data, out, title, start_date, end_date), path,
                         on_error=lambda msg: error(self, f"خطا در ایجاد خروجی:\n{msg}")):
            return
        info(self, "خروجی Excel با موفقیت ذخیره شد!", "موفق")

    def apply_theme(self, dark):
        self.dark = dark


def _delete_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout():
            _delete_layout(item.layout())


def kpi_rows(kpi):
    """ReportsView._collect_tab_data for «تحلیل KPI»."""
    if not isinstance(kpi, dict):
        return []
    rows = []
    for item in kpi.get("trend") or []:
        if not isinstance(item, dict):
            continue
        rows.append({"بخش": "روند ماهانه PM / CM / EM", "شاخص": item.get("type", "—"),
                     "دوره": (f"{item.get('year', '—')}/{int(item.get('month', 0) or 0):02d}"
                              if item.get("month") is not None else "—"),
                     "مقدار": item.get("count", 0), "توضیحات": "تعداد دستورکار در ماه"})
    compliance = kpi.get("compliance") or {}
    if isinstance(compliance, dict):
        for name, key, note in (("کل وظایف برنامه", "total_tasks", "کل برنامه‌های بررسی‌شده"),
                                ("انجام به موقع", "on_time", "وظایف انجام‌شده در موعد"),
                                ("تاخیر", "late", "وظایف انجام‌شده با تأخیر"),
                                ("نرخ انطباق (%)", "compliance_rate", "درصد انطباق برنامه")):
            rows.append({"بخش": "انطباق برنامه", "شاخص": name, "دوره": "بازه انتخاب‌شده",
                         "مقدار": compliance.get(key, 0), "توضیحات": note})
    pm_cm = kpi.get("pm_cm") or {}
    if isinstance(pm_cm, dict):
        for name, key, note in (("PM", "preventive_count", "دستورکار پیشگیرانه"),
                                ("CM", "corrective_count", "دستورکار اصلاحی"),
                                ("EM", "emergency_count", "دستورکار اضطراری"),
                                ("نسبت PM/CM", "ratio", "نسبت دستورکارهای PM به CM")):
            rows.append({"بخش": "نسبت PM / CM / EM", "شاخص": name, "دوره": "بازه انتخاب‌شده",
                         "مقدار": pm_cm.get(key, 0), "توضیحات": note})
    for item in (kpi.get("risk") or [])[:10]:
        if not isinstance(item, dict):
            continue
        score = item.get("risk_score", 0) or 0
        level = item.get("risk_level", "—")
        if score >= 70 or level == "HIGH":
            level_text = "بالا"
        elif score >= 40 or level == "MEDIUM":
            level_text = "متوسط"
        else:
            level_text = "پایین"
        code = item.get("equipment_code") or ""
        rows.append({"بخش": "تجهیزات با ریسک بالا",
                     "شاخص": f"{item.get('equipment_name', '—')} ({code})" if code else item.get("equipment_name", "—"),
                     "دوره": "بازه انتخاب‌شده", "مقدار": score,
                     "توضیحات": (f"سطح: {level_text} | تعداد خرابی: {item.get('failure_count', 0)} | "
                                 f"متوسط توقف: {item.get('avg_downtime_hours', 0):.1f} ساعت")})
    return rows


def write_tab_excel(data, filename, tab_title, start_date, end_date):
    """ReportsView._export_tab_to_excel - the same sheet, cell by cell."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from utils.date_helpers import tehran_now, to_jalali_date_str, to_jalali_datetime_str
    wb = Workbook()
    ws = wb.active
    ws.title = tab_title[:31]
    ws.sheet_view.rightToLeft = True
    ws.sheet_view.showGridLines = False
    ws.page_setup.paperSize = "9"  # A4
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.35
    ws.page_margins.bottom = 0.35
    ws.page_margins.header = 0.15
    ws.page_margins.footer = 0.15
    ws.print_options.horizontalCentered = True
    headers = list(data[0].keys())
    max_cols = len(headers)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_cols)
    cell = ws.cell(row=1, column=1, value="شرکت گلا — سیستم نگهداری پیشگیرانه")
    cell.font = Font(name="Tahoma", size=12, bold=True, color="FFFFFF")
    cell.fill = PatternFill(start_color="1A2A44", end_color="1A2A44", fill_type="solid")
    cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_cols)
    tc = ws.cell(row=2, column=1, value=tab_title)
    tc.font = Font(name="Tahoma", size=14, bold=True, color="1A2A44")
    tc.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 25
    start = to_jalali_date_str(start_date)
    end = to_jalali_date_str(end_date)
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=max_cols)
    ic = ws.cell(row=3, column=1, value=(f"بازه گزارش: {start} تا {end}  |  "
                                         f"تاریخ تهیه: {to_jalali_datetime_str(tehran_now())}"))
    ic.font = Font(name="Tahoma", size=9, italic=True, color="5F6368")
    ic.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 20
    header_row = 5
    for ci, header in enumerate(headers, 1):
        c = ws.cell(row=header_row, column=ci, value=header)
        c.font = Font(name="Tahoma", size=10, bold=True, color="FFFFFF")
        c.fill = PatternFill(start_color="1A2A44", end_color="1A2A44", fill_type="solid")
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(left=Side(style="thin"), right=Side(style="thin"), top=Side(style="thin"),
                          bottom=Side(style="thin"))
    ws.row_dimensions[header_row].height = 28
    for ri, row_data in enumerate(data, start=header_row + 1):
        bg = "F4F6F9" if ri % 2 == 0 else "FFFFFF"
        for ci, value in enumerate(row_data.values(), 1):
            c = ws.cell(row=ri, column=ci, value=value)
            c.font = Font(name="Tahoma", size=9)
            c.fill = PatternFill(start_color=bg, end_color=bg, fill_type="solid")
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = Border(left=Side(style="thin", color="E8ECF0"), right=Side(style="thin", color="E8ECF0"),
                              top=Side(style="thin", color="E8ECF0"), bottom=Side(style="thin", color="E8ECF0"))
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                try:
                    c.number_format = "#,##0.00" if isinstance(value, float) else "#,##0"
                except Exception:
                    pass
        ws.row_dimensions[ri].height = 20
    for ci in range(1, len(headers) + 1):
        max_len = 10
        for r in range(header_row, header_row + len(data) + 1):
            v = ws.cell(row=r, column=ci).value
            if v:
                max_len = max(max_len, len(str(v)))
        ws.column_dimensions[get_column_letter(ci)].width = min(max_len + 2, 50)
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    last_row = header_row + len(data)
    last_col = len(headers)
    ws.print_area = f"A1:{get_column_letter(last_col)}{max(last_row, header_row)}"
    ws.print_title_rows = "1:5"
    wb.save(filename)
    return filename
