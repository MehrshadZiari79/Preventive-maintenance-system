"""
Reports > «شاخص‌های استاندارد» - the same content as views/report_scorecard.py.
Rendering only; the numbers come from database.scorecard_repository.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QProgressBar, QWidget

from qt_app import rtl
from qt_app.widgets import Card, section_title

SUCCESS, SUCCESS_SOFT = "#16A34A", "#EAF7EF"
DANGER, DANGER_SOFT = "#DC2626", "#FDEDED"
ACCENT, ACCENT_SOFT = "#2563EB", "#E8F0FE"
WARNING = "#D97706"

_TONE = {"good": (SUCCESS, SUCCESS_SOFT, "در محدوده مرجع"), "bad": (DANGER, DANGER_SOFT, "خارج از محدوده مرجع"),
         None: (ACCENT, ACCENT_SOFT, "")}
_STATUS_FA = {"PENDING_APPROVAL": "در انتظار تأیید", "PENDING": "آماده شروع", "IN_PROGRESS": "در حال انجام",
              "FINISH_REQUESTED": "درخواست اتمام"}
_DEFINITIONS = (
    "کار برنامه‌ریزی‌شده: سهم PM و بازرسی از کارهای تمام‌شده (بر اساس زمان اتمام).",
    "انطباق PM: سهم کارهای PM که تا مهلت تمام شده‌اند؛ کار باز ِ گذشته از مهلت دیرکرد حساب می‌شود.",
    "دسترس‌پذیری، MTBF: از ساعت کار ثبت‌شده در «ساعت کار ماشین».",
    "MTTR: میانگین زمان شروع تا اتمام تعمیرات اصلاحی/اضطراری تأییدشده.",
    "زمان واکنش: از ثبت دستور کار تا شروع کار.",
    "خرابی تکراری: خرابی دوباره همان تجهیز کمتر از ۳۰ روز بعد از خرابی قبلی.",
    "مقادیر مرجع، اعداد رایج صنعت (SMRP) هستند و فقط برای مقایسه نمایش داده می‌شوند.",
)


def _fa(text):
    try:
        from utils.theme import fa_digits
        return fa_digits(str(text))
    except Exception:
        return str(text)


def _fmt(value, unit):
    if value is None:
        return "—"
    if unit == "%":
        return _fa(f"{value:.1f}") + "٪"
    if unit == "ساعت":
        return _fa(f"{value:,.1f}")
    return _fa(f"{value:,.0f}")


def _target_text(targets, key, unit):
    if key not in targets:
        return ""
    op, ref = targets[key]
    sign = "≥" if op == ">=" else "≤"
    return f"مرجع {sign} {_fa(f'{ref:.0f}')}{'٪' if unit == '%' else ''}"


def _kpi_card(label, value_text, hint, target, tone):
    color, soft, tone_text = _TONE.get(tone, _TONE[None])
    card = Card(accent=color)
    t = QLabel(label)
    t.setStyleSheet("font-weight: bold;")
    t.setWordWrap(True)
    card.layout_.addWidget(t)
    v = QLabel(rtl.t(value_text))
    v.setStyleSheet(f"font-size: 19pt; font-weight: bold; color: {color};")
    card.layout_.addWidget(v)
    h = QLabel(rtl.t(hint or ""))
    h.setObjectName("muted")
    h.setWordWrap(True)
    card.layout_.addWidget(h)
    if target:
        chip = QLabel(rtl.t(f"{target}   {tone_text}".strip()))
        chip.setStyleSheet(f"background: {soft}; color: {color}; padding: 2px 6px; border-radius: 4px;")
        card.layout_.addWidget(chip)
    card.layout_.addStretch(1)
    return card


def _flow(widgets, cols):
    box = QWidget()
    g = QGridLayout(box)
    g.setContentsMargins(0, 0, 0, 0)
    g.setSpacing(12)
    for i, w in enumerate(widgets):
        g.addWidget(w, i // cols, i % cols)
    for c in range(cols):
        g.setColumnStretch(c, 1)
    return box


def _panel(title):
    card = Card()
    if title:
        t = QLabel(title)
        t.setStyleSheet("font-weight: bold;")
        card.layout_.addWidget(t)
    return card


def _bar_rows(layout, rows, color=ACCENT):
    """rows: [(label, count)] -> horizontal bars growing from the right."""
    total = max([c for _l, c in rows] + [1])
    for label, count in rows:
        line = QHBoxLayout()
        lab = QLabel(label)
        lab.setMinimumWidth(130)
        line.addWidget(lab)
        bar = QProgressBar()
        bar.setRange(0, total)
        bar.setValue(int(count or 0))
        bar.setTextVisible(False)
        bar.setFixedHeight(14)
        bar.setStyleSheet(f"QProgressBar {{ border: none; background: #F4F6F9; border-radius: 3px; }}"
                          f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}")
        line.addWidget(bar, 1)
        num = QLabel(_fa(str(count)))
        num.setStyleSheet("font-weight: bold;")
        num.setMinimumWidth(40)
        line.addWidget(num)
        layout.addLayout(line)


def _note(layout, text):
    lab = QLabel(rtl.t(text))
    lab.setObjectName("muted")
    lab.setWordWrap(True)
    layout.addWidget(lab)


def _table(layout, headers, rows, height=6):
    from qt_app.reports import table
    if not rows:
        lab = QLabel("موردی وجود ندارد")
        lab.setObjectName("muted")
        lab.setAlignment(Qt.AlignCenter)
        layout.addWidget(table(headers, [], stretch=0, height=70))
        layout.addWidget(lab)
        return
    layout.addWidget(table(headers, rows, stretch=0, height=50 + 32 * min(len(rows), height)))


def render_scorecard(lay, data):
    """views/report_scorecard.render_scorecard."""
    from utils.date_helpers import to_jalali_date_str
    if not data:
        lab = QLabel("داده‌ای برای نمایش وجود ندارد.")
        lab.setObjectName("muted")
        lab.setAlignment(Qt.AlignCenter)
        lay.addWidget(lab)
        return
    targets = data.get("targets", {})
    status = data.get("status", {})

    lay.addWidget(section_title("📐  شاخص‌های کلیدی نگهداری و تعمیرات"))
    cards = []
    for key, label, value, unit, hint in data.get("kpis", []):
        unit_suffix = " ساعت" if unit == "ساعت" and value is not None else ""
        cards.append(_kpi_card(label, _fmt(value, unit) + unit_suffix, hint, _target_text(targets, key, unit),
                               status.get(key)))
    lay.addWidget(_flow(cards, 4))

    lay.addWidget(section_title("🗂️  کارهای باز و برنامه PM"))
    backlog = data.get("backlog", {})
    b = _panel("سن کارهای باز (روز از ثبت)")
    buckets = backlog.get("buckets", {})
    _bar_rows(b.layout_, [("۰ تا ۷ روز", buckets.get("0-7", 0)), ("۸ تا ۳۰ روز", buckets.get("8-30", 0)),
                          ("۳۱ تا ۹۰ روز", buckets.get("31-90", 0)), ("بیش از ۹۰ روز", buckets.get("90+", 0))],
              color=WARNING)
    _note(b.layout_, f"کل کارهای باز: {_fa(str(backlog.get('total', 0)))}   |   "
                     f"گذشته از مهلت: {_fa(str(backlog.get('overdue', 0)))}")
    by_status = backlog.get("by_status", {})
    _bar_rows(b.layout_, [(_STATUS_FA.get(k, k), by_status.get(k, 0)) for k in _STATUS_FA])
    b.layout_.addStretch(1)
    pm = data.get("pm", {})
    p = _panel("برنامه‌های PM عقب‌افتاده")
    _note(p.layout_, f"برنامه فعال: {_fa(str(pm.get('active', 0)))}   |   "
                     f"عقب‌افتاده: {_fa(str(pm.get('overdue_count', 0)))}   |   "
                     f"سررسید ۱۴ روز آینده: {_fa(str(pm.get('due_14', 0)))}")
    _table(p.layout_, ["برنامه PM", "کد تجهیز", "تجهیز", "سررسید", "روز تأخیر"],
           [[r["title"], r.get("code") or "—", r["equipment"], _fa(to_jalali_date_str(r["next_due"])), _fa(str(r["days_overdue"]))]
            for r in pm.get("overdue", [])], height=7)
    lay.addWidget(_flow([b, p], 2))

    lay.addWidget(section_title("⚠️  تجهیزات پرخرابی (Bad Actors)"))
    a = _panel("بیشترین خرابی در بازه انتخاب‌شده")
    _table(a.layout_, ["کد تجهیز", "تجهیز", "تعداد خرابی", "خرابی تکراری", "ساعت تعمیر", "هزینه ثبت‌شده"],
           [[r.get("code") or "—", r["equipment"], _fa(str(r["failures"])), _fa(str(r["repeats"])), _fa(f"{r['repair_hours']:,.1f}"),
             _fa(f"{r['cost']:,.0f}")] for r in data.get("bad_actors", [])], height=10)
    lay.addWidget(a)

    lay.addWidget(section_title("🔧  قطعات یدکی و درخواست‌های تعمیر"))
    parts = data.get("parts", {})
    s = _panel("قطعات بحرانی (ناموجود یا زیر حداقل)")
    used_value_text = _fa(f"{parts.get('used_value', 0):,.0f}")
    _note(s.layout_, f"ناموجود: {_fa(str(parts.get('stockouts', 0)))}   |   "
                     f"زیر حداقل: {_fa(str(parts.get('below_min', 0)))}   |   "
                     f"ارزش مصرف در بازه: {used_value_text}")
    _table(s.layout_, ["قطعه", "موجودی", "حداقل"],
           [[r["part"], _fa(str(r["stock"])), _fa(str(r["min"]))] for r in parts.get("critical", [])], height=6)
    t = QLabel("پرمصرف‌ترین قطعات (بر اساس ارزش)")
    t.setStyleSheet("font-weight: bold;")
    s.layout_.addWidget(t)
    _table(s.layout_, ["قطعه", "تعداد", "ارزش"],
           [[r["part"], _fa(f"{r['quantity']:,.0f}"), _fa(f"{r['value']:,.0f}")] for r in parts.get("top_used", [])],
           height=5)
    rr = data.get("repair_requests", {})
    r_ = _panel("درخواست‌های تعمیر")
    for label, value in (("ثبت‌شده در بازه", _fa(str(rr.get("in_period", 0)))),
                         ("انجام‌شده از همین بازه", _fa(str(rr.get("done", 0)))),
                         ("باز (کل)", _fa(str(rr.get("open", 0)))),
                         ("میانگین زمان خرابی تا اتمام",
                          (_fmt(rr.get("avg_hours"), "ساعت") + " ساعت") if rr.get("avg_hours") is not None else "—")):
        line = QHBoxLayout()
        lab = QLabel(label)
        lab.setObjectName("muted")
        line.addWidget(lab)
        line.addStretch(1)
        val = QLabel(rtl.t(value))
        val.setStyleSheet("font-weight: bold;")
        line.addWidget(val)
        r_.layout_.addLayout(line)
    r_.layout_.addStretch(1)
    lay.addWidget(_flow([s, r_], 2))

    lay.addWidget(section_title("ℹ️  تعریف شاخص‌ها"))
    d = _panel("")
    for line in _DEFINITIONS:
        _note(d.layout_, "• " + line)
    lay.addWidget(d)
