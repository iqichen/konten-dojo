"""Deterministic MJAI fixtures. No model loading or inference."""
import math
import unittest

from backend.engine.board_utils import aggregate_game_luck, compute_kyoku_luck, luck_tag_for
from backend.replay.paipu_store import _compact_seats


READY = "1m 2m 3m 1p 2p 3p 1s 2s 3s 7s 8s 9s E".split()
PAIRS = "1m 1m 9m 9m 1p 1p 9p 9p 1s 1s E S W".split()


def start(hand=READY, marker="4p"):
    return dict(type="start_kyoku", tehais=[hand, READY, [], []], dora_marker=marker)


def draw(tile):
    return dict(type="tsumo", actor=0, pai=tile)


def discard(tile, actor=0):
    return dict(type="dahai", actor=actor, pai=tile)


def evaluate(events, wins=(), seat=0, deltas=(0, 0, 0, 0)):
    return compute_kyoku_luck(events, seat, list(wins), list(deltas))


class LuckScoreTests(unittest.TestCase):
    def test_opening_red_and_indicator_stack_then_freeze(self):
        hand = PAIRS[:-1] + ["5pr"]
        before = evaluate([start(hand)])
        after = evaluate([start(hand), draw("W"), discard("5pr"),
                          dict(type="ankan", actor=1, consumed=["C"] * 4),
                          dict(type="dora", dora_marker="9m")])
        for result in (before, after):
            self.assertEqual(result["luck_factors"]["init_dora"], 2)
            self.assertEqual(result["luck_version"], 2)
        self.assertEqual(before["luck_factors"]["opening"], after["luck_factors"]["opening"])

    def test_exact_visibility_including_dead_wall_and_called_tiles(self):
        # Five pairs plus three singletons. Only E, S and W advance chiitoitsu.
        p = 9 / 122
        f = evaluate([start(PAIRS), draw("E")])["luck_factors"]
        self.assertAlmostEqual(f["draw_excess"], 1 - p)
        self.assertAlmostEqual(f["draw_variance"], p * (1 - p))
        events = [start(PAIRS), draw("C"), discard("C"),
                  dict(type="tsumo", actor=2, pai="W"), discard("F", 2),
                  dict(type="pon", actor=1, pai="F", consumed=["F", "F"]), discard("E", 1),
                  dict(type="kakan", actor=1, pai="F", consumed=["F"] * 3),
                  dict(type="dora", dora_marker="S"), draw("W")]
        # Own discard and taken discard are already visible. Only added tile of kakan counts.
        q = 7 / 115
        f = evaluate(events)["luck_factors"]
        self.assertAlmostEqual(f["draw_excess"], -p + 1 - q)
        self.assertAlmostEqual(f["draw_variance"], p * (1 - p) + q * (1 - q))

    def test_snapshot_stays_until_fold_and_resets_on_reentry(self):
        events = [start(), draw("P"), discard("E")]
        f = evaluate(events)["luck_factors"]
        self.assertEqual(f["tenpai_snapshot"], dict(waits=["E"], remaining=3, unknown=122))
        self.assertLess(f["conversion"], 0)
        events += [draw("F"), discard("1m")]
        folded = evaluate(events)["luck_factors"]
        self.assertIsNone(folded["tenpai_snapshot"])
        self.assertEqual(folded["outcome"], 0)
        again = evaluate(events + [draw("1m"), discard("F")])["luck_factors"]
        self.assertEqual(again["tenpai_snapshot"]["waits"], ["P"])

    def test_double_ron_and_ippatsu_window(self):
        events = [start(), draw("C"), dict(type="reach", actor=0), discard("C"),
                  dict(type="reach_accepted", actor=0)]
        wins = [dict(actor=0, target=2, ura_markers=["N"]), dict(actor=1, target=2)]
        log = events + [discard("E", 2)] + [dict(type="hora", **w) for w in wins]
        for seat in (0, 1):
            f = compute_kyoku_luck(log, seat, [dict(actor=i, target=2) for i in (0, 1)],
                                   [0] * 4, ["N"])["luck_factors"]
            self.assertEqual(f["ura_hits"], 2 if seat == 0 else 0)
            self.assertEqual(f["ippatsu_hits"], int(seat == 0))
        for kind in ("chi", "pon", "daiminkan", "ankan", "kakan"):
            call = dict(type=kind, actor=1, pai="C", consumed=["C", "C"])
            f = evaluate(events + [call, discard("E", 2)], wins)["luck_factors"]
            self.assertEqual(f["ippatsu_hits"], 0)
        late = evaluate(events + [draw("P"), discard("P"), discard("E", 2)], wins)
        self.assertEqual(late["luck_factors"]["ippatsu_hits"], 0)
        tsumo = evaluate(events + [draw("E")], [dict(actor=0, target=0, ura_markers=["N"])])
        self.assertEqual(tsumo["luck_factors"]["ippatsu_hits"], 1)
        self.assertEqual(tsumo["luck_factors"]["ura_hits"], 2)

    def test_no_push_reward_or_deal_in_penalty(self):
        play = [draw("5m"), discard("5m")]
        normal = evaluate([start(PAIRS)] + play)
        pushed = [start(PAIRS), dict(type="reach", actor=1)] + play
        self.assertEqual(normal, evaluate(pushed))
        self.assertEqual(normal, evaluate(pushed, [dict(actor=1, target=0)], deltas=[-8000, 8000, 0, 0]))

    def test_tsumo_payment_and_dealer_loss(self):
        win = dict(actor=1, target=1, deltas=[-8000, 16000, -4000, -4000])
        result = evaluate([start(PAIRS)], [win])
        self.assertEqual(result["luck_factors"]["tsumo_loss"], 8000)
        self.assertIn("被自摸 -8000", result["luck_summary"])
        self.assertLess(result["luck_factors"]["outcome"], 0)
        self.assertLess(result["score"], evaluate([start(PAIRS)], [{**win, "deltas": [-4000, 8000, -2000, -2000]}])["score"])

    def test_pool_before_scaling_and_clipping(self):
        self.assertEqual(aggregate_game_luck([])["score"], 50)
        base = evaluate([start(PAIRS)])["luck_factors"]

        def row(opening, excess=0, variance=0):
            return dict(luck_factors=dict(base, opening=opening, draw_excess=excess, draw_variance=variance))

        self.assertEqual(aggregate_game_luck([row(-25)] * 4)["score"], 5)
        self.assertEqual(aggregate_game_luck([row(25)] * 4)["score"], 99)
        self.assertEqual(aggregate_game_luck([row(-25), row(25)])["score"], 50)
        for n in (4, 8):
            game = aggregate_game_luck([row(10 / math.sqrt(n))] * n)
            self.assertEqual(game["score"], 60)
        pooled = aggregate_game_luck([row(0, .8, .16), row(0, -.5, .25)])
        self.assertAlmostEqual(pooled["luck_factors"]["draw_z"], .3 / math.sqrt(.41))
        self.assertEqual([luck_tag_for(i) for i in (20, 21, 38, 39, 61, 62, 79, 80)],
                         ["天谴", "小背", "小背", "平常", "平常", "好调", "好调", "天选"])

    def test_tenhou_double_ron_preserves_individual_indicators(self):
        from backend.replay.review_paipu import _convert_tenhou_xml

        xml = b"""<mjloggm>
        <INIT seed="0,0,0,1,1,48" ten="250,250,250,250" oya="0" hai0="" hai1="" hai2="" hai3=""/>
        <REACH who="0" step="1"/><REACH who="0" step="2"/>
        <AGARI who="0" fromWho="2" doraHaiUra="120" sc="240,40,250,0,250,-40,250,0"/>
        <AGARI who="1" fromWho="2" sc="280,0,250,10,210,-10,250,0"/>
        </mjloggm>"""
        rd = _convert_tenhou_xml(xml)["rounds"][0]
        self.assertEqual([h["ura_markers"] for h in rd["hora_info"]], [["N"], []])

    def test_missing_luck_is_not_neutral(self):
        for seat in ({}, {"overall_luck": None}):
            self.assertIsNone(_compact_seats([seat])[0]["overall_luck"])
