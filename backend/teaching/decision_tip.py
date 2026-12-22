"""One hand plan and one reason for keeping or cutting a tile. Public view only."""
from collections import Counter
from math import isfinite
from sys import float_info

from backend.engine.board_utils import dora_from_marker
from backend.analysis.intent_analyzer import count_visible_tiles
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka
from backend.analysis.tile_roles import connection, spare_tiles, tile_block

_SUIT = {"m": "万子", "p": "筒子", "s": "索子"}


def _sequence_plan(view, hand, values, can_reach):
    # Simple visual cues, not predictions. Only suggest pinfu as a direction.
    for start in range(1, 8):
        runs = [[str(n)+s for n in range(start, start+3)] for s in "mps"]
        if all(hand[t] for run in runs for t in run):
            ranks = "".join(TILE_CN[t][0] for t in runs[0])
            return f"三门都有{ranks}，可以把这三组顺子留着做三色同顺。"
    for suit in _SUIT:
        missing = [str(n)+suit for n in range(1,10) if not hand[str(n)+suit]]
        if not missing:
            return f"{_SUIT[suit]}从一到九都在，可以保留一气通贯。"
        if len(missing) == 1 and _outs(view, missing[0]):
            return f"{_SUIT[suit]}从一到九快凑齐了，可以往一气通贯做。"
    if any(n >= 3 or (len(p) == 1 and (p in values or n != 2)) for p,n in hand.items()):
        return ""
    links = [(str(n)+s, str(n+1)+s) for s in _SUIT for n in range(2,8)]
    if sum(bool(hand[a] and hand[b]) for a,b in links) >= 4:
        return "这手顺子多，适合留门清，往立直平和做。" if can_reach else "顺子多，留好两面可以往平和做。"
    return ""


def _plan(view, hand, melds, closed, bonus, can_reach):
    """Describe a plausible direction from visible material, without forecasting a win."""
    fixed = [mjai_to_deaka(t) for m in melds for t in m.get("tiles", [])]
    total = hand + Counter(fixed)
    pairs = [t for t in hand if hand[t] == 2]
    winds = {(view.get("round_label") or " ")[0], (view.get("seat_winds") or [""])[0]}
    values = [p for p in ("P","F","C","E","S","W","N") if p in "PFC" or TILE_CN[p] in winds]
    made = next((p for p in values if total[p] >= 3), None)
    if closed and not fixed and len(pairs) >= 4:
        note = "，对子里还有宝牌" if bonus.intersection(pairs) else ""
        return f"手里已经有{'零一二三四五六七'[len(pairs)]}对{note}，可以往七对子做。"
    suits = Counter(t[-1] for t in total.elements() if len(t) == 2)
    if suits:
        suit, count = suits.most_common(1)[0]
        other = sum(suits.values()) - count
        honors = sum(total.values()) - sum(suits.values())
        if (count >= 8 and other <= 1 and all(len(t) == 1 or t[-1] == suit for t in fixed)):
            if honors:
                return f"{_SUIT[suit]}已经很集中，配上字牌可以往混一色做。"
            return f"手牌集中在{_SUIT[suit]}，可保留清一色路线。"
    if made:
        return f"有了{TILE_CN[made]}这组役牌，其他搭子就可以吃碰抢速度。"
    value_pair = next((p for p in values if hand[p] == 2 and _outs(view, p)), None)
    if value_pair:
        return f"留着这对{TILE_CN[value_pair]}，碰出来就有役，其他搭子也好鸣。"
    if all(len(t) == 2 and t[0] not in "19" for t in total):
        return "这手可以全留中张做断幺九，吃碰也有余地。"
    if (not closed and all(m.get("type") != "chi" for m in melds)
            and sum(n >= 2 for n in total.values()) >= 4):
        return "手里对子和刻子多，可以靠碰牌往对对和做。"
    if not closed:
        if not any(len(t) == 1 or t[0] in "19" for t in fixed):
            return "副露全是中张，处理幺九字牌后可做断幺九。"
        return "已经开门了，先留住能做役的部分，再考虑抢速度。"
    return _sequence_plan(view, hand, values, can_reach) if not fixed else ""


def _outs(view, tile):
    return count_visible_tiles(view)[TILE_NAMES_37.index(tile)] < 4


