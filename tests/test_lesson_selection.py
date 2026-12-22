"""Self-contained examples. No checkpoint, service, opponent hands or rollout."""

import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch

from backend.api.schemas import PuzzleReq
from backend.puzzle.lesson_selection import LEVELS, SAMPLE_SIZE, lesson_choices, lesson_rank, practice_goal
from backend.puzzle.puzzle_gen import SatoriModel, PuzzleBank


HAND = "1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 6s E E".split()


def snapshot(gap, *, turn=6, stage="efficiency"):
    actions = [
        dict(idx=i, mjai=dict(type="dahai", pai=p), q=q, prob=prob)
        for i, (p, q, prob) in enumerate([
            ("6s", 0, 48), ("3s", -gap, 26), ("4s", -1, 16), ("E", -1.2, 10)
        ])
    ]
    return dict(stage=stage, turn=turn, shanten=0, waits=[], at_furiten=False,
                board={"human_hand": HAND.copy()}, valid_cands=actions,
                env_snap=None, kyoku_events=[], pov_seat=0, replay={})


class LessonSelection(unittest.TestCase):
    def setUp(self):
        def evaluate_state(state, seat):
            # Empty histories have no observation. Only the selected sample left the pool.
            picked, = (item for item in self.samples if item not in self.bank.pool["efficiency"])
            return {"candidates": deepcopy(picked["valid_cands"])}

        model = SimpleNamespace(tag="test", hw_profile={"batch_rounds": 4}, evaluate_state=evaluate_state)
        with patch.object(SatoriModel, "get", return_value=model):
            self.bank = PuzzleBank()

    def test_same_pool_different_lessons_and_original_grades(self):
        # With identical public signals jade and throne follow turn proximity.
        expected = {"silver": .7, "gold": .35, "jade": .35, "throne": .35}
        with (patch.object(self.bank, "_sample_target_turn", return_value=6),
              patch.object(self.bank, "_rollout_batch_rounds") as generate,
              patch("backend.puzzle.puzzle_gen.extract_hidden_hands", return_value={}),
              patch("backend.puzzle.puzzle_gen.compute_ron_tiles", return_value=[])):
            for level in LEVELS:
                pool = [snapshot(.35), snapshot(.7, turn=7), snapshot(.20, turn=5)]
                self.samples = pool
                before = deepcopy(pool)
                self.bank.pool["efficiency"] = pool.copy()
                puzzle, meta = self.bank._build_one_puzzle("efficiency", 4, level=level)
                self.assertIn(puzzle["puzzle_id"], self.bank._job_metas)
                self.assertNotIn("puzzle_id", meta)
                self.assertEqual(puzzle["level"], level)
                self.assertEqual(meta["ranked"][1]["q"], -expected[level])
                self.assertFalse(meta["ranked"][1]["is_best"])
                self.assertEqual("practice_goal" in puzzle, level != "gold")
                self.assertEqual(pool, before)
                self.assertEqual(len(self.bank.pool["efficiency"]), 2)
            generate.assert_not_called()

    def test_jade_rewards_a_real_safety_speed_trade(self):
        # 6s keeps two-sided 34s, 3s keeps closed 46s. Only 3s is safe.
        sample = snapshot(.30)
        raw, actions = sample["board"], sample["valid_cands"]
        defense = dict(raw, riichi_declared=[False, True, False, False],
                       discards=[[], [{"pai": "3s"}], [], []])
        def rank(board):
            return lesson_rank("jade", "all", 4, board, actions)
        self.assertGreater(rank(defense), rank(raw))
        self.assertEqual(rank(raw), rank(dict(raw, hidden_hands=object(), ron_tiles=["3s"],
                                             replay=object(), result=object())))
        self.assertGreater(rank(dict(raw, dora_markers=["5s"])), rank(raw))

    def test_two_choice_riichi_uses_the_offered_declaration(self):
        actions = snapshot(.25)["valid_cands"]
        actions[2] = dict(q=-.8, mjai={"type": "reach"})
        self.assertGreater(lesson_rank("jade", "riichi", 2, {}, actions),
                           lesson_rank("jade", "riichi", 4, {}, actions))
        prompt = practice_goal("riichi", {}, [dict(mjai_type="dahai"), dict(mjai_type="reach")])
        self.assertIn("立直", prompt)

    def test_offered_actions_preserve_the_topic_and_original_candidates(self):
        calls = [dict(mjai={"type": kind}) for kind in ("chi", "pon", "none")]
        self.assertEqual(lesson_choices("call", 2, {}, calls), [calls[0], calls[2]])
        actions = snapshot(.4)["valid_cands"]
        board = dict(human_hand=HAND, riichi_declared=[False, True, False, False],
                     discards=[[], [{"pai": "4s"}], [], []])
        before = deepcopy(actions)
        for stage in ("safe_fold", "push_fold"):
            self.assertEqual(lesson_choices(stage, 2, board, actions), [actions[0], actions[2]])
        self.assertEqual(actions, before)

    def test_room_preferences_compare_visible_alternatives(self):
        sample = snapshot(.45)
        board, actions = sample["board"], sample["valid_cands"]
        reverse = deepcopy(actions)
        reverse[0]["mjai"], reverse[1]["mjai"] = reverse[1]["mjai"], reverse[0]["mjai"]
        for level, stage, preferred, other in (
            ("silver", "basic_eff", actions, reverse),
            ("throne", "counter_intuitive", reverse, actions),
        ):
            self.assertGreater(lesson_rank(level, stage, 2, board, preferred),
                               lesson_rank(level, stage, 2, board, other))
        self.assertTrue(lesson_rank("silver", "basic_eff", 2, board, actions)[0])
        self.assertFalse(lesson_rank("silver", "basic_eff", 2, board, snapshot(.44)["valid_cands"])[0])
        self.assertTrue(lesson_rank("gold", "shape_value", 2, dict(board, dora_markers=["5s"]), actions)[0])

    def test_shared_pools_and_fast_gold(self):
        for stage, level, bucket in (("basic_eff", "silver", "efficiency"),
                                     ("shape_value", "gold", "efficiency"),
                                     ("counter_intuitive", "throne", "all")):
            self.assertNotIn(stage, self.bank.pool)
            item = snapshot(.5)
            self.bank.pool[bucket] = [item]
            self.assertIs(self.bank._pop_matching(stage, 4, level=level), item)
        self.bank.pool["all"] = [snapshot(.2), snapshot(.35)]
        with patch("backend.puzzle.puzzle_gen.lesson_rank", side_effect=AssertionError):
            picked = self.bank._pop_matching("all", 2)
            self.assertEqual(picked["valid_cands"][1]["q"], -.35)

    def test_windows_keep_close_calls_and_accept_new_bad_boundary(self):
        for gap in (.2, .25, .45, 1.25):
            actions = snapshot(gap)["valid_cands"]
            actions[2]["q"], actions[3]["q"] = -1.3, -1.6
            for count in (2, 4, 0):
                self.assertTrue(self.bank._matches_window(actions, count))
        self.assertFalse(self.bank._matches_window(snapshot(.05)["valid_cands"], 2))

    def test_legacy_requests_normalize_before_prefetch(self):
        self.assertEqual(PuzzleReq().level, "gold")
        with patch.object(self.bank, "start_worker"), patch.object(
                self.bank, "_build_one_puzzle", return_value=({}, {})) as build:
            for old, topic, room, stage in (("guided", "early", "silver", "basic_eff"),
                                             ("standard", "efficiency", "gold", "shape_value"),
                                             ("standard", "mid", "gold", "all"),
                                             ("challenge", "late", "jade", "defense")):
                req = PuzzleReq(level=old, stage=topic)
                self.bank.get_puzzle(req.stage, req.num_choices, req.level)
                build.assert_called_with(stage, 4, level=room)

    def test_same_scenario_short_pool_and_sample_cap(self):
        call = snapshot(.25, stage="call")
        call["valid_cands"] = [dict(q=0, prob=60, mjai={"type": "pon"}),
                               dict(q=-.25, prob=40, mjai={"type": "none"})]
        self.bank.pool["call"] = [call]
        self.assertIs(self.bank._pop_matching("call", 4, level="jade"), call)
        pool = self.bank.pool["efficiency"] = [snapshot(.24) for _ in range(20)]
        with patch("backend.puzzle.puzzle_gen.lesson_rank", wraps=lesson_rank) as rank:
            self.bank._pop_matching("efficiency", 0, level="silver")
            self.assertEqual(rank.call_count, SAMPLE_SIZE)
            self.assertEqual(len(pool), 19)

    def test_bounded_fallback_never_borrows_a_scenario_or_wrong_size(self):
        short = snapshot(.25)
        short["valid_cands"] = short["valid_cands"][:2]
        self.bank.pool["all"] = [snapshot(.8)]
        self.bank.pool["efficiency"] = [short]
        with patch.object(self.bank, "_rollout_batch_rounds", return_value=[]) as generate:
            with self.assertRaises(RuntimeError):
                self.bank._build_one_puzzle("efficiency", 4, level="silver")
            self.assertEqual(generate.call_count, 4)
            self.assertEqual(len(self.bank.pool["all"]), 1)
            self.assertEqual(len(self.bank.pool["efficiency"]), 1)

    def test_pop_purges_same_kyoku_seed_across_buckets(self):
        s1a = dict(snapshot(.4), turn=6, replay={"seed": 111})
        s1b = dict(snapshot(.4), turn=7, replay={"seed": 111})
        s2 = dict(snapshot(.4), turn=8, replay={"seed": 222})
        self.bank.pool["all"] = [s1a, s1b, s2]
        self.bank.pool["efficiency"] = [s1b, s2]
        first = self.bank._pop_matching("all", 4, target_turn=6, level="gold")
        self.assertEqual(first["replay"]["seed"], 111)
        # Same kyoku seed must be purged from every bucket and blocked from re-serving.
        self.assertEqual([x["replay"]["seed"] for x in self.bank.pool["all"]], [222])
        self.assertEqual([x["replay"]["seed"] for x in self.bank.pool["efficiency"]], [222])
        self.bank.pool["all"].append(dict(snapshot(.4), turn=6, replay={"seed": 111}))
        second = self.bank._pop_matching("all", 4, target_turn=6, level="gold")
        self.assertEqual(second["replay"]["seed"], 222)

    def test_foreground_miss_pauses_prefetch_until_success_or_failure(self):
        def build(stage, choices, level):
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

    def test_prefetch_keys_and_unknown_level(self):
        with patch.object(self.bank, "start_worker"), patch.object(self.bank, "_build_one_puzzle") as build:
            for level in LEVELS:
                self.bank._prefetch_target = ("all", 4, level)
                self.bank._next_ready = {"level": level}
                puzzle = self.bank.get_puzzle(level=level)
                self.assertEqual(puzzle["level"], level)
                self.assertIsNone(self.bank._next_ready)
                self.assertFalse(self.bank._jobs)
            with self.assertRaises(ValueError):
                self.bank.get_puzzle(level="unexpected")
            build.assert_not_called()


