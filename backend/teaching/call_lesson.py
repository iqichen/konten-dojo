"""Explain two responses to one public discard. No simulator or model inputs."""
from collections import Counter
from dataclasses import dataclass

import riichienv

from backend.engine.board_utils import WIND_CN, hand_to_136, dora_from_marker, sort_tile_key
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka
from backend.analysis.intent_analyzer import count_visible_tiles
from backend.analysis.public_context import safe_tiles

_LABEL = {"chi": "吃", "pon": "碰", "daiminkan": "大明杠", "none": "过"}
_SEAT = ("自家", "下家", "对家", "上家")
_SUIT = {"m": "万", "p": "筒", "s": "索"}


@dataclass(frozen=True)
class CallBranch:
    rest: list[str]
    legal: list[int]
    best: list[int]
    after: int | None
    route: str
    honor: str | None


def _simple(p):
    return len(p) == 2 and p[0] not in "19"


def _valid_group(kind, tiles):
    if not isinstance(tiles, (list, tuple)) or len(tiles) != (3 if kind in ("chi", "pon") else 4):
        return False
    kinds = sorted(map(mjai_to_deaka, tiles))
    if kind == "chi":
        lo = kinds[0]
        return len(lo) == 2 and kinds == [str(int(lo[0]) + i) + lo[1] for i in range(3)]
    return kind in ("pon", "daiminkan", "ankan", "kakan") and len(set(kinds)) == 1


def _option(o):
    kind = o["mjai_type"]
    if kind == "pass":
        kind = "none"
    used = o.get("consumed", [])
    if kind not in _LABEL or not isinstance(used, (list, tuple)):
        raise ValueError
    if kind == "none":
        if used:
            raise ValueError
        return kind, []
    group = [o["pai"], *used]
    if not all(t in TILE_CN for t in group) or not _valid_group(kind, group):
        raise ValueError
    return kind, sorted(used, key=sort_tile_key)


def _distance(hand):
    return int(riichienv.calculate_shanten(hand_to_136(hand)))


def _cuts(rest, kind, pai, used):
    """Legal immediate discard candidates. A kan has an unknown replacement draw."""
    if kind == "daiminkan":
        return []
    banned = {mjai_to_deaka(pai)}
    if kind == "chi":
        a, b = (int(t[0]) for t in used)
        if b == a + 1:
            # Swapping the opposite end of the very same sequence is kuikae.
            banned.update((str(a - 1) + pai[1], str(b + 1) + pai[1]))
    return [i for i, tile in enumerate(rest) if mjai_to_deaka(tile) not in banned]


def _values(board):
    values = {"P": "役牌", "F": "役牌", "C": "役牌"}
    winds = board.get("seat_winds") or []
    seat = winds[0] if len(winds) == 4 else None
    if seat not in WIND_CN or ("oya" in board and board["oya"] != (-WIND_CN.index(seat)) % 4):
        seat = None
    label = board.get("round_label") or ""
    for p in "ESWN":
        name = TILE_CN[p]
        if len(label) == 3 and label[1] in "1234" and label.endswith("局") and label[0] == name:
            values[p] = "场风"
        if name == seat:
            values[p] = "连风牌" if p in values else "自风"
    return values


def _route(board, calls, group, kind, rest, values):
    """Identify an established yaku or a compatible direction, never a win forecast."""
    fixed = [mjai_to_deaka(t) for m in calls for t in m["tiles"]] + list(map(mjai_to_deaka, group))
    hand = Counter(map(mjai_to_deaka, rest))
    all_tiles = hand + Counter(fixed)
    for p in values:
        if all_tiles[p] >= 3:
            return "役牌", p
    suits = Counter(p[1] for p in all_tiles.elements() if len(p) == 2)
    if suits:
        suit, n = suits.most_common(1)[0]
        if n >= 7 and sum(suits.values()) - n <= 2 and all(len(p) == 1 or p[1] == suit for p in fixed):
            return ("混一色" if any(len(p) == 1 for p in all_tiles) else "清一色"), None
    if kind != "chi" and not any(m["type"] == "chi" for m in calls):
        if len(calls) + 1 + sum(n >= 2 for n in hand.values()) >= 4:
            return "对对和", None
    if all(map(_simple, fixed)) and sum(n for t, n in hand.items() if not _simple(t)) <= 1:
        return "断幺九", None
    if len(calls) < 3 and len(board.get("discards", [])) == 4 and board.get("dora_markers"):
        seen = count_visible_tiles(board)
        for p in values:
            if hand[p] == 2 and seen[TILE_NAMES_37.index(p)] < 4:
                return "役牌对子", p
    return "", None


