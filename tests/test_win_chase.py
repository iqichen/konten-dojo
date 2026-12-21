import unittest
from types import SimpleNamespace

from riichienv import ActionType as A

from backend.teaching.win_lesson import options


def action(kind, tile=None):
    return SimpleNamespace(action_type=kind, tile=tile)


RON, PASS, TSUMO = action(A.RON), action(A.PASS), action(A.TSUMO)


def board(tsumo=False):
    # 234456m 55678p 34s, waiting for 2s or 5s. All three fives are ordinary.
    return SimpleNamespace(
        player_id=1, oya=0, scores=[42000, 16000, 19000, 23000],
        riichi_declared=[False] * 4, honba=0, riichi_sticks=0, round_wind=0,
        hand=[4, 8, 12, 13, 17, 20, 53, 54, 56, 60, 64, 80, 84] + ([76] if tsumo else []),
        dora_indicators=[120], melds=[[], [], [], []],
        discards=[[] if tsumo else [76], [], [], []],
        last_discard=None if tsumo else 76, drawn_tile=76 if tsumo else None,
        events=[] if tsumo else [dict(type="dahai", actor=0, pai="2s")],
    )


def late(live, actor):
    """Build a no-call river up to seat actor's 2s, keeping all other waits unseen."""
    tsumo = actor == 1
    o = board(tsumo)
    earlier = 69 - live
    o.oya = (actor - earlier) % 4
    o.discards = [[], [], [], []]
    unavailable = set(o.hand + [76, 77, 78, 79, 88, 89, 90, 91, 120])
    for i, tile in enumerate([t for t in range(136) if t not in unavailable][:earlier]):
        o.discards[(o.oya + i) % 4].append(tile)
    if not tsumo:
        o.discards[actor].append(76)
        o.events[-1]["actor"] = actor
    return o


