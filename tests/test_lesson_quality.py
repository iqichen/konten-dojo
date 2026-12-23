"""Boundary checks without model inference or generated game state."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from backend.ai.satori_scoring import grade_q
from backend.analysis.rollout_driver import actor_lane
from backend.puzzle.lesson_quality import (actor_screen, is_counter_intuitive, level_fit_score, qualifies, ranked_unique,
                                           screen_topic, select_lesson)
from backend.teaching.decision_tip import outcome_points
from tests.lesson_fixtures import native_cut


def move(tile="1m", pt=0., risk=.01, win=.2, value=4000, called=0., kind="dahai"):
    return dict(mjai=dict(type=kind, pai=tile), relative_pt=pt, prob=.5,
                shanten=1, ukeire=12, axes=dict(speed=75, shape=70),
                p_deal_in_now=risk, conditional_loss=5000,
                opponents=[dict(relative="toimen", deal_in_prob=risk, cond_loss_points=5000)],
                attack=dict(total_win_prob=win, expected_win_points=value,
                            route_probs=dict(called=called, dama=win-called, riichi=0.)))


class LessonQuality(unittest.TestCase):
    def test_dominant_fold_keeps_rare_push_and_two_distinct_alternatives(self):
        board = dict(human_hand="1m 2m 3m 4m 5m".split(),
                     turn=7, oya=1, melds=[[], [{"type":"chi"}, {"type":"pon"}], [], []],
                     discards=[[], [{"pai":"1m"}], [], []])
        rows = [dict(move(tile, pt, risk), action_id=native_cut(tile)["action_id"], prob=p, policy_prob=p)
                for tile, pt, risk, p in (("1m", 0, 0, .999), ("2m", -.06, .02, .0005),
                                          ("3m", -.075, .03, .0003), ("4m", -.12, .12, .00001),
                                          ("5m", -.09, .03, .00019))]
        rows.insert(1, dict(rows[0], mjai=dict(rows[0]["mjai"], tsumogiri=True), prob=0))
        choices, score = actor_screen(rows, topic="safe_fold")
        self.assertEqual(len(choices), 5)
        self.assertIsNotNone(screen_topic("safe_fold", board, rows[0], choices, score))
        self.assertIsNone(screen_topic("safe_fold", board, rows[2], choices, score))
        for n in (2, 4, 0):
            topic, selected = select_lesson("genbutsu", "silver", board, rows, n)
            self.assertEqual(topic, "defense")
            self.assertEqual([r["mjai"]["pai"] for r in selected], ["1m","4m"] if n == 2 else ["1m","2m","3m","4m"])
        self.assertIsNone(select_lesson("safe_fold", "silver", board, rows[:4], 4))

    def test_actor_rule_screen_preserves_boundary_contrasts(self):
        a, b = move(), move("2m", -.05)
        rules = {"1m": dict(shanten=1, ukeire=10, ukeire_kinds=4),
                 "2m": dict(shanten=1, ukeire=14, ukeire_kinds=5)}
        with patch("backend.puzzle.lesson_quality.rule_candidates", return_value=rules):
            self.assertIsNone(screen_topic("efficiency", {}, a, [a,b], 1))
            rules["2m"]["ukeire"] = 13
            self.assertIs(screen_topic("efficiency", {}, a, [a,b], 1)[1], rules)

    def test_pt_grades_override_display(self):
        for loss, label in ((.014, "ok"), (.014001, "mid"), (.069999, "mid"), (.070, "bad")):
            self.assertEqual(grade_q(0, -2, -loss)[1], label)
        self.assertEqual(grade_q(0, -.25)[1], "ok")
        self.assertEqual(grade_q(0, -1.25)[1], "bad")

    def test_actor_merges_only_equivalent_cuts(self):
        rows = [dict(native_cut("5m", drawn=d), prob=.25) for d in (False, True)]
        self.assertFalse(actor_screen(rows)[0])
        grouped, score = actor_screen(rows + [dict(native_cut("5mr"), prob=.2),
                                              dict(native_cut("5m", reach=True), prob=.3)])
        self.assertEqual([r["prob"] for r in grouped], [.5, .3, .2])
        self.assertGreater(score, 0)
        self.assertEqual(rows[0]["prob"], .25)

    def test_topic_gates_and_ties(self):
        a, b = move(), move("2m", -.04)
        board = dict(human_hand=["1m", "2m"], turn=7, oya=1, melds=[[], [{"type":"chi"}, {"type":"pon"}], [], []],
                     discards=[[], [{"pai":"1m"}], [], []])
        south = dict(round_label="南4局", scores=[18000, 25000, 27000, 30000])
        high = dict(a, attack=dict(a["attack"], dama=[0, 0, .17, .03, 0, 0]))
        cases = [
            ("efficiency", {}, a, dict(b, ukeire=8, axes=dict(speed=63)), dict(b, ukeire=9)),
            ("genbutsu", board, a, move("2m", -.04, .07), move("2m", -.04, .069)),
            ("efficiency", {}, a, dict(b, axes=dict(shape=64)), dict(b, axes=dict(shape=65))),
            ("calls", {}, move(kind="none"), move(pt=-.04, kind="pon", win=.25, called=.02),
             move(pt=-.04, kind="pon", win=.25, called=.019)),
            ("riichi", {}, move(kind="reach"), move(pt=-.04, value=5500), move(pt=-.04, value=5499)),
            ("push_fold", board, a, move("2m", -.04, .035, .225), move("2m", -.04, .0349, .225)),
            ("no_genbutsu", dict(board, discards=[[], [], [], []]), a, move("2m", -.04, .04),
             dict(move("2m", -.04, .04), opponents=[])),
            ("speed_value", {}, a, move("2m", -.04, win=.22, value=3300),
             move("2m", -.04, win=.18, value=3300)),
            ("oras", south, high, b, high | {"relative_pt": -.04}),
        ]
        for topic, view, best, good, bad in cases:
            with self.subTest(topic=topic):
                self.assertTrue(qualifies(topic, view, best, good))
                self.assertFalse(qualifies(topic, view, best, bad))
                self.assertFalse(qualifies(topic, view, best, dict(good, relative_pt=0.)))

    def test_contested_shape_value_and_saturated_efficiency(self):
        a = dict(move(), action_id=0, policy_prob=.8, ukeire=20)
        b = dict(move("2m", -.041, value=3300), action_id=20, policy_prob=.2, ukeire=18)
        self.assertFalse(qualifies("shape_value", {}, a, b))
        fast = move("2m", -.041, win=.23, value=3300)
        self.assertTrue(qualifies("speed_value", {}, a, fast))
        self.assertFalse(qualifies("speed_value", {}, a, move("2m", -.041, win=.23, value=3301)))
        self.assertTrue(qualifies("speed_value", {"dora_tiles":["2m"]}, a, move("2m", -.041, value=3000)))
        rules = {"1m":dict(shanten=1, ukeire=20, ukeire_kinds=6),
                 "2m":dict(shanten=1, ukeire=16, ukeire_kinds=6)}
        with patch("backend.puzzle.lesson_quality.rule_candidates", return_value=rules):
            self.assertIsNotNone(screen_topic("basic_eff", {}, a, [a,b], 1))
            self.assertEqual(select_lesson("basic_eff", "silver", {}, [a,b], 2, rules=rules)[1], [a,b])
            rules["2m"]["ukeire"] = 17
            self.assertIsNotNone(screen_topic("basic_eff", {}, a, [a,b], 1))
            self.assertIsNone(select_lesson("basic_eff", "silver", {}, [a,b], 2, rules=rules))

    def test_room_windows_and_tightening_targets(self):
        menus = {"silver": (.068, .10, .16), "gold": (.035, .07, .115),
                 "jade": (.017, .04, .075), "throne": (.006, .02, .048)}
        for level, (target, third, fourth) in menus.items():
            rows = [dict(move(), policy_prob=.4), move("2m", -target),
                    move("3m", -third), move("4m", -fourth)]
            self.assertEqual(level_fit_score(level, "all", rows, None), 1)
            self.assertIsNotNone(level_fit_score(level, "all", rows[:2], None))
            rows[1]["relative_pt"] = -.0004
            self.assertIsNone(level_fit_score(level, "all", rows[:2], None, relaxed=True))
        for level in ("gold", "jade", "throne"):
            rows = [dict(move(), prob=.96), dict(move("2m", -.03), prob=.04)]
            self.assertFalse(actor_screen(rows, topic="push_fold", level=level)[0])

    def test_throne_uses_actual_weights_raw_policy_and_all_three_gaps(self):
        def score(second=.0005, third=.02, fourth=.048, raw=48, relaxed=False):
            rows = [dict(move(), raw_prob=raw), move("2m", -second),
                    move("3m", -third), move("4m", -fourth)]
            return level_fit_score("throne", "all", rows, None, relaxed=relaxed)

        self.assertIsNotNone(score())
        self.assertIsNone(score(raw=48.01))
        self.assertIsNone(score(third=.041))
        for fourth in (.089, 7, 20, float("inf")):
            self.assertIsNone(score(fourth=fourth))
        # All gaps inside strict bounds, but the favorite exceeds 40%.
        self.assertIsNone(score(.012, .035, .075))
        self.assertIsNone(score(.012, .035, .075, 54, relaxed=True))
        self.assertIsNotNone(score(raw=54, relaxed=True))
        self.assertIsNone(score(raw=54.01, relaxed=True))
        self.assertIsNone(score(.022, .052, .115, relaxed=True))
        self.assertIsNotNone(score(.0003, relaxed=True))

    def test_actor_preferences_reverse_between_silver_and_throne(self):
        def potential(level, probs):
            rows = [dict(move(f"{i}m"), prob=p) for i, p in enumerate(probs, 1)]
            return actor_screen(rows, topic="all", level=level)[1]
        clear, close = (.75, .15, .06, .04), (.30, .27, .23, .20)
        self.assertGreater(potential("silver", clear), potential("silver", close))
        self.assertLess(potential("throne", clear), potential("throne", close))

    def test_general_calls_and_duplicate_cuts_obey_choice_count(self):
        calls = [move(kind="none"), move(pt=-.035, kind="pon", win=.25, called=.03)]
        self.assertIsNone(select_lesson("all", "gold", {}, calls, 4))
        for count in (0, 2):
            self.assertEqual(select_lesson("all", "gold", {}, calls, count), ("all", calls))
            self.assertEqual(select_lesson("call", "gold", {}, calls, count), ("call", calls))
        reach = [move(kind="reach"), move(pt=-.035)]
        self.assertEqual(select_lesson("all", "gold", {}, reach, 0), ("all", reach))
        three = calls + [move(pt=-.12, kind="chi")]
        self.assertIsNone(select_lesson("all", "gold", {}, three, 4))
        self.assertEqual(select_lesson("call", "gold", {}, three, 4), ("call", three))
        rows = [move(), move("2m", -.035), move("3m", -.07)]
        self.assertIsNone(select_lesson("all", "gold", {}, rows + [dict(rows[1])], 4))
        rows.append(move("4m", -.115))
        for count in (0, 4):
            self.assertEqual(select_lesson("all", "gold", {}, rows, count), ("all", rows))

    def test_ranked_physical_variants_and_four_distinct_choices(self):
        for kind in ("dahai", "reach_dahai"):
            weak = dict(move("5p", -.06, kind=kind), q=-1., action_id=1)
            strong = dict(weak, relative_pt=-.02, q=-.35, action_id=2,
                          mjai=dict(weak["mjai"], tsumogiri=True))
            self.assertEqual(ranked_unique([weak, strong]), [strong])
            self.assertEqual(ranked_unique([dict(weak, relative_pt=None),
                                            dict(strong, relative_pt=None)])[0]["action_id"], 2)
        rows = [move(), move("2m", -.04), move("3m", -.09)]
        rules = {r["mjai"]["pai"]: dict(shanten=1, ukeire=12-i*4) for i,r in enumerate(rows)}
        duplicate = dict(rows[1], mjai=dict(rows[1]["mjai"], tsumogiri=True))
        self.assertIsNone(select_lesson("basic_eff", "silver", {}, rows+[duplicate], 4, rules=rules))

    def test_push_fold_needs_both_threat_and_live_trade(self):
        board = dict(turn=8, human_hand=["1m", "2m", "3m", "4m"], riichi_declared=[False, True, False, False],
                     discards=[[], [{"pai":"1m"}], [], []])
        rows = [move(), move("2m", -.015), move("3m", -.035), move("4m", -.06, .05, .25)]
        rules = {r["mjai"]["pai"]: dict(shanten=1, ukeire=12) for r in rows}
        self.assertIsNone(select_lesson("push_fold", "jade", board, rows, 4, rules=rules))
        rules["4m"]["ukeire"] = 20
        self.assertIsNone(select_lesson("push_fold", "silver", board, rows, 4, rules=rules))
        self.assertEqual(select_lesson("push_fold", "jade", board, rows, 4, rules=rules)[1], rows)
        board["riichi_declared"][1] = False
        self.assertIsNone(select_lesson("push_fold", "jade", board, rows, 4, rules=rules))

    def test_counter_requires_actual_maximum_and_reasonable_loss(self):
        rows = [dict(move(), policy_prob=.38), move("2m", -.006, .06),
                move("3m", -.025, .06), move("4m", -.048, .06)]
        rules = {r["mjai"]["pai"]: dict(shanten=1, ukeire=n) for r,n in zip(rows, (8,12,16,14))}
        self.assertTrue(is_counter_intuitive({}, rows, rules))
        self.assertFalse(is_counter_intuitive({}, [dict(r, p_deal_in_now=.01) for r in rows], rules))
        rules["4m"]["ukeire"] = 18
        rows[3]["relative_pt"] = -.070
        self.assertFalse(is_counter_intuitive({}, rows, rules))

    def test_throne_placement_relaxed_fine_rank_contrast(self):
        board = dict(round_label="南4局", scores=[30000, 34000, 20000, 16000])
        rows = [dict(move(), raw_prob=58), move("2m", -.008),
                move("3m", -.04), move("4m", -.22)]
        # Only the runner-up differs in probability of overtaking first.
        rows[1]["attack"]["dama"] = [0, 0, 0, .03, 0, 0]
        self.assertIsNone(select_lesson("placement", "throne", board, rows, 4))
        self.assertEqual(select_lesson("placement", "throne", board, rows, 4, relaxed=True),
                         ("placement", rows))
        self.assertIsNone(select_lesson("all", "throne", board, rows, 0, relaxed=True))
        rows[1]["attack"]["dama"][3] = .014
        self.assertIsNone(select_lesson("placement", "throne", board, rows, 4, relaxed=True))

    def test_placement_south_three_and_four_include_bonus(self):
        high = move()
        high["attack"]["dama"] = [0, 0, 0, .04, 0, 0]
        low = move("2m", -.035)
        board = dict(scores=[19000, 28200, 29000, 30000], kyotaku=1, honba=1)
        for label in ("南3局", "南三局", "南4局", "南四局"):
            board["round_label"] = label
            self.assertTrue(qualifies("placement", board, high, low))
            self.assertFalse(qualifies("placement", dict(board, honba=0), high, low))
        self.assertFalse(qualifies("placement", dict(board, round_label="南2局"), high, low))

    def test_defense_requires_a_safer_winner_and_attributed_threat(self):
        board = dict(human_hand=["1m", "2m"], turn=7, oya=1, melds=[[], [{"type":"chi"}, {"type":"pon"}], [], []],
                     discards=[[], [], [], []])
        for risk, loss in ((.04, 200), (.02, 400)):
            a = dict(move(risk=risk), defense={"joint_expected_loss":loss})
            b = move("2m", -.04)
            self.assertFalse(qualifies("defense", board, a, b))
            safe, dangerous = dict(b, relative_pt=0), dict(a, relative_pt=-.04)
            self.assertTrue(qualifies("defense", board, safe, dangerous))
            self.assertFalse(qualifies("defense", board, safe, dict(dangerous, opponents=[])))

    def test_first_qualifying_contrast_and_no_ties(self):
        a = dict(native_cut("1m", reach=True), **move(kind="reach"))
        b = dict(native_cut("2m"), **move("2m", -.04, value=6000))
        c = dict(native_cut("1m"), **move("1m", -.05, value=5500))
        rules = {"1m": dict(shanten=0), "2m": dict(shanten=0)}
        self.assertEqual(select_lesson("all", "gold", {}, [a,b,c], 2, rules=rules), ("all", [a,b]))
        self.assertEqual(select_lesson("riichi", "gold", {}, [a,b], 4, rules=rules), ("riichi", [a,b]))
        self.assertEqual(select_lesson("riichi", "gold", {}, [a,b,c], 2, rules=rules), ("riichi", [a,c]))
        self.assertIsNone(select_lesson("riichi", "gold", {}, [a, dict(c, relative_pt=-.01)], 2, rules=rules))

    def test_only_silver_fold_can_publish_a_runaway_favorite(self):
        a = dict(move(), action_id=0, policy_prob=.998)
        b = dict(move("2m", -.05, .11, .3), action_id=20, policy_prob=.002)
        board = dict(human_hand=["1m", "2m"], turn=7, oya=1, melds=[[], [{"type":"chi"}, {"type":"pon"}], [], []],
                     discards=[[], [{"pai":"1m"}], [], []])
        for stage, level in (("push_fold", "jade"), ("all", "jade"), ("safe_fold", "gold")):
            self.assertIsNone(select_lesson(stage, level, board, [a,b], 2))
        self.assertFalse(actor_screen([a,b], topic="push_fold")[0])
        self.assertTrue(actor_screen([a,b], topic="safe_fold")[0])
        self.assertFalse(actor_screen([a,b], topic="safe_fold", level="gold")[0])
        self.assertIsNotNone(select_lesson("safe_fold", "silver", board, [a,b], 2))

    def test_dominance_uses_combined_policy_not_display_weight(self):
        a = dict(move(), action_id=0, policy_prob=.60)
        drawn = dict(a, action_id=2, policy_prob=.39, mjai=dict(a["mjai"], tsumogiri=True))
        b = dict(move("2m", -.40, .11, .3), action_id=20, policy_prob=.01)
        rows = [a, drawn, b]
        self.assertFalse(actor_screen(rows, topic="push_fold")[0])
        self.assertIsNone(select_lesson("push_fold", "jade", {}, rows, 4))
        rows = [a, dict(drawn, policy_prob=.389), dict(b, policy_prob=.011)]
        self.assertFalse(actor_screen(rows, topic="push_fold", level="jade")[0])

    def test_shape_improvement_is_efficiency(self):
        board = {"human_hand": "9s 2p 2p 6s 1s 3p 4p 5p 6p 7p 2s 3s 4s E".split()}
        a = dict(move("9s"), action_id=0, ukeire=15, axes={"shape":80})
        b = dict(move("2p", -.05), action_id=20, ukeire=11, axes={"shape":60})
        rules = {r["mjai"]["pai"]:dict(shanten=1, ukeire=r["ukeire"]) for r in (a,b)}
        self.assertEqual(select_lesson("efficiency", "gold", board, [a,b], 2, rules=rules),
                         ("efficiency", [a,b]))
        self.assertIsNone(select_lesson("speed_value", "gold", board, [a,b], 2))

    def test_quiet_hand_omits_conditional_and_minor_ledger_noise(self):
        ledger = dict(attack_eff=0, attack_val=0, defense_eff=0, defense_val=0)
        a = dict(move(risk=.0001), ledger_vs_best=ledger)
        b = dict(move("2m", -.05, .0004), ledger_vs_best=dict(ledger, attack_eff=28, attack_val=-91))
        self.assertEqual(outcome_points([a,b]), [])
        self.assertEqual(outcome_points([dict(a, p_deal_in_now=.01), dict(b, p_deal_in_now=.01)]), [])

    def test_outcome_cannot_replace_structural_explanation(self):
        from backend.teaching.explanation_composer import compose
        facts = [dict(label="牌形", text="保留雀头"), dict(label="进张", text="多四枚")]
        card = dict(points=facts.copy(), tip={"follow":"保留雀头；多四枚。"})
        ledger = dict(attack_eff=0, attack_val=0, defense_eff=0, defense_val=0)
        pair = [dict(move(), ledger_vs_best=ledger),
                dict(move("2m", -.06, .09), ledger_vs_best=dict(ledger, attack_val=-300))]
        self.assertEqual(len(outcome_points(pair)), 2)
        with patch("backend.teaching.explanation_composer._compose", return_value=card):
            self.assertEqual(compose({}, {}, False, False, pair)["points"], facts)

    def test_reverse_ledger_and_seat(self):
        ledger = dict(attack_eff=0, attack_val=0, defense_eff=0, defense_val=0)
        a = dict(move(), ledger_vs_best=ledger)
        b = dict(move("2m", -.05, .05), ledger_vs_best=dict(ledger, attack_eff=250, defense_val=-250))
        self.assertFalse(qualifies("push_fold", {}, a, b))
        facts = outcome_points([a,b])
        self.assertIn("放铳均损", facts[0]["text"])
        self.assertIn("对家", facts[1]["text"])

    def test_forced_seats_advance_without_reading_menus(self):
        from backend.analysis.rollout_driver import advance_tables
        from unittest.mock import Mock
        lane = Mock(size=4)
        game = dict(done=False, cursor=0, pending={2: True},
                    env=SimpleNamespace(mjai_log=[{"type": "reach", "actor": 2}]),
                    obs_map={0: SimpleNamespace(legal_actions=lambda: [1]),
                             1: SimpleNamespace(legal_actions=lambda: [1,2]),
                             2: SimpleNamespace(legal_actions=lambda: [1,2])})
        advance_tables(lane, [game])
        lane.advance_menus.assert_called_once_with([game["env"].mjai_log]*4, requested={1})

    def test_reuse_successful_graph_only(self):
        model = SimpleNamespace(is_cuda=True)
        with patch("backend.analysis.rollout_driver.RolloutScheduler") as new:
            lane = new.return_value
            lane._closed, lane.size, lane.width = False, 0, 96
            for _ in range(2):
                with actor_lane(model) as leased:
                    self.assertIs(leased, lane)
            new.assert_called_once_with(model, max_batch=96)
            self.assertEqual(lane.begin_job.call_count, 2)
            self.assertEqual(lane.end_job.call_count, 2)
            with self.assertRaises(InterruptedError), actor_lane(model):
                raise InterruptedError()
            lane.release.assert_called_once()
