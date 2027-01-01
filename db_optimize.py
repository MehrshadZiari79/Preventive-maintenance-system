"""
Gela PM System - database tune-up (run after db_report.bat)
==========================================================

    db_optimize.bat         (double-click on the build PC)

What it can do, each step only after you type  y :

  1. Add the indexes the program needs that are missing (for example
     work_orders.created_at and work_orders.end_time, used by the reports).
  2. Refresh the statistics SQL Server uses to plan queries.
  3. (optional, asked separately) Remove indexes that duplicate another index
     of the same table.  They only take space and slow down saving.
     Primary keys, unique indexes and clustered indexes are never touched.

No data is changed or deleted.  Indexes are only a lookup aid; removing a
duplicate leaves its twin to do the same job.  Take a full backup first and
run it when few people are using the program (each step takes seconds on
tables of this size, and the table is briefly locked while it runs).

It uses the application's own login (database/db_secrets.py).  Every
statement it ran is written to db_optimize_<date>.log next to this file.
"""

from __future__ import annotations

import datetime as _dt
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import db_report as report  # noqa: E402  (same folder)

LOG: list[str] = []
_SAFE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def say(text: str = "") -> None:
    print(text)
    LOG.append(text)


def ask(question: str) -> bool:
    try:
        answer = input(f"{question} [y/N]: ").strip().lower()
    except EOFError:
        answer = ""
    LOG.append(f"{question} -> {answer or 'N'}")
    return answer in ("y", "yes")


def quoted(*parts: str) -> str:
    for part in parts:
        if not _SAFE_NAME.match(part or ""):
            raise ValueError(f"unexpected name: {part!r}")
    return ".".join(f"[{p}]" for p in parts)


def run(cur, sql: str) -> bool:
    say(f"    SQL> {sql}")
    try:
        cur.execute(sql)
        try:
            while cur.nextset():
                pass
        except Exception:
            pass
        say("    done")
        return True
    except Exception as exc:
        say(f"    FAILED: {str(exc).splitlines()[0][:300]}")
        return False


def index_names(cur, obj_id) -> set[str]:
    return {str(r[0]).lower() for r in report.rows(
        cur, "SELECT name FROM sysindexes WHERE id = %s", (obj_id,))}


def main() -> int:
    stamp = _dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    log_file = ROOT / f"db_optimize_{stamp}.log"
    say("=" * 70)
    say(" Gela PM System - database tune-up")
    say("=" * 70)
    try:
        conn, appdb = report.connect()
    except Exception as exc:
        say(f"Cannot connect: {exc}")
        log_file.write_text("\n".join(LOG), encoding="utf-8")
        return 1
    say(f" server {appdb._server}, database {appdb._database}, login {appdb._username}")
    cur = conn.cursor()

    tables = report.list_tables(cur)
    ids = {t[2].lower(): t[0] for t in tables}
    indexes = report.read_indexes(cur, tables)
    missing = [m for m in report.find_missing(indexes, tables) if m[4] == "missing"]
    duplicates = report.find_duplicates(indexes)

    say("")
    say("Before you continue: a FULL BACKUP of PM_Database must exist from today.")
    if not ask("Is there a full backup from today?"):
        say("Stopped. Take a backup first (SQL Server Management Studio -> Tasks -> Back Up).")
        log_file.write_text("\n".join(LOG), encoding="utf-8")
        return 1

    # ---------------------------------------------------------------- step 1
    say("")
    say("STEP 1 - missing indexes")
    if not missing:
        say("  None: every index the program uses is there.")
    else:
        for table, owner, column, why, *_ in missing:
            say(f"  {table}.{column}  ({why})")
        if ask(f"Create these {len(missing)} index(es)?"):
            for table, owner, column, why, *_ in missing:
                names = index_names(cur, ids[table.lower()])
                name = f"ix_{table}_{column}"
                while name.lower() in names:
                    name += "_g"
                run(cur, f"CREATE INDEX {quoted(name)} ON {quoted(owner, table)} ({quoted(column)})")

    # ---------------------------------------------------------------- step 2
    say("")
    say("STEP 2 - refresh statistics (helps SQL Server choose fast query plans)")
    if ask(f"Update statistics of the {len(tables)} tables?"):
        for _obj_id, owner, table in tables:
            run(cur, f"UPDATE STATISTICS {quoted(owner, table)}")

    # ---------------------------------------------------------------- step 3
    say("")
    say("STEP 3 (optional) - remove duplicate indexes")
    if not duplicates:
        say("  None found.")
    else:
        for table, owner, name, cols, other, o_cols in duplicates:
            say(f"  {table}.{name} ({', '.join(cols)})  ->  kept: {other} ({', '.join(o_cols)})")
        say("  The kept index does the same job; only the extra copy is removed.")
        if ask(f"Remove these {len(duplicates)} duplicate index(es)?"):
            for table, owner, name, *_ in duplicates:
                # SQL Server 2000 syntax, still accepted by 2005-2019
                run(cur, f"DROP INDEX {quoted(owner, table, name)}")

    try:
        conn.close()
    except Exception:
        pass
    log_file.write_text("\n".join(LOG), encoding="utf-8")
    say("")
    say(f"Log saved: {log_file}")
    say("Run db_report.bat again to see the result.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
