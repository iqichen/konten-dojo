import errno
import http.client
import json
import logging
import os
import socket
import sys
import threading
import time
import webbrowser

from backend import APP_VERSION, MODEL_DISPLAY_NAME, MODEL_TAG

HOST = "127.0.0.1"
PORT = 8765
STARTUP_TIMEOUT = 5
PROBE_TIMEOUT = 1.5


def _preimport_torch():
    from backend.ai.satori_config import torch_available

    # Python's module lock also gates the regular import in bundle._check_cuda.
    # Leave device probing and the CPU fallback to that single initialization path.
    if not torch_available():
        return
    try:
        import torch  # noqa: F401
    except Exception:
        pass


class _QuietPollFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/puzzle_analysis/" not in record.getMessage()


def _stop_reading(sock):
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # The response already closed the socket.


def _read_health(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    conn = http.client.HTTPConnection(HOST, PORT, timeout=min(1, remaining))
    conn.connect()
    # A socket timeout alone cannot bound a stream of slowly arriving bytes.
    remaining = deadline - time.monotonic()
    timer = threading.Timer(max(0, remaining), _stop_reading, args=(conn.sock,))
    timer.start()
    try:
        conn.request("GET", "/api/health")
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError
            body = response.read(65537)
            if len(body) > 65536 or response.length:
                raise ValueError
            data = json.loads(body)
            if not isinstance(data, dict) or not {
                "version", "model_tag", "model_display_name", "userscript_version", "update_status"
            }.issubset(data):
                raise ValueError
            if time.monotonic() >= deadline:
                raise TimeoutError
            return data
    finally:
        timer.cancel()
        conn.close()


def _reuse_running_server(probe=False):
    # A simultaneous launch may have bound the port before Uvicorn is ready.
    deadline = time.monotonic() + (PROBE_TIMEOUT if probe else STARTUP_TIMEOUT)
    while time.monotonic() < deadline:
        try:
            data = _read_health(deadline)
        except (TimeoutError, ConnectionError):
            if probe:
                break
            time.sleep(max(0, min(0.1, deadline - time.monotonic())))
            continue
        except (OSError, http.client.HTTPException, ValueError, RecursionError):
            break
        if (data["version"] != APP_VERSION or data["model_tag"] != MODEL_TAG
                or data["model_display_name"] != MODEL_DISPLAY_NAME):
            print(f"端口 {PORT} 上已有其他版本或模型的道场在运行"
                  f"（v{data['version']} · {data['model_display_name']}），请先保存对局并关闭旧窗口后再更新重启。")
            return 1
        url = f"http://{HOST}:{PORT}"
        print(f"魂天道场已在运行，正在打开 {url}")
        if "--open" in sys.argv:
            webbrowser.open(url)
        return 0
    print(f"端口 {PORT} 已被其他程序占用，请先关闭占用程序后再启动魂天道场。")
    return 1


def _open_browser_when_ready(server):
    for _ in range(120):
        if server.should_exit:
            return
        if server.started:
            webbrowser.open(f"http://{HOST}:{PORT}")
            return
        time.sleep(0.25)


def main():
    probe = "--reuse-if-running" in sys.argv
    with socket.socket() as sock:
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, PORT))
            if probe:
                return 2  # Free port. The launcher can proceed with updates.
            sock.listen()
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10013:
                return _reuse_running_server(probe)
            raise
        _serve(sock)


def _serve(sock):
    from backend.ai.satori_config import default_device, torch_available

    if (os.getenv("DOJO_SKIP_WARMUP") != "1" and default_device() in ("auto", "cuda")
            and torch_available()):
        threading.Thread(target=_preimport_torch, name="torch-import", daemon=True).start()

    from backend.api.server import app
    import uvicorn

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(f"魂天道场 v{APP_VERSION}")
        except Exception:
            pass

    logging.getLogger("uvicorn.access").addFilter(_QuietPollFilter())
    print("=" * 62, flush=True)
    print(f"  魂天道场 v{APP_VERSION}  |  作者：B站UP主 忆灬曾经的过去", flush=True)
    print("  开源地址：https://github.com/iqichen/konten-dojo", flush=True)
    print("=" * 62, flush=True)
    print(f"魂天道场 v{APP_VERSION} · {MODEL_DISPLAY_NAME} · http://{HOST}:{PORT}", flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT))
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=(server,), daemon=True).start()
    try:
        server.run(sockets=[sock])
    except KeyboardInterrupt:
        return
    if not server.started:
        raise SystemExit(1)


if __name__ == "__main__":
    sys.exit(main())
