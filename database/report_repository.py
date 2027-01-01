# database/report_repository.py
"""
PM System - Report Repository
=============================

REPORTING WORKFLOW
------------------

The application now distinguishes between:

    User
        Application/login account.

    Department
        Responsible maintenance department selected when a Work Order
        or PM is created.

    Personnel
        Actual maintenance worker who performed the work.

New Work Order workflow:

    Work Order
        equipment
        department
        scheduled date/time

Completion workflow:

    Work Order
        department
            ->
        Personnel belonging to that department
            ->
        completed_by_personnel_id
            ->
        finish request
            ->
        manager approval

IMPORTANT
---------
The legacy User/technician fields are intentionally NOT deleted.

Historical Work Orders may still contain:
    technician_id
    User-based technician assignments

New reports should use:
    completed_by_personnel_id

This repository does not perform migrations.
"""


from datetime import (
    datetime,
    timedelta,
)

from sqlalchemy import (
    func,
    and_,
    case,
    text,
)


# case(): SQLAlchemy 1.4+/2.x take the WHEN tuples positionally; 2.x rejects
# the old list form that v2.3 used (every KPI query raised ArgumentError).
# Keep working on 1.3 too, just in case the build environment is older.
import sqlalchemy as _sa
from sqlalchemy import case as _sa_case

if tuple(int(x) for x in _sa.__version__.split(".")[:2]) < (1, 4):
    def case(*whens, **kw):
        return _sa_case(list(whens), **kw)
else:
    case = _sa_case

from sqlalchemy.orm import (
    joinedload,
)

from database.work_order import (
    WorkOrder,
    WorkOrderStatus,
    WorkOrderType,
)

from database.models import (
    Equipment,
    Personnel,
    SparePart,
    SparePartTransaction,
    Inspection,
    InspectionResult,
    InspectionCheckpoint,
    ProductionLog,
)
from utils.date_helpers import tehran_now  # Iranian (Asia/Tehran) clock


# A work order counts as finished when it was approved, or (older records)
# completed under the previous workflow. v2.3 counted APPROVED only in most
# KPIs but APPROVED+COMPLETED in personnel performance.
DONE_STATUSES = [WorkOrderStatus.APPROVED, WorkOrderStatus.COMPLETED]


# Statuses whose end_time is final for schedule/PM compliance.
_FINISHED_FOR_COMPLIANCE = DONE_STATUSES + [WorkOrderStatus.FINISH_REQUESTED]
_OPEN_STATUSES = [
    WorkOrderStatus.PENDING_APPROVAL,
    WorkOrderStatus.PENDING,
    WorkOrderStatus.IN_PROGRESS,
]


def _compliance_outcome(wo, now):
    """
    'on_time', 'late' or None (not due yet / not applicable).

    * explicit deadline: finishing any time on the deadline DAY is on time
      (v2.3 compared with the deadline's 00:00 and marked same-day work late)
    * otherwise scheduled date + allowed days (مدت مجاز, days) of the PM
      schedule, at least 1 day (v2.3 used 0 days when the field was empty)
    * work that is still open after its deadline counts as LATE
      (v2.3 ignored it, so overdue PMs made compliance look better)
    """
    scheduled = wo.scheduled_date
    if scheduled is None:
        return None
    if wo.deadline is not None:
        deadline_day = wo.deadline.date() if hasattr(wo.deadline, "date") else wo.deadline
        limit = datetime.combine(deadline_day, datetime.min.time()) + timedelta(days=1)
    else:
        days = 0
        if wo.schedule_id and getattr(wo, "schedule", None) is not None:
            try:
                days = int(getattr(wo.schedule, "estimated_duration", 0) or 0)
            except (TypeError, ValueError):
                days = 0
        limit = scheduled + timedelta(days=max(1, days))

    end = wo.end_time if wo.status in _FINISHED_FOR_COMPLIANCE else None
    if end is not None:
        return "on_time" if end <= limit else "late"
    if wo.status in _OPEN_STATUSES and now > limit:
        return "late"
    return None


