"""Host-only integration tests. No model is loaded without an explicit opt-in."""
import json
import os
from pathlib import Path
import random
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from riichienv import ActionType as AT

from backend.ai.satori_actions import TILE_NAMES_37, resolve_legal, selected_row, tile136_to_mjai
from backend.ai.satori_state import seat_rules
from backend.ai.satori_engine import SatoriModel
from backend.analysis.public_rollout import PublicRun
from backend.analysis.public_worlds import PublicPosition
from backend.analysis.rollout_driver import actor_lane
from backend.api.schemas import ImportGameReq, PublicRolloutReq
from backend.engine.session import GameSession
from backend.puzzle.puzzle_gen import PuzzleBank
from backend.replay import paipu_store
from backend.replay.review_paipu import _score_decision, evaluate_all_seats
from backend.teaching.radar import build_teaching_axes

CUDA = os.getenv("DOJO_CUDA_TEST") == "1"
AXES = {"speed", "shape", "win", "value", "safety", "control"}


def pressure():
    fixture = Path(__file__).parent / "fixtures/events/riichi-pressure.json"
    data = json.loads(fixture.read_text(encoding="utf8"))
    return data["events"], data["seat"]


def unique_reach():
    hand = "1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s W W N".split()
    slots = [16*r+i for r in range(3) for i in range(4)] + [48, 52]
    pool = list(range(136))
    random.Random(3104).shuffle(pool)
    fixed = {}
    for pos, pai in zip(slots, hand, strict=True):
        tile = next(t for t in pool if tile136_to_mjai(t) == pai)
        fixed[pos] = tile
        pool.remove(tile)
    return dict(oya=0, wall=[fixed[i] if i in fixed else pool.pop() for i in range(136)])


class RadarContract(unittest.TestCase):
    def test_wait_ids_and_furiten(self):
        env = SimpleNamespace(hands=[list(range(13))], melds=[[]], discards=[[16]],
                              missed_agari_doujun=[False], missed_agari_riichi=[False])
        with patch("backend.ai.satori_state.riichienv.HandEvaluator") as evaluator:
            evaluator.return_value.get_waits.return_value = [4, 33]
            waits, blocked = seat_rules(env, 0)
            self.assertEqual([i for i, hit in enumerate(waits) if hit], [4, 33])
            self.assertTrue(blocked)
            env.discards = [[12]]
            self.assertFalse(seat_rules(env, 0)[1])
            env.missed_agari_doujun[0] = True
            self.assertTrue(seat_rules(env, 0)[1])

    def test_equivalent_physical_copies(self):
        def act(kind, tile, *used):
            return SimpleNamespace(action_type=kind, tile=tile, consume_tiles=used)

        legal = [act(AT.DISCARD, t) for t in (27, 25, 26)]
        obs = SimpleNamespace(drawn_tile=25, legal_actions=lambda: legal)
        move = dict(type="dahai", pai="7m")
        self.assertEqual(resolve_legal(dict(move, tsumogiri=False), obs).tile, 26)
        self.assertEqual(resolve_legal(dict(move, tsumogiri=True), obs).tile, 25)
        with self.assertRaises(ValueError):
            resolve_legal(move, obs)
        legal = [act(AT.PON, 19, 18, 16), act(AT.PON, 19, 17, 18), act(AT.PON, 19, 16, 17)]
        move = dict(type="pon", pai="5m", consumed=["5mr", "5m"])
        self.assertIs(resolve_legal(move, obs), legal[2])
        row = dict(slot=41, mjai=move)
        self.assertIs(selected_row(obs, legal[0], [row]), row)
        with self.assertRaises(ValueError):
            resolve_legal(dict(type="pon", pai="5m"), obs)

    def test_snapshot_is_not_a_prefix(self):
        self.assertEqual(ImportGameReq(seed=1).steps, [])
        with self.assertRaises(ValueError):
            ImportGameReq(seed=1, steps=None)
        with self.assertRaises(ValueError):
            PublicRolloutReq(puzzle_id="live:fixture", n=79)
        payload = {"model": "Satori 2.0", "board": {"turn": 3}}
        with patch.object(paipu_store, "load_entry_bytes", return_value=(
                {"model_tag": payload["model"]}, json.dumps(payload).encode())):
            meta, original = paipu_store.load_entry_payload("fixture")
        self.assertTrue(meta["read_only"])
        self.assertEqual(original, payload)

    def test_review_offsets_and_joint_score(self):
        rd = dict(idx=2, events=[dict(type="tsumo", actor=0, pai="N"),
                                 dict(type="reach", actor=0),
                                 dict(type="dahai", actor=0, pai="N", tsumogiri=True)])
        rows = [dict(action_id=i, idx=slot, label=kind, q=q,
                     mjai=dict(type=kind, actor=0, pai="N", tsumogiri=True))
                for i, slot, kind, q in [(602, 30, "dahai", 0.), (606, 130, "reach_dahai", -2.)]]
        decision = dict(actions=rows)
        scored = _score_decision(rd, 0, 0, 1, decision)
        self.assertEqual((scored["ev_idx"], scored["actual_id"], scored["actual_idx"]), (1, 606, 130))
        self.assertTrue(scored["is_bad"])
        self.assertIsNone(_score_decision(rd, 1, 0, 1, decision))

    def test_no_exposure_is_unknown(self):
        row = dict(action_id=680, action_idx=45, mjai_type="none",
                   model_axes={"deal_in_safety": {"score": 100}})
        data = build_teaching_axes({}, row, {})
        self.assertEqual(set(data["axes"]), AXES)
        for key in ("safety", "control", "speed", "shape"):
            self.assertIsNone(data["axes"][key])
        self.assertIsNone(data["p_deal_in_now"])
        self.assertIsNone(data["conditional_loss"])


