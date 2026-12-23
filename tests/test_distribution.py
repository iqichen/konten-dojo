"""Check the distributable product without reading any research or replay files."""
import json
from pathlib import Path
import tempfile
import unittest

from backend import APP_VERSION, ROOT
from backend.ai.bundle import validate_metadata
from backend.ai.satori_identity import MODEL_DIR, MODEL_TAG
from backend.api.server import api_health, app, index, userscript_file
from backend.api.schemas import MajsoulImportJobReq


class Distribution(unittest.TestCase):
    def test_release_identity(self):
        html = index().body.decode()
        self.assertEqual((APP_VERSION, MODEL_TAG), ("4.6.2", "Satori 2.0"))
        self.assertEqual(app.version, APP_VERSION)
        self.assertIn(f"魂天道场 v{APP_VERSION} · {MODEL_TAG}", html)
        self.assertEqual(MajsoulImportJobReq(model_tag=MODEL_TAG).model_tag, MODEL_TAG)
        self.assertEqual(Path(userscript_file().path), ROOT / "integrations/konten-dojo.user.js")
        self.assertIn(MODEL_TAG, Path(userscript_file().path).read_text(encoding="utf-8"))
        self.assertEqual(api_health()["userscript_version"], "4.1")

    def test_release_config(self):
        validate_metadata(MODEL_DIR, 54_876_527)
        with self.assertRaises(ValueError):
            validate_metadata(MODEL_DIR, 54_876_526)
        with tempfile.TemporaryDirectory() as where:
            folder = Path(where)
            for key, value in (("version", "1.0"), ("action_space", 45), ("sha256", "old")):
                for name in ("manifest.json", "config.json"):
                    data = json.loads((MODEL_DIR / name).read_bytes())
                    if key in data:
                        data[key] = value
                        (folder / name).write_text(json.dumps(data), encoding="utf-8")
                    else:
                        (folder / name).write_bytes((MODEL_DIR / name).read_bytes())
                with self.subTest(key=key), self.assertRaises(ValueError):
                    validate_metadata(folder, 54_876_527)
