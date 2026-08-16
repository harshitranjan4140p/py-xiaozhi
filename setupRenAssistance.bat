@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Python environment not found in .venv.
    echo Running with system python:
    python scripts\setup_ren_assistance.py %*
) else (
    ".venv\Scripts\python.exe" "scripts\setup_ren_assistance.py" %*
)

echo.
pause
