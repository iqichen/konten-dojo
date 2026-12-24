"""Same public response from a puzzle and an in-game call decision."""
from copy import deepcopy
import unittest

from backend.teaching.call_lesson import explain_call
from backend.teaching.live_calls import call_feedback
from tests.test_call_lesson import PASS, call, position


PON_F = dict(type="pon", tiles=["F"]*3)
CHI_P = dict(type="chi", tiles=["7p", "8p", "9p"])
CHI_M = dict(type="chi", tiles=["1m", "2m", "3m"])
CHI_SIX = call("chi", "6m", "4m 5m")
CHI_NINE = call("chi", "9p", "7p 8p")


def open_hand(meld=PON_F):
    return position("1m 2m 3m 3s 4s W W 4m 5m N", "6m", melds=[deepcopy(meld)])


class LiveCallTests(unittest.TestCase):
    def compare(self, view, active, other=PASS):
        before = deepcopy((view, active, other))
        notes = []
        for pick in (active, other):
            result = call_feedback(view, active, other, deepcopy(pick))
            self.assertIsNotNone(result)
            topic, main, extra, diagram = result
            self.assertEqual(topic, "鸣牌取舍")
            self.assertTrue(main.endswith("。"))
            self.assertTrue(not extra or extra.endswith("。"))
            self.assertLessEqual(len(main + extra), 60)
            self.assertNotRegex(main + extra, r"[0-9%]|推演|模型|切掉|改打|建议打|得去掉")
            self.assertEqual(diagram, explain_call(view, active, other)["diagram"])
            reversed_pair = call_feedback(view, other, active, pick)
            self.assertEqual(result[:3], reversed_pair[:3])
            notes.append((main, extra))
        self.assertEqual(before, (view, active, other))
        return notes

    def test_open_pon_supplies_yaku_and_pass_keeps_two_sides(self):
        active, passed = self.compare(open_hand(), CHI_SIX)
        self.assertIn("发这组役牌", active[0])
        self.assertIn("能听牌", active[0])
        self.assertIn("四五万的两面", passed[0])
        self.assertNotIn("门清", "".join(passed))

    def test_ankan_and_previous_calls_use_the_actual_meld(self):
        for kind in ("ankan", "daiminkan", "kakan"):
            with self.subTest(kind=kind):
                b = open_hand(dict(type=kind, tiles=["F"]*4))
                active, passed = self.compare(b, CHI_SIX)
                self.assertIn("发这组役牌", active[0])
                self.assertEqual("门清" in passed[0], kind == "ankan")

    def test_fast_but_no_yaku_even_with_dora(self):
        b = open_hand(CHI_P)
        b["dora_markers"] = ["3m"]
        text = self.compare(b, CHI_SIX)[0][0]
        self.assertIn("能听牌", text)
        self.assertIn("无役", text)
        closed = position("1m 2m 3m 4m 5m 6m 3s 4s W W 7p 8p N", "9p")
        active, passed = self.compare(closed, CHI_NINE)
        self.assertIn("无役", active[0])
        self.assertIn("立直", passed[0])

    def test_native_call_diagram_checks_yaku_even_without_a_pick(self):
        from unittest.mock import patch
        with patch("backend.teaching.live_calls.native_contrast",
                   return_value={"lead": "吃牌", "facts": {"和率": "更快"}}):
            result = call_feedback(open_hand(CHI_P), CHI_SIX, PASS, None)
        self.assertIn("无役", result[3]["rows"][0]["note"])

    def test_partial_yaku_and_furiten_across_a_dead_wait(self):
        b = position("4m 5m 6m 1s 1s P P 7p 8p N", "9p", melds=[CHI_M])
        self.assertIn("只有白能荣和", self.compare(b, CHI_NINE)[0][0])
        b["discards"][0] = [{"pai": "1s"}]
        b["discards"][2] = [{"pai": "1s"}]
        self.assertIn("振听", self.compare(b, CHI_NINE)[0][0])
        b["discards"][2].extend([{"pai": "P"}] * 2)
        self.assertIn("见尽", self.compare(b, CHI_NINE)[0][0])

    def test_pon_or_keep_pairs(self):
        b = position("1m 1m 5m 5m 8m 8m 4p 4p 7s 8s 8s E N", "4p")
        active, passed = self.compare(b, call("pon", "4p", "4p 4p"))
        self.assertIn("对对和", active[0])
        self.assertIn("七对子", passed[0])
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P", "P")
        self.assertIn("碰白就有役", self.compare(b, call("pon", "P", "P P"))[0][0])

    def test_open_tanyao_and_honitsu(self):
        b = position("2m 4m 7m 3p 3p 4p 4s 5sr 7s 7s", "6s",
                     melds=[dict(type="chi", tiles=["2p", "3p", "4p"])])
        self.assertIn("断幺九", self.compare(b, call("chi", "6s", "4s 5sr"))[0][0])
        b = position("1m 3m 3m 5m 6m 9m 7m W N N", "2m", melds=[dict(type="chi", tiles=["7m","8m","9m"])])
        self.assertIn("混一色", self.compare(b, call("chi", "2m", "1m 3m"))[0][0])

    def test_completed_three_run_material(self):
        b = position("1m 2m 3m 1p 2p 3p 1s 3s 9m 7m F N S", "2s")
        self.assertIn("三色同顺", self.compare(b, call("chi", "2s", "1s 3s"))[0][0])
        b = position("1m 2m 3m 7m 8m 9m 4m 6m 9s 7p F N S", "5m")
        self.assertIn("一气通贯", self.compare(b, call("chi", "5m", "4m 6m"))[0][0])

    def test_pass_cost_on_a_dead_inside_wait(self):
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s", "3p", melds=[PON_F])
        b["discards"][1] = [{"pai": "3p"}]*3
        cost = self.compare(b, call("chi", "3p", "2p 4p"))[1][0]
        self.assertIn("三筒就见尽", cost)

    def test_speed_cost_of_riichi_and_genbutsu(self):
        b = open_hand()
        b["riichi_declared"][1] = True
        b["discards"][1] = [{"pai": "3s"}]
        active, passed = self.compare(b, CHI_SIX)
        self.assertIn("马上听牌就没法用现物", active[1])
        self.assertIn("下家已立直", passed[0])
        self.assertNotIn("三索", active[1])
        b["discards"][1] = [{"pai": "4m"}]
        self.assertIn("用掉最后的现物", self.compare(b, CHI_SIX)[0][1])
        b["discards"][1] = [{"pai": "N"}]
        self.assertIn("还有现物", self.compare(b, CHI_SIX)[0][1])
        b["riichi_declared"][2] = True
        b["discards"][2] = [{"pai": "3s"}]
        self.assertIn("没有能直接打的共同现物", self.compare(b, CHI_SIX)[0][1])

    def test_kuikae_is_not_a_retreat(self):
        b = open_hand()
        b["riichi_declared"][1] = True
        b["discards"][1] = [{"pai": "3m"}]
        self.assertIn("没有能直接打的现物", self.compare(b, CHI_SIX)[0][1])

    def test_two_chis_pon_and_kan(self):
        b = position("1m 3m 8m 2p 3p 4p 4p 5p 6p 2s 3s 4s 8s", "4p")
        left, right = call("chi", "4p", "2p 3p"), call("chi", "4p", "5p 6p")
        first, second = self.compare(b, left, right)
        self.assertIn("留住五筒、六筒", first[1])
        self.assertIn("留住二筒、三筒", second[1])
        self.assertIn("保住这对四筒", self.compare(b, left, call("pon","4p","4p 4p"))[0][1])
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s P P P", "P")
        kan = call("daiminkan","P","P P P")
        self.assertIn("不鸣牌仍有役", self.compare(b, kan)[1][0])
        b["riichi_declared"][2] = True
        self.assertIn("对家已立直", self.compare(b, kan, call("pon","P","P P"))[0][1])

    def test_invalid_selection_and_hidden_information(self):
        b = open_hand()
        self.assertIsNone(call_feedback(b, CHI_SIX, PASS, call("chi", "6m", "5m 7m")))
        self.assertIsNone(call_feedback(b, CHI_SIX, PASS, call("chi", "3m", "4m 5m")))
        self.assertIsNone(call_feedback({}, CHI_SIX, PASS, PASS))
        self.assertIsNone(call_feedback(b, PASS, PASS, PASS))
        expected = self.compare(b, CHI_SIX)
        b.update(hidden_hands=[["5s"]*4], future_draws=["2s"], wall=["2s"], ron_tiles=["3m"])
        self.assertEqual(self.compare(b, dict(CHI_SIX, q=999, intent={"win_rate":100})), expected)


if __name__ == "__main__":
    unittest.main()
