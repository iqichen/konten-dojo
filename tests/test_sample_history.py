"""Regressions for opponent draw replacement in conditional rollouts."""
from copy import deepcopy
import random
import unittest

import riichienv

from backend.analysis.intent_analyzer import (_sampling_context, _replace_private_slots,
                             _is_non_furiten_tenpai, _perturb_opponents_minimal,
                             _serialize_events_by_seat, _build_states_from_serialized)
from backend.ai.satori_engine import TILE_NAMES_37


def history():
    return [
        dict(type="start_kyoku", tehais=[[], ["1m","2m","3m"], [], []]),
        dict(type="tsumo", actor=1, pai="1m"),
        dict(type="dahai", actor=1, pai="1m", tsumogiri=True),
        dict(type="tsumo", actor=1, pai="4m"),
        dict(type="reach", actor=1),
        dict(type="dahai", actor=1, pai="3m", tsumogiri=False),
        dict(type="reach_accepted", actor=1),
        dict(type="tsumo", actor=2, pai="5sr"),
        dict(type="dahai", actor=2, pai="5sr", tsumogiri=True),
        dict(type="tsumo", actor=3, pai="F"),
    ]


class SamplingHistoryTests(unittest.TestCase):
    def test_competing_pon_replays_into_a_valid_satori_position(self):
        # Reproduces the crash in the v4 native observation encoder. Always
        # validate the copies before passing a meld to the native library.
        env = riichienv.RiichiEnv(game_mode="4p-red-half", seed=0)
        choices = env.reset(oya=0)[0].legal_actions()
        env.step({0: next(a for a in choices if a.action_type == riichienv.ActionType.DISCARD and a.tile == 90)})
        world, events = _perturb_opponents_minimal(env, env.mjai_log[1:], 1, random.Random(2))
        obs = world.get_observations()
        pon = next(a for a in obs[2].legal_actions() if a.action_type == riichienv.ActionType.PON)
        skip = next(a for a in obs[1].legal_actions() if a.action_type == riichienv.ActionType.PASS)
        self.assertLessEqual(set(pon.consume_tiles), set(world.hands[2]))
        state = _build_states_from_serialized(_serialize_events_by_seat(events))[2]
        after = world.step({1: skip, 2: pon})
        self.assertEqual(len(world.hands[2]), 11)
        state.update_events(after[2].new_events(), encode_last=True)
        self.assertEqual(sum(state._rs.tehai), 11)
        self.assertLessEqual(max(state._rs.tehai), 4)

    def test_simultaneous_chi_and_pon_keep_the_claimed_copies(self):
        # The red five is offered to seat 2 for chi and to seat 3 for pon.
        env = riichienv.RiichiEnv(game_mode="4p-red-half", seed=27)
        obs = env.reset()
        for _ in range(3):
            obs = env.step({s: o.legal_actions()[0] for s, o in obs.items() if o.legal_actions()})
        self.assertEqual(set(env.current_claims), {2, 3})
        self.assertEqual(env.mjai_log[-1]["pai"], "5mr")
        for pov in (2, 3):
            for seed in (0, 4, 9):
                sample, _ = _perturb_opponents_minimal(env, env.mjai_log[1:], pov, random.Random(seed))
                for seat, claims in sample.current_claims.items():
                    self.assertEqual(sample.hands[seat], env.hands[seat])
                    for claim in claims:
                        self.assertLessEqual(set(claim.consume_tiles), set(sample.hands[seat]))
                self.assertNotEqual(sample.wall, env.wall)

    def test_must_not_overwrite_duplicate_drawn_and_discarded(self):
        h = history()
        slots, blocked = _sampling_context(h,0,[[],[0,4,12],[],[]])[1]
        self.assertEqual(blocked, {0,2,TILE_NAMES_37.index("5s")})
        changed = deepcopy(h)
        _replace_private_slots(changed,1,slots,[4,12,24])
        self.assertEqual(changed[0]["tehais"][1], ["7m","2m","3m"])
        self.assertEqual(changed[1:],h[1:])
        _replace_private_slots(h,1,slots,[0,4,8])
        self.assertEqual(h[3]["pai"],"3m")

    def test_pending_discard_does_not_imply_a_pass(self):
        h = history()[:-1]
        _,blocked = _sampling_context(h,0,[[],[0,4,12],[],[]])[1]
        self.assertEqual(blocked, {0,2})

    def test_ambiguous_trace_keeps_original(self):
        h = history()
        h[1]["pai"] = "9m"
        self.assertNotIn(1,_sampling_context(h,0,[[],[0,4,12],[],[]]))
        h = history()+[dict(type="ankan", actor=1, consumed=["1m"]*4)]
        self.assertNotIn(1,_sampling_context(h,0,[[],[0,4,12],[],[]]))

    def test_passed_wait_rejected_even_when_missing_from_own_river(self):
        # 123456m 789p 34s EE waits on 2s or 5s.
        hand = [0,4,8,12,16,20,60,64,68,80,84,108,109]
        self.assertTrue(_is_non_furiten_tenpai(hand,{8}))
        self.assertFalse(_is_non_furiten_tenpai(hand,{8,TILE_NAMES_37.index("5s")}))

