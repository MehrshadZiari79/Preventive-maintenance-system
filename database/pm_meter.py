# database/pm_meter.py
"""
PM by machine running hours («بر اساس ساعت کار ماشین»).

Hour meter (ساعت‌شمار) readings
--------------------------------
Every machine can have readings of its hour meter, typed in once a week or
every few days on the page «ساعت‌شمار دستگاه‌ها» (one reading per machine per
day, table equipment_meter_readings):

    counter_hours   the number shown on the machine
    life_hours      the machine's running hours that never go back: equal to
                    the counter, unless the counter was replaced / reset
                    (is_reset = 1); then life_hours goes on from the old
                    counter's last number
All PM numbers inside the program are life hours; screens show counter
numbers (life - the offset of the latest reading).

Current hours of a machine = its latest reading + the running hours recorded
in «ساعت کار ماشین» (production_logs.operating_hours) for the days after
that reading, when that sheet is filled for the machine (otherwise only the
readings count).

PM plans (pm_meter_plans, one per PM schedule with frequency "hours")
--------------------------------------------------------------------
    interval_hours   PM every N running hours (for example 2000)
    next_due_hours   life hours of the next PM (for example 4000)
    last_done_hours  life hours when the PM was last done
    lead_percent     the work order is made when the last N % of the interval
                     starts (default 10: at 3800 for a PM due at 4000)
    max_days         optional: «or every N days, whichever comes first»
                     (the same percentage applies: 180 days -> 18 days early)
    time_base_date   start of the days count (definition / last completion)
    base_hours, base_date   the reading when the plan was saved (kept for
                     plans made before the readings table existed)

The work order is still made by the normal PM generator: sync_schedules()
only sets pm_schedules.next_due to the day the work order should be made:
  * hours reached the lead point (or the day of the days limit came) -> today
  * otherwise the estimated day, from the machine's running rate (readings
    of the last 60 days, else the daily sheet of the last 30 days)
  * no estimate possible and no days limit -> next_due is empty: the work
    order is made when a reading reaches the lead point (earlier versions put
    "30 days from now" here and made a work order every 30 days)
  * next_due is never moved while the work order of the current cycle exists
    (no second work order for the same cycle)
After the final approval (PMRepository.update_after_completion) the hours of
the completion day become last_done_hours and next_due_hours = that + interval.

Tables: deploy/add_pm_meter_table.sql (db_setup.bat), safe to run again.
Without the tables (or without the new columns) everything works exactly as
before and the option «بر اساس ساعت کار ماشین» is not offered.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy import (Boolean, Column, DateTime, ForeignKey, Index, Integer, Numeric, Unicode,
                        func, text)

from database.models import Base
from utils.date_helpers import tehran_now

HOURS = "hours"                 # pm_schedules.frequency value
DEFAULT_LEAD = 10               # % of the interval: the work order is made in the last 10 %
MAX_LEAD = 50
AVERAGE_DAYS = 30               # daily-sheet average for the estimate
RATE_DAYS = 60                  # readings used for the running rate
MIN_RATE_SPAN = 5               # readings must cover at least this many days for a rate
MAX_PER_DAY = 24.0              # a machine cannot run more than 24 hours a day
STALE_DAYS = 10                 # reminder when a machine has no reading for this long
MAX_COUNTER = 9_999_999


class MeterError(ValueError):
    """A reading that cannot be saved; the message is for the user."""


class PMMeterPlan(Base):
    __tablename__ = "pm_meter_plans"

    schedule_id = Column(Integer, ForeignKey("pm_schedules.id", ondelete="CASCADE"),
                         primary_key=True, autoincrement=False)
    interval_hours = Column(Integer, nullable=False)
    base_hours = Column(Numeric(12, 2), nullable=False, default=0)
    base_date = Column(DateTime, nullable=False)
    next_due_hours = Column(Numeric(12, 2), nullable=False)
    last_done_hours = Column(Numeric(12, 2), nullable=True)
    updated_at = Column(DateTime, default=tehran_now, onupdate=tehran_now)
    lead_percent = Column(Integer, nullable=True)
    max_days = Column(Integer, nullable=True)
    time_base_date = Column(DateTime, nullable=True)


class MeterReading(Base):
    __tablename__ = "equipment_meter_readings"

    id = Column(Integer, primary_key=True)
    equipment_id = Column(Integer, ForeignKey("equipment.id"), nullable=False)
    reading_date = Column(DateTime, nullable=False)          # the day (00:00)
    counter_hours = Column(Numeric(12, 2), nullable=False)
    life_hours = Column(Numeric(12, 2), nullable=False)
    is_reset = Column(Boolean, nullable=False, default=False)
    note = Column(Unicode(200), nullable=True)
    created_by = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=tehran_now)

    __table_args__ = (
        Index("ux_meter_readings_eq_day", "equipment_id", "reading_date", unique=True),
    )


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

_available = None     # cached per process


def _session_factory(session_factory=None):
    if session_factory is not None:
        return session_factory
    from database.db import SessionLocal
    return SessionLocal


def available(session_factory=None, refresh=False) -> bool:
    """True when deploy/add_pm_meter_table.sql (this version) has been run:
    both tables and the new plan columns exist."""
    global _available
    if _available is not None and not refresh:
        return _available
    try:
        session = _session_factory(session_factory)()
    except Exception:
        return False
    try:
        session.execute(text("SELECT COUNT(*) FROM pm_meter_plans WHERE 1 = 0"))
        session.execute(text("SELECT lead_percent, max_days, time_base_date FROM pm_meter_plans WHERE 1 = 0"))
        session.execute(text("SELECT COUNT(*) FROM equipment_meter_readings WHERE 1 = 0"))
        ok = True
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        ok = False
    finally:
        session.close()
    _available = ok
    return ok


def is_hours(frequency) -> bool:
    return str(getattr(frequency, "value", frequency) or "").strip().lower() == HOURS


def day_start(value=None):
    value = value or tehran_now()
    if not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    return value.replace(hour=0, minute=0, second=0, microsecond=0)


def _num(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _dec(value) -> Decimal:
    return Decimal(f"{_num(value):.2f}")


def hours_text(value) -> str:
    value = _num(value)
    if abs(value - round(value)) < 0.05:
        return f"{int(round(value)):,}"
    return f"{value:,.1f}"


_hours_text = hours_text      # old name


def lead_of(plan) -> int:
    value = getattr(plan, "lead_percent", None)
    if value is None:
        return DEFAULT_LEAD
    return max(0, min(MAX_LEAD, int(value)))


def frequency_label(interval_hours, max_days=None) -> str:
    """«هر 2000 ساعت کار» / «هر 2000 ساعت کار یا 180 روز» (lists, PDF, Excel)."""
    if interval_hours:
        text_ = f"هر {hours_text(interval_hours)} ساعت کار"
        if max_days:
            text_ += f" یا {int(max_days)} روز"
        return text_
    return "بر اساس ساعت کار"


# ---------------------------------------------------------------------------
# readings
# ---------------------------------------------------------------------------

def _readings(session, equipment_id):
    """All readings of a machine, oldest first."""
    return (session.query(MeterReading)
            .filter(MeterReading.equipment_id == equipment_id)
            .order_by(MeterReading.reading_date.asc())
            .all())


def _logged_hours(session, equipment_id, after_day, until_day=None) -> float:
    """Running hours of the daily sheet for the days after `after_day` (up to `until_day`)."""
    from database.models import ProductionLog
    query = session.query(func.sum(ProductionLog.operating_hours)).filter(
        ProductionLog.equipment_id == equipment_id,
        ProductionLog.log_date >= day_start(after_day) + timedelta(days=1),
    )
    if until_day is not None:
        query = query.filter(ProductionLog.log_date < day_start(until_day) + timedelta(days=1))
    return _num(query.scalar())


def _sheet_rate(session, equipment_id) -> float:
    from database.models import ProductionLog
    today = day_start()
    total = session.query(func.sum(ProductionLog.operating_hours)).filter(
        ProductionLog.equipment_id == equipment_id,
        ProductionLog.log_date >= today - timedelta(days=AVERAGE_DAYS),
        ProductionLog.log_date < today + timedelta(days=1),
    ).scalar()
    return _num(total) / AVERAGE_DAYS


def _anchors(readings, plan=None):
    """(day, life, counter, is_reading) points, oldest first. The plan's own
    base counts only for plans made before the readings existed."""
    points = [(day_start(r.reading_date), _num(r.life_hours), _num(r.counter_hours), True) for r in readings]
    if plan is not None and plan.base_date is not None:
        base_day = day_start(plan.base_date)
        if not any(p[0] >= base_day for p in points):
            points.append((base_day, _num(plan.base_hours), _num(plan.base_hours), False))
    points.sort(key=lambda p: (p[0], p[3]))
    return points


def _rate(session, equipment_id, readings) -> float:
    """Running hours per day: readings of the last RATE_DAYS days (after the
    last counter replacement), else the daily sheet."""
    today = day_start()
    recent = [r for r in readings if day_start(r.reading_date) >= today - timedelta(days=RATE_DAYS)]
    if len(recent) >= 2:
        first, last = recent[0], recent[-1]
        days = (day_start(last.reading_date) - day_start(first.reading_date)).days
        if days >= MIN_RATE_SPAN:
            gain = _num(last.life_hours) - _num(first.life_hours)
            if gain >= 0:
                return min(MAX_PER_DAY, gain / days)
    if len(readings) >= 2 and not recent[1:]:
        # older readings only: the last two
        first, last = readings[-2], readings[-1]
        days = (day_start(last.reading_date) - day_start(first.reading_date)).days
        if days >= MIN_RATE_SPAN:
            gain = _num(last.life_hours) - _num(first.life_hours)
            if gain >= 0:
                return min(MAX_PER_DAY, gain / days)
    return _sheet_rate(session, equipment_id)


class MachineState:
    """What the program knows of one machine's hours today."""

    def __init__(self, session, equipment_id, plan=None, readings=None):
        self.equipment_id = equipment_id
        self.readings = _readings(session, equipment_id) if readings is None else readings
        points = _anchors(self.readings, plan)
        self.has_data = bool(points)
        last = points[-1] if points else (day_start(), 0.0, 0.0, False)
        self.anchor_day, self.anchor_life, self.anchor_counter, _ = last
        self.offset = self.anchor_life - self.anchor_counter
        last_reading = self.readings[-1] if self.readings else None
        self.last_reading = last_reading
        self.sheet_hours = _logged_hours(session, equipment_id, self.anchor_day) if points else 0.0
        self.life_now = self.anchor_life + self.sheet_hours
        self.rate = _rate(session, equipment_id, self.readings)
        # estimate of today's hours: the latest reading + the running rate for
        # the days since (it grows every day, so an estimated date does not
        # move forward while no new reading comes)
        days = max(0, (day_start() - self.anchor_day).days)
        self.life_estimated = max(self.life_now, self.anchor_life + self.rate * days)

    def counter(self, life):
        """life hours -> the number on the machine's counter today."""
        return _num(life) - self.offset

    def life(self, counter):
        return _num(counter) + self.offset


