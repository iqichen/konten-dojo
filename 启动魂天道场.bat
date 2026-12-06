@echo off
chcp 65001 >nul
cd /d "%~dp0"

if exist ".git" if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" auto_update.py

".venv\Scripts\python.exe" server.py --open
pause
