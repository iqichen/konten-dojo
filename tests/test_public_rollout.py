"""Tests that the decision-time simulator has no route back to the actual hidden deal."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
import random
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from pydantic import ValidationError
import riichienv

from backend.engine.seat_history import public_history
from backend.ai.satori_engine import TILE_NAMES_37, tile136_to_mjai
from tests.lesson_fixtures import native_cut
from backend.analysis.public_rollout import PublicRun, _plausibility
from backend.analysis.public_worlds import PublicPosition
from backend.analysis.public_rollout import public_rollout, _legal_pair, _evidence_sites, _continuation
from backend.analysis.intent_analyzer import (
    _next_discard, analyze_puzzle_options, _summarize_rollout_stats,
)
from backend.analysis.public_replay import replay_public_world
from backend.analysis.rollout_evidence import compare_rollouts
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.api.server import PublicRolloutReq
from backend.api.schemas import JobReq
from tests.lesson_fixtures import example, DEMO, PRESSURE, LESSONS
from tests.test_public_replay import _deal, _cut, _draw


def poison(events, seat):
    h = deepcopy(events)
    h[0]["wall"] = list(range(136))
    for p in range(4):
        if p != seat:
            h[0]["tehais"][p] = ["7s"]*13
    for e in h:
        if e["type"]=="tsumo" and e["actor"]!=seat:
            e["pai"] = "5mr"
            e["future"] = "1p"
    return h


class FlatPolicy:
    """Deterministic test actor. Real RiichiEnv stepping, no native runtime."""
    tag = "satori-3.0"
    is_cuda = False
    size = 80
    _encode_pool = SimpleNamespace(map=map)
    hw_profile = {"batch_rounds": 1}

    def __init__(self):
        self.scores = 0
        self.batches = []
        self.prefixes = {}

    def evaluate_history(self, history, seat, **kwargs):
        from backend.engine.board_utils import reconstruct_kyoku_state
        hand = reconstruct_kyoku_state(history)["hands"][seat]
        return dict(actions=[native_cut(p) for p in sorted(set(hand))])

    def seed_worlds(self, histories, branches):
        rows = []
        for h in histories:
            last = h[-1]
            if last["type"] == "dahai":
                menu = [dict(idx=45, mjai=dict(type="none")),
                        dict(idx=38, mjai=dict(type="chi", pai="4m", consumed=["5mr","6m"]))]
            else:
                menu = self.evaluate_history(h, last["actor"])["actions"]
            rows.extend([menu] * (branches * 4))
        return rows

    def advance_menus(self, rows):
        menus = [[] for _ in rows]
        for i, events in enumerate(rows):
            if not events:
                continue
            if events[0]["type"] == "start_kyoku":
                self.prefixes[i] = []
            self.prefixes[i].extend(events)
            self.scores += 1
            # Time-dependent logits expose repeated or omitted incremental events.
            menus[i] = [dict(idx=k, logit=-k * len(self.prefixes[i]) / 1000, mjai={})
                        for k in range(137)]
        return menus

    def advance_tables(self, games):
        rows = [[] for _ in range(self.size)]
        for i, game in enumerate(games):
            if game["done"]:
                continue
            self.batches.append((4, len(game["rngs"])))
            for p, obs in game["obs_map"].items():
                legal = obs.legal_actions()
                if len(legal) <= 1 or p in game["pending"]:
                    continue
                kinds = {a.action_type for a in legal}
                at = riichienv.ActionType
                if kinds & {at.TSUMO, at.RON}:
                    move = dict(type="hora")
                elif at.PASS in kinds:
                    move = dict(type="none")
                else:
                    tile = next(a.tile for a in legal if a.action_type == at.DISCARD)
                    move = dict(type="dahai", pai=tile136_to_mjai(tile), tsumogiri=tile == obs.drawn_tile)
                rows[4*i+p] = [dict(mjai=move)]
        return rows


class ActorTests(unittest.TestCase):
    def setUp(self):
        from contextlib import nullcontext
        def lane(model, cancelled=None, existing=None, *, large=False):
            return nullcontext(existing or model)
        for target in ("public_rollout.actor_lane", "intent_analyzer.actor_lane"):
            self.enterContext(patch("backend.analysis." + target, lane))
        self.enterContext(patch("backend.analysis.intent_analyzer.advance_tables",
                                lambda lane, games: lane.advance_tables(games)))


class RolloutPolicyTests(ActorTests):
    def test_parallel_plausibility_matches_individual_prefixes(self):
        h, seat, _ = example(PRESSURE)
        position = PublicPosition.from_events(h, seat)
        histories = [position.sample(seed)[1] for seed in range(4)]
        sites = _evidence_sites(h, seat)
        self.assertGreater(len(sites), len({actor for _, actor, _ in sites}))
        gaps = []
        for idx, actor, tile in sites:
            declared = h[idx-1]["type"] == "reach"
            gaps.append(min(4., (tile + 100*declared) * (idx-int(declared)) / 1000))
        model = FlatPolicy()
        np.testing.assert_allclose(_plausibility(model, histories, sites), np.mean(gaps))
        self.assertEqual(model.scores, len(histories)*len(sites))

    def test_incremental_run_matches_full_worlds_and_comparison(self):
        h, seat, options = example(PRESSURE)
        model = FlatPolicy()
        base = PublicRun(h, seat, 16, model)
        base.compute(options[0], None, None)
        base.compute(*options, None)
        original = deepcopy(base.raw_stats)
        extended = PublicRun(h, seat, 32, model, base_run=base)
        self.assertEqual(extended.completed, 16)
        with (patch.object(extended, "_progress", wraps=extended._progress) as progress,
              patch("backend.analysis.intent_analyzer.random") as policy_random):
            policy_random.Random.side_effect = random.Random
            result = extended.compute(*options, None)
        self.assertEqual([c.args[0] for c in policy_random.Random.call_args_list],
                         [extended.seed + 92821 + i * 7919 + p
                          for i in range(16, 32) for _ in options for p in range(4)])
        self.assertEqual([c.args[0] for c in progress.call_args_list], [26, 32])
        full = PublicRun(h, seat, 32, model)
        reference = full.compute(*options, None)
        self.assertEqual(len(extended.worlds), 16)
        for (env, events), (expected, history) in zip(base.worlds + extended.worlds, full.worlds):
            self.assertEqual((env.hands, env.wall, events), (expected.hands, expected.wall, history))
        for option in options:
            idx = option["action_idx"]
            self.assertEqual(extended.stats[idx]["world_points"], full.stats[idx]["world_points"])
        self.assertEqual(base.raw_stats, original)
        self.assertEqual(extended.diagnostics, full.diagnostics)
        self.assertEqual(result["report"]["comparison"], reference["report"]["comparison"])
        self.assertEqual(result, reference)

    def test_public_sampling_and_all_continuations_use_one_policy(self):
        h, seat, options = example(PRESSURE)
        model = FlatPolicy()
        with patch("backend.ai.satori_engine.SatoriModel.get", side_effect=AssertionError):
            report = public_rollout(h, seat, *options, n=2, model=model)
        self.assertEqual(report["model_tag"], model.tag)
        self.assertEqual(report["diagnostics"]["sampling"], "public-constraints-v2")
        self.assertTrue(report["diagnostics"]["policy_weighted"])
        self.assertIn("可能低估", report["diagnostics"]["sampling_note"])
        self.assertEqual(report["comparison"]["n"], 2)
        self.assertGreater(model.scores, 0)
        self.assertTrue(model.batches)
        self.assertTrue(all(n == streams for n, streams in model.batches))

    def test_default_loads_satori_once_and_unweighted_runs_skip_historical_scoring(self):
        h, seat, options = example(PRESSURE)
        model = FlatPolicy()
        with patch("backend.ai.satori_engine.SatoriModel.get", return_value=model) as load:
            report = public_rollout(h, seat, *options, n=2, condition=False)
        load.assert_called_once_with()
        self.assertEqual(report["model_tag"], model.tag)
        self.assertFalse(report["diagnostics"]["policy_weighted"])
        self.assertEqual(model.scores, 0)
        self.assertTrue(model.batches)

    def test_public_rollouts_tag_partial_and_complete_records(self):
        h, seat, options = example(PRESSURE)
        position = PublicPosition.from_events(h, seat)
        env, sampled, _ = position.sample(51423)
        ranked = options
        model = FlatPolicy()
        partial = []
        with patch("backend.ai.satori_engine.SatoriModel.get", side_effect=AssertionError):
            report = analyze_puzzle_options(
                seat, position.board, ranked, public_worlds=[(env, sampled)] * 11,
                policy_seed=51423, on_partial=lambda rows, *_: partial.append(rows), model=model)
        self.assertEqual(len(partial), 1)
        for rows in [*partial, report]:
            self.assertEqual([v["model_tag"] for v in rows.values()], [model.tag]*2)
        self.assertTrue(model.batches)
        self.assertTrue(all(n == streams for n, streams in model.batches))

    def test_progress_only_summarizes_at_completion_and_reuses_counts(self):
        from backend.analysis.public_rollout import PublicRun
        h, seat, options = example(PRESSURE)
        run = PublicRun(h, seat, 21, FlatPolicy())
        env, sampled, _ = run.position.sample(51423)
        run.worlds = [(env, sampled)] * run.n
        first = dict(options[0], shanten=1, ukeire=7, ukeire_kinds=2)
        with (patch("backend.analysis.intent_analyzer.compute_discard_ukeire", side_effect=AssertionError),
              patch("backend.analysis.intent_analyzer._summarize_rollout_stats", wraps=_summarize_rollout_stats) as summary,
              patch.object(run, "_progress", wraps=run._progress) as progress):
            result = run.compute(first, None, None)
        self.assertEqual([c.args[0] for c in progress.call_args_list], [20, 21])
        summary.assert_called_once()
        self.assertEqual(result["data"][str(first["action_idx"])]["ukeire"], 7)

    def test_comparisons_do_not_misattribute_or_mix_sources(self):
        a = dict(action_idx=0, model_tag="satori-3.0", paired_n=0, n_rollouts=64, truncated=0)
        b = dict(a, action_idx=1, paired_n=64, paired_ev_diff=-500, paired_ev_ci95=100)
        for move in (a, b):
            report = compare_rollouts(a, move, 64, complete=True)
            self.assertIn(a["model_tag"], report["summary"])
        other = dict(b, model_tag="other")
        self.assertEqual(compare_rollouts(a, other, 64, complete=True)["status"], "unavailable")


class PublicWorldTests(unittest.TestCase):
    def test_public_history_redacts_opponents(self):
        for name in LESSONS:
            ev, seat, _ = example(name)
            changed = deepcopy(ev)
            for s, hand in enumerate(changed[0]["tehais"]):
                if s != seat:
                    self.assertEqual(hand, ["?"]*13)
                    hand[:] = ["5mr"]*13
            for e in changed:
                if e["type"] == "tsumo" and e["actor"] != seat:
                    self.assertEqual(e["pai"], "?")
                    e["pai"] = "N"
            changed[0]["wall"] = ["N"]
            changed[-1]["future_events"] = [{"type": "hora"}]
            self.assertEqual(public_history(changed, seat), ev)
            self.assertEqual((ev[-1]["type"], ev[-1]["actor"]), ("tsumo", seat))

    def test_next_hand_cut_is_distinct_from_draw_and_stops_at_hand_end(self):
        def discard(seat, pai, draw=False):
            return dict(type="dahai", actor=seat, pai=pai, tsumogiri=draw)
        prefix = [discard(1,"9m"), discard(3,"5sr"), dict(type="pon",actor=1)]
        second = discard(1,"5s")
        after = _next_discard(prefix + [second, discard(2,"7m")], 1)
        self.assertEqual(after, ("5s", False, {"5s"}))
        self.assertIsNone(_next_discard(prefix + [dict(type="hora"), second], 1))
        self.assertIsNone(_next_discard(prefix, 1))
        rows = {0:after, 1:None, 2:("5s",True,set()), 3:("5sr",False,set()), 4:("5s",False,set())}
        a,b = dict(mjai_type="dahai",pai="9m"), dict(mjai_type="dahai",pai="5s")
        c = _continuation(rows,a,b)
        self.assertEqual((c["next_n"], c["played"], c["after_pass"]), (4,2,1))
        self.assertIsNone(_continuation(rows,dict(a,mjai_type="reach"),b))
        self.assertIsNone(_continuation(rows,b,dict(b,pai="5sr")))

    def test_undeclared_hands_are_sampled_from_unseen_copies(self):
        view = PublicPosition.from_events(_deal(), 0)
        self.assertFalse(view.forbidden)
        hands = set()
        for seed in range(5):
            events = view.propose(random.Random(seed))
            proposed = events[0]["tehais"][1:]
            self.assertEqual([len(h) for h in proposed], [13]*3)
            self.assertFalse(Counter(sum(proposed, [])) - Counter(view.pool))
            self.assertEqual(public_history(events, 0), view.events)
            hands.add(tuple(sorted(proposed[0])))
        self.assertEqual(len(hands), 5)

    def test_competing_chi_and_pon_preserve_claimed_copies_and_encoded_hand(self):
        events = _deal(fixed=[(52, 16), (4, 8), (5, 12), (8, 17), (9, 18)]) + [_cut(0, "5mr")]
        world = replay_public_world(events, 1, random.Random(2))
        obs = world.get_observations()
        for seat, kind in ((1, riichienv.ActionType.CHI), (2, riichienv.ActionType.PON)):
            claims = [a for a in obs[seat].legal_actions() if a.action_type == kind]
            self.assertTrue(claims)
            for claim in claims:
                self.assertLessEqual(set(claim.consume_tiles), set(world.hands[seat]))
        actions = {p: next(a for a in o.legal_actions() if a.action_type == riichienv.ActionType.PASS)
                   for p, o in obs.items() if p != 2 and o.legal_actions()}
        actions[2] = next(a for a in obs[2].legal_actions() if a.action_type == riichienv.ActionType.PON)
        after = world.step(actions)
        self.assertEqual(len(world.hands[2]), 11)
        self.assertEqual(Counter(after[2].hand), Counter(world.hands[2]))
        self.assertLessEqual(max(Counter(t // 4 for t in after[2].hand).values()), 4)

    def test_drawn_copy_and_pending_riichi_pass_are_distinct(self):
        events = _deal() + [dict(type="reach", actor=0), _cut(0, "5pr"),
                            dict(type="reach_accepted", actor=0), _draw(1, "F"), _cut(1, "F")]
        pending = PublicPosition.from_events(events, 2)
        self.assertEqual(pending.forbidden[0], {"5p"})
        passed = PublicPosition.from_events(events + [_draw(2, "C")], 2)
        self.assertEqual(passed.forbidden[0], {"5p", "F"})
        sampled = passed.propose(random.Random(2))
        self.assertEqual(sampled[-3]["pai"], "F")
        self.assertEqual(public_history(sampled, 2), passed.events)

    def test_after_call_conserves_playable_actions(self):
        events = _deal(fixed=[(52,12),(4,16),(5,20)]) + [
            _cut(0,"4m"),dict(type="chi",actor=1,target=0,pai="4m",consumed=["6m","5mr"])]
        pos = PublicPosition.from_events(events,1)
        env,_,_ = pos.sample(32)
        self.assertIsNone(env.drawn_tile)
        self.assertEqual(len(env.hands[1]),11)
        legal = [a for a in env.get_observations()[1].legal_actions()
                 if a.action_type == riichienv.ActionType.DISCARD]
        self.assertTrue(legal)
        env.step({1:legal[0]})
        self.assertEqual(len(env.hands[1]),10)

    def test_ankan_before_riichi_preserves_tenpai_and_dora(self):
        slots = [0,1,2,3,16,17,18,19,32,33,34,35,48,52]
        ids = [0,1,2,3,4,8,12,16,20,24,28,32,72,73]
        events = _deal(fixed=zip(slots,ids)) + [
            dict(type="ankan",actor=0,consumed=["1m"]*4),
            dict(type="dora",dora_marker="5sr"),_draw(0,"C"),
            dict(type="reach",actor=0),_cut(0,"C"),
            dict(type="reach_accepted",actor=0),_draw(1,"E")]
        pos = PublicPosition.from_events(events,1)
        env,_,_ = pos.sample(0)
        self.assertEqual(riichienv.calculate_shanten(env.hands[0]),0)
        self.assertEqual(len(env.hands[0]),10)
        self.assertEqual(len(env.dora_indicators),2)
        self.assertTrue(env.riichi_declared[0])

    def test_independent_of_opponent_hands_and_wall(self):
        for name in (DEMO,PRESSURE,"exhausted-wait"):
            h,seat,_ = example(name)
            view = PublicPosition.from_events(h,seat)
            altered = PublicPosition.from_events(poison(h,seat),seat)
            self.assertEqual(view,altered)
            for seed in (19,63):
                env,a,_ = view.sample(seed)
                env2,b,_ = altered.sample(seed)
                self.assertEqual(a,b)
                self.assertEqual(env.wall,env2.wall)
                self.assertEqual(env.hands,env2.hands)
                self.assertEqual(public_history(a,seat),h)
                self.assertEqual(len(env.wall), view.board["live_left"]+14)
                self.assertEqual(env.active_players,[seat])
                self.assertEqual([len(env.hands[(seat+p)%4]) for p in range(4)],view.board["opp_hand_counts"])

    def test_two_reaches_and_red_supply(self):
        h,seat,_ = example(PRESSURE)
        view = PublicPosition.from_events(h,seat)
        self.assertEqual(set(view.forbidden),{2,3})
        self.assertEqual(view.board["opp_hand_counts"],[14,7,13,13])
        walls = set()
        for seed in range(12):
            env,_,_ = view.sample(seed)
            walls.add(tuple(env.wall))
            for p,blocked in view.forbidden.items():
                hand = env.hands[p]
                self.assertEqual(riichienv.calculate_shanten(hand),0)
                self.assertFalse({TILE_NAMES_37[w] for w in riichienv.HandEvaluator(hand).get_waits()} & blocked)
            tiles = list(env.wall) + [t for p,hand in enumerate(env.hands) if p!=seat for t in hand]
            self.assertEqual(len(tiles),len(set(tiles)))
            for d in env.dora_indicators:
                tiles.remove(d)
            self.assertEqual(Counter(map(tile136_to_mjai,tiles)),Counter(view.pool))
        self.assertEqual(len(walls),12)

    def test_failure_never_uses_real_deal(self):
        h,seat,_ = example(PRESSURE)
        view = PublicPosition.from_events(h,seat)
        with patch("backend.analysis.public_tenpai.sample_tenpai",return_value=None) as sampler:
            with self.assertRaisesRegex(ValueError,"样本不足"):
                view.sample(9,attempts=3)
            self.assertEqual(sampler.call_count,3)
        with self.assertRaises(ValueError):
            PublicPosition.from_events(h[:-2],seat)

    def test_filter_input_and_historical_choice_boundary(self):
        h,seat,opts = example(DEMO)
        view = PublicPosition.from_events(h,seat)
        for idx,actor,tile in _evidence_sites(h,seat):
            self.assertNotEqual(actor,seat)
            self.assertEqual(h[idx]["pai"],TILE_NAMES_37[tile])
            self.assertFalse(h[idx]["tsumogiri"])
            self.assertNotEqual(h[idx-1]["type"],"dora")
        actual = _legal_pair(view, *opts, FlatPolicy())
        self.assertTrue(all("action_id" in item for item in actual))
        with self.assertRaises(ValueError):
            _legal_pair(view, opts[0], dict(opts[1], mjai_type="reach"), FlatPolicy())

    def test_http_never_accepts_wall_or_event_log(self):
        with self.assertRaises(ValidationError):
            PublicRolloutReq(puzzle_id=PRESSURE, other_idx=1, events=[], wall=[])
        with self.assertRaises(ValidationError):
            PublicRolloutReq(puzzle_id="id", lesson="../real", other_idx=1)
        with self.assertRaises(ValidationError):
            PublicRolloutReq(puzzle_id="")
        with self.assertRaises(ValidationError):
            PublicRolloutReq(puzzle_id=DEMO,other_idx=1,n=4096)
        for n in (64, 256, 40, 100, 200):
            with self.assertRaises(ValidationError):
                PublicRolloutReq(puzzle_id=DEMO, n=n)
        req = PublicRolloutReq(puzzle_id=PRESSURE)
        self.assertEqual(req.n, 80)
        h,s,options = example(req.puzzle_id)
        self.assertEqual(h,public_history(h,s))
        self.assertEqual(options[1]["pai"],"9m")

    def test_bank_handoff_keeps_only_public_actions_and_counts(self):
        ev,s,opts=example(PRESSURE)
        opts=[dict(o,action_idx=i) for i,o in enumerate(opts)]
        opts[0].update(shanten=1, ukeire=7, ukeire_kinds=2, tiles=[], q=999)
        bank=object.__new__(PuzzleBank)
        bank.lock=threading.Lock()
        bank._job_metas={"id":dict(env_snap=object(),board={"hidden_hands":[1]},pov_seat=s,
            kyoku_events=poison(ev,s),ranked=opts,all_legal=opts)}
        h,seat,actions=bank.public_inputs("id")
        self.assertEqual(h,ev)
        self.assertEqual([o["action_idx"] for o in actions], [0,1])
        self.assertEqual(set(actions[0]), {"action_idx","action_id","native_mjai","mjai_type","pai","consumed",
                                           "shanten","ukeire","ukeire_kinds"})


class PublicJobs(ActorTests):
    def setUp(self):
        super().setUp()
        model = FlatPolicy()
        with patch("backend.puzzle.puzzle_gen.SatoriModel.get", return_value=model):
            self.bank = PuzzleBank()
        self.inputs = example(PRESSURE)

    def test_prefetch_recovers_and_fills_static_inventory(self):
        bank = self.bank
        results = [RuntimeError("transient"), ({"puzzle_id":"one"}, {}), ({"puzzle_id":"two"}, {})]
        with patch.object(bank, "_build_one_puzzle", side_effect=results) as build:
            self.assertTrue(bank._prefetch_enabled)
            bank._prefetch_target = bank.DEFAULT_KEY
            bank.start_worker()
            with bank._worker_cv:
                self.assertTrue(bank._worker_cv.wait_for(lambda: len(bank._ready.get(bank.DEFAULT_KEY, ())) == 2, 5))
                bank.set_prefetch(False)
                self.assertEqual(bank._dequeue(bank.DEFAULT_KEY), {"puzzle_id":"one"})
                self.assertEqual(bank._dequeue(bank.DEFAULT_KEY), {"puzzle_id":"two"})
                self.assertFalse(bank._jobs)
            self.assertEqual(build.call_count, 3)

    def test_500_cold_pairs_share_one_192_lane(self):
        history, seat, options = self.inputs
        lane = SimpleNamespace(size=192)
        run = PublicRun(history, seat, 500, self.bank.model)
        batches = []

        def sample(position, stop, seed, model, *, start_idx, scheduler, **kw):
            self.assertIs(scheduler, lane)
            n = stop - start_idx
            return list(range(start_idx, stop)), dict(attempts=n, accepted=n, selected=n, sites=0)

        def analyze(pov, board, moves, **kw):
            self.assertIs(kw["scheduler"], lane)
            self.assertEqual(moves, options[:2])
            worlds = kw["public_worlds"]
            batches.append(len(worlds))
            result = {}
            for m in moves:
                idx = m["action_idx"]
                prev = (kw["seed_raw_stats"] or {}).get(idx, {})
                points = dict(prev)
                points.update(dict.fromkeys(worlds, 0))
                kw["raw_stats_out"][idx] = points
                result[idx] = dict(action_idx=idx, world_points=points, truncated=0)
            return result

        with patch("backend.analysis.public_rollout.sample_worlds", sample), \
                patch("backend.analysis.public_rollout.analyze_puzzle_options", analyze), \
                patch("backend.analysis.public_rollout._report", return_value={"comparison": {}}):
            result = run._compute(*options[:2], None, lane)
        self.assertEqual(batches, [24]*20 + [20])
        self.assertEqual(run.diagnostics["selected"], 500)
        self.assertEqual(result["data"][str(options[1]["action_idx"])]["paired_n"], 500)

    def test_pair_key_is_native_even_for_same_face(self):
        hand, draw = native_cut("7m"), native_cut("7m", drawn=True)
        job = SimpleNamespace(options=[native_cut("2m"), hand, draw], other=None, status="ready")
        with self.assertRaises(ValueError):
            self.bank._select(job, 6)
        self.bank._select(job, 6, 122)
        self.assertEqual(job.other["action_id"], 122)

    def test_first_then_only_pick_with_identical_worlds(self):
        from backend.analysis.public_rollout import PublicRun
        h, seat, options = self.inputs
        run = PublicRun(h, seat, 3, FlatPolicy())
        with patch("backend.analysis.public_rollout.analyze_puzzle_options", wraps=analyze_puzzle_options) as sim:
            first = run.compute(options[0], None, None)
            pair = run.compute(options[0], options[1], None)
        self.assertEqual(list(first["data"]), ["20"])
        self.assertEqual(pair["data"]["20"], first["data"]["20"])
        self.assertEqual(pair["data"]["8"]["paired_n"], 3)
        self.assertNotIn("world_points", pair["data"]["20"])
        a, b = sim.call_args_list
        self.assertEqual([[o["action_idx"] for o in call.args[2]] for call in (a,b)], [[20],[8]])
        self.assertIs(a.kwargs["public_worlds"], b.kwargs["public_worlds"])
        self.assertEqual(a.args[0], seat)

    def test_no_second_prewarm_and_deep_job_reuse(self):
        bank = self.bank
        bank.model = FlatPolicy()
        h, seat, options = self.inputs
        second = options[1]["action_idx"]
        env, history, _ = PublicPosition.from_events(h, seat).sample(51423)
        worlds = [(env, history)] * 80
        diagnostics = dict(attempts=80, accepted=80, selected=80, sites=0)
        with (patch("backend.analysis.public_rollout.sample_worlds", return_value=(worlds, diagnostics)),
              patch("backend.analysis.public_rollout.analyze_puzzle_options", wraps=analyze_puzzle_options) as sim):
            job_id = bank.start_analysis(*self.inputs, 80)["job_id"]
            with bank._worker_cv:
                job = bank._jobs[job_id]
                self.assertTrue(bank._worker_cv.wait_for(lambda: job.status != "computing", 30))
                self.assertEqual(job.status, "ready", job.result)
                self.assertIsNone(job.run.other)
                self.assertNotIn(second, job.run.raw_stats)
                self.assertNotIn(str(second), job.result["data"])
            self.assertEqual([call.args[2] for call in sim.call_args_list], [[options[0]]])
            bank.select_action(job_id, second)
            with bank._worker_cv:
                self.assertTrue(bank._worker_cv.wait_for(lambda: job.status != "computing", 30))
                self.assertEqual(job.status, "ready", job.result)
                self.assertEqual(job.result["data"][str(second)]["paired_n"], 80)
            self.assertEqual(sim.call_count, 2)
            with bank.pause_background():
                deep = bank.start_analysis(*self.inputs, 500, second, base_job_id=job_id)["job_id"]
                try:
                    self.assertEqual(bank.get_analysis(deep)["completed"], 80)
                    run = bank._jobs[deep].run
                    self.assertEqual(run._base_n, 80)
                    self.assertEqual(run._base_raw_stats, job.run.raw_stats)
                    self.assertIsNot(run._base_raw_stats, job.run.raw_stats)
                finally:
                    bank.cancel_analysis(deep)

    def test_pick_during_first_and_scoped_cancel(self):
        bank = self.bank
        entered, resume, done = threading.Event(), threading.Event(), threading.Event()
        calls = []

        def compute(run, first, other, cancelled):
            calls.append((run.n, first["action_idx"], other and other["action_idx"]))
            run._progress(20)
            entered.set()
            resume.wait(2)
            if other:
                done.set()
            return {"n":run.n}

        with patch("backend.analysis.public_rollout.PublicRun.compute", compute):
            job = bank.start_analysis(*self.inputs, 80)["job_id"]
            self.assertTrue(entered.wait(2))
            self.assertEqual(bank.get_analysis(job), dict(job_id=job, model_tag=bank.model.tag, status="computing", completed=20, n=80))
            with self.assertRaises(ValueError):
                bank.select_action(job, 20)
            bank.select_action(job, 8)
            self.assertEqual(bank.get_analysis(job)["completed"], 0)
            with self.assertRaises(ValueError):
                bank.select_action(job, 15)
            resume.set()
            self.assertTrue(done.wait(2))
            done.clear()
            deep = bank.start_analysis(*self.inputs, 500, 8)["job_id"]
            self.assertNotEqual(job, deep)
            self.assertTrue(bank.cancel_analysis(job)["ok"])
            self.assertFalse(bank.cancel_analysis(job)["ok"])
            self.assertTrue(done.wait(2))
            self.assertFalse(bank._jobs[deep].stop.is_set())
            self.assertEqual(calls, [(80,20,None), (80,20,8), (500,20,8)])
        with self.assertRaises(ValidationError):
            JobReq()

    def test_pass_and_chi_from_public_discard(self):
        from backend.analysis.public_rollout import PublicRun
        h = _deal(fixed=[(52,12),(4,16),(5,20)]) + [_cut(0,"4m")]
        result = PublicRun(h, 1, 3, FlatPolicy()).compute(
            dict(action_idx=45, mjai_type="none", pai=None),
            dict(action_idx=38, mjai_type="chi", pai="4m", consumed=["6m","5mr"]), None)
        self.assertEqual(result["data"]["38"]["paired_n"], 3)

    def test_open_meld_threats_condition_tenpai_and_fallback_cleanly(self):
        h, seat, _ = example(PRESSURE)
        view = PublicPosition.from_events(h, seat)
        # Seat (seat + 1) % 4 has 2 open melds and is not riichi; forbidden stays riichi-only.
        open_seat = (seat + 1) % 4
        self.assertEqual(set(view.forbidden), {2, 3})
        self.assertIn(open_seat, view.open_threats)
        open_n, opp_turn, own_river = view.open_threats[open_seat]
        self.assertEqual(open_n, 2)
        self.assertGreater(opp_turn, 0)
        self.assertTrue(own_river)

        # Across 30 seeds, 2-meld opponent gets real tenpai proposals while conserving pool.
        tenpai_count = 0
        for seed in range(30):
            env, sampled, _ = view.sample(seed)
            self.assertEqual(public_history(sampled, seat), h)
            if riichienv.calculate_shanten(env.hands[open_seat]) == 0:
                tenpai_count += 1
        self.assertGreaterEqual(tenpai_count, 5)

        # If sample_tenpai returns None for the open-meld seat, fallback to uniform draw must still succeed.
        real_sampler = __import__("backend.analysis.public_tenpai", fromlist=["sample_tenpai"]).sample_tenpai

        def fail_only_open(pool, forbidden, rng, *, attempts=160, fixed=0):
            if fixed >= 2:
                return None
            return real_sampler(pool, forbidden, rng, attempts=attempts, fixed=fixed)

        with patch("backend.analysis.public_tenpai.sample_tenpai", side_effect=fail_only_open):
            env, sampled, _ = view.sample(7)
            self.assertEqual(len(env.hands[open_seat]), 7)
            self.assertEqual(public_history(sampled, seat), h)


if os.getenv("DOJO_MODEL_TEST"):
    class PublicSimulationTests(unittest.TestCase):
        def test_full_result_invariant_to_hidden_deal(self):
            h,s,o=example(PRESSURE)
            a=public_rollout(h,s,*o,n=8)
            random.random()
            b=public_rollout(poison(h,s),s,*[dict(x,q=999,action_idx=-1) for x in o],n=8)
            self.assertEqual(a,b)
            self.assertEqual(a["comparison"]["n"],8)
            self.assertEqual(a["comparison"]["status"],"limited")
            for side in a["sides"]:
                self.assertAlmostEqual(side["instant"]+side["later"],side["deal_in_rate"]*8/100,delta=.01)
                reply = side["continuation"]
                self.assertLessEqual(reply["after_pass"], reply["played"])
                self.assertLessEqual(reply["played"], reply["next_n"])
                self.assertLessEqual(reply["next_n"], 8 - side["instant"])
                self.assertGreater(reply["next_n"], 0)

        def test_cancel_before_sampling(self):
            h,s,o=example(DEMO)
            with self.assertRaises(InterruptedError):
                public_rollout(h,s,*o,n=8,cancelled=lambda:True)

        def test_after_call_full_rollout(self):
            h=_deal(fixed=[(52,12),(4,16),(5,20)]) + [
                _cut(0,"4m"),dict(type="chi",actor=1,target=0,pai="4m",consumed=["6m","5mr"])]
            result=public_rollout(h,1,dict(mjai_type="dahai",pai="1p"),
                                  dict(mjai_type="dahai",pai="2m"),n=3)
            self.assertEqual(result["comparison"]["n"],3)

