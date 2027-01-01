@echo off
rem ==========================================================================
rem  Gela PM System - BUILD ONLY the new interface (Qt), no publishing
rem
rem  For a normal release use release.bat (build + self-test + publish).
rem  This file only builds dist\PM_System\PM_System.exe and the installer in
rem  installer_output\ with the version in version.txt, e.g. to try it on one
rem  PC first:  dist\PM_System\PM_System.exe --demo   (sample database)
rem ==========================================================================
setlocal EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul

set /p VER=<version.txt
for /f "tokens=* delims= " %%a in ("%VER%") do set VER=%%a
if "%VER%"=="" (echo version.txt is empty & exit /b 1)
if not exist "database\db_secrets.py" (
  echo database\db_secrets.py is missing - copy database\db_secrets.example.py and fill it in.
  exit /b 1
)
set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"

call qt_build_env.bat
if errorlevel 1 goto fail

echo === Building PM System %VER% (new interface) with %QTPY% ===
"%QTPY%" -m PyInstaller --noconfirm --clean PM_System_Qt.spec || goto fail
if not exist "dist\PM_System\PM_System.exe" goto fail
echo === Self-test of the built program (sample database, closes by itself) ===
start "" /wait "dist\PM_System\PM_System.exe" --demo --selftest
if errorlevel 1 (
  type "%TEMP%\pm_qt_selftest.txt"
  echo The built program did not start correctly. Send this window to the developer.
  goto fail
)
type "%TEMP%\pm_qt_selftest.txt"
if not exist "%ISCC%" (
  echo Inno Setup 6 not found - the program is in dist\PM_System but no installer was made.
  exit /b 1
)
echo === Packaging installer ===
"%ISCC%" /DAppVersion=%VER% Setup.iss || goto fail
echo.
echo Done: installer_output\PM_System_Setup_v%VER%.exe  (new interface, not published)
echo To build AND publish, use release.bat.
exit /b 0

:fail
echo BUILD FAILED
exit /b 1
