"""
Start the new interface.

    python -m qt_app.app            local demo database (testing at home)
    python -m qt_app.app --real     the real server (database/db_secrets.py)
    python -m qt_app.app --reset-demo   rebuild the demo database
"""

from __future__ import annotations

import os
import sys


def main(argv=None):
    from qt_app import bootstrap
    argv = list(sys.argv[1:] if argv is None else argv)
    selftest = "--selftest" in argv
    argv = [a for a in argv if a != "--selftest"]
    mode = bootstrap.setup(argv)

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    if not selftest:
        try:                                         # «اندازه نمایش» (qt_app/screen_fit.py)
            from qt_app import screen_fit
            screen_fit.apply_before_qt()
        except Exception as exc:
            print("display size:", exc)
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QFont, QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("PM System")
    from qt_app import rtl
    rtl.install(app)                                 # whole program right-to-left (qt_app/rtl.py)
    from qt_app import screen_fit
    screen_fit.install(app)                          # dialogs never larger than the screen
    font = QFont()
    from qt_app import theme
    font.setFamilies(theme.FONT_FAMILIES)
    font.setPointSizeF(10)
    app.setFont(font)
    app.setStyle("Fusion")
    icon = bootstrap.ROOT / "gela-logo.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    try:
        from utils.error_log import install
        install()
    except Exception:
        pass

    settings = QSettings("GelaDairy", "PMSystemQt")
    dark = str(settings.value("dark", "false")).lower() == "true"
    app.setStyleSheet(theme.stylesheet(theme.DARK if dark else theme.LIGHT))

    from qt_app.login import LoginWindow
    from qt_app.main_window import MainWindow
    if selftest:
        return _selftest(app, mode)
    windows = {}

    def show_login():
        login = LoginWindow(mode)
        windows["login"] = login
        login.logged_in.connect(show_main)
        login.show()

    def show_main():
        main = MainWindow(mode, dark=str(settings.value("dark", "false")).lower() == "true")
        windows["main"] = main
        main.logged_out.connect(show_login)
        main.showMaximized()
        windows.pop("login").close()

    show_login()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())


def _selftest(app, mode):
    """
    build_release_qt.bat runs «PM_System.exe --demo --selftest» after the build:
    every page is opened once on the sample database, then the program exits
    with 0 (all good) or 1.  The result is written to %TEMP%\\pm_qt_selftest.txt.
    """
    import tempfile
    import traceback
    from pathlib import Path
    from PySide6.QtCore import QTimer
    report = Path(tempfile.gettempdir()) / "pm_qt_selftest.txt"
    lines, errors = [], []
    old_hook = sys.excepthook
    sys.excepthook = lambda t, v, tb: errors.append("".join(traceback.format_exception(t, v, tb)))
    try:
        from auth.auth_manager import AuthManager
        from database.db import SessionLocal, init_db
        from database.models import User
        init_db()
        session = SessionLocal()
        try:
            user = session.query(User).filter(User.role == "admin", User.is_active == True).first()  # noqa: E712
            session.expunge(user)
        finally:
            session.close()
        AuthManager._current_user = user
        from qt_app.main_window import MainWindow
        MainWindow.background = False       # no updater / auto PM during the check
        window = MainWindow(mode)
        window.show()
        keys = list(window.nav_keys)

        def step(i=0):
            if i < len(keys):
                try:
                    window.show_page(keys[i])
                    page = window.pages.get(keys[i])
                    tabs = getattr(page, "tabs", None)
                    if keys[i] == "reports" and tabs is not None:
                        for t in range(tabs.count()):     # every report tab once
                            tabs.setCurrentIndex(t)
                            app.processEvents()
                        tabs.setCurrentIndex(0)
                    lines.append(f"ok  {keys[i]}")
                except Exception:
                    errors.append(traceback.format_exc())
                QTimer.singleShot(1500, lambda: step(i + 1))
                return
            window._logging_out = True
            window.close()
            app.quit()

        QTimer.singleShot(500, step)
        app.exec()
    except Exception:
        errors.append(traceback.format_exc())
    finally:
        sys.excepthook = old_hook
    text = "\n".join(lines + (["", "ERRORS:"] + errors if errors else ["", "ALL OK"]))
    try:
        report.write_text(text, encoding="utf-8")
    except OSError:
        pass
    print(text)
    return 1 if errors else 0
