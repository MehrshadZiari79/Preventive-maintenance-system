"""Ctrl+K: one box to find a work order, a machine or a PM from anywhere."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QDialog, QFrame, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout)

from qt_app import data
from qt_app.widgets import run_async, shadow

ICONS = {"work_order": "📝", "equipment": "⚙", "pm": "📅"}


class SearchPalette(QDialog):
    chosen = Signal(str, int)          # kind, id

    def __init__(self, parent):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 20, 20, 20)
        box = QFrame()
        box.setObjectName("palette")
        shadow(box, blur=40, alpha=70, dy=8)
        outer.addWidget(box)
        col = QVBoxLayout(box)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(8)
        self.input = QLineEdit()
        self.input.setObjectName("paletteInput")
        self.input.setPlaceholderText("🔍  شماره یا عنوان دستور کار، نام یا کد دستگاه، برنامه PM…")
        col.addWidget(self.input)
        self.hint = QLabel("بنویسید تا جستجو شود · ↑↓ انتخاب · Enter باز کردن · Esc بستن")
        self.hint.setObjectName("muted")
        col.addWidget(self.hint)
        self.list = QListWidget()
        self.list.setMinimumHeight(320)
        col.addWidget(self.list)
        self.resize(680, 460)

        self._token = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(180)
        self._timer.timeout.connect(self._search)
        self.input.textChanged.connect(lambda _t: self._timer.start())
        self.input.returnPressed.connect(self._choose)
        self.list.itemActivated.connect(lambda _i: self._choose())
        self.input.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.input and event.type() == event.Type.KeyPress:
            if event.key() in (Qt.Key_Down, Qt.Key_Up) and self.list.count():
                row = self.list.currentRow() + (1 if event.key() == Qt.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
        return super().eventFilter(obj, event)

    def open_centered(self):
        parent = self.parentWidget()
        if parent:
            geo = parent.geometry()
            self.move(geo.center().x() - self.width() // 2, geo.top() + 90)
        self.input.clear()
        self.list.clear()
        self.show()
        self.input.setFocus()

    def _search(self):
        text = self.input.text().strip()
        self._token += 1
        token = self._token
        if not text:
            self.list.clear()
            return
        run_async(data.search, text, on_done=lambda r: self._show(token, r))

    def _show(self, token, results):
        if token != self._token:
            return
        self.list.clear()
        for kind, item_id, title, sub in results:
            item = QListWidgetItem(f"{ICONS.get(kind, '•')}   {title}      {sub}")
            item.setData(Qt.UserRole, (kind, item_id))
            self.list.addItem(item)
        if results:
            self.list.setCurrentRow(0)
        else:
            self.list.addItem(QListWidgetItem("چیزی پیدا نشد."))

    def _choose(self):
        item = self.list.currentItem()
        value = item.data(Qt.UserRole) if item else None
        if value:
            self.hide()
            self.chosen.emit(*value)
