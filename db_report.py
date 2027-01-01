"""
Gela PM System - database health report (READ ONLY)
===================================================

    db_report.bat           (double-click on the build PC)

Connects to PM_Database exactly like the application does
(database/db_secrets.py) and writes  db_report_<date>.txt  next to this file:

  * SQL Server version, edition, compatibility level, recovery model
  * data / log file sizes and how full they are, last backups
  * every table: rows, data size, index size
  * every index with its columns, and indexes that duplicate another one
  * which indexes the program needs and whether they exist
  * how much space the long text columns use, rows per year
  * how old the statistics are

It ONLY reads.  Nothing in the database is created, changed or deleted, and
no password is written to the report.  Send the report file to the developer.
Works on SQL Server 2000 and newer.
"""

from __future__ import annotations

import datetime as _dt
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

# Indexes the program relies on: table -> leading columns it filters, joins
# or sorts by.  An index whose FIRST column is the listed one serves it.
NEEDED_INDEXES = [
    ("work_orders", "status", "lists and dashboard by status"),
    ("work_orders", "scheduled_date", "work-order dates, overdue"),
    ("work_orders", "created_at", "reports by date range"),
    ("work_orders", "end_time", "reports: completed work in a period"),
    ("work_orders", "equipment_id", "history of one machine"),
    ("work_orders", "department_id", "filter by department"),
    ("work_orders", "schedule_id", "automatic PM: no duplicate work orders"),
    ("work_order_completers", "work_order_id", "people who did a work order"),
    ("pm_schedules", "next_due", "due PM plans"),
    ("pm_schedules", "equipment_id", "plans of one machine"),
    ("repair_request_documents", "breakdown_datetime", "repair requests by date"),
    ("repair_request_completions", "repair_request_id", "completion of a request"),
    ("inspections", "equipment_id", "inspections of one machine"),
    ("inspections", "started_at", "inspections by date"),
    ("inspection_results", "inspection_id", "results of one inspection"),
    ("inspection_checkpoints", "template_id", "checkpoints of a template"),
    ("spare_part_transactions", "part_id", "stock history of a part"),
    ("production_logs", "log_date", "OEE / production by date"),
    ("activity_logs", "created_at", "activity log by date"),
    ("personnel", "department_id", "people of a department"),
]

LINES: list[str] = []


def out(text: str = "") -> None:
    print(text)
    LINES.append(text)


def section(title: str) -> None:
    out("")
    out("=" * 78)
    out(title)
    out("=" * 78)


def connect():
    """Exactly the connection the application uses (database/db.py)."""
    from database import db as appdb
    raw = appdb.get_engine().raw_connection()
    driver = getattr(raw, "driver_connection", None) or getattr(raw, "connection", raw)
    try:
        driver.autocommit(True)
    except Exception:
        pass
    return driver, appdb


def rows(cur, sql: str, params=None):
    if params is None:
        cur.execute(sql)
    else:
        cur.execute(sql, params)
    try:
        return cur.fetchall()
    finally:
        try:
            while cur.nextset():
                pass
        except Exception:
            pass


def one(cur, sql: str, params=None):
    result = rows(cur, sql, params)
    return result[0] if result else None


def safe(title: str, func) -> None:
    """Run one part of the report; a missing permission skips only that part."""
    try:
        func()
    except Exception as exc:
        out(f"  (skipped: {title}: {str(exc).splitlines()[0][:200]})")


def mb(pages_8k) -> str:
    try:
        return f"{float(pages_8k) * 8 / 1024:,.1f} MB"
    except Exception:
        return "?"


def kb_text_to_mb(text) -> float:
    """sp_spaceused returns sizes like '1234 KB'."""
    try:
        return float(str(text).split()[0]) / 1024
    except Exception:
        return 0.0


