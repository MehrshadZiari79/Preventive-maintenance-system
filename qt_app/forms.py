"""
Forms of the new interface: Persian right-to-left, simple, the same rules
as the current program.

    ask / info / warn / error      message boxes with «بله / خیر» etc.
    DateEdit, DateTimeEdit         Jalali date (+ time) with a calendar
    NumberEdit                     1,500,000  ۱۵۰۰۰۰۰  2.5  (Persian digits OK)
    Choice                         list; long lists can be searched by typing
    MultiPick                      tick several (personnel) with a search box
    FormDialog                     a whole form from a list of Field(...)

A FormDialog calls on_save(values) -> (ok, message).  The dialog stays open
when ok is False, so nothing typed is lost.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Optional

import jdatetime
from PySide6.QtCore import QEvent, QObject, QStringListModel, Qt, Signal
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QCompleter, QDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton,
                               QScrollArea, QToolButton, QVBoxLayout, QWidget)

from qt_app import rtl

# ---------------------------------------------------------------------------
# message boxes
# ---------------------------------------------------------------------------


def _box(parent, icon, title, text, buttons):
    box = QMessageBox(parent)
    box.setIcon(icon)
    box.setWindowTitle(title)
    box.setText(rtl.t(text))
    box.setLayoutDirection(Qt.RightToLeft)
    made = []
    for label, role in buttons:
        made.append(box.addButton(label, role))
    box.setDefaultButton(made[0])
    box.exec()
    return made.index(box.clickedButton()) if box.clickedButton() in made else len(made) - 1


def info(parent, text, title="پیام"):
    _box(parent, QMessageBox.Information, title, text, [("باشه", QMessageBox.AcceptRole)])


def warn(parent, text, title="هشدار"):
    _box(parent, QMessageBox.Warning, title, text, [("باشه", QMessageBox.AcceptRole)])


def error(parent, text, title="خطا"):
    _box(parent, QMessageBox.Critical, title, text, [("باشه", QMessageBox.AcceptRole)])


def ask(parent, text, title="تأیید", yes="بله", no="خیر", danger=False) -> bool:
    icon = QMessageBox.Warning if danger else QMessageBox.Question
    return _box(parent, icon, title, text, [(yes, QMessageBox.YesRole), (no, QMessageBox.NoRole)]) == 0


class busy:
    """with busy(): ...  - wait cursor while the database works."""

    def __enter__(self):
        QApplication.setOverrideCursor(QCursor(Qt.WaitCursor))

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()
        return False


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------

def parse_number(text):
    """'1,500,000' '۱۵۰۰۰۰۰' '2.5' '۲٫۵' -> float;  '' -> None;  bad -> ValueError."""
    text = rtl.latin_digits(text).replace(",", "").replace(" ", "").replace("٬", "")
    if not text:
        return None
    return float(text)


def parse_amount(text, allow_empty=True):
    """Same as views/parts_selection_dialog.parse_number: '' -> 0, bad -> ValueError."""
    value = rtl.latin_digits(str(text or "")).strip()
    for sep in (",", "،", "٬", " ", "\u200c"):
        value = value.replace(sep, "")
    if not value:
        if allow_empty:
            return 0.0
        raise ValueError(text)
    return float(value)


def parse_duration_minutes(text):
    """'1:30' -> 90, '1.5' -> 90 (hours), '' -> None; bad -> ValueError."""
    value = rtl.latin_digits(str(text or "")).strip()
    if not value:
        return None
    if ":" in value:
        hours, _, minutes = value.partition(":")
        hours, minutes = int(hours or 0), int(minutes or 0)
        if minutes >= 60 or hours < 0 or minutes < 0:
            raise ValueError(text)
        return hours * 60 + minutes
    minutes = int(round(float(value) * 60))
    if minutes < 0:
        raise ValueError(text)
    return minutes


def format_duration(minutes):
    if minutes is None:
        return ""
    minutes = int(round(minutes))
    return f"{minutes // 60}:{minutes % 60:02d}"


def parse_time(text):
    """'8' '8:5' '08:05' '۸:۰۵' -> (8, 5);  '' -> None;  bad -> ValueError."""
    text = rtl.latin_digits(text).strip().replace(".", ":").replace("/", ":")
    if not text:
        return None
    parts = text.split(":")
    if len(parts) == 1:
        parts.append("0")
    if len(parts) != 2 or not all(p.strip().isdigit() for p in parts):
        raise ValueError(text)
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(text)
    return h, m


def parse_jalali(text):
    """'1404/8/25' '۱۴۰۴-۰۸-۲۵' -> date;  '' -> None;  bad -> ValueError."""
    text = rtl.latin_digits(text).strip().replace("-", "/").replace(".", "/")
    if not text:
        return None
    parts = [p for p in text.split("/") if p.strip()]
    if len(parts) != 3:
        raise ValueError(text)
    y, m, d = (int(p) for p in parts)
    if y < 100:
        y += 1400
    return jdatetime.date(y, m, d).togregorian()


def jalali(day) -> str:
    if not day:
        return ""
    if isinstance(day, dt.datetime):
        day = day.date()
    return jdatetime.date.fromgregorian(date=day).strftime("%Y/%m/%d")


def today():
    from utils.date_helpers import tehran_today
    return tehran_today()


def now():
    from utils.date_helpers import tehran_now
    return tehran_now().replace(second=0, microsecond=0)


def money(value) -> str:
    try:
        return f"{float(value or 0):,.0f}"
    except (TypeError, ValueError):
        return "0"


# ---------------------------------------------------------------------------
# Jalali calendar
# ---------------------------------------------------------------------------

MONTHS = ["فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
          "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند"]
WEEK = ["ش", "ی", "د", "س", "چ", "پ", "ج"]


class JalaliCalendar(QFrame):
    picked = Signal(object)          # gregorian date

    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup)
        self.setObjectName("calendar")
        self.setLayoutDirection(Qt.RightToLeft)
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 10, 10, 10)
        col.setSpacing(6)
        head = QHBoxLayout()
        self.prev = QToolButton()
        self.prev.setText("›")
        self.next = QToolButton()
        self.next.setText("‹")
        self.title = QLabel()
        self.title.setAlignment(Qt.AlignCenter)
        self.title.setStyleSheet("font-weight: bold;")
        head.addWidget(self.prev)
        head.addWidget(self.title, 1)
        head.addWidget(self.next)
        col.addLayout(head)
        self.grid = QGridLayout()
        self.grid.setSpacing(2)
        for i, name in enumerate(WEEK):
            label = QLabel(name)
            label.setAlignment(Qt.AlignCenter)
            label.setObjectName("muted")
            self.grid.addWidget(label, 0, i)
        self.days = []
        for r in range(6):
            for c in range(7):
                b = QPushButton()
                b.setFixedSize(36, 30)
                b.setObjectName("calDay")
                b.clicked.connect(lambda _=False, btn=b: self._pick(btn))
                self.grid.addWidget(b, r + 1, c)
                self.days.append(b)
        col.addLayout(self.grid)
        foot = QHBoxLayout()
        today_b = QPushButton("امروز")
        today_b.clicked.connect(lambda: self.picked.emit(today()) or self.hide())
        clear_b = QPushButton("خالی")
        clear_b.clicked.connect(lambda: self.picked.emit(None) or self.hide())
        foot.addWidget(today_b)
        foot.addWidget(clear_b)
        col.addLayout(foot)
        self.prev.clicked.connect(lambda: self._move(-1))
        self.next.clicked.connect(lambda: self._move(1))
        self.year = self.month = None
        self.selected = None

    def open_at(self, widget, day=None):
        self.selected = day
        j = jdatetime.date.fromgregorian(date=day or today())
        self.year, self.month = j.year, j.month
        self._fill()
        self.adjustSize()
        pos = widget.mapToGlobal(widget.rect().bottomRight())
        self.move(pos.x() - self.width(), pos.y() + 2)
        self.show()

    def _move(self, step):
        self.month += step
        if self.month < 1:
            self.year, self.month = self.year - 1, 12
        elif self.month > 12:
            self.year, self.month = self.year + 1, 1
        self._fill()

    def _fill(self):
        self.title.setText(f"{MONTHS[self.month - 1]} {self.year}")
        first = jdatetime.date(self.year, self.month, 1)
        offset = first.weekday()          # 0 = شنبه
        length = jdatetime.j_days_in_month[self.month - 1]
        if self.month == 12 and first.isleap():
            length = 30
        t = jdatetime.date.fromgregorian(date=today())
        sel = jdatetime.date.fromgregorian(date=self.selected) if self.selected else None
        for i, b in enumerate(self.days):
            d = i - offset + 1
            if 1 <= d <= length:
                b.setText(str(d))
                b.setEnabled(True)
                b.setProperty("day", d)
                mark = ""
                if sel and (sel.year, sel.month, sel.day) == (self.year, self.month, d):
                    mark = "selected"
                elif (t.year, t.month, t.day) == (self.year, self.month, d):
                    mark = "today"
                b.setProperty("mark", mark)
            else:
                b.setText("")
                b.setEnabled(False)
                b.setProperty("day", None)
                b.setProperty("mark", "")
            b.style().unpolish(b)
            b.style().polish(b)

    def _pick(self, button):
        d = button.property("day")
        if d:
            self.picked.emit(jdatetime.date(self.year, self.month, int(d)).togregorian())
            self.hide()


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------

class DateEdit(QWidget):
    """Jalali date: type 1404/08/25 (Persian or Latin digits) or pick 📅."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("۱۴۰۴/۰۸/۲۵")
        self.edit.setMinimumWidth(110)
        self.edit.editingFinished.connect(self.changed.emit)
        self.button = QToolButton()
        self.button.setText("📅")
        self.button.setToolTip("انتخاب از تقویم")
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.clicked.connect(self._calendar)
        row.addWidget(self.edit, 1)
        row.addWidget(self.button)
        self._cal = None

    def _calendar(self):
        if self._cal is None:
            self._cal = JalaliCalendar(self)
            self._cal.picked.connect(self._picked)
        try:
            current = self.value()
        except ValueError:
            current = None
        self._cal.open_at(self.button, current)

    def _picked(self, day):
        self.set(day)
        self.changed.emit()

    def value(self):
        return parse_jalali(self.edit.text())

    def set(self, day):
        self.edit.setText(jalali(day))

    def focus_widget(self):
        return self.edit


