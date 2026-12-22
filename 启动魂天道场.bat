@echo off
setlocal
title Konten Dojo 4.3.3
chcp 65001 >nul
pushd "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo 未找到运行环境，请按 docs\GUIDE.md 安装依赖。
    goto failed
)

".venv\Scripts\python.exe" auto_update.py

if not exist "models\satori-2.0\model.pt" (
    echo 缺少 Satori 2.0 权重，请检查网络或按 docs\GUIDE.md 手动放入 models\satori-2.0\model.pt。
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