class ChaseTest(unittest.TestCase):
    def test_pass_conditional_direct_hit_and_red(self):
        o = board()
        r = options(o, RON, PASS)
        self.assertEqual((r["before_rank"], r["now"]["after_rank"]), (4, 4))
        self.assertTrue(r["temporary"])
        self.assertEqual(r["ron_timing"], "after_draw")
        self.assertEqual(r["unseen"], 7)
        self.assertEqual({w["tile"]: w["unseen"] for w in r["waits"]},
                         {"2s": 3, "5s": 3, "5sr": 1})
        self.assertEqual([w["payer"] for w in r["ron"] if w["tile"] == "2s"], [2])
        self.assertEqual(r["ron"][0], dict(tile="5sr", payer=3, unseen=1, gain=3900,
                                           after_rank=2, beats_now=True))
        self.assertEqual([w["gain"] for w in r["tsumo"]], [5200, 2700, 2700])
        self.assertTrue(all(w["payer"] is None for w in r["tsumo"]))

    def test_declared_miss_and_sticks(self):
        o = board()
        o.riichi_declared[1] = True
        o.honba, o.riichi_sticks = 2, 1
        r = options(o, RON, PASS)
        self.assertEqual(r["now"]["gain"], 5500)
        self.assertTrue(r["riichi_missed"])
        self.assertFalse(r["temporary"])
        self.assertEqual(r["ron_timing"], "blocked")
        self.assertFalse(r["ron"])
        self.assertTrue(r["tsumo"])

    def test_refuse_draw_recompute_wait_from_actual_cut(self):
        o = board(True)
        original = list(o.hand)
        r = options(o, TSUMO, action(A.DISCARD, 4))
        self.assertEqual(o.hand, original)
        self.assertEqual(r["discard"], "2m")
        self.assertEqual({w["tile"]: w["unseen"] for w in r["waits"]},
                         {"2m": 3, "5m": 2, "5mr": 1})
        self.assertTrue(r["discard_furiten"])
        self.assertFalse(r["riichi_missed"])
        self.assertFalse(r["ron"])
        self.assertTrue(r["tsumo"])
        self.assertTrue(all(not w["beats_now"] for w in r["tsumo"]))

    def test_exhausted_wait_still_induces_furiten(self):
        o = board(True)
        o.discards[2] = [77, 78, 79]
        o.dora_indicators.append(88)
        r = options(o, TSUMO, action(A.DISCARD, 76))
        self.assertTrue(r["discard_furiten"])
        self.assertEqual(r["waits"], [dict(tile="5s", unseen=3)])
        o.discards[2].extend([89, 90, 91])
        r = options(o, TSUMO, action(A.DISCARD, 76))
        self.assertTrue(r["tenpai"])
        self.assertEqual((r["unseen"], r["tsumo"], r["ron"]), (0, [], []))

    def test_shape_without_ordinary_ron_yaku(self):
        o = board()
        o.hand = [0, 4, 8, 12, 17, 20, 60, 64, 68, 80, 84, 124, 125]
        o.scores = [44000, 16000, 17000, 23000]
        r = options(o, RON, PASS)
        self.assertIsNone(r["now"])
        self.assertTrue(r["tsumo"])
        self.assertIsNone(r["tsumo"][0]["beats_now"])
        self.assertFalse(r["ron"])

    def test_called_discard_visible_twice_is_counted_once(self):
        o = board()
        o.discards[1] = [92]
        o.melds[2].append(SimpleNamespace(tiles=[88, 92, 96]))
        r = options(o, RON, PASS)
        self.assertEqual((r["unseen"], r["live_draws"]), (6, 69))
        self.assertNotIn("5sr", [w["tile"] for w in r["waits"]])

    def test_public_projection_does_not_touch_hidden_state(self):
        class PublicOnly(SimpleNamespace):
            @property
            def hands(self):
                raise AssertionError("Opponent hands are private")

            @property
            def wall(self):
                raise AssertionError("The wall is private")

        self.assertEqual(options(PublicOnly(**vars(board())), RON, PASS),
                         options(board(), RON, PASS))

    def test_unseen_does_not_guarantee_a_remaining_draw(self):
        o = board()
        unavailable = set(o.hand + [76, 77, 78, 79, 88, 89, 90, 91, 120])
        for i, tile in enumerate([t for t in range(136) if t not in unavailable][:69]):
            o.discards[i % 4].append(tile)
        r = options(o, RON, PASS)
        self.assertEqual((r["live_draws"], r["unseen"]), (0, 7))
        self.assertFalse(r["tsumo"] or r["ron"])

    def test_pass_last_four_draws_all_discarders(self):
        # Seat 1 passes. None means no own draw, [] means drawing the last tile.
        for actor, expected in (
            (0, [[], [2], [2, 3], [2, 3, 0]]),
            (3, [None, [], [2], [2, 3]]),
            (2, [None, None, [], [2]]),
        ):
            for live, seats in enumerate(expected, 1):
                with self.subTest(actor=actor, live=live):
                    r = options(late(live, actor), RON, PASS)
                    self.assertEqual((r["live_draws"], r["unseen"]), (live, 7))
                    self.assertEqual(r["own_draws"], int(seats is not None))
                    self.assertEqual(bool(r["tsumo"]), seats is not None)
                    self.assertEqual(r["after_draw_seats"], seats or [])
                    self.assertEqual(r["ron_seats"], seats or [])
                    self.assertEqual({row["payer"] for row in r["ron"]}, set(seats or []))

    def test_refused_tsumo_needs_four_more_tiles(self):
        for live, draws in ((1, 0), (2, 0), (3, 0), (4, 1), (7, 1), (8, 2)):
            with self.subTest(live=live):
                r = options(late(live, 1), TSUMO, action(A.DISCARD, 76))
                self.assertEqual(r["own_draws"], draws)
                self.assertEqual(bool(r["tsumo"]), bool(draws))
                self.assertEqual(r["ron_seats"], [])
                self.assertEqual(r["ron"], [])

    def test_full_cycle_and_riichi_block(self):
        o = late(6, 3)
        o.riichi_declared[1] = True
        r = options(o, RON, PASS)
        self.assertEqual(r["own_draws"], 2)
        self.assertEqual(r["after_draw_seats"], [2, 3, 0])
        self.assertFalse(r["ron_seats"] or r["ron"])

    def test_no_guess_for_unknown_turn_or_robbed_kan(self):
        o = late(4, 0)
        for events in ([], o.events + [dict(type="kakan", actor=2)]):
            o.events = events
            r = options(o, RON, PASS)
            self.assertIsNone(r["own_draws"])
            self.assertFalse(r["tsumo"] or r["ron"] or r["after_draw_seats"])

    def test_reject_wrong_action_pair(self):
        with self.assertRaises(ValueError):
            options(board(), RON, action(A.DISCARD, 4))
        with self.assertRaises(ValueError):
            options(board(True), TSUMO, PASS)