class DateTimeEdit(QWidget):
    """Jalali date + time (ساعت:دقیقه) + «اکنون»."""

    changed = Signal()

    def __init__(self, parent=None, with_now=True):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.date = DateEdit()
        self.time = QLineEdit()
        self.time.setPlaceholderText("۰۸:۳۰")
        self.time.setFixedWidth(70)
        self.time.setToolTip("ساعت:دقیقه، مثل 8:30 یا 14:05")
        row.addWidget(self.date, 1)
        row.addWidget(QLabel("ساعت"))
        row.addWidget(self.time)
        if with_now:
            b = QPushButton("اکنون")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda: (self.set(now()), self.changed.emit()))
            row.addWidget(b)
        self.date.changed.connect(self.changed.emit)
        self.time.editingFinished.connect(self.changed.emit)

    def value(self):
        day = self.date.value()
        hm = parse_time(self.time.text())
        if day is None and hm is None:
            return None
        if day is None or hm is None:
            raise ValueError("incomplete")
        return dt.datetime.combine(day, dt.time(hm[0], hm[1]))

    def set(self, value):
        if value is None:
            self.date.set(None)
            self.time.clear()
            return
        self.date.set(value)
        self.time.setText(value.strftime("%H:%M") if isinstance(value, dt.datetime) else "")

    def focus_widget(self):
        return self.date.edit


