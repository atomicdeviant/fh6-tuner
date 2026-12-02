@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONDONTWRITEBYTECODE=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys; sys.exit(not (sys.version_info >= (3,10)))" >nul 2>nul
    if not errorlevel 1 (
        ".venv\Scripts\python.exe" -m tuning_companion.launcher %*
        goto finished
    )
)
py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
    py -3 -m tuning_companion.launcher %*
    goto finished
)
python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul
if not errorlevel 1 (
    python -m tuning_companion.launcher %*
    goto finished
)
echo Python 3.10 or newer is needed. Install Python from https://www.python.org/downloads/
echo No extra Python packages are required.
pause
exit /b 1
:finished
if errorlevel 1 pause
