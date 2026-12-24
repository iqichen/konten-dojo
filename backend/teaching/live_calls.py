"""Explain a call or pass from the public pre-action view, in play or in a puzzle."""
from collections import Counter

import riichienv as ri
from riichienv import _riichienv as core

from backend.engine.board_utils import WIND_CN
from backend.teaching.call_lesson import _chi_name, _compare, _option, _simple, _values
from backend.analysis.dama_evidence import _COPIES
from backend.analysis.intent_analyzer import YAKU_CN, count_visible_tiles
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka
from backend.analysis.public_context import safe_tiles
from backend.analysis.pressure_read import distance
from backend.teaching.native_evidence import native_contrast


_WINDS = (ri.Wind.East, ri.Wind.South, ri.Wind.West, ri.Wind.North)
_SEATS = ("自家", "下家", "对家", "上家")
_MELDS = {"chi": ri.MeldType.Chi, "pon": ri.MeldType.Pon, "ankan": ri.MeldType.Ankan,
          "daiminkan": ri.MeldType.Daiminkan, "kakan": ri.MeldType.Kakan}


def _ready(view, kind, group, rest, cuts, seen):
    """Check every immediate tenpai branch. Include dead waits in discard furiten."""
    seat, label = (view.get("seat_winds") or [""])[0], view.get("round_label") or ""
    if (seat not in WIND_CN or len(label) != 3 or label[0] not in WIND_CN
            or label[1] not in "1234" or label[2] != "局"
            or view.get("oya") != (-WIND_CN.index(seat)) % 4 or len(view.get("discards", [])) != 4):
        return ""
    conditions = core.Conditions(player_wind=_WINDS[WIND_CN.index(seat)],
                                 round_wind=_WINDS[WIND_CN.index(label[0])])
    used = Counter()

    def allocate(p):
        tile = _COPIES[p][used[p]]
        used[p] += 1
        return tile

    melds, fixed = [], set()
    for m in view["melds"][0] + [dict(type=kind, tiles=group)]:
        ids = sorted(allocate(t) for t in m["tiles"])
        fixed.update(ids)
        melds.append(ri.Meld(_MELDS[m["type"]], ids, m["type"] != "ankan"))
    standing = list(map(allocate, rest))
    own = {mjai_to_deaka(d["pai"]) for d in view["discards"][0]}
    live = []
    for i in cuts:
        hand = standing[:i] + standing[i+1:]
        blocked = fixed.union(hand)
        waits = {}
        for k, p in enumerate(TILE_NAMES_37[:34]):
            tile = next((n for n in range(k*4+3, k*4-1, -1) if n not in blocked), None)
            if tile is None:
                continue
            # Pass a completed hand to the native scorer. A kan adds a tile
            # and makes the Python wrapper's length-based inference ambiguous.
            r = core.HandEvaluator(sorted(hand + [tile]), melds).calc(tile, [], [], conditions)
            if r.has_win_shape:
                waits[p] = (seen[k], {y for y in r.yaku if y in YAKU_CN} if r.is_win else set())
        if not waits:
            return ""
        furiten = bool(waits.keys() & (own | {mjai_to_deaka(rest[i])}))
        live.extend((p, yaku, furiten) for p, (count, yaku) in waits.items() if count < 4)
    if not live:
        return "但待牌都已见尽"
    good = [(p, yaku) for p, yaku, blocked in live if yaku and not blocked]
    if not any(y for _, y, _ in live):
        return "但这些听口通常都无役"
    if not good:
        return "但有役的听法都振听，不能荣和"
    valid = {p for p, _ in good}
    if len(valid) == 1 and len({p for p, _, _ in live}) > 1:
        return f"但通常只有{TILE_CN[next(iter(valid))]}能荣和"
    if len(good) != len(live):
        return "要留意哪些听口能荣和"
    shared = set.intersection(*(yaku for _, yaku in good))
    for y in (7, 8, 9, 10, 11, 12, 17, 16, 21, 27, 29, 15, 26, 22, 23, 24):
        if y in shared:
            name = {7: "白", 8: "发", 9: "中"}.get(y, YAKU_CN[y])
            return f"有{name}这组役牌" if y in (7, 8, 9) else f"能靠{name}和牌"
    return "普通荣和也有役"


