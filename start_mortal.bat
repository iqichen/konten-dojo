@echo off
chcp 65001 >nul
title 魂天道场
cd /d "%~dp0"

if not exist ".git" goto run_server
if not exist ".venv\Scripts\python.exe" goto run_server

echo 正在检查更新...
".venv\Scripts\python.exe" -c "import hashlib, pathlib, subprocess, sys; run=lambda a,t=5: subprocess.run(a,capture_output=True,text=True,timeout=t); dirty=run(['git','status','--porcelain','-uno'],3).stdout.strip(); req=pathlib.Path('requirements.txt'); h0=hashlib.md5(req.read_bytes()).hexdigest() if req.exists() else ''; old=run(['git','rev-parse','--short','HEAD'],3).stdout.strip(); (print('⏭ 本地有未提交修改，跳过自动更新') if dirty else (lambda r: (new:=run(['git','rev-parse','--short','HEAD'],3).stdout.strip(), h1:=hashlib.md5(req.read_bytes()).hexdigest() if req.exists() else '', print(f'✅ 已自动更新至最新版本 ({old} -> {new})') if r.returncode==0 and new and new!=old else (print('✅ 当前已是最新版本') if r.returncode==0 else print('⏭ 跳过自动更新（网络不可达或分支偏离）')), subprocess.run([sys.executable,'-m','pip','install','-r','requirements.txt','-q'],timeout=120) if r.returncode==0 and h1!=h0 else None))(run(['git','pull','--ff-only'],5)))" 2>nul

:run_server
echo 正在启动 魂天道场 (Powered by Mortal-S42) ...
".venv\Scripts\python.exe" server.py --open
pause
