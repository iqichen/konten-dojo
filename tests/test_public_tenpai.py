"""Synthetic public tile pools only. Verify waits by trying every legal kind."""

from collections import Counter
from random import Random
import unittest

import riichienv

from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka, tile136_to_mjai
from backend.analysis.public_tenpai import sample_tenpai


DECK = [tile136_to_mjai(i) for i in range(136)]
KINDS = TILE_NAMES_37[:34]


class PublicTenpaiTests(unittest.TestCase):
    def check_sample(self, pool, forbidden, rng):
        before = pool.copy(), forbidden.copy()
        hand = sample_tenpai(pool, forbidden, rng)
        self.assertEqual((pool, forbidden), before)
        self.assertIsNotNone(hand)
        self.assertEqual(len(hand), 13)
        self.assertLessEqual(Counter(hand), Counter(pool))
        counts = Counter(mjai_to_deaka(pai) for pai in hand)
        ids = [4 * i + j for i, pai in enumerate(KINDS) for j in range(counts[pai])]
        self.assertEqual(riichienv.calculate_shanten(ids), 0)
        waits = {
            pai for i, pai in enumerate(KINDS) if counts[pai] < 4
            and riichienv.calculate_shanten(ids + [4 * i + counts[pai]]) == -1
        }
        self.assertTrue(waits)
        self.assertTrue(waits.isdisjoint(forbidden))
        return hand, waits

    def test_two_seats_share_limited_physical_pool(self):
        rng = Random(140)
        hands = set()
        for _ in range(100):
            pool = rng.sample(DECK, 62)
            for seat in range(2):
                forbidden = set(rng.sample(KINDS, 18 + seat))
                hand, _ = self.check_sample(pool, forbidden, rng)
                hands.add(tuple(hand))
                for tile in hand:
                    pool.remove(tile)
        self.assertGreater(len(hands), 100)

    def test_seed_reproducible_and_input_order_irrelevant_for_shape(self):
        a = sample_tenpai(DECK, {"E", "C"}, Random(123))
        b = sample_tenpai(DECK[::-1], {"C", "E"}, Random(123))
        self.assertEqual(a, b)

    def test_exhausted_alternate_wait_is_forbidden_even_without_copy_in_pool(self):
        pool = "1m 2m 3m 4p 5pr 6p 7p 8p 9p 3s 4s E E".split()
        hand, waits = self.check_sample(pool, {"5p", "E"}, Random(2))
        self.assertEqual(waits, {"2s", "5s"})
        self.assertIn("5pr", hand)
        for tile in waits:
            self.assertIsNone(sample_tenpai(pool, {tile}, Random(2)))

    def test_red_single_wait_and_seven_distinct_pairs(self):
        pool = "1m 1m 9m 9m 1p 1p 9p 9p 1s 1s 9s 9s 5pr".split()
        _, waits = self.check_sample(pool, set(), Random(0))
        self.assertEqual(waits, {"5p"})
        self.assertIsNone(sample_tenpai(pool, {"5p"}, Random(0)))
        quad = "1m 1m 1m 1m 9m 9m 1p 1p 9p 9p 1s 1s 5pr".split()
        self.assertIsNone(sample_tenpai(quad, set(), Random(0)))
        _, waits = self.check_sample(pool + ["E", "S", "N"], {"E", "S", "N"}, Random(0))
        self.assertEqual(waits, {"5p"})

    def test_thirteen_orphans_and_single_wait(self):
        pool = "1m 9m 1p 9p 1s 9s E S W N P F C".split()
        _, waits = self.check_sample(pool, set(), Random(1))
        self.assertEqual(waits, set(pool))
        self.assertIsNone(sample_tenpai(pool, {"1m"}, Random(1)))
        sparse = pool[:-1] + ["E", "4m", "4p", "4s"]
        _, waits = self.check_sample(sparse, {"E"}, Random(1))
        self.assertEqual(waits, {"C"})

    def test_rejects_invalid_or_insufficient_supply_and_exhausted_budget(self):
        for pool in (DECK[:12], DECK[:13] + ["?"], DECK + ["5mr"], DECK + ["5p"],
                     "E E E E S S S W W W N N N".split()):
            self.assertIsNone(sample_tenpai(pool, set(), Random(6)))
        self.assertIsNone(sample_tenpai(DECK, set(KINDS), Random(6)))
        self.assertIsNone(sample_tenpai(DECK, set(), Random(6), attempts=0))