def _danger(view, rest, legal, best, held, threats, after):
    who = "、".join(_SEATS[s] for s in threats)
    if len(view.get("discards", [])) != 4 or not all(view["discards"][s] for s in threats):
        return f"{who}已立直，鸣完马上就要出牌。"
    common = set.intersection(*(set(safe_tiles(view, s)) for s in threats))
    noun = "共同现物" if len(threats) > 1 else "现物"
    usable = {i for i in legal if mjai_to_deaka(rest[i]) in common}
    if usable and usable.isdisjoint(best):
        cost = "马上听牌" if not after else "尽量做快"
        return f"{who}已立直，鸣后想{cost}就没法用{noun}。"
    if usable:
        return f"{who}已立直，鸣后还有{noun}能打。"
    if any(mjai_to_deaka(p) in common for p in held) and not any(mjai_to_deaka(p) in common for p in rest):
        return f"{who}已立直，鸣牌会用掉最后的{noun}。"
    return f"{who}已立直，鸣完没有能直接打的{noun}。"


def _pass(view, kind, held, before, seen):
    fixed = view["melds"][0]
    hand = Counter(map(mjai_to_deaka, view["human_hand"]))
    closed = all(m["type"] == "ankan" for m in fixed)
    if not fixed and sum(n == 2 for n in hand.values()) >= 4:
        return "不鸣牌能留住门清，还能往七对子做。"
    if closed:
        if (view.get("scores") or [0])[0] >= 1000 and (view.get("live_left") or 0) >= 8:
            return "不鸣牌保留门清，还能争取立直。"
        return "不鸣牌保住门清，自摸本身就有役。"
    if not before:
        return "不鸣牌就能保住原来的听口。"
    for p in map(mjai_to_deaka, held):
        if hand[p] == 2:
            return f"不鸣牌可将这对{TILE_CN[p]}留作雀头。"
    if kind == "pon":
        return f"手里的{TILE_CN[mjai_to_deaka(held[0])]}已经成刻，不鸣牌也不用拆。"
    a, b = map(mjai_to_deaka, held)
    block = TILE_CN[a][0] + TILE_CN[b]
    ranks = [int(a[0])-1, int(b[0])+1] if int(b[0]) == int(a[0])+1 else [int(a[0])+1]
    outs = [str(n) + a[1] for n in ranks if 1 <= n <= 9]
    live = [p for p in outs if seen[TILE_NAMES_37.index(p)] < 4]
    if not live:
        if len(outs) == 1:
            return f"不鸣牌的话，{block}要等的{TILE_CN[outs[0]]}就见尽了。"
        return f"不鸣牌的话，{block}两头的牌就都见尽了。"
    if len(live) == 2:
        return f"不鸣牌还能保留{block}的两面。"
    return f"不鸣牌的话，{block}这搭还能等{TILE_CN[live[0]]}。"


def _run_goal(melds, group, rest, best):
    """A three-run route must survive a fastest legal discard without double use."""
    fixed = [tuple(sorted(map(mjai_to_deaka, m["tiles"]))) for m in melds if m["type"] == "chi"]
    current = tuple(map(mjai_to_deaka, group))
    rank, suit = int(current[0][0]), current[0][1]
    def sequence(start, color):
        return tuple(str(n) + color for n in range(start, start+3))
    for name, runs in (("三色同顺", [sequence(rank, s) for s in "mps"]),
                       ("一气通贯", [sequence(k, suit) for k in (1, 4, 7)])):
        if current not in runs:
            continue
        missing = [r for r in runs if r != current and r not in fixed]
        if len(missing) + len(melds) + 1 > 4:
            continue
        required = Counter(t for r in missing for t in r)
        if any(required <= Counter(map(mjai_to_deaka, rest[:i] + rest[i+1:])) for i in best):
            return name
    return ""


