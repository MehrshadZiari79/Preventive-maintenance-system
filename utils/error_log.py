# utils/error_log.py
"""
Error log.

1. Local file, as before:
       %LOCALAPPDATA%\\GelaDairy\\PMSystem\\error.log  (kept below ~512 KB)
2. From v2.4.9 also a short copy in the database, so the admin sees the errors
   of every computer in the program («مدیریت کاربران» → «🧯 گزارش خطاها»):
       settings.key = "error_log:<computer name>"   JSON, last 30 errors
   No new table.  Written in the background, at most once every 5 seconds per
   computer; the same error is not repeated.  Any failure here is ignored.
3. install(root) catches the errors nobody else catches: Tk button and
   callback errors (the «Exception in Tkinter callback» text), thread errors
   and errors at start-up.  The program keeps running exactly as before; the
   error is only recorded.
"""

import datetime
import os
import socket
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

_MAX_BYTES = 512 * 1024
REMOTE_PREFIX = "error_log:"
REMOTE_KEEP = 30
_REMOTE_MIN_SECONDS = 5.0
_TRACE_CHARS = 4000

_pending = []
_lock = threading.Lock()
_last_write = 0.0
_writer_running = False
_recent = {}            # signature -> time, to drop repeats


def log_path() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "GelaDairy" / "PMSystem" / "error.log"


def computer_name() -> str:
    return (os.environ.get("COMPUTERNAME") or socket.gethostname() or "?")[:60]


def _format(exc):
    if exc is None:
        return ""
    return "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))


def log_error(context, exc=None, remote=True):
    """Append one entry (with traceback when `exc` is given). Never raises."""
    print(context, exc if exc is not None else "")
    trace = _format(exc)
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > _MAX_BYTES:
            path.replace(path.with_name("error.old.log"))
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.datetime.now():%Y-%m-%d %H:%M:%S}  {context}")
            if exc is not None:
                fh.write(f": {exc!r}\n")
                fh.write(trace)
            fh.write("\n")
    except Exception:
        pass
    if remote:
        _queue_remote(context, exc, trace)


# ---------------------------------------------------------------------------
# copy in the database
# ---------------------------------------------------------------------------

def _current_user():
    try:
        from auth.auth_manager import AuthManager
        user = AuthManager.get_current_user()
        return getattr(user, "full_name", None) or getattr(user, "username", "") or ""
    except Exception:
        return ""


def _version():
    try:
        from utils.update_client import current_version
        return str(current_version())
    except Exception:
        return ""


def _queue_remote(context, exc, trace):
    try:
        error = f"{type(exc).__name__}: {exc}" if exc is not None else ""
        signature = f"{context}|{error}"[:300]
        now = time.time()
        with _lock:
            if now - _recent.get(signature, 0) < 600:     # same error: once per 10 minutes
                return
            _recent[signature] = now
            _pending.append({
                "time": datetime.datetime.now().replace(microsecond=0).isoformat(),
                "user": _current_user(),
                "version": _version(),
                "context": str(context)[:300],
                "error": error[:500],
                "trace": trace[-_TRACE_CHARS:],
            })
            del _pending[:-REMOTE_KEEP]
        _start_writer()
    except Exception:
        pass


def _start_writer():
    global _writer_running
    with _lock:
        if _writer_running:
            return
        _writer_running = True
    threading.Thread(target=_writer, name="PM-Error-Report", daemon=True).start()


def _writer():
    global _writer_running, _last_write
    try:
        wait = _REMOTE_MIN_SECONDS - (time.time() - _last_write)
        if wait > 0:
            time.sleep(wait)
        with _lock:
            items = list(_pending)
            _pending.clear()
        if items:
            _write_remote(items)
            _last_write = time.time()
    except Exception:
        pass
    finally:
        with _lock:
            _writer_running = False
            again = bool(_pending)
        if again:
            _start_writer()


def _write_remote(items):
    import json
    from database.db import SessionLocal
    from database.models import Settings
    session = SessionLocal()
    try:
        key = REMOTE_PREFIX + computer_name()
        row = session.query(Settings).filter(Settings.key == key).first()
        try:
            old = json.loads(row.value) if row and row.value else []
        except ValueError:
            old = []
        entries = (old if isinstance(old, list) else []) + items
        value = json.dumps(entries[-REMOTE_KEEP:], ensure_ascii=False)
        if row is None:
            session.add(Settings(key=key, value=value))
        else:
            row.value = value
        session.commit()
    except Exception as exc:
        session.rollback()
        log_error("error report not saved in the database", exc, remote=False)
    finally:
        session.close()


def read_reports(session_factory=None):
    """All computers' reports, newest first: list of dicts with "computer"."""
    import json
    from database.models import Settings
    if session_factory is None:
        from database.db import SessionLocal as session_factory
    session = session_factory()
    try:
        rows = session.query(Settings.key, Settings.value).filter(
            Settings.key.like(REMOTE_PREFIX + "%")).all()
    finally:
        session.close()
    result = []
    for key, value in rows:
        try:
            entries = json.loads(value or "[]")
        except ValueError:
            continue
        for entry in entries if isinstance(entries, list) else []:
            if isinstance(entry, dict):
                result.append(dict(entry, computer=key[len(REMOTE_PREFIX):]))
    result.sort(key=lambda e: e.get("time") or "", reverse=True)
    return result


def clear_reports(session_factory=None):
    from database.models import Settings
    if session_factory is None:
        from database.db import SessionLocal as session_factory
    session = session_factory()
    try:
        session.query(Settings).filter(Settings.key.like(REMOTE_PREFIX + "%")).delete(
            synchronize_session=False)
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ---------------------------------------------------------------------------
# catch what nobody else catches
# ---------------------------------------------------------------------------

def install(root=None):
    """Record uncaught errors (Tk callbacks, threads, start-up). Idempotent."""
    if root is not None and not getattr(root, "_gela_error_log", False):
        try:
            def report(exc_type, exc, tb):
                if exc is not None and exc.__traceback__ is None:
                    exc = exc.with_traceback(tb)
                # Tk's own text in the console, exactly as before
                traceback.print_exception(exc_type, exc, tb)
                log_error("Exception in Tkinter callback", exc)
            root.report_callback_exception = report
            root._gela_error_log = True
        except Exception:
            pass

    if getattr(sys, "_gela_error_log", False):
        return
    sys._gela_error_log = True
    previous_hook = sys.excepthook

    def excepthook(exc_type, exc, tb):
        if not issubclass(exc_type, KeyboardInterrupt):
            log_error("Uncaught error", exc)
        previous_hook(exc_type, exc, tb)

    sys.excepthook = excepthook

    previous_thread_hook = getattr(threading, "excepthook", None)

    def thread_hook(args):
        if args.exc_type is not SystemExit:
            name = getattr(args.thread, "name", "") or "thread"
            log_error(f"Error in background task {name}", args.exc_value)
        if previous_thread_hook is not None:
            previous_thread_hook(args)

    threading.excepthook = thread_hook
