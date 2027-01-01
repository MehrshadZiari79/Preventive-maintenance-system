@echo off
rem ==========================================================================
rem  Gela PM System - remove the files of the OLD Tk program (run ONCE)
rem
rem  Since v2.5.2 the project has only the new (Qt) program. Extracting the
rem  new package over the folder adds and replaces files but does not delete
rem  the old ones; this file deletes exactly them:
rem
rem    views\                      the old Tk pages (whole folder)
rem    main.py                     the old Tk program
rem    PM_System.spec              the old Tk build file
rem    build_release.bat           the old Tk build
rem    release_tk.bat              the old Tk release
rem    run_tk_demo.bat / .py       the old Tk sample-database start
rem    utils\rtl_patch.py, utils\rtl_text_widget.py,
rem    utils\screen_fit.py, utils\text_menu.py   Tk-only helpers
rem    utils\__pycache__\ (rebuilt by Python by itself)
rem
rem  NOT touched: database\db_secrets.py, version.txt, installer_output\,
rem  release_logs\, build\, dist\, updater\, deploy\, everything else.
rem ==========================================================================
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if not exist "main_qt.py" (
    echo This file must be in the PM System project folder ^(next to main_qt.py^).
    echo Nothing was deleted.
    pause
    exit /b 1
)
if not exist "qt_app\meter_readings.py" (
    echo Extract the new package ^(v2.5.2 or newer^) into this folder first.
    echo Nothing was deleted.
    pause
    exit /b 1
)

echo The files of the old Tk program will be deleted from:
echo   %CD%
echo.
set /p OK=Type YES and press Enter to continue:
if /i not "%OK%"=="YES" (
    echo Cancelled. Nothing was deleted.
    pause
    exit /b 0
)

if exist "views\" rmdir /s /q "views" && echo   deleted views\
for %%F in ("main.py" "PM_System.spec" "build_release.bat" "release_tk.bat" "run_tk_demo.bat" "run_tk_demo.py" "utils\rtl_patch.py" "utils\rtl_text_widget.py" "utils\screen_fit.py" "utils\text_menu.py") do (
    if exist %%F (
        del /q %%F
        echo   deleted %%~F
    )
)
if exist "utils\__pycache__\" rmdir /s /q "utils\__pycache__"

echo.
echo Done. Now run release.bat as usual.
pause