class NumberEdit(QLineEdit):
    def __init__(self, decimals=2, parent=None):
        super().__init__(parent)
        self.decimals = decimals
        self.setPlaceholderText("0")

    def value(self):
        v = parse_number(self.text())
        if v is not None and self.decimals == 0:
            if v != int(v):
                raise ValueError("whole number")
            v = int(v)
        return v

    def set(self, value):
        if value is None or value == "":
            self.clear()
            return
        try:
            f = float(value)
        except (TypeError, ValueError):
            self.setText(str(value))
            return
        if self.decimals == 0 or f == int(f):
            self.setText(f"{int(f):,}" if abs(f) >= 1000 else str(int(f)))
        else:
            self.setText(f"{f:.{self.decimals}f}".rstrip("0").rstrip("."))


class _OpenOnClick(QObject):
    """A list you can type in: a click in the text opens the whole list (like
    a normal list) unless you are in the middle of typing something."""

    def __init__(self, combo):
        super().__init__(combo)
        self.combo = combo

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            combo = self.combo
            text = combo.currentText().strip()
            if combo.isEnabled() and combo.count() and (not text or combo.findText(text) >= 0):
                if not combo.view().isVisible():
                    combo.showPopup()
        return False


def open_list_on_click(combo):
    if combo.isEditable() and combo.lineEdit() is not None:
        combo.lineEdit().installEventFilter(_OpenOnClick(combo))


