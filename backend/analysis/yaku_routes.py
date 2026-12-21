"""Find a concrete finish behind a proposed yaku, using public tile counts only."""
from collections import Counter
from functools import lru_cache

from backend.analysis.tile_roles import real_groups
from backend.analysis.intent_analyzer import count_visible_tiles
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka, tile136_to_mjai

_KINDS = TILE_NAMES_37[:34]
_INDEX = {p: i for i, p in enumerate(_KINDS)}
_RUNS = tuple((n, n + 1, n + 2) for s in (0, 9, 18) for n in range(s, s + 7))
_MELDS = _RUNS + tuple((n,) * 3 for n in range(34))
_HEADS = tuple((n, n) for n in range(34))
_PATTERNS = (
    [("三色同顺", tuple(_RUNS[n + s] for s in (0, 7, 14))) for n in range(7)]
    + [("一气通贯", tuple(_RUNS[n + s] for s in (0, 3, 6))) for n in (0, 7, 14)]
    + [("一杯口", (run, run)) for run in _RUNS]
)
_STOCK = Counter(tile136_to_mjai(t) for t in range(136))


def _take(hand, stock, group, budget):
    """A tile is either spent from the hand or drawn once from the unseen supply."""
    held, supply = list(hand), list(stock)
    missing = []
    for t in group:
        if held[t]:
            held[t] -= 1
        elif supply[t] and len(missing) < budget:
            supply[t] -= 1
            missing.append(t)
        else:
            return None
    return tuple(held), tuple(supply), tuple(missing)


@lru_cache(maxsize=4096)
def _finish(hand, stock, melds, budget):
    """Complete the rest of the hand with at most the available number of draws."""
    if budget < 0 or sum(hand) + budget < melds * 3 + 2:
        return None
    for group in _MELDS if melds else _HEADS:
        step = _take(hand, stock, group, budget)
        if not step:
            continue
        left, supply, missing = step
        tail = _finish(left, supply, melds - 1, budget - len(missing)) if melds else ((), ())
        if tail is not None:
            return (group, *tail[0]), (*missing, *tail[1])
    return None


def _path(hand, stock, core, rest, budget):
    step = _take(hand, stock, (t for g in core for t in g), budget)
    if step is None:
        return None
    left, supply, need = step
    result = _finish(left, supply, rest, budget - len(need))
    if result is None:
        return None
    return result[0], (*need, *result[1])


def _diagram(name, cut, raw, core, exposed, missing, ghost):
    groups = [[_KINDS[t] for t in g] for g in core]
    if missing is not None:
        lost = _KINDS[missing]
        last = next(i for i, g in enumerate(groups) if lost in g)
        partial = groups.pop(last)
        index = partial.index(lost)
        partial.remove(lost)
        groups.append(partial)
    actual = real_groups(raw, groups)
    rows = []
    if exposed:
        rows.append(dict(label="已吃", cut=cut, groups=exposed, held=[]))
    if not exposed and len(actual) == 3:
        rows.append(dict(label="保留", cut=cut, groups=actual[:2]))
        actual = actual[2:]
    if actual:
        row = dict(label="待补" if ghost else "保留", cut=cut, groups=actual)
        if ghost:
            row["ghost"] = [ghost]
            row["ghost_at"] = index
        rows.append(row)
    return dict(kind="route", title=f"切{TILE_CN[cut]} · {name}", rows=rows)


