"""Call explanations use the discard and exact public hand, never opponents' tiles."""
from collections import Counter
from copy import deepcopy
import unittest

from backend.teaching.call_lesson import explain_call
from tests.test_dama_evidence import board_for


PASS = dict(mjai_type="none", pai=None, consumed=[])


def call(kind, target, held):
    return dict(mjai_type=kind, pai=target, consumed=held.split())


def position(tiles, target, *, seat="南", round_label="东1局", source=3, melds=()):
    b = board_for(tiles, seat, round_label)
    b.update(last_actor=source, last_tile=target, scores=[25000]*4, live_left=28, dora_markers=["9p"])
    b["melds"][0] = list(melds)
    b["discards"][source].append({"pai": target})
    return b


class CallLessonTests(unittest.TestCase):
    def lesson(self, b, a, u=PASS):
        before = deepcopy((b, a, u))
        result = explain_call(b, a, u)
        self.assertEqual((b, a, u), before)
        self.assertIsNotNone(result)
        self.assertEqual(result["diagram"]["kind"], "call")
        rows = result["diagram"]["rows"]
        self.assertEqual(len(rows), 2)
        for row, opt in zip(rows, (a, u)):
            self.assertLessEqual(Counter(row["held"]), Counter(b["human_hand"]))
            shown = Counter(row["groups"][0])
            if opt["mjai_type"] == "none":
                self.assertEqual(shown, Counter(row["held"]))
            else:
                self.assertEqual(Counter(row["held"]), Counter(opt["consumed"]))
                self.assertEqual(shown, Counter(row["held"] + [opt["pai"]]))
        text = result["tip"]["lead"] + result["tip"]["follow"]
        self.assertLessEqual(len(text), 60)
        self.assertTrue(all(t.endswith("。") for t in result["tip"].values()))
        return text, rows

    def test_pon_dragon_or_keep_menzen_in_both_orders(self):
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P", "P", source=1)
        pon = call("pon", "P", "P P")
        text, rows = self.lesson(b, pon)
        self.assertIn("碰白就有役", text)
        self.assertIn("门清", text)
        self.assertIn("立直", text)
        self.assertEqual(rows[0]["held"], ["P", "P"])
        self.assertEqual(rows[0]["groups"], [["P", "P", "P"]])
        self.assertEqual(rows[1]["groups"], [["P", "P"]])
        reverse, reverse_rows = self.lesson(b, PASS, pon)
        self.assertEqual(rows[::-1], reverse_rows)
        self.assertTrue(reverse.startswith("不鸣牌"))
        b["live_left"] = 3
        self.assertNotIn("立直", self.lesson(b, PASS, pon)[0])

    def test_round_and_seat_wind(self):
        for seat, wind, expect in (("东", "东", "连风牌"), ("南", "东", "场风"), ("东", "南", "自风"), ("南", "西", None)):
            b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s E E", "E", seat=seat, round_label=wind+"1局")
            text, rows = self.lesson(b, call("pon", "E", "E E"))
            if expect:
                self.assertEqual(rows[0]["note"], expect)
                self.assertIn("碰东就有役", text)
            else:
                self.assertNotIn("碰东就有役", text)
                self.assertNotIn("断幺九", text)

    def test_tanyao_keeps_red_consumed_but_does_not_highlight_called_red(self):
        b = position("2m 3m 4m 5m 6m 7m 2p 3p 4p 4s 5sr 7s 7s", "6s")
        text, rows = self.lesson(b, call("chi", "6s", "5sr 4s"))
        self.assertIn("断幺九", text)
        self.assertEqual(rows[0]["groups"], [["4s", "5sr", "6s"]])
        self.assertEqual(rows[0]["held"], ["4s", "5sr"])
        b = position("2m 3m 4m 5m 6m 7m 2p 3p 4p 4s 6s 7s 7s", "5sr")
        _, rows = self.lesson(b, call("chi", "5sr", "6s 4s"))
        for row in rows:
            self.assertNotIn("5sr", row["held"])

    def test_mixed_flush_and_incompatible_open_suit(self):
        b = position("1m 3m 3m 5m 6m 9m 7m W N N", "2m", melds=[dict(type="chi", tiles=["7m","8m","9m"])])
        text, _ = self.lesson(b, call("chi", "2m", "1m 3m"))
        self.assertIn("混一色", text)
        self.assertNotIn("门清", text)
        b["melds"][0][0]["tiles"] = ["7p","8p","9p"]
        text, _ = self.lesson(b, call("chi", "2m", "1m 3m"))
        self.assertNotIn("混一色", text)
        self.assertNotIn("断幺九", text)

    def test_pon_toitoi_or_closed_pairs(self):
        b = position("1m 1m 5m 5m 8m 8m 4p 4p 7s 8s 8s E N", "4p")
        text, _ = self.lesson(b, call("pon", "4p", "4p 4p"))
        self.assertIn("对对和", text)
        self.assertIn("七对子", text)

    def test_existing_pon_supplies_yaku_but_ankan_stays_closed(self):
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s", "3p", melds=[dict(type="pon", tiles=["F"]*3)])
        action = call("chi", "3p", "2p 4p")
        text, _ = self.lesson(b, action)
        self.assertIn("发这组役牌", text)
        self.assertNotIn("门清", text)
        b["melds"][0][0] = dict(type="ankan", tiles=["F"]*4)
        text, _ = self.lesson(b, action)
        self.assertIn("门清", text)
        self.assertNotIn("七对子", text)

    def test_value_pair_exhausted_and_bonus_does_not_make_yaku(self):
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P", "3p")
        b["dora_markers"] = ["4m"]
        action = call("chi", "3p", "2p 4p")
        self.assertIn("白如果能碰", self.lesson(b, action)[0])
        b["discards"][1] = [{"pai":"P"}, {"pai":"P"}]
        text, _ = self.lesson(b, action)
        self.assertNotIn("白如果能碰", text)
        self.assertIn("宝牌不算役", text)

    def test_two_chis_or_pon_explain_retained_material(self):
        b = position("1m 3m 8m 2p 3p 4p 4p 5p 6p 2s 3s 4s 8s", "4p")
        left, right = call("chi", "4p", "2p 3p"), call("chi", "4p", "5p 6p")
        text, _ = self.lesson(b, left, right)
        self.assertIn("留五筒、六筒", text)
        self.assertIn("留二筒、三筒", text)
        text, _ = self.lesson(b, left, call("pon", "4p", "4p 4p"))
        self.assertIn("四筒留作雀头", text)

    def test_kan_and_pon_do_not_confuse_rinshan_with_immediate_discard(self):
        b = position("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s P P P", "P")
        kan = call("daiminkan", "P", "P P P")
        text, rows = self.lesson(b, kan)
        self.assertIn("不鸣牌仍有役", text)
        self.assertIn("岭上牌", text)
        self.assertEqual(rows[0]["held"], ["P"]*3)
        text, _ = self.lesson(b, kan, call("pon", "P", "P P"))
        self.assertIn("多翻宝牌", text)
        b["riichi_declared"][2] = True
        text, _ = self.lesson(b, PASS, kan)
        self.assertIn("对家已立直", text)
        self.assertNotIn("马上", text)

    def test_pon_can_use_or_retain_the_red_five(self):
        b = position("1m 3m 8m 2p 3p 5p 5p 5pr 6p 2s 3s 4s 8s", "5p")
        text, rows = self.lesson(b, call("pon", "5p", "5pr 5p"), call("pon", "5p", "5p 5p"))
        self.assertEqual(rows[0]["held"], ["5pr", "5p"])
        self.assertEqual(rows[1]["held"], ["5p", "5p"])
        self.assertIn("用赤五碰", text)
        self.assertIn("两张普通五碰", text)

    def test_riichi_cannot_suggest_kuikae_or_a_consumed_tile(self):
        b = position("1m 2m 3m 8m 2p 4p 6p 2s 3s 4s 8s P P", "4m")
        b["riichi_declared"][2] = True
        b["discards"][2] = [{"pai":"1m"}, {"pai":"2m"}]
        chi = call("chi", "4m", "2m 3m")
        text, _ = self.lesson(b, chi)
        self.assertIn("对家已立直", text)
        self.assertNotIn("现物一万", text)
        self.assertNotIn("现物二万", text)
        b["discards"][2].append({"pai":"8m"})
        self.assertIn("现物八万", self.lesson(b, chi)[0])
        b["riichi_declared"][1] = True
        b["discards"][1] = [{"pai":"6p"}]
        self.assertNotIn("现物八万", self.lesson(b, chi)[0])

    def test_reject_invalid_or_incomplete_inputs(self):
        b = position("1m 2m 3m 8m 2p 4p 6p 2s 3s 4s 8s P P", "4m")
        a = call("chi", "4m", "2m 3m")
        for bad in ({}, dict(last_actor=1), dict(last_tile="8m"), dict(live_left=0),
                    dict(human_hand=["2m","3m"]), dict(riichi_declared=[True]*4)):
            self.assertIsNone(explain_call(b | bad if bad else {}, a, PASS))
        for other in (call("chi", "4m", "3m 2m"), call("chi", "4m", "2m 3s"),
                      call("pon", "4m", "4m 4m"), call("chi", "4m", "5mr 6m"),
                      call("ankan", "4m", "4m 4m 4m 4m"), dict(mjai_type="reach"), None):
            self.assertIsNone(explain_call(b, a, other))

    def test_hidden_hands_and_model_fields_do_not_affect_result(self):
        b = position("1m 2m 3m 8m 2p 4p 6p 2s 3s 4s 8s P P", "4m")
        a = call("chi", "4m", "2m 3m")
        expected = self.lesson(b, a)
        b.update(hidden_hands={"上家":["P"]*2}, wall=["P"], future_draws=["P"], ron_tiles=["8m"])
        self.assertEqual(self.lesson(b, dict(a, q=-99, shanten=8, intent={"win_rate":100})), expected)


if __name__ == "__main__":
    unittest.main()
