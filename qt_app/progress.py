"""
Wait window with «انصراف» for work that can take time.

    run_task(parent, title, fn, *args)          -> ("done", result) / ("failed", message) / ("cancelled", None)
    save_file(parent, title, writer, path)      -> True when the file was saved
    run_steps(parent, title, items, step)       -> (results, stopped)

The work runs in the background (the window stays responsive). «انصراف»:

* run_task / save_file: the program stops waiting at once. A file is
  written to a temporary name next to the chosen one and renamed only when it
  is complete, so a cancelled export never leaves a file (the temporary file
  is removed as soon as the background work ends). Reading data is simply
  dropped.
* run_steps (the same action on many rows - delete, start, approve ...):
  stops after the row in progress. A change in the database cannot be taken
  back half-way, so the rows already done stay done; the caller says which.
"""

from __future__ import annotations

import os
import time
import uuid

from PySide6.QtCore import QEventLoop, QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout)

from qt_app import rtl


class TaskDialog(QDialog):
    """Modal wait window: what is being done, a moving bar (or «۳ از ۲۰»),
    the time passed and a cancel button."""

    def __init__(self, parent, title, message=None, cancel_text="✖ انصراف", total=None, cancellable=True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.ApplicationModal)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.cancelled = False
        self.finished_ok = False
        self._started = time.monotonic()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 16)
        lay.setSpacing(10)
        head = QLabel(rtl.t(title))
        head.setStyleSheet("font-weight: bold; font-size: 12pt;")
        head.setWordWrap(True)
        lay.addWidget(head)
        self.message = QLabel(rtl.t(message or "لطفاً صبر کنید؛ این کار ممکن است کمی طول بکشد."))
        self.message.setObjectName("muted")
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        self.bar = QProgressBar()
        self.bar.setTextVisible(total is not None)
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(0)
            self.bar.setFormat(rtl.t(f"0 از {total:,}"))
        else:
            self.bar.setRange(0, 0)          # moving bar
        lay.addWidget(self.bar)
        bottom = QHBoxLayout()
        self.clock = QLabel("")
        self.clock.setObjectName("muted")
        bottom.addWidget(self.clock, 1)
        self.cancel_b = QPushButton(cancel_text)
        self.cancel_b.setObjectName("danger")
        self.cancel_b.clicked.connect(self._cancel)
        bottom.addWidget(self.cancel_b)
        self.cancel_b.setVisible(cancellable)
        self.cancellable = cancellable
        lay.addLayout(bottom)
        self.setMinimumWidth(420)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(500)
        self._tick()

    def _tick(self):
        sec = int(time.monotonic() - self._started)
        self.clock.setText(rtl.t(f"⏱ {sec // 60:02d}:{sec % 60:02d}"))

    def step(self, done, total, text=None):
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)
        self.bar.setTextVisible(True)
        self.bar.setFormat(rtl.t(f"{done:,} از {total:,}"))
        if text:
            self.message.setText(rtl.t(text))

    def _cancel(self):
        if self.cancelled:
            return
        self.cancelled = True
        self.cancel_b.setEnabled(False)
        self.cancel_b.setText("در حال توقف…")
        self.done_cancel()

    def done_cancel(self):
        """Close at once (run_task); run_steps overrides to wait for the row in progress."""
        super().reject()

    def reject(self):             # Esc / the window's ✕ = «انصراف»
        if self.cancellable:
            self._cancel()

    def finish(self):
        self.finished_ok = True
        self._timer.stop()
        self.accept()


QUIET_SECONDS = 0.4      # work that ends sooner shows no window (only the wait cursor)


def _wait(dlg, is_done):
    """Wait for the background work: a short wait with the wait cursor (user
    input is held back), then the window until the work ends or «انصراف»."""
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        start = time.monotonic()
        while not is_done() and time.monotonic() - start < QUIET_SECONDS:
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 30)
            time.sleep(0.01)
    finally:
        QApplication.restoreOverrideCursor()
    if is_done():
        dlg.deleteLater()
        return
    loop = QEventLoop()
    dlg.finished.connect(loop.quit)
    dlg.show()
    dlg.raise_()
    if dlg.isVisible():
        loop.exec()
    dlg.hide()
    dlg.deleteLater()


def run_task(parent, title, fn, *args, message=None, on_late_result=None, cancellable=True):
    """
    Run fn(*args) in the background behind a wait window with «انصراف».
    Returns ("done", result), ("failed", message) or ("cancelled", None).
    on_late_result(result_or_None) is called when the background work ends
    after «انصراف» (to remove what it left, like a temporary file).
    cancellable=False: work that must not be left half-way shows the window
    without «انصراف».
    """
    from qt_app.widgets import run_async
    dlg = TaskDialog(parent, title, message, cancellable=cancellable)
    outcome = {"status": None, "value": None}

    def done(result):
        if dlg.cancelled:
            if on_late_result:
                on_late_result(result)
            return
        outcome.update(status="done", value=result)
        dlg.finish()

    def failed(msg):
        if dlg.cancelled:
            if on_late_result:
                on_late_result(None)
            return
        outcome.update(status="failed", value=msg)
        dlg.finish()

    run_async(fn, *args, on_done=done, on_fail=failed)
    _wait(dlg, lambda: outcome["status"] is not None or dlg.cancelled)
    if outcome["status"] is None:
        return "cancelled", None
    return outcome["status"], outcome["value"]


