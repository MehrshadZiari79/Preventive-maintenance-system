"""Shared widgets: background worker, cards, page header."""

from __future__ import annotations

import traceback

from PySide6.QtCore import (QEasingCurve, QObject, QPoint, QPropertyAnimation, QRect, QRunnable,
                            QSize, Qt, QThreadPool, QVariantAnimation, Signal)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect,
                               QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLayout, QVBoxLayout,
                               QWidget)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)


class Worker(QRunnable):
    """Run fn(*args) on the thread pool; done/failed arrive on the UI thread."""

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args
        self.signals = _Signals()

    def run(self):
        try:
            result = self.fn(*self.args)
        except Exception as exc:
            try:
                from utils.error_log import log_error
                log_error("qt worker", exc)
            except Exception:
                traceback.print_exc()
            self.signals.failed.emit(str(exc))
            return
        self.signals.done.emit(result)


_running = set()        # keep the Python objects alive until they report back


def _guard(callback):
    """The page / window may be closed before a background job finishes."""
    def call(*args):
        try:
            callback(*args)
        except RuntimeError as exc:
            if "already deleted" not in str(exc):
                raise
    return call


def run_async(fn, *args, on_done=None, on_fail=None):
    on_done = _guard(on_done) if on_done else None
    on_fail = _guard(on_fail) if on_fail else None
    worker = Worker(fn, *args)
    worker.setAutoDelete(False)
    _running.add(worker)
    release = lambda *_: _running.discard(worker)   # noqa: E731
    if on_done:
        worker.signals.done.connect(on_done)
    if on_fail:
        worker.signals.failed.connect(on_fail)
    worker.signals.done.connect(release)
    worker.signals.failed.connect(release)
    QThreadPool.globalInstance().start(worker)
    return worker


def shadow(widget, blur=18, alpha=28, dy=3):
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setOffset(0, dy)
    effect.setColor(QColor(15, 23, 42, alpha))
    widget.setGraphicsEffect(effect)