def model_note(c, topic, threats, evidence):
    """Supplement the selected lesson using the same ordered pair of discards."""
    if not evidence or len(evidence) != 2 or any(o.get("attribution_available") is False for o in evidence):
        return ""

    def number(v):
        return type(v) in (int, float) and isfinite(v)

    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    x, y = (o.get("p_deal_in_now") for o in evidence)
    if all(number(p) and 0 <= p <= 1 for p in (x, y)) and abs(x - y) >= .02 - float_info.epsilon:
        return f"模型估计切{a}即时放铳风险约 {x:.1%}，切{b}约 {y:.1%}"

    if topic not in ("手牌路线", "牌效何切"):
        return ""
    left, right = (o.get("components") for o in evidence)
    keys = ("speed", "shape", "value", "risk", "residual")
    if not all(isinstance(row, dict) and all(number(row.get(k)) for k in keys) for row in (left, right)):
        return ""
    gaps = {k: left[k] - right[k] for k in keys}
    if gaps["residual"] >= .2 and gaps["residual"] > sum(abs(gaps[k]) for k in keys[:-1]):
        return "模型分差主要来自综合余项，难以归因到具体牌理"
    if (c["ai_shanten"] == c["user_shanten"] and abs(c["ai_ukeire"] - c["user_ukeire"]) <= 2
            and gaps["shape"] >= .2 and gaps["shape"] > abs(gaps["residual"])):
        return f"进张接近，模型更看好切{a}后的牌形"
    return ""


def hand_tip(view, c, exp, diagram, lead):
    """Use the same decomposition for the diagram and its explanation."""
    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    dora = exp["public"]["dora"]
    if diagram and diagram["kind"] == "blocks":
        names = "、".join(TILE_CN[mjai_to_deaka(r["ghost"][0])] for r in diagram["rows"])
        delta = c["user_ukeire"] - c["ai_ukeire"]
        cost = f"少{delta}枚进张，但" if delta > 0 and c["ai_shanten"] == c["user_shanten"] else "后，"
        follow = f"切{a}{cost}{names}都能配成雀头。"
    elif dora["summary"]:
        follow = dora["summary"]
        if diagram and diagram["rows"][0]["label"] == "成顺":
            group = diagram["rows"][0]["groups"][0]
            run = "".join(TILE_CN[mjai_to_deaka(p)][0] for p in group) + a[-1]
            follow = f"切{a}保留{run}和宝牌{b}，切{b}能留一对{a}当雀头。"
    elif exp["plan"]["pairs"]:
        follow = spare_tiles(view, c["ai_pai"], c["user_pai"], pairs=True) or f"切{a}和{b}都不拆对。"
    else:
        follow = _choice(view, c)
    return dict(lead=lead, follow=follow)


def _choice(view, c):
    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    x, y = mjai_to_deaka(c["ai_pai"]), mjai_to_deaka(c["user_pai"])
    hand = Counter(map(mjai_to_deaka, view["human_hand"]))
    hand[x] -= 1
    block = tile_block(hand, y)
    if x != y and block:
        group, label = block
        if label == "对子":
            return f"切{a}保留一对{b}作雀头。"
        name = b if label == "刻子" else "".join(TILE_CN[p][0] for p in group) + b[-1]
        return f"切{a}保留{name}的{label}。"
    if c["ai_shanten"] != c["user_shanten"]:
        return f"切{a}还差{c['ai_shanten']}步听牌，切{b}还差{c['user_shanten']}步。"
    link = connection(view, c) or spare_tiles(view, c["ai_pai"], c["user_pai"])
    if link:
        return link
    if c["ai_only"]:
        draw = TILE_CN[max(c["ai_only"], key=lambda d: d["rem"])["pai"]]
        return f"切{a}保留进{draw}的机会，切{b}会失去这条路线。"
    delta = c["user_ukeire"] - c["ai_ukeire"]
    if delta:
        return f"切{b if delta > 0 else a}多{abs(delta)}枚进张。"
    return f"切{a}和{b}的进张相同。"


def hand_direction(view, c):
    """Identify material for a route or a real block before building a diagram."""
    melds = (view.get("melds") or [[]])[0]
    closed = all(m.get("type") == "ankan" for m in melds)
    can_reach = (closed and (view.get("scores") or [25000])[0] >= 1000
                 and (view.get("live_left") is None or view["live_left"] >= 4))
    raw = list(view["human_hand"])
    raw.remove(c["ai_pai"])
    hand = Counter(map(mjai_to_deaka, raw))
    bonus = {dora_from_marker(p) for p in view.get("dora_markers") or []} & set(hand)
    bonus.update(mjai_to_deaka(p) for p in raw if p.endswith("r"))
    route = _plan(view, hand, melds, closed, bonus, can_reach)
    if route:
        return route
    x, y = mjai_to_deaka(c["ai_pai"]), mjai_to_deaka(c["user_pai"])
    if tile_block(hand, y) or (hand[x] and tile_block(hand, x)):
        if can_reach:
            return "保留门清，争取立直。"
        return "先比较两手能留下的搭子。"
    return ""