def _action_line(view, kind, pai, group, before, branch, seen):
    rest, after, best = branch.rest, branch.after, branch.best
    action = _chi_name(group) if kind == "chi" else "碰" + TILE_CN[pai]
    if after == 0:
        checked = _ready(view, kind, group, rest, best, seen)
        if checked:
            return f"{action}{'也' if not before else ''}能听牌，{checked}。"
    speed = ("能快一步" if after < before else "也没更接近听牌" if after == before else "反而离听牌更远")
    values = _values(view)
    if pai in values:
        if view["human_hand"].count(pai) >= 3:
            return f"手里已有{TILE_CN[pai]}刻子，不鸣牌仍有役。"
        return f"{action}就有役" + ("，也能快一步。" if after < before else "，但离听牌并没更近。")
    melds = view["melds"][0]
    if branch.route == "役牌":
        return f"有{TILE_CN[branch.honor]}这组役牌，{action}{speed}。"
    if kind == "chi":
        goal = _run_goal(melds, group, rest, best)
        if goal:
            return f"{action}，能把{goal}需要的顺子凑齐。"
    if branch.route == "役牌对子":
        return f"{action}{speed}，还要争取把{TILE_CN[branch.honor]}碰出来做役。"
    if branch.route:
        return f"{action}{speed}，可以往{branch.route}做。"
    locked = [mjai_to_deaka(t) for m in melds for t in m["tiles"]] + list(map(mjai_to_deaka, group))
    if any(not _simple(t) for t in locked):
        return f"{action}{speed}，副露里带幺九牌，做不了断幺九。"
    return f"{action}{speed}，做断幺九还得去掉手里的幺九牌。"


def puzzle_call_options(first, other, evidence):
    """Only attach native metrics when both rows identify the displayed actions in order."""
    keys = ("mjai_type", "pai", "consumed", "action_id")
    pair = [{k: row[k] for k in keys if k in row} for row in (first, other)]
    ids = [row.get("action_id") for row in pair]
    if (not evidence or len(evidence) != 2 or ids[0] == ids[1]
            or not all(type(i) is int and 0 <= i <= 681 for i in ids)):
        return pair
    for row, data in zip(pair, evidence):
        if (data.get("radar_v") != 3 or type(data.get("action_id")) is not int
                or any(data.get(k, row.get(k)) != row.get(k) for k in keys)):
            return pair
    metrics = ("attack", "ledger_vs_best", "relative_pt", "p_deal_in_now", "conditional_loss", "opponents")
    return [dict(row, **{k: data[k] for k in metrics if k in data}) for row, data in zip(pair, evidence)]


