"""Regression coverage for saved public lessons and hand plans."""
import json
import os
import unittest
from copy import deepcopy

from backend.ai.satori_engine import SatoriModel, TILE_NAMES_37, V4PlayerState
from backend.analysis.public_context import safe_tiles
from backend.api.server import (ExplainDiffReq, HTTPException, api_puzzle_explain_diff)
from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.discard_explanation import explain_discard
from tests.lesson_fixtures import DEMO, LESSONS, PRESSURE, example, saved_lesson
from tests.test_dama_evidence import board_for

DEAD = "exhausted-wait"


def position(name):
    events, seat, (a, b) = example(name)
    return rotate_kyoku_state(reconstruct_kyoku_state(events), seat), a["pai"], b["pai"]


def plan(name):
    board, a, b = position(name)
    return explain_discard(board, a, b)["explanation"]["plan"]


class PublicLessonTests(unittest.TestCase):
    def test_lessons_keep_public_tiles_and_ordered_scores(self):
        for name in LESSONS:
            with self.subTest(lesson=name):
                events, seat, _ = example(name)
                data = saved_lesson(name)
                board = rotate_kyoku_state(reconstruct_kyoku_state(events), seat)
                self.assertEqual((data["schema"],data["model"]), ("konten-dojo-v3","Satori 2.0"))
                self.assertFalse({"hidden_hands","replay","ron_tiles","n_rollouts"} & data.keys())
                self.assertEqual(data["self"]["hand"]+[data["self"]["drawn_tile"]], board["human_hand"])
                self.assertEqual([p["score"] for p in data["players"]], board["scores"])
                self.assertEqual(data["round"]["reach_offsets"], board["reach_offsets"])
                options = data["satori_options"]
                self.assertEqual(len(options),len({o["action_idx"] for o in options}))
                self.assertEqual(len(options),len({o["letter"] for o in options}))
                self.assertAlmostEqual(sum(o["rel_prob"] for o in options),100.,delta=.21)
                self.assertEqual(options,sorted(options,key=lambda o:-o["q"]))
                for o in options:
                    self.assertNotIn("intent",o)
                    self.assertEqual(o["mjai_type"],"dahai")
                    self.assertEqual(TILE_NAMES_37[o["action_idx"]],o["pai"])
                    self.assertTrue(o["attribution_available"])
                    self.assertTrue(0 <= o["p_deal_in_now"] <= 1)
                    self.assertEqual(set(o["components"]),{"speed","shape","value","risk","residual"})
                    self.assertAlmostEqual(sum(o["components"].values()),o["q"],delta=.00051)

    def test_riichi_acceptance_rotates_both_axes(self):
        b, a, u = position(PRESSURE)
        self.assertEqual(b["reach_offsets"], [None, None, [7,10,10,8], [6,9,9,8]])
        self.assertEqual(safe_tiles(b, 3)["3s"], 1)
        self.assertNotIn("3s", safe_tiles(b, 2))
        self.assertIn("6s", safe_tiles(b, 2))
        self.assertIn("6s", safe_tiles(b, 3))
        defense = explain_discard(b, a, u)["explanation"]["public"]["defense"]
        self.assertEqual(defense["ai_safe"], [3])
        self.assertEqual(defense["user_safe"], [])
        for data in (None, [None]*4, [None]*3+[[0,0,0,0]], [None]*3+[[1,2,999,1]]):
            self.assertNotIn("3s", safe_tiles(dict(b, reach_offsets=data), 3))

    def test_same_draw_different_cuts(self):
        b, a, u = position(PRESSURE)
        original = deepcopy(b)
        plan = explain_discard(b, a, u)["explanation"]["plan"]
        self.assertTrue(plan["reserve"])
        self.assertEqual([t["draw"] for t in plan["line"]], ["5m", "8p"])
        self.assertEqual([[m["forward"]["cut"] for m in t["moves"]] for t in plan["line"]],
                         [["7p", "7p"], ["9m", "3s"]])
        for move in plan["line"][1]["moves"]:
            self.assertEqual(move["forward"]["waits"][0]["pai"], "4s")
        self.assertEqual(b, original)

    def test_defensive_option_cost(self):
        b, a, u = position(PRESSURE)
        data = api_puzzle_explain_diff(ExplainDiffReq(board=b, ai_pai=a, user_pai=u, draws=["6s","5m"]))
        turns = data["explanation"]["plan"]["line"]
        self.assertEqual([t["draw"] for t in turns], ["6s", "5m"])
        self.assertIn("少 1 枚进张", turns[0]["note"])
        for move in turns[0]["moves"]:
            f, r = move["forward"], move["retreat"]
            self.assertEqual((f["cut"], f["ukeire"], f["safe"], f["unknown"]), ("7p",13,[3],[2]))
            self.assertEqual((r["cut"], r["ukeire"], r["safe"], r["unknown"]), ("6s",12,[2,3],[]))
            self.assertEqual(f["shanten"], r["shanten"])

    def test_impossible_paths_rejected(self):
        b, a, u = position(PRESSURE)
        for n, draws in [(8, ["?"]), (3, ["6s"]), (7, ["6s","5m"]), (20, ["6s"]*3)]:
            req = ExplainDiffReq(board=dict(b,live_left=n), ai_pai=a, user_pai=u, draws=draws)
            with self.assertRaises(HTTPException) as error:
                api_puzzle_explain_diff(req)
            self.assertEqual(error.exception.status_code, 400)
        b, a, u = position(DEMO)
        with self.assertRaises(ValueError):
            explain_discard(b, a, u, draws=["2m", "6m"])  # already tenpai

    def test_widest_furiten_has_narrower_alternative(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 6s E E")
        p = explain_discard(b, "2s", "3s", draws=["4s"])["explanation"]["plan"]
        move = p["line"][0]["moves"][0]["forward"]
        self.assertTrue(move["furiten"])
        self.assertEqual(move["cut"], "6s")
        self.assertEqual(move["escape"]["cut"], "3s")
        self.assertFalse(move["escape"]["furiten"])
        self.assertEqual(move["escape"]["ukeire"], 4)

    def test_five_split_and_exhaustion(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 6s E E")
        b["discards"][2] = [{"pai": "5s"}]*3
        p = explain_discard(b, "2s", "3s", draws=["5s"])["explanation"]["plan"]
        self.assertEqual(next(o["rem"] for o in p["line"][0]["menu"] if o["pai"]=="5s"), 1)
        b["discards"][2].append({"pai":"5sr"})
        with self.assertRaisesRegex(ValueError, "全部可见"):
            explain_discard(b, "2s", "3s", draws=["5s"])

    def test_dead_wait_furiten_no_dama_and_insufficient_riichi(self):
        b, a, u = position(DEAD)
        info = explain_discard(b, a, u)
        self.assertEqual(info["user_waits"], [{"pai":"6m","rem":1},{"pai":"9m","rem":0}])
        exp = info["explanation"]
        self.assertIn("连六万", exp["plan"]["furiten"][0])
        for amount in (1800,3600):
            self.assertIn(str(amount), exp["plan"]["placing"])
        dama, reach = exp["values"]["ai"]
        self.assertEqual([r["pai"] for r in dama["rows"]], ["5m","8m"])  # red in a chi
        self.assertTrue(all(r["ron"] is None for r in dama["rows"]))
        for row in reach["rows"]:
            self.assertEqual(row["ron"]["points"], 1300)
            self.assertEqual(row["ron"]["direct"], -900)
            self.assertEqual(row["ron"]["other"], -2200)
            self.assertEqual(row["tsumo"]["shares"], [500,500,1000])
            self.assertEqual(row["tsumo"]["margin"], -1000)
        for case in exp["values"]["user"]:
            self.assertEqual(len(case["rows"]), 1)
            self.assertIsNone(case["rows"][0]["ron"])
            self.assertTrue(case["rows"][0]["tsumo"])

    def test_dealer_red_honba_and_sticks(self):
        b = board_for("1m 2m 3m 4m 5m 6m 7p 8p 9p 3s 4s W W N", seat="东")
        b.update(honba=1,kyotaku=2,live_left=12,scores=[19000,25000,26000,28000],dora_markers=["P"])
        cases = explain_discard(b,"N","N",ai_reach=True)["explanation"]["values"]
        self.assertEqual([v["mode"] for v in cases["ai"]+cases["user"]], ["立直", "默听"])
        body = cases["user"][0]
        rows = {row["pai"]:row for row in body["rows"]}
        self.assertEqual([rows[p]["rem"] for p in ("5s","5sr")], [3,1])
        self.assertEqual(rows["5s"]["tsumo"]["shares"], [800]*3)
        self.assertEqual(rows["5s"]["ron"]["direct"], -400)
        self.assertEqual(rows["5sr"]["ron"]["direct"], 2400)
        self.assertEqual(rows["5sr"]["tsumo"]["margin"], 1600)
        self.assertIn("仅和赤五索", body["summary"])

    def test_unknown_fields_and_strict_ties(self):
        b, a, u = position(DEAD)
        for key in ("honba", "kyotaku", "dora_markers", "seat_winds"):
            missing = dict(b)
            missing.pop(key)
            self.assertFalse(explain_discard(missing, a, u)["explanation"]["values"]["ai"])
        b.update(kyotaku=1, scores=[20600, 50600, 24200, 3600])
        e = explain_discard(b,a,u)["explanation"]
        self.assertEqual(e["values"]["ai"][1]["rows"][0]["ron"]["direct"], 0)
        self.assertIn("恰好同点", e["values"]["ai"][1]["summary"])
        self.assertIn("1400 点", e["plan"]["placing"])
        self.assertEqual(len(explain_discard(dict(b,live_left=3), a,u)["explanation"]["values"]["ai"]), 1)

    def test_strategy_route_and_dama(self):
        p = plan(DEMO)
        self.assertNotIn("table", p)
        self.assertIn("15/15", p["profile"])
        self.assertIn("9/23", p["profile"])
        self.assertIn("通常荣和有役", p["routes"][0]["line"])
        self.assertIn("通常默听荣和无役", p["routes"][1]["line"])

    def test_two_draws_and_pairs(self):
        p = plan(PRESSURE)
        self.assertIn("4 对", p["pairs"])
        self.assertIn("3 番", p["pairs"])
        self.assertEqual([r["shanten"] for r in p["routes"]], [0, 0])
        self.assertEqual([len(r["steps"]) for r in p["routes"]], [2, 2])

    def test_last_uninterrupted_orbit(self):
        ev, seat, opts = example(PRESSURE)
        b = rotate_kyoku_state(reconstruct_kyoku_state(ev), seat)
        for left, n in [(3,0), (4,1), (7,1), (8,2)]:
            r = explain_discard(dict(b,live_left=left),opts[0]["pai"],opts[1]["pai"])
            paths = r["explanation"]["plan"]["routes"]
            self.assertEqual(len(paths[0]["steps"]) if paths else 0,n)


if os.getenv("DOJO_MODEL_TEST"):
    class CheckpointTests(unittest.TestCase):
        def test_every_public_lesson_reproduces_current_scores(self):
            model = SatoriModel.get()
            for name in LESSONS:
                with self.subTest(lesson=name):
                    events,seat,_ = example(name)
                    state = V4PlayerState(seat,quick_eval=False)
                    state.update_events([json.dumps(e) for e in events],encode_last=True)
                    scores = model.evaluate_state(state,seat)
                    candidates = scores["candidates"]
                    saved = saved_lesson(name)["satori_options"]
                    self.assertEqual(scores["greedy_idx"],saved[0]["action_idx"])
                    ids = {o["action_idx"] for o in saved}
                    actual = [c for c in candidates if c["idx"] in ids]
                    for option,c in zip(saved,actual,strict=True):
                        self.assertEqual(option["action_idx"],c["idx"])
                        self.assertAlmostEqual(option["q"],c["q"],delta=.0011)
                        for k,v in c["components"].items():
                            self.assertAlmostEqual(option["components"][k],v,delta=.0011)
