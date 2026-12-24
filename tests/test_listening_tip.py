"""Closed and open hands, no inference or replay of hidden information."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.discard_explanation import explain_discard
from backend.teaching.listening_tip import listening_tip
from tests.test_dama_evidence import board_for


def closed(end="3s 4s 6s W W"):
    return board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p " + end)


def south_four():
    fixture = Path(__file__).resolve().parents[1] / "tests/fixtures/events" / "exhausted-wait.json"
    raw = json.loads(fixture.read_text(encoding="utf8"))
    return rotate_kyoku_state(reconstruct_kyoku_state(raw["events"]), raw["seat"])


class ListeningTipTests(unittest.TestCase):
    def tip(self, b, a, u, ar=False, ur=False):
        c = explain_discard(b, a, u, ai_reach=ar, user_reach=ur)
        exp = c.pop("explanation")
        before = deepcopy((b, c, exp))
        result = listening_tip(b, c, exp, ar, ur)
        self.assertEqual((b, c, exp), before)
        if result:
            self.assertIsInstance(result, tuple)
            self.assertEqual(len(result), 2)
            self.assertLessEqual(len("".join(result)), 60)
            self.assertTrue(all(line.endswith("。") for line in result))
        return result

    def test_exhausted_discard_causes_furiten_across_waits(self):
        b = south_four()
        why, action = self.tip(b, "6m", "8m")
        for text in ("切八万", "九万", "见尽", "振听", "连六万也不能荣和"):
            self.assertIn(text, why)
        for text in ("切六万", "五八万", "立直补役"):
            self.assertIn(text, action)
        self.assertEqual(self.tip(b, "8m", "6m"), (why, action))

    def test_do_not_offer_riichi_with_too_few_points_or_tiles(self):
        for change in (dict(live_left=3), dict(scores=[900, 41000, 38100, 20000])):
            with self.subTest(change=change):
                _, action = self.tip(south_four() | change, "6m", "8m")
                self.assertNotIn("立直", action)
                self.assertIn("自摸", action)

    def test_partial_yaku_and_furiten_take_precedence_over_riichi(self):
        b = closed("1s 1s P P N")
        why, action = self.tip(b, "N", "N", ur=True)
        self.assertIn("只有白", why)
        self.assertIn("一索", action)
        self.assertIn("立直", action)
        b["discards"][0].append({"pai": "1s", "called": True})
        why, action = self.tip(b, "N", "N", ar=True)
        self.assertIn("连白也不能荣和", why)
        self.assertIn("振听", action)

    def test_exhausted_yaku_does_not_count_as_live(self):
        b = closed("1s 1s P P N")
        b["discards"][2] = [{"pai": "P"}] * 2
        why, _ = self.tip(b, "N", "N", ar=True)
        self.assertNotIn("白", why)
        self.assertIn("无役", why)

    def test_same_discard_with_and_without_pinfu(self):
        yes = self.tip(closed(), "6s", "6s", ur=True)
        self.assertEqual(yes, self.tip(closed(), "6s", "6s", ar=True))
        self.assertIn("二五索", yes[0])
        self.assertIn("默听就能荣和", yes[0])
        no = self.tip(closed("3s 4s 6s E E"), "6s", "6s", ar=True)
        self.assertIn("无役", no[0])
        self.assertIn("立直", no[1])

    def test_comparing_yaku_and_exhausted_waits(self):
        b = closed()
        why, action = self.tip(b, "6s", "3s")
        self.assertIn("无役", why)
        self.assertIn("听二五索", action)
        why, action = self.tip(b, "6s", "3s", ar=True)
        self.assertIn("无役", why)
        self.assertIn("立直", action)
        b["discards"][1] = [{"pai": "5s"}] * 3 + [{"pai": "5sr"}]
        why, action = self.tip(b, "3s", "6s")
        self.assertIn("见尽", why)
        self.assertIn("二索", action)
        b["discards"][2] = [{"pai": "2s"}] * 4
        self.assertIn("都已见尽", self.tip(b, "3s", "6s")[0])

    def test_fresh_red_discard_is_furiten_even_on_riichi(self):
        b = closed("3s 4s 5sr W W")
        why, action = self.tip(b, "5sr", "5sr", ar=True)
        self.assertIn("刚打出的五索", why)
        self.assertIn("二索", why)
        self.assertIn("解不了振听", action)
        self.assertIn("都会振听", self.tip(b, "5sr", "3s")[0])

    def test_missing_yaku_check_and_out_of_scope(self):
        b = closed()
        del b["round_label"]
        text = "".join(self.tip(b, "6s", "6s", ar=True))
        self.assertNotIn("役", text)
        self.assertIsNone(self.tip(b, "3s", "6s"))
        self.assertIsNone(self.tip(closed(), "6s", "6s"))
        self.assertIsNone(self.tip(closed(), "6s", "W"))
        self.assertIsNone(self.tip(closed("2s 3s 6s E E"), "2s", "3s"))
        self.assertIsNone(self.tip(closed("4s 5s 5sr E E"), "5s", "5sr"))

    def test_open_hand_no_assumed_yaku(self):
        b = closed()
        b["human_hand"] = b["human_hand"][3:]
        b["melds"][0] = [{"type": "chi", "tiles": ["1m", "2m", "3m"]}]
        b["discards"][1] = [{"pai": "5s"}] * 3 + [{"pai": "5sr"}]
        why, action = self.tip(b, "3s", "6s")
        self.assertIn("见尽", why)
        self.assertIn("二索，但通常无役", action)
        self.assertNotIn("立直", action)
        b.pop("seat_winds")
        _, action = self.tip(b, "3s", "6s")
        self.assertIn("有没有役", action)
        self.assertNotIn("立直", action)


if __name__ == "__main__":
    unittest.main()
