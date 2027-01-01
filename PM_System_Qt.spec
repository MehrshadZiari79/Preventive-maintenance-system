# -*- mode: python ; coding: utf-8 -*-
# =============================================================================
#  Gela PM System - PyInstaller spec for the NEW interface (PySide6)
#
#  Output: dist\PM_System\PM_System.exe  (the same name and folder as the old
#  Tk build had, so Setup.iss, the updater and publish_update.py work unchanged).
#
#  Build with release.bat / build_release_qt.bat (they prepare a clean Python
#  environment with PySide6 first).  The old Tk program was removed in v2.5.2.
# =============================================================================

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

datas = []
for name in ("gela-logo.ico", "gela-logo.png", "gela-logo.gif", "version.txt"):
    if os.path.exists(name):
        datas.append((name, "."))
    else:
        print(f"WARNING: not found: {name}")

for package in ("tzdata", "PIL", "arabic_reshaper"):
    try:
        datas += collect_data_files(package)
    except Exception as exc:
        print(f"WARNING: data of {package} not collected: {exc}")

hidden = [
    "pymssql",
    "sqlalchemy.dialects.mssql",
    "sqlalchemy.dialects.mssql.pymssql",
    "sqlalchemy.dialects.sqlite",
    "openpyxl",
    "openpyxl.cell._writer",
    "jdatetime",
    "zoneinfo",
    "tzdata",
    "arabic_reshaper",
    "bidi",
    "bidi.algorithm",
    "PIL.Image",
    "PIL.ImageDraw",
    "PIL.ImageFont",
    "PySide6.QtCharts",
    "database.db_secrets",          # git-ignored, must exist on the build PC
    # the two report tabs «دستورکارها» / «احکام تعمیرات»: services/detailed_reports.py
    "services.detailed_reports",
    # the start-up window «در حال بررسی نسخه جدید…» of utils/update_client.py is Tk
    "tkinter", "tkinter.ttk",
]
for package in ("qt_app", "database", "services", "auth", "schemas"):
    hidden += collect_submodules(package)
hidden += ["utils", "utils.date_helpers", "utils.error_log", "utils.theme", "utils.update_client",
           "utils.constants", "utils.logger"]

a = Analysis(
    ["main_qt.py"],
    pathex=["."],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "IPython", "jupyter", "notebook", "nbconvert", "nbformat",
        "PyQt5", "PyQt6", "PySide2",
        "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore",
        "PySide6.QtMultimedia", "PySide6.QtQuick", "PySide6.QtQml",
        "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="PM_System",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon="gela-logo.ico" if os.path.exists("gela-logo.ico") else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="PM_System",
)
