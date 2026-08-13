@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Ren AI is not installed yet.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" "scripts\configure_calendar.py" %*
echo.
pause