def machine_state(session, equipment_id, plan=None) -> MachineState:
    return MachineState(session, equipment_id, plan)


def life_at(session, equipment_id, day, plan=None) -> float:
    """Life hours at the end of `day` (completion day of a PM)."""
    day = day_start(day)
    points = _anchors(_readings(session, equipment_id), plan)
    if not points:
        return 0.0
    before = [p for p in points if p[0] <= day]
    after = [p for p in points if p[0] > day]
    if before:
        b_day, b_life = before[-1][0], before[-1][1]
        logged = _logged_hours(session, equipment_id, b_day, day)
        value = b_life + logged
        if after:
            a_day, a_life = after[0][0], after[0][1]
            if logged <= 0:
                span = (a_day - b_day).days or 1
                value = b_life + (a_life - b_life) * (day - b_day).days / span
            value = min(value, a_life)
        return value
    a_day, a_life = after[0][0], after[0][1]
    return max(0.0, a_life - _logged_hours(session, equipment_id, day, a_day))


def add_reading(session, equipment_id, day, counter, user_id=None, note=None,
                reset=False, old_counter_final=None) -> MeterReading:
    """
    Save the counter number of a machine for a day (one per day: the same day
    again replaces it). reset=True: the counter was replaced / reset on that
    day; old_counter_final = the last number of the old counter (optional).
    Raises MeterError with a message for the user. The caller commits.
    """
    day = day_start(day)
    today = day_start()
    if day > today:
        raise MeterError("تاریخ ثبت نمی‌تواند بعد از امروز باشد.")
    counter = _num(counter)
    if counter < 0 or counter > MAX_COUNTER:
        raise MeterError("عدد ساعت‌شمار باید بین 0 و 9,999,999 باشد.")
    readings = _readings(session, equipment_id)
    same = next((r for r in readings if day_start(r.reading_date) == day), None)
    others = [r for r in readings if r is not same]
    prev = next((r for r in reversed(others) if day_start(r.reading_date) < day), None)
    nxt = next((r for r in others if day_start(r.reading_date) > day), None)
    if same is not None and same.is_reset and not reset and nxt is not None:
        raise MeterError("این روز، روز تعویض ساعت‌شمار است و بعد از آن عدد ثبت شده؛ "
                         "اول ثبت‌های بعدی را حذف کنید.")
    if reset:
        if nxt is not None:
            raise MeterError("بعد از این تاریخ عدد ثبت شده است. تعویض ساعت‌شمار را فقط برای "
                             "آخرین تاریخ می‌توان ثبت کرد؛ اول ثبت‌های بعدی را حذف کنید.")
        if prev is not None:
            prev_offset = _num(prev.life_hours) - _num(prev.counter_hours)
            if old_counter_final is not None:
                old_final = _num(old_counter_final)
                if old_final < _num(prev.counter_hours) - 0.05:
                    raise MeterError(f"آخرین عدد ساعت‌شمار قدیم نمی‌تواند کمتر از عدد قبلی "
                                     f"({hours_text(prev.counter_hours)}) باشد.")
                days = max(1, (day - day_start(prev.reading_date)).days)
                if old_final - _num(prev.counter_hours) > MAX_PER_DAY * days + 0.5:
                    raise MeterError(f"از {hours_text(prev.counter_hours)} تا {hours_text(old_final)} در "
                                     f"{days} روز ممکن نیست (حداکثر 24 ساعت در روز).")
                life = old_final + prev_offset
            else:
                life = max(_num(prev.life_hours),
                           _num(prev.life_hours) + _logged_hours(session, equipment_id, prev.reading_date, day))
        else:
            life = _num(old_counter_final) if old_counter_final is not None else counter
    else:
        if prev is not None:
            prev_counter = _num(prev.counter_hours)
            if counter < prev_counter - 0.05:
                raise MeterError(
                    f"عدد {hours_text(counter)} از عدد قبلی ({hours_text(prev_counter)} در "
                    f"{_jalali(prev.reading_date)}) کمتر است. اگر ساعت‌شمار عوض یا صفر شده، "
                    f"از «🔁 تعویض ساعت‌شمار» در «ساعت‌شمار دستگاه‌ها» استفاده کنید.")
            days = max(1, (day - day_start(prev.reading_date)).days)
            if counter - prev_counter > MAX_PER_DAY * days + 0.5:
                raise MeterError(
                    f"از {hours_text(prev_counter)} ({_jalali(prev.reading_date)}) تا {hours_text(counter)} "
                    f"{hours_text(counter - prev_counter)} ساعت در {days} روز می‌شود؛ بیشتر از 24 ساعت در روز "
                    f"ممکن نیست. عدد را دوباره نگاه کنید.")
            life = counter + (_num(prev.life_hours) - prev_counter)
        elif nxt is not None:
            life = counter + (_num(nxt.life_hours) - _num(nxt.counter_hours))
        else:
            life = counter
        if nxt is not None and not nxt.is_reset:
            next_counter = _num(nxt.counter_hours)
            if counter > next_counter + 0.05:
                raise MeterError(f"عدد {hours_text(counter)} از عدد ثبت‌شده‌ی بعدی ({hours_text(next_counter)} در "
                                 f"{_jalali(nxt.reading_date)}) بیشتر است.")
            days = max(1, (day_start(nxt.reading_date) - day).days)
            if next_counter - counter > MAX_PER_DAY * days + 0.5:
                raise MeterError(f"تا عدد بعدی ({hours_text(next_counter)} در {_jalali(nxt.reading_date)}) "
                                 f"بیشتر از 24 ساعت در روز می‌شود. عدد را دوباره نگاه کنید.")
    if same is None:
        same = MeterReading(equipment_id=equipment_id, reading_date=day)
        session.add(same)
    same.counter_hours = _dec(counter)
    same.life_hours = _dec(life)
    same.is_reset = bool(reset)
    same.note = (str(note).strip()[:200] or None) if note else None
    same.created_by = user_id
    same.created_at = tehran_now()
    session.flush()
    return same