@unittest.skipUnless(CUDA or os.getenv("DOJO_MODEL_TEST") == "1", "host model tests")
class BackendE2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = SatoriModel(device="cuda" if CUDA else "cpu")
        cls.addClassCleanup(cls.model.close)
        if cls.model.is_cuda != CUDA:
            raise AssertionError(f"Unexpected backend {cls.model.device_label}")
        getter = patch.object(SatoriModel, "get", return_value=cls.model)
        getter.start()
        cls.addClassCleanup(getter.stop)

    @unittest.skipUnless(CUDA and os.getenv("DOJO_PUZZLE_TEST") == "1", "host puzzle benchmark")
    def test_all_rooms_and_topics(self):
        from collections import Counter
        from backend.puzzle.lesson_quality import level_fit_score
        from backend.puzzle.lesson_selection import ROOM_TOPICS
        bank = PuzzleBank()
        with patch.object(bank, "start_worker"):
            for room, topics in ROOM_TOPICS.items():
                for topic in topics:
                    for attempt in range(3):
                        with self.subTest(room=room, topic=topic, attempt=attempt):
                            start = time.perf_counter()
                            count = (2, 0, 2)[attempt] if topic == "call" else 4
                            puzzle = bank.get_puzzle(topic, count, level=room)
                            ranked = puzzle["ranked"]
                            print(f"{room} {topic} #{attempt+1}: {time.perf_counter()-start:.3f}s "
                                  f"opts={len(ranked)}", flush=True)
                            self.assertEqual(puzzle["lesson_topic"], topic)
                            self.assertEqual(puzzle["stage"], topic)
                            self.assertEqual(puzzle["stage_cn"], bank.SCENARIO_CN[topic])
                            self.assertTrue(bank._in_window(topic, puzzle["turn"], puzzle["shanten"]))
                            self.assertEqual(puzzle["num_choices"], len(ranked) if count else 0)
                            self.assertIsInstance(puzzle["is_counter_intuitive"], bool)
                            if topic == "call":
                                self.assertEqual(len(ranked), 2)
                                self.assertIn("none", {r["mjai_type"] for r in ranked})
                            if room == "throne" and len(ranked) == 4:
                                self.assertLessEqual(ranked[0]["rel_prob"], 40)
                            if topic in ("call", "riichi"):
                                self.assertTrue(2 <= len(ranked) <= 4)
                            else:
                                self.assertEqual(len(ranked), 4)
                            pts = [o["relative_pt"] for o in ranked]
                            self.assertEqual(pts[0], 0)
                            for higher, lower in zip(pts, pts[1:]):
                                self.assertGreater(higher, lower)
                            # Generation can fall back to the wider room window.
                            self.assertIsNotNone(level_fit_score(room, topic, ranked, None, relaxed=True))
                            contrast = [o for o in ranked if o["action_id"] == puzzle["contrast_action_id"]]
                            self.assertEqual(len(contrast), 1)
                            self.assertLess(contrast[0]["relative_pt"], 0)
                            self.assertTrue(contrast[0]["is_contrast"])
                            if (room, topic) != ("silver", "defense"):
                                mass = Counter()
                                for option in puzzle["all_legal"]:
                                    key = (option["mjai_type"], option["pai"], tuple(sorted(option["consumed"])))
                                    mass[key] += option["raw_prob"]
                                self.assertLess(max(mass.values()), .99 * sum(mass.values()))
                            cuts = {o["pai"] for o in puzzle["all_legal"] if o["mjai_type"] == "dahai"}
                            self.assertGreaterEqual(len(ranked), min(4, len(cuts)))
                            self.assertEqual(len({o["action_id"] for o in ranked}), len(ranked))

    def session(self):
        session = GameSession(seed=3104, human_seat=0, init_state=unique_reach())
        self.addCleanup(lambda: [s.close() for s in session.states])
        return session

    def check_axes(self, move):
        self.assertEqual(move["radar_v"], 3)
        self.assertEqual(set(move["teaching_axes"]), AXES)
        self.assertTrue(all(0 <= x <= 100 for x in move["teaching_axes"].values()))
        self.assertEqual(len(move["opponents"]), 3)
        self.assertGreater(move["p_deal_in_now"], 0)
        self.assertGreater(move["conditional_loss"], 0)

    @unittest.skipUnless(CUDA, "CUDA live graph reuse")
    def test_live_graph_reuse_and_isolated_outcome_upgrade(self):
        from contextlib import closing
        from backend.ai.satori_state import PlayerState

        original = self.session()
        runners = [s._session.runner for s in original.states]
        self.assertTrue(all(set(r.graphs) == {False, True} for r in runners))
        events = original.env.mjai_log
        original.close()
        with closing(self.model.engine.open_session(0, self.model.bot)) as eager:
            expected = eager.feed(events, need_outcome=True)
        with PlayerState(0, self.model) as probe:
            self.assertIs(probe._session.runner, runners[0])
            probe.update_events(events, need_outcome=False)
            pos = runners[0].cache.position.item()
            self.assertEqual(probe.decision(True)["actions"], expected["actions"])
            self.assertEqual(runners[0].cache.position.item(), pos)
            with probe.clone() as fork:
                self.assertIsNot(fork._session.runner, runners[0])
                self.assertEqual(fork._session.runner.cache.position.item(), pos)
        # The spare from the isolated upgrade may occupy seat zero.
        with patch("backend.ai.satori_engine.live_runner", side_effect=AssertionError("recapture")):
            replacement = self.session()
            for p in (1, 2, 3):
                self.assertIs(replacement.states[p]._session.runner, runners[p])
            self.assertEqual(replacement.states[0].last_decision["actions"], expected["actions"])

    def test_takeover_batches_only_the_current_hand(self):
        import riichienv
        env = riichienv.RiichiEnv(game_mode="4p-red-half", seed=3104)
        obs = env.reset()
        steps = []
        for _ in range(300):
            actions = {}
            record = {}
            for p, view in obs.items():
                legal = view.legal_actions()
                i = next((i for i, a in enumerate(legal)
                          if a.action_type in (AT.PASS, AT.DISCARD)), 0)
                actions[p] = legal[i]
                record[str(p)] = i
            steps.append(record)
            obs = env.step(actions)
            if env.kyoku_idx and len(env.discards[0]) >= 3 and 0 in obs:
                break
        self.assertTrue(env.kyoku_idx)
        session = GameSession(seed=3104, human_seat=0, defer_sync=True)
        self.addCleanup(session.close)
        from contextlib import ExitStack
        with ExitStack() as stack:
            feeds = [stack.enter_context(patch.object(s._session, "feed", wraps=s._session.feed))
                     for s in session.states]
            session.replay_from_steps(steps)
        self.assertEqual(session.env.mjai_log, env.mjai_log)
        self.assertEqual(session.human_stats["rounds"], 2)
        for state, feed in zip(session.states, feeds):
            self.assertEqual(feed.call_count, 1)
            events = feed.call_args.args[0]
            self.assertEqual(events[0]["type"], "start_kyoku")
            self.assertEqual(events[0]["kyoku"], 2)
            self.assertEqual(events, state._session.events)
        expected = self.model.evaluate_history(env.mjai_log[session.kyoku_start_idx:], 0)
        actual = self.model.evaluate_state(session.states[0], 0)
        self.assertEqual(actual["actions"], expected["actions"])

    def test_joint_live_undo(self):
        s = self.session()
        reach, = [a for a in s.get_ui_state()["legal_actions"] if a["kind"] == "riichi"]
        pending = s.apply_human_action(reach["idx"], reach["action_id"])
        resumed = self.session().replay_from_steps(s.replay_steps)
        self.assertEqual(resumed["legal_actions"], pending["legal_actions"])
        for _ in range(2):
            self.assertIsNone(pending["last_decision"])
            tile, = pending["legal_actions"]
            self.assertEqual(tile["tile"], "N")
            self.assertIsNotNone(tile["action_id"])
            self.assertEqual(tile["action_id"], reach["action_id"])
            state = s.apply_human_action(tile["idx"], tile["action_id"])
            pick = state["last_decision"]["pick"]
            self.check_axes(pick)
            self.assertEqual(pick["action_idx"], 100 + TILE_NAMES_37.index("N"))
            self.assertEqual(s._human_match_eval["decisions"], 1)
            if state["waiting_for_bots"]:
                before = len(s.replay_steps)
                s.step_one_bot()
                self.assertGreater(len(s.replay_steps), before)
            pending = s.undo_last_human_action()
            self.assertEqual(s._human_match_eval["decisions"], 0)
        self.assertIn("riichi", {a["kind"] for a in s.undo_last_human_action()["legal_actions"]})

    def test_cancel_releases_lane(self):
        s = self.session()
        prefix = s.env.mjai_log[s.kyoku_start_idx:]
        with self.assertRaises(InterruptedError):
            with actor_lane(self.model) as lane:
                lane.cancel_check = lambda: True
                lane.seed_worlds([prefix], 2)
        self.assertIsNone(lane._runner)
        self.assertEqual(lane.size, 0)

    def test_forked_prefix_and_private_clocks(self):
        events, seat = pressure()
        position = PublicPosition.from_events(events, seat)
        _, prefix, _ = position.sample(51423)
        with actor_lane(self.model) as lane:
            if CUDA:
                self.assertEqual(lane.size, 96)
                self.assertIsNotNone(lane._runner.graph)
            # Fork a nonempty temporal window. Advance one sibling at a time.
            lane.seed_worlds([prefix[:-1]], 2)
            policies = []
            for start in (0, 4):
                rows = [None] * lane.size
                rows[start:start+4] = [prefix[-1]] * 4
                menu = lane.advance_menus(rows)[start + seat]
                policies.append({a["action_id"]: a["prob"] for a in menu})
            expected = self.model.evaluate_history(events, seat, need_outcome=False)
            self.assertEqual(policies[0].keys(), policies[1].keys())
            self.assertEqual(set(policies[0]), {a["action_id"] for a in expected["actions"]})
            for row in expected["actions"]:
                for policy in policies:
                    self.assertAlmostEqual(policy[row["action_id"]], row["policy_prob"], delta=.02)

    def test_replay_puzzle(self):
        bank = PuzzleBank()
        params = dict(seed=3104, game_mode="4p-red-half", pov_seat=0, steps=[], init_state=unique_reach())
        options = bank.build_puzzle_from_replay(**params)["all_legal"]
        reach, = [o for o in options if o["mjai_type"] == "reach"]
        cut, = [o for o in options if o["mjai_type"] == "dahai" and o["pai"] == "N"]
        self.check_axes(reach)
        self.assertEqual(reach["action_idx"], 100 + cut["action_idx"])
        self.assertNotEqual(reach["action_id"], cut["action_id"])
        for key in ("p_deal_in_now", "conditional_loss", "opponents", "ukeire", "shanten"):
            self.assertEqual(cut[key], reach[key])
        retry = bank.build_puzzle_from_replay(**params, must_include_id=reach["action_id"])
        self.assertEqual([o["action_id"] for o in retry["all_legal"] if o["is_actual"]],
                         [reach["action_id"]])

    @unittest.skipUnless(CUDA and os.getenv("DOJO_PUZZLE_TEST") == "1", "host puzzle benchmark")
    def test_general_room_ten_draws_each(self):
        from backend.puzzle.lesson_quality import level_fit_score
        bank = PuzzleBank()
        with patch.object(bank, "start_worker"):
            for room in ("silver", "gold", "jade", "throne"):
                for i in range(10):
                    with self.subTest(room=room, draw=i+1):
                        start = time.perf_counter()
                        puzzle = bank.get_puzzle("all", 4, level=room)
                        rows = puzzle["ranked"]
                        strict = level_fit_score(room, "all", rows, None) is not None
                        print(f"{room} #{i+1} {time.perf_counter()-start:.3f}s strict={strict} "
                              f"raw={rows[0]['raw_prob']:.2f}% rel={[o['rel_prob'] for o in rows]} "
                              f"pt={[o['relative_pt'] for o in rows]}", flush=True)
                        self.assertEqual((puzzle["stage"], puzzle["stage_cn"], puzzle["lesson_topic"]),
                                         ("all", "综合演练", "all"))
                        self.assertTrue(bank._in_window("all", puzzle["turn"], puzzle["shanten"]))
                        self.assertEqual(sorted(o["letter"] for o in rows), list("ABCD"))
                        self.assertEqual(puzzle["contrast_action_id"], rows[1]["action_id"])
                        self.assertEqual(bank.calc_rel_probs(rows), [o["rel_prob"] for o in rows])
                        self.assertIsNotNone(level_fit_score(room, "all", rows, None, relaxed=True))

    def test_generated_puzzle(self):
        result = PuzzleBank()._build_one_puzzle("all", 2)
        self.assertIsNotNone(result)
        puzzle, meta = result
        self.assertEqual(meta["kyoku_events"][0]["type"], "start_kyoku")
        self.assertEqual(len(puzzle["ranked"]), 2)
        self.assertEqual(puzzle["lesson_topic"], "all")
        self.assertTrue(puzzle["all_legal"])
        for option in puzzle["all_legal"]:
            self.assertEqual(set(option["teaching_axes"]), AXES)
            self.assertIn(option["action_id"], range(682))

    def test_four_seat_hanchan(self):
        s = self.session()
        env, observations = s.env, s.obs_map
        # A deterministic complete game, including a real joint declaration.
        for tick in range(4000):
            if env.done():
                break
            actions = {}
            for seat, obs in observations.items():
                legal = obs.legal_actions()
                if not legal:
                    continue
                priorities = [AT.RIICHI] if tick == 0 else [AT.RON, AT.TSUMO, AT.PASS, AT.DISCARD]
                actions[seat] = min(legal, key=lambda a: (
                    priorities.index(a.action_type) if a.action_type in priorities else 99,
                    a.tile != obs.drawn_tile))
            observations = env.step(actions)
        self.assertTrue(env.done())
        game = s._export_full_game_mjai_unlocked()
        start = time.perf_counter()
        with patch.object(self.model, "review_hanchan", wraps=self.model.review_hanchan) as review:
            report = evaluate_all_seats(game, self.model)
            review.assert_called_once()
        print(f"four seats, {report['num_rounds']} hands, {time.perf_counter()-start:.3f}s")
        self.assertEqual(report["model_tag"], "satori-3.0")
        self.assertEqual(len(report["seats"]), 4)
        self.assertTrue(all(r["decisions"] > 0 for r in report["seats"]))

    @unittest.skipUnless(CUDA, "CUDA sequence parity")
    def test_world_score_sequence_matches_incremental(self):
        from backend.analysis.public_rollout import _evidence_sites, _plausibility
        from types import SimpleNamespace
        events, seat = pressure()
        position = PublicPosition.from_events(events, seat)
        histories = [position.sample(51423+i)[1] for i in range(3)]
        sites = _evidence_sites(position.events, seat)
        self.assertTrue(sites)
        with actor_lane(self.model) as lane:
            full = lane.sequence_gaps(histories, {
                actor: [(i - int(histories[0][i-1]["type"] == "reach"),
                         tile + 100 * (histories[0][i-1]["type"] == "reach"))
                        for i, p, tile in sites if p == actor]
                for actor in {p for _, p, _ in sites}
            }) / len(sites)
            incremental = _plausibility(self.model, histories, sites,
                                        SimpleNamespace(size=lane.size, advance_menus=lane.advance_menus))
        for x, y in zip(full, incremental):
            self.assertAlmostEqual(x, y, delta=.10)

    def test_paired_public_run(self):
        events, seat = pressure()
        menu = self.model.evaluate_history(events, seat)["actions"]
        first, other = [a for a in menu if a["mjai_type"] in ("dahai", "reach")][:2]
        base = None
        for n in ([80, 500] if os.getenv("DOJO_500_TEST") == "1" else [80]):
            if CUDA:
                import torch
                torch.cuda.synchronize()
                torch.cuda.empty_cache()
                torch.cuda.reset_peak_memory_stats()
            start = time.perf_counter()
            run = PublicRun(events, seat, n, self.model)
            self.assertEqual(run.completed, 0)
            result = run.compute(first, other, None)
            if CUDA:
                torch.cuda.synchronize()
            elapsed = time.perf_counter() - start
            peak = torch.cuda.max_memory_reserved() / 2**30 if CUDA else 0
            report = result["report"]
            pairs = report["comparison"]["n"]
            print(f"{n} worlds ({n} new), {pairs} pairs, "
                  f"{elapsed:.3f}s, CUDA reserved peak {peak:.3f} GiB")
            self.assertEqual(pairs, n)
            self.assertEqual(report["diagnostics"]["selected"], n)
            self.assertTrue(report["diagnostics"]["policy_weighted"])
            self.assertEqual(result["data"][str(other["action_id"])]["paired_n"], n)
            self.assertLessEqual(peak, 5)
            if CUDA:
                self.assertIsNotNone(self.model._actor_scheduler, "actor graph was not retained")
                runner = self.model._actor_scheduler._runner
                reserved = torch.cuda.memory_reserved() / 2**30
                print(f"Idle reserved {reserved:.3f} GiB, actor batch {runner.n}")
                self.assertLessEqual(reserved, 3.5)
                self.assertEqual(runner.n, 192 if n == 500 else 96)
                self.assertIsNotNone(runner.graph)
                if base is not None:
                    self.assertNotEqual(base, runner.n)
                base = runner.n


if __name__ == "__main__":
    unittest.main()
