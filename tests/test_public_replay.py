"""Synthetic four-player histories. No replay bank, model or service required."""

import random
import unittest
from copy import deepcopy

from riichienv import ActionType, RiichiEnv
from riichienv.convert import tid_to_mjai

from backend.analysis.public_replay import replay_public_world
from backend.ai.satori_actions import resolve_actual
from tests.lesson_fixtures import native_cut


def _deal(oya=0, fixed=()):
    wall = list(range(136))
    for slot, tile in fixed:
        i = wall.index(tile)
        wall[i], wall[slot] = wall[slot], wall[i]
    env = RiichiEnv(game_mode="4p-red-half", seed=1)
    env.reset(oya=oya, wall=wall, round_wind=1, honba=3, kyotaku=2,
              scores=[44000, 30000, 13000, 11000])
    return env.mjai_log[1:]


def _draw(actor, pai):
    return dict(type="tsumo", actor=actor, pai=pai)


def _cut(actor, pai, drawn=True):
    return dict(type="dahai", actor=actor, pai=pai, tsumogiri=drawn)


def _replay(events, seed=1):
    return replay_public_world(events, events[-1]["actor"], random.Random(seed))


def _discard_draw(env):
    p = env.current_player
    action = next(a for a in env.get_observations()[p].legal_actions()
                  if a.action_type == ActionType.DISCARD and a.tile == env.drawn_tile)
    return env.step({p: action})


