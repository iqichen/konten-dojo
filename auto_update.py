"""Safe auto-updater and Satori 3.0 bundle bootstrapper invoked by 启动魂天道场.bat."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from importlib import metadata
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from backend import APP_VERSION, ROOT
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
    return subprocess.run(args, capture_output=True, text=True, errors="replace", timeout=timeout,
                          cwd=str(ROOT), env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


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
    offset = dest.stat().st_size if dest.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "konten-dojo-updater"})
    if offset:
        req.add_header("Range", f"bytes={offset}-")
    try:
        response = urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as exc:
        if exc.code != 416 or not offset:
            raise
        # A full, verified partial would already have been installed by repair().
        exc.close()
        req.remove_header("Range")
        offset = 0
        response = urllib.request.urlopen(req, timeout=timeout)
    with response as resp:
        length = int(resp.headers.get("Content-Length") or 0)
        total = length
        if resp.status == 206:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+|\*)", resp.headers.get("Content-Range", ""))
            if not match or int(match[1]) != offset:
                raise OSError("断点续传位置不匹配")
            total = int(match[3]) if match[3] != "*" else int(match[2]) + 1
        elif resp.status == 200:
            offset = 0
        else:
            raise OSError(f"HTTP {resp.status}")
        done = offset
        started = last = time.monotonic()
        with dest.open("ab" if offset else "wb") as out:
            while True:
                chunk = resp.read(256 * 1024)
                out.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if now - last >= 0.3 or not chunk:
                    last = now
                    pct = f"{done * 100 / total:.1f}%" if total else "--%"
                    size = f"{total / 2**20:.1f}" if total else "?"
                    speed = (done - offset) / 2**20 / max(now - started, .001)
                    print(f"\r[模型] {label} {pct}  {done / 2**20:.1f}/{size} MB  {speed:.1f} MB/s",
                          end="" if chunk else "\n", flush=True)
                if not chunk:
                    break
        if total and done < total:
            raise OSError("下载中断，已保留进度")


def ensure_satori_weights(model_dir: pathlib.Path = MODEL_DIR, downloader=None) -> bool:
    """Authenticate the manifest before using any filenames, then repair only bad files."""
    folder = pathlib.Path(model_dir)
    fetch = downloader or _download_url

    def repair(name, digest):
        target = folder / name
        part = folder / (name + ".part")
        if target.is_symlink() or part.is_symlink() or (part.exists() and part.stat().st_nlink > 1):
            raise ValueError(f"拒绝模型目录中的链接 {name}")
        if part.is_file() and _sha256_file(part) == digest:
            os.replace(part, target)
            return
        if target.is_file() and _sha256_file(target) == digest:
            # The strict bundle validator rejects leftover, mismatched partials.
            part.unlink(missing_ok=True)
            return
        for base in (RELEASE_MIRROR, RELEASE_BASE):
            try:
                fetch(f"{base}/{name}", part, name)
                if _sha256_file(part) != digest:
                    part.unlink()
                    raise ValueError("SHA-256 校验失败")
                os.replace(part, target)
                return
            except Exception as exc:
                print(f"[模型] {base}/{name} 获取失败 ({exc})", flush=True)
        raise OSError(f"无法补齐 {name}")

    try:
        if folder.is_symlink():
            raise ValueError("拒绝模型目录链接")
        folder.mkdir(parents=True, exist_ok=True)
        try:
            # A complete offline pack only needs one pass over the large weights.
            bundle.validate_metadata(folder)
        except (OSError, ValueError):
            repair("SHA256SUMS", bundle.BUNDLE_SHA256)
            for name, digest in bundle.read_checksums(folder).items():
                repair(name, digest)
            bundle.validate_metadata(folder)
        print(f"[模型] {MODEL_TAG} 全部文件已通过 SHA-256 校验", flush=True)
        return True
    except (ValueError, OSError) as exc:
        print(f"[模型] {MODEL_TAG} 未通过校验 ({exc})", flush=True)
        return False


def _sources(origin):
    """Canonicalize only this project's known HTTPS remotes."""
    url = origin.strip().rstrip("/")
    mirrored = False
    prefixes = [f"{scheme}://{host}/" for scheme in ("https", "http")
                for host in ("gh-proxy.com", *LEGACY_MIRROR_HOSTS)]
    while prefix := next((p for p in prefixes if url.startswith(p)), None):
        mirrored = True
        url = url[len(prefix):]
    if url.removesuffix(".git") != REPO_DIRECT_URL.removesuffix(".git"):
        return [origin]
    direct, mirror = REPO_DIRECT_URL, MIRROR_PREFIX + REPO_DIRECT_URL
    return [mirror, direct] if mirrored else [direct, mirror]


def _migrate_legacy_origin() -> str:
    origin = _run(["git", "remote", "get-url", "origin"], timeout=2).stdout.strip()
    normalized = _sources(origin)[0]
    if normalized != origin:
        result = _run(["git", "remote", "set-url", "origin", normalized], timeout=2)
        if result.returncode == 0:
            print("[更新] 已规范化 origin 更新源", flush=True)
            return normalized
    return origin


