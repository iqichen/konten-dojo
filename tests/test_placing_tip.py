"""South-four examples. Test exact ordinary ron, including sticks and red fives."""

from copy import deepcopy
import unittest

from backend.teaching.discard_explanation import explain_discard
from backend.teaching.placing_tip import placing_tip
from tests.test_dama_evidence import board_for


def south_four(gap=1800, sticks=0, honba=0, marker="F"):
    b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 6s W W", round_label="南4局")
    b.update(scores=[23000, 35000, 23000 + gap, 19000 - gap - sticks * 1000],
             honba=honba, kyotaku=sticks, live_left=18, dora_markers=[marker])
    b["discards"][0] = [{"pai": "N"}]
    return b


class PlacingTipTests(unittest.TestCase):
    def tip(self, view, ai="6s", user="6s", ar=True, ur=False):
        c = explain_discard(view, ai, user, ai_reach=ar, user_reach=ur)
        exp = c.pop("explanation")
        before = deepcopy((view, c, exp))
        tip = placing_tip(view, c, exp, ar, ur)
        self.assertEqual(before, (view, c, exp))
        if tip:
            self.assertEqual(set(tip), {"lead", "follow"})
            self.assertEqual(exp["topic"], "南四顺位")
            self.assertIsNone(exp["diagram"])
            self.assertEqual(exp["tip"], tip)
            self.assertEqual(exp["theme"], "顺位决策")
            self.assertEqual(exp["points"], [dict(label="点况", text=tip["follow"].rstrip("。"), tone="")])
            self.assertTrue(all(t.endswith("。") for t in tip.values()))
            self.assertNotRegex("".join(tip.values()), "终局|第一|第[二三四]|胜率|必胜|逆转|Satori")
        return tip

    def test_same_wait_different_payers(self):
        b = south_four()
        tip = self.tip(b)
        for phrase in ("落后对家1800点", "二索", "默听1000点", "直击才能超过"):
            self.assertIn(phrase, tip["lead"])
        self.assertIn("立直至少2000点", tip["follow"])
        self.assertIn("另外两家之一也能超过", tip["follow"])
        self.assertEqual(tip, self.tip(b, ar=False, ur=True))

    def test_ties_are_not_passes(self):
        tip = self.tip(south_four(2000))
        self.assertIn("直击也只能同点", tip["lead"])
        self.assertIn("不计一发和里宝", tip["lead"])
        self.assertIn("同点，直击才能超过", tip["follow"])
        self.assertNotIn("至少", tip["follow"])

    def test_direct_ron_deficit(self):
        tip = self.tip(south_four(3000))
        self.assertIn("直击还差1000点", tip["lead"])
        self.assertIn("直击才能超过", tip["follow"])

    def test_sticks_count_once_and_honba_included_in_payment(self):
        # 1300 direct + 1000 in sticks closes exactly 3600. Our own new
        # declaration stick cancels out and cannot make 2300 + 1000 sufficient.
        tip = self.tip(south_four(3600, sticks=1, honba=1))
        for phrase in ("3600点", "1根供托", "1300点", "直击也只能同点"):
            self.assertIn(phrase, tip["lead"])
        self.assertIn("2300点", tip["follow"])
        self.assertIn("直击才能超过", tip["follow"])

    def test_only_red_five_changes_outcome(self):
        b = south_four(4500)
        tip = self.tip(b)
        self.assertIn("赤五索", tip["lead"])
        self.assertIn("直击还差500点", tip["lead"])
        self.assertIn("3900点", tip["follow"])
        b["discards"][1] = [{"pai": "5sr"}]
        self.assertIsNone(self.tip(b))

    def test_compare_specific_different_discards(self):
        # Keep the dora six by cutting three. Normal five is a shared wait.
        tip = self.tip(south_four(2100, marker="5s"), "3s", "6s", True, True)
        self.assertIn("普通五索", tip["lead"])
        self.assertIn("切六索立直2000点", tip["lead"])
        self.assertIn("切三索立直至少2600点", tip["follow"])

    def test_distinct_single_waits_and_no_phantom_riichi(self):
        b = south_four()
        b["human_hand"] = "1m 1m 9m 9m 2p 2p 8p 8p 3s 3s 7s 7s E C".split()
        tip = self.tip(b, "C", "E", False, False)
        self.assertIn("切中默听，荣和东收1600点", tip["lead"])
        self.assertIn("切东默听，荣和中收6400点", tip["follow"])
        self.assertNotIn("立直", "".join(tip.values()))
        self.assertIsNone(self.tip(b, "C", "C", False, False))
        self.assertIsNone(self.tip(b | {"live_left": 0}, "C", "E", False, False))

    def test_earlier_round_or_no_strict_target(self):
        for label in ("东4局", "南3局", "西1局"):
            self.assertIsNone(self.tip(south_four() | {"round_label": label}))
        for scores in ([31000, 19000, 26000, 24000], [23000, 35000, 23000, 19000]):
            self.assertIsNone(self.tip(south_four() | {"scores": scores}))

    def test_do_not_override_furiten_exhaustion_or_no_yaku(self):
        b = south_four()
        b["discards"][0].append({"pai": "2s"})
        self.assertIsNone(self.tip(b))
        b = south_four()
        b["discards"][1] = [{"pai": "5s"}] * 3 + [{"pai": "5sr"}] + [{"pai": "2s"}] * 4
        self.assertIsNone(self.tip(b))
        self.assertIsNone(self.tip(south_four(), "3s", "3s"))
        self.assertIsNone(self.tip(south_four(), "6s", "W"))

    def test_no_change_in_pass_threshold_or_missing_inputs(self):
        self.assertIsNone(self.tip(south_four(900)))
        self.assertIsNone(self.tip(south_four(8100)))
        for field in ("scores", "live_left", "honba", "kyotaku", "dora_markers"):
            b = south_four()
            del b[field]
            self.assertIsNone(self.tip(b))
        self.assertIsNone(self.tip(south_four() | {"live_left": 3}))
        self.assertIsNone(self.tip(south_four() | {"live_left": 68, "discards": [[], [], [], []]}))

    def test_future_information_does_not_change_threshold(self):
        b = south_four()
        tip = self.tip(b)
        b.update(hidden_hands={"1": ["2s"] * 4}, wall=["5sr"], future=["5s"], result="ron")
        self.assertEqual(self.tip(b), tip)


if __name__ == "__main__":
    unittest.main()