# --------------------------------------------------------------------- parts
def part_server(cur):
    section("1. SERVER AND DATABASE")
    version = one(cur, "SELECT @@VERSION")
    out("  @@VERSION:")
    for line in str(version[0] if version else "?").splitlines():
        if line.strip():
            out("    " + line.strip())
    info = one(cur, "SELECT CAST(SERVERPROPERTY('ProductVersion') AS VARCHAR(50)), "
                    "CAST(SERVERPROPERTY('ProductLevel') AS VARCHAR(50)), "
                    "CAST(SERVERPROPERTY('Edition') AS VARCHAR(100))")
    if info:
        out(f"  Product version: {info[0]}   level: {info[1]}   edition: {info[2]}")
    db = one(cur, "SELECT DB_NAME(), USER_NAME(), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'Recovery') AS VARCHAR(30)), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'Collation') AS VARCHAR(100)), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'IsAutoCreateStatistics') AS INT), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'IsAutoUpdateStatistics') AS INT), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'IsAutoShrink') AS INT), "
                  "CAST(DATABASEPROPERTYEX(DB_NAME(), 'IsAutoClose') AS INT)")
    if db:
        out(f"  Database: {db[0]}   connected as user: {db[1]}")
        out(f"  Recovery model: {db[2]}")
        out(f"  Collation: {db[3]}")
        out(f"  Auto create statistics: {db[4]}   auto update statistics: {db[5]}")
        out(f"  Auto shrink: {db[6]}   auto close: {db[7]}")
    safe("compatibility level", lambda: out(
        "  Compatibility level: "
        + str(one(cur, "SELECT cmptlevel FROM master.dbo.sysdatabases WHERE name = DB_NAME()")[0])))


def part_files(cur):
    section("2. FILES (size on disk and how much is used)")
    files = rows(cur, "SELECT fileid, RTRIM(name), RTRIM(filename), size, maxsize, growth, status, "
                      "FILEPROPERTY(name, 'SpaceUsed') FROM sysfiles")
    for fileid, name, filename, size, maxsize, growth, status, used in files:
        is_log = bool(int(status) & 0x40)
        if int(status) & 0x100000:
            grow = f"{growth}%"
        else:
            grow = mb(growth)
        used_text = mb(used) if used is not None else "?"
        out(f"  {'LOG ' if is_log else 'DATA'} {name}: size {mb(size)}, used {used_text}, "
            f"grows by {grow}, max {'unlimited' if int(maxsize) == -1 else mb(maxsize)}")
        out(f"       {filename}")

    def logspace():
        cur.execute("DBCC SQLPERF(LOGSPACE)")
        data = cur.fetchall()
        try:
            while cur.nextset():
                pass
        except Exception:
            pass
        for row in data:
            if str(row[0]).lower() == str(one(cur, "SELECT DB_NAME()")[0]).lower():
                out(f"  Log: {float(row[1]):,.1f} MB, {float(row[2]):.1f}% in use")
    safe("log usage", logspace)


def part_backups(cur):
    section("3. LAST BACKUPS (D = full, I = differential, L = log)")
    data = rows(cur, "SELECT TOP 12 type, backup_finish_date, backup_size "
                     "FROM msdb.dbo.backupset WHERE database_name = DB_NAME() "
                     "ORDER BY backup_finish_date DESC")
    if not data:
        out("  No backups recorded in msdb.")
    for kind, finished, size in data:
        out(f"  {kind}  {finished}  {float(size or 0) / 1024 / 1024:,.1f} MB")


def list_tables(cur):
    return rows(cur, "SELECT o.id, USER_NAME(o.uid), o.name FROM sysobjects o "
                     "WHERE o.xtype = 'U' AND o.name NOT LIKE 'dt%' ORDER BY o.name")


def part_tables(cur, tables):
    section("4. TABLES (largest first)")
    result = []
    for obj_id, owner, name in tables:
        try:
            space = one(cur, "EXEC sp_spaceused %s", (f"{owner}.{name}",))
            # name, rows, reserved, data, index_size, unused
            result.append((kb_text_to_mb(space[2]), name, owner, str(space[1]).strip(),
                           kb_text_to_mb(space[3]), kb_text_to_mb(space[4]), kb_text_to_mb(space[5])))
        except Exception as exc:
            result.append((0.0, name, owner, "?", 0, 0, 0))
            out(f"  ({name}: {str(exc).splitlines()[0][:120]})")
    total = sum(r[0] for r in result)
    out(f"  {'table':34} {'owner':8} {'rows':>10} {'total MB':>9} {'data':>8} {'indexes':>8} {'unused':>7}")
    for reserved, name, owner, count, data, index, unused in sorted(result, reverse=True):
        out(f"  {name[:34]:34} {owner[:8]:8} {count:>10} {reserved:9.1f} {data:8.1f} {index:8.1f} {unused:7.1f}")
    out(f"  Total reserved by tables: {total:,.1f} MB")


