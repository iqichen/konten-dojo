import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import auto_update as updater


class UpdateTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / ".git").mkdir()
        self.enterContext(mock.patch.multiple(updater, ROOT=root, _STAMP_PATH=root / "stamp"))

    def test_timeout_tries_mirror(self):
        def git(args, timeout):
            if args == ["git", "pull", "--ff-only"]:
                self.assertEqual(timeout, 15)
                raise subprocess.TimeoutExpired(args, timeout)
            output = {"status": "", "remote": updater.REPO_DIRECT_URL[:-4] + "/",
                      "rev-parse": "main" if "--abbrev-ref" in args else "abc123",
                      "pull": ""}
            return subprocess.CompletedProcess(args, 0, output[args[1]])

        with mock.patch.object(updater, "_run", side_effect=git) as run:
            self.assertIs(updater.check_git_update(), False)
        run.assert_any_call(["git", "pull", "--ff-only",
                             updater.MIRROR_PREFIX + updater.REPO_DIRECT_URL, "main"], timeout=20)
        self.assertEqual(updater.read_update_status()["source"], "gh-proxy.com")

    def test_resume_or_restart_when_range_ignored(self):
        part = updater.ROOT / "model.part"
        for code, payload in ((206, b"def"), (200, b"abcdef")):
            with self.subTest(code=code):
                part.write_bytes(b"abc")
                response = io.BytesIO(payload)
                response.status = code
                response.headers = {"Content-Length": str(len(payload))}
                if code == 206:
                    response.headers["Content-Range"] = "bytes 3-5/6"
                with mock.patch("urllib.request.urlopen", return_value=response) as request:
                    updater._download_url("https://example.org/model", part, "model")
                self.assertEqual(request.call_args.args[0].get_header("Range"), "bytes=3-")
                self.assertEqual(part.read_bytes(), b"abcdef")

    def test_interrupted_download_retains_partial(self):
        part = updater.ROOT / "model.part"
        response = io.BytesIO(b"abc")
        response.status = 200
        response.headers = {"Content-Length": "6"}
        with mock.patch("urllib.request.urlopen", return_value=response), self.assertRaises(OSError):
            updater._download_url("https://example.org/model", part, "model")
        self.assertEqual(part.read_bytes(), b"abc")

    def test_read_only_check_persists_status(self):
        self.assertEqual(updater.read_update_status(), {})
        outputs = iter(["main", "a" * 40, updater.REPO_DIRECT_URL, "b" * 40 + "\trefs/heads/main"])

        def git(args, timeout=3):
            self.assertIn(args[1], {"rev-parse", "remote", "ls-remote", "merge-base"})
            if args[1] == "merge-base":
                return subprocess.CompletedProcess(args, 1)
            return subprocess.CompletedProcess(args, 0, next(outputs))

        with mock.patch.object(updater, "_run", side_effect=git):
            status = updater.check_remote_version()
        path = updater.ROOT / "data/update_status.json"
        self.assertEqual(status, json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(status, updater.read_update_status())
        self.assertEqual(status["state"], "update_available")
        self.assertEqual(set(status), {"checked_at", "state", "local_version", "remote_version",
                                       "message", "detail", "source"})
        path.write_text("{", encoding="utf-8")
        self.assertEqual(updater.read_update_status(), {})
