import unittest
from types import SimpleNamespace

from backend.engine.round_metadata import draw_label, limit_name, winner_metadata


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