class ReportRepository:

    def __init__(
        self,
        session_factory,
    ):
        self.Session = session_factory

    # =========================================================================
    # DATE HELPERS
    # =========================================================================

    @staticmethod
    def _apply_created_date_filter(
        query,
        start_date=None,
        end_date=None,
        field=None,
    ):
        """
        Apply a safe date range.

        end_date is treated as the beginning of the next day when it is a
        datetime/date value. This prevents records later on the selected
        end date from being accidentally excluded.
        """

        if field is None:
            field = WorkOrder.created_at

        if start_date is not None:
            query = query.filter(
                field >= start_date
            )

        if end_date is not None:

            try:

                end_exclusive = (
                    end_date
                    + timedelta(days=1)
                )

            except Exception:

                end_exclusive = end_date

            query = query.filter(
                field < end_exclusive
            )

        return query

    # =========================================================================
    # KPI SUMMARY
    # =========================================================================

    def get_kpi_summary(
        self,
        start_date=None,
        end_date=None,
    ):
        """
        Dashboard / report KPIs (rules: database/report_engine.py).

        Counts skip REJECTED work orders (their «(اصلاحی)» copy continues the
        same job); overdue = open work past its deadline day; average
        completion time = repair time; PM compliance judges a corrective copy
        by the first work order's dates.
        """
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            now = tehran_now()
            total = completed = pending = in_progress = open_total = 0
            pm_total = cm_total = emergency_total = overdue = 0
            repair = []
            on_time_pm = judged_pm = 0
            for r in data.all_rows:
                if engine.in_period(r.created_at, data.start, data.end) and r.status != engine.REJECTED:
                    total += 1
                    if r.status in engine.DONE:
                        completed += 1
                        hours = data.own_repair_minutes(r)
                        if hours is not None:
                            repair.append(hours / 60.0)
                    elif r.status == WorkOrderStatus.PENDING:
                        pending += 1
                    elif r.status == WorkOrderStatus.IN_PROGRESS:
                        in_progress += 1
                    if r.status in engine.OPEN + (WorkOrderStatus.FINISH_REQUESTED,):
                        open_total += 1
                    if r.type in engine.PM_TYPES:
                        pm_total += 1
                    elif r.type == WorkOrderType.CORRECTIVE:
                        cm_total += 1
                    elif r.type == WorkOrderType.EMERGENCY:
                        emergency_total += 1
                    if data.is_overdue(r, now):
                        overdue += 1
                if r.type in engine.PM_TYPES and engine.in_period(
                        data.root(r).created_at or r.created_at, data.start, data.end):
                    outcome = data.compliance(r, now)
                    if outcome is not None:
                        judged_pm += 1
                        on_time_pm += outcome == "on_time"

            eq_stats = (
                session.query(
                    func.count(Equipment.id).label("total_eq"),
                    func.sum(case((Equipment.status == "operational", 1), else_=0)).label("operational"),
                ).one()
            )

            return {
                "total_work_orders": total,
                "completed_work_orders": completed,
                "pending_work_orders": pending,
                "in_progress_work_orders": in_progress,
                "emergency_work_orders": emergency_total,
                "overdue_work_orders": overdue,
                "total_equipment": eq_stats.total_eq or 0,
                "operational_equipment": eq_stats.operational or 0,
                "avg_completion_time_hours": round(sum(repair) / len(repair), 2) if repair else 0,
                "pm_compliance_rate": round(on_time_pm * 100.0 / judged_pm, 2) if judged_pm else 0,
                "cm_work_orders": cm_total,
                "open_work_orders": open_total,
                "pm_work_orders": pm_total,
            }

        finally:

            session.close()

    # =========================================================================
    # BACKLOG
    # =========================================================================

    def get_backlog_analysis(
        self,
        start_date=None,
        end_date=None,
    ):
        """Open work (created in the period); overdue = past its deadline day."""
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            now = tehran_now()
            pending = in_progress = overdue = 0
            for r in data.all_rows:
                if not engine.in_period(r.created_at, data.start, data.end):
                    continue
                if r.status == WorkOrderStatus.PENDING:
                    pending += 1
                elif r.status == WorkOrderStatus.IN_PROGRESS:
                    in_progress += 1
                if r.status in (WorkOrderStatus.PENDING, WorkOrderStatus.IN_PROGRESS) and data.is_overdue(r, now):
                    overdue += 1
            return {
                "pending": pending,
                "in_progress": in_progress,
                "overdue": overdue,
                "total_backlog": pending + in_progress,
            }

        finally:

            session.close()

    # =========================================================================
    # DELAY SUMMARY
    # =========================================================================

    def get_delay_summary(
        self,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    func.coalesce(
                        func.sum(
                            WorkOrder.delay_minutes
                        ),
                        0,
                    ).label(
                        "total_minutes"
                    ),

                    func.count(
                        WorkOrder.id
                    ).label(
                        "delayed_count"
                    ),
                )
                .filter(
                    WorkOrder.delay_minutes > 0
                )
            )

            query = (
                self._apply_created_date_filter(
                    query,
                    start_date,
                    end_date,
                )
            )

            row = query.one()

            return {
                "total_minutes":
                    int(
                        row.total_minutes
                        or 0
                    ),

                "delayed_count":
                    int(
                        row.delayed_count
                        or 0
                    ),
            }

        finally:

            session.close()

    # =========================================================================
    # REJECTION
    # =========================================================================

    def get_rejection_percentage(
        self,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            total_q = (
                session.query(
                    func.count(
                        WorkOrder.id
                    )
                )
                .filter(
                    WorkOrder.status.in_(
                        [
                            WorkOrderStatus.APPROVED,
                            WorkOrderStatus.COMPLETED,
                            WorkOrderStatus.REJECTED,
                        ]
                    )
                )
            )

            rejected_q = (
                session.query(
                    func.count(
                        WorkOrder.id
                    )
                )
                .filter(
                    WorkOrder.status
                    == WorkOrderStatus.REJECTED
                )
            )

            total_q = (
                self._apply_created_date_filter(
                    total_q,
                    start_date,
                    end_date,
                )
            )

            rejected_q = (
                self._apply_created_date_filter(
                    rejected_q,
                    start_date,
                    end_date,
                )
            )

            total = (
                total_q.scalar()
                or 0
            )

            rejected = (
                rejected_q.scalar()
                or 0
            )

            pct = (
                (
                    rejected
                    / total
                )
                * 100
                if total > 0
                else 0.0
            )

            return {
                "total": total,
                "rejected": rejected,
                "percentage": pct,
            }

        finally:

            session.close()

    # =========================================================================
    # EQUIPMENT REPORT
    # =========================================================================

    def get_equipment_report(
        self,
        equipment_id: int,
        start_date=None,
        end_date=None,
    ):
        """One equipment (Reports > equipment details); same rules as the table."""
        from database import report_engine as engine

        session = self.Session()

        try:
            eq = session.query(Equipment).filter(Equipment.id == equipment_id).first()
            if not eq:
                return {}
            data = engine.Data(session, start_date, end_date, equipment_id=equipment_id)
            m = engine.equipment_metrics(data, [equipment_id]).get(equipment_id, {})
            failures = int(m.get("failure_count", 0))
            repair_total = float(m.get("repair_hours_total", 0.0))
            return {
                "equipment_id": eq.id,
                "equipment_name": eq.name,
                "equipment_status": eq.status,
                "total_work_orders": m.get("total_work_orders", 0),
                "completed_work_orders": m.get("completed_work_orders", 0),
                "pm_work_orders": m.get("pm_work_orders", 0),
                "cm_work_orders": m.get("cm_work_orders", 0),
                "avg_repair_time_hours": round(float(m.get("mttr_hours", 0.0)), 2),
                # machine downtime from the shift sheet (unplanned stops)
                "total_downtime_hours": round(float(m.get("downtime_hours", 0.0)), 2),
                "avg_downtime_hours": round(repair_total / failures, 2) if failures else 0,
                "pm_compliance_rate": round(float(m.get("pm_compliance_rate", 0.0)), 2),
                "mtbf_hours": round(float(m.get("mtbf_hours", 0.0)), 2),
                "mttr_hours": round(float(m.get("mttr_hours", 0.0)), 2),
                "failure_count": failures,
            }

        finally:

            session.close()

    # =========================================================================
    # EQUIPMENT PM COMPLIANCE
    # =========================================================================

    def _get_equipment_pm_compliance(
        self,
        session,
        equipment_id,
        start_date=None,
        end_date=None,
    ):

        query = (
            session.query(
                WorkOrder
            )
            .options(
                joinedload(
                    WorkOrder.schedule
                )
            )
            .filter(
                WorkOrder.equipment_id
                == equipment_id,

                WorkOrder.type.in_(
                    [
                        WorkOrderType.PREVENTIVE,
                        WorkOrderType.PM,
                    ]
                ),

                WorkOrder.status.in_(DONE_STATUSES),

                WorkOrder.scheduled_date.isnot(
                    None
                ),

                WorkOrder.end_time.isnot(
                    None
                ),
            )
        )

        query = (
            self._apply_created_date_filter(
                query,
                start_date,
                end_date,
            )
        )

        rows = query.all()

        if not rows:
            return 0.0

        on_time = 0

        for wo in rows:

            scheduled = (
                wo.scheduled_date
            )

            if wo.deadline:

                deadline = (
                    wo.deadline
                )

            elif (
                wo.schedule_id
                and wo.schedule
            ):

                duration_days = int(
                    getattr(
                        wo.schedule,
                        "estimated_duration",
                        0,
                    )
                    or 0
                )

                deadline = (
                    scheduled
                    + timedelta(
                        days=duration_days
                    )
                )

            else:

                deadline = (
                    scheduled
                    + timedelta(
                        days=1
                    )
                )

            if wo.end_time <= deadline:
                on_time += 1

        return (
            on_time
            / len(rows)
            * 100
        )

    # =========================================================================
    # MTBF
    # =========================================================================

    def get_mtbf(
        self,
        equipment_id=None,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    Equipment
                )
            )

            if equipment_id:

                query = query.filter(
                    Equipment.id
                    == equipment_id
                )

            results = []

            for eq in query.all():

                failures_query = (
                    session.query(
                        func.count(
                            WorkOrder.id
                        )
                    )
                    .filter(
                        WorkOrder.equipment_id
                        == eq.id,

                        WorkOrder.type.in_(
                            [
                                WorkOrderType.CORRECTIVE,
                                WorkOrderType.EMERGENCY,
                            ]
                        ),

                        WorkOrder.status != WorkOrderStatus.REJECTED,  # every reported failure counts (MTBF)
                    )
                )

                failures_query = (
                    self._apply_created_date_filter(
                        failures_query,
                        start_date,
                        end_date,
                    )
                )

                failure_count = (
                    failures_query.scalar()
                    or 0
                )

                operating_hours = (
                    self._get_operating_hours(
                        session,
                        eq.id,
                        start_date,
                        end_date,
                    )
                )

                mtbf = (
                    (
                        operating_hours
                        / failure_count
                    )
                    if failure_count > 0
                    else operating_hours
                )

                results.append(
                    {
                        "equipment_id":
                            eq.id,

                        "equipment_name":
                            eq.name,

                        "mtbf_hours":
                            round(
                                float(
                                    mtbf
                                    or 0
                                ),
                                2,
                            ),

                        "failure_count":
                            int(
                                failure_count
                            ),
                    }
                )

            return results

        finally:

            session.close()

    # =========================================================================
    # MTTR
    # =========================================================================

    def get_mttr(
        self,
        equipment_id=None,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    Equipment
                )
            )

            if equipment_id:

                query = query.filter(
                    Equipment.id
                    == equipment_id
                )

            results = []

            for eq in query.all():

                repair_query = (
                    session.query(
                        func.avg(
                            func.datediff(
                                text("second"),
                                WorkOrder.start_time,
                                WorkOrder.end_time,
                            )
                            / 3600.0
                        )
                    )
                    .filter(
                        WorkOrder.equipment_id
                        == eq.id,

                        WorkOrder.type.in_(
                            [
                                WorkOrderType.CORRECTIVE,
                                WorkOrderType.EMERGENCY,
                            ]
                        ),

                        WorkOrder.status.in_(DONE_STATUSES),

                        WorkOrder.start_time.isnot(
                            None
                        ),

                        WorkOrder.end_time.isnot(
                            None
                        ),
                    )
                )

                repair_query = (
                    self._apply_created_date_filter(
                        repair_query,
                        start_date,
                        end_date,
                    )
                )

                avg_hours = (
                    repair_query.scalar()
                    or 0
                )

                count_query = (
                    session.query(
                        func.count(
                            WorkOrder.id
                        )
                    )
                    .filter(
                        WorkOrder.equipment_id
                        == eq.id,

                        WorkOrder.type.in_(
                            [
                                WorkOrderType.CORRECTIVE,
                                WorkOrderType.EMERGENCY,
                            ]
                        ),

                        WorkOrder.status.in_(DONE_STATUSES),

                        WorkOrder.start_time.isnot(
                            None
                        ),

                        WorkOrder.end_time.isnot(
                            None
                        ),
                    )
                )

                count_query = (
                    self._apply_created_date_filter(
                        count_query,
                        start_date,
                        end_date,
                    )
                )

                cnt = (
                    count_query.scalar()
                    or 0
                )

                results.append(
                    {
                        "equipment_id":
                            eq.id,

                        "equipment_name":
                            eq.name,

                        "mttr_hours":
                            round(
                                float(
                                    avg_hours
                                    or 0
                                ),
                                2,
                            ),

                        "repair_count":
                            int(cnt),
                    }
                )

            return results

        finally:

            session.close()

    # =========================================================================
    # OEE
    # =========================================================================

    def get_oee_metrics(
        self,
        equipment_id=None,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    Equipment
                )
            )

            if equipment_id:

                query = query.filter(
                    Equipment.id
                    == equipment_id
                )

            results = []

            for eq in query.all():

                planned_hours = (
                    self._get_planned_hours(
                        session,
                        eq.id,
                        start_date,
                        end_date,
                    )
                )

                downtime_seconds = (
                    self._get_downtime_internal(
                        session,
                        eq.id,
                        start_date,
                        end_date,
                    )
                )

                downtime_hours = (
                    downtime_seconds
                    / 3600.0
                )

                availability = (
                    (
                        (
                            planned_hours
                            - downtime_hours
                        )
                        / planned_hours
                    )
                    * 100
                    if planned_hours > 0
                    else 0
                )

                # Preserve existing application assumption.
                performance = 95.0

                quality = (
                    self._get_inspection_pass_rate(
                        session,
                        eq.id,
                        start_date,
                        end_date,
                    )
                )

                oee = (
                    availability
                    * performance
                    * quality
                    / 10000
                )

                results.append(
                    {
                        "equipment_id":
                            eq.id,

                        "equipment_name":
                            eq.name,

                        "availability":
                            round(
                                availability,
                                2,
                            ),

                        "performance":
                            round(
                                performance,
                                2,
                            ),

                        "quality":
                            round(
                                quality,
                                2,
                            ),

                        "oee":
                            round(
                                oee,
                                2,
                            ),
                    }
                )

            return results

        finally:

            session.close()

    # =========================================================================
    # PM / CM RATIO
    # =========================================================================

    def get_pm_cm_ratio(
        self,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    func.sum(
                        case(
                             
                                (
                                    WorkOrder.type.in_(
                                        [
                                            WorkOrderType.PREVENTIVE,
                                            WorkOrderType.PM,
                                        ]
                                    ),
                                    1,
                                )
                             ,
                            else_=0,
                        )
                    ).label(
                        "pm"
                    ),

                    func.sum(
                        case(
                             
                                (
                                    WorkOrder.type
                                    == WorkOrderType.CORRECTIVE,
                                    1,
                                )
                             ,
                            else_=0,
                        )
                    ).label(
                        "cm"
                    ),

                    func.sum(
                        case(
                             
                                (
                                    WorkOrder.type
                                    == WorkOrderType.EMERGENCY,
                                    1,
                                )
                             ,
                            else_=0,
                        )
                    ).label(
                        "emergency"
                    ),
                )
                .filter(
                    WorkOrder.status.in_(DONE_STATUSES)
                )
            )

            query = (
                self._apply_created_date_filter(
                    query,
                    start_date,
                    end_date,
                )
            )

            row = query.one()

            pm = (
                row.pm
                or 0
            )

            cm = (
                row.cm
                or 0
            )

            emergency = (
                row.emergency
                or 0
            )

            ratio = (
                (
                    pm
                    / cm
                )
                if cm > 0
                else float(pm)
            )

            return {
                "preventive_count":
                    pm,

                "corrective_count":
                    cm,

                "emergency_count":
                    emergency,

                "ratio":
                    round(
                        ratio,
                        2,
                    ),

                "total":
                    pm
                    + cm
                    + emergency,
            }

        finally:

            session.close()

    # =========================================================================
    # SCHEDULE COMPLIANCE
    # =========================================================================

    def get_schedule_compliance(
        self,
        start_date=None,
        end_date=None,
        pm_only=False,
    ):
        """
        Work whose (first) scheduled date is in the period: finished by the
        deadline vs. finished late or still open after it.  A corrective copy
        is judged by the first work order's dates.  pm_only: PM work only.
        """
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            now = tehran_now()
            on_time = late = overdue_open = 0
            for r in data.all_rows:
                if pm_only and r.type not in engine.PM_TYPES:
                    continue
                if not data.scheduled_in_period(r):
                    continue
                outcome = data.compliance(r, now)
                if outcome == "on_time":
                    on_time += 1
                elif outcome == "late":
                    late += 1
                    if r.status in engine.OPEN:
                        overdue_open += 1
            total = on_time + late
            rate = on_time / total * 100 if total > 0 else 0
            return {
                "on_time": on_time,
                "late": late,
                "overdue_open": overdue_open,
                "total_tasks": total,
                "compliance_rate": round(rate, 1),
            }

        finally:
            session.close()

    # =========================================================================
    # COST ANALYSIS
    # =========================================================================

    def get_cost_analysis(
        self,
        start_date=None,
        end_date=None,
    ):
        """
        Cost per work order type: manual cost + spare parts + labour (hours x
        department rate).  Finished and rejected work orders (both are money
        spent), by creation date.
        """
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            rows = [
                r for r in data.all_rows
                if (r.status in engine.DONE or r.status == engine.REJECTED)
                and engine.in_period(r.created_at, data.start, data.end)
            ]
            costs = data.costs(rows)
            by_type = {}
            for r in rows:
                type_name = r.type.name if hasattr(r.type, "name") else str(r.type)
                item = by_type.setdefault(type_name, {"part": 0.0, "labor": 0.0, "manual": 0.0})
                c = costs.get(r.id, {})
                item["part"] += c.get("parts", 0.0)
                item["labor"] += c.get("labor", 0.0)
                item["manual"] += c.get("manual", 0.0)

            breakdown = []
            total_cost = 0.0
            for type_name, item in by_type.items():
                cost = item["part"] + item["labor"] + item["manual"]
                breakdown.append({
                    "type": type_name,
                    "total_cost": round(cost, 2),
                    "part_cost": round(item["part"], 2),
                    "labor_cost": round(item["labor"], 2),
                    "manual_cost": round(item["manual"], 2),
                })
                total_cost += cost
            for item in breakdown:
                item["percentage"] = round(item["total_cost"] / total_cost * 100, 2) if total_cost > 0 else 0
            return {"breakdown": breakdown, "total_cost": round(total_cost, 2)}

        finally:

            session.close()

    # =========================================================================
    # EQUIPMENT RISK
    # =========================================================================

    def get_equipment_risk_score(
        self
    ):
        """
        Failures of the last 30 days x 10 + average repair hours x 5, times the
        criticality factor (max 100).  A job sent back and redone is one
        failure; its repair time includes the rejected attempt.
        """
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session)
            cutoff = tehran_now() - timedelta(days=30)
            failures = {}
            repairs = {}
            for r in data.all_rows:
                if r.type not in engine.REACTIVE or r.status == engine.REJECTED:
                    continue
                if (data.job_created(r) or datetime.min) >= cutoff:
                    failures[r.equipment_id] = failures.get(r.equipment_id, 0) + 1
                if r.status in engine.DONE:
                    hours = data.job_repair_hours(r)
                    if hours is not None:
                        repairs.setdefault(r.equipment_id, []).append(hours)

            criticality_factor = {"low": 1, "medium": 2, "high": 3, "critical": 4}
            results = []
            for eq_id, eq_name, crit, eq_code in session.query(Equipment.id, Equipment.name,
                                                               Equipment.criticality_level, Equipment.code):
                count = failures.get(eq_id, 0)
                hours = repairs.get(eq_id, [])
                avg_hours = sum(hours) / len(hours) if hours else 0.0
                factor = criticality_factor.get(str(crit or "").lower(), 2)
                risk_score = min(100, (count * 10 + avg_hours * 5) * factor)
                results.append({
                    "equipment_id": eq_id,
                    "equipment_name": eq_name,
                    "equipment_code": eq_code or "",
                    "failure_count": count,
                    "avg_downtime_hours": round(avg_hours, 2),
                    "criticality": crit,
                    "risk_score": round(float(risk_score), 2),
                    "risk_level": "HIGH" if risk_score > 70 else "MEDIUM" if risk_score > 40 else "LOW",
                })
            return sorted(results, key=lambda x: x["risk_score"], reverse=True)

        finally:

            session.close()

    # =========================================================================
    # NEW PERSONNEL PERFORMANCE
    # =========================================================================

    def get_personnel_performance(
        self,
        start_date=None,
        end_date=None,
    ):
        """
        Actual maintenance Personnel performance.

        IMPORTANT:
        ---------

        This does NOT use:
            WorkOrder.technician_id

        It uses:
            WorkOrder.completed_by_personnel_id

        Therefore the report reflects the Personnel actually selected
        when the Work Order finish request is submitted.

        Historical Work Orders without completed_by_personnel_id remain
        valid and simply do not appear in the Personnel performance
        results.
        """

        session = self.Session()

        try:

            personnel_list = (
                session.query(
                    Personnel
                )
                .options(
                    joinedload(
                        Personnel.department
                    )
                )
                .order_by(
                    Personnel.full_name.asc()
                )
                .all()
            )

            output = []

            for person in (
                personnel_list
            ):

                query = (
                    session.query(
                        WorkOrder
                    )
                    .filter(
                        WorkOrder.completed_by_personnel_id
                        == person.id
                    )
                )

                query = (
                    self._apply_created_date_filter(
                        query,
                        start_date,
                        end_date,
                    )
                )

                work_orders = (
                    query.all()
                )

                total = len(
                    work_orders
                )

                completed = 0

                durations = []

                for wo in work_orders:

                    status_name = (
                        getattr(
                            wo.status,
                            "name",
                            "",
                        )
                        or ""
                    ).upper()

                    if status_name in {
                        "APPROVED",
                        "COMPLETED",
                    }:

                        completed += 1

                    if (
                        wo.start_time
                        and wo.end_time
                    ):

                        try:

                            seconds = (
                                wo.end_time
                                - wo.start_time
                            ).total_seconds()

                            hours = (
                                seconds
                                / 3600.0
                            )

                            if hours >= 0:

                                durations.append(
                                    hours
                                )

                        except Exception:

                            pass

                completion_rate = (
                    (
                        completed
                        / total
                    )
                    * 100
                    if total > 0
                    else 0
                )

                avg_hours = (
                    sum(
                        durations
                    )
                    / len(
                        durations
                    )
                    if durations
                    else 0
                )

                department = getattr(
                    person,
                    "department",
                    None,
                )

                department_name = (
                    getattr(
                        department,
                        "name",
                        None,
                    )
                    or "بدون دپارتمان"
                )

                personnel_code = (
                    getattr(
                        person,
                        "personnel_code",
                        "",
                    )
                    or ""
                )

                full_name = (
                    getattr(
                        person,
                        "full_name",
                        "",
                    )
                    or "—"
                )

                output.append(
                    {
                        "personnel_id":
                            person.id,

                        "personnel_code":
                            personnel_code,

                        "personnel_name":
                            full_name,

                        "department_id":
                            getattr(
                                person,
                                "department_id",
                                None,
                            ),

                        "department_name":
                            department_name,

                        "total_tasks":
                            total,

                        "completed_tasks":
                            completed,

                        "completion_rate":
                            round(
                                completion_rate,
                                2,
                            ),

                        "avg_completion_hours":
                            round(
                                avg_hours,
                                2,
                            ),
                    }
                )

            # Personnel with actual activity first.
            output.sort(
                key=lambda item: (
                    -item[
                        "total_tasks"
                    ],
                    -item[
                        "completed_tasks"
                    ],
                    item[
                        "personnel_name"
                    ],
                )
            )

            return output

        finally:

            session.close()

    # =========================================================================
    # LEGACY TECHNICIAN PERFORMANCE
    # =========================================================================

    def get_technician_performance(
        self,
        start_date=None,
        end_date=None,
    ):
        """
        Compatibility wrapper.

        Older code may still call get_technician_performance().

        The returned data now comes from Personnel, not User technician_id.

        Existing callers receive the familiar keys:
            technician_id
            technician_name
            total_tasks
            completed_tasks
            completion_rate
            avg_completion_hours

        New code should prefer:
            get_personnel_performance()
        """

        personnel_data = (
            self.get_personnel_performance(
                start_date,
                end_date,
            )
        )

        output = []

        for item in (
            personnel_data
        ):

            output.append(
                {
                    "technician_id":
                        item.get(
                            "personnel_id"
                        ),

                    "technician_name":
                        item.get(
                            "personnel_name",
                            "—",
                        ),

                    "personnel_id":
                        item.get(
                            "personnel_id"
                        ),

                    "personnel_code":
                        item.get(
                            "personnel_code",
                            "",
                        ),

                    "department_id":
                        item.get(
                            "department_id"
                        ),

                    "department_name":
                        item.get(
                            "department_name",
                            "—",
                        ),

                    "total_tasks":
                        item.get(
                            "total_tasks",
                            0,
                        ),

                    "completed_tasks":
                        item.get(
                            "completed_tasks",
                            0,
                        ),

                    "completion_rate":
                        item.get(
                            "completion_rate",
                            0,
                        ),

                    "avg_completion_hours":
                        item.get(
                            "avg_completion_hours",
                            0,
                        ),
                }
            )

        return output

    # =========================================================================
    # MONTHLY TRENDS
    # =========================================================================

    def get_monthly_trends(
        self,
        months=6,
    ):
        """
        Work orders per JALALI month and type for the last ``months`` months
        (current month included).  Returns the same keys as before
        (year, month, type, count) - year/month are now Jalali (e.g. 1405/07)
        instead of Gregorian, matching the rest of the application.
        """
        import jdatetime

        session = self.Session()

        try:
            today = jdatetime.date.fromgregorian(date=tehran_now().date())
            y, m = today.year, today.month
            for _ in range(max(1, int(months)) - 1):
                m -= 1
                if m == 0:
                    y, m = y - 1, 12
            start_date = datetime.combine(jdatetime.date(y, m, 1).togregorian(), datetime.min.time())

            rows = (
                session.query(WorkOrder.created_at, WorkOrder.type)
                .filter(WorkOrder.created_at >= start_date)
                .all()
            )

            counts = {}
            for created_at, wo_type in rows:
                if created_at is None:
                    continue
                j = jdatetime.date.fromgregorian(date=created_at.date())
                type_name = wo_type.name if hasattr(wo_type, "name") else str(wo_type)
                key = (j.year, j.month, type_name)
                counts[key] = counts.get(key, 0) + 1

            return [
                {"year": year, "month": month, "type": type_name, "count": count}
                for (year, month, type_name), count in sorted(counts.items())
            ]

        finally:
            session.close()

    # =========================================================================
    # INSPECTION EFFECTIVENESS
    # =========================================================================

    def get_inspection_effectiveness(
        self,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    func.count(
                        InspectionResult.id
                    ).label(
                        "total"
                    ),

                    func.sum(
                        case(
                             
                                (
                                    InspectionResult.result
                                    == "pass",
                                    1,
                                )
                             ,
                            else_=0,
                        )
                    ).label(
                        "passed"
                    ),
                )
                .join(
                    Inspection,
                    Inspection.id
                    == InspectionResult.inspection_id,
                )
                .filter(
                    Inspection.status
                    == "completed"
                )
            )

            if start_date:

                query = query.filter(
                    Inspection.completed_at
                    >= start_date
                )

            if end_date:

                end_exclusive = (
                    end_date
                    + timedelta(
                        days=1
                    )
                )

                query = query.filter(
                    Inspection.completed_at
                    < end_exclusive
                )

            row = query.one()

            total = (
                row.total
                or 0
            )

            passed = (
                row.passed
                or 0
            )

            effectiveness = (
                passed
                / total
                * 100
                if total
                else 0
            )

            return {
                "total_checkpoints":
                    total,

                "passed":
                    passed,

                "effectiveness":
                    round(
                        effectiveness,
                        2,
                    ),
            }

        finally:

            session.close()

    # =========================================================================
    # CLEANING SCORE
    # =========================================================================

    def get_cleaning_score(
        self,
        start_date=None,
        end_date=None,
    ):

        session = self.Session()

        try:

            query = (
                session.query(
                    func.count(
                        InspectionResult.id
                    ).label(
                        "total"
                    ),

                    func.sum(
                        case(
                             
                                (
                                    InspectionResult.result
                                    == "pass",
                                    1,
                                )
                             ,
                            else_=0,
                        )
                    ).label(
                        "passed"
                    ),
                )
                .join(
                    InspectionCheckpoint,
                    InspectionCheckpoint.id
                    == InspectionResult.checkpoint_id,
                )
                .join(
                    Inspection,
                    Inspection.id
                    == InspectionResult.inspection_id,
                )
                .filter(
                    Inspection.status
                    == "completed",

                    InspectionCheckpoint.checkpoint_type
                    == "safety",
                )
            )

            if start_date:

                query = query.filter(
                    Inspection.completed_at
                    >= start_date
                )

            if end_date:

                query = query.filter(
                    Inspection.completed_at
                    < (
                        end_date
                        + timedelta(
                            days=1
                        )
                    )
                )

            row = query.one()

            total = (
                row.total
                or 0
            )

            passed = (
                row.passed
                or 0
            )

            score = (
                passed
                / total
                * 100
                if total
                else 0
            )

            return {
                "total_cleaning_checks":
                    total,

                "passed":
                    passed,

                "score":
                    round(
                        score,
                        2,
                    ),
            }

        finally:

            session.close()

    # =========================================================================
    # SPARE PARTS TURNOVER
    # =========================================================================

    def get_spare_parts_turnover(
        self
    ):

        session = self.Session()

        try:

            one_year_ago = (
                tehran_now()
                - timedelta(
                    days=365
                )
            )

            consumption = (
                session.query(
                    func.sum(
                        SparePartTransaction.quantity
                        * SparePart.unit_price
                    )
                )
                .join(
                    SparePart,
                    SparePart.id
                    == SparePartTransaction.part_id,
                )
                .filter(
                    SparePartTransaction.transaction_type
                    == "OUT",

                    SparePartTransaction.created_at
                    >= one_year_ago,
                )
                .scalar()
                or 0
            )

            avg_inventory = (
                session.query(
                    func.sum(
                        SparePart.current_stock
                        * SparePart.unit_price
                    )
                )
                .scalar()
                or 0
            )

            turnover = (
                consumption
                / avg_inventory
                if avg_inventory > 0
                else 0
            )

            return {
                "annual_consumption":
                    round(
                        float(
                            consumption
                            or 0
                        ),
                        2,
                    ),

                "average_inventory_value":
                    round(
                        float(
                            avg_inventory
                            or 0
                        ),
                        2,
                    ),

                "turnover_ratio":
                    round(
                        float(
                            turnover
                            or 0
                        ),
                        2,
                    ),
            }

        finally:

            session.close()

    # =========================================================================
    # ALL EQUIPMENT PERFORMANCE
    # =========================================================================

    def get_all_equipment_performance(
        self,
        start_date=None,
        end_date=None,
    ):
        """
        Reports > تجهیزات (rules: database/report_engine.py).

            failures      corrective / emergency jobs started in the period
                          (a job sent back and redone counts once)
            MTTR          average repair time of finished failures («مدت
                          واقعی تعمیر»; older ones end - start), rejected
                          attempts included
            MTBF          operating hours / failures (shift sheet)
            availability  operating hours / planned hours (shift sheet)
            downtime      unplanned stops of the shift sheet
            cost          manual + parts + labour of finished and rejected work
        """
        from database import report_engine as engine

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            quality = self._inspection_pass_rates(session, start_date, end_date)
            equipment = session.query(Equipment).order_by(Equipment.id).all()
            metrics = engine.equipment_metrics(data, [eq.id for eq in equipment], quality)
            results = []
            for eq in equipment:
                m = metrics.get(eq.id, {})
                results.append({
                    "equipment_id": eq.id,
                    "equipment_code": getattr(eq, "code", "") or "",
                    "equipment_name": eq.name,
                    "equipment_status": eq.status,
                    "equipment_category": getattr(eq, "category", "") or "",
                    "equipment_location": getattr(eq, "location", "") or "",
                    "planned_hours": round(m.get("planned_hours", 0.0), 2),
                    "operating_hours": round(m.get("operating_hours", 0.0), 2),
                    "total_work_orders": int(m.get("total_work_orders", 0)),
                    "completed_work_orders": int(m.get("completed_work_orders", 0)),
                    "pm_work_orders": int(m.get("pm_work_orders", 0)),
                    "cm_work_orders": int(m.get("cm_work_orders", 0)),
                    "em_work_orders": int(m.get("em_work_orders", 0)),
                    "mtbf_hours": round(m.get("mtbf_hours", 0.0), 2),
                    "mttr_hours": round(m.get("mttr_hours", 0.0), 2),
                    "availability": round(m.get("availability", 0.0), 2),
                    "oee": round(m.get("oee", 0.0), 2),
                    "total_downtime_hours": round(m.get("downtime_hours", 0.0), 2),
                    "total_cost": round(m.get("total_cost", 0.0), 2),
                })
            return results

        finally:
            session.close()

    def _inspection_pass_rates(self, session, start_date=None, end_date=None):
        """{equipment_id: pass %} over completed inspections; 'na' answers ignored."""
        answered = InspectionResult.result != "na"
        query = (
            session.query(
                Inspection.equipment_id,
                func.sum(case((answered, 1), else_=0)),
                func.sum(case((InspectionResult.result == "pass", 1), else_=0)),
            )
            .join(Inspection, Inspection.id == InspectionResult.inspection_id)
            .filter(Inspection.status == "completed")
            .group_by(Inspection.equipment_id)
        )
        query = self._apply_created_date_filter(
            query, start_date, end_date, field=Inspection.completed_at)
        rates = {}
        for eq_id, total, passed in query.all():
            total = float(total or 0)
            if total > 0:
                rates[eq_id] = float(passed or 0) / total * 100.0
        return rates

    # =========================================================================
    # TOP FAILURE MODES
    # =========================================================================

    def get_top_failure_modes(
        self,
        start_date=None,
        end_date=None,
        limit=20,
    ):
        """
        Most frequent failures of finished corrective / emergency work.
        With «علت خرابی» (finish report, v2.5.0) the cause is counted; older
        work orders without a cause are grouped by their title.
        """
        from database import report_engine as engine
        from database.work_order_finish import cause_label

        try:
            limit = max(1, min(int(limit), 1000))
        except (TypeError, ValueError):
            limit = 20

        session = self.Session()

        try:
            data = engine.Data(session, start_date, end_date)
            done = [
                r for r in data.all_rows
                if r.type in engine.REACTIVE and r.status in engine.DONE
                and data.job_created_in_period(r)
            ]
            titles = {}
            if done:
                ids = [r.id for r in done]
                for i in range(0, len(ids), 500):
                    for wo_id, title in session.query(WorkOrder.id, WorkOrder.title).filter(
                            WorkOrder.id.in_(ids[i:i + 500])):
                        titles[wo_id] = (title or "").replace("(اصلاحی)", "").strip()
            counts = {}
            for r in done:
                cause = (data.finish.get(r.id) or {}).get("cause")
                key = f"علت: {cause_label(cause)}" if cause else (titles.get(r.id) or "بدون عنوان")
                counts[key] = counts.get(key, 0) + 1
            ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
            return [{"description": key, "count": count} for key, count in ordered]

        finally:

            session.close()

    # =========================================================================
    # INTERNAL HELPERS
    # =========================================================================

    def _get_downtime_internal(
        self,
        session,
        equipment_id,
        start_date=None,
        end_date=None,
    ):

        query = (
            session.query(
                func.sum(
                    func.datediff(
                        text("second"),
                        WorkOrder.start_time,
                        WorkOrder.end_time,
                    )
                )
            )
            .filter(
                WorkOrder.equipment_id
                == equipment_id,

                WorkOrder.type.in_(
                    [
                        WorkOrderType.CORRECTIVE,
                        WorkOrderType.EMERGENCY,
                    ]
                ),

                WorkOrder.status.in_(DONE_STATUSES),

                WorkOrder.start_time.isnot(
                    None
                ),

                WorkOrder.end_time.isnot(
                    None
                ),
            )
        )

        query = (
            self._apply_created_date_filter(
                query,
                start_date,
                end_date,
            )
        )

        return (
            query.scalar()
            or 0
        )

    # -------------------------------------------------------------------------

    def _get_operating_hours(
        self,
        session,
        equipment_id,
        start_date=None,
        end_date=None,
    ):

        query = (
            session.query(
                func.sum(
                    ProductionLog.operating_hours
                )
            )
            .filter(
                ProductionLog.equipment_id
                == equipment_id
            )
        )

        if start_date:

            query = query.filter(
                ProductionLog.log_date
                >= start_date
            )

        if end_date:

            query = query.filter(
                ProductionLog.log_date
                < (
                    end_date
                    + timedelta(
                        days=1
                    )
                )
            )

        return (
            query.scalar()
            or 0
        )

    # -------------------------------------------------------------------------

    def _get_planned_hours(
        self,
        session,
        equipment_id,
        start_date=None,
        end_date=None,
    ):

        query = (
            session.query(
                func.sum(
                    ProductionLog.planned_hours
                )
            )
            .filter(
                ProductionLog.equipment_id
                == equipment_id
            )
        )

        if start_date:

            query = query.filter(
                ProductionLog.log_date
                >= start_date
            )

        if end_date:

            query = query.filter(
                ProductionLog.log_date
                < (
                    end_date
                    + timedelta(
                        days=1
                    )
                )
            )

        return (
            query.scalar()
            or 0
        )

    # -------------------------------------------------------------------------

    def _get_inspection_pass_rate(
        self,
        session,
        equipment_id,
        start_date,
        end_date,
    ):

        query = (
            session.query(
                func.count(
                    InspectionResult.id
                ).label(
                    "total"
                ),

                func.sum(
                    case(
                         
                            (
                                InspectionResult.result
                                == "pass",
                                1,
                            )
                         ,
                        else_=0,
                    )
                ).label(
                    "passed"
                ),
            )
            .join(
                Inspection,
                Inspection.id
                == InspectionResult.inspection_id,
            )
            .filter(
                Inspection.equipment_id
                == equipment_id,

                Inspection.status
                == "completed",
            )
        )

        if start_date:

            query = query.filter(
                Inspection.completed_at
                >= start_date
            )

        if end_date:

            query = query.filter(
                Inspection.completed_at
                < (
                    end_date
                    + timedelta(
                        days=1
                    )
                )
            )

        row = query.one()

        total = (
            row.total
            or 0
        )

        passed = (
            row.passed
            or 0
        )

        return (
            (
                passed
                / total
            )
            * 100
            if total
            else 0
        )