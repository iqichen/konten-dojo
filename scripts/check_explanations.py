"""Local smoke study on freshly generated decision prefixes. Never reads replays."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import random
from pathlib import Path
import sys
import time

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.teaching.discard_explanation import explain_discard
from backend.analysis.intent_analyzer import count_visible_tiles, compute_discard_ukeire
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka
from backend.puzzle.puzzle_gen import PuzzleBank


def verify_line(board, a, b, plan):
    """Reconstruct visible inventory independently for each proposed line."""
    counts = Counter()
    for side, first in enumerate((a, b)):
        hand = list(board["human_hand"])
        rivers = [list(r) for r in board["discards"]]
        cut = first["pai"]
        for turn in plan["line"]:
            hand.remove(cut)
            rivers[0].append({"pai": cut})
            before = dict(board, human_hand=list(hand), discards=rivers)
            draw = turn["draw"]
            before_cnt = count_visible_tiles(before)
            assert before_cnt[TILE_NAMES_37.index(draw)] < 4
            if draw.startswith("5"):
                plain = hand.count(draw) + board["dora_markers"].count(draw)
                plain += sum(d["pai"] == draw and not d.get("called") for r in rivers for d in r)
                plain += sum(m["tiles"].count(draw) for melds in board["melds"] for m in melds)
                if plain == 3:
                    draw += "r"
            hand.append(draw)
            current = dict(before, human_hand=hand)
            move = turn["moves"][side]
            for option in (move["forward"], move["retreat"], move["forward"].get("escape")):
                if option is None:
                    continue
                tile = option["cut"]
                assert tile in hand
                result = compute_discard_ukeire(current, tile)
                assert result["shanten"] == option["shanten"] and result["ukeire"] == option["ukeire"]
                if not option["shanten"]:
                    river = {mjai_to_deaka(t["pai"]) for t in rivers[0]} | {mjai_to_deaka(tile)}
                    assert bool(river.intersection(t["pai"] for t in option["waits"])) == option["furiten"]
                    counts["wait_checks"] += 1
                counts["cuts"] += 1
            cut = move["forward"]["cut"]
            if move["retreat"]:
                assert set(move["retreat"]["safe"]) > set(move["forward"]["safe"])
                counts["defensive_alternatives"] += 1
    return counts


def check_pair(board, a, b):
    def explain(view, draws=None):
        return explain_discard(view, a["pai"], b["pai"], ai_reach=a["mjai_type"] == "reach",
                               user_reach=b["mjai_type"] == "reach", draws=draws)
    counts = Counter(pairs=1)
    root = explain(board)
    assert root == explain(dict(board, hidden_hands=["9m"]*13, wall=["C"]*136, ron_tiles=["5sr"], stage="call"))
    counts["hidden_checks"] += 1
    plan = root["explanation"]["plan"]
    counts["two_turn"] += len(plan["line"]) == 2
    counts["furiten"] += bool(plan["furiten"])
    counts["multi_riichi"] += sum(board["riichi_declared"][1:]) >= 2
    for side, cases in root["explanation"]["values"].items():
        for case in cases:
            assert sum(row["rem"] for row in case["rows"]) == root[side+"_ukeire"]
            for row in case["rows"]:
                tsumo, ron = row["tsumo"], row["ron"]
                assert tsumo and tsumo["points"] == sum(tsumo["shares"]) > 0
                assert not root[side+"_furiten"] or not ron
                if ron and case["target"]:
                    assert ron["direct"] - ron["other"] == ron["points"]
                counts["payment_checks"] += 1
    if plan["line"]:
        for opt in plan["line"][0]["menu"]:
            line = explain(board, [opt["pai"]])["explanation"]["plan"]
            counts.update(verify_line(board, a, b, line))
            counts["draws"] += 1
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-stage", type=int, default=5)
    parser.add_argument("--seed", type=int, default=12191)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    bank = PuzzleBank()
    stats, future = Counter(), []
    start = time.monotonic()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for stage in ("efficiency", "defense", "all_last", "riichi"):
            for _ in range(args.per_stage):
                p, _ = bank._build_one_puzzle(stage, 4)
                cut = [o for o in p["ranked"] if o["mjai_type"] in ("reach", "dahai") and o.get("pai")]
                if len(cut) < 2 or cut[0] != p["ranked"][0]:
                    stats["out_of_scope"] += 1
                    continue
                a, b = cut[:2]
                future.append(pool.submit(check_pair, p["board"], a, b))
            print(stage, len(future), flush=True)
        for result in future:
            stats.update(result.result())
    print(json.dumps(dict(stats=stats, seconds=round(time.monotonic()-start, 1),
                          seed=args.seed, device=bank.model.device_label), ensure_ascii=False))


if __name__ == "__main__":
    main()