def delete_reading(session, reading_id) -> MeterReading:
    """Delete a reading. A counter replacement can be deleted only when it is
    the machine's latest reading. Raises MeterError. The caller commits."""
    reading = session.get(MeterReading, reading_id)
    if reading is None:
        raise MeterError("این ثبت پیدا نشد.")
    if reading.is_reset:
        later = (session.query(MeterReading.id)
                 .filter(MeterReading.equipment_id == reading.equipment_id,
                         MeterReading.reading_date > reading.reading_date).first())
        if later is not None:
            raise MeterError("ثبت تعویض ساعت‌شمار را فقط وقتی می‌توان حذف کرد که آخرین ثبت دستگاه باشد.")
    session.delete(reading)
    session.flush()
    return reading


def _jalali(value) -> str:
    try:
        from utils.date_helpers import to_jalali_date_str
        return to_jalali_date_str(value) or ""
    except Exception:
        return value.strftime("%Y-%m-%d") if value else ""


# ---------------------------------------------------------------------------
# plan status
# ---------------------------------------------------------------------------

def plan_status(session, plan, schedule, state=None) -> dict:
    """
    Where a plan stands today. Hours are life hours; *_counter are the
    numbers on the machine's counter.
        trigger_day   the day the work order should be made (None: unknown)
        due_day       estimated day of the PM itself
        reached       the lead point is reached (by real hours or days)
    """
    if state is None:
        state = MachineState(session, schedule.equipment_id, plan)
    today = day_start()
    interval = int(plan.interval_hours or 0)
    lead = lead_of(plan)
    target = _num(plan.next_due_hours)
    trigger = target - interval * lead / 100.0
    life = state.life_now
    rate = state.rate
    estimated = state.life_estimated
    done_day = day_start(plan.time_base_date) if plan.time_base_date is not None else None
    if plan.last_done_hours is not None and done_day is not None and done_day > state.anchor_day:
        # completed after the latest reading: count from the completion
        estimated = max(life, _num(plan.last_done_hours) + rate * max(0, (today - done_day).days))
    reached_hours = life >= trigger - 1e-6
    # no new reading, but by the running rate the lead point has passed: the
    # work order is made anyway (better a little early than a missed PM)
    reached_estimate = not reached_hours and rate > 0 and estimated >= trigger - 1e-6
    # hours
    hours_trigger_day = hours_due_day = None
    if reached_hours or reached_estimate:
        hours_trigger_day = today
    elif rate > 0:
        hours_trigger_day = today + timedelta(days=int(math.ceil((trigger - estimated) / rate)))
    if max(life, estimated) >= target:
        hours_due_day = today
    elif rate > 0:
        hours_due_day = today + timedelta(days=int(math.ceil((target - max(life, estimated)) / rate)))
    # days («or every N days»)
    time_trigger_day = time_due_day = None
    max_days = int(plan.max_days or 0)
    if max_days > 0:
        base = plan.time_base_date or schedule.last_done or plan.base_date or today
        time_due_day = day_start(base) + timedelta(days=max_days)
        time_trigger_day = time_due_day - timedelta(days=int(round(max_days * lead / 100.0)))
    reached_days = time_trigger_day is not None and time_trigger_day <= today
    candidates = [d for d in (hours_trigger_day, time_trigger_day) if d is not None]
    trigger_day = min(candidates) if candidates else None
    reason = None
    if trigger_day is not None:
        reason = "hours" if hours_trigger_day is not None and trigger_day == hours_trigger_day else "days"
    due_candidates = [d for d in (hours_due_day, time_due_day) if d is not None]
    return {
        "interval_hours": interval,
        "lead_percent": lead,
        "max_days": max_days or None,
        "life_now": round(life, 1),
        "target": round(target, 1),
        "trigger": round(trigger, 1),
        "remaining_hours": round(target - life, 1),
        "meter_hours": round(state.counter(life), 1),             # counter numbers
        "next_due_hours": round(state.counter(target), 1),
        "trigger_counter": round(state.counter(trigger), 1),
        "last_done_hours": (round(state.counter(plan.last_done_hours), 1)
                            if plan.last_done_hours is not None else None),
        "reached": reached_hours or reached_estimate or reached_days,
        "reached_hours": reached_hours,
        "reached_estimate": reached_estimate,
        "reached_days": reached_days,
        "estimated_hours": round(estimated, 1),
        "trigger_day": trigger_day,
        "due_day": min(due_candidates) if due_candidates else None,
        "time_due_day": time_due_day,
        "reason": reason,
        "rate": round(rate, 2),
        "estimated": estimated > life + 0.05,
        "last_reading_day": day_start(state.last_reading.reading_date) if state.last_reading else None,
        "last_reading_counter": _num(state.last_reading.counter_hours) if state.last_reading else None,
        "has_data": state.has_data,
    }


