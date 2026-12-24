"""Synthetic outcome heads and pre-action views only. No model evaluation."""
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from threading import Lock

from backend.ai.satori_identity import MODEL_TAG
from backend.ai.satori_scoring import build_table_danger
from backend.api.schemas import ExplainCallReq, ExplainDiffReq
from backend.engine.session import GameSession
from backend.engine.seat_history import public_history
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.replay.paipu_store import _compact_seats
from backend.teaching.discard_explanation import explain_discard
from backend.teaching.live_calls import call_feedback
from backend.teaching.live_coach import live_feedback
from backend.teaching.native_evidence import native_contrast
from backend.teaching.round_lesson import record_choice, round_lesson
from tests.lesson_fixtures import example, native_cut
from tests.test_dama_evidence import board_for


def move(tile, pt=0., risk=.01, value=4000, win=.2, **ledger):
    parts = dict(attack_eff=0, attack_val=0, defense_eff=0, defense_val=0)
    parts.update(ledger)
    routes = dict(riichi=win/2, dama=win/4, called=win/4)
    attack = dict(total_win_prob=win, expected_win_points=value, mangan_plus_prob=.1,
                  route_probs=routes, **{k: [p/6]*6 for k, p in routes.items()})
    return dict(native_cut(tile, pt*17.76), relative_pt=pt, ledger_vs_best=parts, attack=attack,
                p_deal_in_now=risk, conditional_loss=5500, radar_v=3)


class TableDangerTests(TestCase):
    @staticmethod
    def decision():
        threats = [dict(relative=r) for r in ("shimocha", "toimen", "kamicha")]
        rows = [dict(joint_deal_in_prob=0, opponents=[dict(t, deal_in_prob=0) for t in threats])
                for _ in range(37)]
        for row, p in zip(rows, [.02999, .03, .07999, .08, .14999, .15]):
            row["joint_deal_in_prob"] = p
        rows[0]["joint_deal_in_prob"] = .9
        rows[0]["calibrated_deal_in_prob"] = .02999
        for o, p in zip(rows[1]["opponents"], [.0049, .005, .02]):
            o.update(deal_in_prob=p, cond_loss_points=6800.4)
        for o, p in zip(rows[8]["opponents"], [0, .139, .52]):
            o["deal_in_prob"] = p
        return dict(defense=rows, opponent_threats=threats, actions=[])

    def test_thresholds_and_relative_seats(self):
        decision = self.decision()
        danger = build_table_danger(decision)
        self.assertEqual({k: v["tier"] for k, v in danger["tiles"].items()},
                         {"2m": "mid", "3m": "mid", "4m": "hi", "5m": "hi", "6m": "max"})
        self.assertEqual(danger["tiles"]["2m"]["opponents"], [
            dict(relative="kamicha", p=.02, loss=6800), dict(relative="toimen", p=.005, loss=6800)])
        self.assertIsNone(danger["seats"][0])
        self.assertEqual([(s["meter"], s["level"]) for s in danger["seats"][1:]],
                         [(1, "low"), (16, "low"), (49, "mid")])
        decision["defense"] = decision["defense"][:34]
        hand = build_table_danger(decision, [False, True], ["5mr", "5m"])
        self.assertEqual(set(hand["tiles"]), {"5mr", "5m"})
        self.assertEqual(hand["seats"][1]["meter"], 68)
        self.assertEqual(hand["seats"][1]["level"], "hi")
        self.assertIsNone(build_table_danger(dict(decision, defense=None)))
        self.assertIsNone(build_table_danger(dict(decision, opponent_threats=None)))

    def test_opening_ui_defers_evaluation_until_live_choice(self):
        with (patch("backend.engine.session.SatoriModel.get") as get_model,
              patch("backend.engine.session.PlayerState") as player):
            player.return_value.configure_mock(last_decision=None, at_turn=1, at_furiten=False,
                                               self_riichi_accepted=False)
            evaluate = get_model.return_value.evaluate_state
            evaluate.return_value = self.decision()
            session = GameSession(seed=3104, human_seat=2, init_state={"oya": 2})
            first = session.get_ui_state()
            self.assertIsNone(first["table_danger"])
            self.assertEqual(session.get_ui_state()["table_danger"], first["table_danger"])
            get_model.assert_not_called()
            player.assert_not_called()
            session._sync_player(2, session.obs_map[2])
            session._refresh_table_danger(first, forced=False)
            self.assertIsNotNone(session._table_danger)
            legal = session.obs_map[2].legal_actions()
            chosen = legal[next(a["idx"] for a in first["legal_actions"] if a["kind"] == "discard")]
            with (patch("backend.engine.session.selected_row", return_value={"action_id": 1}),
                  patch.object(session, "_record_eval") as record,
                  patch("backend.engine.session.live_feedback", return_value=None),
                  patch("backend.engine.session.record_choice", return_value=None)):
                session._review_human_choice(legal, chosen)
            record.assert_called_once_with(2, evaluate.return_value, {"action_id": 1})
            evaluate.assert_called_once_with(session.states[2], 2)
            session._step_env({2: chosen})
            self.assertIsNone(session._human_eval_cache)


