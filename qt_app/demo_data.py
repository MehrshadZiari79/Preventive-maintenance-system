"""Sample data for the local demo database (made-up, dairy plant)."""

from __future__ import annotations

import datetime as dt
import importlib
import pkgutil
import random

MACHINES = [
    ("پاستوریزاتور شیر", "پاستوریزاتور"), ("هموژنایزر", "هموژنایزر"),
    ("دستگاه پرکن ماست", "پرکن"), ("Tetra Pak A3", "بسته‌بندی"),
    ("کمپرسور سردخانه", "کمپرسور"), ("دیگ بخار", "تأسیسات"),
    ("برج خنک‌کن", "تأسیسات"), ("مخزن شیر خام", "مخزن"), ("سپراتور", "سپراتور"),
    ("سیستم CIP", "شستشو"), ("پمپ سانتریفیوژ", "پمپ"), ("دستگاه پرکن دوغ", "پرکن"),
    ("نوار نقاله", "انتقال"), ("تابلو برق اصلی", "برق"), ("چیلر آب یخ", "کمپرسور"),
]
HALLS = ["سالن تولید ۱", "سالن تولید ۲", "سالن بسته‌بندی", "موتورخانه", "سردخانه"]
DEPARTMENTS = ["مکانیک", "برق", "تأسیسات", "ابزار دقیق", "تولید"]
FIRST = ["علی", "رضا", "محمد", "حسین", "مهدی", "امیر", "سعید", "حمید", "مجید", "جواد",
         "زهرا", "مریم", "فاطمه", "نرگس"]
LAST = ["رضایی", "محمدی", "حسینی", "کریمی", "احمدی", "موسوی", "جعفری", "صادقی",
        "رحیمی", "نوری", "قاسمی", "اکبری"]
FAULTS = ["لرزش غیرعادی", "نشتی روغن", "تعویض تسمه", "قطع برق موتور", "صدای غیرعادی بلبرینگ",
          "خرابی سنسور دما", "گرفتگی فیلتر", "تنظیم فشار", "تعویض واشر", "خرابی شیر برقی",
          "کالیبراسیون ترمومتر", "تعویض کوپلینگ", "Error E-21 on HMI", "روانکاری زنجیر"]