def _work_order_exists(session, schedule_id, scheduled_date) -> bool:
    if scheduled_date is None:
        return False
    from database.work_order import WorkOrder
    return session.query(WorkOrder.id).filter(
        WorkOrder.schedule_id == schedule_id,
        WorkOrder.scheduled_date == scheduled_date,
    ).first() is not None


_KEEP = object()


def _due_date_for(session, plan, schedule, state=None):
    """New next_due for the schedule; _KEEP to leave it unchanged."""
    if _work_order_exists(session, schedule.id, schedule.next_due):
        return _KEEP          # this cycle's work order exists: wait for its approval
    status = plan_status(session, plan, schedule, state)
    now = tehran_now()
    today = day_start(now)
    if status["reached"]:
        if schedule.next_due is not None and schedule.next_due <= now:
            return _KEEP      # already due; the generator makes the work order
        return today
    new_due = _next_due(status)
    if new_due == (day_start(schedule.next_due) if schedule.next_due is not None else None):
        return _KEEP
    return new_due


def _next_due(status):
    """pm_schedules.next_due for a plan status (the day to make the work order)."""
    today = day_start()
    if status["reached"]:
        return today
    day = status["trigger_day"]
    if day is None:
        return None           # no estimate yet: made when a reading reaches the lead point
    return max(day, today)


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------

