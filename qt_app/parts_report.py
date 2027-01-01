"""
«🔩 قطعات مصرفی» tab of «تحلیل و گزارشات» (v2.5.2.4).

Usage of spare parts in work orders over time, by part, by machine and by
department (database/wo_parts.usage_records: the parts recorded at the end
of the work + the older part lists of work orders). The period is the one of
the report page; the date of a use is the work order's finish (else when the
parts were recorded). Excel: summary sheets + every use.
"""

from __future__ import annotations

from collections import defaultdict

from qt_app.forms import info
from qt_app.report_tabs import (ALL, ALL_CATEGORIES, ALL_DEPTS, ALL_LOCATIONS, ALL_TYPES, PlainCombo,
                                SearchCombo, _ReportTab, choice_match)
from PySide6.QtWidgets import QHBoxLayout, QPushButton

KIND = {"PREVENTIVE": "PM", "PM": "PM", "CORRECTIVE": "CM", "EMERGENCY": "EM", "INSPECTION": "بازرسی"}
KINDS = ["PM", "CM", "EM", "بازرسی"]


def _jalali(day):
    from utils.date_helpers import to_jalali_date_str
    return (to_jalali_date_str(day) or "").replace("-", "/") if day else ""


def _month(day):
    j = _jalali(day)
    return j[:7] if j else "بدون تاریخ"


def _qty(value):
    from database.wo_parts import qty_text
    return qty_text(value)


def _part_label(r):
    return f"{r['part_number']} · {r['part_name']}" if r["part_number"] else r["part_name"]


def _machine_label(r):
    return f"{r['code']} · {r['equipment']}" if r["code"] else (r["equipment"] or "بدون تجهیز")