def yaku_route(view, c):
    """Only suggest a line if the whole hand can finish at its current shanten.

    Reserve the exact runs first, then solve the remaining melds and pair. A
    witness describes a possible shape, never the actual wall or Satori's intent.
    """
    sa, sb = c["ai_shanten"], c["user_shanten"]
    if not (1 <= sa <= 3 and 1 <= sb <= 3):
        return None
    cuts = (c["ai_pai"], c["user_pai"])
    if mjai_to_deaka(cuts[0]) == mjai_to_deaka(cuts[1]):
        return None
    calls = view["melds"][0]
    raw = view["human_hand"]
    if len(raw) + 3 * len(calls) != 14 or any(t not in raw for t in cuts):
        return None
    stock = tuple(4 - n for n in count_visible_tiles(view))
    whole = Counter(mjai_to_deaka(t) for t in raw)
    if max(stock) > 4 or min(stock) < 0:
        return None
    hands = [tuple(whole[k] - (mjai_to_deaka(cut) == k) for k in _KINDS) for cut in cuts]
    if any(view.get("riichi_declared") or []):
        return None
    draws = (sa + 1, sb + 1)
    for name, pattern in _PATTERNS:
        if name == "一杯口" and any(m["type"] != "ankan" for m in calls):
            continue
        core, exposed = list(pattern), []
        for m in calls:
            if m["type"] == "chi":
                run = tuple(sorted(_INDEX[mjai_to_deaka(t)] for t in m["tiles"]))
                if run in core:
                    core.remove(run)
                    exposed.append(sorted(m["tiles"]))
        rest = 4 - len(calls) - len(core)
        if rest < 0 or not core:
            continue
        need = Counter(t for group in core for t in group)
        deficits = [tuple(t for t, n in need.items() for _ in range(n - hand[t])) for hand in hands]
        if len(deficits[0]) == len(deficits[1]) or min(map(len, deficits)) > 1:
            continue
        i = int(len(deficits[0]) > len(deficits[1]))
        j = 1 - i
        if view.get("live_left") is not None and view["live_left"] < draws[i]:
            continue
        # Do not justify a discard by assuming we draw the same tile back.
        allowed = list(stock)
        allowed[_INDEX[mjai_to_deaka(cuts[i])]] = 0
        path = _path(hands[i], tuple(allowed), core, rest, draws[i])
        if not path or _path(hands[j], stock, core, rest, draws[j]):
            continue
        groups, needed = path
        supply = _STOCK.copy()
        supply.subtract(raw)
        supply.subtract(view.get("dora_markers") or [])
        for river in view["discards"]:
            supply.subtract(d["pai"] for d in river if not d.get("called"))
        for melds in view["melds"]:
            supply.subtract(t for m in melds for t in m["tiles"])
        if any(n < 0 for n in supply.values()):
            return None
        missing = deficits[i][0] if deficits[i] else None
        ghost = _KINDS[missing] if missing is not None else None
        if ghost and not supply[ghost]:
            ghost += "r"
        keep, split = cuts[i], cuts[j]
        kept = list(raw)
        kept.remove(keep)
        ranks = "".join(TILE_CN[_KINDS[t]][0] for t in pattern[0])
        if ghost:
            line = f"切{TILE_CN[keep]}，做{name}的顺子只差{TILE_CN[ghost]}。"
            if name == "三色同顺":
                line = f"切{TILE_CN[keep]}，补{TILE_CN[ghost]}就能凑齐三门{ranks}，做三色同顺。"
        elif name == "一杯口":
            line = f"切{TILE_CN[keep]}，两组{ranks}{TILE_CN[_KINDS[pattern[0][0]]][-1]}可以留着做一杯口。"
        else:
            line = f"切{TILE_CN[keep]}，{name}的三组顺子都能留下。"
        if draws[j] < draws[i]:
            why = f"切{TILE_CN[split]}能快一步，但要拆掉其中一组。"
        elif draws[j] > draws[i]:
            why = f"切{TILE_CN[split]}会拆掉这组牌，离听牌也更远。"
        elif draws[j] == draws[i] and c[("ai", "user")[j]+"_ukeire"] > c[("ai", "user")[i]+"_ukeire"]:
            why = f"切{TILE_CN[split]}进张更多，但这组顺子就得重搭。"
        elif c["ai_ukeire"] == c["user_ukeire"]:
            why = f"切{TILE_CN[split]}进张一样多，却拆掉了做{name}要用的牌。"
        else:
            why = f"切{TILE_CN[split]}会拆掉其中一组，进张也更少。"
        return dict(name=name, keep=keep, split=split, missing=ghost,
                    completion=[[_KINDS[t] for t in g] for g in [*core, *groups]],
                    needs=[_KINDS[t] for t in needed],
                    tip=dict(lead=line, follow=why),
                    diagram=_diagram(name, keep, kept, core, exposed, missing, ghost))
    return None