def plan_info(session, plan, equipment_id, schedule=None) -> dict:
    if schedule is None:
        from database.models import PMSchedule
        schedule = session.get(PMSchedule, plan.schedule_id)
    return plan_status(session, plan, schedule, MachineState(session, equipment_id, plan))


def get_plan_info(schedule_id, equipment_id, session_factory=None):
    """dict for the PM dialog, or None."""
    if not available(session_factory):
        return None
    session = _session_factory(session_factory)()
    try:
        plan = session.get(PMMeterPlan, schedule_id)
        return plan_info(session, plan, equipment_id) if plan else None
    except Exception as exc:
        print("PM meter: read failed:", exc)
        return None
    finally:
        session.close()


def attach_info(records, session_factory=None) -> None:
    """Add interval_hours / meter_hours ... to the "hours" PM dicts (in place)."""
    wanted = [r for r in records if is_hours(r.get("frequency")) and r.get("id") is not None]
    if not wanted or not available(session_factory):
        return
    session = _session_factory(session_factory)()
    try:
        from database.models import PMSchedule
        ids = [r["id"] for r in wanted]
        plans, schedules = {}, {}
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            for plan in session.query(PMMeterPlan).filter(PMMeterPlan.schedule_id.in_(chunk)):
                plans[plan.schedule_id] = plan
            for schedule in session.query(PMSchedule).filter(PMSchedule.id.in_(chunk)):
                schedules[schedule.id] = schedule
        for record in wanted:
            plan = plans.get(record["id"])
            schedule = schedules.get(record["id"])
            if plan is not None and schedule is not None:
                record.update(plan_info(session, plan, schedule.equipment_id, schedule))
    except Exception as exc:
        print("PM meter: list info failed:", exc)
    finally:
        session.close()