def build(engine, seed=7):
    import database
    for module in pkgutil.iter_modules(database.__path__):
        try:
            importlib.import_module("database." + module.name)
        except Exception:
            pass
    from auth.passwords import hash_password
    from database.db import SessionLocal
    from database.models import (Base, Department, Equipment, PMSchedule,
                                 Personnel, SparePart, User)
    from database.work_order import (WorkOrder, WorkOrderPriority, WorkOrderStatus,
                                     WorkOrderType)
    from utils.date_helpers import tehran_now

    import database.equipment_files  # noqa: F401  (their tables in the demo database too)
    import database.wo_parts  # noqa: F401
    Base.metadata.create_all(engine)
    from database.equipment_files import ensure_demo
    ensure_demo(engine)
    rnd = random.Random(seed)
    now = tehran_now().replace(microsecond=0)
    s = SessionLocal()
    try:
        s.add_all([
            User(username="admin", password_hash=hash_password("admin"),   # main admin password comes from db_secrets.py
                 full_name="مدیر سیستم", role="admin", is_active=True),
            User(username="tech", password_hash=hash_password("1234"),
                 full_name="علی رضایی", role="technician", is_active=True),
        ])
        deps = [Department(name=n) for n in DEPARTMENTS]
        s.add_all(deps)
        s.flush()
        people = [Personnel(personnel_code=f"P{100 + i}",
                            full_name=f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                            department_id=rnd.choice(deps[:4]).id) for i in range(28)]
        s.add_all(people)
        eqs = []
        for i in range(60):
            name, cat = MACHINES[i % len(MACHINES)]
            eqs.append(Equipment(code=f"EQ-{1001 + i}", name=f"{name} {i // len(MACHINES) + 1}",
                                 category=cat, location=rnd.choice(HALLS),
                                 status=rnd.choice(["operational"] * 8 + ["maintenance", "breakdown"]),
                                 criticality_level=rnd.choice(["low", "medium", "high", "critical"])))
        s.add_all(eqs)
        s.flush()
        for i in range(90):
            eq = rnd.choice(eqs)
            freq, days = rnd.choice([("weekly", 7), ("monthly", 30), ("quarterly", 90), ("annual", 365)])
            s.add(PMSchedule(title=f"سرویس دوره‌ای {eq.name}", equipment_id=eq.id,
                             department_id=rnd.choice(deps[:4]).id, frequency=freq, interval_days=days,
                             next_due=now + dt.timedelta(days=rnd.randint(-15, 60)),
                             last_done=now - dt.timedelta(days=rnd.randint(1, days)),
                             is_active=True, checklist="بازدید چشمی\nروانکاری\nتست عملکرد"))
        statuses = ([WorkOrderStatus.APPROVED] * 10 + [WorkOrderStatus.COMPLETED] * 2
                    + [WorkOrderStatus.PENDING] * 2 + [WorkOrderStatus.IN_PROGRESS] * 2
                    + [WorkOrderStatus.PENDING_APPROVAL, WorkOrderStatus.FINISH_REQUESTED,
                       WorkOrderStatus.REJECTED])
        types = ([WorkOrderType.PM] * 5 + [WorkOrderType.CORRECTIVE] * 4
                 + [WorkOrderType.EMERGENCY] * 2 + [WorkOrderType.INSPECTION])
        for i in range(2600):
            created = now - dt.timedelta(days=rnd.random() ** 1.3 * 700, hours=rnd.randint(0, 23))
            wo_type = rnd.choice(types)
            eq = rnd.choice(eqs)
            status = rnd.choice(statuses)
            if created > now - dt.timedelta(days=20) and rnd.random() < 0.5:
                status = rnd.choice([WorkOrderStatus.PENDING, WorkOrderStatus.IN_PROGRESS,
                                     WorkOrderStatus.PENDING_APPROVAL])
            fault = rnd.choice(FAULTS)
            wo = WorkOrder(
                equipment_id=eq.id, department_id=rnd.choice(deps[:4]).id,
                type=wo_type, status=status,
                priority=rnd.choice(list(WorkOrderPriority)),
                title=(f"سرویس دوره‌ای {eq.name}" if wo_type == WorkOrderType.PM else fault),
                description=f"{fault} در {eq.name}، {eq.location}. بررسی و رفع عیب.",
                emergency_reported_by=f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
                scheduled_date=created, created_at=created,
                deadline=created + dt.timedelta(days=rnd.randint(1, 10)),
                failure_report_time=None if wo_type == WorkOrderType.PM else created,
            )
            if status == WorkOrderStatus.IN_PROGRESS:
                wo.start_time = min(now, created + dt.timedelta(hours=rnd.randint(1, 30)))
            if status in (WorkOrderStatus.COMPLETED, WorkOrderStatus.APPROVED,
                          WorkOrderStatus.FINISH_REQUESTED):
                wo.start_time = created + dt.timedelta(hours=rnd.randint(1, 30))
                wo.end_time = wo.start_time + dt.timedelta(minutes=rnd.randint(20, 600))
                team = [p for p in people if p.department_id == wo.department_id] or people
                wo.completers = rnd.sample(team, min(len(team), rnd.randint(1, 3)))
                wo.manual_cost = rnd.choice([0, 0, 0, 250000, 800000, 1500000, 4200000])
            s.add(wo)
        for i in range(180):
            s.add(SparePart(part_number=f"SP-{2001 + i}", name=f"قطعه یدکی {i + 1}",
                            category=rnd.choice(["بلبرینگ", "تسمه", "واشر", "سنسور", "فیلتر"]),
                            unit="عدد", min_stock=3, current_stock=rnd.randint(0, 25),
                            unit_price=rnd.randint(5, 900) * 10000))
        s.flush()
        _more(s, rnd, now, deps, people, eqs)
        _meters(s, now, deps, eqs)
        s.commit()
    finally:
        s.close()


