"""Safe auto-updater and Satori 3.0 bundle bootstrapper invoked by 启动魂天道场.bat."""
from __future__ import annotations

import hashlib
from importlib import metadata
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.request

from backend import ROOT
from backend.ai import bundle
from backend.ai.satori_identity import MODEL_DIR, MODEL_TAG

_STAMP_PATH = ROOT / ".git" / ".last_auto_update"
_DEPS_PATH = ROOT / "__pycache__" / "requirements.sha256"
_CHECK_INTERVAL_SEC = 600  # Skip remote check if already checked within 10 minutes

RELEASE_TAG = MODEL_TAG
REPO_DIRECT_URL = "https://github.com/iqichen/konten-dojo.git"
MIRROR_PREFIX = "https://gh-proxy.com/"
LEGACY_MIRROR_HOSTS = ("ghfast.top",)
PIP_MIRROR_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
RELEASE_BASE = f"https://github.com/iqichen/konten-dojo/releases/download/{RELEASE_TAG}"
RELEASE_MIRROR = f"{MIRROR_PREFIX}{RELEASE_BASE}"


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


def ensure_satori_weights(model_dir: pathlib.Path = MODEL_DIR, downloader=None) -> bool:
    """Authenticate the manifest before using any filenames, then repair only bad files."""
    folder = pathlib.Path(model_dir)
    fetch = downloader or _download_url

    def repair(name, digest):
        target = folder / name
        if target.is_symlink():
            raise ValueError(f"拒绝模型目录中的链接 {name}")
        if target.is_file() and _sha256_file(target) == digest:
            return
        for base in (RELEASE_MIRROR, RELEASE_BASE):
            try:
                with tempfile.TemporaryDirectory(dir=folder.parent) as stage:
                    tmp = pathlib.Path(stage) / name
                    fetch(f"{base}/{name}", tmp, name)
                    if _sha256_file(tmp) != digest:
                        raise ValueError("SHA-256 校验失败")
                    os.replace(tmp, target)
                return
            except Exception as exc:
                print(f"[模型] {base}/{name} 获取失败 ({exc})", flush=True)
        raise OSError(f"无法补齐 {name}")

    try:
        if folder.is_symlink():
            raise ValueError("拒绝模型目录链接")
        folder.mkdir(parents=True, exist_ok=True)
        repair("SHA256SUMS", bundle.BUNDLE_SHA256)
        for name, digest in bundle.read_checksums(folder).items():
            repair(name, digest)
        bundle.validate_metadata(folder)
        return True
    except (ValueError, OSError) as exc:
        print(f"[模型] {MODEL_TAG} 未通过校验 ({exc})", flush=True)
        return False


def _migrate_legacy_origin() -> str:
    """Replace known dead mirror hosts in origin URL and return the current URL."""
    origin = _run(["git", "remote", "get-url", "origin"], timeout=2).stdout.strip()
    if origin and any(host in origin for host in LEGACY_MIRROR_HOSTS):
        new_origin = origin
        for host in LEGACY_MIRROR_HOSTS:
            new_origin = new_origin.replace(f"https://{host}/", MIRROR_PREFIX).replace(f"http://{host}/", MIRROR_PREFIX)
        if new_origin != origin:
            res = _run(["git", "remote", "set-url", "origin", new_origin], timeout=2)
            if res.returncode == 0:
                print(f"[更新] 检测到已失效镜像，已自动将 origin 切换为 {new_origin}", flush=True)
                return new_origin
    return origin


def _requirements_met(req: pathlib.Path) -> bool:
    # Inspect distribution metadata without importing torch or other runtimes.
    try:
        from packaging.requirements import Requirement
    except ImportError:
        from pip._vendor.packaging.requirements import Requirement
    for line in req.read_text(encoding="utf-8-sig").splitlines():
        line = line.partition("#")[0].strip()
        if not line:
            continue
        package = Requirement(line)
        if package.marker and not package.marker.evaluate():
            continue
        try:
            if metadata.version(package.name) not in package.specifier:
                return False
        except metadata.PackageNotFoundError:
            return False
    return True