def plans_info(schedule_ids, session_factory=None) -> dict:
    """{schedule_id: plan_status dict} for lists (one session, one state per machine)."""
    if not schedule_ids or not available(session_factory):
        return {}
    session = _session_factory(session_factory)()
    out = {}
    try:
        from database.models import PMSchedule
        ids = list(schedule_ids)
        rows = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            rows += (session.query(PMSchedule, PMMeterPlan)
                     .join(PMMeterPlan, PMMeterPlan.schedule_id == PMSchedule.id)
                     .filter(PMSchedule.id.in_(chunk)).all())
        readings = {}
        for schedule, plan in rows:
            if schedule.equipment_id not in readings:
                readings[schedule.equipment_id] = _readings(session, schedule.equipment_id)
            state = MachineState(session, schedule.equipment_id, plan, readings[schedule.equipment_id])
            out[schedule.id] = plan_status(session, plan, schedule, state)
    except Exception as exc:
        print("PM meter: plans info failed:", exc)
    finally:
        session.close()
    return out


def save_plan(session, schedule, interval_hours, reading, next_due_hours,
              lead_percent=None, max_days=None, user_id=None) -> None:
    """
    Create / update the plan of `schedule` inside the caller's session (the
    caller commits). Numbers from the PM form are COUNTER numbers:
      reading         the machine's counter today, or None for "unchanged";
                      a new number is also saved as today's reading
      next_due_hours  counter number of the next PM
    Raises MeterError when the reading cannot be saved.
    """
    interval_hours = int(interval_hours)
    if interval_hours <= 0:
        raise MeterError("تعداد ساعت بین دو PM باید بیشتر از صفر باشد.")
    lead = DEFAULT_LEAD if lead_percent is None else max(0, min(MAX_LEAD, int(lead_percent)))
    max_days = int(max_days) if max_days else None
    plan = session.get(PMMeterPlan, schedule.id)
    today = day_start()
    if reading is not None:
        add_reading(session, schedule.equipment_id, today, reading, user_id=user_id,
                    note=f"از فرم برنامه PM «{(schedule.title or '')[:120]}»")
    state = MachineState(session, schedule.equipment_id, plan)
    life_now = state.life_now
    next_life = state.life(next_due_hours) if next_due_hours is not None else life_now + interval_hours
    if plan is None:
        plan = PMMeterPlan(schedule_id=schedule.id, interval_hours=interval_hours,
                           base_hours=_dec(life_now), base_date=today, next_due_hours=_dec(next_life),
                           lead_percent=lead, max_days=max_days,
                           time_base_date=day_start(schedule.last_done) if schedule.last_done else today)
        session.add(plan)
    else:
        if reading is not None:
            plan.base_hours = _dec(life_now)
            plan.base_date = today
        plan.interval_hours = interval_hours
        plan.next_due_hours = _dec(next_life)
        plan.lead_percent = lead
        if max_days and not plan.max_days:
            plan.time_base_date = day_start(schedule.last_done) if schedule.last_done else today
        plan.max_days = max_days
        if plan.time_base_date is None:
            plan.time_base_date = day_start(schedule.last_done) if schedule.last_done else today
    session.flush()
    new_due = _due_date_for(session, plan, schedule, MachineState(session, schedule.equipment_id, plan))
    if new_due is not _KEEP:
        schedule.next_due = new_due