def _chi_name(group):
    ranks = "".join(TILE_CN[mjai_to_deaka(t)][0] for t in group)
    return "吃成" + ranks + _SUIT[group[0][1]]


def _describe(board, calls, kind, used, pai, values, before):
    group = sorted([pai, *used], key=sort_tile_key)
    rest = list(board["human_hand"])
    for p in used:
        rest.remove(p)
    choices = _cuts(rest, kind, pai, used)
    distances = {i: _distance(rest[:i] + rest[i+1:]) for i in choices}
    after = min(distances.values()) if kind != "daiminkan" else None
    best = [i for i in choices if distances[i] == after]
    goal, honor = _route(board, calls, group, kind, rest, values)
    branch = CallBranch(rest, choices, best, after, goal, honor)
    route = "可做" + goal if goal else ""
    name = TILE_CN[pai]
    action = _chi_name(group) if kind == "chi" else _LABEL[kind] + name
    speed = ""
    if after is not None:
        if after == 0 and before > 0:
            speed = "有机会直接听牌"
        elif after < before:
            speed = "能向听牌推进一步"
        elif after > before:
            speed = "反而离听牌更远"
        else:
            speed = "没有更接近听牌"
    if pai in values:
        route = values[pai]
        if board["human_hand"].count(pai) >= 3:
            lead = f"手里已有{name}刻子，不鸣牌仍有役。"
        elif len(calls) == 3:
            lead = f"{action}就有役，剩下要留一张单骑。"
        else:
            lead = f"{action}就有役，剩下的搭子也可以吃碰。"
    elif goal == "役牌":
        route = TILE_CN[honor] + "已有役"
        lead = f"已有{TILE_CN[honor]}这组役牌，{action}" + (speed or "不用另找役") + "。"
    elif goal == "役牌对子":
        route = "还可碰" + TILE_CN[honor]
        lead = f"{action}后，手里的{TILE_CN[honor]}如果能碰出来就有役。"
    elif route:
        lead = f"{action}，{route}。"
        if route == "可做断幺九":
            edge = next((p for p in rest if not _simple(mjai_to_deaka(p))), None)
            lead = (f"{action}后，做断幺九还得去掉{TILE_CN[edge]}。" if edge
                    else f"{action}后全是中张，可以做断幺九。")
    else:
        bonus = {dora_from_marker(t) for t in board.get("dora_markers", [])}
        has_bonus = any(t.endswith("r") or t in bonus for t in group + rest)
        caution = "宝牌不算役，副露后还需另找役" if has_bonus else "副露后还需明确成役路线"
        lead = f"{action}{speed}，{caution}。"
    row = dict(label=_LABEL[kind], groups=[group], held=used, note=route or speed or "要补摸岭上牌")
    return row, lead, branch


