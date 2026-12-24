from unittest import TestCase

from backend.ai.satori_scoring import build_table_danger
from backend.analysis.opponent_pressure import estimate_opponent_pressure as pressure


def board(turn, calls=0, *, middle=False, drawn=False):
    edges = ("1p", "9p", "2p", "8p")
    river = [dict(pai=f"{3+i%4}s" if middle and i >= turn - 4 else edges[i%4], tsumogiri=drawn)
             for i in range(turn)]
    melds = [dict(tiles=[f"{n}m"] * 3) for n in (5, 6, 7)[:calls]]
    return dict(discards=[[], river, [], []], melds=[[], melds, [], []])


class PressureTests(TestCase):
    def test_closed(self):
        curve = [pressure(board(t), 1, 0)["meter"] for t in range(1, 15)]
        self.assertTrue(all(0 < b-a <= 5 for a, b in zip(curve, curve[1:])))
        for t, target in [(1, 4), (6, 15), (10, 28), (14, 42)]:
            self.assertAlmostEqual(curve[t-1], target, delta=1)

    def test_calls(self):
        curve = [pressure(board(8, n), 1, 0)["meter"] for n in range(4)]
        for value, target in zip(curve, [21, 36, 54, 70]):
            self.assertAlmostEqual(value, target, delta=2)
        b = board(8, 2, middle=True)
        b["dora_markers"] = ["4m"]
        boosted = pressure(b, 1, 0)
        self.assertEqual(boosted["reasons"], ["第8巡", "2副露", "中张手切", "副露宝牌", "染手迹象"])
        self.assertAlmostEqual(boosted["meter"] - curve[2], 14, delta=1)
        b["dora_markers"] = []
        b["melds"][1][0]["tiles"][0] = "5mr"
        self.assertEqual(pressure(b, 1, 0), boosted)
        self.assertIn(pressure(b, 1, 1.2)["meter"], range(85, 96))

    def test_stalled(self):
        values = [pressure(b, 1, 0)["meter"] for b in
                  (board(10, drawn=True), board(10), board(10, middle=True))]
        self.assertEqual(values, [18, 28, 36])
        self.assertIn("连续摸切", pressure(board(4, drawn=True), 1, 0)["reasons"])

    def test_riichi(self):
        results = [pressure(board(11), 1, m, True) for m in (0, .25, .9, 2, 5)]
        self.assertEqual([r["meter"] for r in results], [68, 77, 90, 97, 100])
        self.assertTrue(all(r["level"] == "hi" and r["reasons"] == ["已立直", "第11巡"]
                            for r in results))

    def test_model_only(self):
        results = [pressure(None, 1, m) for m in (0, .05, .15, .4, .8, 1.2, 2, 10)]
        self.assertEqual([r["meter"] for r in results], [0, 6, 17, 39, 63, 78, 92, 96])
        self.assertEqual([r["level"] for r in results[2:5]], ["low", "mid", "hi"])
        self.assertEqual(pressure(None, 1, 0, True)["meter"], 68)

    def test_summary(self):
        top = [dict(pai="6s", deal_in_prob=.092)]
        threat = dict(relative="shimocha", top5=top, mean_cond_loss_points=6800,
                      mangan_plus_prob=.46, mangan_threat=True)
        row = dict(pai="6s", opponents=[dict(deal_in_prob=.1) for _ in range(3)])
        decision = dict(defense=[row, dict(row, pai="2s")], opponent_threats=[threat, {}, {}])
        b = board(9, 2)
        b["discards"][2] = board(9)["discards"][1]
        b["riichi_declared"] = [False, False, True, False]
        seats = build_table_danger(decision, hand_tiles=["6s"], board=b)["seats"]
        self.assertEqual(seats[1], dict(seat=1, relative="shimocha", riichi=False,
                         reasons=["第9巡", "2副露"], meter=67, level="hi", mean_loss=6800,
                         mangan_prob=.46, mangan_threat=True, top5=top, top3=[dict(pai="6s", p=.092)]))
        self.assertTrue(seats[2]["riichi"])
        self.assertEqual(seats[2]["meter"], 75)
