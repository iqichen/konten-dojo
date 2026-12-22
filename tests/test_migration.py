"""Regression tests for seamless v4.0.x -> v4.3.3 migration and auto-updater."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import auto_update
from backend.replay import paipu_store


class MigrationTests(unittest.TestCase):
    def test_ensure_satori_weights_mirror_fallback_and_sha256(self):
        payload = b"fake-satori-weights-bytes"
        expected_sha = hashlib.sha256(payload).hexdigest()
        attempts = []

        def fake_download(url: str, dest: Path, label: str):
            attempts.append((url, label))
            if label == "model.pt" and "gh-proxy.com" in url:
                raise OSError("mirror timeout")
            data = payload if label == "model.pt" else b'{"ok":true}'
            dest.write_bytes(data)

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "satori-2.0"
            ok = auto_update.ensure_satori_weights(mdir, expected_sha256=expected_sha, downloader=fake_download)
            self.assertTrue(ok)
            self.assertEqual((mdir / "model.pt").read_bytes(), payload)
            self.assertTrue((mdir / "manifest.json").is_file())
            self.assertTrue((mdir / "config.json").is_file())
            # Mirror tried first, then GitHub direct for model.pt
            self.assertIn("gh-proxy.com", attempts[0][0])
            self.assertIn("github.com/iqichen/konten-dojo/releases/download/satori-2.0/model.pt", attempts[1][0])

            # Second call is a complete no-op when hashes match
            attempts.clear()
            ok2 = auto_update.ensure_satori_weights(mdir, expected_sha256=expected_sha, downloader=fake_download)
            self.assertTrue(ok2)
            self.assertEqual(attempts, [])

            # Corrupt model.pt triggers re-download
            (mdir / "model.pt").write_bytes(b"corrupted")
            ok3 = auto_update.ensure_satori_weights(mdir, expected_sha256=expected_sha, downloader=fake_download)
            self.assertTrue(ok3)
            self.assertEqual((mdir / "model.pt").read_bytes(), payload)

    def test_ensure_satori_weights_rejects_bad_sha256(self):
        def bad_download(url: str, dest: Path, label: str):
            dest.write_bytes(b"wrong-content")

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "satori-2.0"
            ok = auto_update.ensure_satori_weights(mdir, expected_sha256="0" * 64, downloader=bad_download)
            self.assertFalse(ok)
            self.assertFalse((mdir / "model.pt").exists())

    def test_legacy_replays_lossless_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "replays"
            target = root / "data" / "replays"
            (legacy / "majsoul").mkdir(parents=True)
            (legacy / "puzzles").mkdir(parents=True)
            (legacy / "majsoul" / "old1.json").write_text('{"old":1}', encoding="utf-8")
            (legacy / "puzzles" / "pz1.json").write_text('{"pz":1}', encoding="utf-8")
            (legacy / "index.json").write_text(json.dumps([
                {"id": "ms_old1", "category": "majsoul", "rel_path": "majsoul/old1.json"},
                {"id": "pz_1", "category": "puzzle", "rel_path": "puzzles/pz1.json"},
            ]), encoding="utf-8")

            # Existing new entry must be preserved untouched
            (target / "majsoul").mkdir(parents=True)
            (target / "majsoul" / "new1.json").write_text('{"new":1}', encoding="utf-8")
            (target / "index.json").write_text(json.dumps([
                {"id": "ms_new1", "category": "majsoul", "rel_path": "majsoul/new1.json"},
            ]), encoding="utf-8")

            with mock.patch.object(paipu_store, "REPLAYS_DIR", target), \
                 mock.patch.object(paipu_store, "LEGACY_REPLAYS_DIR", legacy), \
                 mock.patch.object(paipu_store, "INDEX_PATH", target / "index.json"), \
                 mock.patch.object(paipu_store, "SUBDIRS", {
                     "majsoul": target / "majsoul",
                     "puzzle": target / "puzzles",
                     "play": target / "plays",
                 }), \
                 mock.patch.object(paipu_store, "_legacy_migrated", False):
                paipu_store._ensure_dirs()
                merged = json.loads((target / "index.json").read_text(encoding="utf-8"))
                ids = [e["id"] for e in merged]
                self.assertEqual(ids, ["ms_new1", "ms_old1", "pz_1"])
                self.assertEqual((target / "majsoul" / "old1.json").read_text(encoding="utf-8"), '{"old":1}')
                self.assertEqual((target / "puzzles" / "pz1.json").read_text(encoding="utf-8"), '{"pz":1}')

                # Running again must stay idempotent
                paipu_store._legacy_migrated = False
                paipu_store._ensure_dirs()
                merged2 = json.loads((target / "index.json").read_text(encoding="utf-8"))
                self.assertEqual([e["id"] for e in merged2], ["ms_new1", "ms_old1", "pz_1"])

    def test_legacy_server_shim_exists(self):
        import server
        self.assertTrue(callable(server.main))
        self.assertTrue(callable(server.ensure_satori_weights))

    def test_bat_launcher_uses_crlf(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("启动魂天道场.bat", "更新失败修复.bat"):
            raw = (root / name).read_bytes()
            self.assertIn(b"\r\n", raw, name)
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), name)

    def test_migrate_legacy_origin_replaces_dead_mirror(self):
        calls = []

        def fake_run(args, timeout=3):
            calls.append(args)
            out = "https://ghfast.top/https://github.com/iqichen/konten-dojo.git\n" if "get-url" in args else ""
            return mock.Mock(returncode=0, stdout=out, stderr="")

        with mock.patch.object(auto_update, "_run", side_effect=fake_run):
            updated_url = auto_update._migrate_legacy_origin()
        self.assertEqual(updated_url, "https://gh-proxy.com/https://github.com/iqichen/konten-dojo.git")
        self.assertIn(["git", "remote", "set-url", "origin", updated_url], calls)

    def test_failed_pull_does_not_touch_stamp_and_update_reexecs_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            stamp = Path(tmp) / ".last_auto_update"
            responses = {
                ("git", "status", "--porcelain", "-uno"): mock.Mock(returncode=0, stdout=""),
                ("git", "remote", "get-url", "origin"): mock.Mock(returncode=0, stdout=auto_update.REPO_DIRECT_URL),
                ("git", "rev-parse", "--short", "HEAD"): mock.Mock(returncode=0, stdout="aaa111"),
                ("git", "pull", "--ff-only"): mock.Mock(returncode=1, stdout=""),
                ("git", "rev-parse", "--abbrev-ref", "HEAD"): mock.Mock(returncode=0, stdout="main"),
            }

            def fake_run(args, timeout=3):
                t = tuple(args)
                if t in responses:
                    return responses[t]
                return mock.Mock(returncode=1, stdout="")

            with mock.patch.object(auto_update, "_STAMP_PATH", stamp), \
                 mock.patch.object(auto_update, "_run", side_effect=fake_run):
                self.assertFalse(auto_update.check_git_update())
            self.assertFalse(stamp.exists())

        with mock.patch.object(auto_update, "check_git_update", return_value=True), \
             mock.patch.object(auto_update.subprocess, "run", return_value=mock.Mock(returncode=0)) as sp_run, \
             mock.patch.object(auto_update, "ensure_satori_weights") as ensure_w:
            auto_update.main([])
            sp_run.assert_called_once()
            self.assertIn("--weights-only", sp_run.call_args.args[0])
            ensure_w.assert_not_called()
