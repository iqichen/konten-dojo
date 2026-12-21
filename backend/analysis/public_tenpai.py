"""Construct closed riichi hands using only the supplied public constraints.

This is a biased proposal sampler. Ordinary shapes favor sequences (three
entries per run), with fixed chances for tanki, shanpon and special hands.
Greedy assembly and rejection further change those proportions. Frequencies
are neither uniform over valid hands nor estimates of real opponents' waits.
"""

from collections import Counter
from itertools import combinations, islice
from random import Random

import riichienv

from backend.ai.satori_engine import TILE_NAMES_37, tile136_to_mjai


_COPIES = {name: [] for name in TILE_NAMES_37}
for _tid in range(136):
    _COPIES[tile136_to_mjai(_tid)].append(_tid)

_RUNS = [(i, i + 1, i + 2) for i in range(27) if i % 9 < 7]
_PARTIALS = sorted({pair for run in _RUNS for pair in combinations(run, 2)})
_ORPHANS = (0, 8, 9, 17, 18, 26, 27, 28, 29, 30, 31, 32, 33)


def _ordinary(left, rng, fixed=0):
    # Four sets and a single, or three sets followed by two pairs / pair + run fragment.
    roll = rng.random()
    hand = []
    for _ in range((4 if roll < 0.15 else 3)-fixed):
        runs = [r for r in _RUNS if left[r[0]] and left[r[1]] and left[r[2]]]
        sets = runs * 3 + [(i, i, i) for i, n in enumerate(left) if n >= 3]
        if not sets:
            return None
        for i in rng.choice(sets):
            left[i] -= 1
            hand.append(i)
    if len(hand) == 12-3*fixed:
        return hand + [rng.choice([i for i, n in enumerate(left) if n])]

    pairs = [i for i, n in enumerate(left) if n >= 2]
    if roll < 0.30 and len(pairs) >= 2:
        return hand + rng.sample(pairs, 2) * 2
    if pairs:
        pair = rng.choice(pairs)
        left[pair] -= 2
        partials = [(a, b) for a, b in _PARTIALS if left[a] and left[b]]
        if partials:
            return hand + [pair, pair] + list(rng.choice(partials))
    return None


def _seven_pairs(counts, rng):
    pairs = [i for i, n in enumerate(counts) if n >= 2]
    if len(pairs) >= 6:
        six = rng.sample(pairs, 6)
        singles = [i for i, n in enumerate(counts) if n and i not in six]
        if singles:
            return six * 2 + [rng.choice(singles)]
    return None


def _orphans(counts, rng):
    present = [i for i in _ORPHANS if counts[i]]
    if len(present) == 13:
        if rng.randrange(14) == 0:
            return present
        present.remove(rng.choice(present))
    pairs = [i for i in present if counts[i] >= 2]
    if len(present) == 12 and pairs:
        return present + [rng.choice(pairs)]
    return None


def _proposals(copies, attempts, rng, fixed=0):
    # For tiny pools the entire search space fits the default budget.
    ids = [tid for group in copies for tid in group]
    if len(ids) <= 15-3*fixed:
        rng.shuffle(ids)
        yield from islice(combinations(ids, 13-3*fixed), attempts)
        return

    counts = list(map(len, copies))
    for _ in range(attempts):
        roll = rng.randrange(1000)
        if fixed:
            kinds = _ordinary(counts.copy(),rng,fixed)
        elif roll == 0:
            kinds = _orphans(counts, rng)
        elif roll < 50:
            kinds = _seven_pairs(counts, rng)
        else:
            kinds = _ordinary(counts.copy(), rng)
            # A sparse pool may support only special hands.
            if not kinds:
                kinds = _seven_pairs(counts, rng) or _orphans(counts, rng)
        if kinds:
            # Exchangeable copies within a kind, including any remaining red five.
            yield [tid for i, n in Counter(kinds).items() for tid in rng.sample(copies[i], n)]


def sample_tenpai(pool: list[str], forbidden: set[str], rng: Random, *, attempts=160, fixed=0) -> list[str] | None:
    """Return 13 minus three tiles per fixed group, or None on failure.

    The caller removes the returned copies before sampling another seat.
    Forbidden kinds restrict waits only. Even an exhausted wait counts.
    """
    if fixed not in range(5) or len(pool) < 13-3*fixed or attempts <= 0 or forbidden.issuperset(TILE_NAMES_37[:34]):
        return None
    copies = [[] for _ in range(34)]
    for name, n in sorted(Counter(pool).items()):
        available = _COPIES.get(name, ())
        if n > len(available):
            return None
        copies[available[0] // 4].extend(available[:n])

    for candidate in _proposals(copies, attempts, rng, fixed):
        ids = sorted(candidate)
        if riichienv.calculate_shanten(ids) != 0:
            continue
        if fixed:
            # HandEvaluator without explicit melds only handles a full closed hand.
            waits = [t for t in range(34) if any(x not in ids for x in range(4*t,4*t+4))
                     and riichienv.calculate_shanten(ids+[next(x for x in range(4*t,4*t+4) if x not in ids)])==-1]
        else:
            waits = riichienv.HandEvaluator(ids).get_waits()
        if waits and forbidden.isdisjoint(TILE_NAMES_37[i] for i in waits):
            return [tile136_to_mjai(tid) for tid in ids]
    return None