def read_indexes(cur, tables):
    """[(table, owner, index name, [columns], clustered, unique, is_pk, stats_date)]"""
    result = []
    for obj_id, owner, table in tables:
        qualified = f"{owner}.{table}"
        idx = rows(cur, "SELECT i.indid, i.name, "
                        "INDEXPROPERTY(i.id, i.name, 'IsClustered'), "
                        "INDEXPROPERTY(i.id, i.name, 'IsUnique'), "
                        "STATS_DATE(i.id, i.indid) "
                        "FROM sysindexes i WHERE i.id = %s AND i.indid BETWEEN 1 AND 254 "
                        "AND ISNULL(INDEXPROPERTY(i.id, i.name, 'IsStatistics'), 0) = 0 "
                        "AND ISNULL(INDEXPROPERTY(i.id, i.name, 'IsHypothetical'), 0) = 0 "
                        "AND ISNULL(INDEXPROPERTY(i.id, i.name, 'IsAutoStatistics'), 0) = 0",
                   (obj_id,))
        pk_names = {r[0] for r in rows(cur, "SELECT name FROM sysobjects WHERE parent_obj = %s AND xtype = 'PK'",
                                       (obj_id,))}
        for indid, name, clustered, unique, stats in idx:
            cols = []
            for n in range(1, 17):
                col = one(cur, "SELECT INDEX_COL(%s, %s, %s)", (qualified, indid, n))
                if not col or col[0] is None:
                    break
                cols.append(str(col[0]))
            result.append((table, owner, name, cols, bool(clustered), bool(unique), name in pk_names, stats))
    return result


def find_duplicates(indexes):
    """Non-unique, non-clustered indexes whose key columns are the first
    columns of another index of the same table.
    Returns [(table, owner, index, columns, covering index, its columns)]."""
    suggestions = []
    by_table: dict[str, list] = {}
    for item in indexes:
        by_table.setdefault(item[0], []).append(item)
    for table, items in sorted(by_table.items()):
        for item in items:
            _t, owner, name, cols, clustered, unique, is_pk, _s = item
            if clustered or unique or is_pk or not cols:
                continue
            for other in items:
                if other is item:
                    continue
                o_cols = other[3]
                covers = (len(o_cols) >= len(cols)
                          and [c.lower() for c in o_cols[:len(cols)]] == [c.lower() for c in cols])
                if not covers:
                    continue
                # identical twins (both plain): keep the one whose name sorts first
                if len(o_cols) == len(cols) and not (other[4] or other[5] or other[6]) and other[2] > name:
                    continue
                suggestions.append((table, owner, name, cols, other[2], o_cols))
                break
    return suggestions


def find_missing(indexes, tables):
    """[(table, owner, column, why, status)] for NEEDED_INDEXES; status is
    'ok', 'missing' or 'no table'."""
    owners = {t[2].lower(): (t[1], t[2]) for t in tables}
    result = []
    for table, column, why in NEEDED_INDEXES:
        if table.lower() not in owners:
            result.append((table, None, column, why, "no table", None))
            continue
        owner, real = owners[table.lower()]
        found = [r[2] for r in indexes
                 if r[0].lower() == table.lower() and r[3] and r[3][0].lower() == column.lower()]
        result.append((real, owner, column, why, "ok" if found else "missing", found[0] if found else None))
    return result


def part_indexes(cur, indexes):
    section("5. INDEXES")
    current = None
    for table, owner, name, cols, clustered, unique, is_pk, stats in sorted(indexes, key=lambda r: (r[0], r[2])):
        if table != current:
            out(f"  {table}")
            current = table
        flags = []
        if is_pk:
            flags.append("PRIMARY KEY")
        if clustered:
            flags.append("clustered")
        if unique and not is_pk:
            flags.append("unique")
        out(f"     {name:48} ({', '.join(cols)}) {' '.join(flags)}")

    section("6. INDEXES THAT DUPLICATE ANOTHER ONE (candidates to remove, NOT removed)")
    out("  An index is redundant when another index of the same table starts with")
    out("  exactly the same columns (same or longer key).  Unique indexes and primary")
    out("  keys are never suggested.  db_optimize.bat can remove them after a backup.")
    suggestions = find_duplicates(indexes)
    if not suggestions:
        out("  None found.")
    for table, owner, name, cols, other, o_cols in suggestions:
        out(f"  {table}.{name} ({', '.join(cols)})  is covered by  {other} ({', '.join(o_cols)})")
    if suggestions:
        out("")
        out("  -- statements (SQL Server 2000 syntax, also accepted by 2005-2019):")
        for table, owner, name, *_ in suggestions:
            out(f"  DROP INDEX {owner}.{table}.{name}")
    return suggestions


def part_needed(cur, indexes, tables):
    section("7. INDEXES THE PROGRAM NEEDS")
    missing = []
    for table, owner, column, why, status, found in find_missing(indexes, tables):
        if status == "no table":
            out(f"  -  {table}.{column}: table not in this database")
        elif status == "ok":
            out(f"  OK {table}.{column}  ({found})")
        else:
            out(f"  MISSING {table}.{column}  - used for: {why}")
            missing.append((table, column))
    return missing