class Card(QFrame):
    def __init__(self, parent=None, accent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(16, 14, 16, 14)
        self.layout_.setSpacing(6)
        if accent:
            self.setStyleSheet(f"#card {{ border-top: 4px solid {accent}; }}")
        shadow(self)


class KpiCard(Card):
    """Coloured icon bubble, big number that counts up, small note."""

    def __init__(self, title, icon, accent, parent=None):
        super().__init__(parent)
        self.accent = accent
        top = QHBoxLayout()
        top.setSpacing(10)
        bubble = QLabel(icon)
        bubble.setFixedSize(42, 42)
        bubble.setAlignment(Qt.AlignCenter)
        bubble.setStyleSheet(f"background: {_soft(accent)}; color: {accent}; border-radius: 21px;"
                             "font-size: 15pt;")
        self.title = QLabel(title)
        self.title.setObjectName("kpiTitle")
        top.addWidget(bubble)
        top.addWidget(self.title)
        top.addStretch(1)
        self.layout_.addLayout(top)
        self.value = QLabel("—")
        self.value.setObjectName("kpiValue")
        self.value.setStyleSheet(f"color: {accent};")
        self.layout_.addWidget(self.value)
        self.note = QLabel("")
        self.note.setObjectName("muted")
        self.layout_.addWidget(self.note)
        self.setMinimumHeight(138)
        self._anim = None

    def set(self, number, note="", suffix="", decimals=0):
        """Animate from 0 to `number` (Persian digits)."""
        from qt_app.data import fa
        self.note.setText(note)
        anim = QVariantAnimation(self)
        anim.setStartValue(0.0)
        anim.setEndValue(float(number or 0))
        anim.setDuration(900)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        fmt = "{:,.%df}" % decimals
        anim.valueChanged.connect(lambda v: self.value.setText(fa(fmt.format(v)) + suffix))
        anim.start()
        self._anim = anim


def _soft(color, alpha=0.14):
    c = QColor(color)
    return f"rgba({c.red()},{c.green()},{c.blue()},{alpha})"


def fade_in(widget, duration=260):
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setDuration(duration)
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.finished.connect(lambda: widget.setGraphicsEffect(None))
    anim.start()
    widget._fade = anim


class PageHeader(QFrame):
    def __init__(self, title, subtitle, icon="", parent=None):
        super().__init__(parent)
        self.setObjectName("pageHeader")
        row = QHBoxLayout(self)
        row.setContentsMargins(24, 16, 24, 16)
        text = QVBoxLayout()
        self.title = QLabel(f"{icon}  {title}" if icon else title)
        self.title.setObjectName("pageTitle")
        sub = QLabel(subtitle)
        sub.setObjectName("pageSub")
        text.addWidget(self.title)
        text.addWidget(sub)
        row.addLayout(text)
        row.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        row.addLayout(self.actions)


def section_title(text):
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    return label


class Page(QWidget):
    """Base for the pages: refresh() is called when the page is shown."""

    title = ""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        self.setAttribute(Qt.WA_StyledBackground, True)

    def refresh(self):
        pass

    def apply_theme(self, dark):
        pass


class FlowLayout(QLayout):
    """Buttons that wrap to the next line when the window is narrow (right-to-left aware)."""

    def __init__(self, parent=None, spacing=8):
        super().__init__(parent)
        self._items = []
        self._spacing = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do(self, rect, test):
        rtl_dir = QApplication.layoutDirection() == Qt.RightToLeft
        x, y, line = 0, 0, 0
        width = rect.width()
        for item in self._items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            if x > 0 and x + hint.width() > width:
                x, y, line = 0, y + line + self._spacing, 0
            if not test:
                left = rect.right() - x - hint.width() + 1 if rtl_dir else rect.x() + x
                item.setGeometry(QRect(QPoint(left, rect.y() + y), hint))
            x += hint.width() + self._spacing
            line = max(line, hint.height())
        return y + line


class WrapGrid(QWidget):
    """Equal cells (filters, fields, …) in as many columns as fit the width;
    they go to more rows when the window is narrow instead of making the
    window wider than the screen."""

    def __init__(self, cell=190, most=5, spacing=(12, 6), parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout
        self.cell = cell
        self.most = most
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(spacing[0])
        self.grid.setVerticalSpacing(spacing[1])
        self.items = []
        self._per_row = 0

    def add(self, widget):
        self.items.append(widget)
        self._per_row = 0
        self._place()
        return widget

    def _count(self, width):
        shown = [w for w in self.items if not w.isHidden()] or self.items
        n = len(shown)
        if not n:
            return 1
        return max(1, min(n, self.most, (width + self.grid.horizontalSpacing()) //
                          (self.cell + self.grid.horizontalSpacing())))

    def _place(self):
        per_row = self._count(self.width() if self.isVisible() else 10 ** 6)
        if per_row == self._per_row:
            return
        self._per_row = per_row
        for w in self.items:
            self.grid.removeWidget(w)
        for c in range(self.grid.columnCount()):
            self.grid.setColumnStretch(c, 0)
        for i, w in enumerate(self.items):
            self.grid.addWidget(w, i // per_row, i % per_row, Qt.AlignTop)
        for c in range(per_row):
            self.grid.setColumnStretch(c, 1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place()

    def showEvent(self, event):
        super().showEvent(event)
        self._place()

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        widest = max((w.minimumSizeHint().width() for w in self.items), default=0)
        hint.setWidth(max(widest, min(self.cell, hint.width())))
        return hint


def compact_combo(combo, chars=12):
    """A combo box that does not grow with its longest item (long equipment
    names made pages wider than the window); its open list is still wide
    enough for the whole text."""
    from PySide6.QtWidgets import QComboBox
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(chars)

    def popup_width(*_):
        view = combo.view()
        try:
            width = view.sizeHintForColumn(0) + 36
        except Exception:
            return
        view.setMinimumWidth(min(max(width, combo.width()), 700))
    model = combo.model()
    for name in ("rowsInserted", "rowsRemoved", "modelReset", "dataChanged"):
        getattr(model, name).connect(popup_width)
    popup_width()
    return combo


class ElidedLabel(QLabel):
    """A one-line label that ends with «…» when it is narrower than its text
    (the whole text is the tooltip) instead of being cut off."""

    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full = ""
        self.setMinimumWidth(30)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = str(text or "")
        self.setToolTip(self._full)
        self._elide()

    def full_text(self):
        return self._full

    def _elide(self):
        mode = Qt.ElideLeft if self.layoutDirection() == Qt.RightToLeft else Qt.ElideRight
        width = max(10, self.width() - 2)
        QLabel.setText(self, self.fontMetrics().elidedText(self._full, mode, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(self.fontMetrics().horizontalAdvance(self._full) + 4)
        return hint

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(30)
        return hint


class AdaptiveBar(QWidget):
    """Groups of controls side by side (with free room between them); when
    the window is too narrow for one line the groups go under each other."""

    def __init__(self, parent=None, spacing=10):
        super().__init__(parent)
        from PySide6.QtWidgets import QBoxLayout
        self.box = QBoxLayout(QBoxLayout.LeftToRight, self)
        self.box.setContentsMargins(0, 0, 0, 0)
        self.box.setSpacing(spacing)
        self.groups = []

    def group(self, *widgets, stretch_after=False):
        from PySide6.QtWidgets import QHBoxLayout
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        for w in widgets:
            if w is None:
                row.addStretch(1)
            else:
                row.addWidget(w)
        row.addStretch(0)
        self.groups.append(holder)
        self.box.addWidget(holder)
        if stretch_after:
            self.box.addStretch(1)
        return holder, row

    def _needed(self):
        # the groups at their natural width (squeezed buttons cut their text)
        return sum(g.sizeHint().width() for g in self.groups) + self.box.spacing() * len(self.groups)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        from PySide6.QtWidgets import QBoxLayout
        want = QBoxLayout.TopToBottom if self.width() < self._needed() else QBoxLayout.LeftToRight
        if self.box.direction() != want:
            self.box.setDirection(want)
            for g in self.groups:
                # under each other: each group keeps its own width (no stretched buttons)
                # (AlignLeft is the start side: the right side in right-to-left)
                self.box.setAlignment(g, Qt.AlignLeft if want == QBoxLayout.TopToBottom else Qt.Alignment(0))

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        hint.setWidth(max((g.minimumSizeHint().width() for g in self.groups), default=0))
        return hint


def size_by_current_tab(tabs):
    """A QTabWidget's (or QStackedWidget's) minimum size follows the tab on
    screen only, not the largest tab (a large hidden tab made the whole page
    need scrolling on small screens)."""
    from PySide6.QtWidgets import QSizePolicy

    def update(_i=None):
        current = tabs.currentWidget()
        for i in range(tabs.count()):
            page = tabs.widget(i)
            if page is None:
                continue
            if page is current:
                if getattr(page, "_tab_policy", None) is not None:
                    page.setSizePolicy(page._tab_policy)
            else:
                if getattr(page, "_tab_policy", None) is None:
                    page._tab_policy = page.sizePolicy()
                page.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        tabs.updateGeometry()
    tabs.currentChanged.connect(update)
    update()
    return tabs
