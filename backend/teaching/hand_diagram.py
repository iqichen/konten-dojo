"""Small tile diagrams for a decision, using only the player's public snapshot."""
from collections import Counter

from backend.analysis.tile_roles import real_groups, tile_block
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka


_ORDER = {p: i for i, p in enumerate(TILE_NAMES_37[:34])}
_SIDES = ("ai", "user")


def _visible(view):
    seen = Counter(view["human_hand"])
    seen.update(view.get("dora_markers") or [])
    for river in view.get("discards", []):
        seen.update(d["pai"] for d in river if not d.get("called"))
    for calls in view.get("melds", []):
        for call in calls:
            seen.update(call["tiles"])
    return seen


def _waits(view, c, exp, reaches):
    rows = []
    for side, reach in zip(_SIDES, reaches):
        waits = c[side + "_waits"]
        if not waits:
            continue
        if len(waits) > 7:  # Never show just a subset of a large wait.
            return None
        live = [w["pai"] for w in waits if w["rem"]]
        dead = [w["pai"] for w in waits if not w["rem"]]
        furiten = c[side + "_furiten"]
        note = ""
        dama = exp.get("dama", {}).get(side)
        if not live:
            note = "待牌已见尽"
        elif furiten:
            note = "振听，不能荣和"
        elif dama and not reach:
            good = [t for t in live if t in dama["with_yaku"]]
            if not good:
                left, scores = view.get("live_left"), view.get("scores")
                can_reach = (type(left) is int and left >= 4 and isinstance(scores, list)
                             and len(scores) == 4 and type(scores[0]) is int and scores[0] >= 1000)
                note = "默听无役，立直可补役" if can_reach else "默听荣和通常无役"
            elif len(good) == len(live):
                note = "默听就有役"
            else:
                note = f"默听只有{TILE_CN[good[0]]}有役" if len(good) == 1 else "默听仅部分待牌有役"
        label = "立直" if reach else "默听" if dama and any(reaches) else "听牌"
        rows.append(dict(label=label, cut=c[side + "_pai"], groups=[[w["pai"] for w in waits]],
                         dead=dead, furiten=furiten, note=note,
                         no_yaku_waits=c.get(side+"_no_yaku_waits", [])))
    return dict(kind="waits", title="切牌后的听口", rows=rows) if rows else None


def _pair_blocks(view, c, raw, hand, suit):
    """Two sequences and a singleton that a live draw can turn into a pair."""
    block = sorted(t for t in hand.elements() if t.endswith(suit))
    if len(block) != 7:
        return None
    available = {t["pai"] for t in c["ai_only"] + c["shared"] if t["rem"]}
    rows = []
    for single in sorted(set(block) & available):
        rest = block.copy()
        rest.remove(single)
        runs = []
        while rest:
            start = int(rest[0][0])
            run = [str(n) + suit for n in range(start, start + 3)]
            if not all(t in rest for t in run):
                break
            for t in run:
                rest.remove(t)
            runs.append(run)
        if rest:
            continue
        ghost = single + "r" if single.startswith("5") and _visible(view)[single] == 3 else single
        rows.append(dict(label=TILE_CN[single] + "作雀头",
                         groups=real_groups(raw, runs + [[single]]), ghost=[ghost]))
    if len(rows) == 2:
        return dict(kind="blocks", title="雀头选择", rows=rows)


def _run_or_pair(view, cuts, exp):
    """A spare tile in a run can pay for keeping dora, or form a pair instead."""
    dora = exp.get("public", {}).get("dora", {})
    costs = [dora.get(s + "_lost") for s in _SIDES]
    if None in costs or costs[0] == costs[1]:
        return None
    i = int(costs[0] > costs[1])
    spare, bonus = cuts[i], cuts[1-i]
    tile, kept = map(mjai_to_deaka, (spare, bonus))
    if len(tile) != 2 or tile == kept:
        return None
    raw = list(view["human_hand"])
    raw.remove(spare)
    hand = Counter(map(mjai_to_deaka, raw))
    block = tile_block(hand, tile) if hand[tile] == 1 else None
    if not block or len(block[0]) != 3:
        return None
    run = block[0]
    groups = real_groups(raw, [run])
    if kept in run:
        groups[0][run.index(kept)] = bonus
    else:
        groups.append([bonus])
    # Split the run before showing the pair. Its remaining two tiles can be
    # grouped only if neither was just discarded to keep the pair.
    other = [p for p in run if p != tile]
    split = [[tile, tile]] + ([other] if kept not in other else [])
    raw = list(view["human_hand"])
    raw.remove(bonus)
    rows = [dict(label="成顺", cut=spare, groups=groups, note="留宝牌"),
            dict(label="留对", cut=bonus, groups=real_groups(raw, split), note="有雀头")]
    return dict(kind="shape", title="顺子与对子的取舍", rows=rows[::-1] if i else rows)


