@echo off
setlocal
cd /d "%~dp0"

rem Run DriveFlow from source. Data, logs and temp go to .\data (nothing on C:).
rem Installs the dependencies on first run.

where python >nul 2>nul || (echo Python was not found. Install Python 3.10+ and tick "Add to PATH". & pause & exit /b 1)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    python -m venv .venv || goto :fail
)

if not exist ".venv\.deps_ok" (
    echo Installing dependencies...
    ".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt || goto :fail
    echo ok> ".venv\.deps_ok"
)

".venv\Scripts\python.exe" main.py %*
if errorlevel 1 (
    echo.
    echo DriveFlow exited with an error. See data\logs\ for details.
    pause
)
exit /b 0

:fail
echo.
echo Setup failed.
pause
exit /b 1
