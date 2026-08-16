@echo off
title Ren AI Session Audit Viewer
call .venv\Scripts\activate.bat
python scripts\view_recent_audit.py %*
pause
