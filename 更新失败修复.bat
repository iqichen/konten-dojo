@echo off
setlocal EnableDelayedExpansion
title Konten Dojo Repair and Update
chcp 65001 >nul
pushd "%~dp0" || exit /b 1

set "REPO_DIRECT=https://github.com/iqichen/konten-dojo.git"
set "REPO_MIRROR=https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git"

echo ==================================================
echo   魂天道场 · 老版本修复与一键更新工具
echo   会补齐代码与 Satori 3.0 权重，保留你的牌谱与环境
echo ==================================================
echo.

echo [1/4] 检查运行环境
where git >nul 2>&1
if errorlevel 1 (
    echo [错误] 未检测到 Git，请先按 docs\GUIDE.md 安装 Git 后重试。
    goto failed
)

if not exist ".venv\Scripts\python.exe" (
    echo [错误] 未找到 .venv 运行环境，请确认本文件已放入 konten-dojo 根目录，
    echo        或按 docs\GUIDE.md 重新完成安装。
    goto failed
)

if not exist ".git" (
    echo       检测到未绑定 Git 仓库，正在初始化并连接国内镜像...
    git init
    if errorlevel 1 goto failed
    git remote add origin "%REPO_MIRROR%"
    if errorlevel 1 goto failed
) else (
    echo       检测到现有 Git 仓库，正在检查更新源...
    set "ORIGIN_URL="
    for /f "delims=" %%i in ('git remote get-url origin 2^>nul') do set "ORIGIN_URL=%%i"
    if "!ORIGIN_URL!"=="" (
        echo       未配置 origin，正在添加国内镜像...
        git remote add origin "%REPO_MIRROR%"
        if errorlevel 1 goto failed
    ) else (
        echo !ORIGIN_URL! | findstr /i "ghfast.top" >nul
        if not errorlevel 1 (
            echo       检测到已失效镜像 ghfast.top，正在切换为 gh-proxy.com...
            git remote set-url origin "%REPO_MIRROR%"
            if errorlevel 1 goto failed
        )
    )
)

echo.
echo [2/4] 同步最新代码
git fetch origin main
if errorlevel 1 (
    echo       默认源拉取失败，正在尝试国内镜像...
    git fetch "%REPO_MIRROR%" main:refs/remotes/origin/main
    if errorlevel 1 (
        echo       国内镜像拉取失败，正在尝试 GitHub 原站...
        git fetch "%REPO_DIRECT%" main:refs/remotes/origin/main
        if errorlevel 1 (
            echo [错误] 无法连接到 GitHub 或国内镜像，请检查网络或开启代理后重试。
            goto failed
        )
    ) else (
        git remote set-url origin "%REPO_MIRROR%" >nul 2>&1
    )
)

echo.
set "STATUS_FILE=%TEMP%\konten-status-%RANDOM%-%RANDOM%.txt"
git status --porcelain -uno > "%STATUS_FILE%"
if errorlevel 1 (
    echo [错误] 无法检查本地修改，已停止修复。请检查 Git 仓库和临时目录权限。
    goto failed
)
for %%F in ("%STATUS_FILE%") do set "STATUS_SIZE=%%~zF"
del "%STATUS_FILE%"
rem Parse before stash or checkout can replace this running script.
(
if not "!STATUS_SIZE!"=="0" (
    echo       检测到本地修改，正在备份到 Git stash...
    git stash push -u -m "auto-backup-before-repair"
    if errorlevel 1 (
        echo [错误] 备份失败，已停止覆盖文件。请先手动备份并检查 git status。
        goto failed
    )
    echo       已备份为 auto-backup-before-repair。可用 git stash list 查看，git stash apply 恢复最近的备份。
    git diff --quiet HEAD --
    if errorlevel 1 (
        echo [错误] 仍有未备份的修改，已停止修复，请先检查 git status。
        goto failed
    )
)

echo       正在同步并补齐程序文件（不删除 .venv / data / replays / models）...
git checkout -f -B main origin/main
if errorlevel 1 (
    echo [错误] 同步程序文件失败，请关闭正在运行的魂天道场窗口后重试。
    goto failed
)

if not exist "backend\__main__.py" (
    echo [错误] 核心文件仍不完整，请检查磁盘权限或杀毒软件拦截记录。
    goto failed
)

echo.
echo [3/4] 同步 Python 依赖
".venv\Scripts\python.exe" auto_update.py --sync-deps
if errorlevel 1 (
    echo [错误] Python 依赖同步失败，请检查网络和 .venv 环境后重新运行修复脚本。
    goto failed
)

echo.
echo [4/4] 校验 Satori 3.0 模型
".venv\Scripts\python.exe" auto_update.py --weights-only --repaired
if errorlevel 1 (
    echo.
    echo [提示] 代码已修复完成，但 Satori 3.0 模型包尚未通过校验。
    echo        请检查网络后再次双击 启动魂天道场.bat，脚本会自动补齐权重。
    goto failed
)

echo.
echo ==================================================
echo   修复与更新完成！以后双击 启动魂天道场.bat 即可。
echo ==================================================
echo.
pause
popd
exit /b 0
)

:failed
echo [提示] 请检查 Git 配置、磁盘可用空间及目录写入权限后重试。
echo.
pause
popd
exit /b 1
