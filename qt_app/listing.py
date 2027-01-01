"""
One list page for every section: filters on top, a fast paged table, details
on double-click.  A section only describes its columns, filters and data
(qt_app/sections.py); everything else - RTL, paging, sorting, the «همه»
choice, the date presets, «پاک کردن فیلترها» - is here, so all pages behave
the same.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Callable, Optional

import jdatetime
from PySide6.QtCore import QAbstractTableModel, QModelIndex, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QFrame,
                               QFileDialog, QFormLayout, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMenu, QPushButton, QStyle,
                               QStyleOptionViewItem, QTableView, QTextEdit, QToolButton,
                               QVBoxLayout, QWidget)

from qt_app import rtl
from qt_app.theme import tone_colors
from qt_app.widgets import Card, Page, PageHeader, run_async

PAGE_SIZE = 200
ALL = "همه"


# ---------------------------------------------------------------------------
# what a section describes
# ---------------------------------------------------------------------------

@dataclass
class Col:
    key: str
    label: str
    width: int = 110
    align: str = "center"            # "center" | "right"
    stretch: bool = False
    badge: bool = False              # coloured pill; the row gives row["_tone"][key]
    sort: bool = True


@dataclass
class Search:
    placeholder: str
    key: str = "text"


@dataclass
class Choice:
    key: str
    label: str
    items: list = field(default_factory=list)          # [(text, value)]
    loader: Optional[Callable] = None                   # () -> [(text, value)], read once
    default: object = None


@dataclass
class Dates:
    key: str
    label: str
    default: str = "all"


@dataclass
class Check:
    key: str
    label: str


@dataclass
class Action:
    """
    A button on the page (and in the right-click menu).
    need: "none" (always on) | "one" (one row selected) | "many" (one or more)
    allowed: permission, asked when the page is built
    when: (row) -> bool, whether it applies to the selected row(s)
    handler: (page, rows) -> None ; the page reloads itself after it
    """
    key: str
    text: str
    handler: Callable
    need: str = "one"
    allowed: Callable = lambda: True
    when: Optional[Callable] = None
    primary: bool = False
    danger: bool = False
    shortcut: str = ""
    toolbar: bool = True
    tip: str = ""


@dataclass
class Section:
    key: str
    title: str
    subtitle: str
    icon: str
    columns: list
    filters: list
    count: Callable            # (filters) -> int
    page: Callable             # (filters, offset, limit) -> [row dict]; filters["_sort"] = (key, desc)
    detail: Optional[Callable] = None     # (row) -> (title, {label: value}) ; "شرح…" keys = long text
    default_sort: tuple = ("", True)
    note: str = ""             # one line under the filters
    actions: list = field(default_factory=list)          # [Action]
    order: list = field(default_factory=list)            # column keys shown first (most important first)
    exports: dict = field(default_factory=dict)          # {"excel"|"pdf": (rows, path) -> str}
    export_name: str = ""
    open_action: str = ""      # double-click runs this action (else: details)
    on_refresh: Optional[Callable] = None   # background job when the page is shown / F5; truthy -> reload
    stats: Optional[Callable] = None        # (filters) -> [(label, value, colour, icon)] cards above the list


# ---------------------------------------------------------------------------
# Jalali date range
# ---------------------------------------------------------------------------

def parse_jalali(text) -> Optional[dt.date]:
    """1404/8/25, 1404-08-25, ۱۴۰۴/۰۸/۲۵  ->  date;  "" -> None;  bad -> ValueError."""
    text = rtl.latin_digits(text).strip().replace("-", "/").replace(".", "/")
    if not text:
        return None
    parts = [p for p in text.split("/") if p]
    if len(parts) != 3:
        raise ValueError(text)
    y, m, d = (int(p) for p in parts)
    if y < 100:
        y += 1400
    return jdatetime.date(y, m, d).togregorian()


def jalali_text(day) -> str:
    return jdatetime.date.fromgregorian(date=day).strftime("%Y/%m/%d") if day else ""


PRESETS = [
    ("all", "همه تاریخ‌ها"), ("today", "امروز"), ("7", "۷ روز اخیر"), ("30", "۳۰ روز اخیر"),
    ("month", "این ماه"), ("prev_month", "ماه قبل"), ("90", "۳ ماه اخیر"), ("year", "امسال"),
    ("custom", "بازه دلخواه…"),
]


def preset_range(key):
    """(first day, last day) as dates, or None for «همه»."""
    from utils.date_helpers import jalali_month_start, jalali_year_start, tehran_today
    today = tehran_today()
    if key == "today":
        return today, today
    if key in ("7", "30", "90"):
        return today - dt.timedelta(days=int(key) - 1), today
    if key == "month":
        return jalali_month_start(today), today
    if key == "prev_month":
        end = jalali_month_start(today) - dt.timedelta(days=1)
        return jalali_month_start(end), end
    if key == "year":
        return jalali_year_start(today), today
    return None


class DateRange(QWidget):
    """Preset list; «بازه دلخواه…» shows «از» / «تا» boxes (Jalali)."""

    changed = Signal()

    def __init__(self, default="all", parent=None):
        super().__init__(parent)
        self.default = default
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.preset = QComboBox()
        for key, text in PRESETS:
            self.preset.addItem(text, key)
        col.addWidget(self.preset)
        self.custom = QWidget()
        row = QHBoxLayout(self.custom)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.start = QLineEdit()
        self.end = QLineEdit()
        for box, hint in ((self.start, "از  ۱۴۰۴/۰۱/۰۱"), (self.end, "تا  ۱۴۰۴/۱۲/۲۹")):
            box.setPlaceholderText(hint)
            box.setToolTip("تاریخ شمسی، مثل 1404/08/25 (با اعداد فارسی یا انگلیسی)")
            box.editingFinished.connect(self._typed)
            row.addWidget(box)
        col.addWidget(self.custom)
        self.custom.hide()
        self.preset.currentIndexChanged.connect(self._preset_changed)
        self.reset()

    def reset(self):
        self.preset.blockSignals(True)
        self.preset.setCurrentIndex(max(0, self.preset.findData(self.default)))
        self.preset.blockSignals(False)
        self.start.clear()
        self.end.clear()
        self.custom.setVisible(self.default == "custom")

    def _preset_changed(self, _i):
        key = self.preset.currentData()
        self.custom.setVisible(key == "custom")
        if key == "custom":
            if not self.start.text() and not self.end.text():
                from utils.date_helpers import tehran_today
                today = tehran_today()
                self.start.setText(jalali_text(today - dt.timedelta(days=29)))
                self.end.setText(jalali_text(today))
            self.start.setFocus()
        self.changed.emit()

    def _typed(self):
        self.changed.emit()

    def _read(self, box):
        try:
            value = parse_jalali(box.text())
            box.setStyleSheet("")
            box.setToolTip("تاریخ شمسی، مثل 1404/08/25 (با اعداد فارسی یا انگلیسی)")
            return value, True
        except (ValueError, TypeError):
            box.setStyleSheet("border: 1px solid #DC2626;")
            box.setToolTip("تاریخ درست نیست؛ مثل 1404/08/25 بنویسید.")
            return None, False

    def value(self):
        """(start datetime, end datetime exclusive) or None."""
        key = self.preset.currentData()
        if key == "custom":
            first, ok1 = self._read(self.start)
            last, ok2 = self._read(self.end)
            if not (ok1 and ok2) or (first is None and last is None):
                return None
            if first and last and first > last:
                first, last = last, first
        else:
            span = preset_range(key)
            if span is None:
                return None
            first, last = span
        start = dt.datetime.combine(first, dt.time()) if first else None
        end = dt.datetime.combine(last + dt.timedelta(days=1), dt.time()) if last else None
        return start, end

    def is_default(self):
        return self.preset.currentData() == self.default and self.default != "custom"

    def text(self):
        key = self.preset.currentData()
        if key != "custom":
            return self.preset.currentText()
        return f"{self.start.text() or '…'} تا {self.end.text() or '…'}"


# ---------------------------------------------------------------------------
# filter bar
# ---------------------------------------------------------------------------

class FilterBar(Card):
    changed = Signal()

    PER_ROW = 5

    def __init__(self, specs, parent=None):
        super().__init__(parent)
        self.specs = specs
        self.widgets = {}
        self._loaded = False
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(300)
        self._debounce.timeout.connect(self.changed.emit)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.search = None
        for spec in specs:
            if isinstance(spec, Search):
                self.search = QLineEdit()
                self.search.setPlaceholderText("🔍  " + spec.placeholder)
                self.search.setClearButtonEnabled(True)
                self.search.setMinimumHeight(38)
                self.search.textChanged.connect(lambda _t: self._debounce.start())
                self.search.returnPressed.connect(self._now)
                self.widgets[spec.key] = self.search
                top.addWidget(self.search, 1)
        self.clear_button = QPushButton("✖  پاک کردن فیلترها")
        self.clear_button.setMinimumHeight(38)
        self.clear_button.setCursor(Qt.PointingHandCursor)
        self.clear_button.clicked.connect(self.reset)
        top.addWidget(self.clear_button)
        # small screens: the filter boxes can be folded away (kept for all pages)
        self.fold_button = QPushButton()
        self.fold_button.setMinimumHeight(38)
        self.fold_button.setCursor(Qt.PointingHandCursor)
        self.fold_button.setToolTip("نمایش / پنهان کردن فیلترها (جای بیشتر برای جدول در صفحه‌نمایش کوچک)")
        self.fold_button.clicked.connect(self.toggle_fold)
        top.addWidget(self.fold_button)
        self.layout_.addLayout(top)
        self.grid = None

        from qt_app.widgets import WrapGrid, compact_combo
        # as many filters in a row as fit; more rows when the window is narrow
        grid = WrapGrid(cell=170, most=self.PER_ROW)
        cell = 0
        for spec in specs:
            if isinstance(spec, Search):
                continue
            holder = QWidget()
            box = QVBoxLayout(holder)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(3)
            if isinstance(spec, Check):
                widget = QCheckBox(spec.label)
                widget.toggled.connect(lambda _v: self.changed.emit())
                box.addStretch(1)
                box.addWidget(widget)
            else:
                label = QLabel(spec.label)
                label.setObjectName("filterLabel")
                box.addWidget(label)
                if isinstance(spec, Choice):
                    widget = QComboBox()
                    compact_combo(widget, 10)
                    widget.setMinimumWidth(150)
                    widget.addItem(ALL, None)
                    for text, value in spec.items:
                        widget.addItem(text, value)
                    if spec.default is not None:
                        widget.setCurrentIndex(max(0, widget.findData(spec.default)))
                    widget.currentIndexChanged.connect(lambda _i: self.changed.emit())
                else:                               # Dates
                    widget = DateRange(spec.default)
                    widget.setMinimumWidth(170)
                    widget.changed.connect(self.changed.emit)
                box.addWidget(widget)
            self.widgets[spec.key] = widget
            grid.add(holder)
            cell += 1
        if cell:
            self.layout_.addWidget(grid)
            self.grid = grid
        self.fold_button.setVisible(self.grid is not None)
        self._apply_fold()

    # --- fold the filter boxes ----------------------------------------------
    @staticmethod
    def _folded_setting():
        try:
            from PySide6.QtCore import QSettings
            return str(QSettings("GelaDairy", "PMSystemQt").value("filters_folded", "false")).lower() == "true"
        except Exception:
            return False

    def toggle_fold(self):
        folded = not self._folded_setting()
        try:
            from PySide6.QtCore import QSettings
            QSettings("GelaDairy", "PMSystemQt").setValue("filters_folded", "true" if folded else "false")
        except Exception:
            pass
        self._apply_fold(folded)

    def _apply_fold(self, folded=None):
        if self.grid is None:
            return
        folded = self._folded_setting() if folded is None else folded
        self.grid.setVisible(not folded)
        self.update_fold_text()

    def update_fold_text(self):
        if self.grid is None:
            return
        if not self.grid.isHidden():
            self.fold_button.setText("▴  فیلترها")
        else:
            n = self.active_count()
            self.fold_button.setText(f"▾  فیلترها ({n})" if n else "▾  فیلترها")

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_fold()           # the same choice on every page

    def _now(self):
        self._debounce.stop()
        self.changed.emit()

    def load_choices(self):
        """Fill the lists that come from the database (once, in the background)."""
        if self._loaded:
            return
        self._loaded = True
        for spec in self.specs:
            if isinstance(spec, Choice) and spec.loader:
                run_async(spec.loader, on_done=lambda items, s=spec: self._fill(s, items))

    def _fill(self, spec, items):
        combo = self.widgets[spec.key]
        current = combo.currentData()
        combo.blockSignals(True)
        for text, value in items or []:
            combo.addItem(str(text), value)
        if current is not None:
            combo.setCurrentIndex(max(0, combo.findData(current)))
        combo.blockSignals(False)

    def values(self):
        result = {}
        for spec in self.specs:
            widget = self.widgets[spec.key]
            if isinstance(spec, Search):
                result[spec.key] = widget.text().strip()
            elif isinstance(spec, Choice):
                result[spec.key] = widget.currentData()
            elif isinstance(spec, Dates):
                result[spec.key] = widget.value()
            elif isinstance(spec, Check):
                result[spec.key] = widget.isChecked()
        return result

    def active_count(self):
        n = 0
        for spec in self.specs:
            widget = self.widgets[spec.key]
            if isinstance(spec, Search) and widget.text().strip():
                n += 1
            elif isinstance(spec, Choice) and widget.currentData() != spec.default:
                n += 1
            elif isinstance(spec, Dates) and not widget.is_default():
                n += 1
            elif isinstance(spec, Check) and widget.isChecked():
                n += 1
        return n

    def reset(self):
        for spec in self.specs:
            widget = self.widgets[spec.key]
            widget.blockSignals(True)
            if isinstance(spec, Search):
                widget.clear()
            elif isinstance(spec, Choice):
                widget.setCurrentIndex(max(0, widget.findData(spec.default)))
            elif isinstance(spec, Dates):
                widget.reset()
            elif isinstance(spec, Check):
                widget.setChecked(False)
            widget.blockSignals(False)
        self.changed.emit()

    def set_value(self, key, value):
        widget = self.widgets.get(key)
        if isinstance(widget, QComboBox):
            widget.setCurrentIndex(max(0, widget.findData(value)))
        elif isinstance(widget, QLineEdit):
            widget.setText(str(value))


# ---------------------------------------------------------------------------
# table
# ---------------------------------------------------------------------------

class ListModel(QAbstractTableModel):
    loaded = Signal(int)
    failed = Signal(str)

    def __init__(self, section):
        super().__init__()
        self.section = section
        self.columns = section.columns
        self.rows = []
        self.total = 0
        self.filters = {}
        self._token = 0

    def load(self, filters):
        self.filters = dict(filters)
        self._token += 1
        token = self._token
        section = self.section

        def work(f=self.filters):
            return section.count(f), section.page(f, 0, PAGE_SIZE)

        run_async(work, on_done=lambda result: self._loaded(token, result),
                  on_fail=lambda message: token == self._token and self.failed.emit(message))

    def _loaded(self, token, result):
        if token != self._token:          # an older search finished late
            return
        total, rows = result
        self.beginResetModel()
        self.total, self.rows = total, rows
        self.endResetModel()
        self.loaded.emit(total)

    def canFetchMore(self, parent=QModelIndex()):
        return not parent.isValid() and len(self.rows) < self.total

    def fetchMore(self, parent=QModelIndex()):
        more = self.section.page(self.filters, len(self.rows), PAGE_SIZE)
        if not more:
            self.total = len(self.rows)
            return
        self.beginInsertRows(QModelIndex(), len(self.rows), len(self.rows) + len(more) - 1)
        self.rows.extend(more)
        self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.columns)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return self.columns[section].label
        return None

    def data(self, index, role=Qt.DisplayRole):
        row = self.rows[index.row()]
        col = self.columns[index.column()]
        value = row.get(col.key, "")
        if role == Qt.DisplayRole:
            return "—" if value is None or value == "" else str(value)
        if role == Qt.UserRole:
            return (row.get("_tone") or {}).get(col.key)
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignVCenter | (Qt.AlignRight if col.align == "right" else Qt.AlignHCenter))
        if role == Qt.ToolTipRole and col.align == "right" and value:
            return str(value)
        if role == Qt.ForegroundRole:
            tone = (row.get("_tone") or {}).get("_row")
            if tone == "muted":
                return QColor("#94A3B8")
        return None


class BadgeDelegate(rtl.CellDelegate):
    """Coloured pill (status, remaining days, …)."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        opt.text = ""
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.CE_ItemViewItem, opt, painter, opt.widget)
        tone = index.data(Qt.UserRole)
        if not text or text == "—" or not tone:
            painter.save()
            painter.drawText(option.rect, Qt.AlignCenter, text)
            painter.restore()
            return
        fg, bg = tone_colors(tone, self.page.dark)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        metrics = option.fontMetrics
        width = min(metrics.horizontalAdvance(text) + 22, option.rect.width() - 6)
        height = metrics.height() + 8
        rect = QRect(option.rect.center().x() - width // 2, option.rect.center().y() - height // 2,
                     width, height)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(rect, height / 2, height / 2)
        font = option.font
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QPen(QColor(fg)))
        painter.drawText(rect, Qt.AlignCenter, text)
        painter.restore()