class Choice(QComboBox):
    """
    A list.  search=True: type to find (any part of the text), like the
    searchable lists of the current program; the typed text must match an item.
    """

    def __init__(self, items=(), search=False, empty=None, parent=None):
        super().__init__(parent)
        self.search = search
        self.setMaxVisibleItems(18)
        self.setMinimumWidth(220)
        if search:
            self.setEditable(True)
            self.setInsertPolicy(QComboBox.NoInsert)
            completer = QCompleter(self)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setFilterMode(Qt.MatchContains)
            completer.setCompletionMode(QCompleter.PopupCompletion)
            completer.setMaxVisibleItems(15)
            self._names = QStringListModel(self)
            completer.setModel(self._names)
            self.setCompleter(completer)
            completer.activated.connect(self._completed)
            self.lineEdit().setPlaceholderText("بنویسید تا جستجو شود…")
            open_list_on_click(self)
        self.empty = empty
        self.set_items(items)

    def _completed(self, text):
        i = self.findText(text)
        if i >= 0:
            self.setCurrentIndex(i)

    def set_items(self, items):
        current = self.currentData()
        self.blockSignals(True)
        self.clear()
        if self.empty is not None:
            self.addItem(self.empty, None)
        for text, value in items:
            self.addItem(str(text), value)
        if self.search:
            self._names.setStringList([self.itemText(i) for i in range(self.count())])
        self.set(current)
        self.blockSignals(False)

    def value(self):
        if self.search:
            text = self.currentText().strip()
            if not text:
                return None
            i = self.findText(text)
            if i < 0:
                # typed text that is not in the list
                matches = [j for j in range(self.count()) if text in self.itemText(j)]
                if len(matches) == 1:
                    i = matches[0]
                else:
                    raise ValueError("not in list")
            return self.itemData(i)
        return self.currentData()

    def set(self, value):
        i = self.findData(value) if value is not None else (0 if self.empty is not None else -1)
        if i >= 0:
            self.setCurrentIndex(i)
        elif self.search:
            self.setCurrentIndex(-1)
            self.setEditText("")

    def focus_widget(self):
        return self


class Suggest(QComboBox):
    """Free text with suggestions from a list (e.g. «دستگاه / وسیله»)."""

    def __init__(self, items=(), parent=None):
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMinimumWidth(220)
        self.setMaxVisibleItems(18)
        completer = QCompleter(self)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self._names = QStringListModel(self)
        completer.setModel(self._names)
        self.setCompleter(completer)
        open_list_on_click(self)
        self.set_items(items)

    def set_items(self, items):
        text = self.currentText()
        self.blockSignals(True)
        self.clear()
        names = [str(t) for t, _v in items]
        self.addItems(names)
        self._names.setStringList(names)
        self.setEditText(text)
        self.blockSignals(False)

    def value(self):
        return " ".join(self.currentText().split())

    def set(self, value):
        self.setEditText("" if value is None else str(value))

    def focus_widget(self):
        return self