class PartsUsageReportTab(_ReportTab):
    kind = "parts"
    loading_text = "  در حال بارگذاری مصرف قطعات..."

    def filter_spec(self):
        return [("dept", "دپارتمان:", PlainCombo, 0, [ALL_DEPTS]),
                ("category", "دسته تجهیز:", PlainCombo, 0, [ALL_CATEGORIES]),
                ("location", "محل تجهیز:", PlainCombo, 0, [ALL_LOCATIONS]),
                ("machine", "تجهیز:", SearchCombo, 0, [ALL]),
                ("part", "قطعه (کد یا شرح):", SearchCombo, 1, [ALL]),
                ("type", "نوع دستور کار:", PlainCombo, 1, [ALL_TYPES] + KINDS)]

    def _build_toolbar(self):
        from PySide6.QtWidgets import QFrame
        bar = QFrame()
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(12, 6, 12, 6)
        b = QPushButton("📥  خروجی Excel (خلاصه + همه مصرف‌ها)")
        b.setObjectName("success")
        b.clicked.connect(self.export_excel)
        lay.addWidget(b)
        lay.addStretch(1)
        return bar

    # ------------------------------------------------------------- data
    def fetch(self):
        from database.wo_parts import available, usage_records
        return usage_records(), available()

    def set_options(self, result):
        records, ready = result or ([], False)
        self._ready = ready
        self._all_records = records

        def values(fn):
            return sorted({fn(r) for r in records} - {""})
        self.combos["dept"].set_values([ALL_DEPTS] + values(lambda r: r["department"]))
        self.combos["category"].set_values([ALL_CATEGORIES] + values(lambda r: r["category"]))
        self.combos["location"].set_values([ALL_LOCATIONS] + values(lambda r: r["location"]))
        self.combos["machine"].set_values([ALL] + values(_machine_label))
        self.combos["part"].set_values([ALL] + values(_part_label))

    def _reset_values(self):
        defaults = {"dept": ALL_DEPTS, "category": ALL_CATEGORIES, "location": ALL_LOCATIONS, "type": ALL_TYPES}
        for key, w in self.combos.items():
            w.set(defaults.get(key, ALL))

    def apply_filters(self):
        start, end = self.page.dates()
        message = self.page.date_error()
        if message:
            self.show_date_error(message)
            return
        f = {k: w.get() for k, w in self.combos.items()}
        machines, parts = self._options("machine"), self._options("part")
        out = []
        for r in self._all_records:
            d = r["date"].date() if hasattr(r["date"], "date") else r["date"]
            if start and (d is None or d < start):
                continue
            if end and (d is None or d > end):
                continue
            if f["dept"] not in ("", ALL_DEPTS) and r["department"] != f["dept"]:
                continue
            if f["category"] not in ("", ALL_CATEGORIES) and r["category"] != f["category"]:
                continue
            if f["location"] not in ("", ALL_LOCATIONS) and r["location"] != f["location"]:
                continue
            if f["type"] not in ("", ALL_TYPES) and KIND.get(r["wo_type"], r["wo_type"]) != f["type"]:
                continue
            if not choice_match(f["machine"], [_machine_label(r), r["equipment"], r["code"]], machines):
                continue
            if not choice_match(f["part"], [_part_label(r), r["part_name"], r["part_number"]], parts):
                continue
            out.append(r)
        self._records = out
        self._last_state = self._state()
        self.render_summary()

    # ------------------------------------------------------------ summary
    def summaries(self):
        """(by part, by month, by machine, by department) rows of the filtered uses."""
        records = self._records
        by_part = defaultdict(lambda: {"qty": 0.0, "wos": set(), "machines": set(), "last": None})
        by_month = defaultdict(lambda: {"lines": 0, "wos": set(), "parts": set()})
        by_machine = defaultdict(lambda: {"lines": 0, "wos": set(), "parts": set()})
        by_dept = defaultdict(lambda: {"lines": 0, "wos": set(), "parts": set()})
        units = {}
        for r in records:
            key = (r["part_number"], r["part_name"])
            units[key] = r["unit"]
            p = by_part[key]
            p["qty"] += r["quantity"]
            p["wos"].add(r["wo_id"])
            p["machines"].add(r["equipment_id"])
            if r["date"] and (p["last"] is None or r["date"] > p["last"]):
                p["last"] = r["date"]
            for bucket, k in ((by_month, _month(r["date"])), (by_machine, (r["code"], r["equipment"])),
                              (by_dept, r["department"] or "—")):
                b = bucket[k]
                b["lines"] += 1
                b["wos"].add(r["wo_id"])
                b["parts"].add(key)
        parts_rows = [[k[0] or "—", k[1], _qty(v["qty"]), units[k], len(v["wos"]), len(v["machines"]),
                       _jalali(v["last"]) or "—"]
                      for k, v in sorted(by_part.items(), key=lambda kv: (-len(kv[1]["wos"]), -kv[1]["qty"]))]
        month_rows = [[k, v["lines"], len(v["wos"]), len(v["parts"])]
                      for k, v in sorted(by_month.items(), reverse=True)]
        machine_rows = [[k[0] or "—", k[1] or "بدون تجهیز", v["lines"], len(v["wos"]), len(v["parts"])]
                        for k, v in sorted(by_machine.items(), key=lambda kv: -kv[1]["lines"])]
        dept_rows = [[k, v["lines"], len(v["wos"]), len(v["parts"])]
                     for k, v in sorted(by_dept.items(), key=lambda kv: -kv[1]["lines"])]
        return parts_rows, month_rows, machine_rows, dept_rows

    def detail_rows(self):
        from qt_app.data import STATUS_FA
        return [[_jalali(r["date"]) or "—", r["wo_id"], KIND.get(r["wo_type"], r["wo_type"]),
                 STATUS_FA.get(r["wo_status"], r["wo_status"]), r["code"] or "—", r["equipment"] or "—",
                 r["department"] or "—", r["part_number"] or "—", r["part_name"], _qty(r["quantity"]), r["unit"],
                 r["note"] or ""] for r in self._records]

    DETAIL_HEADERS = ["تاریخ", "دستور کار", "نوع", "وضعیت", "کد تجهیز", "تجهیز", "دپارتمان", "کد کالا",
                      "شرح کالا", "مقدار", "واحد", "یادداشت"]

    def render_summary(self):
        lay = self._new_content()
        records = self._records
        if not getattr(self, "_ready", True) and not records:
            from database.wo_parts import NOT_READY
            self._meta(lay, NOT_READY)
        parts_rows, month_rows, machine_rows, dept_rows = self.summaries()
        self._kpis(lay, [
            ("ثبت مصرف", f"{len(records):,}", "ردیف قطعه در دستور کارها", "#2563EB"),
            ("دستور کار", f"{len({r['wo_id'] for r in records}):,}", "دارای قطعه مصرفی", "#16A34A"),
            ("اقلام مختلف", f"{len(parts_rows):,}", "قطعه / کالای متفاوت", "#7C3AED"),
            ("تجهیزات", f"{len(machine_rows):,}", "دستگاه با قطعه مصرفی", "#D97706"),
        ])
        self._meta(lay, "تاریخ هر مصرف = زمان اتمام دستور کار (اگر نبود، زمان ثبت قطعه). "
                        "موجودی انبار در این برنامه نگه داشته نمی‌شود؛ فقط مصرف ثبت است.")
        self._summary_grid(lay, [
            ("پرمصرف‌ترین اقلام", ["کد کالا", "شرح", "مقدار", "واحد", "دستور کار", "تجهیز", "آخرین مصرف"],
             parts_rows[:200], 1),
            ("مصرف به تفکیک ماه", ["ماه", "ثبت مصرف", "دستور کار", "اقلام"], month_rows),
            ("مصرف به تفکیک تجهیز", ["کد تجهیز", "تجهیز", "ثبت مصرف", "دستور کار", "اقلام"], machine_rows[:200], 1),
            ("مصرف به تفکیک دپارتمان", ["دپارتمان", "ثبت مصرف", "دستور کار", "اقلام"], dept_rows),
        ])
        self._detail(lay, "همه مصرف‌ها (دوبار کلیک: جزئیات دستور کار)", self.DETAIL_HEADERS, self.detail_rows())
        self._hook_detail(lay)
        lay.addStretch(1)
        self.status.setText(f"  {len(records):,} ثبت مصرف از {len(self._all_records):,}")

    def _hook_detail(self, lay):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QTableWidget
        tables = lay.parentWidget().findChildren(QTableWidget) if lay.parentWidget() else []
        if not tables:
            return
        tw = tables[-1]

        def open_wo(index):
            item = tw.item(index.row(), 0)
            if item is None:
                return
            r = self._records[int(item.data(Qt.UserRole))]
            from qt_app.report_details import show_work_order
            show_work_order(self, int(r["wo_id"]))
        tw.doubleClicked.connect(open_wo)

    def filter_summary(self):
        f = {k: w.get() for k, w in self.combos.items()}
        start, end = self.page.dates()
        parts = [f"بازه: {_jalali(start) or '—'} تا {_jalali(end) or '—'}"]
        names = {"dept": "دپارتمان", "category": "دسته تجهیز", "location": "محل تجهیز", "machine": "تجهیز",
                 "part": "قطعه", "type": "نوع"}
        for key, label in names.items():
            v = f.get(key)
            if v and v not in (ALL, ALL_DEPTS, ALL_CATEGORIES, ALL_LOCATIONS, ALL_TYPES):
                parts.append(f"{label}: {v}")
        return " | ".join(parts)

    # ----------------------------------------------------------- output
    def export_excel(self):
        if not self._records:
            info(self, "در این بازه و با این فیلترها مصرفی ثبت نشده است.")
            return
        path = self._ask_path("ذخیره خروجی Excel مصرف قطعات", "PartsUsage", ".xlsx")
        if not path:
            return
        sheets = list(zip(("اقلام", "ماهانه", "تجهیزات", "دپارتمان"), self.summaries()))
        heads = {"اقلام": ["کد کالا", "شرح کالا", "مقدار", "واحد", "دستور کار", "تجهیز", "آخرین مصرف"],
                 "ماهانه": ["ماه", "ثبت مصرف", "دستور کار", "اقلام"],
                 "تجهیزات": ["کد تجهیز", "تجهیز", "ثبت مصرف", "دستور کار", "اقلام"],
                 "دپارتمان": ["دپارتمان", "ثبت مصرف", "دستور کار", "اقلام"]}
        detail = self.detail_rows()
        title = "گزارش مصرف قطعات یدکی در دستور کارها"
        note = self.filter_summary()

        def write(out):
            write_parts_excel(out, title, note, [(n, heads[n], rows) for n, rows in sheets]
                              + [("همه مصرف‌ها", self.DETAIL_HEADERS, detail)])
        self._run_output("خروجی Excel مصرف قطعات", write,
                         lambda: info(self, f"خروجی Excel ذخیره شد:\n{path}", "موفق"),
                         lambda msg: info(self, f"خروجی ساخته نشد:\n{msg}"), path)

    def export_detailed_excel(self):
        self.export_excel()

    def export_pdf(self):
        self.export_excel()