# ---------------------------------------------------------------------------
# the page
# ---------------------------------------------------------------------------

class StatsStrip(QWidget):
    """The summary cards above a list. They share the width and wrap to more
    rows when the window is narrow (one long row made the window wider than
    the screen, so the tables went off the screen)."""
    CARD = 150          # narrowest card before the cards wrap

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QSizePolicy
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(10)
        self.cards = []
        self._per_row = 0
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def set_cards(self, cards):
        for w in self.cards:
            w.hide()
            w.deleteLater()
        self.cards = []
        for label, value, colour, icon in cards:
            card = QFrame()
            card.setObjectName("card")
            card.setStyleSheet(f"#card {{ border-top: 3px solid {colour}; }}")
            v = QVBoxLayout(card)
            v.setContentsMargins(12, 6, 12, 6)
            v.setSpacing(1)
            t = QLabel(f"{icon}  {label}".strip())
            t.setObjectName("muted")
            t.setWordWrap(True)
            text = str(value)
            main, _sep, extra = text.partition("  (")
            n = QLabel(rtl.t(main))
            n.setStyleSheet(f"font-size: 15pt; font-weight: bold; color: {colour};")
            v.addWidget(t)
            v.addWidget(n)
            if extra:
                sub = QLabel(rtl.t(extra.rstrip(")")))
                sub.setObjectName("muted")
                sub.setStyleSheet("font-size: 8pt;")
                sub.setWordWrap(True)
                v.addWidget(sub)
            v.addStretch(1)
            card.setMinimumWidth(0)
            self.cards.append(card)
        self._per_row = 0
        self._place()

    def _place(self):
        n = len(self.cards)
        if not n:
            return
        per_row = max(1, min(n, (self.width() + 10) // (self.CARD + 10)))
        if per_row == self._per_row:
            return
        self._per_row = per_row
        for w in self.cards:
            self.grid.removeWidget(w)
        for c in range(self.grid.columnCount()):
            self.grid.setColumnStretch(c, 0)
        for i, w in enumerate(self.cards):
            self.grid.addWidget(w, i // per_row, i % per_row)
            w.show()
        for c in range(per_row):
            self.grid.setColumnStretch(c, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(min(hint.width(), self.CARD))
        return hint


class ListPage(Page):
    def __init__(self, section: Section, parent=None):
        super().__init__(parent)
        self.section = section
        self.title = section.title
        self.dark = False
        self.sort = section.default_sort
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.header = PageHeader(section.title, section.subtitle, section.icon)
        col.addWidget(self.header)

        body = QVBoxLayout()
        body.setContentsMargins(20, 14, 20, 14)
        body.setSpacing(10)
        col.addLayout(body)

        from qt_app.widgets import FlowLayout
        self.stats_box = None
        if section.stats:
            self.stats_box = StatsStrip()
            self.stats_lay = self.stats_box.grid
            body.addWidget(self.stats_box)
        self.toolbar_box = QWidget()
        self.toolbar = FlowLayout(self.toolbar_box, spacing=8)
        body.addWidget(self.toolbar_box)

        self.filters = FilterBar(section.filters)
        self.filters.changed.connect(self.reload)
        body.addWidget(self.filters)

        info = QHBoxLayout()
        self.count = QLabel("در حال بارگذاری…")
        self.count.setObjectName("countLabel")
        info.addWidget(self.count)
        if section.note:
            note = QLabel(section.note)
            note.setObjectName("muted")
            info.addSpacing(16)
            info.addWidget(note)
        info.addStretch(1)
        hint = QLabel("برای دیدن جزئیات روی ردیف دوبار کلیک کنید یا Enter بزنید")
        hint.setObjectName("muted")
        info.addWidget(hint)
        body.addLayout(info)

        self.model = ListModel(section)
        self.model.loaded.connect(self._loaded)
        self.model.failed.connect(self._failed)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideLeft)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        head = self.table.horizontalHeader()
        head.setHighlightSections(False)
        head.setDefaultAlignment(Qt.AlignCenter)
        head.setSectionsClickable(True)
        head.setSortIndicatorShown(True)
        head.sectionClicked.connect(self._sort_clicked)
        badge = BadgeDelegate(self)
        self._stretch_col = next((i for i, c in enumerate(section.columns) if c.stretch), None)
        for i, c in enumerate(section.columns):
            if c.badge:
                self.table.setItemDelegateForColumn(i, badge)
        self._show_sort_indicator()
        # columns that fit the window and that the user can resize / move / hide (qt_app/columns.py)
        from qt_app import columns
        keys = [c.key for c in section.columns]
        columns.fit(self.table, stretch=self._stretch_col,
                    widths={i: c.width for i, c in enumerate(section.columns)},
                    key=f"list/{section.key}",
                    order=[keys.index(k) for k in section.order if k in keys])
        self.table.doubleClicked.connect(self._open_index)
        self.table.activated.connect(self._open_index)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._context_menu)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_actions())
        self.model.modelReset.connect(self._update_actions)
        body.addWidget(self.table, 1)
        self._build_actions()

        self.empty = QLabel("موردی با این فیلترها پیدا نشد.")
        self.empty.setObjectName("muted")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("font-size: 11pt; padding: 30px;")
        self.empty.hide()
        body.addWidget(self.empty)

    # --- loading ---------------------------------------------------------
    def refresh(self):
        self.filters.load_choices()
        self.reload()
        if self.section.on_refresh:
            run_async(self.section.on_refresh, on_done=lambda changed: changed and self.reload())

    def reload(self):
        self.count.setText("در حال بارگذاری…")
        values = self.filters.values()
        if self.section.stats:
            run_async(self.section.stats, dict(values), on_done=self._show_stats)
        values["_sort"] = self.sort
        self.model.load(values)
        n = self.filters.active_count()
        self.filters.clear_button.setText(f"✖  پاک کردن فیلترها ({n})" if n else "✖  پاک کردن فیلترها")
        self.filters.clear_button.setEnabled(bool(n))
        self.filters.update_fold_text()

    def _show_stats(self, cards):
        """The summary cards of the current program's page (stats bar)."""
        self.stats_box.set_cards(cards or [])

    def _loaded(self, total):
        self.count.setText(f"{total:,} مورد")
        self.empty.setVisible(total == 0)
        self.table.setVisible(total > 0)
        self.table.scrollToTop()

    def _failed(self, message):
        self.count.setText("خطا در خواندن اطلاعات")
        self.empty.setText(f"خطا در خواندن اطلاعات:\n{message}")
        self.empty.show()

    # --- sorting ---------------------------------------------------------
    def _sort_clicked(self, index):
        col = self.section.columns[index]
        if not col.sort:
            self._show_sort_indicator()
            return
        key, desc = self.sort
        self.sort = (col.key, not desc if key == col.key else False)
        self._show_sort_indicator()
        self.reload()

    def _show_sort_indicator(self):
        head = self.table.horizontalHeader()
        key, desc = self.sort
        for i, c in enumerate(self.section.columns):
            if c.key == key:
                # Qt draws ▲ for Descending; show ▼ for «newest / largest first»
                head.setSortIndicator(i, Qt.AscendingOrder if desc else Qt.DescendingOrder)
                return
        head.setSortIndicator(-1, Qt.AscendingOrder)

    # --- details ---------------------------------------------------------
    def _open_index(self, index):
        if not (0 <= index.row() < len(self.model.rows)):
            return
        row = self.model.rows[index.row()]
        action = self._actions.get(self.section.open_action)
        if action and (action.when is None or action.when(row)):
            self.run_action(action, [row])
        else:
            self.open_row(row)

    def open_row(self, row):
        if not self.section.detail:
            return
        run_async(self.section.detail, row, on_done=self._show_detail)

    def _show_detail(self, result):
        if result:
            title, fields = result
            DetailDialog(self, title, fields).exec()

    # --- actions ---------------------------------------------------------
    def _build_actions(self):
        self._actions = {}
        self._buttons = {}
        bar = self.toolbar
        for action in self.section.actions:
            try:
                if not action.allowed():
                    continue
            except Exception:
                continue
            self._actions[action.key] = action
            if not action.toolbar:
                continue
            b = QPushButton(action.text)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(36)
            if action.primary:
                b.setObjectName("primary")
            elif action.danger:
                b.setObjectName("dangerSoft")
            tip = action.tip or ""
            if action.shortcut:
                tip = (tip + "  " if tip else "") + f"({action.shortcut})"
                QShortcut(QKeySequence(action.shortcut), self,
                          activated=lambda a=action: self._shortcut(a))
            if tip:
                b.setToolTip(tip)
            b.clicked.connect(lambda _=False, a=action: self.run_action(a))
            bar.addWidget(b)
            self._buttons[action.key] = b
        if self.section.exports:
            out = QToolButton()
            out.setText("📤  خروجی")
            out.setObjectName("exportButton")
            out.setPopupMode(QToolButton.InstantPopup)
            out.setCursor(Qt.PointingHandCursor)
            out.setMinimumHeight(36)
            menu = QMenu(out)
            if "excel" in self.section.exports:
                menu.addAction("📊  Excel", lambda: self.export("excel"))
            if "pdf" in self.section.exports:
                menu.addAction("📄  PDF", lambda: self.export("pdf"))
            out.setMenu(menu)
            out.setToolTip("اگر ردیفی انتخاب شده باشد، می‌پرسد خروجی از انتخاب‌شده‌ها باشد یا از همه ردیف‌های فیلترشده.\n"
                           "برای انتخاب چند ردیف: Ctrl + کلیک، یا Shift + کلیک برای یک بازه.")
            bar.addWidget(out)
        self.toolbar_box.setVisible(bool(self.toolbar.count()))
        self._update_actions()

    def selected_rows(self):
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.rows[r] for r in rows if 0 <= r < len(self.model.rows)]

    def _applies(self, action, rows):
        if action.need == "none":
            return True
        if not rows or (action.need == "one" and len(rows) != 1):
            return False
        if action.when is None:
            return True
        try:
            return all(action.when(r) for r in rows)
        except Exception:
            return False

    def _update_actions(self):
        rows = self.selected_rows() if hasattr(self, "table") else []
        for key, b in getattr(self, "_buttons", {}).items():
            b.setEnabled(self._applies(self._actions[key], rows))

    def _shortcut(self, action):
        if self.isVisible():
            self.run_action(action)

    def run_action(self, action, rows=None):
        rows = self.selected_rows() if rows is None else rows
        if not self._applies(action, rows):
            if action.need != "none" and not rows:
                from qt_app.forms import warn
                warn(self, "ابتدا یک ردیف از جدول را انتخاب کنید.")
            return
        try:
            changed = action.handler(self, rows)
        except Exception as exc:              # noqa: BLE001 - shown and logged
            try:
                from utils.error_log import log_error
                log_error(f"qt action {self.section.key}.{action.key}", exc)
            except Exception:
                pass
            from qt_app.forms import error
            error(self, f"خطا:\n{exc}")
            changed = True
        if changed is not False:
            self.reload()

    def _context_menu(self, pos):
        index = self.table.indexAt(pos)
        if index.isValid() and not self.table.selectionModel().isRowSelected(index.row(), QModelIndex()):
            self.table.setCurrentIndex(index)
        rows = self.selected_rows()
        menu = QMenu(self)
        if len(rows) == 1 and self.section.detail:
            menu.addAction("🔎  جزئیات", lambda: self.open_row(rows[0]))
        for action in self._actions.values():
            if action.need == "none":
                continue
            item = menu.addAction(action.text, lambda a=action: self.run_action(a))
            item.setEnabled(self._applies(action, rows))
        if menu.actions():
            menu.exec(self.table.viewport().mapToGlobal(pos))

    # --- export ----------------------------------------------------------
    def export(self, kind):
        """Excel / PDF of the selected rows or of all the filtered rows (the
        user chooses when rows are selected), with a wait window and «انصراف»."""
        from qt_app.forms import QMessageBox, _box, error, warn
        from qt_app.progress import run_task, save_file
        rows = self.selected_rows()
        whole = True
        if rows:
            total = self.model.total
            choice = _box(self, QMessageBox.Question, "خروجی از کدام ردیف‌ها؟",
                          f"{len(rows):,} ردیف از جدول انتخاب شده است.\nخروجی از کدام ردیف‌ها ساخته شود؟",
                          [(f"فقط انتخاب‌شده‌ها ({len(rows):,})", QMessageBox.AcceptRole),
                           (f"همه ردیف‌های فیلترشده ({total:,})", QMessageBox.ActionRole),
                           ("انصراف", QMessageBox.RejectRole)])
            if choice == 2:
                return
            whole = choice == 1
        if whole:
            values = dict(self.model.filters) if self.model.filters else self.filters.values()
            values["_sort"] = self.sort
            section = self.section

            def read_all(v=values):
                return section.page(v, 0, max(section.count(v), 1))

            status, value = run_task(self, "آماده‌سازی خروجی", read_all,
                                     message="ردیف‌های فیلترشده در حال خواندن هستند…")
            if status == "cancelled":
                return
            if status == "failed":
                error(self, f"خطا در خواندن اطلاعات:\n{value}")
                return
            rows = value
            scope = "همه ردیف‌های فیلترشده"
        else:
            scope = "ردیف‌های انتخاب‌شده"
        if not rows:
            warn(self, "داده‌ای برای خروجی وجود ندارد.")
            return
        from utils.date_helpers import jalali_stamp
        ext = "xlsx" if kind == "excel" else "pdf"
        name = f"{self.section.export_name or self.section.key}_{jalali_stamp(False)}.{ext}"
        path, _ = QFileDialog.getSaveFileName(
            self, "ذخیره خروجی", name, "Excel (*.xlsx)" if kind == "excel" else "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith("." + ext):
            path += "." + ext
        writer = self.section.exports[kind]
        rows = list(rows)
        title = f"ساخت خروجی {'Excel' if kind == 'excel' else 'PDF'} ({len(rows):,} ردیف)"
        if not save_file(self, title, lambda out: writer(rows, out), path):
            return
        if ask_open(self, f"خروجی ({scope}، {len(rows)} ردیف) ذخیره شد:\n{path}"):
            open_file(path)

    # --- misc ------------------------------------------------------------
    def apply_theme(self, dark):
        self.dark = dark
        self.table.viewport().update()

    def focus_search(self):
        if self.filters.search is not None:
            self.filters.search.setFocus()
            self.filters.search.selectAll()


class DetailDialog(QDialog):
    """Read-only details: label / value rows; long texts in their own boxes."""

    def __init__(self, parent, title, fields):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(600)
        col = QVBoxLayout(self)
        col.setContentsMargins(22, 18, 22, 18)
        col.setSpacing(10)
        head = QLabel(rtl.t(title))
        head.setObjectName("pageTitle")
        col.addWidget(head)
        card = Card()
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignAbsolute)
        form.setFormAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignTop)
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(7)
        long_texts = []
        for key, value in fields.items():
            text = "—" if value is None or value == "" else str(value)
            if key.startswith("شرح") or key in ("توضیحات", "یادداشت", "چک‌لیست", "جزئیات") or len(text) > 90:
                long_texts.append((key, text))
                continue
            label = QLabel(key + ":")
            label.setObjectName("muted")
            val = QLabel(rtl.t(text))
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            val.setStyleSheet("font-weight: bold;")
            form.addRow(label, val)
        card.layout_.addLayout(form)
        col.addWidget(card)
        for key, text in long_texts:
            if text == "—":
                continue
            col.addWidget(QLabel(key + ":"))
            box = QTextEdit()
            box.setReadOnly(True)
            rtl.fix_text_edit(box)
            box.setPlainText(text)
            box.setMaximumHeight(140)
            col.addWidget(box)
        close = QPushButton("بستن")
        close.setObjectName("primary")
        close.setMinimumHeight(38)
        close.clicked.connect(self.accept)
        col.addWidget(close)


def ask_open(parent, text) -> bool:
    from qt_app.forms import ask
    return ask(parent, text + "\n\nفایل باز شود؟", title="خروجی", yes="باز کردن", no="بستن")


def open_file(path):
    import os
    import subprocess
    import sys
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)                     # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception:
        pass


class TabbedPage(Page):
    """Several pages under tabs (بازرسی‌ها / قالب‌ها، ساعت کار ماشین، …)."""

    def __init__(self, tabs, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QTabWidget
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.pages = []
        for title, page in tabs:
            self.tabs.addTab(page, title)
            self.pages.append(page)
        self.tabs.currentChanged.connect(lambda i: self.pages[i].refresh())
        from qt_app.widgets import size_by_current_tab
        size_by_current_tab(self.tabs)
        col.addWidget(self.tabs)

    def current(self):
        return self.pages[self.tabs.currentIndex()]

    def refresh(self):
        self.current().refresh()

    def apply_theme(self, dark):
        for p in self.pages:
            p.apply_theme(dark)

    def focus_search(self):
        page = self.current()
        if hasattr(page, "focus_search"):
            page.focus_search()

    def confirm_leave(self):
        return all(getattr(p, "confirm_leave", lambda: True)() for p in self.pages)
