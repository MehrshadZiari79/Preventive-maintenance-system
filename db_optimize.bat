@echo off
rem Gela PM System - database tune-up (asks before every step)
setlocal
cd /d "%~dp0"
set "PY=C:\ProgramData\anaconda3\python.exe"
if not exist "%PY%" set "PY=E:\anaconda3\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" db_optimize.py
echo.
pause