class NativeTeachingTests(TestCase):
    def setUp(self):
        self.board = board_for("4m 4p 4p 5p 7p 8p 1s 2s 3s 5s 6s 7s 8s 8s")

    def explanation(self, a, b):
        return explain_discard(self.board, a["pai"], b["pai"], evidence=[a, b],
                               details=False)["explanation"]

    def test_short_fact_labels_keep_full_metrics(self):
        a = move("5p", win=.3)
        a["attack"]["mangan_plus_prob"] = .2
        b = move("4m", risk=.04, attack_val=-150)
        facts = native_contrast([a, b], "甲", "乙")["facts"]
        self.assertIn(("满贯", "满贯以上概率从10.0%升到20.0%"), facts)
        for label, text in facts:
            self.assertEqual(len(label), 2, text)

    def test_defense_outweighs_four_tiles_and_lower_value(self):
        a = move("5p", value=3000)
        b = move("4m", -.035, .1, attack_eff=100, attack_val=60, defense_eff=-350, defense_val=20)
        b["opponents"] = [dict(relative="toimen", deal_in_prob=.08, cond_loss_points=6000)]
        exp = self.explanation(a, b)
        for fact in ("少 4 枚进张", "10.0%降到1.0%", "防守挽回约 330 点", "0.035 pt", "对家"):
            self.assertIn(fact, exp["summary"])
        self.assertEqual(exp["native_comparison"]["attack"], -160)
        self.assertNotRegex(str(exp["tip"]), "牌效更好|断幺|混一色|Q")

    def test_value_and_close_alternatives(self):
        exp = self.explanation(move("5p", value=5800), move("4m", -.014, attack_val=-350))
        for fact in ("两手都可行", "0.014 pt", "少 4 枚进张", "+1800 点"):
            self.assertIn(fact, exp["summary"])
        self.assertNotRegex(exp["summary"], "失误|恶手|牌效更好")
        self.assertFalse(native_contrast([move("5p"), move("4m", -.0141)], "甲", "乙")["close"])

    def test_close_trade_and_route_only_advantage(self):
        a, b = move("5p", win=.22), move("4m", -.006, value=5100)
        text = self.explanation(a, b)["summary"]
        self.assertIn("切五筒略偏和率", text)
        self.assertIn("切四万略偏打点", text)
        a, b = move("5p"), move("4m", -.03)
        a["attack"]["route_probs"].update(riichi=.16, dama=.02, called=.02)
        self.assertIn("立直和牌概率", self.explanation(a, b)["summary"])

    def test_unsupported_yaku_and_reversed_ledger(self):
        self.board = board_for("2m 3m 5m 6m 4p 5p 6p 6p 7p 2s 3s 3s 5s 1s")
        exp = self.explanation(move("1s", -.02, value=2900, attack_eff=-20),
                               move("3s", -.055, value=5200, attack_eff=-180))
        self.assertNotIn("断幺九", str(exp["tip"]))
        self.assertEqual(exp["native_comparison"]["components"]["attack_eff"], 160)
        self.assertIn("0.035 pt", exp["summary"])

    def test_riichi_dama_same_or_different_cut(self):
        view = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 6s W W")
        for tile in ("6s", "3s"):
            result = explain_discard(view, "6s", tile, ai_reach=True, details=False,
                                     evidence=[move("6s", value=6500), move(tile, -.04)])
            exp = result["explanation"]
            self.assertEqual(exp["topic"], "立直抉择")
            self.assertIn("立直", exp["summary"])
            self.assertIn("默听", exp["summary"])

    def test_red_and_two_indicators(self):
        self.board["human_hand"] = "4m 4p 4p 5pr 7p 8p 1s 2s 3s 5s 6s 7s 8s 8s".split()
        self.board["dora_markers"] = ["4p", "4p"]
        exp = self.explanation(move("5pr"), move("4m", -.04))
        self.assertEqual(exp["public"]["dora"]["ai_lost"], 3)

    def test_open_wait_diagram_and_native_summary(self):
        self.board = board_for("2m 3m 4m 6s 7s 8s E E 8p 8p N")
        self.board["melds"][0] = [dict(type="chi", tiles=["1p", "2p", "3p"])]
        exp = self.explanation(move("N", win=.3), move("2m", -.05, value=6000))
        self.assertEqual(exp["diagram"]["rows"][0]["no_yaku_waits"], ["8p"])
        self.assertEqual(exp["evidence"][0]["no_yaku_waits"], ["8p"])
        self.assertIn("八筒通常无役", exp["summary"])

    def test_call_pass_route(self):
        view = board_for("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P")
        pon = dict(move("P", win=.3), mjai_type="pon", consumed=["P", "P"])
        passed = dict(move("P", -.05, value=6000), mjai_type="none", consumed=[])
        note = call_feedback(view, pon, passed, passed)
        for fact in ("副露和牌概率", "和牌率", "和牌均点", "跳过"):
            self.assertIn(fact, note[1])

    def test_puzzle_call_evidence_and_player_selection(self):
        from backend.api.server import api_puzzle_explain_call

        view = board_for("1m 3m 5m 8m 2p 4p 6p 2s 3s 4s 8s P P")
        pon = dict(action_id=631, mjai_type="pon", pai="P", consumed=["P", "P"])
        passed = dict(action_id=680, mjai_type="none", pai=None, consumed=[])
        rows = [{**move("P", win=.3), **pon}, {**move("P", -.05, value=6000), **passed}]
        req = ExplainCallReq(board=view, first=pon, other=passed, model_tag=MODEL_TAG,
                             evidence=rows, picked_action_id=680)
        with patch("backend.api.server.call_feedback", wraps=call_feedback) as feedback:
            tip = api_puzzle_explain_call(req)["call"]["tip"]
            _, first, other, pick = feedback.call_args.args
            self.assertIs(pick, other)
            for side, row in zip((first, other), rows):
                for key in ("attack", "ledger_vs_best", "relative_pt"):
                    self.assertEqual(side[key], row[key])
            self.assertIn("副露和牌概率", tip["lead"])
            self.assertTrue(tip["follow"].startswith("跳过"))
            req.evidence.reverse()
            api_puzzle_explain_call(req)
            self.assertNotIn("attack", feedback.call_args.args[1])

    def test_puzzle_cache_and_request_round_trip(self):
        rows = [move("5p"), move("4m", -.01)]
        cache = {r["pai"]: dict(shanten=1, ukeire=10, ukeire_kinds=3) for r in rows}
        with patch("backend.teaching.radar.compute_discard_comparison",
                   return_value=dict(tenpai_compare=dict(ai_avg_waits=6.2))):
            options = PuzzleBank.__new__(PuzzleBank)._build_options(rows, self.board, 0., cache, [])
        req = ExplainDiffReq(board=self.board, ai_pai="5p", user_pai="4m", teachingEvidence=options)
        exp = self.explanation(*req.evidence)
        for row, original in zip(exp["evidence"], rows):
            self.assertEqual(row["avg_tenpai_waits"], 6.2)
            for route in ("riichi", "dama", "called"):
                self.assertEqual(row["attack"][route], original["attack"][route])

    def test_midhand_error_survives_later_choices_with_full_evidence(self):
        events, seat, options = example("paired-eight")
        best, actual = move(options[0]["pai"]), move(options[1]["pai"], -.12)
        rows = [best, actual]
        result = dict(actions=rows, best_action_id=best["action_id"])
        error = record_choice(len(events), 4, actual, result)
        later = [record_choice(len(events), n, best, result) for n in range(5, 14)]
        for cached in (False, True):
            if cached:
                note = live_feedback(events, seat, 4, [], None, rows, actual_id=actual["action_id"])
                self.assertIsNotNone(note)
                error = record_choice(len(events), 4, actual, result, note)
            lesson = round_lesson(events, seat, [*later, error])
            self.assertEqual(lesson["turn"], 4)
            for role, row in (("best", best), ("actual", actual)):
                side = lesson[role]
                for key in ("relative_pt", "attack", "ledger_vs_best", "p_deal_in_now", "conditional_loss"):
                    self.assertEqual(side[key], row[key])
                self.assertTrue({"teaching_axes", "ukeire", "ukeire_kinds", "shanten", "avg_tenpai_waits"} <= side.keys())

    def test_compact_bad_keeps_native_loss(self):
        bad = dict(ev_idx=5, relative_pt=-.09125, q_loss=1.62)
        seat = dict(rounds=[dict(bad_moves=[bad])])
        saved = _compact_seats([seat], MODEL_TAG)[0]["bads"][0]
        self.assertEqual((saved["relative_pt"], saved["model_tag"], saved["q_loss"]), (-.09125, MODEL_TAG, 1.62))

    def test_settlement_rollout_uses_selected_prefix(self):
        events, seat, options = example("paired-eight")
        rows = [move(options[0]["pai"]), move(options[1]["pai"], -.12)]
        early = live_feedback(events, seat, 4, [], None, rows, actual_id=rows[1]["action_id"])
        selected = dict(early, event_end=len(events), best=early["other"], actual=early["pick"])
        log = events + [dict(type="dahai", actor=seat, pai=rows[1]["pai"], tsumogiri=False),
                        dict(type="ryukyoku")]
        session = GameSession.__new__(GameSession)
        session.lock, session.human_seat = Lock(), seat
        session.model = SimpleNamespace(tag=MODEL_TAG)
        session.env = SimpleNamespace(mjai_log=log, done=lambda: False)
        session.kyoku_start_idx, session.mjai_cursor = 0, len(log)-1
        session._round_flags = dict(riichi=False, call=False)
        session._round_eval = session._make_empty_round_eval()
        session._round_eval.update(feedback=dict(early, turn=9), feedback_history=log[:-1])
        with patch.object(session, "_compute_round_ratings", return_value=dict(lesson=selected)):
            self.assertTrue(session._process_new_log_events())
        summary = session.pending_round_summary
        final = summary["final_decision"]
        self.assertEqual(final, summary["ratings"]["lesson"])
        self.assertEqual(final["turn"], 4)
        history, _, actions = session.live_public_inputs(final["puzzle_id"], 500, None, rows[1]["action_id"])
        self.assertEqual(history, public_history(events, seat))
        self.assertEqual([a["action_id"] for a in actions], [r["action_id"] for r in rows])
