"""
Gela PM System - add the new tables from your own PC
====================================================

    db_setup.bat            (double-click)

Runs, against PM_Database on the server:
    deploy\\add_machine_shift_tables.sql   machine-hours shift log tables
    deploy\\add_pm_meter_table.sql         PM by machine running hours + hour-meter readings
    deploy\\add_work_order_finish_tables.sql  finish report details (v2.5.0)
    deploy\\add_equipment_files.sql      equipment photos / files, weight as text,
                                         PM period extension (v2.5.2.3)
    deploy\\add_work_order_parts.sql     spare parts used in work orders (v2.5.2.4)

Each script only ADDS new tables / columns (nothing existing is changed) and
is safe to run again: when its tables and columns already exist it is skipped.

It runs as the application's own login, so the new tables sit next to the
existing ones.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# (script, tables it creates, what it gives the users, {table: columns it adds})
SCRIPTS = (
    ("add_machine_shift_tables.sql", ("machine_shift_logs", "machine_downtime_events"),
     "Machine hours now saves shifts and stop reasons.", {}),
    ("add_pm_meter_table.sql", ("pm_meter_plans", "equipment_meter_readings"),
     "PM by machine running hours (or hours / days, whichever comes first) and the page "
     "«ساعت‌شمار دستگاه‌ها» are now available.",
     {"pm_meter_plans": ("lead_percent", "max_days", "time_base_date")}),
    ("add_work_order_finish_tables.sql", ("work_order_finish", "work_order_labor"),
     "Finish reports now keep the problem description, hours per person and failure cause.", {}),
    ("add_equipment_files.sql", ("equipment_attachments", "pm_schedule_extensions"),
     "Equipment photos / files, the weight as text and «تمدید دوره» of PM are now available.",
     {"equipment": ("weight_text",)}),
    ("add_work_order_parts.sql", ("work_order_parts",),
     "Spare parts used in work orders can now be recorded and reported.", {}),
)


def connect_like_app():
    """Exactly the connection the application uses (database/db.py)."""
    from database import db as appdb
    raw = appdb.get_engine().raw_connection()
    driver = getattr(raw, "driver_connection", None) or getattr(raw, "connection", raw)
    driver.autocommit(True)
    return driver


def tables_exist(cur, tables):
    for name in tables:
        cur.execute("SELECT OBJECT_ID(%s)", (name,))
        if cur.fetchone()[0] is None:
            return False
    return True


def columns_exist(cur, columns):
    for table, names in (columns or {}).items():
        for name in names:
            cur.execute("SELECT COLUMNPROPERTY(OBJECT_ID(%s), %s, 'ColumnId')", (table, name))
            if cur.fetchone()[0] is None:
                return False
    return True


def run_script(cur, sql_file):
    sql = sql_file.read_text(encoding="utf-8-sig")
    # split on lines that contain only GO (as SSMS does)
    for batch in re.split(r"(?im)^\s*GO\s*$", sql):
        if batch.strip():
            cur.execute(batch)
            while cur.nextset():
                pass


def setup_one(cur, user, script, tables, done_text, columns=None):
    """True when the tables (and columns) exist afterwards."""
    if tables_exist(cur, tables) and columns_exist(cur, columns):
        print(f"\n{script}: the tables already exist - nothing to do.")
        return True
    print(f"\n{script}: creating {', '.join(tables)} as {user} ...")
    try:
        run_script(cur, ROOT / "deploy" / script)
    except Exception as exc:
        print(f"  Not allowed / failed: {exc}")
        return False
    if tables_exist(cur, tables) and columns_exist(cur, columns):
        print(f"  Done: {', '.join(tables)} ready.")
        print(f"  {done_text}")
        return True
    print("  The tables are still missing - see the messages above.")
    return False


def main():
    from database import db as appdb
    print("=" * 60)
    print(" PM System - database tables")
    print(f" server {appdb._server}, database {appdb._database}")
    print("=" * 60)

    # always as the app login: the tables must sit next to its tables
    user = appdb._username
    try:
        conn = connect_like_app()
    except Exception as exc:
        print(f"  Cannot connect as {user}: {exc}")
        print("\nNot done. Send the message above to the developer.")
        return 1
    ok = True
    try:
        cur = conn.cursor()
        for script, tables, done_text, columns in SCRIPTS:
            ok = setup_one(cur, user, script, tables, done_text, columns) and ok
    finally:
        conn.close()
    if ok:
        print("\nAll done.")
        return 0
    print("\nNot done. Send the message above to the developer.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
