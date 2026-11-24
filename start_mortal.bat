@echo off
cd /d "%~dp0"
echo Starting Mortal v3 Local 1v3 Riichi Mahjong Server on http://127.0.0.1:8765 ...
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765"
".venv\Scripts\python.exe" server.py
pause
