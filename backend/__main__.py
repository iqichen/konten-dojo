import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from backend.ai.satori_identity import MODEL_DISPLAY_NAME
from backend import APP_VERSION


def _preimport_torch():
    # Python's module lock also gates the regular import in bundle._check_cuda.
    # Leave device probing and the CPU fallback to that single initialization path.
    try:
        import torch  # noqa: F401
    except Exception:
        pass


class _QuietPollFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/puzzle_analysis/" not in record.getMessage()


def _open_browser_when_ready(host: str, port: int):
    """Wait until the HTTP server is actually listening, then open the browser."""
    url = f"http://{host}:{port}"
    for _ in range(120):
        try:
            with socket.create_connection((host, port), timeout=0.3):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.25)


def main():
    if os.getenv("DOJO_SKIP_WARMUP") != "1":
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
    print(f"魂天道场 v{APP_VERSION} · {MODEL_DISPLAY_NAME} · http://127.0.0.1:8765", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=("127.0.0.1", 8765), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
