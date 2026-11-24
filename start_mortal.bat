@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Starting Mortal v3 Local 1v3 Riichi Mahjong Server ...
".venv\Scripts\python.exe" server.py --open
pause
