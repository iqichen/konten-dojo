"""Synthetic decision and UI contracts. No weights, model calls or rollout workers."""
from types import SimpleNamespace
from threading import Condition
from unittest import TestCase
from unittest.mock import Mock, patch

import riichienv

from backend.ai.satori_actions import menu_label
from backend.ai.satori_engine import DIFFICULTY_PRESETS, _choose
from backend.ai.satori_state import TurnCounter, _Hand
from backend.analysis.rollout_driver import advance_tables
from backend.analysis.sim_turn import extract_turn_snapshot, run_paired_simulation
from backend.engine import board_utils
from backend.engine.session import GameSession
from backend.puzzle import puzzle_gen
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.replay.majsoul_bridge import build_majsoul_replay_spec
from backend.replay import review_paipu as review
from backend.teaching import live_coach, radar
from tests.lesson_fixtures import native_cut


class LiveBotTests(TestCase):
    def setUp(self):
        s = self.session = GameSession.__new__(GameSession)
        s.human_seat = 0
        s.difficulties = ["human", "expert", "master", "saint"]
        s.model = Mock()
        s.model.evaluate_state.return_value = dict(chosen=native_cut("1m"))
        s._round_eval = s._make_empty_round_eval()
        s._match_eval = [dict(play=[], luck=[]) for _ in range(4)]
        s._bot_reach = {}
        s._step_id = s.kyoku_start_idx = 0
        s._synced_step = [-1] * 4
        s.states = [Mock() for _ in range(4)]
        s.env = SimpleNamespace(hands=[[], [0, 4, 8], [], []], mjai_log=[])
        self.legal = [SimpleNamespace(action_type=riichienv.ActionType.DISCARD, tile=t) for t in (0, 4, 8)]
        self.obs = SimpleNamespace(legal_actions=lambda: self.legal, new_events=lambda: [{"type": "tsumo"}])

    def test_calibrated_tiers_and_greedy_max(self):
        self.assertEqual(list(DIFFICULTY_PRESETS), ["konten_max", "konten", "saint", "master", "expert"])
        self.assertEqual([tuple(p[k] for k in ("epsilon", "temp", "top_p", "fast_prob"))
                          for p in DIFFICULTY_PRESETS.values()],
                         [(0, .15, 1, 0), (.55, 2.5, .90, 0), (.70, 3.4, .92, 0),
                          (.80, 4.6, .94, .25), (.88, 6.2, .96, .55)])
        rows = [native_cut("1m"), native_cut("2m")]
        self.assertIs(_choose(rows, "konten_max", None), rows[0])

    def test_exponential_score(self):
        self.assertIsNone(board_utils.compute_play_score(0, 0))
        self.assertEqual(board_utils.compute_play_score(0, 1), 97)
        self.assertEqual(board_utils.compute_play_score(1.17, 1), 66)
        self.assertEqual(board_utils.compute_play_score(2.42, 1), 44)
        self.assertEqual(board_utils.compute_play_score(100, 1), 0)

    def test_fast_then_actor_only_and_human_coaching(self):
        s = self.session
        snap = dict(riichi_declared=[False]*4, melds=[[dict(type="ankan"), dict(type="pon")], [], [], []])
        shapes = [dict(shanten=2, ukeire=50), dict(shanten=1, ukeire=6), dict(shanten=1, ukeire=8)]
        with (patch("backend.engine.session.random.random", return_value=.3),
              patch("riichienv.calculate_shanten", return_value=1) as shanten,
              patch("backend.engine.session.reconstruct_kyoku_state", return_value=snap),
              patch("backend.engine.session.rotate_kyoku_state", return_value={}),
              patch("backend.engine.session.compute_discard_ukeire", side_effect=shapes)):
            s._sync_player(1, self.obs)
            self.assertIs(s._bot_action(1, self.obs), self.legal[2])
            s.model.evaluate_state.assert_not_called()
            s.states[1].update_events.assert_called_once_with(
                self.obs.new_events(), encode_last=False, need_outcome=False, sequence=0)
            self.assertIsNone(s._fast_discard(2, self.legal))
            self.assertIsNone(s._fast_discard(1, self.legal + [SimpleNamespace(action_type=riichienv.ActionType.RIICHI)]))
            shanten.return_value = 0
            self.assertIsNone(s._fast_discard(1, self.legal))
            shanten.return_value = 1
            snap["melds"][0].append(dict(type="chi"))
            self.assertIsNone(s._fast_discard(1, self.legal))
            snap["melds"][0].clear()
            snap["riichi_declared"][3] = True
            s._step_id += 1
            s._sync_player(1, self.obs)
            self.assertIs(s._bot_action(1, self.obs), self.legal[0])
            s.model.evaluate_state.assert_called_once_with(s.states[1], 1, "expert", need_outcome=False)
            self.assertEqual(s.states[1].update_events.call_count, 2)
            s._sync_player(0, self.obs)
            self.assertTrue(s.states[0].update_events.call_args.kwargs["need_outcome"])

    def test_adapter_without_review_uses_available_scores(self):
        s = self.session
        rows = [native_cut("1m"), native_cut("2m", -.8)]
        s.model = SimpleNamespace(evaluate_state=Mock(return_value=dict(chosen=rows[0])))
        self.assertIs(s._bot_action(3, self.obs), self.legal[0])
        self.assertEqual(s._round_eval["decisions"][3], 0)
        s.model.evaluate_state.return_value.update(actions=rows, best_q=0.)
        self.assertIs(s._bot_action(3, self.obs), self.legal[0])
        self.assertEqual(s._round_eval["decisions"][3], 1)

    def test_round_review_only_batches_bots(self):
        s = self.session
        s.human_seat = 2
        s._round_eval["decisions"][2] = 3
        s._round_eval["weight_sum"][2] = 1
        events = [dict(type="tsumo", actor=0, pai="1m"),
                  dict(type="dahai", actor=0, pai="2m", tsumogiri=False)]
        rows = [native_cut("1m"), native_cut("2m", -.8)]
        s.model.review_hanchan.return_value = {0: [dict(metadata=dict(event=0), actions=rows)], 1: [], 3: []}
        luck = dict(score=50, tag="", init_shanten=2, luck_factors={}, luck_summary="")
        with (patch("backend.engine.session.compute_kyoku_luck", return_value=luck),
              patch("backend.engine.session.round_lesson", return_value=None)):
            ratings = s._compute_round_ratings(events, {}, [], [0]*4)
        s.model.review_hanchan.assert_called_once_with(events, seats=(0, 1, 3), need_outcome=True)
        self.assertEqual(ratings["decisions"], [3, 0, 1, 0])
        w = board_utils.menu_weight(rows)
        self.assertEqual(ratings["play_scores"], [97, None, board_utils.compute_play_score(.8*w, w), None])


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


