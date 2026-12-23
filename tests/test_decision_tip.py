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
    def test_shape_requires_close_ukeire_and_complete_axes(self):
        c = dict(ai_pai="E", user_pai="3m", ai_shanten=1, user_shanten=1, ai_ukeire=15, user_ukeire=17)
        base = dict(speed=50, shape=50, value=50, safety=50, win=50, control=50)
        pair = [{"teaching_axes": dict(base, shape=70)}, {"teaching_axes": base}]
        self.assertIn("牌形", model_note(c, "手牌路线", [], pair))
        self.assertFalse(model_note(c | dict(user_ukeire=18), "手牌路线", [], pair))
        pair[0]["teaching_axes"]["shape"] = None
        self.assertFalse(model_note(c, "手牌路线", [], pair))
        self.assertFalse(model_note(c, "听口取舍", [], pair))

    def test_risk_complements_genbutsu_and_respects_missing_estimates(self):
        b = board_for("1m 1m 5mr 7m 8m 1p 2p 2p 2p 2p 4p 5p 6p 9s")
        b["discards"][2] = [{"pai": "1m"}]
        b["riichi_declared"][2] = True
        pair = [dict(p_deal_in_now=.005), dict(p_deal_in_now=.052)]

        def explanation():
            tip = explain_discard(b, "1m", "9s", evidence=pair)["explanation"]["tip"]
            text = tip["lead"] + tip["follow"]
            self.assertLessEqual(text.count("。"), 2)
            return text

        comparison = "预计即铳率：切一万约 0.5%，切九索约 5.2%"
        under_riichi = explanation()
        self.assertIn("现物一万能防对家", under_riichi)
        self.assertIn(comparison, under_riichi)
        pair[1]["p_deal_in_now"] = .02499
        self.assertNotIn("预计即铳率", explanation())
        pair[1]["p_deal_in_now"] = .025
        self.assertIn("预计即铳率", explanation())
        pair[1]["p_deal_in_now"] = .052
        b["riichi_declared"][2] = False
        self.assertIn(comparison, explanation())
        pair[1].clear()
        self.assertNotIn("预计即铳率", explanation())

    def test_short_player_facing_plans(self):
        for name, idea, reason in (
            ("paired-eight", "保留七八九万和宝牌南", "留一对八万当雀头"),
            ("riichi-pressure", "防上家", "七对子"),
            ("discard-6m-vs-3p", "三筒、六筒都能配成雀头", "切三筒多 8 枚进张"),
            ("exhausted-wait", "立直补役", "九万虽已见尽"),
        ):
            with self.subTest(name=name):
                tip = lesson(name)
                self.assertIn(idea, tip["lead"])
                self.assertNotIn("保留门清，争取立直", tip["lead"])
                text = tip["lead"] + tip["follow"]
                self.assertIn(reason, tip["lead"] if name == "paired-eight" else tip["follow"])
                self.assertLessEqual(len(text), 60)
                self.assertNotRegex(text, r"%|推演|下巡|下一巡|估计|模型")

    def test_fold_and_push_are_opposite_lessons(self):
        b = board_for("1m 2m 3m 4p 5p 6s 7s 2s 3s 8m 8m E W N")
        b["riichi_declared"][2] = True
        b["discards"][2] = [dict(pai="7s")]
        ev = [dict(p_deal_in_now=.004), dict(p_deal_in_now=.037)]
        e = explain_discard(b, "7s", "W", evidence=ev)["explanation"]
        self.assertEqual(e["theme"], "防守避铳")
        self.assertEqual(e["tip"]["lead"], "现物七索能防对家立直，西尚未确认安全。")
        self.assertEqual(e["points"], [
            dict(label="代价", tone="warn", text="切七索退到三向听，切西可留两向听"),
            dict(label="风险", tone="warn", text="预计即铳率：切七索约 0.4%，切西约 3.7%"),
        ])
        self.assertIsNone(e["diagram"])
        push = explain_discard(b, "W", "7s", evidence=ev[::-1])["explanation"]
        self.assertEqual(push["theme"], "攻守对攻")
        self.assertEqual(push["tip"]["lead"], "切西维持两向听，切七索退到三向听。")
        self.assertEqual([p["label"] for p in push["points"]], ["风险", "风险"])
        self.assertIn("七索是对家的现物", push["points"][0]["text"])
        self.assertIn("切西约 3.7%，切七索约 0.4%", push["points"][1]["text"])

        b["discards"][2] = [dict(pai="9p")]
        ev = [dict(p_deal_in_now=.107), dict(p_deal_in_now=.014)]
        push = explain_discard(b, "W", "7s", evidence=ev)["explanation"]
        self.assertEqual(push["theme"], "攻守对攻")
        self.assertEqual(push["points"], [
            dict(label="风险", tone="warn", text="预计即铳率：切西约 10.7%，切七索约 1.4%"),
        ])

    def test_genbutsu_fold_overrides_tenpai_only_when_retreating(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s W W N")
        b["riichi_declared"][2] = True
        b["discards"][2] = [dict(pai="3s")]
        fold = explain_discard(b, "3s", "N")["explanation"]
        self.assertEqual(fold["theme"], "防守避铳")
        self.assertEqual(fold["points"], [
            dict(label="代价", tone="warn", text="切三索退到一向听，切北可直接听牌"),
        ])
        self.assertIsNone(fold["diagram"])
        ready = explain_discard(b, "N", "3s")["explanation"]
        self.assertEqual(ready["theme"], "听口立直")
        self.assertIn("切北听二五索", ready["tip"]["lead"])

    def test_pairs_keep_a_real_sequence_option(self):
        b = board_for("1m 1m 3m 3m 5p 5p 6s 6s 2p 3p 8s E W N")
        exp = explain_discard(b, "N", "3p")["explanation"]
        self.assertEqual(exp["topic"], "手牌路线")
        self.assertEqual(exp["diagram"]["kind"], "pairs")
        self.assertEqual(exp["theme"], "牌效推进")
        self.assertIn("七对子", exp["tip"]["follow"])
        self.assertIn("二三筒的两面", exp["tip"]["lead"])
        self.assertIn("普通手", exp["tip"]["lead"])

    def test_optional_draw_does_not_rewrite_plan(self):
        self.assertEqual(lesson("riichi-pressure"), lesson("riichi-pressure", ["6s"]))

    def test_satori_defense_trade_names_cost_and_proof_in_both_orders(self):
        b = board_for("1m 1m 5mr 7m 8m 1p 2p 2p 2p 2p 4p 5p 6p 9s")
        b["discards"][2] = [{"pai": "1m"}]
        b["riichi_declared"][2] = True
        fold = explain_discard(b, "1m", "9s")["explanation"]
        self.assertIn("现物一万能防对家", fold["tip"]["lead"])
        self.assertIn("九索尚未确认安全", fold["tip"]["lead"])
        self.assertEqual(fold["points"][0]["text"], "切一万退到两向听，切九索可留一向听")
        push = explain_discard(b, "9s", "1m")["explanation"]
        self.assertEqual(push["theme"], "攻守对攻")
        self.assertEqual(push["tip"]["lead"], "切九索维持一向听，切一万退到两向听。")
        self.assertIn("一万是对家的现物", push["tip"]["follow"])
        b["riichi_declared"][2] = False
        self.assertNotIn("立直后不能荣和", explain_discard(b, "9s", "1m")["explanation"]["tip"]["follow"])

    def test_satori_trade_compares_counts_when_distance_is_equal(self):
        b = board_for("2m 3m 7m 8m 9m 1p 1p 2p 6p 7p 6s 6s 7s 9s")
        b["discards"][1] = [{"pai": "2m"}]
        b["riichi_declared"][1] = True
        tip = explain_discard(b, "2m", "9s")["explanation"]["tip"]
        self.assertRegex(tip["follow"], r"切九索多 \d+ 枚进张")
        self.assertIn("现物二万能防下家", tip["lead"])
        b["discards"][1].append({"pai": "9s"})
        tip = explain_discard(b, "2m", "9s")["explanation"]["tip"]
        self.assertNotIn("尚未确认安全", tip["follow"])

    def test_suited_middle_tiles(self):
        b = board_for("2m 3m 5m 6m 4p 5p 6p 6p 7p 2s 3s 3s 5s 1s")
        tip = explain_discard(b, "1s", "3s")["explanation"]["tip"]
        self.assertIn("断幺九", tip["lead"])

    def test_open_dragon_triplet_does_not_require_riichi(self):
        b = board_for("1p 3p 5pr 6p 8p 9p 9p 8s 9s N C")
        b["melds"][0] = [{"type": "pon", "tiles": ["F"]*3}]
        tip = explain_discard(b, "C", "8s")["explanation"]["tip"]
        self.assertIn("发这组役牌", tip["follow"])
        self.assertNotIn("立直", tip["lead"] + tip["follow"])

    def test_risk_led_defense_against_open_melds_and_sibling_guards(self):
        from backend.analysis.public_context import open_meld_count, opponent_threats

        # 1 open + 1 ankan or 2 ankans must NOT count as 2 open melds
        self.assertEqual(open_meld_count([{"type": "ankan", "tiles": ["1m"] * 4},
                                          {"type": "ankan", "tiles": ["2m"] * 4}]), 0)
        self.assertEqual(open_meld_count([{"type": "kakan", "tiles": ["C"] * 4},
                                          {"type": "ankan", "tiles": ["2m"] * 4}]), 1)
        self.assertEqual(open_meld_count([{"type": "pon", "tiles": ["C"] * 3},
                                          {"type": "pon", "tiles": ["6p"] * 3}]), 2)

        # Reproduce 5p vs 4m hand: 4m 4p 4p 5p 7p 8p 123s 567s 88s with 2-meld kamicha
        b = board_for("4m 4p 4p 5p 7p 8p 1s 2s 3s 5s 6s 7s 8s 8s", seat="西", round_label="南2局")
        b["melds"][3] = [{"type": "pon", "tiles": ["C"] * 3}, {"type": "pon", "tiles": ["6p"] * 3}]
        b["discards"][3] = [{"pai": "W"}, {"pai": "8p"}, {"pai": "7p"}]
        self.assertEqual(opponent_threats(b), ([], [3]))

        ev = [
            dict(p_deal_in_now=0.005, teaching_axes=dict(speed=55, shape=40, win=50, value=30, control=45, safety=90)),
            dict(p_deal_in_now=0.100, teaching_axes=dict(speed=55, shape=40, win=50, value=30, control=45, safety=20)),
        ]
        exp = explain_discard(b, "5p", "4m", evidence=ev)["explanation"]
        self.assertEqual(exp["topic"], "押退判断")
        self.assertIsNone(exp["diagram"])
        self.assertEqual(exp["theme"], "迂回兜牌")
        self.assertEqual(exp["tip"]["lead"], "面对上家副露，切五筒在保一向听的同时更稳。")
        self.assertEqual(exp["points"], [
            dict(label="代价", tone="warn", text="同为一向听，切四万多 4 枚进张"),
            dict(label="风险", tone="warn", text="预计即铳率：切五筒约 0.5%，切四万约 10.0%"),
        ])
        self.assertIn("预计即铳率", exp["tip"]["follow"])
        self.assertLessEqual((exp["tip"]["lead"] + exp["tip"]["follow"]).count("。"), 2)

        # Without evidence: never hallucinate "想再配一对" when 2 pairs already exist, and never draw one-sided user diagram
        no_ev = explain_discard(b, "5p", "4m")["explanation"]
        self.assertNotIn("想再配一对", no_ev["tip"]["lead"] + no_ev["tip"]["follow"])
        self.assertNotIn("多-", no_ev["tip"]["follow"])
        self.assertIsNone(no_ev["diagram"])

        # Genbutsu against 2-meld opponent under risk-led evidence names 现物
        b_gen = board_for("4m 4p 4p 5p 7p 8p 1s 2s 3s 5s 6s 7s 8s 8s", seat="西", round_label="南2局")
        b_gen["melds"][3] = [{"type": "pon", "tiles": ["C"] * 3}, {"type": "pon", "tiles": ["6p"] * 3}]
        b_gen["discards"][3] = [{"pai": "5p"}, {"pai": "8p"}]
        exp_gen = explain_discard(b_gen, "5p", "4m", evidence=ev)["explanation"]
        self.assertEqual(exp_gen["topic"], "押退判断")
        self.assertIn("现物五筒能防上家副露", exp_gen["tip"]["lead"])

        # Contradiction guard: risk component high but AI p_deal_in_now is higher -> do NOT trigger defense tip
        ev_bad = [
            dict(p_deal_in_now=0.10, teaching_axes=dict(speed=55, shape=40, win=50, value=30, control=45, safety=20)),
            dict(p_deal_in_now=0.02, teaching_axes=dict(speed=55, shape=40, win=50, value=30, control=45, safety=90)),
        ]
        exp_bad = explain_discard(b, "5p", "4m", evidence=ev_bad)["explanation"]
        self.assertNotEqual(exp_bad["topic"], "押退判断")

        # Missing / NaN evidence must not crash or default to zero
        ev_nan = [dict(p_deal_in_now=float("nan")), dict(p_deal_in_now=0.1)]
        exp_nan = explain_discard(b, "5p", "4m", evidence=ev_nan)["explanation"]
        self.assertNotEqual(exp_nan["topic"], "押退判断")

    def test_cutting_dora_for_speed_puts_speed_as_lead_and_dora_as_cost(self):
        # Dora indicator 9p -> dora is 1p. AI cuts dora 1p (3-shanten, 70 tiles) over 6m (3-shanten, 66 tiles).
        b = board_for("2m 3m 3m 6m 1p 4p 5p 1s 1s 2s 7s 7s 8s 9s", seat="东", round_label="东4局")
        b["dora_markers"] = ["9p"]
        exp = explain_discard(b, "1p", "6m")["explanation"]
        self.assertEqual(exp["theme"], "牌效推进")
        self.assertIn("切一筒", exp["tip"]["lead"])
        self.assertNotIn("切六万比切一筒多留", exp["tip"]["lead"])
        self.assertTrue(any(p["label"] == "代价" and p["tone"] == "warn" and "宝牌" in p["text"]
                            for p in exp["points"]))

