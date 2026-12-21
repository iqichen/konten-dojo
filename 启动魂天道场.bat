@echo off
setlocal
title Konten Dojo 4.3.2
chcp 65001 >nul
pushd "%~dp0" || exit /b 1

if not exist ".venv\Scripts\python.exe" (
    echo 未找到运行环境，请按 docs\Windows安装.txt 安装依赖。
    goto failed
)
if not exist "models\satori-2.0\model.pt" (
    echo 缺少 Satori 2.0 权重，请检查 models\satori-2.0\model.pt。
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
