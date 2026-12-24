"""Pass 2 parity tests. No model, native DLL, GPU or environment simulation."""
from copy import deepcopy
from contextlib import nullcontext
import json
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np

from backend.ai import rollout_bridge as bridge
from backend.ai.satori_actions import copy_payload, decode_actions, decode_screen_actions
from backend.ai.satori_engine import SatoriModel, _last_outcome_arrays
from backend.ai.satori_scoring import normalize_decision, normalize_puzzle_decision
from backend.ai.satori_state import visible_event
from backend.analysis.rollout_driver import advance_tables
from backend.puzzle.puzzle_gen import PuzzleBank
from tests.test_satori3_adapter import _analysis, _sample


class OwnershipTests(unittest.TestCase):
    def test_actor_borrows_until_snapshot_only(self):
        menu = [dict(action_id=11, prob=.9, mjai=dict(type="pon", actor=1, target=2,
                                                     pai="1m", consumed=["1m", "1m"]))]
        expected = decode_actions({"actions": menu})
        with patch("backend.ai.satori_actions.deepcopy", side_effect=AssertionError):
            screened = decode_screen_actions(menu)
            saved = copy_payload(screened)
        self.assertEqual(saved, expected)
        self.assertNotIn("idx", menu[0])
        menu[0]["mjai"]["consumed"].clear()
        self.assertEqual(saved, expected)
        saved[0]["native_mjai"]["pai"] = "2m"
        self.assertEqual(menu[0]["mjai"]["pai"], "1m")

    def test_native_decision_equal_and_isolated_between_rows_and_calls(self):
        raw = _analysis()
        for row in raw["actions"]:
            row.update(defense=raw["defense"][34], attack={"total_win_prob": .25},
                       model_axes={"win": {"score": 42}}, ledger_vs_best={"attack": .2})
        raw.update(policy={"top_k": [{"prob": .8}]}, opponent_threats=[{"top5": [{"pai": "E"}]}],
                   ledger_vs_best={87: raw["actions"][0]["ledger_vs_best"]})
        before = deepcopy(raw)
        expected = normalize_decision(raw)
        with patch("backend.ai.satori_actions.deepcopy", side_effect=AssertionError):
            result = normalize_puzzle_decision(raw)
        self.assertEqual(json.dumps(result), json.dumps(expected))
        best, other = result["candidates"]
        self.assertIs(best, result["chosen"])
        best["defense"]["opponents"][0]["seat"] = 99
        best["attack"]["total_win_prob"] = 1.
        best["native_mjai"]["pai"] = "E"
        best["ledger_vs_best"].clear()
        result["metadata"].clear()
        result["policy"]["top_k"].clear()
        result["opponent_threats"][0]["top5"].clear()
        self.assertEqual(other["opponents"][0]["seat"], 1)
        self.assertEqual(result["defense"][34]["opponents"][0]["seat"], 1)
        self.assertEqual(result["ledger_vs_best"][87]["attack"], .2)
        self.assertEqual(raw, before)
        self.assertEqual(normalize_puzzle_decision(raw), expected)

    def test_same_validation_for_invalid_outcome(self):
        raw = _analysis()
        raw["actions"][0]["prob"] = 2.
        for normalize in (normalize_decision, normalize_puzzle_decision):
            self.assertIsNone(normalize(None))
            with self.assertRaisesRegex(ValueError, "Invalid actor probability"):
                normalize(raw)

    def test_owned_native_table_is_transferred_but_action_rows_are_independent(self):
        raw = _analysis()
        for row in raw["actions"]:
            row["defense"] = raw["defense"][34]
        raw["policy"] = {"mjai": raw["actions"][0]["mjai"]}
        reference = normalize_decision(raw)
        result = normalize_puzzle_decision(raw, owned=True)
        self.assertEqual(result, reference)
        self.assertIs(result["defense"], raw["defense"])
        result["actions"][0]["opponents"][0]["seat"] = 42
        result["actions"][0]["native_mjai"]["pai"] = "E"
        self.assertEqual(result["policy"]["mjai"]["pai"], "5mr")
        self.assertEqual(result["defense"][34], reference["defense"][34])
        self.assertEqual(result["actions"][1], reference["actions"][1])

    def test_published_and_returned_actions_cannot_mutate_saved_job(self):
        with patch.object(SatoriModel, "get", return_value=NS(hw_profile={"batch_rounds": 1})):
            bank = PuzzleBank()
        events = _sample()
        action = dict(action_id=11, action_idx=41, native_mjai={"consumed": ["1m", "1m"]},
                      consumed=["1m", "1m"], pai="1m", mjai_type="pon")
        bank._store_job_meta("one", dict(kyoku_events=events, pov_seat=0, all_legal=[action]))
        expected = deepcopy(bank.public_inputs("one"))
        action["native_mjai"]["consumed"].clear()
        events[0]["scores"].clear()
        history, _, actions = bank.public_inputs("one")
        self.assertEqual((history, 0, actions), expected)
        history[0]["scores"].clear()
        actions[0]["consumed"].clear()
        actions[0]["native_mjai"].clear()
        self.assertEqual(bank.public_inputs("one"), expected)


