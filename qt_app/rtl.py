"""
Persian right-to-left for the whole new interface, in one place.

Qt already mirrors the layout (QApplication.setLayoutDirection), but a few
things follow the TEXT instead of the layout, which looked wrong:

* QLineEdit / QSpinBox / editable QComboBox: text that starts with a Latin
  letter or a digit ("admin", "EQ-1001", "2:30") jumped to the LEFT side.
  Now every input is right-aligned, like the current program
  (Tk entries with justify="right").
* QTextEdit / QPlainTextEdit: same, for every line (right-to-left paragraph).
* QLabel / button text that starts with a Latin word but is Persian
  ("PM معوق") was read left-to-right: an RLM mark fixes the reading order.

Install once:  rtl.install(app).  A widget can opt out with
widget.setProperty("ltr", True) (e.g. a password or a code that must stay
left-to-right).
"""

from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractSpinBox, QLabel, QLineEdit,
                               QPlainTextEdit, QStyledItemDelegate, QTextEdit)

RLM = "‏"
RIGHT = Qt.AlignRight | Qt.AlignAbsolute | Qt.AlignVCenter
_PERSIAN = re.compile(r"[؀-ۿ]")
_LATIN = re.compile(r"[A-Za-z]")


def needs_rlm(text: str) -> bool:
    """
    Text that must be read right-to-left but would start left-to-right:
    Persian whose first strong letter is Latin ("PM معوق"), or a value with no
    letters at all ("1404-08-25 14:30") so it reads like in the tables.
    Plain English ("Error E-21 on HMI", "admin") stays left-to-right.
    """
    if not text or text.startswith(RLM):
        return False
    has_persian = bool(_PERSIAN.search(text))
    if not has_persian:
        return not _LATIN.search(text) and " " in text.strip()
    for ch in text:
        if _PERSIAN.match(ch):
            return False
        if _LATIN.match(ch):
            return True
    return False


def t(text) -> str:
    """Text for a label / legend / message: correct Persian reading order."""
    text = "" if text is None else str(text)
    if "\n" in text:
        return "\n".join(t(line) for line in text.split("\n"))
    return RLM + text if needs_rlm(text) else text


def fix_text_edit(edit):
    doc = edit.document()
    option = doc.defaultTextOption()
    option.setTextDirection(Qt.RightToLeft)
    option.setAlignment(Qt.AlignRight | Qt.AlignAbsolute)
    doc.setDefaultTextOption(option)


class CellDelegate(QStyledItemDelegate):
    """Table / list cells: a cell that starts with a Latin word, a bracket or
    a number («[A-PM] بررسی …», «1405-09-09 …», «cip …») was drawn from the
    LEFT; now right-aligned cells stay on the right and read right-to-left."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if option.text:
            option.text = t(option.text)
        align = option.displayAlignment
        horizontal = align & Qt.AlignHorizontal_Mask
        if horizontal != Qt.AlignHCenter and not (align & Qt.AlignAbsolute):
            option.displayAlignment = Qt.AlignRight | Qt.AlignAbsolute | (align & Qt.AlignVertical_Mask
                                                                         or Qt.AlignVCenter)


def fix(widget):
    if widget.property("ltr"):
        return
    if isinstance(widget, QAbstractItemView):
        if type(widget.itemDelegate()) is QStyledItemDelegate:
            widget.setItemDelegate(CellDelegate(widget))
        return
    if isinstance(widget, QLineEdit):
        widget.setAlignment(RIGHT)
    elif isinstance(widget, QAbstractSpinBox):
        widget.setAlignment(RIGHT)
    elif isinstance(widget, (QTextEdit, QPlainTextEdit)):
        fix_text_edit(widget)
    elif isinstance(widget, QLabel):
        align = widget.alignment()
        if not (align & Qt.AlignAbsolute) and (align & Qt.AlignHorizontal_Mask) in (Qt.AlignLeft, Qt.AlignLeading):
            # default «leading» alignment: Qt would put Latin / number text on
            # the LEFT; in this program every label starts on the right
            widget.setAlignment(Qt.AlignRight | Qt.AlignAbsolute | (align & Qt.AlignVertical_Mask))
        if widget.textFormat() != Qt.RichText and needs_rlm(widget.text()):
            widget.setText(t(widget.text()))
    elif isinstance(widget, QAbstractButton):
        if needs_rlm(widget.text()):
            widget.setText(t(widget.text()))


class _Filter(QObject):
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Polish, QEvent.Show):
            try:
                fix(obj)
            except (RuntimeError, TypeError):
                pass
        return False


_filter = None


def install(app):
    global _filter
    app.setLayoutDirection(Qt.RightToLeft)
    if _filter is None:
        _filter = _Filter(app)
        app.installEventFilter(_filter)


# ---------------------------------------------------------------------------
# what people type
# ---------------------------------------------------------------------------

_TO_LATIN = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫٬", "01234567890123456789.,")
_TO_PERSIAN_LETTERS = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ة": "ه"})


def latin_digits(text) -> str:
    return str(text or "").translate(_TO_LATIN)


def search_variants(text) -> list[str]:
    """
    The words to look for: as typed, with Persian letters and with Arabic
    letters (old rows may hold «ي/ك»), digits as Latin. Duplicates removed.
    """
    text = (text or "").strip()
    if not text:
        return []
    base = latin_digits(text).translate(_TO_PERSIAN_LETTERS)
    arabic = base.replace("ی", "ي").replace("ک", "ك")
    persian_digits = base.translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))
    result = []
    for value in (text, base, arabic, persian_digits):
        if value and value not in result:
            result.append(value)
    return result
