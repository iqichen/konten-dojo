@echo off
chcp 65001 >nul
title 魂天道场
cd /d "%~dp0"
echo 正在启动 魂天道场 (Powered by Mortal-S42) ...
".venv\Scripts\python.exe" server.py --open
pause
