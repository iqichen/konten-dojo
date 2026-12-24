import unittest
from types import SimpleNamespace

from backend.engine.round_metadata import (
    _seat_result, _yaku_items, draw_label, limit_name, settlement_details, winner_metadata,
)


class RoundMetadataTests(unittest.TestCase):
    def test_limits_and_boundaries(self):
        for han, fu, expected in (
            (3, 60, ""), (4, 30, ""), (3, 70, "满贯"), (4, 40, "满贯"),
            (5, 20, "满贯"), (6, 30, "跳满"), (7, 30, "跳满"),
            (8, 30, "倍满"), (10, 30, "倍满"), (11, 30, "三倍满"),
            (12, 30, "三倍满"), (13, 30, "役满"),
        ):
            with self.subTest(han=han, fu=fu):
                self.assertEqual(limit_name(dict(han=han, fu=fu)), expected)
        self.assertEqual(limit_name(dict(points=12000), dealer=True), "满贯")
        self.assertEqual(limit_name(dict(points=12000)), "跳满")
        self.assertEqual(limit_name(dict(deltas=[48000, -48000, 0, 0])), "")

    def test_chankan_shared_source_and_result(self):
        wins = [dict(type="hora", actor=s, target=1) for s in (0, 2, 3)]
        result = SimpleNamespace(han=8, fu=40, yakuman=False)
        for win in wins:
            events = [dict(type="kakan", actor=1), *wins]
            self.assertEqual(winner_metadata(win, events, result),
                             dict(is_chankan=True, limit_name="倍满"))
            events.insert(1, dict(type="dahai", actor=1))
            self.assertFalse(winner_metadata(win, events)["is_chankan"])
        self.assertFalse(winner_metadata(dict(actor=1, target=1),
                                         [dict(type="kakan", actor=1)])["is_chankan"])

    def test_draw_labels(self):
        for reason, expected in (("kyushu_kyuhai", "九种九牌"), ("sufuurenta", "四风连打"),
                                 ("suucha_riichi", "四家立直"), ("exhaustive_draw", "流局"),
                                 (None, "流局")):
            self.assertEqual(draw_label(dict(reason=reason)), expected)


class SettlementTests(unittest.TestCase):
    def test_seat_shapes_and_double_ron(self):
        a = SimpleNamespace(han=2)
        b = {"han": 3}
        for data in ({2: a}, {"2": a}, [None, None, a, b], [a, b], [(3, b), (2, a)],
                     [{"actor": 2, "result": a}, {"actor": 3, "result": b}]):
            self.assertIs(_seat_result(data, 2, 0, 2), a)
        self.assertIsNone(_seat_result(a, 2, 0, 2))
        self.assertIs(_seat_result(a, 2, 0, 1), a)

    def test_open_hand_reductions_and_ankan(self):
        for key, closed in ((15, 2), (16, 2), (17, 2), (26, 3), (27, 3), (29, 6)):
            for kind, total in (("ankan", closed), ("chi", closed - 1)):
                rows = _yaku_items([key], total, [{"type": kind}], [], [], [], False)
                self.assertEqual([r["han"] for r in rows], [total])

    def test_bonus_counts_and_double_yakuman(self):
        for ids in ([2, 31, 32, 33], [2, 31, 31, 32, 33, 33]):
            rows = _yaku_items(ids, 6, [], ["5mr", "5m", "E"], ["5m"], ["E", "E"], False)
            self.assertEqual([r["han"] for r in rows], [1, 2, 1, 2])
        rows = _yaku_items([48, 37, 31], 0, [], [], [], [], True)
        self.assertEqual([r["yakuman_mult"] for r in rows], [2, 1])

    def test_partial_history_does_not_invent_bonus_tiles(self):
        rows = _yaku_items([2, 31], 4, [], [], [], [], False)
        self.assertEqual(sum(row["han"] for row in rows), 4)
        self.assertFalse(any(row["is_dora"] for row in rows))

    def test_result_and_event_fallback(self):
        snap = dict(oya=0, melds=[[], [], [], []], dora_tiles=[])
        event = dict(type="hora", actor=1, target=2, yaku=[2, 14], han=2, fu=30)
        result = dict(han=5, fu=30, yaku=[2, 14, 31, 31, 31], ron_agari=8000)
        env = SimpleNamespace(agari_results=[], last_agari_results={1: result})
        out = settlement_details(env, event, [event], snap, [], None, 0, 1)
        self.assertEqual((out["limit_name"], out["base_points"]), ("满贯", 8000))
        self.assertEqual(sum(y["han"] for y in out["yaku"]), 5)
        out = settlement_details(None, event, [event], snap, [], None, 0, 1)
        self.assertEqual([y["name"] for y in out["yaku"]], ["立直", "平和"])

    def test_score_one_fixed_hand_without_environment(self):
        snap = dict(oya=0, bakaze="E", melds=[[], [], [], []], live_left=4,
                    riichi_accepted=[False] * 4, dora_markers=["4m"], dora_tiles=["5m"])
        event = dict(type="hora", actor=1, target=2)
        hand = "2m 3m 4m 4m 5mr 6m 3p 4p 5p 6s 7s 2p 2p".split()
        out = settlement_details(None, event, [event], snap, hand, "8s", 0, 1)
        self.assertEqual((out["han"], out["fu"], out["base_points"]), (4, 30, 7700))
        self.assertEqual(sum(y["han"] for y in out["yaku"]), 4)
