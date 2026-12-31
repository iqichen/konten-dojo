#!/bin/bash

fail() {
    echo "[错误] $1" >&2
    if [[ -t 0 ]]; then
        read -r -p "按回车键退出…"
    fi
    exit 1
}

cd "$(dirname "$0")" || fail "无法进入道场目录。"
[[ "$(uname -m)" == arm64 ]] || fail "仅支持 Apple Silicon，请关闭 Rosetta 后重试。"
[[ -x .venv/bin/python ]] || fail "请先在项目目录运行 python3.12 -m venv .venv"
.venv/bin/python -c 'import platform, sys; sys.exit(platform.machine() != "arm64" or sys.version_info[:2] != (3, 12))' \
    || fail "请用原生 arm64 Python 3.12 重新创建 .venv，不支持 Intel 或 Rosetta。"
.venv/bin/python -m backend --reuse-if-running --open
case $? in
    0) exit 0 ;;
    2) ;;
    *) fail "道场启动检查失败，请查看上方提示。" ;;
esac
.venv/bin/python auto_update.py || fail "更新或模型校验失败，请查看上方提示。"

# Keep a parent shell in Terminal so a backend failure stays visible.
if [[ -t 0 ]]; then
    (exec .venv/bin/python -m backend --open) || fail "道场运行失败，请查看上方提示。"
else
    exec .venv/bin/python -m backend --open
fi
