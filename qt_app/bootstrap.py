"""
Choose the database BEFORE anything imports database.db.

    --demo  (default)  local SQLite file with sample data, for testing at home
                       %LOCALAPPDATA%\\GelaDairy\\PMSystem\\qt_demo\\demo.db
    --real             the real server from database/db_secrets.py

The demo database is created and filled the first time (a few seconds) and
kept; --reset-demo builds it again.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


DEMO_VERSION = "7"      # bump when qt_app/demo_data.py changes


def demo_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return Path(base) / "GelaDairy" / "PMSystem" / "qt_demo"


def setup(argv=None) -> str:
    """Returns "demo" or "real"."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--real" in argv:
        os.environ.pop("PM_DATABASE_URL", None)
        return "real"

    folder = demo_dir()
    folder.mkdir(parents=True, exist_ok=True)
    main_db = folder / "demo.db"
    dbo_db = folder / "dbo.db"          # role_permissions lives in schema "dbo"
    if "--reset-demo" in argv:
        for path in (main_db, dbo_db):
            if path.exists():
                path.unlink()
    marker = folder / "demo.version"
    try:
        old_version = marker.read_text(encoding="utf-8").strip()
    except OSError:
        old_version = ""
    if old_version != DEMO_VERSION:          # sample data changed: build it again
        for path in (main_db, dbo_db):
            if path.exists():
                path.unlink()
    fresh = not main_db.exists()
    os.environ["PM_DATABASE_URL"] = "sqlite:///" + main_db.as_posix()

    from sqlalchemy import event
    from database.db import get_engine
    engine = get_engine()
    dbo_path = dbo_db.as_posix()

    @event.listens_for(engine, "connect")
    def _attach_dbo(connection, _record):
        connection.execute(f"ATTACH DATABASE '{dbo_path}' AS dbo")

    engine.dispose()
    if fresh:
        from qt_app.demo_data import build
        build(engine)
        marker.write_text(DEMO_VERSION, encoding="utf-8")
    return "demo"
