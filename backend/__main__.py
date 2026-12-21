import logging
import os
import socket
import sys
import threading
import time
import webbrowser
from backend.ai.satori_identity import MODEL_TAG
from backend.ai.satori_engine import SatoriModel
from backend import APP_VERSION
from backend.api.server import app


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
    # Warm up Satori weights BEFORE binding port and opening browser
    print(f"魂天道场 v{APP_VERSION} · 正在加载 {MODEL_TAG} 模型权重，请稍候...", flush=True)
    m = SatoriModel.get()
    print(f"魂天道场 v{APP_VERSION} 就绪 ({m.device_label}) -> http://127.0.0.1:8765", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=("127.0.0.1", 8765), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)


if __name__ == "__main__":
    main()
