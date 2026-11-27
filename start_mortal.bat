@echo off
chcp 65001 >nul
title 榄傚ぉ閬撳満
cd /d "%~dp0"
echo 姝ｅ湪鍚姩 榄傚ぉ閬撳満 (Powered by Mortal v3) ...
".venv\Scripts\python.exe" server.py --open
pause