def read_update_status():
    try:
        data = json.loads((ROOT / "data/update_status.json").read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _status(state, message, detail="", source="", remote_version=""):
    data = dict(checked_at=datetime.now(timezone.utc).isoformat(), state=state,
                local_version=APP_VERSION, remote_version=remote_version,
                message=message, detail=detail, source=source)
    path = ROOT / "data/update_status.json"
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as f:
            tmp = pathlib.Path(f.name)
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError as exc:
        print(f"[更新] 无法保存更新状态 ({exc})", flush=True)
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return data


def _git_value(*args):
    result = _run(["git", *args], timeout=2)
    if result.returncode or not result.stdout.strip():
        raise ValueError("无法读取 Git 仓库信息")
    return result.stdout.strip()


def _source_name(url):
    if url == REPO_DIRECT_URL:
        return "GitHub"
    return "gh-proxy.com" if url.startswith(MIRROR_PREFIX) else "origin"


def check_remote_version():
    """Compare branch tips without fetching objects or changing local Git state."""
    if not (ROOT / ".git").exists():
        return _status("skipped", "未找到 Git 仓库，请运行更新失败修复.bat")
    try:
        branch = _git_value("rev-parse", "--abbrev-ref", "HEAD")
        if branch == "HEAD":
            return _status("skipped", "当前未切换到本地分支")
        head = _git_value("rev-parse", "HEAD")
        origin = _git_value("remote", "get-url", "origin")
        for i, url in enumerate(_sources(origin)):
            source = _source_name(url)
            try:
                result = _run(["git", "ls-remote", "--heads", url if i else "origin",
                               f"refs/heads/{branch}"], timeout=5)
            except subprocess.TimeoutExpired:
                continue
            if result.returncode:
                continue
            if not result.stdout.strip():
                return _status("error", "远端未找到当前分支", branch, source)
            remote = result.stdout.split()[0]
            if remote == head:
                return _status("up_to_date", "当前已是最新版本", head[:10], source, APP_VERSION)
            if _run(["git", "merge-base", "--is-ancestor", remote, head]).returncode == 0:
                return _status("up_to_date", "本地已包含远端更新", head[:10], source, remote[:10])
            return _status("update_available", "远端有新提交，重启道场以尝试更新",
                           f"{head[:10]} → {remote[:10]}", source, remote[:10])
        return _status("offline", "无法连接更新源，请检查网络后重试", "git ls-remote", source)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return _status("error", "无法检查更新，请检查 Git 环境", str(exc))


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
        _status("skipped", "未找到 Git 仓库，请运行更新失败修复.bat")
        return None
    try:
        if time.time() - float(_STAMP_PATH.read_text(encoding="utf-8")) < _CHECK_INTERVAL_SEC:
            previous = read_update_status()
            if not previous:
                _status("skipped", "近期已检查，暂不重复检查")
            if previous.get("state") != "update_available":
                return None
    except (OSError, ValueError):
        pass

    print("正在检查更新...", flush=True)
    try:
        dirty = _run(["git", "status", "--porcelain", "-uno"], timeout=2)
        if dirty.returncode:
            raise ValueError("无法检查本地修改")
        if dirty.stdout.strip():
            message = "本地有未提交修改，跳过自动更新"
            print(f"[更新] {message}", flush=True)
            _status("skipped", message)
            return None

        origin = _migrate_legacy_origin()
        old = _git_value("rev-parse", "--short", "HEAD")
        failures = []
        state = "offline"
        for i, url in enumerate(_sources(origin)):
            source = _source_name(url)
            args = ["git", "pull", "--ff-only"]
            if i:
                branch = _git_value("rev-parse", "--abbrev-ref", "HEAD")
                if branch == "HEAD":
                    break
                print(f"[更新] 默认源拉取失败，尝试通过 {source} 更新...", flush=True)
                args.extend([url, branch])
            try:
                result = _run(args, timeout=20 if i else 15)
            except subprocess.TimeoutExpired:
                failures.append(f"{source} 超时")
                continue
            if result.returncode:
                state = "error"
                failures.append(f"{source} git pull 退出码 {result.returncode}")
                continue
            new = _git_value("rev-parse", "--short", "HEAD")
            changed = new != old
            message = "已自动更新至最新版本" if changed else "当前已是最新版本"
            print(f"[更新] {message} ({new})", flush=True)
            _status("updated" if changed else "up_to_date", message,
                    f"{old} → {new}", source, new if changed else APP_VERSION)
            return changed
        message = "更新失败，请检查网络和本地分支后重试"
        _status(state, message, "；".join(failures), source)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        message = "自动更新失败，请检查 Git 环境"
        _status("error", message, str(exc))
    print(f"[更新] {message}", flush=True)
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
            _status("error", "Python 依赖同步失败，请运行更新失败修复.bat", str(exc))
            print(f"[错误] Python 依赖同步失败：{exc}。请检查网络及运行环境后重试。", flush=True)
            return 1
        if repair and "--weights-only" not in args:
            return 0
        if updated is False or "--after-pull" in args:
            _touch_stamp()
    if not ensure_satori_weights():
        _status("error", "模型校验失败，请检查网络或离线模型包", MODEL_TAG)
        return 1
    if "--after-pull" in args:
        previous = read_update_status()
        _status("updated", "已自动更新至最新版本", previous.get("detail", ""),
                previous.get("source", ""), APP_VERSION)
    elif "--repaired" in args:
        _status("updated", "修复完成，模型已通过校验", source="origin", remote_version=APP_VERSION)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