def _sync_requirements(force=False) -> None:
    req = ROOT / "requirements.txt"
    digest = _sha256_file(req)
    if (not force and _DEPS_PATH.is_file()
            and _DEPS_PATH.read_bytes() == digest.encode() and _requirements_met(req)):
        return
    print("[更新] 正在同步 requirements.txt ...", flush=True)
    cmd = [sys.executable, "-m", "pip", "install", "-r", str(req)]
    for source in (["-i", PIP_MIRROR_URL], []):
        try:
            result = subprocess.run(cmd + source, timeout=600, cwd=str(ROOT))
            if result.returncode == 0:
                break
            reason = f"pip 退出码 {result.returncode}"
        except subprocess.TimeoutExpired:
            reason = "pip 安装超时（600 秒）"
        if not source:
            raise RuntimeError(f"默认源安装失败，{reason}")
        print(f"[更新] 镜像源安装失败，{reason}，重试默认源...", flush=True)
    if not _requirements_met(req):
        raise RuntimeError("安装后仍有依赖缺失或版本不满足 requirements.txt")
    _DEPS_PATH.parent.mkdir(exist_ok=True)
    _DEPS_PATH.write_bytes(digest.encode())


def check_git_update() -> bool | None:
    """True for a new revision, False for up-to-date, None for skipped/failed."""
    if not (ROOT / ".git").exists():
        return None
    try:
        if _STAMP_PATH.exists():
            last_ts = float(_STAMP_PATH.read_text(encoding="utf-8").strip() or "0")
            if (time.time() - last_ts) < _CHECK_INTERVAL_SEC:
                return None
    except Exception:
        pass

    print("正在检查更新...", flush=True)
    try:
        dirty = _run(["git", "status", "--porcelain", "-uno"], timeout=2).stdout.strip()
        if dirty:
            print("[更新] 本地有未提交修改，跳过自动更新", flush=True)
            return None

        origin = _migrate_legacy_origin()
        old = _run(["git", "rev-parse", "--short", "HEAD"], timeout=2).stdout.strip()

        r = _run(["git", "pull", "--ff-only"], timeout=15)
        if r.returncode != 0:
            branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], timeout=2).stdout.strip()
            alt_url = ""
            if origin.startswith(MIRROR_PREFIX):
                alt_url = origin[len(MIRROR_PREFIX):]
            elif origin == REPO_DIRECT_URL:
                alt_url = f"{MIRROR_PREFIX}{REPO_DIRECT_URL}"
            if alt_url and branch and branch != "HEAD":
                label = "GitHub 原站" if not alt_url.startswith(MIRROR_PREFIX) else "国内镜像"
                print(f"[更新] 默认源拉取失败，尝试通过 {label} 更新...", flush=True)
                r = _run(["git", "pull", "--ff-only", alt_url, branch], timeout=20)
        if r.returncode != 0:
            print("[更新] 跳过自动更新（网络超时或分支偏离，下次启动将自动重试）", flush=True)
            return None

        new = _run(["git", "rev-parse", "--short", "HEAD"], timeout=2).stdout.strip()
        if new and new != old:
            print(f"[更新] 已自动更新至最新版本 ({old} -> {new})", flush=True)
            return True
        print("[更新] 当前已是最新版本", flush=True)
        return False
    except Exception:
        print("[更新] 跳过自动更新（超时或环境不支持，下次启动将自动重试）", flush=True)
        return None


def main(argv: list[str] | None = None):
    args = sys.argv[1:] if argv is None else argv
    repair = "--sync-deps" in args
    updated = None if repair or "--weights-only" in args else check_git_update()
    if updated:
        # Run both checks with the newly pulled updater and trust pin.
        return subprocess.run(
            [sys.executable, str(ROOT / "auto_update.py"), "--after-pull", "--weights-only"],
            cwd=str(ROOT),
        ).returncode
    if repair or "--after-pull" in args or "--weights-only" not in args:
        try:
            _sync_requirements(force=repair)
        except (OSError, RuntimeError, ValueError, ImportError, subprocess.SubprocessError) as exc:
            print(f"[错误] Python 依赖同步失败：{exc}。请检查网络及运行环境后重试。", flush=True)
            return 1
        if repair and "--weights-only" not in args:
            return 0
        if updated is False or "--after-pull" in args:
            _touch_stamp()
    return 0 if ensure_satori_weights() else 1


if __name__ == "__main__":
    raise SystemExit(main())
