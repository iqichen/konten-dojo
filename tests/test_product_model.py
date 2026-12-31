"""Exercise the shipped model across the public menu, live game and saved review."""
import json
from importlib.util import find_spec
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import ANY, patch

from backend.replay import paipu_store as store
from backend.api import server
from backend.engine.board_utils import find_legal_idx
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.ai.satori_engine import MODEL_TAG, SatoriModel, PlayerState
from backend.ai.satori_actions import play_action
from tests.lesson_fixtures import LESSONS, example


class StartupContract(unittest.IsolatedAsyncioTestCase):
    async def test_launcher_reaches_uvicorn_before_loading_weights(self):
        from backend import __main__ as launcher
        for device, skip, expected in (("cpu", "0", False), ("dll", "0", False),
                                       ("auto", "0", True), ("cuda", "0", True),
                                       ("cuda", "1", False)):
            with (self.subTest(device=device, skip=skip),
                  patch.dict(os.environ, SATORI_DEVICE=device, DOJO_SKIP_WARMUP=skip),
                  patch.object(SatoriModel, "get") as get, patch("uvicorn.Server") as server_cls,
                  patch("uvicorn.Config") as config, patch.object(launcher, "PORT", 0),
                  patch.object(launcher.threading, "Thread") as thread,
                  patch.object(launcher.sys, "argv", ["dojo"]),
                  patch.object(launcher.logging, "getLogger"), patch("builtins.print")):
                launcher.main()
                get.assert_not_called()
                config.assert_called_once_with(server.app, host="127.0.0.1", port=0)
                server_cls.return_value.run.assert_called_once_with(sockets=[ANY])
                if expected and sys.platform != "darwin" and find_spec("torch") is not None:
                    thread.assert_called_once_with(target=launcher._preimport_torch,
                                                   name="torch-import", daemon=True)
                    thread.return_value.start.assert_called_once()
                else:
                    thread.assert_not_called()

    async def test_lifespan_is_nonblocking_and_optional(self):
        with patch.object(server, "get_puzzle_bank") as bank, patch.object(server.threading, "Thread") as thread:
            with patch.dict(os.environ, DOJO_SKIP_WARMUP="1"):
                async with server.lifespan(server.app):
                    thread.assert_not_called()
            with patch.dict(os.environ, DOJO_SKIP_WARMUP="0"):
                async with server.lifespan(server.app):
                    thread.return_value.start.assert_called_once()
                    self.assertTrue(thread.call_args.kwargs["daemon"])
                    bank.assert_not_called()
                    thread.call_args.kwargs["target"]()
                    bank.return_value.warmup.assert_called_once()

    async def test_prefetch_api_forwards_filters(self):
        with patch.object(server, "get_puzzle_bank") as bank:
            server.api_puzzle_prefetch(True, "page", "call", 0, "jade")
            bank.return_value.set_prefetch.assert_called_once_with(
                True, "page", stage="call", num_choices=0, level="jade")


class ScoreContract(unittest.TestCase):
    def test_policy_fraction_and_display_percentage_are_independent(self):
        from backend.ai.satori_scoring import PT_TO_DELTA_Q
        from backend.puzzle.lesson_quality import level_fit_score, raw_percent
        rows = [dict(relative_pt=-gap, q=-gap * PT_TO_DELTA_Q, policy_prob=p, prob=100*p)
                for gap, p in zip((0, .006, .020, .048), (.48, .25, .17, .10))]
        self.assertEqual(raw_percent(rows[0]), 48)
        displayed = PuzzleBank.calc_rel_probs(rows)
        self.assertLessEqual(displayed[0], 40)
        self.assertIsNotNone(level_fit_score("throne", "all", rows, None))
        rows[0].update(prob=49, policy_prob=.49)
        self.assertEqual(PuzzleBank.calc_rel_probs(rows), displayed)
        self.assertIsNone(level_fit_score("throne", "all", rows, None))

    def test_never_load_unverified_weights(self):
        with tempfile.TemporaryDirectory() as root, patch("backend.ai.bundle._loader") as loader:
            path = Path(root)
            with self.assertRaises(ValueError):
                SatoriModel(path)
            (path / "SHA256SUMS").write_bytes(b"wrong version")
            with self.assertRaises(ValueError):
                SatoriModel(path)
            loader.assert_not_called()


@unittest.skipUnless(os.getenv("DOJO_MODEL_TEST"), "requires local bundle")
class SatoriIntegration(unittest.TestCase):
    def test_same_winner_across_examples_single_batch_and_review(self):
        model = SatoriModel.get()
        self.assertIs(PuzzleBank().model, model)
        for name in LESSONS:
            events, seat, _ = example(name)
            with self.subTest(name=name), PlayerState(seat, model) as state:
                state.update_events(events, need_outcome=False)
                items = [(state, seat, "konten_max")]
                actor, = model.evaluate_batch_indices(items)
                full, = model.evaluate_batch(items)
                history = model.evaluate_history(events, seat)
                review = model.review_hanchan(events, seats=(seat,))[seat][-1]
                self.assertEqual(actor["action_id"], full["best_action_id"])
                self.assertEqual(history["best_action_id"], full["best_action_id"])
                self.assertEqual(review["metadata"]["event"], len(events)-1)
                probs = {r["action_id"]: r["policy_prob"] for r in full["actions"]}
                self.assertLessEqual(max(probs.values())-probs[review["best_action_id"]], .04)
                self.assertEqual(len(full["defense"]), 37)
                self.assertIsNone(actor.get("attack"))
                self.assertTrue(full["chosen"]["attack"])

    def test_half_game_then_four_seat_review_and_refresh(self):
        # Use real session transitions but never open the user's replay library.
        session = server.GameSession(seed=430401,human_seat=0,difficulties=["konten_max"]*3)
        self.assertIs(session.model,server.get_puzzle_bank().model)
        pending = {}
        for _ in range(5000):
            if session.env.done():
                break
            if session.pending_round_summary:
                session.continue_next_round()
            elif session._needs_bot_step():
                session.step_one_bot()
            else:
                obs = session.obs_map[0]
                legal = obs.legal_actions()
                choice = None
                if len(legal) > 1 and 0 not in pending:
                    choice = session.model.evaluate_state(session.states[0], 0)["chosen"]
                action = play_action(obs, choice, pending, 0)
                session.apply_human_action(find_legal_idx(obs, action))
        self.assertTrue(session.env.done())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = {key:root/path.name for key,path in store.SUBDIRS.items()}
            with (patch.multiple(store,REPLAYS_DIR=root,INDEX_PATH=root/"index.json",SUBDIRS=sub),
                  patch.object(server,"_session",session),patch.object(server,"_paipu_cache",{})):
                report = server.api_review_current_play()
                self.assertEqual(report["model_tag"],MODEL_TAG)
                self.assertEqual(sorted(s["rank"] for s in report["seats"]),[1,2,3,4])
                self.assertTrue(all(s["decisions"]>0 for s in report["seats"]))
                key = report["archived_id"]
                entry,raw = store.load_entry_bytes(key)
                entry["model_tag"] = "satori-3.0"
                store._save_index_unlocked([entry])
                self.assertNotIn("overall_play",server.api_paipu_list()["entries"][0])
                refreshed = server.api_review_saved(key)["entry"]
                self.assertEqual(refreshed["model_tag"],MODEL_TAG)
                self.assertEqual(refreshed["seats"],entry["seats"])
                self.assertEqual(store.load_entry_bytes(key)[1],raw)