def write_parts_excel(path, title, note, sheets):
    """sheets: [(name, headers, rows)] - right-to-left, header row, widths."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="CBD5E1")
    for name, headers, rows in sheets:
        ws = wb.create_sheet(name[:31])
        ws.sheet_view.rightToLeft = True
        ws.cell(1, 1, title).font = Font(name="Tahoma", bold=True, size=13)
        ws.cell(2, 1, note).font = Font(name="Tahoma", size=9, color="64748B")
        for c, h in enumerate(headers, 1):
            cell = ws.cell(4, c, h)
            cell.font = Font(name="Tahoma", bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1A2A44")
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        for r, row in enumerate(rows, 5):
            for c, value in enumerate(row, 1):
                if isinstance(value, str):
                    try:
                        if value and value.replace(",", "").replace(".", "", 1).isdigit():
                            value = float(value.replace(",", "")) if "." in value else int(value.replace(",", ""))
                    except ValueError:
                        pass
                cell = ws.cell(r, c, value)
                cell.font = Font(name="Tahoma", size=10)
                cell.alignment = Alignment(horizontal="right", vertical="center")
                cell.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        for c, h in enumerate(headers, 1):
            width = max([len(str(h))] + [len(str(row[c - 1])) for row in rows[:500] if c - 1 < len(row)])
            ws.column_dimensions[get_column_letter(c)].width = min(60, max(9, width + 3))
        ws.freeze_panes = "A5"
        if rows:
            ws.auto_filter.ref = f"A4:{get_column_letter(len(headers))}{4 + len(rows)}"
    wb.save(path)
    return path
