@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Ren AI is not installed yet.
    echo Run: uv sync --extra gui --group dev
    pause
    exit /b 1
)

".venv\Scripts\python.exe" "scripts\configure_mcp_endpoint.py" %*
echo.
pause
