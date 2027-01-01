"""
Reports > equipment double-click: «گزارش تفصیلی» of one equipment and the
work order detail window - views/reports_view.py _open_equipment_detail and
_show_work_order_detail, with the same fields and the same calculations.
"""

from __future__ import annotations

import datetime as dt
import json

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from qt_app import rtl
from qt_app.widgets import Card, section_title

ACCENT_ROSE = "#DC2626"
ACCENT_AMBER = "#D97706"
SUCCESS = "#16A34A"
NAVY = "#1A2A44"


def _wo_text(wo):
    """reports_view._wo_text: problem description + «شرح اقدامات»."""
    try:
        from database.work_order_finish import full_description
        return full_description(wo)
    except Exception:
        return getattr(wo, "description", "") or ""


def _info_grid(pairs, columns=2):
    box = QWidget()
    g = QGridLayout(box)
    g.setContentsMargins(4, 4, 4, 4)
    g.setHorizontalSpacing(14)
    g.setVerticalSpacing(6)
    for i, (label, value) in enumerate(pairs):
        r, c = divmod(i, columns)
        lab = QLabel(label)
        lab.setStyleSheet("font-weight: bold; color: #5F6368;")
        val = QLabel(rtl.t("—" if value in (None, "") else str(value)))
        val.setWordWrap(True)
        val.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(lab, r, c * 2)
        g.addWidget(val, r, c * 2 + 1)
    for c in range(columns * 2):
        g.setColumnStretch(c, 1 if c % 2 else 0)
    return box


def _scroll(widget):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.NoFrame)
    area.setWidget(widget)
    return area


def _parts_describe(wo, rows):
    try:
        from database.wo_parts import describe
        return describe(wo.parts_used, rows, separator="، ")
    except Exception:
        return wo.parts_used or ""


def _text_card(lay, title, content):
    card = Card()
    card.layout_.addWidget(section_title(title))
    text = QPlainTextEdit(content or "—")
    text.setReadOnly(True)
    text.setMaximumHeight(110)
    card.layout_.addWidget(text)
    lay.addWidget(card)


def _personnel_text(people, empty):
    names = []
    for person in people or []:
        code = getattr(person, "personnel_code", "") or ""
        name = getattr(person, "full_name", "") or ""
        if code and name:
            names.append(f"{code} - {name}")
        elif name:
            names.append(name)
    return "، ".join(names) if names else empty


