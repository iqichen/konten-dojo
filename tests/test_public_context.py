"""Synthetic decision-time evidence, including incomplete legacy snapshots."""

import unittest
from copy import deepcopy

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.analysis.public_context import compare_public_context


def position():
    return {
        "human_hand": ["6m", "3p", "5mr", "5m", "E"],
        "dora_markers": ["4m"],
        "riichi_declared": [False, True, False, False],
        "discards": [[], [{"pai": "6m"}, {"pai": "5m"}], [{"pai": "3p"}], [{"pai": "E"}]],
    }


class DefenseTests(unittest.TestCase):
    def test_relative_seat_and_called_declaration_discard(self):
        events = [
            {"type": "start_kyoku", "tehais": [["4m", "5m"], [], ["6m", "3p"], ["6m"]]},
            {"type": "reach", "actor": 3},
            {"type": "dahai", "actor": 3, "pai": "6m"},
            {"type": "chi", "actor": 0, "target": 3, "pai": "6m", "consumed": ["4m", "5m"]},
        ]
        board = rotate_kyoku_state(reconstruct_kyoku_state(events), 2)
        self.assertTrue(board["discards"][1][0]["called"])
        self.assertFalse(board["discards"][1][0]["riichi"])
        d = compare_public_context(board, "6m", "3p")["defense"]
        self.assertEqual((d["threats"], d["ai_safe"], d["user_safe"]), ([1], [1], []))
        self.assertIn("六万是下家的现物", d["summary"])
        self.assertIn("被鸣走", d["detail"])

    def test_multiple_riichi_distinct_safe_seats_and_symmetric_labels(self):
        board = position()
        board["riichi_declared"] = [True, True, True, True]
        board["discards"][0] = [{"pai": "3p"}]
        board["discards"][3].extend([{"pai": "3p"}, {"pai": "6m"}])
        for a, b, first, second in [("6m", "3p", [1, 3], [2, 3]), ("3p", "6m", [2, 3], [1, 3])]:
            d = compare_public_context(board, a, b)["defense"]
            self.assertEqual(d["threats"], [1, 2, 3])
            self.assertEqual((d["ai_safe"], d["user_safe"]), (first, second))
            self.assertIn("六万是下家、上家的现物", d["summary"])
            self.assertIn("三筒是对家、上家的现物", d["summary"])
            self.assertIn("只对相应一家安全", d["detail"])

    def test_self_and_non_riichi_opponents_do_not_count(self):
        board = position()
        board["riichi_declared"] = [True, False, False, False]
        board["discards"][2][0]["riichi"] = True  # no declaration in the decision snapshot
        d = compare_public_context(board, "6m", "3p")["defense"]
        self.assertEqual(d, {"threats": [], "ai_safe": [], "user_safe": [], "summary": "", "detail": ""})

    def test_equivalent_red_five_and_shared_safety(self):
        board = position()
        d = compare_public_context(board, "5mr", "5m")["defense"]
        self.assertEqual((d["ai_safe"], d["user_safe"]), ([1], [1]))
        self.assertEqual(d["summary"], "")
        self.assertIn("赤五与普通五同种", d["detail"])
        board["human_hand"].remove("5mr")
        board["discards"][1][1]["pai"] = "5mr"
        d = compare_public_context(board, "6m", "5m")["defense"]
        self.assertEqual((d["ai_safe"], d["user_safe"]), ([1], [1]))
        self.assertEqual(d["summary"], "")

    def test_no_hits_cannot_establish_danger(self):
        d = compare_public_context(position(), "3p", "E")["defense"]
        self.assertEqual((d["ai_safe"], d["user_safe"], d["summary"]), ([], [], ""))
        self.assertIn("不能据此判定危险", d["detail"])

    def test_missing_or_corrupt_river_never_means_no_match(self):
        for bad in [None, [], [[]], [[], [], [], []], [[], [{"pai": "6m"}, {}], [], []]]:
            d = compare_public_context(dict(position(), discards=bad), "6m", "3p")["defense"]
            self.assertEqual((d["summary"], d["detail"]), ("", ""))


class DoraTests(unittest.TestCase):
    def test_repeated_indicators_and_red_apply_to_one_tile_only(self):
        board = position()
        board["dora_markers"].append("4m")
        board["human_hand"].append("5m")
        d = compare_public_context(board, "5mr", "5m")["dora"]
        self.assertEqual((d["ai_lost"], d["user_lost"]), (3, 2))
        self.assertIn("切五万比切赤五万多留 1 番", d["summary"])
        self.assertIn("表宝 2 番、赤宝 1 番", d["detail"])
        self.assertIn("不构成役", d["detail"])
        d = compare_public_context(board, "3p", "5mr")["dora"]
        self.assertEqual((d["ai_lost"], d["user_lost"]), (0, 3))
        self.assertIn("切三筒比切赤五万多留 3 番", d["summary"])

    def test_marker_cycles_include_winds_dragons_suits_and_red_fives(self):
        for cycle in (list("ESWN"), list("PFC"), *([str(n) + s for n in range(1, 10)] for s in "mps")):
            for marker, dora in zip(cycle, cycle[1:] + cycle[:1]):
                with self.subTest(marker=marker):
                    board = {"human_hand": [dora, marker], "dora_markers": [marker]}
                    d = compare_public_context(board, dora, marker)["dora"]
                    self.assertEqual((d["ai_lost"], d["user_lost"]), (1, 0))
        for suit in "mps":
            board = {"human_hand": ["6"+suit, "5"+suit], "dora_markers": ["5"+suit+"r"]}
            d = compare_public_context(board, "6"+suit, "5"+suit)["dora"]
            self.assertEqual((d["ai_lost"], d["user_lost"]), (1, 0))

    def test_equal_cost_and_same_discard_have_no_difference_summary(self):
        for a, b in [("5m", "5m"), ("5m", "3p"), ("6m", "E")]:
            d = compare_public_context(dict(position(), dora_markers=["4m", "2p"]), a, b)["dora"]
            self.assertEqual(d["ai_lost"], d["user_lost"])
            self.assertEqual(d["summary"], "")

    def test_missing_evidence_and_exact_red_identity(self):
        for bad in [None, [], ["4m", "?"], [None], ["4m"] * 6]:
            board = dict(position(), dora_markers=bad, dora_tiles=["5m"])
            d = compare_public_context(board, "5mr", "3p")["dora"]
            self.assertEqual(d, {"ai_lost": None, "user_lost": None, "summary": "", "detail": ""})
        missing = position()
        missing["human_hand"].remove("5mr")
        result = compare_public_context(missing, "5mr", "3p")
        self.assertIsNone(result["dora"]["ai_lost"])
        self.assertEqual(result["dora"]["user_lost"], 0)
        for evidence in result.values():
            self.assertEqual((evidence["summary"], evidence["detail"]), ("", ""))

    def test_decision_inputs_are_immutable_and_hidden_fields_irrelevant(self):
        board = position()
        original = deepcopy(board)
        expected = compare_public_context(board, "5mr", "3p")
        self.assertEqual(board, original)
        board.update(hidden_hands={"下家": ["3p"]}, ron_tiles=["3p"], dora_tiles=["3p"],
                     ura_markers=["2p"], wall=["3p"], future_draws=["E"], stage="defense",
                     analysis={"win_rate": 100}, names=["", "上家", "下家", "对家"])
        self.assertEqual(compare_public_context(board, "5mr", "3p"), expected)


if __name__ == "__main__":
    unittest.main()
