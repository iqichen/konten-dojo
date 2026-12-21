"""Hand-checked closed hands. No model, saved replays, or simulator needed."""

import unittest
from copy import deepcopy

from backend.analysis.dama_evidence import evaluate_dama
from backend.analysis.intent_analyzer import compute_discard_comparison


def board_for(tiles, seat="南", round_label="东1局"):
    winds = "东南西北"
    start = winds.index(seat)
    return {
        "human_hand": tiles.split(),
        "round_label": round_label,
        "oya": (-start) % 4,
        "seat_winds": list(winds[start:] + winds[:start]),
        "riichi_declared": [False] * 4,
        "discards": [[], [], [], []],
        "melds": [[], [], [], []],
    }


class DamaEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.two_sided = [{"pai": "2s", "rem": 4}, {"pai": "5s", "rem": 4}]
        self.shanpon = [{"pai": "1s", "rem": 2}, {"pai": "P", "rem": 2}]
        self.mixed = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 1s 1s P P N")

    def test_value_pair_blocks_pinfu_and_bonus_tiles_are_not_yaku(self):
        board = board_for("1m 2m 3m 4m 5mr 6m 7p 8p 9p 3s 4s E E N")
        board["dora_markers"] = ["4m"]  # red five is also dora
        result = evaluate_dama(board, "N", self.two_sided)
        self.assertEqual(result["with_yaku"], [])
        self.assertEqual(result["without_yaku"], ["2s", "5s"])
        self.assertIn("无役", result["summary"])
        self.assertIn("宝牌不算役", result["detail"])
        self.assertIn("河底", result["detail"])
        self.assertIn("抢杠", result["detail"])

    def test_non_value_pair_allows_pinfu_both_sides(self):
        board = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s W W N")
        result = evaluate_dama(board, "N", self.two_sided)
        self.assertEqual(result["with_yaku"], ["2s", "5s"])
        self.assertIn("平和", result["detail"])

    def test_only_red_copy_remains_and_red_is_not_a_yaku(self):
        board = board_for("1m 2m 3m 4p 5p 5p 5p 6p 7s 8s 9s E E N")
        # 456p + 55p also gives a shanpon wait with the east pair.
        waits = [{"pai": "5p", "rem": 1}, {"pai": "E", "rem": 2}]
        result = evaluate_dama(board, "N", waits)
        self.assertEqual(result["without_yaku"], ["5p"])
        self.assertEqual(result["with_yaku"], ["E"])
        board["human_hand"][-1] = "5p"  # four non-red copies cannot coexist
        waits[0]["rem"] = 0
        self.assertIsNone(evaluate_dama(board, "5p", waits))

    def test_pair_of_fives_can_discard_either_copy(self):
        board = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s E E 5mr")
        for discard in ("5m", "5mr"):
            result = evaluate_dama(board, discard, self.two_sided)
            self.assertEqual(result["without_yaku"], ["2s", "5s"])

    def test_wind_triplet_depends_on_seat_and_round(self):
        hand = "E E E 1m 2m 3m 6p 7p 8p 3s 4s 1s 1s N"
        for seat, round_label, yaku in [
            ("南", "东3局", "场风"),
            ("东", "南4局", "自风"),
            ("西", "南1局", None),
        ]:
            with self.subTest(seat=seat, round_label=round_label):
                result = evaluate_dama(board_for(hand, seat, round_label), "N", self.two_sided)
                self.assertEqual(result["with_yaku"], ["2s", "5s"] if yaku else [])
                if yaku:
                    self.assertIn(yaku, result["detail"])

    def test_partial_yaku_does_not_cancel_furiten(self):
        self.mixed["discards"][0].append({"pai": "1s"})
        comparison = compute_discard_comparison(self.mixed, "N", "N")
        self.assertTrue(comparison["ai_furiten"])
        result = evaluate_dama(self.mixed, "N", comparison["ai_waits"])
        self.assertEqual(result["with_yaku"], ["P"])
        self.assertEqual(result["without_yaku"], ["1s"])
        self.assertIn("仅白", result["summary"])
        self.assertIn("振听另判", result["detail"])

    def test_exhausted_kinds_in_shape_only(self):
        self.shanpon[1]["rem"] = 0
        result = evaluate_dama(self.mixed, "N", self.shanpon)
        self.assertEqual(result["with_yaku"], ["P"])
        self.assertIn("无役", result["summary"])
        self.assertNotIn("白", result["detail"])
        self.shanpon[0]["rem"] = 0
        self.assertIn("见尽", evaluate_dama(self.mixed, "N", self.shanpon)["summary"])

    def test_seven_pairs_and_kokushi(self):
        pairs = board_for("1m 1m 8m 8m 2p 2p 9p 9p 4s 4s 7s 7s E N")
        result = evaluate_dama(pairs, "N", [{"pai": "E", "rem": 3}])
        self.assertIn("七对子", result["detail"])
        kinds = "1m 9m 1p 9p 1s 9s E S W N P F C"
        kokushi = board_for(kinds + " 5sr")
        waits = [{"pai": p, "rem": 3} for p in kinds.split()]
        result = evaluate_dama(kokushi, "5sr", waits)
        self.assertEqual(result["with_yaku"], kinds.split())
        self.assertIn("国士", result["detail"])

    def test_reject_missing_or_inconsistent_public_information(self):
        for key in ("seat_winds", "round_label", "melds", "riichi_declared"):
            board = self.mixed.copy()
            del board[key]
            self.assertIsNone(evaluate_dama(board, "N", self.shanpon))
        for changes in ({"oya": 0}, {"round_label": "未知"}, {"riichi_declared": [True]},
                        {"melds": [[{"type": "ankan"}]]}, {"melds": [[{"type": "pon"}]]}):
            self.assertIsNone(evaluate_dama(self.mixed | changes, "N", self.shanpon))
        self.assertIsNone(evaluate_dama(self.mixed, "5mr", self.shanpon))
        for waits in ([], self.shanpon[:1], self.shanpon * 2, self.two_sided,
                      [self.shanpon[0], {"pai": "P", "rem": 3}]):
            self.assertIsNone(evaluate_dama(self.mixed, "N", waits))

    def test_hidden_or_future_data_has_no_effect(self):
        original = deepcopy(self.mixed)
        expected = evaluate_dama(self.mixed, "N", self.shanpon)
        self.assertEqual(original, self.mixed)
        self.mixed.update(hidden_hands=[["P"]], wall=["1s"], future_draws=["P"], ron_tiles=["N"])
        self.assertEqual(evaluate_dama(self.mixed, "N", self.shanpon), expected)


if __name__ == "__main__":
    unittest.main()
