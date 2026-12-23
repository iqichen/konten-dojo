"""Synthetic decision and UI contracts. No weights, model calls or rollout workers."""
from types import SimpleNamespace
from threading import Condition
from unittest import TestCase
from unittest.mock import Mock, patch

from backend.ai.satori_actions import menu_label
from backend.ai.satori_state import TurnCounter, _Hand
from backend.analysis.rollout_driver import advance_tables
from backend.analysis.sim_turn import extract_turn_snapshot, run_paired_simulation
from backend.engine import board_utils
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.replay import review_paipu as review
from backend.teaching import live_coach, radar
from tests.lesson_fixtures import native_cut


class TurnTests(TestCase):
    def test_calls_and_replacement_draws(self):
        start = dict(type="start_kyoku", tehais=[["1m", "2m", "E", "E"] + ["3p"] * 4, [], [], []],
                     dora_marker="S", oya=0, bakaze="E", kyoku=1, honba=0, kyotaku=0, scores=[25000]*4)
        events = [start, dict(type="tsumo", actor=1, pai="P"),
                  dict(type="chi", actor=0, pai="3m", target=3, consumed=["1m", "2m"]),
                  dict(type="pon", actor=0, pai="E", target=2, consumed=["E", "E"]),
                  dict(type="tsumo", actor=0, pai="E"),
                  dict(type="kakan", actor=0, pai="E"),
                  dict(type="tsumo", actor=0, pai="4p"),
                  dict(type="ankan", actor=0, consumed=["3p"] * 4),
                  dict(type="tsumo", actor=0, pai="6p")]
        rd = dict(events=events, idx=1, label="东一", chang=0, oya=0, ben=0, liqibang=0,
                  scores_start=start["scores"])
        game = dict(rounds=[rd], pov_seat=0)
        hand = _Hand()
        for event, expected in zip(events, [0, 0, 1, 2, 3, 3, 3, 3, 3]):
            hand.update(event, 0)
            self.assertEqual(hand.turn, expected)
        with patch.object(board_utils, "seat_rules", return_value=([], False)):
            self.assertEqual(board_utils.rule_snapshot(SimpleNamespace(mjai_log=events), 0).at_turn, 3)
        for i, turn in [(2, 1), (3, 2), (4, 3), (6, 3), (8, 3)]:
            snap = extract_turn_snapshot(game, 1, event_index=i)
            self.assertEqual((snap["turn"], len(snap["events"])), (turn, i+1))
        self.assertEqual(extract_turn_snapshot(game, 1, 3)["event_index"], 4)
        self.assertEqual(extract_turn_snapshot(game, 1, event_index=7)["event_index"], 6)
        table = dict(env=SimpleNamespace(mjai_log=events), cursor=0, obs_map={}, done=False,
                     turn_counts=[TurnCounter() for _ in range(4)])
        lane = Mock(size=4)
        advance_tables(lane, [table])
        advance_tables(lane, [table])
        self.assertEqual([c.turn for c in table["turn_counts"]], [3, 1, 0, 0])
        counter = TurnCounter()
        counter.advance("daiminkan")
        self.assertEqual(counter.advance("tsumo"), 1)
        for n in [0, -1]:
            with self.assertRaisesRegex(ValueError, "trials"):
                run_paired_simulation(None, {}, [], trials=n)


