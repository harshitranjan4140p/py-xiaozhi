@echo off
setlocal
set "REN_ROOT=%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%REN_ROOT%scripts\configure-telegram.ps1"
if errorlevel 1 (
    echo.
    echo Telegram setup failed. Review the message above.
    pause
    exit /b 1
)

pause
exit /b 0
