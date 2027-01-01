# database/report_engine.py
"""
One set of rules for every report (v2.5.0).

Rules
-----
* A work order sent back («رد درخواست اتمام») becomes REJECTED and a copy
  «(اصلاحی)» continues the same job (root_parent_id = the first work order).
  Counts skip REJECTED, so each job is counted once.  Dates that judge the job
  (failure date, scheduled date, deadline) come from the FIRST work order of
  the chain, so a rejection never restarts the clock.
* Repair time of a work order = «مدت واقعی تعمیر» from the finish report;
  older work orders without it: end - start.  A finished corrective/emergency
  job's repair time includes the time spent on its rejected attempts.
* Machine downtime = unplanned stops of the shift sheet (production_logs).
* Cost of a work order = manual cost + spare parts (price at consumption,
  current price for older records) + labour (hours per person x hourly rate of
  the department).  Counted for finished AND rejected work orders: both are
  money spent.
* «Overdue» = open work whose deadline day has passed (no deadline:
  scheduled date + allowed days, at least one day).

Only plain, narrow queries: runs on SQL Server 2000 and on SQLite.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta

from sqlalchemy import or_

from database.models import PMSchedule, ProductionLog, SparePart, SparePartTransaction
from database.work_order import WorkOrder, WorkOrderStatus, WorkOrderType
from utils.date_helpers import tehran_now

DONE = (WorkOrderStatus.APPROVED, WorkOrderStatus.COMPLETED)
REJECTED = WorkOrderStatus.REJECTED
OPEN = (WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.PENDING, WorkOrderStatus.IN_PROGRESS)
FINISHED_FOR_COMPLIANCE = DONE + (WorkOrderStatus.FINISH_REQUESTED,)
REACTIVE = (WorkOrderType.CORRECTIVE, WorkOrderType.EMERGENCY)
PM_TYPES = (WorkOrderType.PREVENTIVE, WorkOrderType.PM)

COLUMNS = (
    WorkOrder.id, WorkOrder.equipment_id, WorkOrder.department_id, WorkOrder.type,
    WorkOrder.status, WorkOrder.created_at, WorkOrder.scheduled_date, WorkOrder.deadline,
    WorkOrder.start_time, WorkOrder.end_time, WorkOrder.manual_cost,
    WorkOrder.parent_work_order_id, WorkOrder.root_parent_id, WorkOrder.schedule_id,
)


def bounds(start_date=None, end_date=None):
    """(start datetime or None, exclusive end datetime or None)."""
    def as_dt(value):
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        return datetime.combine(value, time())
    start = as_dt(start_date)
    end = as_dt(end_date)
    if end is not None:
        end = datetime.combine(end.date(), time()) + timedelta(days=1)
    return start, end


def in_period(value, start, end):
    if value is None:
        return False
    if start is not None and value < start:
        return False
    if end is not None and value >= end:
        return False
    return True


def root_id(row):
    return row.root_parent_id or row.id


class Data:
    """Work orders + everything the rules need, loaded once."""

    def __init__(self, session, start_date=None, end_date=None, equipment_id=None,
                 created_filter=True):
        self.session = session
        self.start, self.end = bounds(start_date, end_date)
        query = session.query(*COLUMNS)
        if equipment_id is not None:
            query = query.filter(WorkOrder.equipment_id == equipment_id)
        rows = query.all()
        self.all_rows = rows
        self.by_id = {r.id: r for r in rows}
        # chains: root id -> members
        self.chains = defaultdict(list)
        for r in rows:
            self.chains[root_id(r)].append(r)
        missing_roots = {root_id(r) for r in rows if root_id(r) not in self.by_id}
        if missing_roots:      # equipment filter can hide nothing, but be safe
            for r in session.query(*COLUMNS).filter(WorkOrder.id.in_(list(missing_roots))):
                self.by_id[r.id] = r
        self._finish = None
        self._allowed_days = None

    # ---------------------------------------------------------- chain / dates
    def root(self, row):
        return self.by_id.get(root_id(row), row)

    def job_created(self, row):
        return self.root(row).created_at or row.created_at

    def created_in_period(self, row):
        return in_period(row.created_at, self.start, self.end)

    def job_created_in_period(self, row):
        return in_period(self.job_created(row), self.start, self.end)

    # -------------------------------------------------------------- finish
    @property
    def finish(self):
        if self._finish is None:
            try:
                from database.work_order_finish import finish_map
                self._finish = finish_map([r.id for r in self.all_rows], session=self.session)
            except Exception:
                self._finish = {}
        return self._finish

    def own_repair_minutes(self, row):
        info = self.finish.get(row.id)
        if info and info.get("repair_minutes") is not None:
            return float(info["repair_minutes"])
        if row.start_time and row.end_time and row.end_time >= row.start_time:
            return (row.end_time - row.start_time).total_seconds() / 60.0
        return None

    def job_repair_hours(self, row):
        """Repair hours of a finished job, its rejected attempts included."""
        total = None
        for member in self.chains.get(root_id(row), [row]):
            if member.id != row.id and member.status != REJECTED:
                continue
            minutes = self.own_repair_minutes(member)
            if minutes is not None:
                total = (total or 0.0) + minutes
        return None if total is None else total / 60.0

    # ----------------------------------------------------------- compliance
    def allowed_days(self, schedule_id):
        if self._allowed_days is None:
            self._allowed_days = {
                sid: int(days or 0)
                for sid, days in self.session.query(PMSchedule.id, PMSchedule.estimated_duration)}
        return self._allowed_days.get(schedule_id, 0)

    def limit(self, row):
        """Moment after which the job is late (from the FIRST work order)."""
        first = self.root(row)
        scheduled = first.scheduled_date or row.scheduled_date
        deadline = first.deadline or row.deadline
        if deadline is not None:
            return datetime.combine(deadline.date(), time()) + timedelta(days=1)
        if scheduled is None:
            return None
        days = self.allowed_days(first.schedule_id or row.schedule_id) if (first.schedule_id or row.schedule_id) else 0
        return scheduled + timedelta(days=max(1, days))

    def compliance(self, row, now=None):
        """'on_time' / 'late' / None for one work order (REJECTED -> None)."""
        if row.status == REJECTED:
            return None
        now = now or tehran_now()
        limit = self.limit(row)
        if limit is None:
            return None
        if row.status in FINISHED_FOR_COMPLIANCE and row.end_time is not None:
            return "on_time" if row.end_time <= limit else "late"
        if row.status in OPEN and now > limit:
            return "late"
        return None

    def is_overdue(self, row, now=None):
        if row.status not in OPEN:
            return False
        limit = self.limit(row)
        return limit is not None and (now or tehran_now()) > limit

    def scheduled_in_period(self, row):
        first = self.root(row)
        return in_period(first.scheduled_date or row.scheduled_date, self.start, self.end)

    # ---------------------------------------------------------------- cost
    def costs(self, rows):
        """{work order id: {"manual", "parts", "labor", "total"}} for `rows`."""
        rows = list(rows)
        result = {r.id: {"manual": float(r.manual_cost or 0), "parts": 0.0, "labor": 0.0} for r in rows}
        if not rows:
            return {}
        ids = [r.id for r in rows]
        refs = {}
        for wo_id in ids:
            refs[str(wo_id)] = wo_id
            refs[f"WO-{wo_id}"] = wo_id
        prices = dict(self.session.query(SparePart.id, SparePart.unit_price))
        keys = list(refs)
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            q = (self.session.query(SparePartTransaction.reference, SparePartTransaction.part_id,
                                    SparePartTransaction.quantity, SparePartTransaction.batch_price,
                                    SparePartTransaction.notes)
                 .filter(SparePartTransaction.reference.in_(chunk),
                         or_(SparePartTransaction.transaction_type == "OUT",
                             SparePartTransaction.transaction_type.is_(None))))
            for ref, part_id, qty, batch_price, notes in q:
                ref = str(ref or "")
                # a plain number is a work order only when the program wrote it
                if not ref.startswith("WO-") and not str(notes or "").startswith("مصرف در دستور کار"):
                    continue
                wo_id = refs.get(ref)
                if wo_id is None:
                    continue
                price = batch_price if batch_price not in (None, 0) else prices.get(part_id)
                result[wo_id]["parts"] += float(qty or 0) * float(price or 0)
        try:
            from database.work_order_finish import get_rates
            rates = get_rates()
        except Exception:
            rates = {}
        if rates:
            dept = {r.id: r.department_id for r in rows}
            for wo_id, info in self.finish.items():
                if wo_id not in result:
                    continue
                rate = rates.get(dept.get(wo_id))
                if rate:
                    result[wo_id]["labor"] += sum(info.get("labor", {}).values()) * rate
        for info in result.values():
            info["total"] = info["manual"] + info["parts"] + info["labor"]
        return result

    # ------------------------------------------------------- shift sheet
    def production(self, equipment_id=None):
        """{equipment_id: (operating, planned, downtime)} hours in the period."""
        q = self.session.query(ProductionLog.equipment_id, ProductionLog.operating_hours,
                               ProductionLog.planned_hours, ProductionLog.downtime_hours)
        if self.start is not None:
            q = q.filter(ProductionLog.log_date >= self.start)
        if self.end is not None:
            q = q.filter(ProductionLog.log_date < self.end)
        if equipment_id is not None:
            q = q.filter(ProductionLog.equipment_id == equipment_id)
        out = defaultdict(lambda: [0.0, 0.0, 0.0])
        for eq_id, op, planned, down in q:
            item = out[eq_id]
            item[0] += float(op or 0)
            item[1] += float(planned or 0)
            item[2] += float(down or 0)
        return {k: tuple(v) for k, v in out.items()}


def equipment_metrics(data: Data, equipment_ids=None, inspection_rates=None):
    """Per-equipment figures for the equipment report / table."""
    per = defaultdict(lambda: {
        "total": 0, "done": 0, "pm": 0, "cm": 0, "em": 0, "failures": 0,
        "repair_hours": [], "cost_rows": [], "pm_on_time": 0, "pm_judged": 0,
    })
    now = tehran_now()
    for r in data.all_rows:
        if r.status == REJECTED:
            # rejected attempt: its money was spent
            if data.created_in_period(r):
                per[r.equipment_id]["cost_rows"].append(r)
            continue
        item = per[r.equipment_id]
        if data.created_in_period(r):
            item["total"] += 1
            if r.type in PM_TYPES:
                item["pm"] += 1
            elif r.type == WorkOrderType.CORRECTIVE:
                item["cm"] += 1
            elif r.type == WorkOrderType.EMERGENCY:
                item["em"] += 1
            if r.status in DONE:
                item["done"] += 1
                item["cost_rows"].append(r)
        if r.type in REACTIVE and data.job_created_in_period(r):
            item["failures"] += 1
            if r.status in DONE:
                hours = data.job_repair_hours(r)
                if hours is not None:
                    item["repair_hours"].append(hours)
        if r.type in PM_TYPES and data.scheduled_in_period(r):
            outcome = data.compliance(r, now)
            if outcome is not None:
                item["pm_judged"] += 1
                item["pm_on_time"] += outcome == "on_time"
    production = data.production()
    all_cost_rows = [row for v in per.values() for row in v["cost_rows"]]
    costs = data.costs(all_cost_rows)
    result = {}
    ids = equipment_ids if equipment_ids is not None else set(per) | set(production)
    for eq_id in ids:
        item = per.get(eq_id) or per[eq_id]
        op, planned, down = production.get(eq_id, (0.0, 0.0, 0.0))
        failures = item["failures"]
        repairs = item["repair_hours"]
        availability = max(0.0, min(100.0, op / planned * 100.0)) if planned > 0 else 0.0
        quality = (inspection_rates or {}).get(eq_id, 100.0)
        result[eq_id] = {
            "total_work_orders": item["total"],
            "completed_work_orders": item["done"],
            "pm_work_orders": item["pm"],
            "cm_work_orders": item["cm"],
            "em_work_orders": item["em"],
            "failure_count": failures,
            "operating_hours": op,
            "planned_hours": planned,
            "downtime_hours": down,
            "repair_hours_total": sum(repairs),
            "mttr_hours": sum(repairs) / len(repairs) if repairs else 0.0,
            "mtbf_hours": op / failures if failures > 0 else op,
            "availability": availability,
            "oee": availability * 95.0 * quality / 10000.0,
            "pm_compliance_rate": (item["pm_on_time"] * 100.0 / item["pm_judged"]) if item["pm_judged"] else 0.0,
            "total_cost": sum(costs.get(r.id, {}).get("total", 0.0) for r in item["cost_rows"]),
        }
    return result