def after_completion(session, schedule, completion_date, session_factory=None) -> bool:
    """
    Called by PMRepository.update_after_completion inside its session.
    Returns True when the schedule is hour based (next_due already set).
    """
    if not is_hours(schedule.frequency) or not available(session_factory):
        return False
    plan = session.get(PMMeterPlan, schedule.id)
    if plan is None:
        return False
    done_day = day_start(completion_date)
    done_life = life_at(session, schedule.equipment_id, done_day, plan)
    plan.last_done_hours = _dec(done_life)
    plan.next_due_hours = _dec(done_life + int(plan.interval_hours or 0))
    plan.time_base_date = done_day
    session.flush()
    schedule.last_done = completion_date
    schedule.next_due = _next_due(plan_status(session, plan, schedule))
    return True


_last_full_sync = 0.0


def sync_schedules(session_factory=None, equipment_ids=None, min_interval=None) -> int:
    """Move next_due of the active hour-based PMs (see the module notes).
    min_interval (seconds): the automatic PM service (every 10 s on every
    computer) syncs all machines at most this often; saving a reading, the PM
    form and a final approval update their own PM at once anyway."""
    global _last_full_sync
    if not available(session_factory):
        return 0
    if min_interval and not equipment_ids:
        import time as _time
        if _time.monotonic() - _last_full_sync < min_interval:
            return 0
        _last_full_sync = _time.monotonic()
    from database.models import PMSchedule
    session = _session_factory(session_factory)()
    changed = 0
    try:
        query = (
            session.query(PMSchedule, PMMeterPlan)
            .join(PMMeterPlan, PMMeterPlan.schedule_id == PMSchedule.id)
            .filter(PMSchedule.is_active == True)   # noqa: E712
        )
        if equipment_ids:
            query = query.filter(PMSchedule.equipment_id.in_(list(equipment_ids)))
        readings = {}
        for schedule, plan in query.all():
            if not is_hours(schedule.frequency):
                continue
            if schedule.equipment_id not in readings:
                readings[schedule.equipment_id] = _readings(session, schedule.equipment_id)
            state = MachineState(session, schedule.equipment_id, plan, readings[schedule.equipment_id])
            new_due = _due_date_for(session, plan, schedule, state)
            if new_due is not _KEEP:
                schedule.next_due = new_due
                changed += 1
        if changed:
            session.commit()
    except Exception as exc:
        session.rollback()
        print("PM meter: sync failed:", exc)
    finally:
        session.close()
    return changed


def work_order_note(session, schedule) -> str:
    """A line for the description of an automatic PM work order (or "")."""
    try:
        if not is_hours(schedule.frequency) or not available():
            return ""
        plan = session.get(PMMeterPlan, schedule.id)
        if plan is None:
            return ""
        st = plan_status(session, plan, schedule)
        parts = [f"PM بر اساس ساعت کار: {frequency_label(plan.interval_hours, plan.max_days)}"]
        parts.append(f"سررسید در ساعت‌شمار {hours_text(st['next_due_hours'])}")
        if st["last_reading_day"] is not None:
            parts.append(f"آخرین عدد ثبت‌شده {hours_text(st['last_reading_counter'])} "
                         f"({_jalali(st['last_reading_day'])})")
        parts.append(f"مانده {hours_text(max(0.0, st['remaining_hours']))} ساعت")
        if st["reason"] == "days" and st["time_due_day"] is not None:
            parts.append(f"سررسید زمانی {_jalali(st['time_due_day'])}")
        return " | ".join(parts)
    except Exception as exc:
        print("PM meter: note failed:", exc)
        return ""


# ---------------------------------------------------------------------------
# readings page
# ---------------------------------------------------------------------------

def overview(session_factory=None, only_with_plans=True, text_filter="") -> list:
    """Rows of the readings page: one per machine."""
    if not available(session_factory):
        return []
    from database.models import Equipment, PMSchedule
    session = _session_factory(session_factory)()
    try:
        plan_rows = (session.query(PMSchedule, PMMeterPlan)
                     .join(PMMeterPlan, PMMeterPlan.schedule_id == PMSchedule.id)
                     .filter(PMSchedule.is_active == True)        # noqa: E712
                     .all())
        by_eq = {}
        for schedule, plan in plan_rows:
            if is_hours(schedule.frequency):
                by_eq.setdefault(schedule.equipment_id, []).append((schedule, plan))
        query = session.query(Equipment)
        if only_with_plans:
            if not by_eq:
                return []
            query = query.filter(Equipment.id.in_(list(by_eq)))
        machines = query.order_by(Equipment.name.asc()).all()
        # latest reading of every machine in one query
        last_day = dict(session.query(MeterReading.equipment_id, func.max(MeterReading.reading_date))
                        .group_by(MeterReading.equipment_id).all())
        out = []
        today = day_start()
        needle = (text_filter or "").strip().lower()
        for eq in machines:
            if needle and needle not in f"{eq.name or ''} {eq.code or ''}".lower():
                continue
            pairs = by_eq.get(eq.id, [])
            row = {"equipment_id": eq.id, "name": eq.name or "", "code": eq.code or "",
                   "plans": [], "last_counter": None, "last_day": None, "days": None,
                   "stale": False, "rate": None}
            if eq.id in last_day or pairs:
                readings = _readings(session, eq.id)
                if readings:
                    last = readings[-1]
                    row["last_counter"] = _num(last.counter_hours)
                    row["last_day"] = day_start(last.reading_date)
                    row["days"] = (today - row["last_day"]).days
                for schedule, plan in pairs:
                    state = MachineState(session, eq.id, plan, readings)
                    st = plan_status(session, plan, schedule, state)
                    st.update({"schedule_id": schedule.id, "title": schedule.title or "",
                               "next_due": schedule.next_due})
                    row["plans"].append(st)
                    row["rate"] = st["rate"]
                if pairs and (row["days"] is None or row["days"] > STALE_DAYS):
                    row["stale"] = True
            out.append(row)
        return out
    finally:
        session.close()