class PublicDefense(unittest.TestCase):
    def setUp(self):
        self.board = dict(
            human_hand="1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 5s 8s E E".split(),
            melds=[[], [{"type": "chi"}, {"type": "pon"}], [], []],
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

    def test_open_threat_including_tenpai_but_not_concealed_kan(self):
        self.board["melds"][1][1]["type"] = "ankan"
        self.assertNotIn("defense", self.classify()[1])
        self.board["melds"][1][1]["type"] = "kakan"
        self.assertIn("defense", self.classify()[1])
        self.board["human_hand"] = HAND.copy()
        self.assertIn("defense", self.classify()[1])

    def test_safe_fold_needs_common_tile_and_push_fold_needs_tension(self):
        env = SimpleNamespace(round_wind=1, kyoku_idx=3)
        self.board["human_hand"] = HAND.copy()
        self.board["discards"][1] = [{"pai": "3s"}]
        actions = snapshot(.4)["valid_cands"][:2]
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "safe_fold", "push_fold", "all_last"])
        self.board["discards"][1] = [{"pai": "6s"}]
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "safe_fold", "all_last"])
        self.board["melds"][1] = []
        _, tags, _ = PuzzleBank._classify_scenarios(env, actions, self.board)
        self.assertEqual(tags, ["all", "all_last", "efficiency"])

    def test_passed_tiles_only_after_riichi_and_only_against_that_seat(self):
        self.board["discards"][2] = [{"pai": "5mr"}]
        self.board["reach_offsets"][1] = [0, 1, 0, 0]
        self.assertIn("defense", self.classify()[1])  # Open hand, no riichi
        self.board["melds"][1] = []
        self.board["riichi_declared"][1] = True
        self.assertNotIn("defense", self.classify()[1])  # Red five covers normal five
        self.board["reach_offsets"][1] = [0, 1, 1, 0]
        self.assertIn("defense", self.classify()[1])  # Five was discarded earlier

    def test_a_tile_must_cover_every_threat(self):
        self.board["discards"][1] = [{"pai": "1m", "called": True}]
        self.board["riichi_declared"][2] = True
        self.board["discards"][2] = [{"pai": "8p"}]
        self.assertIn("defense", self.classify()[1])
        self.board["discards"][2].append({"pai": "1m"})
        self.assertIn("safe_fold", self.classify()[1])