class EquipmentReportDialog(QDialog):
    """ReportsView._open_equipment_detail."""

    def __init__(self, parent, equipment_id, start, end):
        super().__init__(parent)
        from database.db import SessionLocal
        from database.equipment_repository import EquipmentRepository
        from database.report_repository import ReportRepository
        from qt_app.reports import STATUS_FA, WO_STATUS_FA, WO_TYPE_FA, bar_chart, pie_chart, table
        from utils.date_helpers import to_jalali_date_str
        eq_data = EquipmentRepository(SessionLocal).get_equipment_by_id(equipment_id)
        if not eq_data:
            raise LookupError(equipment_id)
        self.setWindowTitle(f"گزارش تفصیلی — {eq_data['name']}")
        self.setSizeGripEnabled(True)
        from qt_app.equipment_file import fit_to_screen
        fit_to_screen(self, 1100, 780)
        col = QVBoxLayout(self)
        head = QLabel(f"⚙️  {eq_data['name']}   |   کد: {eq_data.get('code') or '—'}")
        head.setObjectName("popupHead")
        head.setStyleSheet(f"background: {NAVY}; color: white; font-size: 14pt; font-weight: bold; padding: 12px;")
        col.addWidget(head)
        tabs = QTabWidget()
        col.addWidget(tabs, 1)

        # ---- اطلاعات و عملکرد
        main = QWidget()
        lay = QVBoxLayout(main)
        lay.setSpacing(12)
        inst_raw = eq_data.get("installation_date")
        inst = "—"
        if inst_raw:
            try:
                d = dt.datetime.strptime(inst_raw, "%Y-%m-%d") if isinstance(inst_raw, str) else inst_raw
                inst = to_jalali_date_str(d)
            except Exception:
                inst = "—"
        card = Card()
        card.layout_.addWidget(section_title("📋  مشخصات اصلی"))
        card.layout_.addWidget(_info_grid([
            ("کد تجهیز:", eq_data.get("code", "—")), ("نام تجهیز:", eq_data.get("name", "—")),
            ("دسته‌بندی:", eq_data.get("category", "—")), ("سازنده:", eq_data.get("manufacturer", "—")),
            ("مدل:", eq_data.get("model", "—")), ("شماره سریال:", eq_data.get("serial_number", "—")),
            ("موقعیت:", eq_data.get("location", "—")), ("تاریخ نصب:", inst),
            ("وضعیت:", STATUS_FA.get(eq_data.get("status", ""), eq_data.get("status", "—"))),
            ("وزن:", eq_data.get("weight") or "—")]))
        lay.addWidget(card)
        for title, key in (("🔧  مشخصات فنی", "specifications"), ("📝  یادداشت‌ها", "notes")):
            card = Card()
            card.layout_.addWidget(section_title(title))
            text = QLabel(rtl.t(str(eq_data.get(key, "—"))))
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextSelectableByMouse)
            card.layout_.addWidget(text)
            lay.addWidget(card)
        report = ReportRepository(SessionLocal).get_equipment_report(equipment_id, start, end)
        if report:
            total_cost = self._total_cost(equipment_id, start, end)
            card = Card()
            card.layout_.addWidget(section_title("📊  شاخص‌های عملکردی"))
            card.layout_.addWidget(_info_grid([
                ("کل دستورات کار:", report.get("total_work_orders", 0)),
                ("تکمیل شده:", report.get("completed_work_orders", 0)),
                ("PM:", report.get("pm_work_orders", 0)), ("CM:", report.get("cm_work_orders", 0)),
                ("میانگین زمان تعمیر (h):", f"{report.get('avg_repair_time_hours', 0):.2f}"),
                ("کل زمان توقف (h):", f"{report.get('total_downtime_hours', 0):.2f}"),
                ("انطباق PM٪:", f"{report.get('pm_compliance_rate', 0):.1f}"),
                ("MTBF (h):", f"{report.get('mtbf_hours', 0):.2f}"),
                ("MTTR (h):", f"{report.get('mttr_hours', 0):.2f}"),
                ("تعداد خرابی:", report.get("failure_count", 0)),
                ("هزینه کل (ریال):", f"{total_cost:,.0f}")]))
            lay.addWidget(card)
        lay.addStretch(1)
        tabs.addTab(_scroll(main), "اطلاعات و عملکرد")

        # ---- نمودارها
        charts = QWidget()
        cl = QHBoxLayout(charts)
        if report:
            pm = report.get("pm_work_orders", 0)
            cm = report.get("cm_work_orders", 0)
            em = self._em_count(equipment_id, start, end)
            pie = pie_chart(["PM", "CM", "EM"], [pm, cm, em], [SUCCESS, ACCENT_ROSE, ACCENT_AMBER],
                            title="توزیع دستورات کار") if pm + cm + em > 0 else None
            cl.addWidget(pie if pie is not None else self._no_data(
                f"PM: {pm}   CM: {cm}   EM: {em}" if pm + cm + em > 0 else ""))
            values = [report.get("mtbf_hours", 0), report.get("mttr_hours", 0), report.get("total_downtime_hours", 0)]
            bars = bar_chart(["MTBF", "MTTR", "Downtime"], [("ساعت", values, NAVY)], height=320,
                             title="شاخص‌های کلیدی (ساعت)", y_title="ساعت", value_labels=True)
            cl.addWidget(bars if bars is not None else self._no_data(
                f"MTBF {values[0]:.1f}   MTTR {values[1]:.1f}   Downtime {values[2]:.1f}"))
        else:
            cl.addWidget(self._no_data())
        tabs.addTab(charts, "نمودارها")

        # ---- یادداشت دستورکارها
        notes = QWidget()
        nl = QVBoxLayout(notes)
        nl.addWidget(section_title("📝  یادداشت دستورکارها"))
        from database.work_order_repository import WorkOrderRepository
        try:
            work_orders = [wo for wo in WorkOrderRepository(SessionLocal).get_all() if wo.equipment_id == equipment_id]
        except Exception:
            work_orders = []
        try:
            from database.work_order_finish import attach
            attach(work_orders)
        except Exception:
            pass
        try:
            from database.wo_parts import parts_map
            parts_rows = parts_map([wo.id for wo in work_orders])
        except Exception:
            parts_rows = {}
        rows = []
        for wo in work_orders:
            if getattr(wo, "created_at", None):
                date_str, time_str = to_jalali_date_str(wo.created_at), wo.created_at.strftime("%H:%M:%S")
            else:
                date_str = time_str = "—"
            rows.append([wo.id, wo.title, getattr(getattr(wo, "department", None), "name", None) or "—",
                         WO_TYPE_FA.get(getattr(wo.type, "name", ""), getattr(wo.type, "name", "—")),
                         WO_STATUS_FA.get(getattr(wo.status, "name", ""), getattr(wo.status, "name", "—")),
                         date_str, time_str, _personnel_text(getattr(wo, "completers", []) or [], "—"),
                         wo.operator_notes or "—", _wo_text(wo) or "—",
                         _parts_describe(wo, parts_rows.get(wo.id)) or "—"])
        self._wo_ids = [r[0] for r in rows]
        tw = table(["شناسه", "عنوان", "دپارتمان", "نوع", "وضعیت", "تاریخ", "زمان", "پرسنل انجام‌دهنده",
                    "یادداشت اپراتور", "توضیحات تعمیر", "قطعات مصرفی"], rows, stretch=None, height=420, sortable=True)
        tw.doubleClicked.connect(lambda idx: self._open_work_order(tw, idx))
        nl.addWidget(tw, 1)
        tabs.addTab(notes, "یادداشت دستورکارها")

        close = QPushButton("✕  بستن")
        close.setObjectName("danger")
        close.clicked.connect(self.accept)
        full = QPushButton("📂  پرونده کامل تجهیز (عکس، پیوست، PM، سوابق)")
        full.clicked.connect(lambda: self._open_file(equipment_id))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(full)
        row.addWidget(close)
        row.addStretch(1)
        col.addLayout(row)

    def _open_file(self, equipment_id):
        from qt_app.equipment_file import open_equipment_file
        open_equipment_file(self, equipment_id)

    @staticmethod
    def _no_data(text=""):
        lab = QLabel(text or "داده‌ای وجود ندارد")
        lab.setObjectName("muted")
        lab.setAlignment(Qt.AlignCenter)
        return lab

    @staticmethod
    def _total_cost(equipment_id, start, end):
        """The same sum as the current program (parts at today's price,
        50 per hour of work, plus the manual cost)."""
        from database.db import SessionLocal
        from database.spare_parts_repository import SparePartsRepository
        from database.work_order_repository import WorkOrderRepository
        total_cost = 0.0
        sp_repo = SparePartsRepository(SessionLocal)
        for wo in WorkOrderRepository(SessionLocal).get_all():
            if wo.equipment_id != equipment_id:
                continue
            if start and wo.created_at and wo.created_at.date() < start:
                continue
            if end and wo.created_at and wo.created_at.date() > end:
                continue
            if wo.parts_used:
                try:
                    for item in json.loads(wo.parts_used):
                        part = sp_repo.get_by_id(item.get("part_id"))
                        if part:
                            total_cost += float(part.unit_price or 0) * float(item.get("quantity", 0) or 0)
                except Exception:
                    pass
            if wo.start_time and wo.end_time:
                total_cost += (wo.end_time - wo.start_time).total_seconds() / 3600 * 50
            total_cost += float(wo.manual_cost or 0)
        return total_cost

    @staticmethod
    def _em_count(equipment_id, start, end):
        from sqlalchemy import func
        from database.db import SessionLocal
        from database.work_order import WorkOrder, WorkOrderType
        session = SessionLocal()
        try:
            q = session.query(func.count(WorkOrder.id)).filter(WorkOrder.equipment_id == equipment_id,
                                                                WorkOrder.type == WorkOrderType.EMERGENCY)
            if start:
                q = q.filter(WorkOrder.created_at >= start)
            if end:
                q = q.filter(WorkOrder.created_at < end + dt.timedelta(days=1))
            return q.scalar() or 0
        finally:
            session.close()

    def _open_work_order(self, tw, index):
        item = tw.item(index.row(), 0)
        if item is None:
            return
        wo_id = self._wo_ids[int(item.data(Qt.UserRole))]
        show_work_order(self, wo_id)


