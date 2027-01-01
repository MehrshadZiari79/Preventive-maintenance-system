@echo off
rem ==========================================================================
rem  qt_build_env.bat - prepare the Python used to BUILD the new interface (Qt)
rem
rem  Called by release.bat and build_release_qt.bat (call qt_build_env.bat).
rem  The caller must have "setlocal EnableDelayedExpansion".
rem  On success: QTPY = python.exe of the build environment, PATH = short and
rem  clean (Windows + that environment only), exit code 0.
rem
rem  The environment is separate from Anaconda and from %APPDATA%\Python
rem  (they broke QtCore before):
rem     %LOCALAPPDATA%\GelaDairy\PMSystem\qt_build_venv    (python.org Python)
rem     %LOCALAPPDATA%\GelaDairy\PMSystem\qt_build_conda   (Anaconda, conda-forge)
rem  Made once; needs internet the first time only.
rem ==========================================================================
set "QB_BASE=%LOCALAPPDATA%\GelaDairy\PMSystem"
set "QB_VENV=%QB_BASE%\qt_build_venv"
set "QB_CENV=%QB_BASE%\qt_build_conda"
set "QB_TEST=import PySide6.QtCore, PySide6.QtWidgets, PySide6.QtCharts, PyInstaller, sqlalchemy, pymssql, jdatetime, openpyxl, bidi, arabic_reshaper, PIL"
set "QB_SYS=%SystemRoot%\system32;%SystemRoot%;%SystemRoot%\System32\Wbem"
set "QB_ORIGPATH=%PATH%"
set "PYTHONNOUSERSITE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "QT_PLUGIN_PATH="
set "QT_QPA_PLATFORM_PLUGIN_PATH="
set "QTPY="
set "QB_CONDA="
if defined CONDA_EXE if exist "%CONDA_EXE%" set "QB_CONDA=%CONDA_EXE%"
for %%C in ("C:\ProgramData\anaconda3" "E:\anaconda3" "%USERPROFILE%\anaconda3" "%USERPROFILE%\miniconda3" "%LOCALAPPDATA%\anaconda3" "C:\ProgramData\miniconda3") do (
    if not defined QB_CONDA if exist "%%~C\Scripts\conda.exe" set "QB_CONDA=%%~C\Scripts\conda.exe"
)

rem ---- 1. an environment that already works -------------------------------
if exist "%QB_VENV%\Scripts\python.exe" (
    set "PATH=%QB_VENV%\Scripts;%QB_SYS%"
    call :qb_ready "%QB_VENV%\Scripts\python.exe" && exit /b 0
)
if exist "%QB_CENV%\python.exe" (
    set "PATH=%QB_CENV%;%QB_CENV%\Library\mingw-w64\bin;%QB_CENV%\Library\usr\bin;%QB_CENV%\Library\bin;%QB_CENV%\Scripts;%QB_SYS%"
    call :qb_ready "%QB_CENV%\python.exe" && exit /b 0
)

rem ---- 2a. a venv from a normal Python (python.org), 3.10 or newer -------
set "PATH=%QB_ORIGPATH%"
set "QB_CLEAN="
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*" "C:\Python3*") do (
    if exist "%%~D\python.exe" (
        "%%~D\python.exe" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>nul && set "QB_CLEAN=%%~D\python.exe"
    )
)
if defined QB_CLEAN (
    echo Preparing the build environment with !QB_CLEAN! ^(one time, needs internet^)...
    if exist "%QB_VENV%" rmdir /s /q "%QB_VENV%"
    "!QB_CLEAN!" -m venv "%QB_VENV%" || exit /b 1
    set "PATH=%QB_VENV%\Scripts;%QB_SYS%"
    call :qb_ready "%QB_VENV%\Scripts\python.exe" && exit /b 0
    exit /b 1
)

rem ---- 2b. a conda environment (conda-forge) ------------------------------
if defined QB_CONDA (
    echo Preparing the build environment with Anaconda ^(one time, needs internet, a few minutes^)...
    if exist "%QB_CENV%" rmdir /s /q "%QB_CENV%"
    "!QB_CONDA!" create -y -p "%QB_CENV%" -c conda-forge --override-channels python=3.12 pyside6 qt6-charts pip || exit /b 1
    set "PATH=%QB_CENV%;%QB_CENV%\Library\mingw-w64\bin;%QB_CENV%\Library\usr\bin;%QB_CENV%\Library\bin;%QB_CENV%\Scripts;%QB_SYS%"
    call :qb_ready "%QB_CENV%\python.exe" && exit /b 0
)
echo No usable Python found. Install Python 3.12 from python.org and run again.
exit /b 1

rem ---- %1 works, or is made to work ------------------------------------------
:qb_ready
set "QTPY=%~1"
"%QTPY%" -c "%QB_TEST%" 2>nul && exit /b 0
"%QTPY%" -c "import PySide6" 2>nul || (
    echo Installing PySide6 ^(one time^)...
    "%QTPY%" -m pip install --disable-pip-version-check -r requirements-qt.txt
)
echo Installing the required packages ^(one time^)...
"%QTPY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller
"%QTPY%" -c "%QB_TEST%" && exit /b 0
set "QTPY="
exit /b 1