class ReplayApiTests(TestCase):
    def test_stale_actions_and_import_cannot_change_current_session(self):
        from backend.api import server
        current = Mock(_match_uid="current", _state_version=4)
        current.get_ui_state.return_value = dict(session_id="current", rev=4)
        with patch.object(server, "_session", current):
            for sid, rev in (("old", 4), ("current", 3)):
                req = server.ActionReq(action_idx=0, session_id=sid, rev=rev)
                for call in (server.api_action, server.api_step_bot, server.api_undo):
                    self.assertEqual(call(req), dict(session_id="current", rev=4, stale=True))
                self.assertTrue(server._replace_session(Mock(), {}, req)["stale"])
                self.assertIs(server.get_session(), current)
            current.apply_human_action.assert_not_called()
            current.step_one_bot.assert_not_called()
            current.undo_last_human_action.assert_not_called()
            server.api_undo()
            current.undo_last_human_action.assert_called_once()

    def test_archive_failure_preserves_temporary_review_only(self):
        from backend.api import server
        with (patch.object(server, "load_paipu_bytes", return_value=dict(source="tenhou")),
              patch.object(server, "_cache_paipu_game", return_value="temporary"),
              patch.object(server, "get_puzzle_bank"), patch.object(server.SatoriModel, "get"),
              patch.object(server, "evaluate_all_seats", return_value=dict(seats=[])),
              patch.object(server.paipu_store, "archive_majsoul", side_effect=OSError("disk full"))):
            result, entry = server._review_and_archive_paipu(b"test")
        self.assertIsNone(entry)
        self.assertEqual(result["paipu_id"], "temporary")
        self.assertIsNone(result["archived_id"])
        self.assertFalse(result["archive_ok"])
        self.assertEqual(result["archive_error"], "disk full")


