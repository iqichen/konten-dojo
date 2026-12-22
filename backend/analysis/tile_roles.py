"""Tile roles in the two visible hands after alternative discards."""
from collections import Counter

from backend.analysis.intent_analyzer import count_visible_tiles
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka


def real_groups(raw, groups):
    """Spend each actual copy at most once, preserving red fives."""
    stock = {}
    for p in sorted(raw):  # pop red before regular when both are available
        stock.setdefault(mjai_to_deaka(p), []).append(p)
    return [[stock[t].pop() for t in group] for group in groups]


def tile_block(hand, tile):
    if hand[tile] >= 2:
        return [tile] * min(3, hand[tile]), "对子" if hand[tile] == 2 else "刻子"
    if len(tile) == 1:
        return None
    n, suit = int(tile[0]), tile[1]
    for offsets in ((-1, 1), (1, 2), (-2, -1), (-1,), (1,), (2,), (-2,)):
        other = [str(n + i) + suit for i in offsets]
        if all(hand[p] for p in other):
            group = sorted([tile] + other)
            if len(group) == 3:
                return group, "顺子"
            if abs(offsets[0]) == 2:
                return group, "坎张"
            return group, "边张" if group[0][0] == "1" or group[1][0] == "9" else "两面"


def spare_tiles(view, first, other, *, pairs=False):
    """What can the retained singleton do, besides completing a pair?"""
    a, b = map(mjai_to_deaka, (first, other))
    counts = Counter(map(mjai_to_deaka, view["human_hand"]))
    if a == b or counts[a] != 1 or counts[b] != 1:
        return ""
    visible = count_visible_tiles(view)
    remaining = lambda t: 4 - visible[TILE_NAMES_37.index(t)]
    na, nb = remaining(a), remaining(b)
    x, y = TILE_CN[first], TILE_CN[other]
    counts[a] -= 1
    pair_count = sum(1 for n in counts.values() if n >= 2)
    need_pair = pairs or pair_count == 0
    block = tile_block(counts, b)
    if na == 0 and nb and need_pair:
        return f"{x}四张全见，留着也配不成对子，{y}还有{nb}张没露面。"
    if block:
        group, label = block
        names = "".join(TILE_CN[t][0] for t in group) + TILE_CN[b][-1]
        route = "不拆对，还" if pairs else ""
        return f"切{x}{route}能留住{names}的{label}" + ("，兼顾普通手。" if pairs else "。")
    if len(b) == 2 and (len(a) == 1 or pairs):
        adjacent = [t for t in TILE_NAMES_37[:27] if t[-1] == b[-1]
                    and abs(int(t[0]) - int(b[0])) == 1 and remaining(t)]
        if adjacent:
            link = TILE_CN[max(adjacent, key=remaining)]
            start = "两张都不拆对，" if pairs else ""
            return start + f"切{x}留下{y}，还能接{link}做顺子。"
    if nb > na and need_pair:
        return f"想再配一对，{y}还有{nb}张未见，{x}只剩{na}张未见。"
    if pairs:
        return f"单看七对子，{y}有{nb}张未见，{x}有{na}张。"
    return ""


def connection(view, c):
    """Name the resulting block, using a real, unseen, improving tile."""
    a, b = c["ai_pai"], c["user_pai"]
    kept = mjai_to_deaka(b)
    if sum(mjai_to_deaka(t) == kept for t in view["human_hand"]) != 1:
        return ""
    draws = {t["pai"]: t["rem"] for t in c["ai_only"]}
    if len(kept) == 1 and draws.get(kept, 0) >= 2:
        value = kept in "PFC" or TILE_CN[kept] in (view["round_label"][0], view["seat_winds"][0])
        if value:
            return f"切{TILE_CN[a]}留下役牌{TILE_CN[b]}，配成对子后就有机会碰出一番。"
    if len(kept) == 2:
        n = int(kept[0])
        for distance in (1, 2):
            next_to = [t for t in draws if len(t) == 2 and t[-1] == kept[-1] and abs(int(t[0])-n) == distance]
            if next_to:
                draw = max(next_to, key=draws.get)
                lo, hi = sorted((n, int(draw[0])))
                shape = "坎张" if distance == 2 else "边张" if lo == 1 or hi == 9 else "两面"
                return f"切{TILE_CN[a]}留下{TILE_CN[b]}，摸{TILE_CN[draw]}就能搭成{shape}。"
    if kept in draws:
        return f"先切{TILE_CN[a]}，留{TILE_CN[b]}配成对子，可以当雀头。"
    return ""
