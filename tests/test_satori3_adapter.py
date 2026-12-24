"""Pass 1. Set DOJO_MODEL_TEST=1 for the DLL and DOJO_CUDA_TEST=1 for hardware parity."""
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

import numpy as np
from riichienv import ActionType as AT, RiichiEnv

from backend.ai import bundle
from backend.ai.satori_actions import decode_actions, resolve_actual, resolve_legal
from backend.ai.satori_batch import RolloutScheduler
from backend.ai.satori_engine import SatoriModel
from backend.ai.satori_identity import MODEL_DIR, MODEL_TAG
from backend.ai.satori_scoring import decision_loss, grade_q, normalize_decision
from backend.ai.satori_state import PlayerState, visible_event


def _sample():
    hand = "1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s W W".split()
    return [dict(type="start_kyoku", tehais=[hand.copy() for _ in range(4)],
                 scores=[25000]*4, bakaze="E", kyoku=1, oya=0, honba=0, kyotaku=0,
                 dora_marker="1s", wall=["secret"]),
            dict(type="tsumo", actor=0, pai="5mr")]


def _analysis():
    defense = [None] * 37
    defense[34] = dict(tile=34, joint_deal_in_prob=.04, calibrated_deal_in_prob=.05,
                       joint_expected_loss=240., opponents=[{"seat": 1}, {"seat": 2}, {"seat": 3}])
    return dict(actions=[
        dict(action_id=87, slot=134, logit=2., prob=.8, relative_pt=0., equiv_delta_q=0.,
             mjai=dict(type="reach_dahai", pai="5mr", actor=0, tsumogiri=True)),
        dict(action_id=83, slot=34, logit=1., prob=.2, relative_pt=-.1, equiv_delta_q=1.776328491467708,
             mjai=dict(type="dahai", pai="5mr", actor=0, tsumogiri=True))],
        defense=defense, value_dist={"expected_pt": 3.}, metadata={"outcome": True})


def _act(kind, tile=None, consumed=(), target=None):
    return NS(action_type=kind, tile=tile, consume_tiles=list(consumed), target=target)


def _obs(*actions):
    return NS(legal_actions=lambda: actions, player_id=0, drawn_tile=18)


class BundleTests(unittest.TestCase):
    def test_pin_and_payload_before_execution(self):
        sources = bundle.validate_metadata(MODEL_DIR)
        self.assertIn("satori3_engine.py", sources)
        with patch.object(bundle, "_loader") as loader:
            with patch.object(bundle, "BUNDLE_SHA256", "0"*64), self.assertRaises(ValueError):
                bundle.load_bundle()
            original = Path.read_bytes

            def changed(path):
                return original(path) + (b"# changed" if path.name == "satori3_engine.py" else b"")

            with patch.object(Path, "read_bytes", changed), self.assertRaises(ValueError):
                bundle.load_bundle()
            with patch.object(bundle, "_digest", return_value="bad"), self.assertRaises(ValueError):
                bundle.load_bundle()
            loader.assert_not_called()

    def test_explicit_fallback(self):
        root = MODEL_DIR.resolve()
        loader = Mock()
        with (patch.object(bundle, "validate_metadata", return_value={"ftt.py": b""}),
              patch.object(bundle, "_loader", return_value=(loader, "_mock_satori")),
              patch.object(bundle, "_source_module"),
              patch.object(bundle, "_check_cuda", return_value=True) as check):
            loader.load_engine.side_effect = [RuntimeError("CUDA error"), "dll"]
            with self.assertLogs(bundle.__name__, "WARNING"):
                self.assertEqual(bundle.load_bundle(), "dll")
            calls = loader.load_engine.call_args_list
            self.assertEqual([c.kwargs["device"] for c in calls], ["cuda", "cpu"])
            loader.load_engine.assert_called_with(root, device="cpu", bot="C")
            loader.load_engine.side_effect = None
            bundle.load_bundle(device="cuda")
            loader.load_engine.assert_called_with(root, device="cuda", bot="C")
            check.side_effect = OSError("bad driver")
            with self.assertLogs(bundle.__name__, "WARNING"):
                bundle.load_bundle()
            loader.load_engine.assert_called_with(root, device="cpu", bot="C")
            check.reset_mock()
            bundle.load_bundle(device="dll")
            check.assert_not_called()


