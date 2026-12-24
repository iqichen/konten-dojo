@echo off
setlocal
title Konten Dojo 5.2.1
chcp 65001 >nul
pushd "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo 未找到运行环境，请按 docs\GUIDE.md 安装依赖。
    goto failed
)

".venv\Scripts\python.exe" auto_update.py

if errorlevel 1 (
    echo Python 依赖同步或 Satori 3.0 模型包校验失败，请检查网络或参阅 docs\GUIDE.md。
    goto failed
)

".venv\Scripts\python.exe" -m backend --open
if not "%errorlevel%"=="0" goto failed
popd
exit /b 0

:failed
popd
pause
exit /b 1
