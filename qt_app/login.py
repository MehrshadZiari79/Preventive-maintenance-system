"""Login window (same layout as the current program, modern look)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QFrame, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from qt_app.bootstrap import ROOT
from qt_app.widgets import run_async, shadow


class LoginWindow(QWidget):
    logged_in = Signal()

    def __init__(self, mode="demo"):
        super().__init__()
        self.setWindowTitle("PM System - ورود")
        self.setObjectName("login")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet("#login { background: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
                           " stop:0 #1A2A44, stop:0.6 #2C3E6B, stop:1 #2563EB); }")
        self.resize(980, 680)
        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)

        card = QFrame()
        card.setObjectName("card")
        card.setFixedWidth(420)
        shadow(card, blur=50, alpha=90, dy=12)
        outer.addWidget(card, 0, Qt.AlignCenter)
        col = QVBoxLayout(card)
        col.setContentsMargins(38, 30, 38, 26)
        col.setSpacing(10)

        logo = QLabel()
        pix = QPixmap(str(ROOT / "gela-logo.png"))
        if not pix.isNull():
            logo.setPixmap(pix.scaledToHeight(84, Qt.SmoothTransformation))
        logo.setAlignment(Qt.AlignCenter)
        col.addWidget(logo)
        title = QLabel("سیستم نگهداری پیشگیرانه")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-size: 16pt; font-weight: bold;")
        col.addWidget(title)
        sub = QLabel("شرکت گلا - برای ادامه وارد شوید")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignCenter)
        col.addWidget(sub)
        if mode == "demo":
            demo = QLabel("🧪  نسخه آزمایشی - دیتابیس محلی نمونه")
            demo.setAlignment(Qt.AlignCenter)
            demo.setStyleSheet("color: #B45309; background: #FFF5E6; border-radius: 9px; padding: 5px;")
            col.addWidget(demo)
        col.addSpacing(10)

        col.addWidget(QLabel("نام کاربری"))
        self.username = QLineEdit()
        self.username.setMinimumHeight(42)
        col.addWidget(self.username)
        col.addWidget(QLabel("رمز عبور"))
        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setMinimumHeight(42)
        col.addWidget(self.password)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #DC2626; font-weight: bold;")
        self.error.setAlignment(Qt.AlignCenter)
        col.addWidget(self.error)
        self.button = QPushButton("ورود")
        self.button.setObjectName("primary")
        self.button.setMinimumHeight(48)
        self.button.setCursor(Qt.PointingHandCursor)
        self.button.setStyleSheet("font-size: 12pt;")
        col.addWidget(self.button)
        try:
            ver = (ROOT / "version.txt").read_text(encoding="utf-8-sig").split()[0]
        except (OSError, IndexError):
            ver = ""
        version = QLabel(f"نسخه {ver}" + ("  ·  دیتابیس آزمایشی" if mode == "demo" else ""))
        version.setObjectName("muted")
        version.setAlignment(Qt.AlignCenter)
        col.addWidget(version)

        self.button.clicked.connect(self._login)
        self.username.returnPressed.connect(self.password.setFocus)
        self.password.returnPressed.connect(self._login)
        self.username.setFocus()

    def _login(self):
        username, password = self.username.text().strip(), self.password.text()
        if not username or not password:
            self.error.setText("نام کاربری و رمز عبور را وارد کنید.")
            return
        self.button.setEnabled(False)
        self.button.setText("در حال ورود…")
        self.error.setText("")

        def work():
            from auth.auth_manager import AuthManager
            from database.db import init_db
            init_db()
            return AuthManager.login(username, password)

        run_async(work, on_done=self._done, on_fail=lambda m: self._done((False, m)))

    def _done(self, result):
        ok, message = result
        self.button.setEnabled(True)
        self.button.setText("ورود")
        if ok:
            self.logged_in.emit()
        else:
            self.error.setText(message)
            self.password.selectAll()
            self.password.setFocus()