class ActionTests(unittest.TestCase):
    def test_joint_discard_and_scoring(self):
        result = normalize_decision(_analysis())
        best, alt = result["actions"]
        self.assertEqual((best["action_idx"], best["action_id"]), (134, 87))
        self.assertEqual((best["p_deal_in_now"], best["conditional_loss"]), (.05, 6000.))
        self.assertEqual(len(best["opponents"]), 3)
        self.assertEqual(result["model_tag"], MODEL_TAG)
        self.assertEqual(result["best_q"], 0.)
        self.assertAlmostEqual(-alt["q"], 1.776328491467708)
        self.assertEqual(decision_loss(alt), -alt["q"])
        self.assertEqual(grade_q(0, alt["q"], alt["relative_pt"])[1], "bad")
        self.assertEqual((alt["policy_prob"], alt["prob"]), (.2, 20.))
        reach = dict(type="reach", actor=0)
        self.assertIs(resolve_actual(reach, result["actions"], alt["mjai"]), best)
        self.assertIs(resolve_actual(alt["mjai"], result["actions"]), alt)
        self.assertIs(resolve_legal(best, _obs(r := _act(AT.RIICHI))), r)
        with self.assertRaises(ValueError):
            resolve_actual(reach, result["actions"])
        fast = _analysis()
        fast.update(defense=None, metadata={"outcome": False})
        for row in fast["actions"]:
            row.update(equiv_delta_q=None, relative_pt=None)
        row = normalize_decision(fast)["chosen"]
        self.assertIsNone(row["p_deal_in_now"])
        self.assertIsNone(row["q"])
        for bad in (-1, 682, 683, 684, 80):
            fast["actions"][0]["action_id"] = bad
            with self.assertRaises(ValueError):
                decode_actions(fast)

    def test_red_and_draw_origin(self):
        red, hand, draw = (_act(AT.DISCARD, i) for i in (16, 17, 18))
        obs = _obs(red, hand, draw)
        for tile, origin, expected in [("5mr", False, red), ("5m", False, hand), ("5m", True, draw)]:
            move = dict(type="dahai", pai=tile, tsumogiri=origin)
            self.assertIs(resolve_legal(move, obs), expected)
        self.assertIs(resolve_legal(dict(type="reach_dahai", pai="5m", tsumogiri=True), obs), draw)
        with self.assertRaises(ValueError):
            resolve_legal(dict(type="dahai", pai="5m"), obs)
        with self.assertRaises(ValueError):
            resolve_legal(dict(type="dahai", pai="5mr", tsumogiri=True), obs)

    def test_calls_and_special(self):
        cases = [
            (dict(type="chi", pai="3m", consumed=["5mr", "4m"]),
             _act(AT.CHI, 8, [12, 16]), _act(AT.CHI, 8, [12, 17])),
            (dict(type="pon", pai="5m", consumed=["5mr", "5m"]),
             _act(AT.PON, 19, [17, 16]), _act(AT.PON, 19, [17, 18])),
            (dict(type="daiminkan", pai="5m", consumed=["5m", "5m", "5mr"]),
             _act(AT.DAIMINKAN, 19, [16, 17, 18]), _act(AT.PON, 19, [16, 17])),
            (dict(type="ankan", consumed=["5m"]*3 + ["5mr"]),
             _act(AT.ANKAN, None, range(16, 20)), _act(AT.ANKAN, None, range(20, 24))),
            (dict(type="kakan", pai="5mr", consumed=["5m"]*3),
             _act(AT.KAKAN, 16), _act(AT.KAKAN, 17)),
            (dict(type="hora", actor=0, target=2), _act(AT.RON, target=2), _act(AT.TSUMO)),
            (dict(type="hora", actor=0, target=0), _act(AT.TSUMO), _act(AT.RON)),
            (dict(type="ryukyoku"), _act(AT.KYUSHU_KYUHAI), _act(AT.PASS)),
            (dict(type="none"), _act(AT.PASS), _act(AT.PON)),
        ]
        for move, good, bad in cases:
            with self.subTest(move=move):
                self.assertIs(resolve_legal(move, _obs(bad, good)), good)
                event = deepcopy(move)
                if "consumed" in event:
                    event["consumed"].reverse()
                row = dict(mjai=move)
                self.assertIs(resolve_actual(event, [row]), row)
                with self.assertRaises(ValueError):
                    resolve_legal(move, _obs(bad))


