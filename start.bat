@echo off
setlocal
set "REN_ROOT=%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%REN_ROOT%scripts\start-ren.ps1"
if errorlevel 1 (
    echo.
    echo Ren could not start. Review the message above.
    pause
    exit /b 1
)

exit /b 0
