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
        raw = (Path(__file__).resolve().parent.parent / "启动魂天道场.bat").read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