def _shapes(view, cuts, simple):
    rows = []
    for cut, other in (cuts, cuts[::-1]):
        raw = list(view["human_hand"])
        raw.remove(cut)
        hand = Counter(map(mjai_to_deaka, raw))
        tile = mjai_to_deaka(other)
        block = tile_block(hand, tile)
        if block:
            group, note = block
        elif tile == mjai_to_deaka(cut) and other != cut:
            group, note = [tile], "留下赤宝" if other.endswith("r") else "留下普通五"
        elif simple and cut == cuts[0]:
            # A singleton need not be part of the hand's main shape. Show a
            # couple of non-overlapping middle-tile blocks instead.
            groups = []
            for t in sorted(hand, key=_ORDER.get):
                if not hand[t]:
                    continue
                part = tile_block(hand, t)
                if part:
                    groups.append(part[0])
                    hand.subtract(part[0])
                    if len(groups) == 2:
                        break
            if groups:
                rows.append(dict(label="保留", cut=cut, groups=real_groups(raw, groups), note="中张"))
            continue
        else:
            continue
        if simple and cut != cuts[0] and (len(tile) == 1 or tile[0] in "19"):
            note = "还留着幺九牌"
        rows.append(dict(label="保留", cut=cut, groups=real_groups(raw, [group]), note=note))
    if rows:
        if len(rows) == 1 and rows[0].get("cut") != cuts[0]:
            return None
        title = "两手保留牌组" if len(rows) == 2 else "保留牌组"
        if simple:
            title = f"切{TILE_CN[cuts[0]]} · 往断幺九做"
        return dict(kind="shape", title=title, rows=rows)


def hand_diagram(view, c, exp, ai_reach, user_reach) -> dict | None:
    """Groups show real tiles except in waits, where they list structural tile kinds.

    Ghost is a hypothetical extra tile appended after the last group. Each row
    stands alone and may therefore use the same physical copies as another row.
    """
    raw = list(view.get("human_hand", []))
    cuts = (c["ai_pai"], c["user_pai"])
    if any(t not in raw for t in cuts) or any(t not in TILE_CN for t in raw):
        return None
    if cuts[0] == cuts[1] and ai_reach == user_reach:
        return None
    if c["ai_shanten"] == 0 or c["user_shanten"] == 0:
        return _waits(view, c, exp, (ai_reach, user_reach))
    raw.remove(cuts[0])
    hand = Counter(map(mjai_to_deaka, raw))
    calls = (view.get("melds") or [[]])[0]
    fixed = [mjai_to_deaka(t) for m in calls for t in m.get("tiles", [])]
    pairs = sorted((p for p, n in hand.items() if n == 2), key=_ORDER.get)
    if not calls and len(raw) == 13 and len(pairs) >= 4:
        groups = real_groups(raw, [[p, p] for p in pairs])
        count = "零一二三四五六七"[len(pairs)]
        return dict(kind="pairs", title=f"七对子 · 已有{count}对",
                    rows=[dict(label="保留", groups=groups[i:i+4]) for i in range(0, len(groups), 4)])

    winds = {(view.get("round_label") or " ")[0], (view.get("seat_winds") or [""])[0]}
    values = ["P", "F", "C"] + [p for p in "ESWN" if TILE_CN[p] in winds]
    for m in calls:
        tiles = m.get("tiles", [])
        if len(tiles) in (3, 4) and tiles[0] in values and len(set(tiles)) == 1:
            return dict(kind="shape", title="役牌 · 已经有役",
                        rows=[dict(label="已碰" if len(tiles) == 3 else "已杠", groups=[list(tiles)])])
    for p in values:
        if hand[p] >= 3:
            return dict(kind="shape", title="役牌 · 已成刻子", rows=[dict(label="保留", groups=[[p]*3])])
    for p in values:
        if hand[p] == 2 and _visible(view)[p] < 4:
            return dict(kind="shape", title="役牌 · 碰出就有役",
                        rows=[dict(label="保留", groups=[[p, p]], ghost=[p])])

    other = mjai_to_deaka(cuts[1])
    if len(other) == 2 and mjai_to_deaka(cuts[0])[-1] != other[-1]:
        blocks = _pair_blocks(view, c, raw, hand, other[-1])
        if blocks:
            return blocks
    contrast = _run_or_pair(view, cuts, exp)
    if contrast:
        return contrast
    simple = all(len(t) == 2 and t[0] not in "19" for t in list(hand) + fixed)
    return _shapes(view, cuts, simple)