def _more(s, rnd, now, deps, people, eqs):
    """Repair requests, inspections, machine hours, activity log, more users."""
    from database.models import (ActivityLog, Inspection, InspectionCheckpoint, InspectionResult,
                                 InspectionTemplate, ProductionLog, RepairRequestCompletion,
                                 RepairRequestDocument, User)
    from auth.passwords import hash_password

    users = [User(username=u, password_hash=hash_password("1234"), full_name=n, role=r,
                  is_active=a, personnel_code=c, service_unit=unit, created_at=now - dt.timedelta(days=d))
             for u, n, r, a, c, unit, d in (
                 ("manager", "مریم کریمی", "manager", True, "1203", "فنی", 300),
                 ("prod", "سعید نوری", "production_expert", True, "1410", "تولید", 200),
                 ("tech2", "حمید قاسمی", "technician", True, "1522", "برق", 150),
                 ("old.user", "کاربر قدیمی", "technician", False, "1001", "مکانیک", 600))]
    s.add_all(users)
    s.flush()

    units = ["تولید ماست", "تولید شیر", "بسته‌بندی", "انبار", "آزمایشگاه", "تأسیسات"]
    for i in range(140):
        when = now - dt.timedelta(days=rnd.random() ** 1.4 * 300, hours=rnd.randint(0, 23))
        eq = rnd.choice(eqs)
        doc = RepairRequestDocument(
            requesting_unit=rnd.choice(units), equipment_name=eq.name, breakdown_datetime=when,
            operator_name=f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
            requester_name=f"{rnd.choice(FIRST)} {rnd.choice(LAST)}",
            request_description=f"{rnd.choice(FAULTS)} - لطفاً بررسی شود.",
            department_id=rnd.choice(deps[:4]).id, created_at=when)
        s.add(doc)
        if when < now - dt.timedelta(days=3) or rnd.random() < 0.3:
            s.flush()
            done = RepairRequestCompletion(
                repair_request_id=doc.id, completion_datetime=when + dt.timedelta(hours=rnd.randint(1, 48)),
                finish_notes="رفع عیب و تست عملکرد انجام شد.", manual_cost=rnd.randint(0, 40) * 100000,
                delay_minutes=rnd.choice([None, None, 30, 120]))
            team = [p for p in people if p.department_id == doc.department_id] or people
            done.personnel = rnd.sample(team, min(len(team), rnd.randint(1, 2)))
            s.add(done)

    templates = []
    for name, eq in (("بازرسی روزانه پاستوریزاتور", eqs[0]), ("بازرسی هفتگی کمپرسور", eqs[4]),
                     ("بازرسی ایمنی دیگ بخار", eqs[5]), ("بازرسی ماهانه تابلو برق", eqs[13])):
        tpl = InspectionTemplate(name=name, equipment_id=eq.id, frequency="weekly", is_active=True,
                                 description="چک‌لیست استاندارد")
        s.add(tpl)
        s.flush()
        cps = [InspectionCheckpoint(template_id=tpl.id, title=t, checkpoint_type=k, order_number=n)
               for n, (t, k) in enumerate((("دمای کارکرد", "measurement"), ("نشتی", "visual"),
                                           ("صدای غیرعادی", "functional"), ("حفاظ ایمنی", "safety")), 1)]
        s.add_all(cps)
        templates.append((tpl, eq, cps))
    s.flush()
    for i in range(160):
        tpl, eq, cps = rnd.choice(templates)
        start = now - dt.timedelta(days=rnd.random() * 200, hours=rnd.randint(0, 12))
        status = rnd.choice(["completed"] * 8 + ["in_progress", "cancelled"])
        results = [rnd.choice(["pass"] * 6 + ["fail", "partial"]) for _ in cps]
        overall = ("fail" if "fail" in results else "partial" if "partial" in results else "pass")
        ins = Inspection(template_id=tpl.id, equipment_id=eq.id, inspector_id=users[2].id,
                         started_at=start, status=status,
                         completed_at=start + dt.timedelta(minutes=rnd.randint(10, 60)) if status == "completed" else None,
                         overall_result=overall if status == "completed" else None, created_at=start)
        s.add(ins)
        if status == "completed":
            s.flush()
            for cp, res in zip(cps, results):
                s.add(InspectionResult(inspection_id=ins.id, checkpoint_id=cp.id, result=res,
                                       comment="نیاز به پیگیری" if res != "pass" else None))

    for eq in eqs[:20]:
        for back in range(60):
            day = (now - dt.timedelta(days=back)).replace(hour=0, minute=0, second=0)
            planned = rnd.choice([16, 16, 24, 8])
            down = rnd.choice([0] * 6 + [0.5, 1, 2, 3.5])
            s.add(ProductionLog(equipment_id=eq.id, log_date=day, planned_hours=planned,
                                operating_hours=max(0, planned - down), downtime_hours=down,
                                output_units=rnd.randint(2000, 9000)))

    actions = ["create", "update", "delete", "login", "approve"]
    entities = ["work_order", "equipment", "pm_schedule", "spare_part", "user", "repair_request"]
    for i in range(700):
        who = rnd.choice(users[:3])
        entity = rnd.choice(entities)
        s.add(ActivityLog(user_id=who.id, username=who.username, action=rnd.choice(actions),
                          entity_type=entity, entity_id=rnd.randint(1, 2600),
                          details=f"تغییر در {entity} توسط {who.full_name}",
                          created_at=now - dt.timedelta(minutes=rnd.randint(1, 60 * 24 * 120))))


