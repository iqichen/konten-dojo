#!/bin/bash

cd "$(cd "$(dirname "$0")" && pwd)" || exit 1

PYTHON="$PWD/.venv/bin/python"

if [ ! -x "$PYTHON" ]; then
    echo "未找到 .venv 运行环境。"
    echo "请先在项目目录执行："
    echo "  python3 -m venv .venv"
    echo "  .venv/bin/pip install -r requirements.txt"
    read -n 1 -s -r -p "按任意键关闭..."
    exit 1
fi

echo "正在检查更新..."
"$PYTHON" auto_update.py || echo "[更新] 跳过：网络不可用或存在本地修改。"

echo "启动魂天道场..."
if [ -z "${MORTAL_DEVICE:-}" ]; then
    if "$PYTHON" -c 'import torch; raise SystemExit(0 if torch.backends.mps.is_available() else 1)'; then
        MORTAL_DEVICE=mps
        echo "检测到 Apple Silicon MPS，启用 GPU 推理。"
    else
        MORTAL_DEVICE=cpu
        echo "未检测到可用 MPS，使用 CPU 推理。"
    fi
fi

MORTAL_DEVICE="$MORTAL_DEVICE" "$PYTHON" server.py --open

echo "服务已退出。"
read -n 1 -s -r -p "按任意键关闭..."
