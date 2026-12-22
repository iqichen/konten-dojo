"""Safe auto-updater and Satori 2.0 weight bootstrapper invoked by 启动魂天道场.bat."""
from __future__ import annotations

import hashlib
import os
import pathlib
import subprocess
import sys
import time
import urllib.request

from backend import ROOT
from backend.ai.satori_identity import MODEL_DIR, WEIGHTS_SHA256

_STAMP_PATH = ROOT / ".git" / ".last_auto_update"
_CHECK_INTERVAL_SEC = 600  # Skip remote check if already checked within 10 minutes

RELEASE_TAG = "satori-2.0"
RELEASE_BASE = f"https://github.com/iqichen/konten-dojo/releases/download/{RELEASE_TAG}"
RELEASE_MIRROR = f"https://gh-proxy.com/{RELEASE_BASE}"
REQUIRED_MODEL_FILES = ("model.pt", "manifest.json", "config.json")


def _run(args, timeout=3):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, cwd=str(ROOT))


def _touch_stamp():
    try:
        _STAMP_PATH.write_text(str(time.time()), encoding="utf-8")
    except Exception:
        pass


def _sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_url(url: str, dest: pathlib.Path, label: str, timeout: int = 30) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "konten-dojo-updater"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        last_pct = -1
        with dest.open("wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = int(done * 100 / total)
                    if pct >= last_pct + 10 or pct == 100:
                        last_pct = pct
                        mb_done = done / (1024 * 1024)
                        mb_tot = total / (1024 * 1024)
                        print(f"[模型] 下载 {label}: {pct}% ({mb_done:.1f}/{mb_tot:.1f} MB)", flush=True)


def ensure_satori_weights(
    model_dir: pathlib.Path = MODEL_DIR,
    expected_sha256: str = WEIGHTS_SHA256,
    downloader=None,
) -> bool:
    """Ensure Satori 2.0 model files exist and verify model.pt SHA-256.

    Automatically fetches missing/corrupt files from GitHub Releases (domestic
    mirror first, then GitHub direct). Returns True when ready.
    """
    model_dir = pathlib.Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    fetch = downloader or _download_url

    missing = []
    for name in REQUIRED_MODEL_FILES:
        target = model_dir / name
        if not target.is_file() or target.stat().st_size == 0:
            missing.append(name)
        elif name == "model.pt" and _sha256_file(target) != expected_sha256:
            print("[模型] 检测到 model.pt 校验不一致，将重新下载 Satori 2.0 权重...", flush=True)
            missing.append(name)

    if not missing:
        return True

    print(f"[模型] 缺少 Satori 2.0 文件 ({', '.join(missing)})，正在自动下载...", flush=True)
    for name in missing:
        target = model_dir / name
        tmp = model_dir / f"{name}.tmp"
        urls = (f"{RELEASE_MIRROR}/{name}", f"{RELEASE_BASE}/{name}")
        downloaded = False
        last_err = None
        for idx, url in enumerate(urls):
            source = "国内镜像" if idx == 0 else "GitHub 原站"
            try:
                print(f"[模型] 正在从 {source} 获取 {name}...", flush=True)
                fetch(url, tmp, name)
                if name == "model.pt":
                    actual = _sha256_file(tmp)
                    if actual != expected_sha256:
                        raise ValueError(f"SHA-256 校验失败: {actual}")
                os.replace(tmp, target)
                downloaded = True
                break
            except Exception as exc:
                last_err = exc
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass
                print(f"[模型] {source} 下载失败 ({exc})，尝试下一源...", flush=True)
        if not downloaded:
            print(f"[模型] 自动下载 {name} 失败：{last_err}", flush=True)
            print(f"[模型] 请手动下载并放入 {model_dir}：{RELEASE_BASE}/{name}", flush=True)
            return False

    print("[模型] Satori 2.0 权重就绪。", flush=True)
    return True


def check_git_update() -> None:
    if not (ROOT / ".git").exists():
        return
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

        req = ROOT / "requirements.txt"
        h0 = hashlib.md5(req.read_bytes()).hexdigest() if req.exists() else ""
        old = _run(["git", "rev-parse", "--short", "HEAD"], timeout=2).stdout.strip()

        r = _run(["git", "pull", "--ff-only"], timeout=5)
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
                    [sys.executable, "-m", "pip", "install", "-r", str(req), "-q"],
                    timeout=120,
                    cwd=str(ROOT),
                )
        else:
            print("[更新] 当前已是最新版本", flush=True)
    except Exception:
        _touch_stamp()
        print("[更新] 跳过自动更新（超时或环境不支持）", flush=True)


def main():
    check_git_update()
    ensure_satori_weights()


if __name__ == "__main__":
    main()