class TransferTests(unittest.TestCase):
    def check_transfer(self, mixed):
        transfers = []

        class Tensor(np.ndarray):
            def cpu(self):
                transfers.append(self.dtype)
                return self

            def numpy(self):
                return np.asarray(self)

        torch = NS(stack=lambda rows: np.stack(rows).view(Tensor),
                   cat=lambda parts: np.concatenate(parts).view(Tensor))
        batch = [(3, [0, 1, 2]), (7, [0]), (9, [0, 1])]
        fields = dict(logits=(5,), probabilities=(5,), ending_probs=(5, 2),
                      danger_probs=(2, 3, 4), value_probs=(8,), temperature=())
        outputs = {}
        for i, (key, tail) in enumerate(fields.items()):
            shape = (3, 3, *tail)
            dtype = np.float64 if mixed and i in (1, 5) else np.float32
            outputs[key] = (np.arange(np.prod(shape), dtype=dtype) + 100*i).reshape(shape)
            outputs[key][1, 1:] = np.nan
        outputs["logits"][0, 2, 0] = -0.
        actual = _last_outcome_arrays(torch, outputs, batch)
        self.assertEqual(list(actual), list(outputs))
        self.assertEqual(len(transfers), 2 if mixed else 1)
        for key, v in outputs.items():
            reference = np.stack([v[i, len(rows)-1] for i, (_, rows) in enumerate(batch)])
            self.assertEqual(actual[key].shape, reference.shape)
            self.assertEqual(actual[key].dtype, reference.dtype)
            self.assertEqual(actual[key].tobytes(), reference.tobytes())
        self.assertFalse(np.shares_memory(actual["logits"], actual["probabilities"]))

    def test_six_heads_one_transfer(self):
        self.check_transfer(False)

    def test_mixed_dtypes_never_promoted(self):
        self.check_transfer(True)