class ScoringTests(TestCase):
    def test_weighted_live_and_review_scores(self):
        session = GameSession.__new__(GameSession)
        session.human_seat = 0
        session._match_eval = [dict(play=[], luck=[]) for _ in range(4)]
        luck = dict(score=50, tag="", init_shanten=2, luck_factors={}, luck_summary="")
        scores = [25000] * 4
        game = dict(source="dojo", room="", players=list("ABCD"), final_scores=scores, rounds=[])
        reports, live = [], []
        for idx, losses in enumerate(([.8], [], [0.] * 8)):
            rd = dict(idx=idx, label=str(idx), scores_start=scores, deltas=[0]*4, hora_info=[],
                      events=[dict(type="tsumo", actor=1, pai="1m"),
                              dict(type="dahai", actor=1, pai="2m", tsumogiri=False)])
            game["rounds"].append(rd)
            session._round_eval = session._make_empty_round_eval()
            decisions = []
            for loss in losses:
                rows = [native_cut("1m"), native_cut("2m", -loss)]
                result = dict(actions=rows, best_q=0., num_legal=2)
                session._record_eval(1, result, rows[1])
                decisions.append(review._score_decision(rd, 0, 1, 1, result))
            reports.append(decisions)
            with (patch("backend.engine.session.compute_kyoku_luck", return_value=luck),
                  patch("backend.engine.session.round_lesson", return_value=None)):
                live.append(session._compute_round_ratings([], {}, [], [0]*4)["play_scores"][1])
        with (patch.object(review, "compute_kyoku_luck", return_value=luck),
              patch.object(review, "aggregate_game_luck", return_value=luck)):
            report = review._summarize_game(game, 1, reports)
        self.assertIsNone(live[1])
        self.assertEqual(live, [r["play_score"] for r in report["rounds"]])
        self.assertEqual(report["overall_play"], board_utils.aggregate_play_score(session._match_eval[1]["play"]))
        self.assertNotEqual(report["overall_play"], round((live[0] + live[2]) / 2))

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
            result = dict(actions=rows, best_q=rows[0]["q"], num_legal=2)
            scored = review._score_decision(dict(events=events, idx=1), 0, 0, 4, result)
            session = GameSession.__new__(GameSession)
            session.env = SimpleNamespace(mjai_log=events[:1])
            session.human_seat = 1
            session._round_eval = session._make_empty_round_eval()
            choice = next(r for r in rows if r["idx"] == (45 if decline else 43))
            session._record_eval(0, result, choice)
            self.assertEqual(session._round_eval["decisions"][0], int(scored is not None))
            return scored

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
    def test_replay_menu_retains_weaker_native_origin(self):
        bank = PuzzleBank.__new__(PuzzleBank)
        bank.model = Mock(tag="test")
        bank._store_job_meta = Mock()
        for drawn in (False, True):
            best = native_cut("5p", drawn=not drawn)
            actual = native_cut("5p", -2., drawn=drawn)
            other = native_cut("6p", -.1)
            rows = [best, other, actual]
            with (patch.object(puzzle_gen, "count_visible_tiles", return_value=[]),
                  patch.object(puzzle_gen, "discard_maps", return_value=({"5p": {}, "6p": {}}, {})),
                  patch.object(puzzle_gen, "puzzle_trigger_cue", return_value=None),
                  patch.object(puzzle_gen, "is_counter_intuitive", return_value=False),
                  patch.object(puzzle_gen, "build_teaching_axes",
                               side_effect=lambda b, c, *args: dict(action_id=c["action_id"]))):
                puzzle, _ = bank._finalize_puzzle_obj(
                    stage="all", turn=1, shanten=1, waits=[], at_furiten=False, state=None,
                    board=dict(human_hand=["5p", "6p"]), all_cands=rows, selected=rows[:2],
                    num_choices=2, env_snap=None, kyoku_events=[], pov_seat=0, replay_info={},
                    imported=True, must_include_id=actual["action_id"])
            self.assertEqual([o["action_id"] for o in puzzle["options"]], [r["action_id"] for r in rows])
            picked, = [o for o in puzzle["options"] if o["is_actual"]]
            self.assertEqual(picked["native_mjai"]["tsumogiri"], drawn)

    def test_tenhou_east_takeover(self):
        hands = " ".join(f'hai{s}="{",".join(str(i) for i in range(s, 52, 4))}"' for s in range(4))
        raw = (f'<mjloggm><GO type="161"/><INIT seed="0,0,0,1,2,54" oya="0" '
               f'ten="250,250,250,250" {hands}/><T53/></mjloggm>').encode()
        game = review.load_paipu_bytes(raw)
        self.assertFalse(game["is_hanchan"])
        self.assertTrue(review.load_paipu_bytes(raw.replace(b"161", b"169"))["is_hanchan"])
        spec = build_majsoul_replay_spec(game, round_idx=1, ev_idx=2, pov_seat=0)
        self.assertEqual(spec["game_mode"], "4p-red-east")
        self.assertFalse(spec["meta"]["is_hanchan"])
        self.assertEqual(spec["meta"]["source"], "tenhou")
        self.assertEqual(spec["meta"]["wall_provenance"], "reconstructed")
        self.assertEqual(sorted(spec["init_state"]["wall"]), list(range(136)))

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
