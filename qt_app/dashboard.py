"""Dashboard: greeting banner, KPI cards, live charts, open work orders, next PMs."""

from __future__ import annotations

try:
    from PySide6.QtCharts import (QBarCategoryAxis, QBarSeries, QBarSet, QChart, QChartView,
                                  QPieSeries, QStackedBarSeries, QValueAxis)
    HAS_CHARTS = True
except ImportError:          # some PySide6 builds come without QtCharts
    HAS_CHARTS = False
from PySide6.QtCore import QMargins, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from qt_app import data, rtl
from qt_app.data import fa
from qt_app.theme import KPI, badge
from qt_app.widgets import Card, KpiCard, Page, run_async, section_title


class DashboardPage(Page):
    title = "داشبورد"
    open_work_order = Signal(int)
    go = Signal(str)

    def __init__(self, user_name="", parent=None):
        super().__init__(parent)
        self.dark = False
        self._data = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("page")
        scroll.setWidget(body)
        self.col = QVBoxLayout(body)
        self.col.setContentsMargins(24, 20, 24, 24)
        self.col.setSpacing(16)

        # --- greeting banner ---------------------------------------------
        hero = QWidget()
        hero.setObjectName("hero")
        hero.setAttribute(Qt.WA_StyledBackground, True)
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(26, 20, 26, 20)
        text = QVBoxLayout()
        self.hello = QLabel(f"سلام {user_name} 👋" if user_name else "سلام 👋")
        self.hello.setStyleSheet("font-size: 17pt; font-weight: bold;")
        self.hero_sub = QLabel("در حال آماده‌سازی خلاصه امروز…")
        self.hero_sub.setObjectName("heroSub")
        self.hero_sub.setStyleSheet("font-size: 10pt;")
        self.hero_sub.setWordWrap(True)          # small screens: two lines instead of a wider page
        text.addWidget(self.hello)
        text.addWidget(self.hero_sub)
        hero_row.addLayout(text)
        hero_row.addStretch(1)
        for label, key in (("📝  دستور کارها", "work_orders"), ("🔄  بروزرسانی", "refresh")):
            button = QPushButton(label)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet("QPushButton { background: rgba(255,255,255,0.14); color: white;"
                                 " border: 1px solid rgba(255,255,255,0.25); border-radius: 10px;"
                                 " padding: 9px 18px; font-weight: bold; }"
                                 "QPushButton:hover { background: rgba(255,255,255,0.26); }")
            button.clicked.connect(self.refresh if key == "refresh" else (lambda _=False, k=key: self.go.emit(k)))
            hero_row.addWidget(button)
        self.col.addWidget(hero)

        # --- KPI cards ------------------------------------------------------
        grid = QGridLayout()
        grid.setSpacing(14)
        specs = [
            ("pm", "انطباق PM", "🎯", KPI["purple"]), ("rate", "نرخ تکمیل", "📈", KPI["teal"]),
            ("done", "تکمیل‌شده", "✅", KPI["green"]), ("total", "کل دستور کارها", "🗂", KPI["blue"]),
            ("open", "دستور کار باز", "🔧", KPI["orange"]), ("overdue", "PM معوق", "⏰", KPI["red"]),
            ("em", "اضطراری", "🚨", "#E11D48"), ("eq", "تجهیزات", "⚙", "#0EA5E9"),
        ]
        self.kpis = {}
        for i, (key, title, icon, color) in enumerate(specs):
            card = KpiCard(title, icon, color)
            self.kpis[key] = card
            grid.addWidget(card, i // 4, i % 4)
        self.col.addLayout(grid)

        # --- charts ---------------------------------------------------------
        charts = QHBoxLayout()
        charts.setSpacing(14)
        self.bar_card = Card()
        self.bar_card.layout_.addWidget(section_title("📊  دستور کارهای ۱۲ ماه اخیر"))
        self.bar_view = QChartView() if HAS_CHARTS else self._no_charts()
        self.bar_view.setRenderHint(QPainter.Antialiasing)
        self.bar_view.setMinimumHeight(290)
        self.bar_view.setLayoutDirection(Qt.LeftToRight)
        self.bar_view.setBackgroundBrush(Qt.transparent)
        self.bar_card.layout_.addWidget(self.bar_view)
        charts.addWidget(self.bar_card, 3)
        self.pie_card = Card()
        self.pie_card.layout_.addWidget(section_title("🍩  وضعیت دستور کارها"))
        self.pie_view = QChartView() if HAS_CHARTS else self._no_charts()
        self.pie_view.setRenderHint(QPainter.Antialiasing)
        self.pie_view.setMinimumHeight(290)
        self.pie_view.setBackgroundBrush(Qt.transparent)
        self.pie_card.layout_.addWidget(self.pie_view)
        charts.addWidget(self.pie_card, 2)
        self.col.addLayout(charts)

        # --- «تمرکز عملیاتی» (DashboardView._build_focus_strip) --------------
        self.col.addWidget(section_title("⚡  تمرکز عملیاتی"))
        focus = QGridLayout()
        focus.setSpacing(12)
        self.focus = {}
        for i, (key, title, note, color, icon) in enumerate((
                ("open", "کارهای باز", "بررسی صف اجرایی", KPI["blue"], "🔄"),
                ("overdue", "PM معوق", "اولویت‌بندی برنامه‌های سررسید گذشته", KPI["red"], "⏰"),
                ("em", "EM ثبت‌شده", "پایش روند خرابی‌های اضطراری", KPI["orange"], "🚨"),
                ("stock", "دستور کار با قطعه", "قطعات مصرفی ثبت‌شده در ۳۰ روز اخیر", KPI["purple"], "🔩"))):
            card = Card(accent=color)
            head = QLabel(f"{icon}  {title}")
            head.setObjectName("kpiTitle")
            value = QLabel("—")
            value.setStyleSheet(f"font-size: 17pt; font-weight: bold; color: {color};")
            sub = QLabel(note)
            sub.setObjectName("muted")
            card.layout_.addWidget(head)
            card.layout_.addWidget(value)
            card.layout_.addWidget(sub)
            self.focus[key] = value
            focus.addWidget(card, 0, i)
        self.col.addLayout(focus)

        # --- «تحلیل عملکرد و ریسک» (DashboardView._build_analysis_section) --
        self.col.addWidget(section_title("📊  تحلیل عملکرد و ریسک"))
        analysis = QHBoxLayout()
        analysis.setSpacing(14)
        self.mix_card = Card()
        self.mix_card.layout_.addWidget(section_title("توزیع فعالیت‌های نگهداری"))
        sub = QLabel("مقایسه تعداد فعالیت‌های PM، CM، EM و بازرسی")
        sub.setObjectName("muted")
        self.mix_card.layout_.addWidget(sub)
        self.mix_view = QChartView() if HAS_CHARTS else self._no_charts()
        self.mix_view.setRenderHint(QPainter.Antialiasing)
        self.mix_view.setMinimumHeight(300)
        self.mix_view.setLayoutDirection(Qt.LeftToRight)
        self.mix_view.setBackgroundBrush(Qt.transparent)
        self.mix_card.layout_.addWidget(self.mix_view)
        self.mix_text = QLabel("")
        self.mix_text.setObjectName("muted")
        self.mix_card.layout_.addWidget(self.mix_text)
        analysis.addWidget(self.mix_card, 3)
        self.risk_card = Card()
        self.risk_card.layout_.addWidget(section_title("⚠  تجهیزات پرریسک"))
        sub = QLabel("بر اساس امتیاز ریسک موجود در گزارش‌ها")
        sub.setObjectName("muted")
        self.risk_card.layout_.addWidget(sub)
        self.risk_list = QVBoxLayout()
        self.risk_list.setSpacing(4)
        self.risk_card.layout_.addLayout(self.risk_list)
        self.risk_card.layout_.addStretch(1)
        analysis.addWidget(self.risk_card, 2)
        self.col.addLayout(analysis)

        # --- «آخرین رویدادها» (DashboardView._build_events_section) ---------
        self.col.addWidget(section_title("🕒  آخرین رویدادها"))
        events = QGridLayout()
        events.setSpacing(14)
        self.event_lists = {}
        for i, (key, title) in enumerate((("wos", "📝  دستورکارهای اخیر"), ("pms", "📅  PMهای نزدیک"),
                                          ("stock", "🔩  قطعات پرمصرف (۳۰ روز)"), ("ins", "🔍  بازرسی‌های اخیر"))):
            card = Card()
            card.layout_.addWidget(section_title(title))
            lay = QVBoxLayout()
            lay.setSpacing(4)
            card.layout_.addLayout(lay)
            card.layout_.addStretch(1)
            self.event_lists[key] = lay
            events.addWidget(card, i // 2, i % 2)
        # PMs by machine running hours (hidden when the feature is not set up / not used)
        self.hours_card = Card()
        head = QHBoxLayout()
        head.addWidget(section_title("⏱️  PMهای ساعتی نزدیک (ساعت‌شمار دستگاه‌ها)"))
        head.addStretch(1)
        self.meter_note = QLabel("")
        self.meter_note.setObjectName("muted")
        head.addWidget(self.meter_note)
        go = QPushButton("🔢  ثبت ساعت‌شمار")
        go.setCursor(Qt.PointingHandCursor)
        go.clicked.connect(lambda: self.go.emit("meter_readings"))
        head.addWidget(go)
        self.hours_card.layout_.addLayout(head)
        self.event_lists["hours"] = QVBoxLayout()
        self.event_lists["hours"].setSpacing(4)
        self.hours_card.layout_.addLayout(self.event_lists["hours"])
        self.hours_card.hide()
        events.addWidget(self.hours_card, 2, 0, 1, 2)
        self.col.addLayout(events)

        # --- «عملیات سریع» (DashboardView._build_quick_actions) -------------
        self.col.addWidget(section_title("⚡  عملیات سریع"))
        quick = QGridLayout()
        quick.setSpacing(10)
        for i, (icon, text, key) in enumerate((
                ("➕", "دستورکار جدید", "work_orders"), ("📄", "حکم درخواست تعمیرات", "repair_request"),
                ("📅", "برنامه PM جدید", "pm_schedule"), ("⚙", "افزودن تجهیز", "equipment"),
                ("🔧", "مدیریت قطعات", "spare_parts"), ("🔍", "بازرسی جدید", "inspection"),
                ("⏱", "ثبت ساعات کارکرد", "machine_hours"), ("📈", "گزارشات", "reports"))):
            b = QPushButton(f"{icon}  {text}")
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(44)
            b.clicked.connect(lambda _=False, k=key: self.go.emit(k))
            quick.addWidget(b, i // 4, i % 4)
        self.col.addLayout(quick)
        self.col.addStretch(1)

    # ------------------------------------------------------------------
    def refresh(self):
        self.hero_sub.setText("در حال بروزرسانی…")
        run_async(data.dashboard, on_done=self._show, on_fail=self._failed)

    def _failed(self, message):
        self.hero_sub.setText(rtl.t(f"خطا در خواندن اطلاعات: {message}"))

    def apply_theme(self, dark):
        self.dark = dark
        if self._data:
            self._charts(self._data)
            self._lists(self._data)

    def _show(self, d):
        self._data = d
        k = d["kpi"]
        total = int(k.get("total_work_orders") or 0)
        done = int(k.get("completed_work_orders") or 0)
        # same definition as the current dashboard: every work order not yet
        # finished, approved or rejected (incl. «در انتظار تأیید» / «درخواست اتمام»)
        open_count = int(k.get("open_work_orders", max(0, total - done)) or 0)
        rate = done * 100.0 / total if total else 0.0
        self.kpis["pm"].set(float(k.get("pm_compliance_rate") or 0), "اجرای به‌موقع نگهداری پیشگیرانه",
                            suffix="٪", decimals=1)
        self.kpis["rate"].set(rate, "سهم دستور کارهای تکمیل‌شده", suffix="٪", decimals=1)
        self.kpis["done"].set(done, f"{fa(f'{rate:.1f}')}٪ از کل")
        self.kpis["total"].set(total, "مجموع ثبت‌شده")
        self.kpis["open"].set(open_count, "نیازمند پیگیری")
        self.kpis["overdue"].set(d["overdue_pm"], "سررسید گذشته")
        self.kpis["em"].set(int(k.get("emergency_work_orders") or 0), "فعالیت‌های فوری")
        recent = d.get("parts_recent") or {}
        self.kpis["eq"].set(int(k.get("total_equipment") or 0),
                            f"قطعات مصرفی ۳۰ روز: {fa(recent.get('lines', 0))} ثبت")
        parts = [f"{fa(open_count)} دستور کار باز"]
        if d["overdue_pm"]:
            parts.append(f"{fa(d['overdue_pm'])} PM معوق")
        if d["low_stock"]:                  # only parts with a minimum set by hand
            parts.append(f"{fa(d['low_stock'])} قطعه کم‌موجود")
        from utils.date_helpers import tehran_now, to_jalali_datetime_str
        self.hero_sub.setText("امروز: " + "، ".join(parts) + " داری.   ·   آخرین بروزرسانی: "
                              + fa(to_jalali_datetime_str(tehran_now())))
        backlog_open = int(k.get("open_work_orders", (d.get("backlog") or {}).get("total_backlog", 0)) or 0)
        self.focus["open"].setText(fa(f"{backlog_open:,}"))
        self.focus["overdue"].setText(fa(f"{d['overdue_pm']:,}"))
        self.focus["em"].setText(fa(f"{int(k.get('emergency_work_orders') or 0):,}"))
        self.focus["stock"].setText(fa(f"{int((d.get('parts_recent') or {}).get('work_orders', 0)):,}"))
        self._charts(d)
        self._lists(d)

    def _chart_base(self):
        chart = QChart()
        chart.setAnimationOptions(QChart.SeriesAnimations)
        chart.setAnimationDuration(900)
        chart.setBackgroundVisible(False)
        chart.setPlotAreaBackgroundVisible(False)
        chart.setMargins(QMargins(0, 0, 0, 0))
        chart.legend().setAlignment(Qt.AlignBottom)
        text = QColor("#E5EAF2" if self.dark else "#374151")
        chart.legend().setLabelColor(text)
        font = QFont(self.font())
        chart.legend().setFont(font)
        return chart, text

    @staticmethod
    def _no_charts():
        from PySide6.QtWidgets import QGraphicsView
        view = QGraphicsView()
        view.setStyleSheet("border: none;")
        return view

    def _charts(self, d):
        if not HAS_CHARTS:
            return
        chart, text = self._chart_base()
        # right-to-left: the oldest month on the right, this month on the left
        months = list(reversed(d["months"]))
        pm_values = list(reversed(d["pm"]))
        cm_values = list(reversed(d["cm"]))
        pm = QBarSet(rtl.t("PM و بازرسی"))
        pm.append([float(v) for v in pm_values])
        pm.setColor(QColor("#3B82F6"))
        pm.setBorderColor(QColor("#3B82F6"))
        cm = QBarSet(rtl.t("تعمیرات (CM/EM)"))
        cm.append([float(v) for v in cm_values])
        cm.setColor(QColor("#F97316"))
        cm.setBorderColor(QColor("#F97316"))
        series = QBarSeries()
        series.append(pm)
        series.append(cm)
        series.setBarWidth(0.7)

        def tip(on, index, bar_set):
            if on:
                from PySide6.QtGui import QCursor
                from PySide6.QtWidgets import QToolTip
                QToolTip.showText(QCursor.pos(), f"{months[index]} · {bar_set.label()}: {fa(int(bar_set.at(index)))}")
            else:
                from PySide6.QtWidgets import QToolTip
                QToolTip.hideText()
        series.hovered.connect(tip)
        chart.addSeries(series)
        axis_x = QBarCategoryAxis()
        axis_x.append(months)
        axis_x.setLabelsColor(text)
        small = QFont(self.font())
        small.setPointSizeF(8)
        axis_x.setLabelsFont(small)
        axis_x.setGridLineVisible(False)
        axis_y = QValueAxis()
        axis_y.setLabelFormat("%d")
        axis_y.setRange(0, max([1] + d["pm"] + d["cm"]) * 1.15)
        axis_y.setLabelsColor(text)
        axis_y.setGridLineColor(QColor("#26344D" if self.dark else "#EEF1F6"))
        chart.addAxis(axis_x, Qt.AlignBottom)
        chart.addAxis(axis_y, Qt.AlignRight)
        series.attachAxis(axis_x)
        series.attachAxis(axis_y)
        self.bar_view.setChart(chart)

        chart, text = self._chart_base()
        chart.legend().setAlignment(Qt.AlignRight)
        pie = QPieSeries()
        pie.setHoleSize(0.58)
        colors = {"APPROVED": "#22C55E", "COMPLETED": "#14B8A6", "IN_PROGRESS": "#3B82F6",
                  "PENDING": "#94A3B8", "PENDING_APPROVAL": "#F59E0B", "FINISH_REQUESTED": "#A855F7",
                  "REJECTED": "#EF4444"}
        total = sum(d["status_counts"].values()) or 1
        for key, count in sorted(d["status_counts"].items(), key=lambda kv: -kv[1]):
            slice_ = pie.append(f"{data.STATUS_FA.get(key, key)}  {fa(round(count * 100 / total))}٪", count)
            slice_.setColor(QColor(colors.get(key, "#64748B")))
            slice_.setBorderColor(QColor("#162033" if self.dark else "#FFFFFF"))
            slice_.setBorderWidth(2)
            slice_.hovered.connect(lambda on, s=slice_: (s.setExploded(on), s.setExplodeDistanceFactor(0.06)))
        chart.addSeries(pie)
        self.pie_view.setChart(chart)

    def _clear(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _row(self, layout, right, left, badge_text=None, badge_colors=None, on_click=None):
        row = QPushButton()
        row.setCursor(Qt.PointingHandCursor)
        row.setStyleSheet("QPushButton { text-align: right; border: none; border-radius: 10px;"
                          " padding: 0; background: transparent; }"
                          "QPushButton:hover { background: rgba(59,130,246,0.08); }")
        line = QHBoxLayout(row)
        line.setContentsMargins(10, 7, 10, 7)
        from qt_app.widgets import ElidedLabel
        title = ElidedLabel(right)          # long names end with «…» (whole text in the tooltip)
        title.setStyleSheet("font-weight: bold; background: transparent;")
        line.addWidget(title, 3)
        if badge_text:
            b = QLabel(badge_text)
            fg, bg = badge_colors
            b.setStyleSheet(f"color: {fg}; background: {bg}; border-radius: 9px; padding: 2px 10px;"
                            " font-weight: bold;")
            line.addWidget(b)
        sub = ElidedLabel(left)
        sub.setObjectName("muted")
        sub.setStyleSheet("background: transparent;")
        sub.setAlignment(Qt.AlignLeft | Qt.AlignAbsolute | Qt.AlignVCenter)
        line.addWidget(sub, 2)
        row.setMinimumHeight(38)
        if on_click:
            row.clicked.connect(on_click)
        layout.addWidget(row)

    def _hour_pms(self, d):
        """«PMهای ساعتی نزدیک»: hours left to the target of each hour-based PM."""
        from database.pm_meter import hours_text
        plans = d.get("hour_pms")
        lay = self.event_lists["hours"]
        self._clear(lay)
        if not plans:
            self.hours_card.setVisible(False)
            return
        self.hours_card.setVisible(True)
        stale = d.get("meter_stale") or 0
        self.meter_note.setText(rtl.t(f"⚠ {fa(stale)} دستگاه بیش از ۱۰ روز ثبت نشده") if stale else "")
        self.meter_note.setStyleSheet("color: #C0392B; font-weight: bold;" if stale else "")
        for p in plans:
            left = p["remaining"]
            if left <= 0:
                text, key = f"{fa(hours_text(-left))} ساعت گذشته", "REJECTED"
            elif p["reached"]:
                text, key = f"{fa(hours_text(left))} ساعت مانده · دستورکار", "PENDING_APPROVAL"
            else:
                text, key = f"{fa(hours_text(left))} ساعت مانده", "APPROVED"
            every = f"هر {fa(hours_text(p['interval']))} ساعت" + (f" یا {fa(p['max_days'])} روز" if p.get("max_days") else "")
            self._row(lay, p["title"], f"{p['equipment']}  ·  {every}" + ("  ·  ⚠ ثبت قدیمی" if p.get("stale") else ""),
                      text, badge(key, self.dark), on_click=lambda _=False: self.go.emit("meter_readings"))

    def _lists(self, d):
        """The four «آخرین رویدادها» cards, risky equipment and the activity mix."""
        from utils.date_helpers import to_jalali_date_str
        empty = "موردی برای نمایش وجود ندارد"

        def none_row(lay):
            lab = QLabel(empty)
            lab.setObjectName("muted")
            lay.addWidget(lab)

        lay = self.event_lists["wos"]
        self._clear(lay)
        for r in d.get("recent_wos") or []:
            eq = r.get("equipment") or "تجهیز نامشخص"
            title = r.get("title") or "بدون عنوان"
            status = r.get("status") or ""
            self._row(lay, title, f"WO#{fa(r.get('id', '—'))}  ·  {eq}",
                      data.STATUS_FA.get(status, status), badge(status, self.dark),
                      on_click=lambda _=False, i=r.get("id"): i and self.open_work_order.emit(i))
        if not d.get("recent_wos"):
            none_row(lay)

        lay = self.event_lists["pms"]
        self._clear(lay)
        for r in d.get("upcoming_pms") or []:
            title = r.get("title") or r.get("equipment_name") or "برنامه PM"
            due = r.get("next_due_dt")
            eq_text = r.get("equipment_name") or ""
            if eq_text and r.get("equipment_code"):
                eq_text = f"{eq_text} ({r['equipment_code']})"
            self._row(lay, title, f"سررسید: {fa(to_jalali_date_str(due)) if due else '—'}",
                      eq_text or None, badge("PENDING_APPROVAL", self.dark))
        if not d.get("upcoming_pms"):
            none_row(lay)

        lay = self.event_lists["stock"]
        self._clear(lay)
        from database.wo_parts import qty_text
        top = (d.get("parts_recent") or {}).get("top") or []
        for r in top:
            name = f"{r['name']} ({r['part_number']})" if r.get("part_number") else r["name"]
            self._row(lay, name, f"{fa(qty_text(r['quantity']))} {r['unit']}",
                      f"{fa(r['work_orders'])} دستورکار", badge("IN_PROGRESS", self.dark))
        if not top:
            none_row(lay)

        self._hour_pms(d)

        lay = self.event_lists["ins"]
        self._clear(lay)
        for r in d.get("recent_ins") or []:
            result, status = r.get("result"), r.get("status") or ""
            if result == "pass":
                text, key = "قبول", "APPROVED"
            elif result == "fail":
                text, key = "رد", "REJECTED"
            elif result == "partial":
                text, key = "جزئی", "PENDING_APPROVAL"
            elif status == "completed":
                text, key = "بدون نتیجه", "PENDING"
            elif status == "cancelled":
                text, key = "لغو شده", "PENDING"
            else:
                text, key = "در حال انجام", "PENDING"
            self._row(lay, r.get("template") or "بازرسی", r.get("equipment") or "تجهیز نامشخص", text,
                      badge(key, self.dark))
        if not d.get("recent_ins"):
            none_row(lay)

        self._clear(self.risk_list)
        for eq in (d.get("risk") or [])[:6]:
            score = float(eq.get("risk_score", 0) or 0) if isinstance(eq, dict) else 0.0
            level = str(eq.get("risk_level", "") or "").upper() if isinstance(eq, dict) else ""
            if score >= 70 or level == "HIGH":
                text, state, key = "بالا", "نیازمند بررسی", "REJECTED"
            elif score >= 40 or level == "MEDIUM":
                text, state, key = "متوسط", "پایش", "PENDING_APPROVAL"
            else:
                text, state, key = "پایین", "پایش", "APPROVED"
            name = eq.get("equipment_name") if isinstance(eq, dict) else None
            if name and isinstance(eq, dict) and eq.get("equipment_code"):
                name = f"{name} ({eq['equipment_code']})"
            self._row(self.risk_list, name or "—", f"امتیاز {fa(f'{score:.0f}')}  ·  {state}", text,
                      badge(key, self.dark))
        if not d.get("risk"):
            lab = QLabel("مورد پرریسکی برای نمایش وجود ندارد.")
            lab.setObjectName("muted")
            self.risk_list.addWidget(lab)

        pm_cm = d.get("pm_cm") or {}
        values = [int(pm_cm.get("preventive_count", 0) or 0), int(pm_cm.get("corrective_count", 0) or 0),
                  int(pm_cm.get("emergency_count", 0) or 0), int(pm_cm.get("inspection_count", 0) or 0)]
        labels = ["PM", "CM", "EM", "بازرسی"]
        self.mix_text.setText("   ·   ".join(f"{l}: {fa(f'{v:,}')}" for l, v in zip(labels, values)))
        if HAS_CHARTS:
            chart, text = self._chart_base()
            chart.legend().setVisible(False)
            series = QStackedBarSeries()
            colours = ["#0D9488", "#1D4ED8", "#D97706", "#7C3AED"]
            # one set per bar so every bar has its own colour (as in the current dashboard)
            for i, (label, value) in enumerate(zip(labels, values)):
                bar = QBarSet(rtl.t(label))
                bar.append([float(value) if j == i else 0.0 for j in range(len(labels))])
                bar.setColor(QColor(colours[i]))
                bar.setBorderColor(QColor(colours[i]))
                series.append(bar)
            series.setBarWidth(0.58)
            chart.addSeries(series)
            axis_x = QBarCategoryAxis()
            axis_x.append([rtl.t(x) for x in labels])
            axis_x.setLabelsColor(text)
            axis_y = QValueAxis()
            axis_y.setLabelFormat("%d")
            axis_y.setRange(0, max([1] + values) * 1.2)
            axis_y.setLabelsColor(text)
            chart.addAxis(axis_x, Qt.AlignBottom)
            chart.addAxis(axis_y, Qt.AlignLeft)
            series.attachAxis(axis_x)
            series.attachAxis(axis_y)
            self.mix_view.setChart(chart)
