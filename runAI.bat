@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Ren AI is not installed yet.
    echo Run: uv sync --extra gui --group dev
    pause
    exit /b 1
)

if not exist "scripts\run_ai.ps1" (
    echo Launcher helper is missing: scripts\run_ai.ps1
    pause
    exit /b 1
)

start "Ren AI Launcher" powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%CD%\scripts\run_ai.ps1" -ProjectRoot "%CD%"
exit /b 0
