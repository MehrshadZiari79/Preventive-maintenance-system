"""
What the main window of the current program does in the background
(views/main_view.py), for the new interface:

    AutoPMService            due PM work orders are created (every 10 s check, lock in settings)
    reminders                technician / manager: unfinished work orders, every 10 minutes
    update watcher           the silent updater's countdown (utils/update_client.py logic)
    «پیام ادمین»             qt_app/admin.start_messages
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout)

from qt_app import rtl
from qt_app.widgets import run_async, shadow

NOTIFY_ROLES = ("technician", "manager")
NOTIFY_INTERVAL_MS = 10 * 60 * 1000


# ---------------------------------------------------------------------------
# toast (bottom corner, closes by itself)
# ---------------------------------------------------------------------------

class Toast(QFrame):
    def __init__(self, window, title, lines, tone="warning", action_text="", action=None, timeout_ms=60000):
        super().__init__(window)
        colors = {"warning": ("#B45309", "#FFF5E6"), "success": ("#15803D", "#EAF7EF"), "info": ("#1D4ED8", "#E8F0FF")}
        fg, bg = colors.get(tone, colors["info"])
        self.setObjectName("toast")
        self.setStyleSheet(f"#toast {{ background: {bg}; border: 1px solid {fg}; border-radius: 12px; }}"
                           f"#toast QLabel {{ background: transparent; color: #1F2937; }}")
        shadow(self, blur=24, alpha=60, dy=4)
        col = QVBoxLayout(self)
        col.setContentsMargins(16, 12, 16, 12)
        head = QHBoxLayout()
        t = QLabel(rtl.t(title))
        t.setStyleSheet(f"font-weight: bold; color: {fg}; font-size: 10.5pt;")
        head.addWidget(t, 1)
        close = QPushButton("✕")
        close.setFixedSize(28, 28)
        close.setToolTip("بستن")
        close.setCursor(Qt.PointingHandCursor)
        close.setStyleSheet(f"border: none; background: transparent; font-weight: bold; color: {fg}; font-size: 11pt;")
        close.clicked.connect(self.close)
        head.addWidget(close)
        col.addLayout(head)
        for line in lines:
            lab = QLabel(rtl.t(line))
            lab.setWordWrap(True)
            col.addWidget(lab)
        buttons = QHBoxLayout()
        if action_text and action:
            b = QPushButton(action_text)
            b.setObjectName("primary")
            b.clicked.connect(lambda: (action(), self.close()))
            buttons.addWidget(b)
        shut = QPushButton("✕  بستن")
        shut.setCursor(Qt.PointingHandCursor)
        shut.clicked.connect(self.close)
        buttons.addWidget(shut)
        buttons.addStretch(1)
        col.addLayout(buttons)
        self.setFixedWidth(380)
        self.adjustSize()
        self._place()
        self.show()
        self.raise_()
        if timeout_ms:
            QTimer.singleShot(timeout_ms, self.close)

    def _place(self):
        parent = self.parentWidget()
        if parent is not None:
            self.move(18, parent.height() - self.height() - 18)


# ---------------------------------------------------------------------------
# reminders
# ---------------------------------------------------------------------------

def _unfinished(user):
    from database.db import SessionLocal
    from database.work_order import WorkOrderStatus
    from database.work_order_repository import WorkOrderRepository
    repo = WorkOrderRepository(SessionLocal)
    items = []
    for status in (WorkOrderStatus.PENDING, WorkOrderStatus.IN_PROGRESS):
        try:
            if user["role"] == "technician":
                wos = repo.get_all(status_filter=status, technician_id=user["id"]) or []
            else:
                wos = repo.get_all(status_filter=status) or []
        except TypeError:
            wos = []
        for wo in wos:
            name = (getattr(getattr(wo, "status", None), "name", "") or "").upper()
            if name in ("PENDING", "IN_PROGRESS"):
                items.append((getattr(wo, "created_at", None), getattr(wo, "title", None) or "بدون عنوان",
                              getattr(getattr(wo, "equipment", None), "name", None) or "نامشخص", name))
    return items


def start_reminders(window):
    from qt_app import perm
    user = perm.user_dict()
    if user.get("role") not in NOTIFY_ROLES:
        return

    def show(items):
        old = getattr(window, "_reminder_toast", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        if not items or not window.isVisible():
            return
        import datetime as dt
        items.sort(key=lambda it: it[0] or dt.datetime.max)
        in_progress = sum(1 for it in items if it[3] == "IN_PROGRESS")
        lines = [f"در انتظار: {len(items) - in_progress}   •   در حال انجام: {in_progress}"]
        lines += [f"• {title}  ({equipment})" for _c, title, equipment, _s in items[:4]]
        if len(items) > 4:
            lines.append(f"و {len(items) - 4} دستور کار دیگر...")
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except Exception:
            pass
        window._reminder_toast = Toast(window, f"یادآوری: {len(items)} دستور کار ناتمام", lines, tone="warning",
                                       action_text="مشاهده دستور کارها",
                                       action=lambda: window.show_page("work_orders"), timeout_ms=60000)

    def tick():
        run_async(_unfinished, user, on_done=show, on_fail=lambda m: print("Notification error:", m))

    QTimer.singleShot(2500, tick)
    timer = QTimer(window)
    timer.timeout.connect(tick)
    timer.start(NOTIFY_INTERVAL_MS)
    window._reminder_timer = timer


# ---------------------------------------------------------------------------
# hour-meter reminder: machines with an hour-based PM and no recent reading
# ---------------------------------------------------------------------------

METER_REMIND_FIRST_MS = 75 * 1000            # after the work-order reminder has gone
METER_REMIND_INTERVAL_MS = 4 * 60 * 60 * 1000


def start_meter_reminder(window):
    from qt_app import perm
    if not perm.can_see("meter_readings"):
        return

    def stale():
        from database import pm_meter
        if not pm_meter.available():
            return []
        return pm_meter.stale_machines()

    def show(rows):
        if not rows or not window.isVisible():
            return
        old = getattr(window, "_meter_toast", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        from database.pm_meter import STALE_DAYS
        lines = [f"این دستگاه‌ها PM بر اساس ساعت کار دارند و بیش از {STALE_DAYS} روز عدد ساعت‌شمارشان ثبت نشده:"]
        for r in rows[:4]:
            when = f"{r['days']} روز پیش" if r["days"] is not None else "هیچ‌وقت"
            lines.append(f"• {r['name']}  (آخرین ثبت: {when})")
        if len(rows) > 4:
            lines.append(f"و {len(rows) - 4} دستگاه دیگر...")
        window._meter_toast = Toast(window, f"یادآوری: ساعت‌شمار {len(rows)} دستگاه", lines, tone="warning",
                                    action_text="ثبت ساعت‌شمار",
                                    action=lambda: window.show_page("meter_readings"), timeout_ms=60000)

    def tick():
        run_async(stale, on_done=show, on_fail=lambda m: print("Meter reminder error:", m))

    QTimer.singleShot(METER_REMIND_FIRST_MS, tick)
    timer = QTimer(window)
    timer.timeout.connect(tick)
    timer.start(METER_REMIND_INTERVAL_MS)
    window._meter_timer = timer


# ---------------------------------------------------------------------------
# automatic PM work orders
# ---------------------------------------------------------------------------

def start_auto_pm(window):
    try:
        from services.auto_pm_service import AutoPMService
        service = AutoPMService(check_interval_seconds=10)
        service.start()
        window._auto_pm_service = service
    except Exception as exc:
        print("Auto PM Service error:", exc)


def stop_auto_pm(window):
    service = getattr(window, "_auto_pm_service", None)
    if service is not None:
        try:
            service.running = False          # the thread ends after its sleep; never block closing
        except Exception:
            pass
        window._auto_pm_service = None


# ---------------------------------------------------------------------------
# silent updater (same rules as utils/update_client.UpdateWatcher)
# ---------------------------------------------------------------------------

def _frozen():
    return getattr(sys, "frozen", False) or os.environ.get("PM_UPDATE_WATCHER_DEV") == "1"


class CountdownDialog(QDialog):
    def __init__(self, parent, version, on_now):
        super().__init__(parent, Qt.Dialog | Qt.CustomizeWindowHint | Qt.WindowTitleHint)
        self.setWindowTitle("بروزرسانی برنامه")
        self.setModal(False)
        col = QVBoxLayout(self)
        col.setContentsMargins(22, 18, 22, 18)
        title = QLabel(rtl.t(f"نسخه جدید {version} آماده نصب است"))
        title.setObjectName("pageTitle")
        col.addWidget(title)
        self.text = QLabel("")
        self.text.setWordWrap(True)
        col.addWidget(self.text)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        col.addWidget(self.bar)
        now = QPushButton("الان بروزرسانی شود")
        now.setObjectName("primary")
        now.clicked.connect(on_now)
        col.addWidget(now)
        self.total = None
        self.resize(460, 200)

    def closeEvent(self, event):         # cannot be dismissed
        event.ignore()

    def set_remaining(self, seconds):
        seconds = max(0, int(seconds))
        if self.total is None or seconds > self.total:
            self.total = max(seconds, 1)
        m, s = divmod(seconds, 60)
        self.text.setText(rtl.t(f"برنامه تا {m}:{s:02d} دیگر بسته و به‌روزرسانی می‌شود و دوباره باز می‌شود.\n"
                                "لطفاً کار در حال انجام را ذخیره کنید."))
        self.bar.setMaximum(self.total)
        self.bar.setValue(self.total - seconds)


class UpdateWatcher:
    def __init__(self, window):
        from utils import update_client as uc
        self.uc, self.window = uc, window
        self.current = uc.current_version()
        self.dialog = None
        self.version = ""
        self.closing = False
        self.timer = QTimer(window)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.timer.start(self.uc.POLL_MS)
        QTimer.singleShot(1200, self._updated_notice)

    def _tick(self):
        try:
            self._check()
        except Exception as exc:
            print("update watcher:", exc)
        self.timer.setInterval(1000 if self.dialog is not None else self.uc.POLL_MS)

    def _check(self):
        uc = self.uc
        status = uc.read_status()
        state = (status or {}).get("state")
        new = uc._version_tuple((status or {}).get("version"))
        cur = uc._version_tuple(self.current) or (0, 0, 0, 0)
        if state == "installing" and uc.active_update(status, self.current):
            self.version = str(status.get("version"))
            self._close_now()
            return
        if state != "pending" or not new or new <= cur:
            self._drop()
            return
        deadline = uc._parse_utc(status.get("deadline_utc"))
        if deadline is None:
            return
        remaining = (deadline - datetime.now(timezone.utc)).total_seconds()
        if remaining < -uc.STALE_PENDING_SECONDS:
            self._drop()
            return
        self.version = str(status.get("version"))
        if self.dialog is None:
            self.dialog = CountdownDialog(self.window, self.version, self._close_now)
            self.dialog.show()
        self.dialog.set_remaining(remaining)
        self.dialog.raise_()
        if remaining <= 0:
            self._close_now()

    def _drop(self):
        if self.dialog is not None:
            self.dialog.hide()
            self.dialog.deleteLater()
            self.dialog = None

    def _close_now(self):
        if self.closing:
            return
        self.closing = True
        self.uc._start_update_window(self.version)
        os._exit(0)

    def _updated_notice(self):
        uc = self.uc
        status = uc.read_status() or {}
        if status.get("state") != "done" or status.get("version") is None:
            return
        if uc._version_tuple(status.get("version")) != uc._version_tuple(self.current):
            return
        marker_dir = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "GelaDairy" / "PMSystem"
        marker = marker_dir / "last_seen_version.txt"
        try:
            if marker.read_text(encoding="utf-8").strip() == self.current:
                return
        except OSError:
            pass
        try:
            marker_dir.mkdir(parents=True, exist_ok=True)
            marker.write_text(self.current, encoding="utf-8")
        except OSError:
            pass
        Toast(self.window, "سیستم PM به‌روزرسانی شد", [f"نسخه فعلی: {self.current}"], tone="success", timeout_ms=8000)


def start_update_watcher(window):
    if not _frozen():
        return None
    try:
        watcher = UpdateWatcher(window)
        watcher.start()
        window._update_watcher = watcher
        return watcher
    except Exception as exc:
        print("update watcher:", exc)
        return None


def startup_update_check():
    """Before the login window (frozen EXE only): the same check as main.py."""
    if not _frozen():
        return
    try:
        from utils.update_client import run_startup_update_check
        run_startup_update_check()
    except Exception as exc:
        print("start-up update check:", exc)
