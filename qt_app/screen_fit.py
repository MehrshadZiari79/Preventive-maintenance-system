"""
Fit the program to the screen (v2.5.2.3).

* «اندازه نمایش» (🔠 on the top bar): 80 % … 150 %, or «خودکار»: on a small
  screen (less than 1366 x 768 usable) everything is drawn smaller so that
  every page fits; on a very large screen a little bigger. Qt draws the
  whole program at that scale (QT_SCALE_FACTOR, set before Qt starts), so
  a change applies when the program is opened again (offered at once).
* Windows and dialogs never open larger than the screen: a dialog that would
  be taller / wider than the usable screen is made smaller (its contents
  scroll) and moved fully onto the screen; every dialog can be resized with
  the mouse (size grip).
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QObject, QSettings, QTimer

KEY = "ui_scale"
CHOICES = [("خودکار (بر اساس اندازه صفحه‌نمایش)", "auto"), ("۸۰٪", "0.8"), ("۹۰٪", "0.9"),
           ("۱۰۰٪ (عادی)", "1"), ("۱۱۰٪", "1.1"), ("۱۲۵٪", "1.25"), ("۱۵۰٪", "1.5")]
DESIGN_W, DESIGN_H = 1024, 660        # every page fits this (usable, logical pixels; the sidebar folds below 1180)


def _settings():
    return QSettings("GelaDairy", "PMSystemQt")


def chosen() -> str:
    try:
        value = str(_settings().value(KEY, "auto") or "auto")
    except Exception:
        value = "auto"
    return value if value in {v for _t, v in CHOICES} else "auto"


def save_choice(value) -> None:
    _settings().setValue(KEY, str(value))


def _screen_logical_size():
    """(width, height) of the usable primary screen in logical pixels, before Qt
    starts; None when unknown (only Windows is asked)."""
    if not sys.platform.startswith("win"):
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        rect = wintypes.RECT()
        # SPI_GETWORKAREA: the screen without the taskbar
        if not user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return None
        width, height = rect.right - rect.left, rect.bottom - rect.top
        dpi = 96
        try:
            dpi = int(user32.GetDpiForSystem()) or 96
        except Exception:
            pass
        return int(width * 96 / dpi), int(height * 96 / dpi)
    except Exception:
        return None


def auto_factor(size) -> float:
    if not size:
        return 1.0
    width, height = size
    factor = min(width / DESIGN_W, height / DESIGN_H)
    if factor < 1.0:
        return max(0.7, round(factor - 0.005, 2))
    if width >= 2400 and height >= 1300:          # large screen at 100 %
        return 1.15
    return 1.0


def startup_factor() -> float:
    """The scale for this start (call before QApplication is made)."""
    value = chosen()
    if value == "auto":
        return auto_factor(_screen_logical_size())
    try:
        return max(0.6, min(2.0, float(value)))
    except ValueError:
        return 1.0


def apply_before_qt() -> float:
    """Set QT_SCALE_FACTOR for this start (unless set from outside)."""
    if os.environ.get("QT_SCALE_FACTOR"):
        return float(os.environ.get("QT_SCALE_FACTOR") or 1)
    factor = startup_factor()
    if abs(factor - 1.0) > 0.001:
        os.environ["QT_SCALE_FACTOR"] = f"{factor:g}"
    return factor


# ---------------------------------------------------------------------------
# dialogs never larger than the screen
# ---------------------------------------------------------------------------

def fit_window(w):
    """Make a top-level window fit the usable screen and stay on it."""
    try:
        screen = w.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        frame_extra_w = max(0, w.frameGeometry().width() - w.width())
        frame_extra_h = max(0, w.frameGeometry().height() - w.height())
        max_w = area.width() - frame_extra_w - 8
        max_h = area.height() - frame_extra_h - 8
        if max_w <= 100 or max_h <= 100:
            return
        if w.minimumWidth() > max_w or w.minimumHeight() > max_h:
            w.setMinimumSize(min(w.minimumWidth(), max_w), min(w.minimumHeight(), max_h))
        width, height = min(w.width(), max_w), min(w.height(), max_h)
        if (width, height) != (w.width(), w.height()):
            w.resize(width, height)
        g = w.frameGeometry()
        x = min(max(g.left(), area.left()), area.right() - g.width() + 1)
        y = min(max(g.top(), area.top()), area.bottom() - g.height() + 1)
        if (x, y) != (g.left(), g.top()):
            w.move(x, y)
    except RuntimeError:          # closed meanwhile
        pass


class _Fitter(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show:
            try:
                from PySide6.QtWidgets import QDialog, QMessageBox
                if isinstance(obj, QDialog) and obj.isWindow():
                    if not isinstance(obj, QMessageBox) and not obj.isSizeGripEnabled():
                        obj.setSizeGripEnabled(True)
                    QTimer.singleShot(0, lambda w=obj: fit_window(w))
            except Exception:
                pass
        return False


_fitter = None


def install(app):
    global _fitter
    if _fitter is None:
        _fitter = _Fitter(app)
        app.installEventFilter(_fitter)