class ScoringTests(TestCase):
    def test_ron_exclusion(self):
        def score(gap, trigger="dahai", decline=False):
            win = dict(type="hora", actor=0, target=1)
            events = [dict(type=trigger, actor=1, pai="5p"),
                      dict(type="tsumo", actor=2) if decline else win]
            rows = [dict(idx=43, action_id=269, q=0., relative_pt=0., label="荣和", mjai=win),
                    dict(idx=45, action_id=680, q=-gap*17.76, relative_pt=-gap,
                         label="过", mjai=dict(type="none"))]
            if gap < 0:
                rows.reverse()
                rows[0]["relative_pt"], rows[1]["relative_pt"] = 0., gap
            return review._score_decision(dict(events=events, idx=1), 0, 0, 4, dict(actions=rows))

        self.assertIsNone(score(.014001))
        self.assertEqual(score(.2, decline=True)["actual_idx"], 45)
        for trigger in ("ankan", "kakan"):
            self.assertEqual(score(.2, trigger)["actual_idx"], 43)
        for gap in (.014, .001, 0., -.1):
            self.assertEqual(score(gap)["actual_idx"], 43)

    def test_only_ambiguous_step_skipped_in_four_seat_batch(self):
        events, decisions = [], {s: [] for s in range(4)}
        for i, seat in enumerate([0, 0, 1, 2, 3]):
            decisions[seat].append(dict(metadata=dict(event=len(events)),
                                        actions=[native_cut("5p"), native_cut("5p", -2, drawn=True)]))
            events.extend([dict(type="tsumo", actor=seat, pai="5p"),
                           dict(type="dahai", actor=seat, pai="5p", **({"tsumogiri": True} if i else {}))])
        model = Mock()
        model.review_hanchan.return_value = decisions
        game = dict(rounds=[dict(idx=1, events=events)])
        with patch.object(review, "_summarize_game", lambda g, s, rounds: dict(rows=rounds[0])):
            results = review._evaluate_seats(game, range(4), model)
        self.assertEqual([len(r["rows"]) for r in results], [1]*4)
        self.assertEqual([len(r["unscored"]) for r in results], [1, 0, 0, 0])
        skipped, = results[0]["unscored"]
        self.assertEqual((skipped["turn"], skipped["ev_idx"]), (1, 1))
        self.assertIn("无法匹配", skipped["reason"])
        row, = results[0]["rows"]
        self.assertEqual((row["turn"], row["actual_label"], row["best_label"]),
                         (2, "切五筒（摸切）", "切五筒（手切）"))
        model.review_hanchan.side_effect = ValueError("fatal")
        with self.assertRaisesRegex(ValueError, "fatal"):
            review._evaluate_seats(game, range(4), model)


class TeachingTests(TestCase):
    def test_same_tile_origins(self):
        for reach in [False, True]:
            pair = [native_cut("5p", reach=reach, drawn=d) for d in (False, True)]
            prefix = "立直·切" if reach else "切"
            self.assertEqual([menu_label(a, pair) for a in pair],
                             [prefix + "五筒（手切）", prefix + "五筒（摸切）"])
        moves = [native_cut("5p"), native_cut("5p", -2, drawn=True), native_cut("6p", -3)]
        view = dict(human_hand=["5p", "6p"], dora_tiles=[])
        with (patch.object(live_coach, "reconstruct_kyoku_state", return_value=view),
              patch.object(live_coach, "rotate_kyoku_state", return_value=view),
              patch.object(live_coach, "build_teaching_axes", return_value=dict(shanten=1, ukeire=4)),
              patch.object(live_coach, "explain_discard") as explain):
            explain.return_value = dict(ai_shanten=1, ai_ukeire=4, user_shanten=1, user_ukeire=2,
                                        explanation=dict(topic="牌效", tip=dict(lead="", follow=""),
                                                         diagram=None, public=dict(defense={})))
            for i in (0, 1):
                note = live_coach.live_feedback([], 0, 1, [], None, moves, actual_id=moves[i]["action_id"])
                self.assertEqual(note["other"]["pai"], "5p" if i else "6p")
            explain.assert_called_once()
            self.assertEqual(explain.call_args.args[1:], ("5p", "6p"))
            self.assertIn("对手", note["plan"])
            self.assertIsNone(note["diagram"])

    def test_shape_is_shared_but_risk_is_action_local(self):
        shapes = {}
        info = {"5p": dict(shanten=1, ukeire=10, ukeire_kinds=3)}
        with patch.object(radar, "compute_discard_comparison", return_value={}) as compare:
            for i, action in enumerate([native_cut("5p"), native_cut("5p", drawn=True),
                                        native_cut("5p", reach=True)]):
                action["p_deal_in_now"] = i / 10
                result = radar.build_teaching_axes(dict(human_hand=["5p"]), action, info, shapes)
                self.assertEqual(result["p_deal_in_now"], i / 10)
            compare.assert_called_once()

    def test_prefetch_lease_is_per_page(self):
        bank = PuzzleBank.__new__(PuzzleBank)
        bank._worker_cv, bank._prefetch_clients, bank._prefetch_target = Condition(), None, None
        bank.start_worker = Mock()
        with patch("backend.puzzle.puzzle_gen.time.monotonic", return_value=0) as now:
            bank.set_prefetch(True, "a")
            bank.set_prefetch(True, "b")
            bank.set_prefetch(False, "a")
            self.assertTrue(bank._prefetch_enabled)
            now.return_value = 76
            self.assertFalse(bank._prefetch_enabled)
