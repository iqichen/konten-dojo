"""Synthetic decisions with a known legal opportunity to declare riichi."""

from copy import deepcopy
from tests.lesson_fixtures import native_cut
import unittest

from backend.teaching.live_coach import _cut
from backend.teaching.discard_explanation import explain_discard
from tests.test_dama_evidence import board_for


def hand(tail="3s 4s 6s W W"):
    b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p " + tail)
    b.update(honba=0, kyotaku=0, live_left=48, scores=[25000] * 4, dora_markers=["F"])
    b["discards"][0] = [{"pai": "N"}]
    return b


class LiveRiichiTests(unittest.TestCase):
    def both(self, view, cut="6s"):
        before = deepcopy(view)
        notes = []
        for declared in (False, True):
            exp = explain_discard(view, cut, cut, ai_reach=declared, user_reach=not declared)["explanation"]
            reach, quiet = native_cut(cut, reach=True), native_cut(cut)
            self.assertEqual(reach["action_id"], quiet["action_id"] + 4)
            live = _cut(view, reach, quiet) if declared else _cut(view, quiet, reach)
            self.assertEqual(live["topic"], "立直抉择")
            for key in ("topic", "tip", "diagram"):
                self.assertEqual(live[key], exp[key])
            notes.append(live["tip"]["lead"] + live["tip"]["follow"])
        self.assertEqual(*notes)
        self.assertEqual(view, before)
        for note in notes:
            self.assertTrue(note.endswith("。"))
            self.assertNotIn("Satori", note)
            self.assertNotIn("\n", note)
            self.assertLessEqual(len(note), 49)
        return notes

    def test_ordinary_ron_payments_for_the_same_wait(self):
        # Nondealer pinfu ron, 30 fu with 1 or 2 han. A deposit is not a payment.
        b = hand()
        b.update(honba=1, kyotaku=2, scores=[23000, 25000, 25000, 25000])
        quiet, declared = self.both(b)
        for line in (quiet, declared):
            for word in ("二五索", "二索默听荣和", "1300点", "至少2300点"):
                self.assertIn(word, line)
        self.assertIn("难再退守", quiet)
        self.assertIn("难再退守", declared)

    def test_only_red_ron_available(self):
        b = hand()
        b["discards"][1] = [{"pai": "2s"}] * 4 + [{"pai": "5s"}] * 3
        for line in self.both(b):
            self.assertIn("赤五索默听荣和", line)
            self.assertIn("2000点", line)
            self.assertIn("3900点", line)
            self.assertNotIn("二索", line)

    def test_no_bonus_only_ron(self):
        # Wind pair prevents pinfu. Existing dora do not supply a yaku.
        b = hand("3s 4s 6s E E")
        b["dora_markers"] = ["N"]
        quiet, declared = self.both(b)
        self.assertIn("自摸", quiet)
        self.assertIn("立直可补役", quiet)
        self.assertIn("立直可补役", declared)
        for line in (quiet, declared):
            self.assertIn("默听时通常无役", line)
            self.assertNotIn("点", line)

    def test_partial_yaku_and_exhausted_dragon(self):
        b = hand("1s 1s P P N")
        quiet, declared = self.both(b, "N")
        self.assertIn("立直后", quiet)
        self.assertIn("立直后", declared)
        for line in (quiet, declared):
            self.assertIn("只有白能荣和", line)
            self.assertIn("一索也能荣和", line)
        b["discards"][2] = [{"pai": "P"}] * 2
        for line in self.both(b, "N"):
            self.assertIn("默听时通常无役", line)
            self.assertNotIn("白", line)

    def test_furiten_overrides_points_and_yaku(self):
        b = hand("3s 4s 5sr W W")
        quiet, declared = self.both(b, "5sr")
        for line in (quiet, declared):
            self.assertIn("切赤五索", line)
            self.assertIn("振听", line)
            self.assertIn("连二索也不能荣和", line)
        self.assertIn("想换听就先默听", quiet)
        self.assertIn("立直也解不了振听", declared)

    def test_called_and_exhausted_furiten(self):
        b = hand()
        b["discards"][0].append({"pai": "5sr", "called": True})
        b["melds"][1] = [{"type": "pon", "tiles": ["5s", "5sr", "5s"]}]
        b["discards"][2].append({"pai": "5s"})
        for line in self.both(b):
            self.assertIn("见尽", line)
            self.assertIn("振听", line)
        b["discards"][3] = [{"pai": "2s"}] * 4
        for line in self.both(b):
            self.assertIn("待牌都已见尽", line)
            self.assertNotIn("点", line)

    def test_skipping_riichi_can_break_tenpai(self):
        b = hand()
        exp = _cut(b, dict(pai="6s", mjai_type="reach"), dict(pai="W", mjai_type="dahai"))
        lead, follow = exp["tip"]["lead"], exp["tip"]["follow"]
        self.assertEqual(exp["topic"], "立直抉择")
        self.assertIn("切六索立直听二五索", lead)
        self.assertIn("切西还得等进张", follow)
        self.assertNotIn("默听", lead + follow)
        with self.assertRaises(ValueError):
            explain_discard(b, "W", "6s", ai_reach=True)

    def test_skip_scoring_if_first_discard_or_missing_payment_info(self):
        for field in ("honba", "kyotaku", "scores", "live_left"):
            b = hand()
            del b[field]
            for line in self.both(b):
                self.assertIn("默听就能荣和", line)
                self.assertNotRegex(line, r"\d点")
        b = hand()
        b["discards"][0].clear()
        self.assertNotRegex(self.both(b)[0], r"\d点")

    def test_invalid_tile_and_kan_fallback(self):
        b = hand()
        self.assertIsNone(_cut(b, dict(pai="5sr"), dict(pai="6s")))
        b["human_hand"] = b["human_hand"][3:]
        b["melds"][0] = [{"type": "ankan", "tiles": ["P"] * 4}]
        for line in self.both(b):
            self.assertIn("二五索", line)
            self.assertNotIn("役", line)

    def test_ignore_future_draws_and_revealed_hands(self):
        b = hand()
        expected = self.both(b)
        b.update(hidden_hands=[["2s"] * 4], future=["5sr"], wall=["5s"], ron_tiles=["6s"])
        self.assertEqual(self.both(b), expected)


if __name__ == "__main__":
    unittest.main()
