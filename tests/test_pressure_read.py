"""Regress teaching decisions against public facts, including removed cues."""
from unittest.mock import patch
import unittest

from backend.teaching.discard_explanation import explain_discard
from tests.test_dama_evidence import board_for


def defense(hand, rival, rivers, dealer, marker):
    b = board_for(hand, "东" if dealer == 0 else "北" if dealer == 1 else "南")
    b["riichi_declared"][rival] = True
    b["dora_markers"] = [marker]
    b["discards"] = [[dict(pai=p, tsumogiri=False) for p in river.split()] for river in rivers]
    b["discards"][rival][-1]["riichi"] = True
    b["reach_offsets"] = [None] * 4
    b["reach_offsets"][rival] = list(map(len, b["discards"]))
    return b


def last_nine():
    return defense("1m 1m 5mr 7m 8m 1p 2p 2p 2p 2p 4p 5p 6p 9s", 2,
                   ["8p 4s 9s 8s 7s E F", "N 9s C F S 2s N", "N 1s E F 9m 1m 7s",
                    "E C 9s 8s 8m 9m"], 0, "9p")


def same_finish():
    return defense("7m 8m 7p 8p 8p 4s 5s 7s 7s 9s E E E 9p", 3,
                   ["2m 3m C 9s P", "9s N S 9p 9m", "W E C 9p P", "W S 8m 8s 4m 8p"],
                   3, "7p")


class ReadTests(unittest.TestCase):
    def test_per_seat_risk_and_conditional_cost(self):
        from backend.analysis.pressure_read import model_evidence
        axes = dict.fromkeys(("speed", "shape", "win", "value", "safety", "control"), 50)
        high = dict(p_deal_in_now=.09, conditional_loss=6200, teaching_axes=axes,
                    opponents=[dict(relative=side, deal_in_prob=p) for side, p in
                               zip(("shimocha", "toimen", "kamicha"), (.01, .06, .02))])
        low = dict(p_deal_in_now=.01, teaching_axes=dict(axes, safety=80))
        pair = dict(ai_pai="1m", user_pai="2m")
        gap, estimate, gains = model_evidence(pair, [low, high])
        self.assertAlmostEqual(gap, .08)
        self.assertIn("主要防对家", estimate)
        self.assertIn("6200点", estimate)
        self.assertEqual(gains["safety"], 30)
        self.assertEqual(model_evidence(pair, [{}, high]), (None, "", {}))

    @patch("backend.teaching.explanation_composer.hand_diagram", side_effect=AssertionError)
    def test_last_terminal_is_not_genbutsu_by_count(self, diagram):
        for a, b in [("1m", "9s"), ("9s", "1m")]:
            e = explain_discard(last_nine(), a, b)["explanation"]
            self.assertEqual(e["topic"], "押退判断")
            self.assertIsNone(e["diagram"])
            fold = a == "1m"
            self.assertEqual(e["theme"], "防守避铳" if fold else "攻守对攻")
            self.assertIn("退到两向听", e["tip"]["follow" if fold else "lead"])
            self.assertEqual(e["points"][0]["label"], "代价" if fold else "风险")
            safety = e["tip"]["lead" if fold else "follow"]
            self.assertIn("现物一万能防对家" if fold else "一万是对家的现物", safety)
            self.assertIn("九索尚未确认安全", safety)
            self.assertNotRegex(str(e["tip"]), "断幺|一发|庄家")

    def test_post_declaration_discard_changes_coverage(self):
        b = last_nine()
        b["reach_offsets"][2][3] = 2
        e = explain_discard(b, "1m", "9s")["explanation"]
        self.assertEqual(e["public"]["defense"]["user_safe"], [2])
        self.assertNotEqual(e["topic"], "押退判断")

    def test_speed_cost_does_not_depend_on_dealer_or_turn(self):
        b = defense("2m 3m 7m 8m 9m 1p 1p 2p 6p 7p 6s 6s 7s 9s", 1,
                    ["E 9p 2s", "S C 3s 2m", "W 1p", "E N F"], 1, "4m")
        before = explain_discard(b, "2m", "9s")["explanation"]["tip"]
        self.assertIn("两向听", before["lead"])
        self.assertIn("枚进张", before["follow"])
        b["oya"] = 2
        del b["reach_offsets"]
        self.assertEqual(before, explain_discard(b, "2m", "9s")["explanation"]["tip"])

    def test_equal_speed_prices_the_actual_dora(self):
        b = same_finish()
        for marker, keep in (("7p", "九索"), ("8s", "八筒")):
            b["dora_markers"] = [marker]
            e = explain_discard(b, "8p", "9s")["explanation"]
            self.assertIn(f"切{keep}比", e["tip"]["follow"])
            self.assertIn("1 番宝牌", e["tip"]["follow"])
            self.assertIn("八筒能防上家", e["tip"]["lead"])
