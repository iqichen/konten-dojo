@echo off
chcp 65001 >nul
title 王牌道场
cd /d "%~dp0"
echo 正在启动 王牌道场 (Powered by Mortal v3) ...
".venv\Scripts\python.exe" server.py --open
pause
