"""One hand plan and one reason for keeping or cutting a tile. Public view only."""
from collections import Counter

from backend.engine.board_utils import dora_from_marker
from backend.analysis.intent_analyzer import count_visible_tiles
from backend.analysis.pressure_read import model_evidence
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka
from backend.analysis.tile_roles import connection, spare_tiles, tile_block

_SUIT = {"m": "万子", "p": "筒子", "s": "索子"}


def _sequence_plan(hand, values, can_reach):
    if any(n >= 3 or (len(p) == 1 and (p in values or n != 2)) for p,n in hand.items()):
        return ""
    # Adjacent links in 23456 overlap. Allocate each physical tile once.
    rest = hand.copy()
    links = 0
    for suit in _SUIT:
        for n in range(2, 8):
            a, b = str(n)+suit, str(n+1)+suit
            count = min(rest[a], rest[b])
            links += count
            rest[a] -= count
            rest[b] -= count
    if links >= 4:
        return "保留两面，可争取立直平和。" if can_reach else "保留两面，可争取平和。"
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
        return "七对子", f"已有{'零一二三四五六七'[len(pairs)]}对{note}，可做七对子。"
    suits = Counter(t[-1] for t in total.elements() if len(t) == 2)
    if suits:
        suit, count = suits.most_common(1)[0]
        other = sum(suits.values()) - count
        honors = sum(total.values()) - sum(suits.values())
        if (count >= 8 and other <= 1 and all(len(t) == 1 or t[-1] == suit for t in fixed)):
            if honors:
                return "混一色", f"保留{_SUIT[suit]}和字牌，可做混一色。"
            return "清一色", f"手牌集中在{_SUIT[suit]}，可做清一色。"
    if made:
        return "役牌", f"保留{TILE_CN[made]}这组役牌，可鸣牌提速。"
    value_pair = next((p for p in values if hand[p] == 2 and _outs(view, p)), None)
    if value_pair:
        return "役牌", f"保留役牌{TILE_CN[value_pair]}对子，碰出即可成役。"
    if all(len(t) == 2 and t[0] not in "19" for t in total):
        return "断幺九", "只留中张，可做断幺九。"
    if (not closed and all(m.get("type") != "chi" for m in melds)
            and sum(n >= 2 for n in total.values()) >= 4):
        return "对对和", "保留对子和刻子，可做对对和。"
    return "", _sequence_plan(hand, values, can_reach) if closed and not fixed else ""


def _outs(view, tile):
    return count_visible_tiles(view)[TILE_NAMES_37.index(tile)] < 4


def model_note(c, topic, threats, evidence):
    _, estimate, gains = model_evidence(c, evidence)
    return estimate or (attribution(c, gains) if topic in ("手牌路线", "牌效何切") else "")


def attribution(c, gaps):
    if not gaps:
        return ""
    a = TILE_CN[c["ai_pai"]]
    if (c["ai_shanten"] == c["user_shanten"] and abs(c["ai_ukeire"] - c["user_ukeire"]) <= 2
            and gaps["shape"] >= 10):
        return f"进张相近，切{a}后的牌形评分更高"
    return ""


def shape_detail(view, c, exp, diagram):
    """Use the same decomposition for the diagram and its explanation."""
    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    dora = exp["public"]["dora"]
    if diagram and diagram["kind"] == "blocks":
        names = "、".join(TILE_CN[mjai_to_deaka(r["ghost"][0])] for r in diagram["rows"])
        follow = f"切{a}后，{names}都能配成雀头。"
    elif dora["summary"] and dora["ai_lost"] is not None and dora["ai_lost"] < dora["user_lost"]:
        follow = ""
        if diagram and diagram["rows"][0]["label"] == "成顺":
            group = diagram["rows"][0]["groups"][0]
            run = "".join(TILE_CN[mjai_to_deaka(p)][0] for p in group) + a[-1]
            follow = f"切{a}保留{run}和宝牌{b}，切{b}能留一对{a}当雀头。"
    elif exp["plan"]["pairs"]:
        follow = spare_tiles(view, c["ai_pai"], c["user_pai"], pairs=True)
    else:
        follow = _choice(view, c)
    return follow


def _choice(view, c):
    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    x, y = mjai_to_deaka(c["ai_pai"]), mjai_to_deaka(c["user_pai"])
    hand = Counter(map(mjai_to_deaka, view["human_hand"]))
    hand[x] -= 1
    block = tile_block(hand, y)
    if x != y and block and hand[y] <= 3:
        group, label = block
        if label == "对子":
            return f"切{a}保留一对{b}作雀头，切{b}会拆对。"
        if label == "刻子":
            return f"切{a}保留{b}刻子，切{b}会拆掉面子。"
        name = "".join(TILE_CN[p][0] for p in group) + b[-1]
        return f"切{a}能保留{name}这组{label}。"
    return connection(view, c) or spare_tiles(view, c["ai_pai"], c["user_pai"])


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
    kind, note = _plan(view, hand, melds, closed, bonus, can_reach)
    x, y = mjai_to_deaka(c["ai_pai"]), mjai_to_deaka(c["user_pai"])
    structure = bool(note or tile_block(hand, y) or (hand[x] and tile_block(hand, x)))
    return kind, note, structure


def outcome_points(evidence):
    """Compare the displayed pair even when neither move is the model best."""
    from math import isfinite

    def numeric(x):
        return type(x) in (int, float) and isfinite(x)

    if not isinstance(evidence, (list, tuple)) or len(evidence) != 2 or not all(isinstance(o, dict) for o in evidence):
        return []
    a, b = evidence
    x, y = a.get("ledger_vs_best"), b.get("ledger_vs_best")
    labels = dict(attack_eff="和牌率", attack_val="和牌均点", defense_eff="即铳率", defense_val="放铳均损")
    if not all(isinstance(d, dict) and all(numeric(d.get(k)) for k in labels) for d in (x, y)):
        return []
    gaps = {k: y[k] - x[k] for k in labels}
    cost = min(gaps, key=gaps.get)
    points = []
    # These are contributions to expected points, not changes in the raw
    # probability or conditional payout. Leave small swings in the grid.
    if gaps[cost] <= -150:
        gain = max(gaps, key=gaps.get)
        text = f"相比首选，{labels[cost]}的变化让对照的期望收支减少约{-gaps[cost]:.0f}点"
        if gaps[gain] >= 150:
            text += f"，{labels[gain]}的变化挽回约{gaps[gain]:.0f}点"
        points.append(dict(label="收支", text=text, tone=""))
    pa, pb = a.get("p_deal_in_now"), b.get("p_deal_in_now")
    if not all(numeric(p) and 0 <= p <= 1 for p in (pa, pb)) or pb - pa < .02 - 1e-12:
        return points
    seats = dict(shimocha="下家", toimen="对家", kamicha="上家")
    risks = [(o["deal_in_prob"] * o["cond_loss_points"], o) for o in (b.get("opponents") or [])
             if isinstance(o, dict) and isinstance(o.get("relative"), str) and o["relative"] in seats
             and numeric(o.get("deal_in_prob")) and .001 <= o["deal_in_prob"] <= 1
             and numeric(o.get("cond_loss_points")) and o["cond_loss_points"] > 0]
    if risks:
        _, main = max(risks, key=lambda pair: pair[0])
        text = f"选择这手时，向{seats[main['relative']]}放铳的概率为{main['deal_in_prob']:.1%}，放铳均损约{main['cond_loss_points']:.0f}点"
        points.append(dict(label="风险", text=text, tone="warn"))
    return points
