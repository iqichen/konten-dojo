import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from backend import ROOT, __main__ as launcher

HEALTH = dict(version=launcher.APP_VERSION, model_tag=launcher.MODEL_TAG,
              model_display_name=launcher.MODEL_DISPLAY_NAME, userscript_version=None, update_status={})
OK = b"HTTP/1.0 200 OK\r\n\r\n"


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.browser = self.enterContext(patch.object(launcher.webbrowser, "open"))
        self.enterContext(patch.object(sys, "argv", ["dojo", "--reuse-if-running", "--open"]))
        self.enterContext(patch("builtins.print"))

    def listen(self, reply=None, *, drip=False, delay=0):
        listener = self.enterContext(socket.socket())
        listener.bind((launcher.HOST, 0))
        listener.listen()
        self.enterContext(patch.object(launcher, "PORT", listener.getsockname()[1]))
        if reply is None:
            return

        def respond():
            try:
                with listener.accept()[0] as client:
                    client.settimeout(2)
                    request = client.makefile("rb")
                    with request:
                        if not request.readline().startswith(b"GET /api/health "):
                            return
                        while request.readline().strip():
                            pass
                        time.sleep(delay)
                        client.sendall(reply)
                        if drip:
                            for _ in range(100):
                                time.sleep(0.03)
                                client.sendall(b" ")
            except OSError:
                pass  # Client closed on timeout.

        thread = threading.Thread(target=respond, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)

    def test_free_port_lightweight(self):
        result = subprocess.run([sys.executable, "-B", "-c", """
import sys
from backend import __main__ as launcher
launcher.PORT = 0
rc = launcher.main()
assert not {'uvicorn', 'backend.api.server', 'torch', 'backend.ai'}.intersection(sys.modules)
sys.exit(rc)
""", "--reuse-if-running", "--open"], cwd=ROOT, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_reuse(self):
        for open_browser in (True, False):
            with self.subTest(open_browser=open_browser):
                if not open_browser:
                    sys.argv.remove("--open")
                body = json.dumps(HEALTH).encode().ljust(65536)
                self.listen(OK + body)
                self.assertEqual(launcher.main(), 0)
                if open_browser:
                    self.browser.assert_called_once_with(f"http://127.0.0.1:{launcher.PORT}")
                else:
                    self.browser.assert_not_called()
                self.browser.reset_mock()

    def test_mismatch(self):
        for field in ("version", "model_tag", "model_display_name"):
            with self.subTest(field=field), patch("builtins.print") as output:
                self.listen(OK + json.dumps({**HEALTH, field: "old"}).encode())
                self.assertEqual(launcher.main(), 1)
                self.assertIn("保存对局", output.call_args.args[0])
                self.browser.assert_not_called()

    def test_foreign_listener(self):
        body = json.dumps(HEALTH).encode()
        for reply in (b"not HTTP\r\n", b"HTTP/1.0 503 Busy\r\n\r\n" + body,
                      OK + b"{}", OK + b"[", OK + body.ljust(65537)):
            with self.subTest(reply=reply[:30]), patch("builtins.print") as output:
                self.listen(reply)
                self.assertEqual(launcher.main(), 1)
                self.assertIn("其他程序", output.call_args.args[0])
                self.browser.assert_not_called()

    def test_simultaneous_start(self):
        sys.argv.remove("--reuse-if-running")
        self.listen(OK + json.dumps(HEALTH).encode(), delay=0.1)
        with patch.object(launcher, "_serve") as serve:
            self.assertEqual(launcher.main(), 0)
            serve.assert_not_called()
            self.browser.assert_called_once_with(f"http://127.0.0.1:{launcher.PORT}")

    def test_deadline(self):
        with self.assertRaises(TimeoutError):
            launcher._read_health(time.monotonic() - 1)
        for probe in (True, False):
            if not probe:
                sys.argv.remove("--reuse-if-running")
            for drip in (True, False):
                with (self.subTest(probe=probe, drip=drip),
                      patch.object(launcher, "STARTUP_TIMEOUT", 0.25),
                      patch.object(launcher, "PROBE_TIMEOUT", 0.25)):
                    self.listen(OK + json.dumps(HEALTH).encode() if drip else None, drip=drip)
                    start = time.monotonic()
                    self.assertEqual(launcher.main(), 1)
                    self.assertLess(time.monotonic() - start, 1.2)
                    self.browser.assert_not_called()

    def test_serve_exit(self):
        with (patch.dict(os.environ, DOJO_SKIP_WARMUP="1"), patch.object(sys, "argv", ["dojo"]),
              patch("uvicorn.Server") as server, patch("uvicorn.Config"),
              patch.object(launcher.logging, "getLogger"), socket.socket() as sock):
            server.return_value.started = False
            server.return_value.run.side_effect = KeyboardInterrupt
            self.assertIsNone(launcher._serve(sock))
            server.return_value.run.assert_called_once_with(sockets=[sock])
            server.return_value.run.side_effect = None
            with self.assertRaises(SystemExit) as error:
                launcher._serve(sock)
            self.assertEqual(error.exception.code, 1)

    def test_exiting_server_never_opens(self):
        launcher._open_browser_when_ready(Mock(should_exit=True, started=True))
        self.browser.assert_not_called()


class LauncherScripts(unittest.TestCase):
    def test_line_endings_and_bash_syntax(self):
        bat = (ROOT / "启动魂天道场.bat").read_bytes()
        self.assertEqual(bat, b"\r\n".join(bat.splitlines()) + b"\r\n")
        command = (ROOT / "启动魂天道场.command").read_bytes()
        self.assertNotIn(b"\r", command)
        self.assertLess(command.index(b"--reuse-if-running --open"), command.index(b"auto_update.py"))
        bash = shutil.which("bash")
        if os.name == "nt" and not bash:
            bash = Path(shutil.which("git")).parents[1] / "bin/bash.exe"
        subprocess.run([bash, "-n"], input=command, check=True)

    @unittest.skipUnless(os.name == "nt", "cmd.exe required")
    def test_batch_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = (ROOT / "启动魂天道场.bat").read_text(encoding="utf-8")
            python = r'".venv\Scripts\python.exe"'
            (root / "run.bat").write_text(script.replace(python, "call fake.cmd")
                                         .replace("if not exist call fake.cmd", "if not exist fake.cmd"),
                                         encoding="utf-8")
            (root / "fake.cmd").write_text(
                '@echo %*>>calls.txt\n@if "%3"=="--reuse-if-running" exit /b %PROBE%\n@exit /b 0\n')
            for code in (0, 1, 2):
                with self.subTest(code=code):
                    calls = root / "calls.txt"
                    calls.write_text("")
                    result = subprocess.run(["cmd", "/d", "/c", "run.bat"], cwd=root, input=b"\n",
                                            env=dict(os.environ, PROBE=str(code)), capture_output=True, timeout=5)
                    self.assertEqual(result.returncode, int(code == 1), result.stdout)
                    expected = ["-m backend --reuse-if-running --open"]
                    if code == 2:
                        expected += ["auto_update.py", "-m backend --open"]
                    self.assertEqual(calls.read_text().splitlines(), expected)
