"""Audit conditional hidden-hand sampling, with fresh synthetic defence positions only."""
from collections import Counter
from pathlib import Path
import random
import sys

import riichienv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.engine.seat_history import public_history
from backend.analysis.intent_analyzer import _perturb_opponents_minimal, _sampling_context
from backend.ai.satori_engine import TILE_NAMES_37, tile136_to_mjai
from backend.analysis.public_context import safe_tiles
from backend.puzzle.puzzle_gen import PuzzleBank


def violations(events, env, pov, board):
    """Replay tile ownership independently of the origin-tracing implementation."""
    issues = set()
    for seat in range(4):
        if seat == pov:
            continue
        hand = Counter(events[0]["tehais"][seat])
        last = None
        for ev in events[1:]:
            if ev.get("actor") != seat:
                continue
            kind = ev["type"]
            if kind == "tsumo":
                last = ev["pai"]
                hand[last] += 1
            elif kind in ("dahai", "kakan"):
                if ev.get("tsumogiri") and last != ev["pai"]:
                    issues.add("draw_mismatch")
                hand[ev["pai"]] -= 1
                last = None
            elif kind in ("pon", "chi", "daiminkan", "ankan"):
                hand.subtract(ev["consumed"])
                last = None
            if any(n < 0 for n in hand.values()):
                issues.add("impossible_discard")
        if hand != Counter(tile136_to_mjai(t) for t in env.hands[seat]):
            issues.add("hand_mismatch")
        if not env.riichi_declared[seat] or env.melds[seat]:
            continue
        pos = (seat - pov) % 4
        waits = {TILE_NAMES_37[k] for k in riichienv.HandEvaluator(list(env.hands[seat])).get_waits()}
        safe = safe_tiles(board, pos)
        if any(safe[t] != pos for t in waits.intersection(safe)):
            issues.add("passed_in_wait")
    return issues


def main():
    bank = PuzzleBank()
    rng = random.Random(3487)
    random.seed(3487)
    counts = Counter()
    for _ in range(20):
        _, meta = bank._build_one_puzzle("defense", 4)
        env, ev, seat, board = (meta[k] for k in ("env_snap", "kyoku_events", "pov_seat", "board"))
        original = violations(ev, env, seat, board)
        counts.update("base_" + x for x in original)
        public = public_history(ev, seat)
        context = _sampling_context(ev, seat, env.hands)
        counts["traced_seats"] += len(context)
        for _ in range(40):
            sample = random.Random(rng.getrandbits(64))
            world, h = _perturb_opponents_minimal(env, ev, seat, sample, context)
            counts["modified"] += any(sorted(world.hands[x]) != sorted(env.hands[x]) for x in context)
            assert public_history(h, seat) == public
            issues = violations(h, world, seat, board)
            counts.update(issues)
            counts["affected"] += bool(issues)
            counts["total"] += 1
    print(dict(counts))


if __name__ == "__main__":
    main()
