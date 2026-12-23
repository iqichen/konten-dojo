import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

import auto_update as updater
from backend.puzzle.puzzle_gen import PuzzleBank, SatoriModel


class PuzzleInputsTests(unittest.TestCase):
    def test_ranked_actions_and_legacy_order(self):
        with mock.patch.object(SatoriModel, "get") as get:
            get.return_value.hw_profile = {"batch_rounds": 1}
            bank = PuzzleBank()
        legal = [dict(action_idx=1, action_id=k, mjai_type="dahai", pai="1m")
                 for k in ("a", "b", "c")]
        meta = dict(kyoku_events=[], pov_seat=2, all_legal=legal,
                    ranked=[legal[2], legal[0], legal[1]], board={}, env_snap=None)

        def ids():
            _, seat, actions = bank.public_inputs("p")
            self.assertEqual(seat, 2)
            return [row["action_id"] for row in actions]

        bank._store_job_meta("p", meta)
        self.assertEqual(ids(), ["c", "a", "b"])
        del meta["ranked"]
        bank._store_job_meta("p", meta)
        self.assertEqual(ids(), ["a", "b", "c"])
        bank._job_metas["p"] = meta
        self.assertEqual(ids(), ["a", "b", "c"])


class DependencyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.req = root / "requirements.txt"
        self.req.write_text("torch>=2.6.0\n")
        self.state = root / "hash"
        self.stamp = root / "stamp"
        self.enterContext(mock.patch.multiple(
            updater, ROOT=root, _DEPS_PATH=self.state, _STAMP_PATH=self.stamp))
        self.git = self.enterContext(mock.patch.object(updater, "check_git_update", return_value=False))
        self.weights = self.enterContext(mock.patch.object(updater, "ensure_satori_weights", return_value=True))
        self.run = self.enterContext(mock.patch.object(subprocess, "run"))
        self.run.return_value.returncode = 0
        self.version = self.enterContext(mock.patch.object(updater.metadata, "version", return_value="2.6.0"))

    def test_failed_fallback_and_timeout_do_not_record_success(self):
        for failure in (mock.Mock(returncode=2), subprocess.TimeoutExpired("pip", 600)):
            self.run.side_effect = [mock.Mock(returncode=1), failure]
            self.assertNotEqual(updater.main([]), 0)
            self.assertFalse(self.state.exists())
            self.assertFalse(self.stamp.exists())
            self.weights.assert_not_called()
            self.assertNotIn("-i", self.run.call_args.args[0])
            self.assertGreaterEqual(self.run.call_args.kwargs["timeout"], 300)

    def test_hash_change_even_when_git_skipped(self):
        self.run.side_effect = [mock.Mock(returncode=1), mock.Mock(returncode=0)]
        self.assertEqual(updater.main([]), 0)
        self.assertTrue(self.stamp.exists())
        self.assertEqual(self.state.read_text(), hashlib.sha256(self.req.read_bytes()).hexdigest())
        self.git.return_value = None
        self.run.reset_mock(side_effect=True)
        self.assertEqual(updater.main([]), 0)
        self.run.assert_not_called()
        self.req.write_text("torch>=2.5.0\n")
        self.assertEqual(updater.main([]), 0)
        self.run.assert_called_once()

    def test_repair_and_missing_or_old_package(self):
        self.assertEqual(updater.main(["--sync-deps"]), 0)
        self.weights.assert_not_called()
        self.git.assert_not_called()
        for version in (updater.metadata.PackageNotFoundError("torch"), "2.4.0"):
            self.version.side_effect = [version, "2.6.0"]
            self.run.reset_mock()
            self.assertEqual(updater.main([]), 0)
            self.run.assert_called_once()

    def test_after_pull_checks_dependencies_before_weights(self):
        self.run.return_value.returncode = 1
        self.assertNotEqual(updater.main(["--after-pull", "--weights-only"]), 0)
        self.weights.assert_not_called()
        self.assertFalse(self.stamp.exists())