class ProjectionTests(unittest.TestCase):
    class Projector:
        shape = (1, 1, 684)
        _ptr = 1

        def __init__(self):
            self._lib = NS(_lib=NS(mikiri_projector_step=self.step))
            self.events = []
            self.pointers = []
            self.closed = False

        def step(self, ptr, payload, probe, cells, mask):
            self.events.append(json.loads(payload))
            self.pointers.append((cells, mask))
            cells[0] = len(self.events)
            mask[0] = 1
            return b'{"held":[],"actions":[[680,{"type":"none"}]]}'

        def apply(self, event):
            self.events.append(event)
            return NS(cells=np.array([[len(self.events)]]), mask=np.ones(684, dtype=np.uint8),
                      held=("E",), actions=[(680, {})])

        def close(self):
            self.closed = True

    def test_borrowed_pointer_slots_are_local_to_each_projector(self):
        a, b = self.Projector(), self.Projector()
        event = _sample()[1]
        for proj, seat, slot in ((a, 0, 0), (a, 0, 0), (a, 0, 1), (b, 1, 0)):
            bridge.project(proj, event, seat, buffer_slot=slot)
        for i in (0, 1):
            self.assertIs(a.pointers[0][i], a.pointers[1][i])
            self.assertIsNot(a.pointers[0][i], a.pointers[2][i])
            self.assertIsNot(a.pointers[0][i], b.pointers[0][i])
        self.assertEqual(a.events[0]["pai"], "5mr")
        self.assertEqual(b.events[0]["pai"], "?")

    def test_prefix_uses_bundle_visibility_and_independent_frames(self):
        events = _sample() + [dict(type="dahai", actor=0, pai="5mr", tsumogiri=True)]
        events[0]["tehais"][1] = ["E"] * 13
        engine_type = type("Satori3Engine", (), {"__module__": "_mock_verified"})
        engine = engine_type()
        package = NS(Satori3Engine=engine_type, private=Mock(side_effect=visible_event))
        with patch.dict(sys.modules, {"_mock_verified": package}):
            for seat in range(4):
                proj = self.Projector()
                engine.projector = Mock(return_value=proj)
                private = bridge.puzzle_event_filter(engine)
                hand, = bridge.project_puzzle_history(engine, events, seat, "C", private)
                self.assertTrue(proj.closed)
                self.assertEqual(proj.events, [visible_event(e, seat) for e in events])
                self.assertEqual([f.cells[0, 0] for _, f in hand], [1, 2, 3])
                self.assertEqual(hand[-1][1].held, ("E",))
                self.assertEqual(hand[0][1].actions, ())
                self.assertFalse(np.shares_memory(hand[0][1].cells, hand[1][1].cells))
        self.assertEqual(package.private.call_count, 12)

    def test_skipped_response_decode_still_advances_non_null_frames(self):
        proj = self.Projector()
        step = Mock(side_effect=[b"null", b'{"held":[],"actions":[]}'])
        proj._lib._lib.mikiri_projector_step = step
        with patch.object(bridge.json, "loads", side_effect=AssertionError):
            self.assertIsNone(bridge.project(proj, _sample()[0], 0, False))
            frame = bridge.project(proj, _sample()[1], 0, False)
        self.assertEqual(frame.actions, ())
        self.assertEqual(step.call_count, 2)

    def test_native_batch_matches_full_decision_and_uses_only_final_frames(self):
        class Buffer(np.ndarray):
            def to(self, *args, **kwargs):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return np.asarray(self)

        torch = NS(stack=lambda rows: np.stack(rows).view(Buffer),
                   cat=lambda parts: np.concatenate(parts).view(Buffer),
                   empty=lambda shape, dtype, **kw: np.zeros(shape, dtype=dtype).view(Buffer),
                   int16=np.int16, uint8=np.uint8, inference_mode=nullcontext,
                   cuda=NS(OutOfMemoryError=MemoryError))
        engine_type = type("Satori3Engine", (), {"__module__": "_mock_verified"})
        package = NS(Satori3Engine=engine_type, private=visible_event)
        engine = engine_type()
        engine.projector = lambda seat, bot: self.Projector()

        def forward(cells, masks, need_outcome):
            self.assertTrue(need_outcome)
            self.assertEqual(cells[:, :, 0, 0].tolist(), [[1, 2], [1, -1]])
            return dict(logits=cells[:, :, 0, :2], temperature=cells[:, :, 0, 0])

        def decode(rows, outputs, seat, bot, hand):
            self.assertEqual(len(rows), 1)
            self.assertEqual(outputs["temperature"].tolist(), [2 - seat])
            self.assertEqual(outputs["logits"].shape, (1, 2))
            return [_analysis()]

        engine.model = NS(forward_sequence=forward)
        engine._decode_hand = decode
        model = NS(engine=engine, is_cuda=True, bot="C", _infer_lock=nullcontext(),
                   _encode_pool=NS(map=map), _check=lambda: None)
        with (patch.dict(sys.modules, {"_mock_verified": package, "torch": torch}),
              patch("backend.ai.satori_engine._budget", return_value=nullcontext()),
              patch("backend.ai.satori_engine.normalize_decision", side_effect=AssertionError)):
            results = SatoriModel.evaluate_puzzle_batch(model, [(_sample(), 0), (_sample()[:1], 1)])
        expected = normalize_decision(_analysis())
        self.assertEqual(results, [expected, expected])
        results[0]["defense"][34]["opponents"].clear()
        self.assertEqual(results[1], expected)

    def test_single_table_log_read_and_cursor_for_all_four_seats(self):
        log = _sample()
        reads = Mock(return_value=log)
        env = type("Env", (), {"mjai_log": property(lambda self: reads())})()
        lane = Mock(size=4)
        game = dict(env=env, cursor=1, done=False, pending={}, obs_map={},
                    turn_counts=[Mock() for _ in range(4)])
        advance_tables(lane, [game])
        reads.assert_called_once()
        self.assertIs(game["tick_log"], log)
        self.assertEqual(game["cursor"], 2)
        lane.advance_menus.assert_called_once_with([log[1:]] * 4, requested=set())
