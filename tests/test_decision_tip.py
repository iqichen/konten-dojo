"""The first screen teaches a hand plan even if no simulations were run."""
import unittest

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.discard_explanation import explain_discard
from backend.teaching.decision_tip import model_note
from tests.lesson_fixtures import example
from tests.test_dama_evidence import board_for


def lesson(name, draws=None):
    events, seat, opts = example(name)
    view = rotate_kyoku_state(reconstruct_kyoku_state(events), seat)
    return explain_discard(view, opts[0]["pai"], opts[1]["pai"], draws=draws)["explanation"]["tip"]


class DecisionTipTests(unittest.TestCase):
    def test_shape_requires_close_ukeire_and_residual_takes_precedence(self):
        c = dict(ai_pai="E", user_pai="3m", ai_shanten=1, user_shanten=1, ai_ukeire=15, user_ukeire=17)
        base = dict(speed=0, shape=0, value=0, risk=0, residual=0)
        pair = [{"components": dict(base, shape=.4)}, {"components": base}]
        self.assertIn("牌形", model_note(c, "手牌路线", [], pair))
        self.assertFalse(model_note(c | dict(user_ukeire=18), "手牌路线", [], pair))
        pair[0]["components"]["residual"] = .7
        self.assertIn("综合余项", model_note(c, "手牌路线", [], pair))
        self.assertFalse(model_note(c, "听口取舍", [], pair))

    def test_risk_complements_genbutsu_and_respects_missing_estimates(self):
        b = board_for("1m 1m 5mr 7m 8m 1p 2p 2p 2p 2p 4p 5p 6p 9s")
        b["discards"][2] = [{"pai": "1m"}]
        b["riichi_declared"][2] = True
        pair = [dict(p_deal_in_now=.005), dict(p_deal_in_now=.052)]

        def explanation():
            tip = explain_discard(b, "1m", "9s", evidence=pair)["explanation"]["tip"]
            # A two-sentence lead absorbs the estimate to keep the lesson short.
            text = tip["lead"] + tip["follow"]
            self.assertLessEqual(text.count("。"), 2)
            return text

        comparison = "切一万即时放铳风险约 0.5%，切九索约 5.2%"
        under_riichi = explanation()
        self.assertIn("现物一万能防对家", under_riichi)
        self.assertIn(comparison, under_riichi)
        pair[1]["p_deal_in_now"] = .02499
        self.assertNotIn("即时放铳风险", explanation())
        pair[1]["p_deal_in_now"] = .025
        self.assertIn("即时放铳风险", explanation())
        pair[1]["p_deal_in_now"] = .052
        b["riichi_declared"][2] = False
        self.assertIn(comparison, explanation())
        pair[1].clear()
        self.assertNotIn("即时放铳风险", explanation())

    def test_short_player_facing_plans(self):
        for name, idea, reason in (
            ("paired-eight", "门清", "留一对八万当雀头"),
            ("riichi-pressure", "七对子", "防上家"),
            ("discard-6m-vs-3p", "平和", "三筒、六筒都能配成雀头"),
            ("exhausted-wait", "立直补役", "九万虽已见尽"),
        ):
            with self.subTest(name=name):
                tip = lesson(name)
                self.assertIn(idea, tip["lead"])
                self.assertIn(reason, tip["follow"])
                text = tip["lead"] + tip["follow"]
                self.assertLessEqual(len(text), 60)
                self.assertNotRegex(text, r"%|推演|下巡|下一巡|估计|模型")

    def test_pairs_keep_a_real_sequence_option(self):
        b = board_for("1m 1m 3m 3m 5p 5p 6s 6s 2p 3p 8s E W N")
        exp = explain_discard(b, "N", "3p")["explanation"]
        self.assertEqual(exp["topic"], "手牌路线")
        self.assertEqual(exp["diagram"]["kind"], "pairs")
        self.assertIn("七对子", exp["tip"]["lead"])
        self.assertIn("二三筒的两面", exp["tip"]["follow"])
        self.assertIn("普通手", exp["tip"]["follow"])

    def test_optional_draw_does_not_rewrite_plan(self):
        self.assertEqual(lesson("riichi-pressure"), lesson("riichi-pressure", ["6s"]))

    def test_satori_defense_trade_names_cost_and_proof_in_both_orders(self):
        b = board_for("1m 1m 5mr 7m 8m 1p 2p 2p 2p 2p 4p 5p 6p 9s")
        b["discards"][2] = [{"pai": "1m"}]
        b["riichi_declared"][2] = True
        for pair in [("1m", "9s"), ("9s", "1m")]:
            tip = explain_discard(b, *pair)["explanation"]["tip"]
            self.assertEqual(tip["lead"], "切九索能留一向听，切一万要退到两向听。")
            self.assertIn("现物一万能防对家", tip["follow"])
            self.assertIn("九索还没确认安全", tip["follow"])
        b["riichi_declared"][2] = False
        self.assertNotIn("立直后不能荣和", explain_discard(b, *pair)["explanation"]["tip"]["follow"])

    def test_satori_trade_compares_counts_when_distance_is_equal(self):
        b = board_for("2m 3m 7m 8m 9m 1p 1p 2p 6p 7p 6s 6s 7s 9s")
        b["discards"][1] = [{"pai": "2m"}]
        b["riichi_declared"][1] = True
        tip = explain_discard(b, "2m", "9s")["explanation"]["tip"]
        self.assertRegex(tip["lead"], r"切九索多\d+枚进张")
        self.assertIn("现物二万能防下家", tip["follow"])
        b["discards"][1].append({"pai": "9s"})
        tip = explain_discard(b, "2m", "9s")["explanation"]["tip"]
        self.assertNotIn("还没确认安全", tip["follow"])

    def test_suited_middle_tiles(self):
        b = board_for("2m 3m 5m 6m 4p 5p 6p 6p 7p 2s 3s 3s 5s 1s")
        tip = explain_discard(b, "1s", "3s")["explanation"]["tip"]
        self.assertIn("断幺九", tip["lead"])

    def test_open_dragon_triplet_does_not_require_riichi(self):
        b = board_for("1p 3p 5pr 6p 8p 9p 9p 8s 9s N C")
        b["melds"][0] = [{"type": "pon", "tiles": ["F"]*3}]
        tip = explain_discard(b, "C", "8s")["explanation"]["tip"]
        self.assertIn("发这组役牌", tip["lead"])
        self.assertNotIn("立直", tip["lead"] + tip["follow"])

