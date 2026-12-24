"""Opening deal, scheduler and API contracts without a server or model."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import riichienv

from backend.ai.satori_identity import MODEL_TAG
from backend.api import server
from backend.engine.session import GameSession, SatoriModel
from backend.puzzle import puzzle_gen
from backend.puzzle.puzzle_gen import PuzzleBank


class OpeningTableTests(unittest.TestCase):
    def test_dealer_and_non_dealer_get_a_rules_only_table(self):
        with (patch.object(SatoriModel, "get", side_effect=AssertionError) as load,
              patch("backend.engine.session.PlayerState", side_effect=AssertionError)):
            for seat in (0, 1):
                game = GameSession(seed=3104, human_seat=seat, init_state={"oya": 0})
                first = game.get_ui_state()
                self.assertEqual(game.get_ui_state(), first)
                self.assertEqual(first["model_tag"], MODEL_TAG)
                self.assertEqual(first["waiting_for_bots"], seat != 0)
                self.assertEqual(len(first["human_hand"]), 14 if seat == 0 else 13)
                self.assertEqual(bool(first["legal_actions"]), seat == 0)
                self.assertIsNone(first["table_danger"])
                self.assertEqual(game._synced_step, [-1] * 4)
                game.close()
            load.assert_not_called()

    def test_live_seats_consume_initial_observation_once_with_injected_model(self):
        with (patch.object(SatoriModel, "get", side_effect=AssertionError),
              patch("backend.engine.session.PlayerState", side_effect=lambda *a, **kw: Mock()) as player):
            game = GameSession(seed=3104, human_seat=0, init_state={"oya": 0})
            game.model = fake = SimpleNamespace(tag=MODEL_TAG)
            self.assertIs(game.model, fake)
            game.get_ui_state()
            player.assert_not_called()
            game._sync_player(0, game.obs_map[0])
            game._sync_player(0, game.obs_map[0])
            self.assertEqual(player.call_count, 4)
            self.assertTrue(all(call.args[1] is fake for call in player.call_args_list))
            game.states[0].update_events.assert_called_once()
            self.assertTrue(game.states[0].update_events.call_args.args[0])
            game.close()

    def test_opening_joint_ids_keep_drawn_and_red_bits(self):
        game = GameSession.__new__(GameSession)
        game._states, game.human_seat = None, 0
        game.obs_map = {0: SimpleNamespace(drawn_tile=16)}
        game.env = Mock()
        cuts = [SimpleNamespace(action_type=riichienv.ActionType.DISCARD, tile=t)
                for t in (16, 17, 18)]
        game.env.clone.return_value.step.return_value = {0: Mock(legal_actions=lambda: cuts)}
        self.assertEqual(game._action_ids(cuts[0]), [83])
        self.assertEqual(game._action_ids(cuts[1]), [80])
        self.assertEqual(game._action_ids(SimpleNamespace(action_type=riichienv.ActionType.RIICHI)),
                         [84, 87])
        game.env.step.assert_not_called()

    def test_state_and_deal_leave_warmup_alone_but_bot_and_action_pause(self):
        with (patch.object(server, "_session", None),
              patch.object(server, "pause_prefetch") as pause,
              patch.object(SatoriModel, "get", side_effect=AssertionError)):
            first = server.api_state()
            second = server.api_new_game(server.NewGameReq())
            self.assertNotEqual(first["session_id"], second["session_id"])
            pause.assert_not_called()
            with patch.object(server, "_update_session"):
                server.api_step_bot()
                server.api_action(server.ActionReq(action_idx=0))
            self.assertEqual(pause.call_count, 2)


class FirstPuzzleTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(SatoriModel, "get", return_value=SimpleNamespace(
            hw_profile={"batch_rounds": 1})))
        self.bank = PuzzleBank()
        self.bank.start_worker = Mock()

    def test_matching_hint_and_disabled_heartbeat_do_not_interrupt_warmup(self):
        bank = self.bank
        def generate(stage, count, cancelled, level, **kwargs):
            with patch.object(server, "get_puzzle_bank", return_value=bank):
                server.api_puzzle_prefetch(True, stage="all", num_choices=4,
                                           level="gold", first_only=True)
                server.api_puzzle_prefetch(False, client_id="page")
            self.assertFalse(cancelled())
            return {"puzzle_id": "first"}, {}

        with patch.object(bank, "_build_one_puzzle", side_effect=generate) as build:
            bank.warmup()
            self.assertIsNone(bank._first_target)
            self.assertEqual(len(bank._ready[bank.DEFAULT_KEY]), 1)
            self.assertEqual(bank.get_puzzle()["puzzle_id"], "first")
            build.assert_called_once()

    def run_one_worker_job(self):
        bank = self.bank
        finish = bank._finish_generation
        def stop(key, puzzle):
            finish(key, puzzle)
            raise StopIteration
        bank._prefetch_after = 0
        with patch.object(bank, "_finish_generation", side_effect=stop), self.assertRaises(StopIteration):
            bank._worker_loop()

    def test_changed_preference_retargets_once_and_survives_gpu_preemption(self):
        bank = self.bank
        key = ("call", 2, "jade")
        def generate(stage, count, cancelled, level, **kwargs):
            if stage == "all":
                bank.request_first(*key)
                self.assertTrue(cancelled())
                return None
            self.assertEqual((stage, count, level), key)
            self.assertFalse(cancelled())
            if build.call_count == 2:
                with bank.pause_background():
                    self.assertTrue(cancelled())
                return None
            return {"puzzle_id": "preferred"}, {}

        with patch.object(bank, "_build_one_puzzle", side_effect=generate) as build:
            bank.warmup()
            self.assertEqual(bank._first_target, key)
            bank.set_prefetch(False, "page")
            self.run_one_worker_job()
            self.assertEqual(bank._first_target, key)
            self.run_one_worker_job()
            self.assertIsNone(bank._first_target)
            self.assertIsNone(bank._prefetch_target)
            self.assertEqual(bank.get_puzzle(*key)["puzzle_id"], "preferred")
            self.assertEqual(build.call_count, 3)

    def test_foreground_started_during_bank_construction_has_priority(self):
        with patch.object(puzzle_gen, "_bank", None):
            with puzzle_gen.pause_prefetch():
                self.assertIsNone(puzzle_gen._bank)
                bank = puzzle_gen.get_puzzle_bank()
                self.assertEqual(bank._pause_bg, 1)
                with patch.object(bank, "_build_one_puzzle") as build:
                    bank.warmup()
                    build.assert_not_called()
            self.assertEqual(bank._pause_bg, 0)
            self.assertFalse(puzzle_gen._startup_pauses)
