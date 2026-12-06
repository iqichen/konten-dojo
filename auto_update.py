"""Safe auto-updater invoked by 启动魂天道场.bat before server.py starts."""

import hashlib
import pathlib
import subprocess
import sys
import time

_STAMP_PATH = pathlib.Path(".git") / ".last_auto_update"
_CHECK_INTERVAL_SEC = 600  # Skip remote check if already checked within 10 minutes


def _run(args, timeout=3):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def _touch_stamp():
    try:
        _STAMP_PATH.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass


def main():
    try:
        if _STAMP_PATH.exists():
            last_ts = float(_STAMP_PATH.read_text(encoding="utf-8").strip() or "0")
            if (time.time() - last_ts) < _CHECK_INTERVAL_SEC:
                return
    except Exception:
        pass

    print("正在检查更新...", flush=True)
    try:
        dirty = _run(["git", "status", "--porcelain", "-uno"], timeout=2).stdout.strip()
        if dirty:
            print("[更新] 本地有未提交修改，跳过自动更新", flush=True)
            _touch_stamp()
            return

        req = pathlib.Path("requirements.txt")
        h0 = hashlib.md5(req.read_bytes()).hexdigest() if req.exists() else ""
        old = _run(["git", "rev-parse", "--short", "HEAD"], timeout=2).stdout.strip()

        r = _run(["git", "pull", "--ff-only"], timeout=3)
        _touch_stamp()
        if r.returncode != 0:
            print("[更新] 跳过自动更新（网络超时或分支偏离）", flush=True)
            return

        new = _run(["git", "rev-parse", "--short", "HEAD"], timeout=2).stdout.strip()
        h1 = hashlib.md5(req.read_bytes()).hexdigest() if req.exists() else ""
        if new and new != old:
            print(f"[更新] 已自动更新至最新版本 ({old} -> {new})", flush=True)
            if h1 != h0:
                print("[更新] 检测到依赖变化，正在同步 requirements.txt ...", flush=True)
                subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-r", "requirements.txt", "-q"],
                    timeout=120,
                )
        else:
            print("[更新] 当前已是最新版本", flush=True)
    except Exception:
        _touch_stamp()
        print("[更新] 跳过自动更新（超时或环境不支持）", flush=True)


if __name__ == "__main__":
    main()
