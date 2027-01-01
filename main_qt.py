"""
PM System - NEW interface (PySide6), release entry point.

    PM_System.exe              the real server (database/db_secrets.py)
    PM_System.exe --demo       local sample database (testing)

Built by release.bat / build_release_qt.bat with PM_System_Qt.spec
(the old Tk program main.py was removed in v2.5.2).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _message(text):
    """Windows message box without Qt (used when Qt itself cannot be loaded)."""
    try:
        import ctypes
        # MB_ICONERROR | MB_RIGHT | MB_RTLREADING | MB_TOPMOST
        ctypes.windll.user32.MessageBoxW(None, text, "سیستم PM", 0x10 | 0x80000 | 0x100000 | 0x40000)
    except Exception:
        print(text)


def _wait_for_program_files():
    """
    Frozen EXE only.  If PM System is opened while Setup is still copying the
    new files (an automatic update, or a manual install), wait until the Qt
    files are there instead of failing with «shiboken6 ... does not exist».
    """
    if not getattr(sys, "frozen", False):
        return True
    import time
    from pathlib import Path
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent / "_internal"))
    needed = (base / "PySide6", base / "shiboken6")
    waited = False
    for _ in range(90):                      # up to 3 minutes
        if all(p.is_dir() for p in needed):
            if waited:
                time.sleep(5)                # let Setup finish the folder
                return "restart"             # this process listed the old folder: start fresh
            return True
        waited = True
        time.sleep(2)
    return False


def _restart():
    """Start PM_System.exe again as a new program and wait for it."""
    import subprocess
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(("_PYI_", "_MEIPASS", "PYINSTALLER_"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return subprocess.call([sys.executable] + sys.argv[1:], env=env)


def main():
    ready = _wait_for_program_files()
    if ready == "restart":
        return _restart()
    if not ready:
        _message("فایل‌های برنامه کامل نصب نشده‌اند (shiboken6 / PySide6).\n\n"
                 "چند دقیقه صبر کنید و برنامه را دوباره باز کنید. اگر باز هم این پیام آمد، "
                 "فایل نصب آخرین نسخه را از پوشه به‌روزرسانی یک بار دستی اجرا کنید.")
        return 1
    args = sys.argv[1:]
    if "--demo" in args or "--reset-demo" in args:
        args = [a for a in args if a != "--demo"]
    elif "--real" not in args:
        args.append("--real")
    if "--real" in args:
        # same start-up check as main.py: a newer version on the update share
        # is installed first (frozen EXE only)
        from qt_app.services import startup_update_check
        startup_update_check()
    try:
        import PySide6.QtWidgets  # noqa: F401  - fails here, not in the middle of start-up
        from qt_app.app import main as run
    except ImportError as exc:
        _message("سیستم PM باز نشد: فایل‌های Qt برنامه پیدا نشد.\n\n"
                 "چند دقیقه صبر کنید و دوباره باز کنید. اگر درست نشد، فایل نصب آخرین نسخه را "
                 f"یک بار دستی اجرا کنید.\n\n{exc}")
        return 1
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