def part_text_columns(cur, tables):
    section("8. LONG TEXT COLUMNS (NTEXT / TEXT / IMAGE / VARCHAR(MAX))")
    for obj_id, owner, table in tables:
        cols = rows(cur, "SELECT c.name, t.name, c.length FROM syscolumns c "
                         "JOIN systypes t ON t.xusertype = c.xusertype "
                         "WHERE c.id = %s AND (t.name IN ('ntext', 'text', 'image') OR c.length = -1)",
                    (obj_id,))
        if not cols:
            continue
        parts = []
        for col, type_name, _length in cols:
            try:
                size = one(cur, f"SELECT SUM(CAST(DATALENGTH([{col}]) AS BIGINT)), "
                                f"MAX(DATALENGTH([{col}])) FROM [{owner}].[{table}]")
                total = float(size[0] or 0) / 1024 / 1024
                parts.append(f"{col} ({type_name}) {total:,.2f} MB, longest {int(size[1] or 0):,} bytes")
            except Exception:
                parts.append(f"{col} ({type_name})")
        out(f"  {table}:")
        for p in parts:
            out(f"     {p}")


def part_growth(cur, tables):
    section("9. ROWS PER YEAR")
    names = {t[2].lower(): (t[1], t[2]) for t in tables}
    for table, column in (("work_orders", "created_at"), ("activity_logs", "created_at"),
                          ("repair_request_documents", "breakdown_datetime"),
                          ("inspections", "started_at"), ("spare_part_transactions", "created_at"),
                          ("production_logs", "log_date")):
        if table not in names:
            continue
        owner, real = names[table]

        def run(owner=owner, real=real, column=column, table=table):
            data = rows(cur, f"SELECT YEAR([{column}]), COUNT(*) FROM [{owner}].[{real}] "
                             f"GROUP BY YEAR([{column}]) ORDER BY YEAR([{column}])")
            text = ", ".join(f"{y if y is not None else 'no date'}: {c:,}" for y, c in data)
            out(f"  {table}: {text or 'empty'}")
        safe(table, run)


def part_stats(indexes):
    section("10. STATISTICS AGE (when the server last measured each table's indexes)")
    now = _dt.datetime.now()
    per_table: dict[str, list] = {}
    for r in indexes:
        per_table.setdefault(r[0], []).append(r[7])
    fresh = 0
    for table in sorted(per_table):
        dates = per_table[table]
        known = [d for d in dates if d is not None]
        if known and (now - min(known)).days <= 30 and len(known) == len(dates):
            fresh += 1
            continue
        oldest = f"{min(known):%Y-%m-%d} ({(now - min(known)).days} days)" if known else "never"
        missing = len(dates) - len(known)
        extra = f", {missing} index(es) never measured" if missing and known else ""
        out(f"  {table}: oldest {oldest}{extra}")
    out(f"  {fresh} table(s) measured in the last 30 days.")


def main() -> int:
    stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    report = ROOT / f"db_report_{stamp}.txt"
    out(f"Gela PM System - database report, {_dt.datetime.now():%Y-%m-%d %H:%M}")
    try:
        conn, appdb = connect()
    except Exception as exc:
        out(f"Cannot connect to the database: {exc}")
        report.write_text("\n".join(LINES), encoding="utf-8")
        return 1
    out(f"Server {appdb._server}, database {appdb._database}, login {appdb._username}")
    cur = conn.cursor()

    safe("server", lambda: part_server(cur))
    safe("files", lambda: part_files(cur))
    safe("backups (needs read access to msdb)", lambda: part_backups(cur))
    tables = []
    try:
        tables = list_tables(cur)
    except Exception as exc:
        out(f"  (cannot list tables: {exc})")
    safe("tables", lambda: part_tables(cur, tables))
    indexes = []
    try:
        indexes = read_indexes(cur, tables)
    except Exception as exc:
        out(f"  (cannot read indexes: {exc})")
    safe("indexes", lambda: part_indexes(cur, indexes))
    safe("needed indexes", lambda: part_needed(cur, indexes, tables))
    safe("text columns", lambda: part_text_columns(cur, tables))
    safe("growth", lambda: part_growth(cur, tables))
    safe("statistics", lambda: part_stats(indexes))
    try:
        conn.close()
    except Exception:
        pass

    report.write_text("\n".join(LINES), encoding="utf-8")
    print("")
    print(f"Report saved: {report}")
    print("Nothing in the database was changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