def history(equipment_id, session_factory=None, limit=300) -> list:
    if not available(session_factory):
        return []
    from database.models import User
    session = _session_factory(session_factory)()
    try:
        rows = (session.query(MeterReading)
                .filter(MeterReading.equipment_id == equipment_id)
                .order_by(MeterReading.reading_date.desc())
                .limit(limit).all())
        users = {}
        ids = {r.created_by for r in rows if r.created_by}
        if ids:
            users = {u.id: (u.full_name or u.username) for u in
                     session.query(User).filter(User.id.in_(list(ids)))}
        out = []
        for i, r in enumerate(rows):
            older = rows[i + 1] if i + 1 < len(rows) else None
            gain = None
            if older is not None:
                gain = _num(r.life_hours) - _num(older.life_hours)
            out.append({"id": r.id, "day": day_start(r.reading_date), "counter": _num(r.counter_hours),
                        "life": _num(r.life_hours), "gain": gain, "reset": bool(r.is_reset),
                        "note": r.note or "", "by": users.get(r.created_by, ""),
                        "latest": i == 0})
        return out
    finally:
        session.close()


def stale_machines(session_factory=None) -> list:
    """Machines with an active hour PM and no reading for STALE_DAYS days."""
    try:
        return [r for r in overview(session_factory, only_with_plans=True) if r["stale"]]
    except Exception as exc:
        print("PM meter: stale check failed:", exc)
        return []


def latest_counter(equipment_id, session_factory=None):
    """(counter number, day) of the machine's latest reading, or None."""
    if not equipment_id or not available(session_factory):
        return None
    session = _session_factory(session_factory)()
    try:
        r = (session.query(MeterReading)
             .filter(MeterReading.equipment_id == equipment_id)
             .order_by(MeterReading.reading_date.desc())
             .first())
        return (_num(r.counter_hours), day_start(r.reading_date)) if r else None
    finally:
        session.close()


def save_readings(entries, user_id=None, session_factory=None):
    """
    Readings page: entries = [(equipment_id, day, counter)]. Each is saved on
    its own (one bad number does not stop the others).
    Returns (saved [(equipment_id, counter)], errors [(equipment_id, message)]).
    """
    saved, errors = [], []
    factory = _session_factory(session_factory)
    for equipment_id, day, counter in entries:
        session = factory()
        try:
            add_reading(session, equipment_id, day, counter, user_id=user_id)
            session.commit()
            saved.append((equipment_id, counter))
        except MeterError as exc:
            session.rollback()
            errors.append((equipment_id, str(exc)))
        except Exception as exc:
            session.rollback()
            errors.append((equipment_id, f"خطای پایگاه داده: {exc}"))
        finally:
            session.close()
    return saved, errors


def not_overdue_ids(session_factory=None) -> set:
    """
    Active hour-based PMs whose next_due has passed only because their work
    order is made early (the last 10 %): the machine has not reached the
    target hours and the days limit has not passed. Overdue counts and the
    «معوق» filter leave them out (they are counted overdue only when they are).
    """
    try:
        if not available(session_factory):
            return set()
        from database.models import PMSchedule
        session = _session_factory(session_factory)()
        try:
            ids = [i for (i,) in session.query(PMSchedule.id).filter(
                PMSchedule.is_active == True,            # noqa: E712
                PMSchedule.frequency == HOURS,
                PMSchedule.next_due != None,             # noqa: E711
                PMSchedule.next_due <= tehran_now())]
        finally:
            session.close()
        if not ids:
            return set()
        today = day_start()
        out = set()
        for sid, st in plans_info(ids, session_factory).items():
            time_passed = st.get("time_due_day") is not None and st["time_due_day"] <= today
            # real hours, or the estimate when no new reading came
            hours = max(st["life_now"], st.get("estimated_hours", st["life_now"]))
            if st["target"] - hours > 0 and not time_passed:
                out.add(sid)
        return out
    except Exception as exc:
        print("PM meter: overdue check failed:", exc)
        return set()
