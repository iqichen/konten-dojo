@echo off
chcp 65001 >nul
title 榄傚ぉ閬撳満
cd /d "%~dp0"

if exist ".git" if exist ".venv\Scripts\python.exe" ".venv\Scripts\python.exe" auto_update.py

echo 姝ｅ湪鍚姩 榄傚ぉ閬撳満 (Powered by Mortal-S42) ...
".venv\Scripts\python.exe" server.py --open
pause