def show_work_order(parent, wo_id):
    """ReportsView._show_work_order_detail."""
    from database.db import SessionLocal
    from database.work_order_repository import WorkOrderRepository
    from qt_app.forms import error
    from qt_app.reports import WO_STATUS_FA, WO_TYPE_FA
    from utils.date_helpers import to_jalali_datetime_str
    wo = WorkOrderRepository(SessionLocal).get_by_id(wo_id)
    if not wo:
        error(parent, "دستور کار یافت نشد.")
        return
    dlg = QDialog(parent)
    dlg.setWindowTitle(f"دستور کار #{wo.id}")
    dlg.setSizeGripEnabled(True)
    from qt_app.equipment_file import fit_to_screen
    fit_to_screen(dlg, 850, 720)
    col = QVBoxLayout(dlg)
    head = QLabel(f"📋  دستور کار #{wo.id}")
    head.setStyleSheet(f"background: {NAVY}; color: white; font-size: 13pt; font-weight: bold; padding: 10px;")
    col.addWidget(head)
    body = QWidget()
    lay = QVBoxLayout(body)
    lay.setSpacing(10)
    scheduled = "—"
    if wo.scheduled_date:
        try:
            scheduled = to_jalali_datetime_str(wo.scheduled_date)
        except Exception:
            scheduled = str(wo.scheduled_date)
    pairs = [("شناسه:", wo.id), ("عنوان:", wo.title or "—"), ("تجهیز:", wo.equipment.name if wo.equipment else "—"),
             ("کد تجهیز:", (wo.equipment.code or "—") if wo.equipment else "—"),
             ("دپارتمان:", wo.department.name if wo.department else "—"),
             ("نوع:", WO_TYPE_FA.get(getattr(wo.type, "name", ""), getattr(wo.type, "name", "—"))),
             ("اولویت:", getattr(wo.priority, "name", "—")),
             ("وضعیت:", WO_STATUS_FA.get(getattr(wo.status, "name", ""), getattr(wo.status, "name", "—"))),
             ("تاریخ برنامه:", scheduled), ("شروع:", to_jalali_datetime_str(wo.start_time)),
             ("پایان:", to_jalali_datetime_str(wo.end_time)),
             ("پرسنل انجام‌دهنده:", _personnel_text(getattr(wo, "completers", []) or [], "انتخاب نشده"))]
    legacy = getattr(getattr(wo, "technician", None), "full_name", None)
    if legacy:
        pairs.append(("کاربر فنی قدیمی:", legacy))
    card = Card()
    card.layout_.addWidget(section_title("📋  اطلاعات اصلی"))
    card.layout_.addWidget(_info_grid(pairs, columns=1))
    lay.addWidget(card)
    card = Card()
    card.layout_.addWidget(section_title("💰  هزینه‌ها"))
    card.layout_.addWidget(_info_grid([("هزینه دستی (ریال):", f"{wo.manual_cost:,.0f}" if wo.manual_cost else "0"),
                                       ("توضیح هزینه:", wo.cost_description or "—")], columns=1))
    lay.addWidget(card)
    if wo.delay_minutes or wo.delay_reason:
        card = Card()
        card.layout_.addWidget(section_title("⏱️  تأخیر"))
        card.layout_.addWidget(_info_grid([("دقیقه تأخیر:", wo.delay_minutes or 0),
                                           ("علت تأخیر:", wo.delay_reason or "—")], columns=1))
        lay.addWidget(card)
    _text_card(lay, "👤  یادداشت اپراتور", wo.operator_notes)
    _text_card(lay, "🔧  توضیحات تعمیر", _wo_text(wo))
    from qt_app.data import _parts_text
    _text_card(lay, "🔩  قطعات مصرفی", _parts_text(wo))
    lay.addStretch(1)
    col.addWidget(_scroll(body), 1)
    close = QPushButton("✕  بستن")
    close.setObjectName("danger")
    close.clicked.connect(dlg.accept)
    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(close)
    row.addStretch(1)
    col.addLayout(row)
    dlg.exec()
