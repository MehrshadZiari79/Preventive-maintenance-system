@echo off
rem Gela PM System - NEW interface (PySide6), TEST ONLY.
rem Uses a local sample database: nothing on the server is touched.
rem   run_qt_demo.bat              start (sample data)
rem   run_qt_demo.bat --reset-demo build the sample data again
rem
rem The new interface runs in its OWN Python environment, cut off from
rem everything else on this PC:
rem   - PYTHONNOUSERSITE=1  ignores packages in %APPDATA%\Python\Python3xx
rem     (another PySide6 / Qt there breaks QtCore with
rem     "DLL load failed while importing QtCore")
rem   - a short PATH, so no other Qt or old Microsoft C++ DLLs (Anaconda,
rem     other programs) are picked up
rem Environment used, in this order:
rem   1. %LOCALAPPDATA%\GelaDairy\PMSystem\qt_conda  (made with Anaconda)
rem   2. %LOCALAPPDATA%\GelaDairy\PMSystem\qt_venv   (made with python.org Python)
rem   3. none works: made once (python.org Python if installed, else Anaconda)
rem Nothing of your Anaconda, your other Python packages or the current
rem program is changed.
setlocal EnableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul
set "BASE=%LOCALAPPDATA%\GelaDairy\PMSystem"
set "VENV=%BASE%\qt_venv"
set "CENV=%BASE%\qt_conda"
set "TEST=import PySide6.QtCore, PySide6.QtWidgets, PySide6.QtCharts, sqlalchemy, jdatetime, matplotlib, openpyxl, bidi, arabic_reshaper"
set "SYS=%SystemRoot%\system32;%SystemRoot%;%SystemRoot%\System32\Wbem"
set "ORIGPATH=%PATH%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "QT_PLUGIN_PATH="
set "QT_QPA_PLATFORM_PLUGIN_PATH="
set "CONDA="
if defined CONDA_EXE if exist "%CONDA_EXE%" set "CONDA=%CONDA_EXE%"
for %%C in ("C:\ProgramData\anaconda3" "E:\anaconda3" "%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "C:\ProgramData\miniconda3") do (
    if not defined CONDA if exist "%%~C\Scripts\conda.exe" set "CONDA=%%~C\Scripts\conda.exe"
)

rem ---- 1. the conda environment ------------------------------------------
if exist "%CENV%\python.exe" (
    set "PATH=%CENV%;%CENV%\Library\mingw-w64\bin;%CENV%\Library\usr\bin;%CENV%\Library\bin;%CENV%\Scripts;%SYS%"
    call :ready "%CENV%\python.exe" && goto run
)
rem ---- 2. the venv ---------------------------------------------------------
if exist "%VENV%\Scripts\python.exe" (
    set "PATH=%VENV%\Scripts;%SYS%"
    call :ready "%VENV%\Scripts\python.exe" && goto run
)

rem ---- 3a. make a venv with a normal Python (python.org), 3.10 or newer ---
set "PATH=%ORIGPATH%"
set "CLEAN="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "C:\Python3*") do (
    if exist "%%~D\python.exe" (
        "%%~D\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>nul && set "CLEAN=%%~D\python.exe"
    )
)
if defined CLEAN (
    echo Preparing the new interface with !CLEAN! ^(one time, needs internet^)...
    if exist "%VENV%" rmdir /s /q "%VENV%"
    "!CLEAN!" -m venv "%VENV%" || goto failed
    set "PATH=%VENV%\Scripts;%SYS%"
    call :ready "%VENV%\Scripts\python.exe" && goto run
    goto failed
)

rem ---- 3b. make a conda environment with Anaconda --------------------------
if defined CONDA (
    echo Preparing the new interface with Anaconda ^(one time, needs internet, a few minutes^)...
    if exist "%CENV%" rmdir /s /q "%CENV%"
    "!CONDA!" create -y -p "%CENV%" -c conda-forge --override-channels python=3.12 pyside6 qt6-charts pip || goto failed
    set "PATH=%CENV%;%CENV%\Library\mingw-w64\bin;%CENV%\Library\usr\bin;%CENV%\Library\bin;%CENV%\Scripts;%SYS%"
    call :ready "%CENV%\python.exe" && goto run
)
goto failed

rem ---- %1 works, or is made to work by installing the packages into it ----
:ready
set "RUN=%~1"
"%RUN%" -c "%TEST%" 2>nul && exit /b 0
if /i "%RUN%"=="%CENV%\python.exe" if defined CONDA (
    "%RUN%" -c "import PySide6.QtCharts" 2>nul || (
        echo Adding Qt Charts to the environment ^(one time, needs internet^)...
        "%CONDA%" install -y -p "%CENV%" -c conda-forge --override-channels qt6-charts
    )
)
"%RUN%" -c "import PySide6" 2>nul || (
    echo Installing PySide6 into the environment ^(one time, needs internet^)...
    "%RUN%" -m pip install --disable-pip-version-check -r requirements-qt.txt
)
echo Installing the required packages into the environment ^(one time, needs internet^)...
"%RUN%" -m pip install --disable-pip-version-check -r requirements.txt
"%RUN%" -c "%TEST%" && exit /b 0
echo.
echo --- details for the developer ---
"%RUN%" -c "import sys; print(sys.executable); print(sys.version); print('\n'.join(sys.path))"
"%RUN%" -c "import PySide6; print('PySide6 from', PySide6.__file__, PySide6.__version__)"
echo PATH=%PATH%
exit /b 1

:run
"%RUN%" -m qt_app.app %*
if errorlevel 1 pause
goto :eof

:failed
echo.
echo Could not prepare Python for the new interface.
echo Easiest fix: install Python 3.12 from python.org, then run this file again.
echo Your Anaconda stays as it is.
echo If it still fails, send this whole window to the developer.
pause