def _compare(board, first, other):
    options = (first, other)
    choices = [_option(o) for o in options]
    if choices[0] == choices[1] or not any(k != "none" for k, _ in choices):
        return None
    hand, melds = board["human_hand"], board["melds"]
    if not isinstance(hand, list) or len(melds) != 4 or not isinstance(melds[0], list):
        return None
    calls = melds[0]
    if len(calls) >= 4 or len(hand) != 13 - 3 * len(calls):
        return None
    if any(not _valid_group(m["type"], m["tiles"]) for m in calls):
        return None
    closed = all(m["type"] == "ankan" for m in calls)
    declared = board.get("riichi_declared", [False] * 4)
    if len(declared) != 4 or any(type(v) is not bool for v in declared) or declared[0]:
        return None
    actor = board.get("last_actor")
    if actor is not None and (type(actor) is not int or actor not in (1, 2, 3)):
        return None
    if actor not in (None, 3) and any(k == "chi" for k, _ in choices):
        return None
    if board.get("live_left") is not None and board["live_left"] <= 0:
        return None
    i = int(choices[0][0] == "none")
    pai = options[i]["pai"]
    if board.get("last_tile") not in (None, pai) or options[1-i].get("pai") not in (None, pai):
        return None
    stock = Counter([*hand, pai] + [t for m in calls for t in m["tiles"]])
    if any(t not in TILE_CN or n > (1 if t.endswith("r") else 3 if t[0] == "5" else 4)
           for t, n in stock.items()):
        return None
    before, values = _distance(hand), _values(board)
    rows, lines, discards, branches = [], [], [], []
    for kind, used in choices:
        if kind == "none":
            held = choices[i][1]
            note = "保留门清" if closed else "保留手牌"
            rows.append(dict(label="过", groups=[held], held=held, note=note))
            lines.append("")
            discards.append([])
            branches.append(None)
        else:
            row, line, branch = _describe(board, calls, kind, used, pai, values, before)
            rows.append(row)
            lines.append(line)
            branches.append(branch)
            discards.append([branch.rest[j] for j in branch.legal])
    kind = choices[i][0]
    threats = [s for s in (1, 2, 3) if declared[s]]
    kinds = {k for k, _ in choices}
    if "none" not in kinds:
        lead, follow = lines
        if kinds == {"chi"}:
            # Contrast the exact tiles one chi spends and the other can keep.
            # The retained set must survive at least one legal follow-up discard.
            for j, row in enumerate(rows):
                kept = Counter(rows[1-j]["held"]) - Counter(row["held"])
                if kept and Counter(discards[j]) - kept:
                    names = "、".join(TILE_CN[t] for t in kept.elements())
                    lines[j] = f"{_chi_name(row['groups'][0])}，手里还能留{names}。"
            lead, follow = lines
        elif kinds == {"pon"}:
            # Two different pon actions on the same tile can only differ by
            # which red or ordinary five is left concealed.
            for j, row in enumerate(rows):
                red = any(p.endswith("r") for p in row["held"])
                row["note"] = "赤五入碰" if red else "手留赤五"
                lines[j] = ("用赤五碰，就能把这张宝牌固定下来。" if red
                            else "用两张普通五碰，赤五就留在手里。")
            lead, follow = lines
        elif kinds == {"pon", "daiminkan"}:
            lead = "碰只用手里的两张，大明杠要把三张都用上。"
            follow = "开杠能补摸岭上牌，也会多翻宝牌。"
        elif kinds == {"chi", "pon"}:
            chi = next(j for j, (k, _) in enumerate(choices) if k == "chi")
            tile = mjai_to_deaka(pai)
            if sum(mjai_to_deaka(t) == tile for t in hand) == 2:
                lines[chi] = f"吃成顺子还能把这对{TILE_CN[tile]}留作雀头。"
            lead, follow = lines
    else:
        if closed and not calls and sum(n == 2 for n in Counter(map(mjai_to_deaka, hand)).values()) >= 4:
            passing = "过了能保住门清，还能往七对子做。"
        elif closed:
            enough = (board.get("scores") or [0])[0] >= 1000 and (board.get("live_left") or 0) >= 8
            passing = "过了能保留门清，给立直留机会。" if enough else "过了能保留门清，牌形也还能改。"
        elif kind == "pon" and sum(mjai_to_deaka(t) == mjai_to_deaka(pai) for t in hand) == 2:
            passing = f"不鸣牌可将这对{TILE_CN[mjai_to_deaka(pai)]}留作雀头。"
        else:
            passing = "过了不用马上出牌，手里的牌还能重新组合。"
        lines[1-i] = passing
        lead, follow = lines
        if kind == "daiminkan":
            follow = "大明杠能补摸岭上牌，也会给各家增加宝牌机会。"
    if threats:
        pressure = "、".join(_SEAT[s] for s in threats) + "已立直"
        if "daiminkan" in kinds:
            follow = pressure + "，开杠也可能给对方增加宝牌。"
        elif i:
            lead = pressure + "，不鸣牌可保留手牌用于防守。"
        else:
            common = set.intersection(*(set(safe_tiles(board, seat)) for seat in threats))
            out = next((p for p in discards[i] if mjai_to_deaka(p) in common), None)
            follow = (pressure + f"，{rows[i]['label']}完还能打现物{TILE_CN[out]}。"
                      if out else pressure + "，鸣完就要打牌，先看有没有现物。")
    lesson = dict(topic="鸣牌取舍", tip=dict(lead=lead, follow=follow),
                  diagram=dict(kind="call", title="鸣牌取舍", rows=rows))
    return lesson, choices, branches, before, threats


def explain_call(board, first, other) -> dict | None:
    """Only for legal calls on a discard, with enough information to show both actions."""
    try:
        comparison = _compare(board, first, other)
        return comparison[0] if comparison else None
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None
