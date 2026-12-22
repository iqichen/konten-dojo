"""Decision-time integration checks. These hands and rivers are synthetic."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from backend.teaching.discard_explanation import explain_discard
from backend.api.server import ExplainDiffReq, HTTPException, api_puzzle_explain_diff


def board(sou="346", pair="W"):
    return {
        "human_hand": [n+"m" for n in "123456"] + ["7p", "8p", "9p"]
                      + [n+"s" for n in sou] + [pair, pair],
        "dora_markers": ["C"], "melds": [[], [], [], []], "discards": [[], [], [], []],
        "riichi_declared": [False]*4, "seat_winds": ["南", "西", "北", "东"],
        "round_label": "东1局", "oya": 3,
    }


class ExplanationTests(unittest.TestCase):
    def test_live_feedback_matches_puzzle_for_either_pick(self):
        from types import SimpleNamespace
        from riichienv import ActionType
        from backend.engine.board_utils import hand_to_136, reconstruct_kyoku_state, rotate_kyoku_state
        from backend.teaching.live_coach import live_feedback
        from tests.lesson_fixtures import LESSONS, example

        for name in LESSONS:
            with self.subTest(name=name):
                events, seat, options = example(name)
                view = rotate_kyoku_state(reconstruct_kyoku_state(events), seat)
                tiles = [o["pai"] for o in options]
                exp = api_puzzle_explain_diff(ExplainDiffReq(
                    board=view, ai_pai=tiles[0], user_pai=tiles[1], evidence=options
                ))["explanation"]
                if name == "riichi-pressure":
                    self.assertNotIn("预计即铳率", exp["tip"]["lead"] + exp["tip"]["follow"])
                legal = [SimpleNamespace(action_type=ActionType.DISCARD, tile=t, consume_tiles=[])
                         for t in hand_to_136(tiles)]
                candidates = [dict(o, idx=o["action_idx"], mjai=dict(type="dahai", pai=o["pai"]))
                              for o in options]
                for pick in legal:
                    note = live_feedback(events, seat, 4, legal, pick, candidates)
                    self.assertEqual(note["theme"], exp["theme"])
                    self.assertEqual(note["points"], exp["points"])
                    self.assertLessEqual(len(exp["points"]), 2)
                    self.assertEqual("；".join(p["text"] for p in exp["points"]), note["plan"].rstrip("。"))
                    self.assertEqual(note["topic"], exp["topic"])
                    self.assertEqual(note["text"], exp["tip"]["lead"])
                    self.assertEqual(note["plan"], exp["tip"]["follow"])
                    self.assertEqual(note["diagram"], exp["diagram"])
                    self.assertLessEqual((note["text"] + note["plan"]).count("。"), 2)

    def test_agreed_cut_prefers_same_tile_riichi_comparison(self):
        from types import SimpleNamespace
        from riichienv import ActionType
        from unittest.mock import patch
        from backend.teaching.live_coach import live_feedback

        view = board() | dict(dora_tiles=["P"])
        legal = [SimpleNamespace(action_type=ActionType.DISCARD, tile=t, consume_tiles=[])
                 for t in (92, 80)]  # 6s, 3s
        candidates = [dict(idx=23, q=1., mjai=dict(type="dahai", pai="6s")),
                      dict(idx=20, q=.9, mjai=dict(type="dahai", pai="3s")),
                      dict(idx=123, q=.8, mjai=dict(type="reach", pai="6s"))]
        with patch("backend.teaching.live_coach.reconstruct_kyoku_state", return_value=view), \
             patch("backend.teaching.live_coach.rotate_kyoku_state", return_value=view):
            note = live_feedback([], 0, 1, legal, legal[0], candidates)
        self.assertEqual(note["topic"], "立直抉择")
        self.assertEqual(note["other"]["mjai_type"], "reach")
        self.assertEqual(note["other"]["pai"], "6s")

    def test_local_demo_recomputed_without_stale_rollouts(self):
        path = Path(__file__).resolve().parents[1] / "tests/fixtures/scores/discard-6m-vs-3p.json"
        sample = json.loads(path.read_text(encoding="utf8"))
        self.assertFalse({"replay", "hidden_hands", "ron_tiles"} & sample.keys())
        first, other = sample["satori_options"][:2]
        self.assertEqual((first["pai"], other["pai"], other["letter"]), ("6m", "3p", "D"))
        self.assertEqual(sample["model"], "Satori 2.0")
        self.assertFalse(any("intent" in o for o in sample["satori_options"]))
        self.assertNotIn("n_rollouts",sample)

    def test_yaku_is_not_ukeire(self):
        r = explain_discard(board(), "6s", "3s")
        self.assertEqual((r["ai_ukeire"], r["user_ukeire"]), (8, 4))
        self.assertEqual(r["explanation"]["reason"], "yaku")
        self.assertIn("0 枚", r["explanation"]["summary"])

    def test_declare_or_dama_same_discard(self):
        r = explain_discard(board(), "3s", "3s", ai_reach=True)
        self.assertEqual(r["explanation"]["theme"], "听口立直")
        self.assertEqual(r["explanation"]["reason"], "riichi")
        self.assertIn("无役", r["explanation"]["summary"])
        self.assertNotIn("ai", r["explanation"]["dama"])
        self.assertEqual(r["ai_waits"], r["user_waits"])

    def test_waits_require_a_live_yaku(self):
        b = board()
        b["discards"][0] = [{"pai": "5s"}]
        r = explain_discard(b, "6s", "3s", ai_reach=True)
        self.assertEqual(r["explanation"]["reason"], "furiten")
        self.assertIn("不能荣和", r["explanation"]["summary"])

    def test_hidden_tiles_future_and_result_cannot_change_response(self):
        b = board("236")
        data = dict(board=b, ai_pai="2s", user_pai="3s")
        original = deepcopy(b)
        result = api_puzzle_explain_diff(ExplainDiffReq(**data))
        self.assertEqual(b, original)
        self.assertEqual(result["shared_total"], 31)
        for pai in ["4s", "1s", "5mr"]:
            b.update(hidden_hands={"1":[pai]*4}, ron_tiles=[pai], stage="defense",
                     last_tile=pai, future=[{"type":"tsumo", "pai":pai}], wall=[pai], analysis={"win_rate":99})
            self.assertEqual(result, api_puzzle_explain_diff(ExplainDiffReq(**data)))
        b["discards"][2] = [{"pai":"4s"}]
        self.assertNotEqual(result, api_puzzle_explain_diff(ExplainDiffReq(**data)))

    def test_equal_counts_different_distances(self):
        b = board()
        b["human_hand"] = "1m 9m 1p 9p 1s 9s E S W N P F C 2p".split()
        b["dora_markers"] = ["3m"]
        r = explain_discard(b, "2p", "E")
        self.assertEqual(r["ukeire_diff"], 0)
        self.assertEqual(r["explanation"]["reason"], "shanten")

    def test_public_defense_uses_rotated_rivers(self):
        b = board("236")
        b["riichi_declared"][3] = True
        b["discards"][3] = [{"pai":"2s"}]
        r = explain_discard(b, "2s", "3s")
        self.assertIn("上家", r["explanation"]["summary"])

    def test_missing_context_and_bad_inputs(self):
        b = board()
        del b["round_label"]
        r = explain_discard(b, "3s", "3s", user_reach=True)
        self.assertIsNone(r["explanation"]["dama"]["ai"])
        self.assertNotIn("无役", r["explanation"]["summary"])
        for ai in ("C", "invalid"):
            with self.assertRaises(HTTPException) as thrown:
                api_puzzle_explain_diff(ExplainDiffReq(board=b, ai_pai=ai, user_pai="6s"))
            self.assertEqual(thrown.exception.status_code, 400)
        with self.assertRaises(ValueError):
            explain_discard(board("236"), "2s", "3s", ai_reach=True)