def _temp_path(path):
    folder, name = os.path.split(os.path.abspath(path))
    root, ext = os.path.splitext(name)
    return os.path.join(folder, f"~{root}.{uuid.uuid4().hex[:8]}.part{ext}")


def _remove(path):
    try:
        if path and os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def save_file(parent, title, writer, path, message=None, on_error=None):
    """
    writer(file_path) builds the file (Excel / PDF ...). It runs in the
    background and writes a temporary file next to `path`; that file becomes
    `path` only when it is complete. Returns True when the file was saved;
    False after «انصراف» (nothing is left behind) or an error (shown here,
    or given to on_error(message) when it is set).
    """
    from qt_app.forms import error
    tmp = _temp_path(path)

    def job():
        writer(tmp)
        if not os.path.exists(tmp):
            raise RuntimeError("فایل ساخته نشد.")
        return tmp

    status, value = run_task(parent, title, job,
                             message=message or "فایل در حال ساخته شدن است. با «انصراف» فایلی ذخیره نمی‌شود.",
                             on_late_result=lambda _r: _remove(tmp))
    if status == "cancelled":
        _remove(tmp)
        return False
    if status == "failed":
        _remove(tmp)                      # (the background worker logged the error)
        if on_error:
            on_error(value)
        else:
            error(parent, f"خروجی ساخته نشد:\n{value}")
        return False
    try:
        os.replace(tmp, path)
    except PermissionError:
        _remove(tmp)
        error(parent, "فایل مقصد باز است یا اجازه‌ی نوشتن ندارد (مثلاً در Excel باز است).\n"
                      "آن را ببندید و دوباره امتحان کنید.\n\n" + path)
        return False
    except OSError as exc:
        _remove(tmp)
        error(parent, f"فایل ذخیره نشد:\n{exc}")
        return False
    return True


class _StepSignals(QObject):
    progress = Signal(int, int, str)
    done = Signal(object, bool)


class _StepDialog(TaskDialog):
    def done_cancel(self):
        # wait for the row in progress; the loop ends after it
        self.message.setText(rtl.t("بعد از تمام شدن ردیفی که در حال انجام است، کار متوقف می‌شود…"))


def run_steps(parent, title, items, step, describe=None, message=None):
    """
    step(item) for every item in the background, with «۳ از ۲۰» and «توقف».
    «توقف» stops after the item in progress (what is done stays done).
    Returns (results, stopped): results = [(item, value_or_exception)] for the
    items that ran (an exception of one item does not stop the others).
    """
    from PySide6.QtCore import QRunnable, QThreadPool
    items = list(items)
    if not items:
        return [], False
    dlg = _StepDialog(parent, title, message or "لطفاً صبر کنید…", cancel_text="⏹ توقف", total=len(items))
    signals = _StepSignals()
    state = {"results": None, "stopped": False}

    class _Loop(QRunnable):
        def run(self_inner):
            results = []
            stopped = False
            for n, item in enumerate(items):
                if dlg.cancelled:
                    stopped = True
                    break
                label = describe(item) if describe else ""
                signals.progress.emit(n, len(items), label)
                try:
                    results.append((item, step(item)))
                except Exception as exc:          # noqa: BLE001 - reported per item
                    try:
                        from utils.error_log import log_error
                        log_error(f"qt bulk {title}", exc)
                    except Exception:
                        pass
                    results.append((item, exc))
            signals.done.emit(results, stopped)

    def progress(n, total, label):
        dlg.step(n, total, f"در حال انجام: {label}" if label else None)

    def finished(results, stopped):
        state.update(results=results, stopped=stopped)
        dlg.step(len(results), len(items))
        dlg.finish()

    signals.progress.connect(progress)
    signals.done.connect(finished)
    loop = _Loop()
    loop.setAutoDelete(True)
    _keep.add(signals)
    QThreadPool.globalInstance().start(loop)
    _wait(dlg, lambda: state["results"] is not None)
    if state["results"] is None:          # closed some other way: wait for the loop to report
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            while state["results"] is None:
                QApplication.processEvents(QEventLoop.ExcludeUserInputEvents, 30)
                time.sleep(0.02)
        finally:
            QApplication.restoreOverrideCursor()
    _keep.discard(signals)
    return state["results"], state["stopped"] or dlg.cancelled and len(state["results"]) < len(items)


_keep = set()


def bulk(parent, title, items, step, describe=None):
    """
    The same action on many rows (delete / start / approve ...): run_steps
    with step(item) -> (ok, message) (or a bool; None = skipped). Returns (outcomes, left):
    outcomes = [(item, ok, message)] for the rows that ran, left = how many
    rows were not reached because of «توقف».
    """
    items = list(items)
    results, _stopped = run_steps(parent, title, items, step, describe=describe)
    outcomes = []
    for item, value in results:
        if isinstance(value, Exception):
            outcomes.append((item, False, str(value).splitlines()[0] if str(value) else "خطا"))
        elif value is None:                       # skipped by the step (it says why)
            outcomes.append((item, False, None))
        elif isinstance(value, tuple):
            outcomes.append((item, bool(value[0]), value[1] if len(value) > 1 else ""))
        else:
            outcomes.append((item, bool(value), ""))
    return outcomes, len(items) - len(results)


def stop_note(left):
    """The line added to a bulk report after «توقف»."""
    return f"⏹ کار با «توقف» متوقف شد؛ {left:,} مورد باقی‌مانده انجام نشد." if left else ""
