"""Synthetic Satori inputs and 何切 scores. No checkpoint, server or replay file."""

import json
import unittest
from unittest.mock import patch

import numpy as np
import riichienv
import torch

from backend.analysis.intent_analyzer import count_visible_tiles
from backend.replay.majsoul_bridge import _synthesize_wall_from_events
from backend.ai.satori_engine import SatoriModel, V4PlayerState, riichienv_action_to_satori_idx
from backend.puzzle.puzzle_gen import PuzzleBank


def _events(seat, *, hidden="7m", dealer_draw="W", own_draw="7s", masked=False):
    dealer = (seat - 1) % 4
    hands = [["?"] * 13 for _ in range(4)]
    hands[seat] = "1m 2m 3m 1p 2p 3p 1s 2s 3s 4s 5s 5m 5mr".split()
    if not masked:
        hands[dealer] = f"E {hidden} 9m 1s 2s 3s 6s 9s 2p 3p 4p 6p 8p".split()
        hands[(seat + 1) % 4] = "2m 3m 4m 5p 5p 1s 2s 3s 4s 6s 8s 9s N".split()
        hands[(seat + 2) % 4] = "6m 7m 8m 4p 6p 9p 9p 1s 4s 6s N F C".split()
    return [
        dict(type="start_kyoku", bakaze="E", kyoku=dealer + 1, honba=0, kyotaku=0,
             oya=dealer, dora_marker="C", scores=[25000] * 4, tehais=hands),
        dict(type="tsumo", actor=dealer, pai="?" if masked else dealer_draw),
        dict(type="dahai", actor=dealer, pai="E", tsumogiri=False),
        dict(type="tsumo", actor=seat, pai=own_draw),
    ]


def _encode(seat, events):
    state = V4PlayerState(seat, quick_eval=False)
    state.update(json.dumps(dict(type="start_game", id=seat)))
    state.update_events([json.dumps(e) for e in events], encode_last=True)
    return state


def _capture(seat, **changes):
    state = _encode(seat, _events(seat, **changes))
    before = state.cached_obs.copy(), state.cached_mask.copy()
    state.update_events([json.dumps(dict(type="reach", actor=seat))], encode_last=True)
    return before, (state.cached_obs, state.cached_mask)


class _FixedScores(SatoriModel):
    """Replace only network inference. Keep the real encoder, scoring and action mapping."""

    def __init__(self):
        self.hw_profile = {"batch_rounds": 1}
        self.masks = []

    def _explain_state(self, state):
        mask = state.cached_mask
        self.masks.append(np.flatnonzero(mask).tolist())
        scores = {37: 0.6, 18: 0.4} if mask[37] else {18: 0.9, 21: 0.5, 24: 0.05}
        q = [scores.get(i, -20.0) if legal else -torch.inf for i, legal in enumerate(mask)]
        attr = torch.zeros(46, 5)
        outcomes = torch.zeros(46, 4)
        outcomes[:37, 1] = .125
        outcomes[37, 1] = .0625
        return torch.tensor(q), mask, (attr, outcomes)


class ModelContractTests(unittest.TestCase):
    def test_hidden_tiles_do_not_change_observations_or_legal_actions(self):
        for seat in range(4):
            with self.subTest(seat=seat):
                before, after = _capture(seat, masked=True)
                self.assertEqual(before[0].shape, (1012, 34))
                self.assertEqual(before[1].shape, (46,))
                # Ordinary and red fives are separate actions (4 and 34).
                self.assertEqual(np.flatnonzero(before[1]).tolist(),
                                 [0, 1, 2, 4, 9, 10, 11, 18, 19, 20, 21, 22, 24, 34, 37])
                self.assertEqual(np.flatnonzero(after[1]).tolist(), [18, 21, 24])
                for changes in ({}, {"hidden": "F"}, {"dealer_draw": "P"}):
                    with self.subTest(**changes):
                        for actual, expected in zip(_capture(seat, **changes), (before, after)):
                            np.testing.assert_array_equal(actual[0], expected[0])
                            np.testing.assert_array_equal(actual[1], expected[1])

    def test_own_draw_changes_observation_and_riichi_discards(self):
        before, _ = _capture(2)
        changed, after = _capture(2, own_draw="9s")
        self.assertFalse(np.array_equal(before[0], changed[0]))
        self.assertEqual(np.flatnonzero(after[1]).tolist(), [26])

    def _expand(self, own_draw):
        seat = 2
        events = _events(seat, own_draw=own_draw)
        dealer = events[0]["oya"]
        env = riichienv.RiichiEnv(game_mode="4p-red-half", seed=0)
        obs = env.reset(oya=dealer, wall=_synthesize_wall_from_events({"events": events}))
        east = next(a for a in obs[dealer].legal_actions() if riichienv_action_to_satori_idx(a) == 27)
        env.step({dealer: east})
        model = _FixedScores()
        with patch.object(SatoriModel, "get", return_value=model):
            bank = PuzzleBank()
        top = model.evaluate_state(_encode(seat, events), seat)["candidates"][:2]
        expanded = bank._expand_riichi_candidates(top, env, events, seat)
        board = {"human_hand": events[0]["tehais"][seat] + [own_draw],
                 "discards": [[], [], [], [events[2]]], "dora_markers": ["C"]}
        return bank._build_options(expanded, board, 0.6, {}, count_visible_tiles(board)), model.masks

    def test_riichi_combines_scores_then_normalizes_display_weights(self):
        options, masks = self._expand("7s")
        self.assertEqual(masks[1:], [[18, 21, 24]])
        # Q(reach) = .6. Subtract each loss from the best second-step Q (.9).
        self.assertEqual([o["action_idx"] for o in options], [118, 18, 121, 124])
        np.testing.assert_allclose([o["q"] for o in options], [.6, .4, .2, -.25], atol=1e-7)
        for o in options:
            self.assertEqual(o["attribution_available"], o["action_idx"] == 18)
            self.assertEqual(o["p_deal_in_now"], .125)
            if o["attribution_available"]:
                self.assertEqual(len(o["components"]), 5)
            else:
                self.assertNotIn("components", o)
        # raw_prob multiplies the two branches. rel_prob uses all displayed scores.
        self.assertEqual([o["raw_prob"] for o in options], [28.1, 44.1, 17.5, 10.3])
        self.assertEqual([o["rel_prob"] for o in options], [35.9, 28.4, 22.4, 13.2])
        self.assertEqual([o["ukeire"] for o in options], [4, 4, 4, 7])

    def test_single_riichi_discard_inherits_declaration_without_second_inference(self):
        options, masks = self._expand("9s")
        self.assertEqual(len(masks), 1)
        self.assertEqual(options[0]["p_deal_in_now"], .0625)
        self.assertFalse(options[0]["attribution_available"])
        self.assertNotIn("components", options[0])
        self.assertEqual([(o["action_idx"], o["raw_prob"]) for o in options], [(126, 55.9), (18, 44.1)])
        np.testing.assert_allclose([o["q"] for o in options], [.6, .4], atol=1e-7)

    def test_adding_an_option_changes_display_weights_at_fixed_q(self):
        options = [{"q": 0.85}, {"q": 0.0}, {"q": -0.85}]
        self.assertEqual(PuzzleBank.calc_rel_probs(options[:2]), [73.1, 26.9])
        self.assertEqual(PuzzleBank.calc_rel_probs(options), [66.5, 24.5, 9.0])
