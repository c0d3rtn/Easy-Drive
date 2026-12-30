@echo off
REM Build EasyDrive for Windows 10/11. Requires Python 3.11 on the BUILD machine only.
setlocal
cd /d "%~dp0"

if not exist .venv\Scripts\python.exe (
    py -3.11 -m venv .venv || py -3 -m venv .venv || goto :fail
)
call .venv\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip || goto :fail
pip install -r requirements-dev.txt || goto :fail

echo.
echo === Quality gates ===
ruff check . || goto :fail
mypy app || goto :fail
set QT_QPA_PLATFORM=offscreen
python -m pytest -q || goto :fail
set QT_QPA_PLATFORM=

echo.
echo === Bundling rclone (optional) ===
python scripts\fetch_rclone.py || echo rclone not bundled - the app will use its built-in uploader or a rclone found on PATH.

echo.
echo === Building executable ===
pyinstaller driveflow.spec --noconfirm --clean || goto :fail

echo.
echo Done: dist\EasyDrive.exe
echo (No OAuth secrets or tokens are packaged. Users supply their own OAuth client at first run.)
exit /b 0

:fail
echo.
echo BUILD FAILED
exit /b 1