def call_feedback(view, first, other, pick) -> tuple[str, str, str, dict | None] | None:
    """Respond to the actual pick while preserving the order of the diagram."""
    try:
        comparison = _compare(view, first, other)
        if not comparison:
            return None
        lesson, choices, branches, before, threats = comparison
        diagram = lesson["diagram"]
        options = (first, other)
        # A manually selected comparison can exclude the player's original move.
        picked = choices.index(_option(pick)) if pick is not None else None
        if picked is not None and choices[picked][0] != "none" and pick["pai"] != options[picked]["pai"]:
            return None
        kinds = {k for k, _ in choices}
        if "none" in kinds:
            labels = {"none": "跳过", "pon": "碰", "chi": "吃", "daiminkan": "大明杠"}
            names = [labels[k] for k, _ in choices]
            data = native_contrast(options, *names, call=True)
            if data:
                facts = dict(data["facts"])
                main = "，".join(facts[k] for k in ("和率", "打点", "副露") if k in facts)
                i = names.index("跳过")
                after = branches[1-i].after if branches[1-i] else None
                detail = "开杠后还需补摸岭上牌"
                if after is not None:
                    keep = f"跳过保持{distance(before)}"
                    active = f"{names[1-i]}后最快可到{distance(after)}"
                    detail = f"{active}，{keep}" if picked == 1-i else f"{keep}，{active}"
                if threats:
                    detail += "，" + "、".join(_SEATS[s] for s in threats) + "已立直，鸣后还要考虑出牌风险"
                row = diagram["rows"][1-i]
                if after == 0:
                    branch = branches[1-i]
                    checked = _ready(view, choices[1-i][0], row["groups"][0], branch.rest,
                                     branch.best, count_visible_tiles(view))
                    row["note"] = "可听牌" + ("，" + checked if checked else "")
                else:
                    row["note"] = "补摸岭上牌" if after is None else f"最快{after}向听"
                main = main or next(iter(facts.values()), "")
                lead = data["lead"] + "，" + (main or detail)
                return "鸣牌取舍", lead + "。", detail + "。" if main else "", diagram
        if picked is None:
            return "鸣牌取舍", lesson["tip"]["lead"], lesson["tip"]["follow"], diagram
        if "daiminkan" in kinds:
            main = "大明杠能补摸岭上牌，也会多翻宝牌。"
            if threats:
                detail = "、".join(_SEATS[s] for s in threats) + "已立直，开杠也可能帮对方加分。"
            elif "pon" in kinds:
                detail = "碰只用两张，杠要把三张都固定下来。"
            elif "chi" in kinds:
                detail = "吃牌还能把手里的刻子留下。"
            else:
                tile = next(o["pai"] for o in options if o["mjai_type"] == "daiminkan")
                if tile in _values(view):
                    detail = f"{TILE_CN[tile]}已成刻，不鸣牌仍有役。"
                elif all(m["type"] == "ankan" for m in view["melds"][0]):
                    detail = "不鸣牌能保住门清，开杠就不能立直。"
                else:
                    detail = "不鸣牌也能保住这组刻子，不用额外翻宝牌。"
                if choices[picked][0] == "none":
                    main, detail = detail, main
            return "鸣牌取舍", main, detail, diagram
        passed = choices[picked][0] == "none"
        i = 1 - picked if passed else picked
        kind, held = choices[i]
        pai = options[i]["pai"]
        group = diagram["rows"][i]["groups"][0]
        branch = branches[i]
        rest, best = branch.rest, branch.best
        seen = count_visible_tiles(view)
        if any(n > 4 for n in seen):
            return None
        active = _action_line(view, kind, pai, group, before, branch, seen)
        if threats:
            risk = _danger(view, rest, branch.legal, best, held, threats, branch.after)
            return ("鸣牌取舍", risk, active, diagram) if passed else ("鸣牌取舍", active, risk, diagram)
        if "none" not in kinds:
            if kinds == {"chi", "pon"}:
                three = sum(mjai_to_deaka(t) == mjai_to_deaka(pai) for t in view["human_hand"]) == 3
                contrast = ("吃牌能保住手里的刻子，碰牌就得拆开。" if three
                            else f"吃牌能保住这对{TILE_CN[mjai_to_deaka(pai)]}，碰牌就得用掉。")
                return "鸣牌取舍", active, contrast, diagram
            if kinds == {"chi"}:
                kept = Counter(choices[1-i][1]) - Counter(held)
                if kept and Counter(rest[j] for j in best) - kept:
                    names = "、".join(TILE_CN[t] for t in kept.elements())
                    contrast = f"这样还能留住{names}，另一种吃法会用掉。"
                else:
                    contrast = ""
                return "鸣牌取舍", active, contrast, diagram
            lines = (lesson["tip"]["lead"], lesson["tip"]["follow"])
            return "鸣牌取舍", lines[picked], lines[1-picked], diagram
        keep = _pass(view, kind, held, before, seen)
        return ("鸣牌取舍", keep, active, diagram) if passed else ("鸣牌取舍", active, keep, diagram)
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, RuntimeError):
        return None
