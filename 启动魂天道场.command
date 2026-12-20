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
"$PYTHON" server.py --open

echo "服务已退出。"
read -n 1 -s -r -p "按任意键关闭..."