def _meters(s, now, deps, eqs):
    """Hour-meter readings and PMs by running hours (database/pm_meter.py)."""
    from database import pm_meter as M
    from database.models import PMSchedule
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def readings(eq, start_value, per_week, weeks, last_days_ago=0, reset_at=None):
        value = start_value
        life = start_value
        for w in range(weeks, -1, -1):
            day = today - dt.timedelta(days=last_days_ago + 7 * w)
            if w != weeks:
                value += per_week
                life += per_week
            counter = value
            reset = False
            if reset_at is not None and w == reset_at:
                value = 0 + per_week // 3          # new counter
                counter, reset = value, True
            s.add(M.MeterReading(equipment_id=eq.id, reading_date=day, counter_hours=counter,
                                 life_hours=life, is_reset=reset,
                                 note="تعویض ساعت‌شمار" if reset else None, created_at=day))
        return life, value

    def pm(eq, title, interval, next_due_life, lead=10, max_days=None, time_base_days=0, last_done_life=None):
        sch = PMSchedule(title=title, equipment_id=eq.id, frequency="hours", interval_days=30,
                         next_due=None, is_active=True, department_id=deps[0].id,
                         checklist="تعویض روغن و فیلتر، بازدید تسمه‌ها", created_at=now - dt.timedelta(days=120))
        s.add(sch)
        s.flush()
        s.add(M.PMMeterPlan(schedule_id=sch.id, interval_hours=interval, base_hours=0,
                            base_date=today - dt.timedelta(days=200), next_due_hours=next_due_life,
                            last_done_hours=last_done_life, lead_percent=lead, max_days=max_days,
                            time_base_date=today - dt.timedelta(days=time_base_days)))

    machines = eqs[20:26]
    life, _ = readings(machines[0], 1200, 110, 8)                   # ~2080: next PM at 3000
    pm(machines[0], "سرویس 2000 ساعته کمپرسور", 2000, 3000, last_done_life=1000, time_base_days=150)
    life, _ = readings(machines[1], 900, 70, 8)                     # 1460: in the last 10 % of 1500
    pm(machines[1], "تعویض روغن هر 500 ساعت", 500, 1500, last_done_life=1000, time_base_days=50)
    life, _ = readings(machines[2], 300, 40, 8)                     # 620 of 1000, but 90 days almost up
    pm(machines[2], "سرویس 1000 ساعت یا 3 ماه", 1000, 1300, max_days=90, last_done_life=300,
       time_base_days=85)
    life, _ = readings(machines[3], 5000, 120, 5, last_days_ago=20)   # no reading for 20 days
    pm(machines[3], "سرویس 1500 ساعته", 1500, 6800, last_done_life=5300, time_base_days=60)
    life, _ = readings(machines[4], 7000, 90, 8, reset_at=3)         # counter replaced 3 weeks ago
    pm(machines[4], "سرویس 4000 ساعته", 4000, 10500, last_done_life=6500, time_base_days=100)
    s.flush()
