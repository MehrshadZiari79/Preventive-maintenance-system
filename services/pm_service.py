# services/pm_service.py
from database.pm_repository import PMRepository
from database.work_order_repository import WorkOrderRepository
from utils.date_helpers import tehran_now  # Iranian (Asia/Tehran) clock


def existing_pm_work_orders(schedules):
    """
    {(schedule_id, scheduled_date)} of the work orders that already exist for
    these PM schedules, read with ONE query.

    The generator used to run one query per due schedule (every time the
    work-orders page loaded or a filter changed: hundreds of queries).  It
    answers the same question as find_by_schedule_and_date: is there a work
    order with this schedule_id and exactly this scheduled_date?
    Returns None if the query fails; callers then use the old per-schedule
    check.
    """
    ids = sorted({pm.id for pm in schedules if getattr(pm, "id", None) is not None})
    if not ids:
        return set()
    try:
        from database.db import SessionLocal
        from database.work_order import WorkOrder
        found = set()
        session = SessionLocal()
        try:
            # Old SQL Server allows at most 2100 parameters per statement.
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                rows = (
                    session.query(WorkOrder.schedule_id, WorkOrder.scheduled_date)
                    .filter(WorkOrder.schedule_id.in_(chunk))
                    .all()
                )
                found.update((sid, when) for sid, when in rows)
        finally:
            session.close()
        return found
    except Exception as exc:
        print(f"PM duplicate check (bulk) failed, checking one by one: {exc}")
        return None


def unfinished_pm_schedules(schedules):
    """
    {schedule_id} of these PMs that still have a work order that is not
    finished (waiting for approval, waiting, in progress, or finish requested).

    No second work order is made for such a PM: its next due may have been
    moved (PM edited, «تمدید دوره») while the old work order is still open,
    and the PM schedule moves on anyway when that work order is approved.
    Returns None if the query fails (then only the same-date check is used).
    """
    ids = sorted({pm.id for pm in schedules if getattr(pm, "id", None) is not None})
    if not ids:
        return set()
    try:
        from database.db import SessionLocal
        from database.work_order import WorkOrder, WorkOrderStatus
        statuses = [WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.PENDING,
                    WorkOrderStatus.IN_PROGRESS, WorkOrderStatus.FINISH_REQUESTED]
        found = set()
        session = SessionLocal()
        try:
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                found.update(sid for (sid,) in session.query(WorkOrder.schedule_id)
                             .filter(WorkOrder.schedule_id.in_(chunk), WorkOrder.status.in_(statuses))
                             .distinct())
        finally:
            session.close()
        return found
    except Exception as exc:
        print(f"PM open work order check failed: {exc}")
        return None


class PMService:
    def __init__(self, session_factory):
        self.pm_repo = PMRepository(session_factory)
        self.wo_repo = WorkOrderRepository(session_factory)

    def generate_due_work_orders(self, days_ahead: int = 1) -> tuple[int, int, list[str]]:
        """
        Create work orders for all active PMs with next_due <= now + days_ahead.
        Returns (created, skipped, errors).
        """
        created = 0
        skipped = 0
        errors = []

        # PMs by machine running hours: move next_due to today when the hour
        # reading has reached its target (database/pm_meter.py).
        try:
            from database import pm_meter
            pm_meter.sync_schedules(self.pm_repo.Session)
        except Exception as exc:
            print(f"PM meter sync failed: {exc}")

        due_schedules = self.pm_repo.get_due_schedules_ahead(tehran_now(), days_ahead)
        already = existing_pm_work_orders(due_schedules)
        unfinished = unfinished_pm_schedules(due_schedules) or set()

        for pm in due_schedules:
            if pm.id in unfinished:
                skipped += 1
                continue
            if already is not None:
                existing = (pm.id, pm.next_due) in already
            else:
                existing = self.wo_repo.find_by_schedule_and_date(pm.id, pm.next_due)
            if existing:
                skipped += 1
                continue

            success, msg = self.wo_repo.create_from_pm(pm, pm.next_due)
            if success:
                created += 1
                # Do NOT advance next_due here!
                # The PM's next due date will be updated only when
                # the manager approves the completed work order.
            else:
                errors.append(f"PM #{pm.id} ({pm.title}): {msg}")

        return created, skipped, errors