"""A named route must fit a whole hand, without unseen information or double spending."""
from collections import Counter
from copy import deepcopy
import unittest

import riichienv

from backend.teaching.discard_explanation import explain_discard
from backend.analysis.intent_analyzer import YAKU_CN, count_visible_tiles
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka
from tests.test_dama_evidence import board_for
from tests.test_hand_diagram import lesson
from tests.test_placing_tip import south_four
from tests.test_call_lesson import position, PASS, call
from backend.api.server import ExplainCallReq, api_puzzle_explain_call


class RouteTests(unittest.TestCase):
    def route(self, board, a, b, yaku):
        result = explain_discard(board, a, b)
        exp = result["explanation"]
        self.assertEqual(exp["topic"], "做役路线")
        self.assertEqual(exp["theme"], "打点做役")
        self.assertIn(yaku, exp["tip"]["lead"])
        proof = exp["plan"]["yaku_route"]
        self.assertEqual(proof["name"], yaku)
        self.assertEqual(proof["keep"], a)
        counts = count_visible_tiles(board)
        draws = Counter(proof["needs"])
        for tile, n in draws.items():
            self.assertLessEqual(n + counts[TILE_NAMES_37.index(tile)], 4)
        self.assertNotIn(mjai_to_deaka(a), draws)
        self.assertEqual(sum(draws.values()), result["ai_shanten"] + 1)
        source = Counter(map(mjai_to_deaka, board["human_hand"]))
        source[mjai_to_deaka(a)] -= 1
        formed = Counter(t for group in proof["completion"] for t in group)
        self.assertEqual(formed - source, draws)
        self.assertEqual(sum(formed.values()), 14 - 3*len(board["melds"][0]))
        if not board["melds"][0]:
            # Independently score the constructed completion with the native rules.
            ids = [TILE_NAMES_37.index(t) * 4 + i for t, n in formed.items() for i in range(n)]
            win = TILE_NAMES_37.index(proof["needs"][-1]) * 4
            ids.remove(win)
            score = riichienv.HandEvaluator(sorted(ids)).calc(win, conditions=riichienv.Conditions(tsumo=True))
            self.assertIn(yaku, [YAKU_CN.get(t) for t in score.yaku])
        return exp

    def test_same_speed_different_finish(self):
        b = lesson("three-suits")
        exp = self.route(b, "6s", "2s", "三色同顺")
        self.assertIn("进张一样多", exp["tip"]["follow"])
        self.assertEqual(exp["diagram"]["rows"][-1]["ghost"], ["4s"])
        other = deepcopy(b)
        other.update(ron_tiles=["4s"], future=["4s"], hidden_hands=[["4s"]*4])
        self.assertEqual(exp, explain_discard(other, "6s", "2s")["explanation"])
        reverse = explain_discard(other, "2s", "6s")["explanation"]
        self.assertEqual(reverse["plan"]["yaku_route"]["keep"], "6s")
        self.assertIn("切二索", reverse["tip"]["lead"])
        self.assertIn("三色同顺", reverse["tip"]["follow"])

    def test_exhausted_missing_tile_or_no_fourth_meld(self):
        for tiles in (["4s"]*4, ["6p"]*4+["9p"]*4):
            b = lesson("three-suits")
            b["discards"][2] = [dict(pai=p) for p in tiles]
            exp = explain_discard(b, "6s", "2s")["explanation"]
            self.assertNotIn("yaku_route", exp["plan"])

    def test_exposed_run_needs_no_duplicate(self):
        b = board_for("2p 3p 4p 2s 3s 5s 6s 7p 8p P P")
        b["melds"][0] = [dict(type="chi", tiles=["2m","3m","4m"])]
        e = self.route(b, "5s", "2s", "三色同顺")
        self.assertEqual(e["diagram"]["rows"][0]["held"], [])

    def test_other_run_patterns_and_red_tile(self):
        b = board_for("1m 2m 3m 4m 5mr 6m 7m 8m 2s 3s 4p 5p E E")
        e = self.route(b, "2s", "1m", "一气通贯")
        self.assertIn(["4m", "5mr", "6m"], e["diagram"]["rows"][0]["groups"])
        b = board_for("2m 3m 4m 2m 3m 3p 4p 5p 1s 3s 5s 6s E E")
        self.route(b, "1s", "2m", "一杯口")
        b["human_hand"] = "2m 3m 4m 2m 3m 1s 3s 5s 6s E E".split()
        b["melds"][0] = [dict(type="chi", tiles=["3p","4p","5p"])]
        self.assertNotIn("一杯口", str(explain_discard(b,"1s","2m")["explanation"]["tip"]))

    def test_threat_overrides_speculative_yaku(self):
        b = lesson("three-suits")
        b["riichi_declared"][2] = True
        b["discards"][2] = [dict(pai="6s")]
        exp = explain_discard(b, "6s", "2s")["explanation"]
        self.assertIn("现物六索能防对家", exp["tip"]["lead"])
        self.assertNotIn("yaku_route", exp["plan"])

    def test_score_changes_actual_ron_condition(self):
        e = explain_discard(south_four(), "6s", "6s", ai_reach=True)["explanation"]
        self.assertEqual(e["topic"], "南四顺位")
        self.assertIn("直击", e["tip"]["lead"])
        self.assertIn("另外两家", e["tip"]["follow"])

    def test_fallback_does_not_revive_a_dead_straight(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7m 8m 4p 5p 2s 3s N N")
        b["discards"][1] = [dict(pai="9m")] * 4
        tip = explain_discard(b, "2s", "1m")["explanation"]["tip"]
        self.assertNotIn("一气通贯", str(tip))

    def test_keeping_dora_costs_tenpai(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 7s N N")
        b["dora_markers"] = ["6s"]
        tip = explain_discard(b, "7s", "3s")["explanation"]["tip"]
        self.assertIn("一四索", tip["lead"])
        self.assertIn("平和", tip["lead"])
        self.assertIn("宝牌七索", tip["follow"])

    def test_puzzle_call_checks_open_ron_without_counting_bonus_as_yaku(self):
        b = position("1m 2m 3m 4m 5m 6m 3s 4s W W 7p 8p N", "9p")
        req = ExplainCallReq(board=b, first=call("chi", "9p", "7p 8p"), other=PASS)
        lesson = api_puzzle_explain_call(req)["call"]
        self.assertEqual(lesson["topic"], "鸣牌取舍")
        tip = lesson["tip"]
        self.assertIn("无役", tip["lead"])
        self.assertIn("立直", tip["follow"])

