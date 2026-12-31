"""Check the distributable product without reading any research or replay files."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from backend import APP_VERSION, ROOT
from backend.ai.bundle import validate_metadata
from backend.ai.satori_identity import (
    BUNDLE_SHA256, MACOS_RELEASE_TAG, MODEL_DIR, MODEL_DISPLAY_NAME, MODEL_TAG,
    RELEASE_TAG,
)
from backend.api.server import api_health, app, index, userscript_file
from backend.api.schemas import MajsoulImportJobReq


class Distribution(unittest.TestCase):
    def test_repair_leaves_untracked_and_ignored_files_in_place(self):
        script = (ROOT / "更新失败修复.bat").read_text(encoding="utf-8")
        self.assertIn('git stash push -m "auto-backup-before-repair"', script)
        self.assertNotIn("stash push -u", script)
        self.assertNotIn("git clean", script)
        self.assertEqual([line for line in script.splitlines() if line.startswith("git checkout")],
                         ["git checkout --no-overwrite-ignore -B main origin/main"])

    def test_release_identity(self):
        html = index().body.decode()
        self.assertEqual((APP_VERSION, MODEL_TAG), ("5.4.4", "satori-3.1"))
        self.assertEqual(app.version, APP_VERSION)
        self.assertIn(f"魂天道场 v{APP_VERSION} · {MODEL_DISPLAY_NAME}", html)
        self.assertEqual(MajsoulImportJobReq(model_tag=MODEL_TAG).model_tag, MODEL_TAG)
        self.assertEqual(Path(userscript_file().path), ROOT / "integrations/konten-dojo.user.js")
        self.assertIn(MODEL_TAG, Path(userscript_file().path).read_text(encoding="utf-8"))
        self.assertEqual(api_health()["userscript_version"], "5.2.1")

    def test_all_rooms_share_eight_four_character_topics(self):
        from backend.puzzle.lesson_selection import ROOM_TOPICS
        from backend.puzzle.puzzle_gen import PuzzleBank
        stage_menu = index().body.decode().split('id="pzStageSel"', 1)[1].split("</select>", 1)[0]
        names = "综合演练 牌理手筋 速攻打点 副露抉择 立直决断 押引攻防 弃和避铳 终局顺位".split()
        self.assertEqual(list(PuzzleBank.SCENARIO_CN.values()), names)
        self.assertEqual(stage_menu.count("<option "), 8)
        for room in ("silver", "gold", "jade", "throne"):
            self.assertEqual(ROOM_TOPICS[room], tuple(PuzzleBank.SCENARIO_CN))
        for key, name in PuzzleBank.SCENARIO_CN.items():
            self.assertEqual(len(name), 4)
            selected = " selected" if key == "all" else ""
            self.assertIn(f'<option value="{key}"{selected}>{name}</option>', stage_menu)
        for old, new in {"basic_eff":"efficiency", "safe_fold":"defense", "shape_value":"speed_value",
                         "all_last":"placement", "counter_intuitive":"all"}.items():
            self.assertEqual(PuzzleBank._normalize_stage(old), new)
        self.assertEqual(PuzzleBank.DEFAULT_KEY, ("all", 4, "gold"))

    def test_release_config(self):
        if not BUNDLE_SHA256:
            with self.assertRaisesRegex(ValueError, "发布摘要尚未固定"):
                validate_metadata(MODEL_DIR)
            return
        self.assertEqual(hashlib.sha256((MODEL_DIR / "SHA256SUMS").read_bytes()).hexdigest(), BUNDLE_SHA256)
        calibration = json.loads((MODEL_DIR / "calibration.json").read_bytes())
        from backend.ai.satori_scoring import PT_TO_DELTA_Q
        self.assertEqual(calibration["bot"], "C")
        self.assertAlmostEqual(calibration["pt_to_delta_q"], PT_TO_DELTA_Q)
        self.assertEqual(calibration["pt_grades"], {"excellent_max_pt": .020, "bad_min_pt": .090})
        sources = validate_metadata(MODEL_DIR)
        self.assertTrue({"engine.py", "ftt.py", "protocol.py", "satori3_engine.py"} <= sources.keys())
        native = "libmikiri_c.dylib" if RELEASE_TAG == MACOS_RELEASE_TAG else "libmikiri_c.dll"
        for name in ("MODEL-LICENSE.txt", "MIKIRI-LICENSE.txt", native,
                     "riichi-4p-2613.safetensors", "calibration.json"):
            self.assertTrue((MODEL_DIR / name).is_file())
        for folder in ("scripts", "docs"):
            self.assertEqual((ROOT / folder / "konten-dojo.user.js").read_bytes(),
                             Path(userscript_file().path).read_bytes())
        with tempfile.TemporaryDirectory() as where:
            folder = Path(where)
            (folder / "SHA256SUMS").write_bytes((MODEL_DIR / "SHA256SUMS").read_bytes())
            with self.assertRaisesRegex(ValueError, "Missing bundle file"):
                validate_metadata(folder)
