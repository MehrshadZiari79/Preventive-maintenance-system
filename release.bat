@echo off
rem ==========================================================================
rem  Gela PM System - ONE command release (NEW interface, Qt)
rem
rem    release.bat                     build + publish (version +1)
rem    release.bat "release notes"     same, with a note shown in the manifest
rem
rem  Builds main_qt.py with PM_System_Qt.spec in a clean Python environment
rem  (qt_build_env.bat), checks every page (--selftest), makes the installer
rem  and publishes it.  Clients install the new version within ~15 minutes.
rem  Details of every run: release_logs\
rem
rem ==========================================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul
call qt_build_env.bat
if errorlevel 1 (
    echo.
    echo Could not prepare Python for the build. Nothing was published.
    pause
    exit /b 1
)
set "PM_UI=qt"
"%QTPY%" release.py %*
set "RC=%ERRORLEVEL%"
echo.
pause
exit /b %RC%