class _Session:
    def __init__(self):
        self.events = []

    def feed(self, event, need_outcome):
        self.events.append(event)
        return _analysis() if event["type"] == "tsumo" and event["actor"] == 0 else None

    def reset_hand(self):
        self.events.clear()

    def clone(self):
        return deepcopy(self)

    def close(self):
        self.events.clear()


class StateTests(unittest.TestCase):
    def test_idle_live_sessions_are_exclusive_reset_and_bounded(self):
        def open_session(seat, bot):
            session = _Session()
            session.bot, session.seat = bot, seat
            session.runner = Mock()
            session.close = Mock()
            return session

        engine = NS(device="cuda", bot="C", open_session=Mock(side_effect=open_session))
        with patch("backend.ai.satori_engine.load_bundle", return_value=engine), \
                patch("backend.ai.satori_engine.live_runner", side_effect=lambda runner: runner), \
                SatoriModel() as model:
            active = [PlayerState(p, model, live=True) for p in range(4)]
            sessions = [s._session for s in active]
            with PlayerState(0, model) as probe:
                other = probe._session
                self.assertIsNot(other, sessions[0])
                other.events.append({"type": "end_game"})
                other.hand = 2
            with PlayerState(0, model) as next_probe:
                self.assertIs(next_probe._session, other)
                self.assertEqual((other.events, other.hand), ([], -1))
                other.runner.resume.assert_called_once()
            for state in active:
                state.close()
            sessions[0].close.assert_called_once()
            for p in range(4):
                with PlayerState(p, model) as state:
                    self.assertIs(state._session, sessions[p] if p else other)
            self.assertEqual(engine.open_session.call_count, 5)
        for session in sessions + [other]:
            session.close.assert_called_once()

    def test_private_incremental_cache_and_fork(self):
        events = _sample()
        changed = deepcopy(events)
        changed[0]["tehais"][2] = ["C"] * 13
        changed[0]["wall"] = ["changed"]
        self.assertEqual(visible_event(events[0], 0), visible_event(changed[0], 0))
        self.assertEqual(visible_event(events[1], 1)["pai"], "?")
        self.assertNotIn("wall", visible_event(events[0], 0))
        engine = NS(bot="C", open_session=lambda *_: _Session())
        with PlayerState(0, engine) as state:
            state.update_events(events, sequence=1)
            state.update_events(events, sequence=1)
            self.assertEqual(state.event_count, 2)
            self.assertIs(state.decision(), state.decision())
            self.assertEqual(len(state._session.events), 2)
            self.assertEqual(state.last_self_tsumo(), "5mr")
            with state.clone() as other:
                other.update(dict(type="reach", actor=0))
                other.update(dict(type="dahai", actor=0, pai="5mr", tsumogiri=True))
                other.update(dict(type="reach_accepted", actor=0))
                self.assertTrue(other.self_riichi_accepted)
                self.assertFalse(state.self_riichi_accepted)
                self.assertEqual(other.event_count, 5)
                self.assertEqual(state.event_count, 2)
                self.assertEqual(len(other.waits), 34)
            state.reset_hand()
            self.assertEqual((state.event_count, state.last_decision, state.at_turn), (0, None, 0))
        with self.assertRaises(RuntimeError):
            state.update_events(events)


