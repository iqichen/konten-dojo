"""Diagrams spend only real tiles. Potential additions and waiting kinds are separate."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import unittest

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.discard_explanation import explain_discard
from backend.teaching.hand_diagram import hand_diagram
from tests.test_dama_evidence import board_for


def lesson(name):
    f = Path(__file__).resolve().parents[1] / "tests/fixtures/events" / (name + ".json")
    state = json.loads(f.read_text(encoding="utf8"))
    return rotate_kyoku_state(reconstruct_kyoku_state(state["events"]), state["seat"])


class HandDiagramTests(unittest.TestCase):
    def diagram(self, view, a, b, ar=False, ur=False):
        c = explain_discard(view, a, b, ai_reach=ar, user_reach=ur)
        exp = c.pop("explanation")
        before = deepcopy((view, c, exp))
        d = hand_diagram(view, c, exp, ar, ur)
        self.assertEqual((view, c, exp), before)
        if not d:
            return None
        self.assertIn(len(d["rows"]), (1, 2))
        for row in d["rows"]:
            self.assertTrue(row["label"] and all(row["groups"]))
            tiles = [t for g in row["groups"] for t in g]
            self.assertLessEqual(len(tiles) + len(row.get("ghost", [])) + int("cut" in row), 8)
            if d["kind"] != "waits":
                stock = Counter(view["human_hand"])
                stock[row.get("cut", a)] -= 1
                for m in view["melds"][0]:
                    stock.update(m["tiles"])
                self.assertLessEqual(Counter(tiles), stock)
        return d

    def test_pairs_and_red_tiles(self):
        view = lesson("riichi-pressure")
        pressure = explain_discard(view, "3s", "9m")["explanation"]
        self.assertEqual(pressure["topic"], "押退判断")
        self.assertIsNone(pressure["diagram"])
        view["riichi_declared"] = [False] * 4
        d = self.diagram(view, "3s", "9m")
        self.assertEqual(d["kind"], "pairs")
        self.assertEqual(d["title"], "七对子 · 已有四对")
        self.assertEqual(d["rows"][0]["groups"],
                         [["7m", "7m"], ["2p", "2p"], ["4p", "4p"], ["5pr", "5p"]])
        b = board_for("1m 1m 3m 3m 5pr 5p 6s 6s 8s 8s E W N F")
        self.assertEqual([len(r["groups"]) for r in self.diagram(b, "F", "N")["rows"]], [4, 1])

    def test_two_live_heads_are_not_two_extra_tiles_in_one_hand(self):
        b = lesson("discard-6m-vs-3p")
        d = self.diagram(b, "6m", "3p")
        self.assertEqual(d["kind"], "blocks")
        first, second = d["rows"]
        self.assertEqual(first["groups"], [["1p", "2p", "3p"], ["4p", "5pr", "6p"], ["3p"]])
        self.assertEqual(second["groups"], [["1p", "2p", "3p"], ["3p", "4p", "5pr"], ["6p"]])
        self.assertEqual([first["ghost"], second["ghost"]], [["3p"], ["6p"]])
        b["discards"][1].append({"pai": "3p"})
        self.assertNotEqual((self.diagram(b, "6m", "3p") or {}).get("kind"), "blocks")

    def test_furiten_marks_the_full_wait_but_only_nine_is_dead(self):
        b = lesson("exhausted-wait")
        d = self.diagram(b, "6m", "8m")
        self.assertEqual(d["kind"], "waits")
        first, second = d["rows"]
        self.assertEqual((first["cut"], first["groups"]), ("6m", [["5m", "8m"]]))
        self.assertFalse(first["furiten"])
        self.assertIn("立直可补役", first["note"])
        self.assertEqual((second["cut"], second["groups"]), ("8m", [["6m", "9m"]]))
        self.assertEqual(second["dead"], ["9m"])
        self.assertTrue(second["furiten"])
        self.assertIn("不能荣和", second["note"])
        b["live_left"] = 3
        self.assertNotIn("立直", self.diagram(b, "6m", "8m")["rows"][0]["note"])

    def test_same_tile_different_declaration_and_partial_yaku(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 1s 1s P P N")
        first, second = self.diagram(b, "N", "N", ar=True)["rows"]
        self.assertEqual([first["label"], second["label"]], ["立直", "默听"])
        self.assertEqual(first["groups"], second["groups"])
        self.assertIn("只有白", second["note"])

    def test_value_winds_need_a_live_copy(self):
        tiles = "1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 6s E E"
        b = board_for(tiles)
        d = self.diagram(b, "2s", "3s")
        self.assertEqual(d["rows"][0]["ghost"], ["E"])
        b["discards"][1] = [{"pai": "E"}] * 2
        self.assertIsNone(self.diagram(b, "2s", "3s"))
        self.assertIsNone(self.diagram(board_for(tiles, seat="北", round_label="南1局"), "2s", "3s"))

    def test_open_dragon_pon(self):
        b = board_for("1p 3p 5pr 6p 8p 9p 9p 8s 9s N C")
        b["melds"][0] = [{"type": "pon", "tiles": ["F"]*3}]
        d = self.diagram(b, "C", "8s")
        self.assertIn("役牌", d["title"])
        self.assertEqual(d["rows"][0]["groups"], [["F"] * 3])
        self.assertNotIn("ghost", d["rows"][0])

    def test_tanyao_only_after_removing_a_terminal(self):
        b = board_for("2m 3m 5m 6m 4p 5p 6p 6p 7p 2s 3s 3s 5s 1s")
        d = self.diagram(b, "1s", "3s")
        self.assertIn("断幺九", d["title"])
        self.assertEqual(d["rows"][0]["groups"], [["3s", "3s"]])
        self.assertIn("幺九牌", d["rows"][1]["note"])

    def test_competing_shapes_preserve_actual_copies(self):
        b = board_for("1m 2m 4m 6m 7m 9m 3p 4p 5p 5pr 2s 4s 5s 9s")
        r1, r2 = self.diagram(b, "5p", "5pr")["rows"]
        self.assertIn("5pr", r1["groups"][0])
        self.assertIn("5p", r2["groups"][0])
        b = board_for("1m 3m 5m 6m 8m 9m 4p 5pr 6p 8p 2s 3s 6s W")
        r1, r2 = self.diagram(b, "3m", "5pr")["rows"]
        self.assertEqual([r1["note"], r2["note"]], ["顺子", "坎张"])

    def test_cut_a_duplicate_to_keep_a_run_and_the_dora(self):
        b = board_for("5m 7m 8m 8m 9m 2p 3p 7p 2s 3s 4s 7s S 4p", seat="东", round_label="东3局")
        b["dora_markers"] = ["E"]
        rows = self.diagram(b, "8m", "S")["rows"]
        self.assertEqual([r["cut"] for r in rows], ["8m", "S"])
        self.assertEqual(rows[0]["groups"], [["7m", "8m", "9m"], ["S"]])
        self.assertIn("留宝牌", rows[0]["note"])
        self.assertEqual(rows[1]["groups"], [["8m", "8m"], ["7m", "9m"]])
        self.assertIn("雀头", rows[1]["note"])
        self.assertEqual(self.diagram(b, "S", "8m")["rows"], rows[::-1])

    def test_run_or_pair_red_five_and_dora_inside_the_run(self):
        b = board_for("5m 4p 5pr 5p 6p 2m 3m 7m 2s 3s 4s 7s S 4m")
        b["dora_markers"] = ["E"]
        run, pair = self.diagram(b, "5p", "S")["rows"]
        self.assertEqual(run["groups"], [["4p", "5pr", "6p"], ["S"]])
        self.assertEqual(pair["groups"], [["5pr", "5p"], ["4p", "6p"]])
        b["dora_markers"] = ["3p"]
        run, pair = self.diagram(b, "5p", "4p")["rows"]
        self.assertEqual(run["groups"], [["4p", "5pr", "6p"]])
        self.assertEqual(pair["groups"], [["5pr", "5p"]])
        b["dora_markers"] = ["P"]
        self.assertNotIn("留宝牌", str(self.diagram(b, "5p", "S")))

    def test_private_information_and_copy_cannot_change_tiles(self):
        v = lesson("discard-6m-vs-3p")
        d = self.diagram(v, "6m", "3p")
        c = explain_discard(v, "6m", "3p")
        v.update(hidden_hands=[["3p"]], future_draws=["3p"], wall=["3p"])
        self.assertEqual(d, hand_diagram(v, c, {"tip": {"lead": "七对子"}}, False, False))
        v["human_hand"].remove("3p")
        v["human_hand"].remove("3p")
        self.assertIsNone(hand_diagram(v, c, {}, False, False))


if __name__ == "__main__":
    unittest.main()
