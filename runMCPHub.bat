@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found in .venv.
    echo Running with system python:
    python scripts\run_local_hub.py %*
) else (
    ".venv\Scripts\python.exe" "scripts\run_local_hub.py" %*
)

echo.
pause