class SchedulerTests(unittest.TestCase):
    def test_direct_runner_releases_on_error_and_excludes_nested_allocation(self):
        from contextlib import nullcontext
        from backend.ai.satori_batch import CudaBatchRunner
        a, b = Mock(), Mock()
        first, second = CudaBatchRunner(a), CudaBatchRunner(b)
        with patch.dict("sys.modules", torch=NS(cuda=Mock())), \
                patch("backend.ai.satori_batch._budget", return_value=nullcontext()):
            self.assertIs(first.alloc(192), first)
            with self.assertRaises(RuntimeError):
                second.alloc(192)
            b.alloc.assert_not_called()
            first.close()
            b.alloc.side_effect = MemoryError()
            with self.assertRaises(MemoryError):
                second.alloc(192)
            b.close.assert_called_once()
            a.iter_batches.return_value = iter([range(192), range(192, 200)])
            self.assertEqual([len(x) for x in first.iter_batches(200)], [192, 8])
            first.close()
            self.assertEqual(a.close.call_count, 2)

    def test_model_switch_and_direct_shard_evict_idle_graph(self):
        from contextlib import nullcontext
        from backend.analysis.rollout_driver import actor_lane
        from backend.ai.satori_batch import GPU_ROLLOUT_SLOT

        def model():
            engine = NS(device="cuda", bot="C", projector=Mock())
            return NS(engine=engine, is_cuda=True, _actor_scheduler=None)

        a, b = model(), model()
        def allocate(width, graph):
            for old in allocations:
                old.close.assert_called_once()
            runner = Mock(n=width)
            runner.iter_batches.return_value = iter([range(width)])
            allocations.append(runner)
            return runner

        allocations = []
        cuda = Mock()
        cuda.memory_reserved.return_value = 3 << 30
        cuda.memory_allocated.return_value = 2 << 30
        with patch.dict("sys.modules", torch=NS(cuda=cuda)), \
                patch("backend.ai.satori_batch._budget", return_value=nullcontext()), \
                patch.object(RolloutScheduler, "_new", side_effect=allocate), \
                patch.object(RolloutScheduler, "_allocate_shard", side_effect=lambda n: allocate(n, True)):
            with actor_lane(a) as initial:
                self.assertEqual(initial.size, 96)
            stale = GPU_ROLLOUT_SLOT._timer
            with actor_lane(a) as warm:
                self.assertIs(initial, warm)
                self.assertFalse(SatoriModel.release_rollout_cache(a))
            self.assertFalse(GPU_ROLLOUT_SLOT.evict(a, stale))
            with actor_lane(b) as second:
                self.assertIsNone(a._actor_scheduler)
                self.assertTrue(initial._closed)
            self.assertIs(b._actor_scheduler, second)
            with RolloutScheduler(b) as direct:
                shards = direct.iter_batches(192)
                self.assertEqual(len(next(shards)), 192)
                self.assertTrue(second._closed)
                self.assertIsNone(b._actor_scheduler)
                direct.cancel()
                self.assertIsNone(GPU_ROLLOUT_SLOT.active)
                shards.close()
            with actor_lane(b, large=True) as wide:
                self.assertEqual(wide.size, 192)
            self.assertTrue(GPU_ROLLOUT_SLOT.evict(b, GPU_ROLLOUT_SLOT._timer))
            self.assertFalse(SatoriModel.release_rollout_cache(b))
            self.assertEqual(len(allocations), 4)
            allocations[-1].close.assert_called_once()

    def test_sequence_batches_charge_padding_without_splitting_histories(self):
        from backend.ai.satori_batch import _sequence_batches
        rows = [(i, range(n), []) for i, n in enumerate([80]*24 + [128]*8 + [1000])]
        batches = list(_sequence_batches(rows))
        self.assertEqual([len(batch) for batch in batches], [12, 12, 7, 1, 1])
        self.assertEqual([row for batch in batches for row in batch], rows)

    def test_sequence_retry_preserves_world_indices_and_clipped_regret(self):
        from contextlib import nullcontext
        class Array(np.ndarray):
            def numpy(self):
                return np.asarray(self)
            def to(self, *args, **kwargs):
                return self
            float = cpu = to

        fake = NS(empty=lambda shape, dtype, **kw: np.empty(shape, dtype).view(Array),
                  uint8=np.uint8, int16=np.int16, inference_mode=nullcontext,
                  cat=lambda rows: np.concatenate(rows).view(Array), stack=np.stack,
                  cuda=NS(OutOfMemoryError=MemoryError, empty_cache=Mock()))
        calls = []
        def forward(cells, masks, need_outcome):
            calls.append(len(cells))
            if len(cells) > 3:
                raise MemoryError()
            logits = np.zeros(masks.shape)
            logits[:, :, 20] = cells[:, :, 0, 0]
            return dict(logits=logits)

        def project(proj, raw, seat, emit):
            moves = [(20, dict(type="dahai", pai="2m"))]
            if raw["world"]:
                moves.append((0, dict(type="dahai", pai="1m")))
            return NS(cells=np.full((39,72), raw["world"]), mask=np.zeros(684), actions=moves)

        engine = NS(device="cuda", bot="C", projector=Mock(), model=NS(forward_sequence=forward))
        histories = [[dict(world=i)] for i in range(6)]
        with patch.dict("sys.modules", torch=fake), patch("backend.ai.satori_batch.project", project), \
                patch("backend.ai.satori_batch._budget", return_value=nullcontext()), RolloutScheduler(engine) as lane:
            result = lane.sequence_gaps(histories, {0: [(1, 0)]})
        self.assertEqual(calls, [6, 3, 3])
        self.assertEqual(result.tolist(), [4., 1., 2., 3., 4., 4.])

    def test_ragged_menus_only_read_requested_final_frames(self):
        engine = NS(device="cpu", bot="C")
        runner = Mock(n=4)
        runner.step_batch.side_effect = lambda c, m, **kw: dict(logits=m, probabilities=m)
        engine.model = Mock()
        def compact(rings, cells, masks, **kwargs):
            return NS(logits=masks, probabilities=masks)
        engine.model.advance_batch.side_effect = compact
        runner.rings = [None]*4
        def project(proj, raw, seat, emit, *, buffer_slot=None):
            m = np.zeros(684, dtype=np.uint8)
            m[680] = 1
            return NS(mask=m, cells=np.zeros((39, 72), np.int16),
                      actions=[(680, dict(type="none", actor=seat))] if emit else ())
        with RolloutScheduler(engine) as lane, patch("backend.ai.satori_batch.project", project):
            lane.size, lane._runner, lane._last = 4, runner, [None]*4
            lane._projectors = [Mock() for _ in range(4)]
            tick = {"type": "dora"}
            menus = lane.advance_menus([[tick]*10, [tick], [tick]*2, None], requested={0, 1})
            self.assertEqual([len(m) for m in menus], [1, 1, 0, 0])
            self.assertEqual([m[0]["mjai"]["actor"] for m in menus[:2]], [0, 1])

    def test_idle_cache_and_transient_oom_keep_graph_width(self):
        from backend.ai.satori_batch import _budget
        gib = 1 << 30
        mem = Mock()
        mem.get_per_process_memory_fraction.return_value = .75
        mem.memory_allocated.return_value = gib // 2
        mem.memory_reserved.return_value = 3 * gib
        cuda = NS(memory=mem, current_device=lambda: 0, OutOfMemoryError=MemoryError,
                  get_device_properties=lambda _: NS(total_memory=12 * gib))
        attempts = []

        def allocate(width, graph):
            attempts.append((width, graph, mem.empty_cache.call_count))
            if len(attempts) == 1:
                raise MemoryError("transient allocation failure")
            return NS(n=width)

        with patch.dict("sys.modules", torch=NS(cuda=cuda)), \
                RolloutScheduler(NS(device="cuda", bot="C")) as scheduler:
            with patch.object(scheduler, "_new", allocate), _budget(True):
                self.assertEqual(scheduler._allocate_shard(192).n, 192)
            self.assertEqual(attempts, [(192, True, 1), (192, True, 2)])
            limits = [c.args[0] for c in mem.set_per_process_memory_fraction.call_args_list]
            self.assertEqual(limits, [4.5 / 12, .75])
            mem.memory_allocated.return_value = int(4.5 * gib) + 1
            with self.assertRaises(MemoryError), _budget(True):
                self.fail("live allocations exceeded the hard limit")

    def test_shards_and_one_prefix_forward(self):
        class Projector:
            def apply(self, event):
                if event["type"] != "tsumo":
                    return None
                mask = np.zeros(684, np.uint8)
                mask[680] = 1
                return NS(cells=np.zeros((39, 72), np.int16), mask=mask,
                          actions=[(680, {"type": "none"})])

            def close(self):
                pass

        class Runner:
            def alloc(self, n):
                self.n = n
                return self

            def reset(self, ids):
                pass

            def step_batch(self, cells, masks, **kwargs):
                calls.append(self.n)
                return dict(logits=masks, probabilities=masks)

            def iter_batches(self, n, *, root, group_size):
                for start in range(0, n, self.n):
                    roots.append(root)
                    yield range(start, start+self.n)

            def close(self):
                self.n = 0

        engine = NS(device="cpu", bot="C", projector=lambda *_: Projector(),
                    create_batch_runner=lambda **kw: Runner())
        for count in (80, 500):
            calls, roots, seen = [], [], []
            with RolloutScheduler(engine) as scheduler:
                for shard in scheduler.fork_world(_sample(), count):
                    self.assertEqual(len(shard) % 4, 0)
                    self.assertLessEqual(len(shard), 192)
                    seen.extend(shard)
                    self.assertEqual(scheduler.advance([None]*len(shard))[0]["action_id"], 680)
            self.assertEqual(seen, list(range(4*count)))
            self.assertEqual(calls, [4])
            self.assertTrue(all(root is roots[0] for root in roots))
            self.assertEqual(roots[0].n, 0)
        with RolloutScheduler(engine) as scheduler:
            shards = scheduler.iter_batches(320)
            next(shards)
            scheduler.cancel()
            with self.assertRaises(InterruptedError):
                next(shards)


