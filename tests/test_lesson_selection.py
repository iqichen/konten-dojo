"""Self-contained examples. No checkpoint, service, opponent hands or rollout."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from copy import deepcopy
from threading import Event
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

from backend.api.schemas import PuzzleReq
from backend.puzzle.lesson_selection import LEVELS, lesson_choices
from backend.puzzle.puzzle_gen import SatoriModel, PuzzleBank, PuzzleSuperseded
from tests.lesson_fixtures import native_cut


HAND = "1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 6s E E".split()


def snapshot(gap, *, turn=6, stage="efficiency"):
    actions = [
        dict(native_cut(p, q, drawn=p == "E"), prob=prob)
        for p, q, prob in [
            ("6s", 0, 48), ("3s", -gap, 26), ("4s", -1, 16), ("E", -1.2, 10)
        ]
    ]
    return dict(stage=stage, turn=turn, shanten=1, waits=[], at_furiten=False,
                board={"human_hand": HAND.copy(), "discards": [[], [], [], []]}, valid_cands=actions,
                env_snap=None, state=SimpleNamespace(waits=[False]*34, at_furiten=False),
                kyoku_events=[
                    dict(type="start_kyoku", bakaze="E", kyoku=1, oya=0, honba=0, kyotaku=0,
                         scores=[25000]*4, dora_marker="N", tehais=[HAND[:-1]] + [["?"]*13 for _ in range(3)]),
                    dict(type="tsumo", actor=0, pai=HAND[-1])],
                pov_seat=0, replay={})


class LessonSelection(unittest.TestCase):
    def setUp(self):
        def evaluate_history(events, seat):
            picked, = (item for item in self.samples if item not in self.bank.pool["efficiency"])
            self.assertEqual((events, seat), (picked["kyoku_events"], picked["pov_seat"]))
            return {"candidates": deepcopy(picked["valid_cands"])}

        model = SimpleNamespace(tag="test", hw_profile={"batch_rounds": 4}, evaluate_history=evaluate_history)
        with patch.object(SatoriModel, "get", return_value=model):
            self.bank = PuzzleBank()

    def test_padded_outcomes_decode_last_real_frame_and_keep_input_order(self):
        import numpy as np

        class Buffer(np.ndarray):
            def to(self, *args, **kwargs):
                return self

            def cpu(self):
                return self

            def numpy(self):
                return np.asarray(self)

        torch = SimpleNamespace(int16=np.int16, uint8=np.uint8, inference_mode=nullcontext,
                                empty=lambda shape, dtype, **kw: np.empty(shape, dtype).view(Buffer),
                                stack=lambda rows: np.stack(rows).view(Buffer))

        def project(events, seat, bot):
            return [[(i, SimpleNamespace(cells=i+10*seat, mask=0)) for i in events]]

        def forward(cells, masks, need_outcome):
            self.assertTrue(need_outcome)
            self.assertEqual(cells.shape, (2, 3, 39, 72))
            self.assertEqual(masks[0, 2, 683], 1)
            self.assertEqual(cells[0, 2, 0, 0], -1)
            return {"test": cells[:, :, 0, 0]}

        engine = SimpleNamespace(_project=project, model=SimpleNamespace(forward_sequence=forward),
                                 _decode_hand=lambda rows, out, seat, bot, h: [(seat, rows[0][0], out["test"][0])])
        model = SimpleNamespace(is_cuda=True, engine=engine, bot="C", _check=lambda: None,
                                _infer_lock=nullcontext(), _encode_pool=SimpleNamespace(map=map))
        with patch.dict("sys.modules", torch=torch), patch("backend.ai.satori_engine._budget", return_value=nullcontext()), \
                patch("backend.ai.satori_engine.normalize_decision", side_effect=lambda x: x):
            result = SatoriModel.evaluate_puzzle_batch(model, [([0,1], 2), ([], 0), ([0,1,2], 1)])
        self.assertEqual(result, [(2, 1, 21), None, (1, 2, 12)])

    def test_directed_actor_waits_for_target_and_keeps_multiple_snapshots(self):
        from backend.puzzle import puzzle_gen
        self.bank.model._encode_pool = SimpleNamespace(map=map)
        snap = snapshot(.7)
        env = SimpleNamespace(round_wind=0, kyoku_idx=0, honba=0, discards=[[], [], [], []],
                              melds=[[]]*4, riichi_declared=[False]*4, mjai_log=snap["kyoku_events"],
                              done=lambda: False, needs_initialize_next_round=False, clone=Mock(side_effect=object))

        def step(item):
            env.discards[0].append({})
            env.mjai_log.extend([dict(type="dahai", actor=0, pai="E", tsumogiri=True),
                                 dict(type="tsumo", actor=0, pai="E")])

        obs = SimpleNamespace(legal_actions=lambda: snap["valid_cands"])
        lane = SimpleNamespace(size=4, advance_menus=Mock(return_value=[snap["valid_cands"], [], [], []]))
        with (patch.object(self.bank, "_deal_round", return_value=(1, env, {0: obs})),
              patch.object(self.bank, "_sample_target_turn", return_value=8),
              patch.object(self.bank, "_classify_scenarios", return_value=("efficiency", ["efficiency"], 1)),
              patch.object(puzzle_gen, "actor_lane", return_value=nullcontext(lane)),
              patch.object(puzzle_gen, "table_actions", return_value={}),
              patch.object(puzzle_gen, "step_table", side_effect=step),
              patch.object(puzzle_gen, "screen_topic", return_value=(1., {}))):
            found = self.bank._rollout_batch_rounds("efficiency", 1)
        self.assertEqual([item["turn"] for _, item in found], [7, 8, 9])
        self.assertEqual(env.clone.call_count, 3)

    def test_tick_preemption_keeps_first_snapshot(self):
        from backend.puzzle import puzzle_gen
        item = snapshot(.07)
        env = SimpleNamespace(round_wind=0, kyoku_idx=0, honba=0, melds=[[]]*4,
                              riichi_declared=[False]*4, mjai_log=item["kyoku_events"], clone=Mock())
        def advance(lane, rounds):
            rounds[0]["turn_counts"] = [SimpleNamespace(turn=6)] * 4
            return [item["valid_cands"], [], [], []]
        with (patch.object(self.bank, "_deal_round", return_value=(1, env, {0: object()})),
              patch.object(self.bank, "_sample_target_turn", return_value=6),
              patch.object(puzzle_gen, "actor_lane", return_value=nullcontext(SimpleNamespace(size=4))),
              patch.object(puzzle_gen, "advance_tables", side_effect=advance) as tick,
              patch.object(puzzle_gen, "table_actions", return_value={}),
              patch.object(self.bank, "_classify_scenarios", return_value=("efficiency", ["all", "efficiency"], 1)),
              patch.object(puzzle_gen, "screen_topic", return_value=(1., {}))):
            self.bank._batch_rounds = 1
            self.assertIsNone(self.bank._build_one_puzzle("efficiency", 4, lambda: env.clone.called))
            tick.assert_called_once()
            self.assertIs(self.bank.pool["all"][0], self.bank.pool["efficiency"][0])
            self.assertEqual(self.bank.pool["all"][0]["turn"], 6)

    def test_pool_rechecks_topic_window_before_potential(self):
        bounds = {"all": (4,15), "efficiency": (4,10), "speed_value": (5,12),
                  "push_fold": (6,15), "defense": (6,16),
                  "placement": (5,14), "riichi": (5,15), "call": (4,13)}
        for topic, (lo, hi) in bounds.items():
            self.assertEqual(list(self.bank.SCENARIO_TURN_POOL[topic]), list(range(lo, hi+1)))
            self.assertFalse(self.bank._in_window(topic, 3, 1))
        for topic in ("all", "efficiency", "speed_value", "placement", "push_fold"):
            self.assertFalse(self.bank._in_window(topic, 8, 4))
        for topic in ("defense", "placement"):
            early = dict(snapshot(.4, turn=3, stage=topic), potential=1.)
            early["board"]["round_label"] = "南4局"
            self.bank.pool[topic] = [early]
            self.assertIsNone(self.bank._pop_matching(topic, 4, 8))
        near = dict(snapshot(.5, turn=8), potential=.01)
        self.bank.pool["efficiency"] = [near, dict(snapshot(.5, turn=7), potential=.99),
                                        dict(snapshot(.5, turn=8), shanten=0, potential=1.)]
        self.assertIs(self.bank._pop_matching("efficiency", 4, 8), near)

    @staticmethod
    def scored(gap, seed):
        item = dict(snapshot(.7), replay={"seed":seed}, potential=seed, screened_for="efficiency")
        item["rule_cache"] = {}
        for i, (row, loss) in enumerate(zip(item["valid_cands"], (0, gap, .09, .16))):
            row.update(relative_pt=-loss, q=-loss * 17.763, p_deal_in_now=.01, axes={"shape": 70},
                       attack=dict(total_win_prob=.2, expected_win_points=4000))
            item["rule_cache"][row["pai"]] = dict(shanten=1, ukeire=20 if i != 3 else 10)
        return item

    def test_one_outcome_batch_supplies_multiple_distinct_lessons(self):
        pool = [self.scored(gap, i) for i,gap in enumerate((.07, .06, .05, .04), 1)]
        self.bank.pool["efficiency"] = pool.copy()
        self.bank.model.is_cuda = True
        score = Mock(return_value=[{"candidates":s["valid_cands"]} for s in reversed(pool)])
        self.bank.model.evaluate_puzzle_batch = score
        for seed in (1, 2, 3, 4):
            picked, _ = self.bank._find_lesson("efficiency", "silver", 4, 6, None)
            self.assertEqual(picked["replay"]["seed"], seed)
            self.assertIs(picked["outcome_rows"], picked["valid_cands"])
        score.assert_called_once()
        self.assertEqual(len(score.call_args.args[0]), 4)

    def test_outcome_selected_before_publication(self):
        item = self.scored(.07, 1)
        self.samples = [item]
        self.bank.pool["efficiency"] = [item]
        with (patch.object(self.bank, "_sample_target_turn", return_value=6),
              patch.object(self.bank, "_rollout_batch_rounds") as generate):
            puzzle, meta = self.bank._build_one_puzzle("efficiency", 4, level="silver")
        self.assertEqual(puzzle["lesson_topic"], "efficiency")
        self.assertEqual((puzzle["hidden_hands"], puzzle["ron_tiles"]), ({}, []))
        self.assertEqual(len(puzzle["all_legal"]), 4)
        self.assertEqual(puzzle["options"], meta["ranked"])
        self.assertEqual([o["rank"] for o in puzzle["options"]], [1,2,3,4])
        self.assertEqual(puzzle["contrast_action_id"], puzzle["options"][3]["action_id"])
        for a,b in zip(puzzle["options"], puzzle["options"][1:]):
            self.assertGreater(a["q"], b["q"])
            self.assertGreater(a["relative_pt"], b["relative_pt"])
        generate.assert_not_called()

    def test_general_room_ignores_topics_and_uses_best_fit_across_turns(self):
        near, best = self.scored(.05, 1), self.scored(.035, 2)
        for item in (near, best):
            item.update(stage="all", tags=["all"], outcome_rows=item["valid_cands"])
            item["rule_cache"].clear()
        best.update(turn=15, shanten=3)
        self.bank.pool["all"] = [near, best]
        with (patch.object(self.bank, "_sample_target_turn", return_value=6),
              patch("backend.puzzle.lesson_quality.qualifies", side_effect=AssertionError("topic gate")),
              patch.object(self.bank, "_rollout_batch_rounds") as generate):
            puzzle, _ = self.bank._build_one_puzzle("all", 4, level="gold")
        generate.assert_not_called()
        self.assertEqual(puzzle["replay"]["seed"], 2)
        self.assertEqual((puzzle["stage"], puzzle["stage_cn"], puzzle["lesson_topic"]),
                         ("all", "综合演练", "all"))
        self.assertEqual(puzzle["num_choices"], 4)
        self.assertEqual(sorted(o["letter"] for o in puzzle["options"]), list("ABCD"))
        self.assertEqual(puzzle["contrast_action_id"], puzzle["ranked"][1]["action_id"])
        self.assertTrue(puzzle["ranked"][1]["is_contrast"])
        self.assertTrue(puzzle["practice_goal"])

    def test_general_pool_rejects_short_calls_before_outcome(self):
        item = snapshot(.4, stage="call")
        item["valid_cands"] = [dict(mjai={"type": kind}) for kind in ("pon", "none")]
        self.bank.pool["all"] = [item]
        self.assertIsNone(self.bank._pop_matching("all", 4, level="gold"))
        self.assertIs(self.bank._pop_matching("all", 0, level="gold"), item)
        self.bank.pool["all"] = [item]
        self.assertIs(self.bank._pop_matching("all", 2, level="gold"), item)

    def test_relaxed_candidate_survives_failed_strict_batches(self):
        item = self.scored(.030, 1)
        self.samples = [item]
        self.bank.pool["efficiency"] = [item]
        with patch.object(self.bank, "_rollout_batch_rounds", return_value=[]) as generate:
            puzzle, _ = self.bank._build_one_puzzle("efficiency", 4, level="silver")
        self.assertEqual(generate.call_count, 2)
        self.assertEqual(puzzle["lesson_topic"], "efficiency")

    def test_jade_push_fold_can_recover_on_last_batch(self):
        item = self.scored(.029, 42)
        item.update(turn=10, stage="defense", tags=["all", "defense", "push_fold"])
        item["board"].update(riichi_declared=[False, True, False, False],
                             discards=[[], [{"pai": "E"}], [], []])
        rows = item["valid_cands"]
        rows[0].update(p_deal_in_now=.06)
        rows[0]["attack"]["total_win_prob"] = .30
        item["outcome_rows"] = rows
        batches = [[] for _ in range(7)] + [[(item["tags"], item)]]
        with patch.object(self.bank, "_rollout_batch_rounds", side_effect=batches) as generate:
            puzzle, _ = self.bank._build_one_puzzle("push_fold", 4, level="jade")
        self.assertEqual(generate.call_count, 8)
        self.assertEqual(puzzle["lesson_topic"], "push_fold")
        self.assertEqual(puzzle["contrast_action_id"], rows[3]["action_id"])

    def test_offered_actions_preserve_the_topic_and_original_candidates(self):
        calls = [dict(mjai={"type": kind}) for kind in ("chi", "pon", "none")]
        self.assertEqual(lesson_choices("call", 2, {}, calls), [calls[0], calls[2]])
        actions = snapshot(.4)["valid_cands"]
        board = dict(human_hand=HAND, riichi_declared=[False, True, False, False],
                     discards=[[], [{"pai": "4s"}], [], []])
        before = deepcopy(actions)
        for stage in ("defense", "push_fold"):
            self.assertEqual(lesson_choices(stage, 2, board, actions), [actions[0], actions[2]])
        self.assertEqual(actions, before)

    def test_legacy_requests_normalize_before_prefetch(self):
        self.assertEqual(PuzzleReq().level, "gold")
        with patch.object(self.bank, "start_worker"), patch.object(
                self.bank, "_build_one_puzzle", return_value=({}, {})) as build:
            for old, topic, room, stage in (("guided", "early", "silver", "efficiency"),
                                             ("standard", "efficiency", "gold", "efficiency"),
                                             ("standard", "mid", "gold", "all"),
                                             ("challenge", "late", "jade", "defense")):
                req = PuzzleReq(level=old, stage=topic)
                self.bank.get_puzzle(req.stage, req.num_choices, req.level)
                build.assert_called_with(stage, 4, level=room, cancel_check=ANY)

    def test_bounded_search_rejects_missing_outcome_without_borrowing_other_topics(self):
        short = snapshot(.25)
        short["valid_cands"] = short["valid_cands"][:2]
        self.bank.pool["all"] = [snapshot(.8)]
        self.samples = [short]
        self.bank.pool["efficiency"] = [short]
        with patch.object(self.bank, "_rollout_batch_rounds", return_value=[]) as generate:
            with self.assertRaises(RuntimeError):
                self.bank._build_one_puzzle("efficiency", 4, level="silver")
            self.assertEqual(generate.call_count, 8)
            self.assertEqual(len(self.bank.pool["all"]), 1)
            self.assertIsNone(self.bank._pop_matching("efficiency", 4, 6))

    def test_pop_purges_same_kyoku_seed_across_buckets(self):
        s1a = dict(snapshot(.4), turn=6, replay={"seed": 111})
        s1b = dict(snapshot(.4), turn=7, replay={"seed": 111})
        s2 = dict(snapshot(.4), turn=8, replay={"seed": 222})
        self.bank.pool["all"] = [s1a, s1b, s2]
        self.bank.pool["efficiency"] = [s1b, s2]
        first = self.bank._pop_matching("all", 4, target_turn=6, level="gold")
        self.assertEqual(first["replay"]["seed"], 111)
        self.bank._purge_seed(111)
        # Same kyoku seed must be purged from every bucket and blocked from re-serving.
        self.assertEqual([x["replay"]["seed"] for x in self.bank.pool["all"]], [222])
        self.assertEqual([x["replay"]["seed"] for x in self.bank.pool["efficiency"]], [222])
        self.bank.pool["all"].append(dict(snapshot(.4), turn=6, replay={"seed": 111}))
        second = self.bank._pop_matching("all", 4, target_turn=6, level="gold")
        self.assertEqual(second["replay"]["seed"], 222)

    def test_prefetch_updates_target_and_preserves_zero(self):
        with patch.object(self.bank, "start_worker"):
            self.bank.set_prefetch(True, "a", stage="all_last", num_choices=0, level="throne")
            self.assertEqual(self.bank._prefetch_target, ("placement", 0, "throne"))
            self.bank.set_prefetch(True, "a", stage="call")
            self.assertEqual(self.bank._prefetch_target, ("call", 0, "throne"))
            self.bank.set_prefetch(True, "a", level="guided", num_choices=2)
            self.assertEqual(self.bank._prefetch_target, ("call", 2, "silver"))

    def test_preempted_rollout_keeps_partial_batch_without_scoring(self):
        item = self.scored(.07, 1)
        def partial(**kwargs):
            self.bank._pause_bg += 1
            self.assertTrue(kwargs["cancel_check"]())
            return [(["all", "efficiency"], item)]
        with patch.object(self.bank, "_rollout_batch_rounds", side_effect=partial) as rollout, \
                patch.object(self.bank.model, "evaluate_history") as evaluate:
            self.assertIsNone(self.bank._build_one_puzzle("all", 4, lambda: bool(self.bank._pause_bg)))
            self.assertEqual(rollout.call_count, 1)
            evaluate.assert_not_called()
            for topic in ("all", "efficiency"):
                self.assertIs(self.bank.pool[topic][0], item)

    def test_scoring_preemption_restores_pending_and_completed_rows(self):
        items = [self.scored(.07, seed) for seed in (1, 2)]
        self.bank.pool["efficiency"] = items.copy()
        def score(*args):
            self.bank._pause_bg += 1
            return {"candidates": items[1]["valid_cands"]}
        self.bank.model.evaluate_history = Mock(side_effect=score)
        self.assertIsNone(self.bank._find_lesson("efficiency", "silver", 4, 6, lambda: bool(self.bank._pause_bg)))
        self.bank.model.evaluate_history.assert_called_once()
        self.assertCountEqual(self.bank.pool["efficiency"], items)
        self.assertIs(items[1]["outcome_rows"], items[1]["valid_cands"])

    def test_warmup_only_attempts_one_batch_and_respects_foreground(self):
        with patch.object(self.bank, "_rollout_batch_rounds", return_value=[]) as rollout:
            self.bank.warmup()
            self.assertFalse(self.bank._prefetch_active)
            with self.bank.pause_background():
                self.bank.warmup()
            rollout.assert_called_once()
            self.assertEqual(rollout.call_args.kwargs["target_stage"], "all")

    def test_superseded_foreground_releases_lane_and_skips_stale_waiter(self):
        bank = self.bank
        started = Event()
        release = Event()

        def build(stage, count, cancel_check, level):
            if stage == "all":
                started.set()
                with bank._worker_cv:
                    self.assertTrue(bank._worker_cv.wait_for(cancel_check, 2))
                self.assertTrue(release.wait(2))
                return None
            self.assertFalse(cancel_check())
            return {"stage": stage}, {}

        with (patch.object(bank, "start_worker"),
              patch.object(bank, "_build_one_puzzle", side_effect=build) as generate,
              ThreadPoolExecutor(3) as threads):
            first = threads.submit(bank.get_puzzle)
            self.assertTrue(started.wait(2))
            queued = threads.submit(bank.get_puzzle, "call")
            with bank._worker_cv:
                self.assertTrue(bank._worker_cv.wait_for(lambda: bank._request_epoch == 2, 2))
            latest = threads.submit(bank.get_puzzle, "defense")
            with bank._worker_cv:
                self.assertTrue(bank._worker_cv.wait_for(lambda: bank._request_epoch == 3, 2))
            release.set()
            for old in (first, queued):
                with self.assertRaises(PuzzleSuperseded):
                    old.result(2)
            self.assertEqual(latest.result(2), {"stage": "defense"})
            self.assertEqual(generate.call_count, 2)
        self.assertFalse(bank._ready)
        self.assertFalse(bank._request_lock.locked())
        self.assertEqual(bank._pause_bg, 0)

    def test_ready_hit_interrupts_foreground_and_api_returns_499(self):
        from backend.api import server
        bank = self.bank
        started = Event()
        bank._enqueue(("all", 4, "jade"), {"puzzle_id": "ready"})

        def interrupted(stage, count, cancel_check, level):
            started.set()
            with bank._worker_cv:
                self.assertTrue(bank._worker_cv.wait_for(cancel_check, 2))
            raise InterruptedError

        with (patch.object(server, "get_puzzle_bank", return_value=bank),
              patch.object(bank, "start_worker"),
              patch.object(bank, "_build_one_puzzle", side_effect=interrupted),
              ThreadPoolExecutor(1) as threads):
            first = threads.submit(server.api_puzzle, PuzzleReq())
            self.assertTrue(started.wait(2))
            self.assertEqual(bank.get_puzzle(level="jade")["puzzle_id"], "ready")
            with self.assertRaises(server.HTTPException) as error:
                first.result(2)
            self.assertEqual(error.exception.status_code, 499)
        self.assertFalse(bank._ready)

    def test_new_request_interrupts_promoted_warmup_without_publishing_stale_result(self):
        started = Event()
        promoted = Event()

        def build(stage, count, cancelled=None, level=None, **kwargs):
            if cancelled is None:
                return {"puzzle_id": "second"}, {}
            started.set()
            self.assertTrue(kwargs["generation"].promoted.wait(2))
            promoted.set()
            with self.bank._worker_cv:
                self.assertTrue(self.bank._worker_cv.wait_for(cancelled, 2))
            # Even a late completed result must not enter the ready queue.
            return {"puzzle_id": "first"}, {}

        with (patch.object(self.bank, "start_worker"),
              patch.object(self.bank, "_build_one_puzzle", side_effect=build) as generate,
              ThreadPoolExecutor(3) as threads):
            warm = threads.submit(self.bank.warmup)
            self.assertTrue(started.wait(2))
            first = threads.submit(self.bank.get_puzzle)
            self.assertTrue(promoted.wait(2))
            latest = threads.submit(self.bank.get_puzzle, "defense")
            warm.result(2)
            with self.assertRaises(PuzzleSuperseded):
                first.result(2)
            self.assertEqual(latest.result(2)["puzzle_id"], "second")
            self.assertEqual(generate.call_count, 2)
        self.assertFalse(self.bank._ready)
        self.assertFalse(self.bank._inflight)
        self.assertEqual(self.bank._pause_bg, 0)

    def test_promoted_warmup_continues_past_first_batch(self):
        started = Event()
        item = self.scored(.035, 98)
        item.update(stage="all", outcome_rows=item["valid_cands"])

        def rollout(**kwargs):
            if not started.is_set():
                task = self.bank._inflight[self.bank.DEFAULT_KEY]
                started.set()
                self.assertTrue(task.promoted.wait(2))
                self.assertFalse(kwargs["cancel_check"]())
                return []
            return [(["all"], item)]

        with (patch.object(self.bank, "start_worker"),
              patch.object(self.bank, "_sample_target_turn", return_value=6) as target,
              patch.object(self.bank, "_rollout_batch_rounds", side_effect=rollout) as simulate,
              ThreadPoolExecutor(2) as threads):
            warm = threads.submit(self.bank.warmup)
            self.assertTrue(started.wait(2))
            request = threads.submit(self.bank.get_puzzle)
            warm.result(2)
            self.assertEqual(request.result(2)["replay"]["seed"], 98)
            target.assert_called_once()
            self.assertEqual(simulate.call_count, 2)

    def test_other_room_interrupts_warmup_and_keeps_snapshots(self):
        started = Event()
        item = self.scored(.07, 20)
        item.update(outcome_rows=item["valid_cands"])

        def rollout(**kwargs):
            started.set()
            with self.bank._worker_cv:
                self.assertTrue(self.bank._worker_cv.wait_for(kwargs["cancel_check"], 2))
            return [(["all", "efficiency"], item)]

        with (patch.object(self.bank, "start_worker"),
              patch.object(self.bank, "_sample_target_turn", return_value=6),
              patch.object(self.bank, "_rollout_batch_rounds", side_effect=rollout) as simulate,
              ThreadPoolExecutor(2) as threads):
            warm = threads.submit(self.bank.warmup)
            self.assertTrue(started.wait(2))
            request = threads.submit(self.bank.get_puzzle, "efficiency", 4, "silver")
            warm.result(2)
            self.assertEqual(request.result(2)["replay"]["seed"], 20)
            simulate.assert_called_once()
        self.assertFalse(self.bank._inflight)
        self.assertFalse(self.bank.pool["all"])

    def test_failed_warmup_releases_waiter_and_allows_retry(self):
        started = Event()

        def build(stage, count, cancelled=None, level=None, **kwargs):
            if cancelled is None:
                return {"puzzle_id": "retry"}, {}
            started.set()
            self.assertTrue(kwargs["generation"].promoted.wait(2))
            raise ValueError("warmup failure")

        with (patch.object(self.bank, "start_worker"),
              patch.object(self.bank, "_build_one_puzzle", side_effect=build),
              ThreadPoolExecutor(2) as threads):
            warm = threads.submit(self.bank.warmup)
            self.assertTrue(started.wait(2))
            request = threads.submit(self.bank.get_puzzle)
            with self.assertRaisesRegex(ValueError, "warmup failure"):
                warm.result(2)
            self.assertEqual(request.result(2)["puzzle_id"], "retry")
        self.assertFalse(self.bank._inflight)
        self.assertFalse(self.bank._prefetch_active)
        self.assertEqual(self.bank._pause_bg, 0)

    def test_prefetch_handoff_preserves_running_job(self):
        bank = self.bank
        bank._prefetch_target = ("efficiency", 4, "silver")
        started = Event()
        finish = bank._finish_generation

        def build(stage, count, cancelled, level, *, generation):
            started.set()
            self.assertTrue(generation.promoted.wait(2))
            self.assertFalse(cancelled())
            return {"puzzle_id": "prefetched"}, {}

        def finish_once(key, puzzle):
            finish(key, puzzle)
            raise StopIteration  # exit the worker loop without leaving a daemon

        with (patch.object(bank, "start_worker"),
              patch.object(bank, "_finish_generation", side_effect=finish_once),
              patch.object(bank, "_build_one_puzzle", side_effect=build) as generate,
              ThreadPoolExecutor(2) as threads):
            worker = threads.submit(bank._worker_loop)
            self.assertTrue(started.wait(2))
            request = threads.submit(bank.get_puzzle, "efficiency", 4, "silver")
            with self.assertRaises(StopIteration):
                worker.result(2)
            self.assertEqual(request.result(2)["puzzle_id"], "prefetched")
            generate.assert_called_once()
        self.assertFalse(bank._inflight)
        self.assertFalse(bank._ready)

    def test_promoted_miss_does_not_repeat_entire_budget(self):
        bank = self.bank
        started = Event()

        def empty(**kwargs):
            task = bank._inflight[bank.DEFAULT_KEY]
            started.set()
            self.assertTrue(task.promoted.wait(2))
            return []

        with (patch.object(bank, "start_worker"),
              patch.object(bank, "_rollout_batch_rounds", side_effect=empty) as simulate,
              ThreadPoolExecutor(2) as threads):
            warm = threads.submit(bank.warmup)
            self.assertTrue(started.wait(2))
            request = threads.submit(bank.get_puzzle)
            warm.result(2)
            with self.assertRaisesRegex(RuntimeError, bank.NO_LESSON):
                request.result(2)
            self.assertEqual(simulate.call_count, bank.MAX_BATCHES)
        self.assertFalse(bank._inflight)
        self.assertEqual(bank._pause_bg, 0)

    def test_live_tick_scores_four_and_keeps_unseen_seeds(self):
        from backend.puzzle import puzzle_gen as gen
        bank = self.bank
        bank._recent_seeds.append(99)
        seeds = [99, 1, 2, 3, 4, 5, 1]
        bank._batch_rounds = len(seeds)
        sample = self.scored(.07, 1)
        bank.model.is_cuda = True

        def score(inputs):
            self.assertFalse(bank.lock.locked())
            self.assertEqual(len(inputs), 4)
            return [{"candidates": sample["valid_cands"]}] * 4

        bank.model.evaluate_puzzle_batch = Mock(side_effect=score)
        env = SimpleNamespace(round_wind=0, kyoku_idx=0, honba=0, melds=[[]]*4,
                              riichi_declared=[False]*4, mjai_log=sample["kyoku_events"],
                              clone=lambda: SimpleNamespace(hands=[HAND]))

        def advance(lane, rounds):
            for r in rounds:
                r["turn_counts"] = [SimpleNamespace(turn=6)] * 4
            return [sample["valid_cands"], [], [], []] * len(rounds)

        with (patch.object(bank, "_deal_round", side_effect=[(s, env, {0: object()}) for s in seeds]),
              patch.object(bank, "_sample_target_turn", return_value=6),
              patch.object(bank, "_classify_scenarios", return_value=("efficiency", ["efficiency", "all"], 1)),
              patch.object(gen, "actor_lane", return_value=nullcontext(SimpleNamespace(size=len(seeds)*4))),
              patch.object(gen, "advance_tables", side_effect=advance) as tick,
              patch.object(gen, "table_actions", return_value={}),
              patch.object(gen, "screen_topic", return_value=(1., sample["rule_cache"])),
              patch.object(gen, "rule_snapshot", return_value=sample["state"]),
              patch.object(gen, "compute_hand_shanten_waits", return_value=(1, [])),
              patch.object(gen, "compute_ron_tiles", return_value=[]),
              patch.object(gen, "extract_hidden_hands", return_value={})):
            puzzle, _ = bank._build_one_puzzle("efficiency", 4, level="silver")
        tick.assert_called_once()
        bank.model.evaluate_puzzle_batch.assert_called_once()
        self.assertEqual(puzzle["replay"]["seed"], 1)
        for topic in ("all", "efficiency"):
            remaining = {bank._snap_seed(s): s for s in bank.pool[topic]}
            self.assertEqual(set(remaining), {2, 3, 4, 5})
            self.assertNotIn("outcome_rows", remaining[5])
            self.assertIn("outcome_rows", remaining[2])

    def test_incremental_groups_and_partial_tail_are_scored_only_once(self):
        bank = self.bank
        bank.model.is_cuda = True
        items = [self.scored(.03, i) for i in range(9)]
        items[-1] = self.scored(.07, 8)
        bank.model.evaluate_puzzle_batch = Mock(side_effect=[
            [{"candidates": s["valid_cands"]} for s in items[i:i+4]] for i in (0, 4, 8)])

        def rollout(*, on_tick, **kwargs):
            collected = [(["efficiency"], item) for item in items]
            for count, calls in ((2, 0), (4, 1), (7, 1), (9, 2)):
                self.assertFalse(on_tick(collected[:count]))
                self.assertEqual(bank.model.evaluate_puzzle_batch.call_count, calls)
            return collected

        with (patch.object(bank, "_sample_target_turn", return_value=6),
              patch.object(bank, "_rollout_batch_rounds", side_effect=rollout) as simulate):
            puzzle, _ = bank._build_one_puzzle("efficiency", 4, level="silver")
        simulate.assert_called_once()
        self.assertEqual(puzzle["replay"]["seed"], 8)
        self.assertEqual([len(c.args[0]) for c in bank.model.evaluate_puzzle_batch.call_args_list],
                         [4, 4, 1])

    def test_pool_drains_past_sixteen_before_new_rollout(self):
        bank = self.bank
        bank.model.is_cuda = True
        items = [self.scored(.07, i) for i in range(17)]
        bank.pool["efficiency"] = items.copy()
        bank.model.evaluate_puzzle_batch = Mock(
            side_effect=[[None] * 4 for _ in range(4)] + [[{"candidates": items[0]["valid_cands"]}]])
        with (patch.object(bank, "_sample_target_turn", return_value=6),
              patch.object(bank, "_rollout_batch_rounds") as simulate):
            puzzle, _ = bank._build_one_puzzle("efficiency", 4, level="silver")
        simulate.assert_not_called()
        self.assertEqual(puzzle["replay"]["seed"], 0)
        self.assertEqual([len(c.args[0]) for c in bank.model.evaluate_puzzle_batch.call_args_list],
                         [4, 4, 4, 4, 1])

    def test_short_foreground_request_still_interrupts_warmup(self):
        def build(stage, count, cancelled, level, **kwargs):
            self.assertFalse(cancelled())
            with self.bank.pause_background():
                pass
            self.assertTrue(cancelled())

        with patch.object(self.bank, "_build_one_puzzle", side_effect=build):
            self.bank.warmup()
            self.bank.warmup()
        self.assertFalse(self.bank._prefetch_active)
        self.assertEqual(self.bank._pause_bg, 0)

    def test_foreground_miss_pauses_prefetch_until_success_or_failure(self):
        def build(stage, choices, level, cancel_check):
            self.assertFalse(cancel_check())
            self.assertGreater(self.bank._pause_bg, 0)
            self.assertFalse(self.bank._prefetch_active)
            if stage == "call":
                raise ValueError("no puzzle")
            return {"level": level}, {}

        with patch.object(self.bank, "start_worker"), patch.object(self.bank, "_build_one_puzzle", build):
            self.assertEqual(self.bank.get_puzzle(), {"level": "gold"})
            self.assertEqual(self.bank._pause_bg, 0)
            with self.assertRaisesRegex(ValueError, "no puzzle"):
                self.bank.get_puzzle(stage="call")
            self.assertEqual(self.bank._pause_bg, 0)

    def test_ready_inventory_preserves_public_record_and_evicts_lru(self):
        bank = self.bank
        bank.READY_LIMIT = 2
        first, second, third = (("all", 4, room) for room in ("silver", "gold", "jade"))
        bank._job_metas["g"] = {"ranked_keys": (1, 2)}
        bank._enqueue(first, {"puzzle_id": "s"})
        bank._enqueue(second, {"puzzle_id": "g"})
        bank._job_metas.clear()
        bank._enqueue(third, {"puzzle_id": "j"})
        self.assertNotIn(first, bank._ready)
        self.assertEqual(bank._dequeue(second)["puzzle_id"], "g")
        self.assertEqual(bank._job_metas["g"]["ranked_keys"], (1, 2))

    def test_prefetch_keys_and_unknown_level(self):
        with patch.object(self.bank, "start_worker"), patch.object(self.bank, "_build_one_puzzle") as build:
            for level in LEVELS:
                self.bank._enqueue(("all", 4, level), {"puzzle_id": level, "level": level})
            for level in LEVELS:
                puzzle = self.bank.get_puzzle(level=level)
                self.assertEqual(puzzle["level"], level)
                self.assertNotIn(("all", 4, level), self.bank._ready)
                self.assertFalse(self.bank._jobs)
            with self.assertRaises(ValueError):
                self.bank.get_puzzle(level="unexpected")
            build.assert_not_called()


class PublicDefense(unittest.TestCase):
    def setUp(self):
        self.board = dict(
            human_hand="1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 5s 8s E E".split(),
            turn=7, oya=1, melds=[[], [{"type": "chi"}, {"type": "pon"}], [], []],
            discards=[[], [{"pai": "C"}], [], []],
            riichi_declared=[False] * 4, reach_offsets=[None] * 4,
        )

    def classify(self, hidden=None):
        # Absolute seat 2 is the player, seat 3 is the threat at relative seat 1.
        env = SimpleNamespace(round_wind=0, kyoku_idx=0, hands=[[], [], [], hidden])
        candidates = [dict(mjai={"type": "dahai"})]
        return PuzzleBank._classify_scenarios(env, candidates, self.board)[:2]

    def test_opponent_hidden_hand_and_real_ron_tiles_are_irrelevant(self):
        with patch("backend.puzzle.puzzle_gen.compute_ron_tiles", side_effect=AssertionError("hidden oracle")):
            for tiles in ([0, 4, 8, 24, 28, 32, 48], [0, 16, 28, 32, 44, 60, 88], None):
                self.assertEqual(self.classify(tiles), ("defense", ["all", "defense"]))

    def test_two_melds_require_turn_and_public_value(self):
        self.board["turn"] = 5
        self.assertNotIn("defense", self.classify()[1])
        self.board.update(turn=6, oya=0)
        self.assertNotIn("defense", self.classify()[1])
        self.board["melds"][1][1]["tiles"] = ["P"] * 3
        self.assertIn("defense", self.classify()[1])

    def test_open_threat_including_tenpai_but_not_concealed_kan(self):
        self.board["melds"][1][1]["type"] = "ankan"
        self.assertNotIn("defense", self.classify()[1])
        self.board["melds"][1][1]["type"] = "kakan"
        self.assertIn("defense", self.classify()[1])
        self.board["human_hand"] = HAND.copy()
        self.assertIn("defense", self.classify()[1])

    def test_actor_requires_a_real_push_fold_alternative(self):
        env = SimpleNamespace(round_wind=1, kyoku_idx=3)
        self.board["human_hand"] = HAND.copy()
        self.board["discards"][1] = [{"pai": "3s"}]
        actions = snapshot(.4)["valid_cands"][:2]
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "defense", "push_fold", "placement"])
        self.board["discards"][1] = [{"pai": "6s"}]
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "defense", "placement"])
        self.board["melds"][1] = []
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "placement", "efficiency", "speed_value"])

    def test_passed_tiles_only_after_riichi_and_only_against_that_seat(self):
        self.board["discards"][2] = [{"pai": "5mr"}]
        self.board["reach_offsets"][1] = [0, 1, 0, 0]
        self.assertIn("defense", self.classify()[1])  # Open hand, no riichi
        self.board["melds"][1] = []
        self.board["riichi_declared"][1] = True
        from backend.puzzle.lesson_selection import threat_safety
        self.assertIn("defense", self.classify()[1])
        self.assertIn("5m", threat_safety(self.board)[0])  # Red five covers normal five
        self.board["reach_offsets"][1] = [0, 1, 1, 0]
        self.assertNotIn("5m", threat_safety(self.board)[0])  # Five was discarded earlier

    def test_a_tile_must_cover_every_threat(self):
        self.board["discards"][1] = [{"pai": "1m", "called": True}]
        self.board["riichi_declared"][2] = True
        self.board["discards"][2] = [{"pai": "8p"}]
        self.assertIn("defense", self.classify()[1])
        from backend.puzzle.lesson_selection import threat_safety
        self.assertNotIn("1m", set.intersection(*threat_safety(self.board)))
        self.board["discards"][2].append({"pai": "1m"})
        self.assertIn("1m", set.intersection(*threat_safety(self.board)))
        self.assertIn("defense", self.classify()[1])