class MultiPick(QWidget):
    """Tick several items; a search box filters the list."""

    changed = Signal()

    def __init__(self, items=(), parent=None, height=170):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("🔍  جستجوی نام یا کد…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        col.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setMinimumHeight(height)
        self.list.itemChanged.connect(lambda _i: self._count())
        col.addWidget(self.list)
        self.count = QLabel("")
        self.count.setObjectName("muted")
        col.addWidget(self.count)
        self.set_items(items)

    def set_items(self, items, checked=()):
        checked = set(checked or ()) | set(self.value())
        self.list.blockSignals(True)
        self.list.clear()
        for text, value in items:
            item = QListWidgetItem(str(text))
            item.setData(Qt.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if value in checked else Qt.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._count()

    def _filter(self, text):
        variants = rtl.search_variants(text)
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(variants) and not any(v in item.text() for v in variants))

    def _count(self):
        n = len(self.value())
        self.count.setText(f"{n} نفر انتخاب شده" if n else "هیچ‌کس انتخاب نشده")
        self.changed.emit()

    def value(self):
        out = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.checkState() == Qt.Checked:
                out.append(item.data(Qt.UserRole))
        return out

    def labels(self):
        return [self.list.item(i).text() for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def set(self, values):
        values = set(values or ())
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setCheckState(Qt.Checked if item.data(Qt.UserRole) in values else Qt.Unchecked)
        self.list.blockSignals(False)
        self._count()

    def focus_widget(self):
        return self.filter


class TextBox(QPlainTextEdit):
    def __init__(self, height=90, parent=None):
        super().__init__(parent)
        rtl.fix_text_edit(self)
        self.setMinimumHeight(height)
        self.setTabChangesFocus(True)

    def value(self):
        return self.toPlainText().strip()

    def set(self, value):
        self.setPlainText("" if value is None else str(value))

    def focus_widget(self):
        return self


class Line(QLineEdit):
    def value(self):
        return self.text().strip()

    def set(self, value):
        self.setText("" if value is None else str(value))

    def focus_widget(self):
        return self


class Check(QCheckBox):
    def value(self):
        return self.isChecked()

    def set(self, value):
        self.setChecked(bool(value))

    def focus_widget(self):
        return self


class Info(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrap(True)
        self.setStyleSheet("font-weight: bold;")

    def value(self):
        return None

    def set(self, value):
        self.setText(rtl.t("—" if value in (None, "") else str(value)))

    def focus_widget(self):
        return self


# ---------------------------------------------------------------------------
# form dialog
# ---------------------------------------------------------------------------

@dataclass
class Field:
    key: str
    label: str
    kind: str = "text"     # text | number | int | multiline | choice | search | suggest | multi | date | datetime | check | info | password
    required: bool = False
    items: list = field(default_factory=list)          # [(text, value)] for choice / search / multi
    default: Any = None
    hint: str = ""
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    height: int = 90
    empty: Optional[str] = None                        # choice: first item meaning «none»
    max_length: Optional[int] = None


def make_widget(f: Field):
    kind = f.kind
    if kind == "multiline":
        return TextBox(f.height)
    if kind in ("number", "int"):
        return NumberEdit(0 if kind == "int" else 2)
    if kind in ("choice", "search"):
        return Choice(f.items, search=(kind == "search"), empty=f.empty)
    if kind == "suggest":
        return Suggest(f.items)
    if kind == "multi":
        return MultiPick(f.items, height=f.height if f.height != 90 else 170)
    if kind == "date":
        return DateEdit()
    if kind == "datetime":
        return DateTimeEdit()
    if kind == "check":
        return Check(f.label)
    if kind == "info":
        return Info()
    w = Line()
    if kind == "password":
        w.setEchoMode(QLineEdit.Password)
    if f.max_length:
        w.setMaxLength(f.max_length)
    return w


class FormDialog(QDialog):
    """
    fields   [Field(...)] - shown top to bottom, «*» after required labels
    values   starting values {key: value}
    on_save  (values) -> (ok, message)   (runs with a wait cursor)
    check    (values) -> None | (key, message)  extra rules before saving
    """

    def __init__(self, parent, title, fields, values=None, on_save=None, check=None,
                 save_text="💾  ذخیره", width=620, intro=""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(width)
        self.fields = fields
        self.on_save = on_save
        self.check = check
        self.result_values = None
        self.result_message = ""
        self.widgets = {}
        self.labels = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 16, 20, 16)
        outer.setSpacing(10)
        head = QLabel(rtl.t(title))
        head.setObjectName("pageTitle")
        head.setWordWrap(True)              # a long title (machine name) goes to two lines
        outer.addWidget(head)
        if intro:
            note = QLabel(rtl.t(intro))
            note.setObjectName("muted")
            note.setWordWrap(True)
            outer.addWidget(note)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        body = QWidget()
        body.setObjectName("formBody")
        grid = QGridLayout(body)
        grid.setContentsMargins(4, 4, 4, 4)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(1, 1)
        row = 0
        for f in fields:
            w = make_widget(f)
            self.widgets[f.key] = w
            if f.kind == "check":
                grid.addWidget(w, row, 1)
            else:
                label = QLabel(f.label + (" *" if f.required else "") + ":")
                label.setObjectName("formLabel")
                label.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignTop)
                label.setContentsMargins(0, 6, 0, 0)
                self.labels[f.key] = label
                grid.addWidget(label, row, 0)
                grid.addWidget(w, row, 1)
            row += 1
            if f.hint:
                hint = QLabel(rtl.t(f.hint))
                hint.setObjectName("muted")
                hint.setWordWrap(True)
                grid.addWidget(hint, row, 1)
                row += 1
        grid.setRowStretch(row, 1)
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)

        self.error_label = QLabel("")
        self.error_label.setObjectName("formError")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        outer.addWidget(self.error_label)

        buttons = QHBoxLayout()
        self.save_button = QPushButton(save_text)
        self.save_button.setObjectName("primary")
        self.save_button.setMinimumHeight(40)
        self.save_button.setMinimumWidth(150)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        cancel = QPushButton("انصراف")
        cancel.setMinimumHeight(40)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(self.save_button)
        buttons.addWidget(cancel)
        buttons.addStretch(1)
        outer.addLayout(buttons)

        for f in fields:
            start = (values or {}).get(f.key, f.default)
            if start is not None:
                self.widgets[f.key].set(start)
        self.resize(width, min(760, 140 + 52 * len(fields)))

    # ------------------------------------------------------------------
    def widget(self, key):
        return self.widgets[key]

    def mark(self, key, message):
        """Show `message` and put the cursor in the field."""
        for w in self.widgets.values():
            self._paint(w, False)
        if key in self.widgets:
            w = self.widgets[key]
            self._paint(w, True)
            target = w.focus_widget() if hasattr(w, "focus_widget") else w
            target.setFocus()
        self.error_label.setText("⚠  " + rtl.t(message))
        self.error_label.show()

    @staticmethod
    def _paint(w, bad):
        target = w.focus_widget() if hasattr(w, "focus_widget") else w
        target.setProperty("bad", bad)
        target.style().unpolish(target)
        target.style().polish(target)

    def read(self):
        """{key: value} or None (and the bad field is marked)."""
        values = {}
        for f in self.fields:
            w = self.widgets[f.key]
            if f.kind == "info":
                continue
            try:
                v = w.value()
            except (ValueError, TypeError):
                messages = {
                    "number": "عدد درست نیست؛ مثل 1500000 یا 2.5 بنویسید.",
                    "int": "یک عدد صحیح بنویسید.",
                    "date": "تاریخ درست نیست؛ مثل 1404/08/25 بنویسید یا از تقویم 📅 انتخاب کنید.",
                    "datetime": "تاریخ و ساعت را کامل و درست بنویسید (مثل 1404/08/25 و 14:30).",
                    "search": "این مورد در فهرست نیست؛ از فهرست انتخاب کنید.",
                }
                self.mark(f.key, f"«{f.label}»: " + messages.get(f.kind, "مقدار درست نیست."))
                return None
            if f.required and (v is None or v == "" or v == []):
                verb = "را انتخاب کنید" if f.kind in ("choice", "search", "multi", "date", "datetime") else "را وارد کنید"
                self.mark(f.key, f"«{f.label}» {verb}.")
                return None
            if f.kind in ("number", "int") and v is not None:
                if f.minimum is not None and v < f.minimum:
                    self.mark(f.key, f"«{f.label}» نمی‌تواند کمتر از {f.minimum:g} باشد.")
                    return None
                if f.maximum is not None and v > f.maximum:
                    self.mark(f.key, f"«{f.label}» نمی‌تواند بیشتر از {f.maximum:g} باشد.")
                    return None
            values[f.key] = v
        return values

    def _save(self):
        values = self.read()
        if values is None:
            return
        if self.check:
            problem = self.check(values)
            if problem:
                self.mark(*problem)
                return
        if self.on_save is None:
            self.result_values = values
            self.accept()
            return
        self.save_button.setEnabled(False)
        try:
            with busy():
                result = self.on_save(values)
        except Exception as exc:          # noqa: BLE001 - shown to the user, logged
            try:
                from utils.error_log import log_error
                log_error("qt form " + self.windowTitle(), exc)
            except Exception:
                pass
            result = (False, f"خطا در ذخیره:\n{exc}")
        finally:
            self.save_button.setEnabled(True)
        ok, message = (result if isinstance(result, tuple) else (bool(result), ""))[:2]
        if not ok:
            self.mark(None, message or "ذخیره نشد.")
            return
        self.result_values = values
        self.result_message = message or ""
        self.accept()