class PublicReplayTests(unittest.TestCase):
    def test_fresh_world_and_deterministic_dead_wall(self):
        events = _deal(oya=2)
        events[0]["tehais"][2].reverse()
        before = deepcopy(events)
        a, b, c = _replay(events), _replay(events), _replay(events, 2)
        self.assertEqual(events, before)
        self.assertEqual((a.oya, a.round_wind, a.honba, a.riichi_sticks), (2, 1, 3, 2))
        self.assertEqual((a.hands, a.wall), (b.hands, b.wall))
        self.assertEqual((a.hands, a.dora_indicators), (c.hands, c.dora_indicators))
        self.assertNotEqual(a.wall[:14], c.wall[:14])
        self.assertNotEqual(a.wall[14:], c.wall[14:])
        self.assertEqual(sorted(a.wall + sum(a.hands, [])), list(range(136)))
        self.assertEqual(a.drawn_tile, 52)  # red 5p
        _discard_draw(a)
        self.assertEqual(b.active_players, [2])
        self.assertEqual(len(b.wall), 83)
        self.assertEqual(a.mjai_log[3], _cut(2, "5pr"))

    def test_same_name_tedashi_and_tsumogiri(self):
        for drawn in (False, True):
            events = _deal(fixed=[(52, 0)]) + [_cut(0, "1m", drawn), _draw(1, "5p")]
            env = _replay(events)
            self.assertIs(env.mjai_log[-2]["tsumogiri"], drawn)
            rows = [native_cut("1m"), native_cut("1m", drawn=True)]
            self.assertEqual(resolve_actual(env.mjai_log[-2], rows)["action_id"], 2 if drawn else 0)
            self.assertEqual(len(env.wall) - 14, 68)

    def test_first_turn_riichi_and_passing_ron(self):
        # Dealer waits on 2s. Two opponents discard it on consecutive turns.
        slots = [0, 1, 2, 3, 16, 17, 18, 19, 32, 33, 34, 35, 48, 52]
        ids = [0, 4, 8, 12, 16, 20, 24, 28, 32, 72, 73, 74, 76, 105]
        events = _deal(fixed=zip(slots, ids))
        events += [dict(type="reach", actor=0), _cut(0, "9s"),
                   dict(type="reach_accepted", actor=0), _draw(1, "2s")]
        env = _replay(events)
        self.assertEqual(env.scores(), [43000, 30000, 13000, 11000])
        self.assertEqual(env.riichi_sticks, 3)
        self.assertEqual(env.riichi_declared, [True, False, False, False])
        self.assertIn(ActionType.RON, [a.action_type for a in _discard_draw(env)[0].legal_actions()])

        events += [_cut(1, "2s"), _draw(2, "2s")]
        env = _replay(events)
        self.assertTrue(env.missed_agari_doujun[0])
        self.assertNotIn(0, _discard_draw(env))
        with self.assertRaises(ValueError):
            _replay([e for e in events if e["type"] != "reach_accepted"])

    def test_chi_with_red_five_and_exact_target(self):
        events = _deal(fixed=[(52, 12), (4, 16), (5, 20)]) + [
            _cut(0, "4m"), dict(type="chi", actor=1, target=0, pai="4m", consumed=["6m", "5mr"]),
            _cut(1, "1p", False), _draw(2, "5p")]
        env = _replay(events)
        self.assertEqual(len(env.hands[1]), 10)
        self.assertEqual(len(env.melds[1]), 1)
        self.assertIn(16, env.melds[1][0].tiles)
        events[3]["target"] = 3
        with self.assertRaises(ValueError):
            _replay(events)

    def test_consecutive_ankan_and_rinshan(self):
        events = _deal() + [
            dict(type="ankan", actor=0, consumed=["1m"] * 4),
            dict(type="dora", dora_marker="5sr"), _draw(0, "C"),
            dict(type="ankan", actor=0, consumed=["5m"] * 3 + ["5mr"]),
            dict(type="dora", dora_marker="P"), _draw(0, "E")]
        env = _replay(events)
        self.assertEqual(env.rinshan_draw_count, 2)
        self.assertEqual(list(map(tid_to_mjai, env.dora_indicators)), ["F", "5sr", "P"])
        self.assertEqual(len(env.wall) - 14, 67)
        self.assertTrue(env.is_rinshan_flag)
        _discard_draw(env)
        self.assertEqual(env.mjai_log[9], _cut(0, "E"))

    def test_daiminkan_and_kakan_delayed_indicators(self):
        for kind in ("daiminkan", "pon"):
            events = _deal(fixed=[(52, 4)]) + [
                _cut(0, "2m"), dict(type=kind, actor=1, target=0, pai="2m",
                                    consumed=["2m"] * (2 if kind == "pon" else 3))]
            if kind == "pon":
                events += [_cut(1, "6m", False), _draw(2, "5p"), _cut(2, "5p"),
                           _draw(3, "5p"), _cut(3, "5p"), _draw(0, "5p"), _cut(0, "5p"),
                           _draw(1, "6p"), dict(type="kakan", actor=1, pai="2m", consumed=["2m"] * 3)]
            events += [_draw(1, "C")]
            env = _replay(events)
            self.assertEqual(env.pending_kan_dora_count, 1)
            events += [dict(type="dora", dora_marker="5sr"), _cut(1, "C"), _draw(2, "E")]
            env = _replay(events)
            self.assertEqual(env.pending_kan_dora_count, 0)
            self.assertEqual(env.dora_indicators[1], 88)

    def test_reject_invalid_prefixes(self):
        start, draw = _deal()
        for events in ([], [start], [start, _draw(1, "5pr")], [start, _draw(0, "?")],
                       [start, _draw(0, "5mr")], [start, _draw(0, "5m")],
                       [start, draw, _cut(0, "5pr", False), _draw(1, "5p")],
                       [start, draw, _cut(0, "5pr"), _draw(2, "5p")],
                       [start, draw, _cut(0, "1m"), _draw(1, "5p")],
                       [start, draw, dict(type="reach", actor=0), _cut(0, "5pr"), _draw(1, "5p")]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                replay_public_world(events, events[-1].get("actor", 0) if events else 0, random.Random(0))
        with self.assertRaises(ValueError):
            replay_public_world([start, draw], 3, random.Random(0))


if __name__ == "__main__":
    unittest.main()
