"""Hand-checkable four-player positions. No model inference or replay files."""

from copy import deepcopy
import unittest

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.analysis.intent_analyzer import compute_discard_comparison, compute_discard_ukeire, count_visible_tiles


def board(tiles, **fields):
    return {"human_hand": tiles.split(), **fields}


TENPAI = "1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 6s E E"
ISHANTEN = "1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 6s E E"


class TestTileMath(unittest.TestCase):
    def test_two_sided_vs_closed_wait(self):
        # Cut 6s to keep 34s, or 3s to keep 46s.
        b = board(TENPAI)
        cmp = compute_discard_comparison(b, "6s", "3s")
        self.assertEqual((cmp["ai_shanten"], cmp["user_shanten"]), (0, 0))
        self.assertEqual((cmp["ai_ukeire"], cmp["user_ukeire"], cmp["ukeire_diff"]), (8, 4, 4))
        self.assertEqual(cmp["ai_only"], [{"pai": "2s", "rem": 4}])
        self.assertEqual(cmp["user_only"], [])
        self.assertEqual(cmp["shared"], [{"pai": "5s", "rem": 4}])
        self.assertIs(cmp["ai_furiten"], False)
        self.assertIsNone(cmp["tenpai_compare"])
        self.assertEqual(compute_discard_ukeire(b, "6s", include_tiles=True),
                         {"shanten": 0, "ukeire": 8, "ukeire_kinds": 2, "tiles": cmp["ai_waits"]})

    def test_red_five_and_normal_five_are_one_kind(self):
        b = board("1m 2m 3m 4m 5m 6m 7p 8p 9p 4s 5s 5sr E E")
        cmp = compute_discard_comparison(b, "5s", "5sr")
        self.assertEqual((cmp["ai_pai"], cmp["user_pai"]), ("5s", "5sr"))
        self.assertEqual(cmp["ai_waits"], cmp["user_waits"])
        self.assertEqual(cmp["shared"], [{"pai": "3s", "rem": 4}, {"pai": "6s", "rem": 4}])
        self.assertEqual(cmp["shared_total"], 8)
        self.assertEqual(cmp["ukeire_diff"], 0)

    def test_follow_up_cut_shows_the_actual_five_left(self):
        b = board("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 5p 5pr E E")
        cmp = compute_discard_comparison(b, "5p", "5pr")
        row = next(r for r in cmp["tenpai_compare"]["rows"] if r["draw_pai"] == "4s")
        self.assertEqual((row["ai"]["discard"], row["user"]["discard"]), ("5pr", "5p"))
        self.assertEqual(row["ai"]["waits"], row["user"]["waits"])

    def test_called_and_exhausted_wait_still_causes_furiten(self):
        # Our red 5s was called. The pon and indicator account for all four fives.
        b = board(TENPAI, discards=[[{"pai": "5sr", "called": True}], [], [], []],
                  melds=[[], [{"type": "pon", "tiles": ["5sr", "5s", "5s"]}], [], []],
                  dora_markers=["5s"], dora_tiles=["6s"])
        self.assertEqual(count_visible_tiles(b)[22:24], [4, 1])
        cmp = compute_discard_comparison(b, "6s", "3s")
        self.assertEqual(cmp["ai_waits"], [{"pai": "2s", "rem": 4}, {"pai": "5s", "rem": 0}])
        self.assertEqual(cmp["user_waits"], [{"pai": "5s", "rem": 0}])
        self.assertTrue(cmp["ai_furiten"] and cmp["user_furiten"])
        self.assertEqual((cmp["ai_ukeire"], cmp["user_ukeire"], cmp["shared_total"]), (4, 0, 0))
        self.assertEqual(compute_discard_ukeire(b, "3s", True)["tiles"], [])

    def test_candidate_discard_itself_causes_furiten(self):
        b = board("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s 5sr E E")
        cmp = compute_discard_comparison(b, "5sr", "3s")
        self.assertIs(cmp["ai_furiten"], True)
        self.assertEqual(cmp["ai_waits"], [{"pai": "2s", "rem": 4}, {"pai": "5s", "rem": 3}])

    def test_shared_draw_and_narrower_non_furiten_alternative(self):
        b = board(ISHANTEN)
        cmp = compute_discard_comparison(b, "2s", "3s")
        self.assertEqual((cmp["ai_shanten"], cmp["user_shanten"]), (1, 1))
        self.assertIsNone(cmp["ai_furiten"])
        self.assertEqual(cmp["ai_waits"], [])
        self.assertEqual((len(cmp["shared"]), cmp["shared_total"], cmp["ukeire_diff"]), (9, 31, 0))
        rows = {row["draw_pai"]: row for row in cmp["tenpai_compare"]["rows"]}
        self.assertEqual(rows["4s"]["ai"], {
            "discard": "6s", "waits": ["2s", "5s"], "wait_rem": 7, "furiten": True,
            "non_furiten_alt": {"discard": "3s", "waits": ["5s"], "wait_rem": 4, "furiten": False},
        })
        self.assertEqual(rows["4s"]["user"],
                         {"discard": "2s", "waits": ["5s"], "wait_rem": 4, "furiten": False})
        # After a second 3s, the 33s/EE double-pair wait has 2+2 unseen copies.
        self.assertEqual(rows["3s"]["ai"]["wait_rem"], 4)
        self.assertNotIn("non_furiten_alt", rows["1s"]["ai"])

    def test_seven_pairs_requires_seven_distinct_kinds(self):
        b = board("1m 1m 9m 9m 1s 1s 9s 9s 9p 9p N N E S")
        cmp = compute_discard_comparison(b, "E", "S")
        self.assertEqual((cmp["ai_shanten"], cmp["user_shanten"]), (0, 0))
        self.assertEqual(cmp["ai_waits"], [{"pai": "S", "rem": 3}])
        self.assertEqual(cmp["user_waits"], [{"pai": "E", "rem": 3}])
        quad = board("1m 1m 1m 1m 9m 9m 1s 1s 9s 9s 9p 9p E S")
        self.assertEqual(compute_discard_ukeire(quad, "E")["shanten"], 2)

    def test_thirteen_orphans_same_ukeire_different_shanten(self):
        b = board("1m 9m 1p 9p 1s 9s E S W N P F C 2p")
        cmp = compute_discard_comparison(b, "2p", "E")
        self.assertEqual((cmp["ai_shanten"], cmp["user_shanten"]), (0, 1))
        self.assertEqual((cmp["ai_ukeire"], cmp["user_ukeire"]), (39, 39))
        self.assertEqual(cmp["ai_waits"], [{"pai": p, "rem": 3} for p in b["human_hand"][:-1]])
        self.assertEqual(cmp["user_waits"], [])
        self.assertIsNone(cmp["tenpai_compare"])

    def test_fixed_melds_and_last_pair(self):
        b = board("1m 2m 3m 4m 5m 6m 3s 4s 6s E E",
                  melds=[[{"type": "ankan", "tiles": ["5s", "5s", "5s", "5sr"]}], [], [], []])
        cmp = compute_discard_comparison(b, "6s", "3s")
        self.assertEqual((cmp["ai_shanten"], cmp["ai_ukeire"]), (0, 4))
        self.assertEqual((cmp["user_shanten"], cmp["user_ukeire"]), (0, 0))
        self.assertIs(cmp["user_furiten"], False)
        calls = [{"type": "pon", "tiles": [p] * 3} for p in ("P", "F", "C", "N")]
        pair = board("S W", melds=[calls, [], [], []])
        self.assertEqual(compute_discard_comparison(pair, "S", "W")["ai_waits"], [{"pai": "W", "rem": 3}])

    def test_same_public_view_ignores_future_and_hidden_tiles(self):
        # Rotate seat 2 to the player. Only the decision prefix is visible.
        def explain(hidden, future):
            tiles = ISHANTEN.split()
            events = [
                {"type": "start_kyoku", "tehais": [hidden, [], tiles[:-1], []], "oya": 2, "dora_marker": "F"},
                {"type": "tsumo", "actor": 2, "pai": tiles[-1]},
                {"type": "dahai", "actor": 2, "pai": "2s"},
                {"type": "tsumo", "actor": 3, "pai": future},
            ]
            b = rotate_kyoku_state(reconstruct_kyoku_state(events[:2]), 2)
            b.update(hidden_hands={"2": hidden}, wall=[future], future_events=events[2:], ron_tiles=hidden)
            before = deepcopy(b)
            vis = count_visible_tiles(b)
            cmp = compute_discard_comparison(b, "2s", "3s", visible=vis)
            self.assertEqual(b, before)
            self.assertEqual(vis, count_visible_tiles(before))
            return cmp

        self.assertEqual(explain(["4s", "4s", "4s"], "4s"), explain(["1p", "1p", "1p"], "9s"))

    def test_invalid_input(self):
        for b in (board("1m 2m 3m"), board("1m 3m"), board("1m 2m 5s 5s 5sr", dora_markers=["5s", "5s"])):
            with self.subTest(b=b), self.assertRaises(ValueError):
                compute_discard_comparison(b, "1m", "2m")


if __name__ == "__main__":
    unittest.main()