def _deal():
    env = RiichiEnv(game_mode="4p-red-half", seed=310001)
    obs = env.reset(oya=0)
    return env, obs


def _policy(result):
    return {a["action_id"]: a["policy_prob"] for a in result["actions"]}


@unittest.skipUnless(os.getenv("DOJO_MODEL_TEST") == "1", "host DLL required")
class HardwareTests(unittest.TestCase):
    def test_history_review_batch_and_privacy(self):
        env, _ = _deal()
        events = list(env.mjai_log)
        with SatoriModel(device="cpu") as model:
            self.assertEqual((model.device, model.bot), ("cpu", "C"))
            direct = model.evaluate_history(events, 0)
            self.assertIsNone(model.evaluate_history(events[-1:], 0))
            changed = deepcopy(events)
            start = next(e for e in changed if e["type"] == "start_kyoku")
            start["tehais"][1], start["tehais"][2] = start["tehais"][2], start["tehais"][1]
            start["wall"] = ["C"]*136
            self.assertEqual(_policy(direct), _policy(model.evaluate_history(changed, 0)))
            with PlayerState(0, model) as state:
                state.update_events(events)
                items = [(state, 0, "konten_max")]
                self.assertEqual(model.evaluate_batch_indices(items)[0]["action_id"], direct["best_action_id"])
                self.assertEqual(_policy(model.evaluate_batch(items)[0]), _policy(direct))
                with state.clone() as child:
                    self.assertEqual(_policy(model.evaluate_state(child, 0)), _policy(direct))
                self.assertEqual(state.event_count, len(events))
            report = model.review_hanchan(events)
            self.assertEqual(set(report), set(range(4)))
            self.assertEqual(report[0][-1]["metadata"]["event"], len(events)-1)
            self._compare(direct, report[0][-1], 1e-4)

    def _compare(self, left, right, tol):
        a, b = _policy(left), _policy(right)
        self.assertEqual(a.keys(), b.keys())
        for key in a:
            self.assertAlmostEqual(a[key], b[key], delta=tol)
        self.assertLessEqual(max(a.values()) - a[right["best_action_id"]], 2 * tol)
        for x, y in zip(left["defense"], right["defense"], strict=True):
            self.assertAlmostEqual(x["joint_deal_in_prob"], y["joint_deal_in_prob"], delta=tol)

    def _rollout(self, model, count=8):
        worlds = [_deal() for _ in range(count)]
        prefix = list(worlds[0][0].mjai_log)
        with RolloutScheduler(model, max_batch=4*count) as scheduler:
            for shard in scheduler.fork_world(prefix, count):
                self.assertEqual(len(shard), count*4)
                picks = scheduler.advance([None] * len(shard))
                self.assertTrue(all(p["action_id"] == picks[0]["action_id"] for p in picks[::4]))
                if model.is_cuda and count in (16, 24, 48):
                    self.assertIsNotNone(scheduler._runner.graph)
                # Diverge on an actual legal discard, then compare each child to fresh replay.
                rows = []
                for i, (env, obs) in enumerate(worlds):
                    discards = [a for a in obs[0].legal_actions() if a.action_type == AT.DISCARD]
                    env.step({0: discards[i % len(discards)]})
                    suffix = env.mjai_log[len(prefix):]
                    rows.extend([suffix] * 4)
                picks = scheduler.advance(rows)
                for i, (env, _) in enumerate(worlds):
                    for seat in range(4):
                        direct = model.evaluate_history(env.mjai_log, seat, need_outcome=False)
                        picked = picks[i*4 + seat]
                        if direct is None:
                            self.assertIsNone(picked)
                        else:
                            self.assertIsNotNone(picked)
                            self.assertAlmostEqual(_policy(direct)[picked["action_id"]],
                                                   picked["prob"], delta=.025)
            self.assertIsNone(scheduler._runner)
        self.assertIsNone(scheduler._root)

    def test_eight_worlds_and_cancellation(self):
        with SatoriModel(device="cpu") as model:
            self._rollout(model)
            for n in (80, 500):
                with RolloutScheduler(model, max_batch=8) as s:
                    # Inspect shard geometry without advancing thousands of games.
                    shards = s.iter_batches(n*4)
                    self.assertEqual(next(shards), range(8))
                    s.cancel()
                    with self.assertRaises(InterruptedError):
                        next(shards)
                    self.assertIsNone(s._runner)

    @unittest.skipUnless(os.getenv("DOJO_CUDA_TEST") == "1", "host CUDA required")
    def test_cuda_bf16_parity_and_graph(self):
        import torch
        env, _ = _deal()
        events = list(env.mjai_log)
        with SatoriModel(device="cpu") as cpu, SatoriModel(device="cuda") as gpu:
            self.assertEqual(gpu.device, "cuda", "unexpected DLL fallback")
            a, b = cpu.evaluate_history(events, 0), gpu.evaluate_history(events, 0)
            self._compare(a, b, .025)
            self._compare(a, gpu.review_hanchan(events)[0][-1], .025)
            torch.cuda.reset_peak_memory_stats()
            self._rollout(gpu)
            for tables in (16, 24, 48):
                self._rollout(gpu, tables)
            peak = torch.cuda.max_memory_reserved()
            print(f"Satori torch peak reserved: {peak / 2**30:.3f} GiB")
            self.assertLessEqual(peak, 5 * 2**30)


if __name__ == "__main__":
    unittest.main()
