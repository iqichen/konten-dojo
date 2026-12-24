"""Rank decision-time evidence once for puzzles, live feedback and settlement."""
from backend.ai.satori_engine import TILE_CN
from backend.analysis.pressure_read import distance, pressure_read
from backend.analysis.yaku_routes import yaku_route
from backend.teaching.decision_tip import attribution, hand_direction, shape_detail, outcome_points
from backend.teaching.hand_diagram import hand_diagram
from backend.teaching.listening_tip import listening_tip, ready_or_wait
from backend.teaching.placing_tip import placing_tip
from backend.ai.satori_identity import MODEL_DISPLAY_NAME
from backend.teaching.native_evidence import native_contrast


def _native_card(view, c, ar, ur, evidence):
    exp = c["explanation"]
    sa, sb = c["ai_shanten"], c["user_shanten"]
    a, b = ("切" + TILE_CN[c[s + "_pai"]] for s in ("ai", "user"))
    if ar != ur:
        a += "立直" if ar else ("默听" if sa == 0 else "")
        b += "立直" if ur else ("默听" if sb == 0 else "")
    data = native_contrast(evidence, a, b)
    if not data:
        return None
    focus, facts = data["focus"], data["facts"]
    delta = c["ai_ukeire"] - c["user_ukeire"]
    if sa != sb:
        shape = f"{a}后{distance(sa)}，{b}后{distance(sb)}"
    elif a != b and c["ai_pai"] == c["user_pai"]:
        shape = "同牌立直与默听的待牌相同，默听可改听或退守"
    else:
        unit = "待牌" if sa == 0 else "进张"
        shape = (f"同为{distance(sa)}，{a}{'多' if delta > 0 else '少'} {abs(delta)} 枚{unit}"
                 if delta else f"同为{distance(sa)}，各有 {c['ai_ukeire']} 枚{unit}")
        if delta < 0 and sa > 0 and focus in ("防守", "打点", "和率", "路线"):
            emphasis = {"防守": "安全性", "打点": "和牌打点", "和率": "最终和率", "路线": "和牌路线"}
            shape += f"，{'取舍在于' if data['close'] else '这一打更看重'}{emphasis[focus]}"
    tc = c.get("tenpai_compare")
    if tc and min(c["ai_ukeire"], c["user_ukeire"]) and tc["ai_avg_waits"] != tc["user_avg_waits"]:
        shape += f"，进听后最宽听口平均分别为 {tc['ai_avg_waits']:g} 和 {tc['user_avg_waits']:g} 枚"
    elif sa == sb and sa > 0 and (c["ai_only"] or c["user_only"]):
        side = "ai" if delta >= 0 and c["ai_only"] else "user"
        tile = max(c[side+"_only"], key=lambda t: t["rem"])
        shape += f"，例如{TILE_CN[tile['pai']]}还剩 {tile['rem']} 枚未见，只有{a if side == 'ai' else b}能进张"
    if exp["reason"] in ("furiten", "exhausted", "yaku"):
        shape = exp["summary"]
    elif ar != ur and exp["dama"]:
        note = next(iter(exp["dama"].values()))
        if note and note.get("summary"):
            shape += "，" + note["summary"]
    for side, action in (("ai", a), ("user", b)):
        missing = c.get(side+"_no_yaku_waits")
        if missing:
            shape += f"，{action}后{'、'.join(TILE_CN[t] for t in missing)}通常无役"
    topic = ("立直抉择" if ar != ur else "押退判断" if focus == "防守" else
             "听口取舍" if min(sa, sb) == 0 else "手牌路线" if focus in ("打点", "路线") else "牌效何切")
    theme = {"防守": "防守避铳", "打点": "打点取舍", "路线": "和牌路线", "和率": "和牌率"}.get(focus, "综合取舍")
    lead = data["lead"] + "，" + ("，".join(t for _, t in facts[:2]) or shape)
    extra = []
    if facts:
        extra.append(("听口" if min(sa, sb) == 0 else "牌形", shape))
    placing = placing_tip(view, c, exp, ar, ur)
    if placing:
        topic = "南四顺位"
        extra.append(("点况", placing["lead"] + placing["follow"]))
    elif facts[2:]:
        extra.append(facts[2])
    elif exp["public"]["defense"]["summary"]:
        extra.append(("防守", exp["public"]["defense"]["summary"]))
    elif exp["public"]["dora"]["summary"]:
        extra.append(("宝牌", exp["public"]["dora"]["summary"]))
    diagram = hand_diagram(view, c, exp, ar, ur) if min(sa, sb) == 0 else None
    card = _card(topic, theme, lead.rstrip("。"), diagram, *extra)
    reason = exp["reason"] if exp["reason"] in ("furiten", "exhausted", "yaku", "riichi") else "native"
    card.update(reason=reason, summary=card["tip"]["lead"] + card["tip"]["follow"],
                native_comparison=data)
    return card


def _card(topic, theme, lead, diagram, *facts):
    head, _, rest = lead.partition("。")
    points = []
    for label, text in (("听口", rest), *facts):
        text = text.rstrip("。").replace("。", "，")
        if text and text != head and all(p["text"] != text for p in points):
            points.append(dict(label=label, text=text, tone="warn" if label in ("代价", "风险") else ""))
        if len(points) == 2:
            break
    follow = "；".join(p["text"] for p in points)
    tip = dict(lead=head + "。", follow=follow + "。" if follow else "")
    return dict(topic=topic, theme=theme, tip=tip, points=points, diagram=diagram)


def _listening(view, c, exp, ar, ur, risk):
    tip = ready_or_wait(c, exp, ar, ur)
    lines = listening_tip(view, c, exp, ar, ur)
    dora = exp["public"]["dora"]
    ai_loses_dora = bool(dora["summary"]) and dora["ai_lost"] is not None and dora["ai_lost"] > dora["user_lost"]
    ai_keeps_dora = bool(dora["summary"]) and dora["ai_lost"] is not None and dora["ai_lost"] < dora["user_lost"]
    if lines:
        lead, follow = lines
        if c["user_furiten"] and not c["ai_furiten"] and min(c["ai_ukeire"], c["user_ukeire"]):
            lead, follow = follow.removeprefix("改"), lead
    elif tip:
        lead, follow = tip["lead"], tip["follow"]
        # When AI stays 1-shanten to keep dora while user reaches tenpai with yaku, put AI's reason first.
        if c["ai_shanten"] > 0 and c["user_shanten"] == 0 and ai_keeps_dora and "无役" not in lead and "宝牌" in follow:
            lead, follow = follow, lead
    elif exp["reason"] in ("furiten", "exhausted", "yaku"):
        lead, follow = exp["summary"], ""
    else:
        a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
        lead = f"切{a}有 {c['ai_ukeire']} 枚待牌未见，切{b}有 {c['user_ukeire']} 枚。"
        follow = dora["summary"]
    if "现物" in follow:
        label = "防守"
    elif "宝牌" in follow:
        label = "代价" if ai_loses_dora else "打点"
    elif "点" in follow:
        label = "打点"
    elif "进张" in follow:
        label = "牌效"
    else:
        label = "听口"
    return _card("立直抉择" if ar != ur else "听口取舍", "听口立直", lead,
                 hand_diagram(view, c, exp, ar, ur), (label, follow), risk)


def _compose(view, c, ar, ur, evidence):
    exp = c["explanation"]
    native = _native_card(view, c, ar, ur, evidence)
    if native:
        return native
    placing = placing_tip(view, c, exp, ar, ur)
    if placing:
        return _card("南四顺位", "顺位决策", placing["lead"], None, ("点况", placing["follow"]))

    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    sa, sb = c["ai_shanten"], c["user_shanten"]
    delta = c["ai_ukeire"] - c["user_ukeire"]
    da, db = distance(sa), distance(sb)
    p = pressure_read(view, c, evidence)
    defend = bool(p["cover"]) or p["safer"]
    if p["estimate"] and evidence[0]["p_deal_in_now"] < evidence[1]["p_deal_in_now"]:
        defend = True
    risk = ("风险", p["estimate"] if a != b else "")
    if ar != ur or (min(sa, sb) == 0 and not (sa > sb and defend)):
        return _listening(view, c, exp, ar, ur, risk)

    speed = ""
    if sa > sb:
        speed = f"切{a}退到{da}，切{b}可{'直接听牌' if not sb else '留' + db}"
    elif sa < sb:
        speed = f"切{a}维持{da}，切{b}退到{db}"
    elif delta:
        speed = f"同为{da}，切{a if delta > 0 else b}多 {abs(delta)} 枚进张"
    efficiency = ("代价" if sa > sb or (sa == sb and delta < 0) else "牌效", speed)
    dora = exp["public"]["dora"]
    bonus = dora["summary"]
    ai_keeps_dora = bool(bonus) and dora["ai_lost"] is not None and dora["ai_lost"] < dora["user_lost"]
    ai_loses_dora = bool(bonus) and dora["ai_lost"] is not None and dora["ai_lost"] > dora["user_lost"]
    dora_fact = ("代价" if ai_loses_dora else "打点", bonus)
    if defend and sa >= sb and a != b:
        if p["cover"]:
            lead = f"现物{a}能防{p['cover']}"
            if sa == sb:
                lead += f"，且保住{da}"
            if p["exposed"]:
                lead += f"，仍须防{p['exposed']}"
            elif sa > sb:
                lead += f"，{b}尚未确认安全"
        else:
            facing = f"面对{p['target']}，" if p["target"] else ""
            lead = facing + (f"切{a}在保{da}的同时更稳" if sa == sb else f"切{a}优先避铳")
        pairs = "两手都保留七对子路线" if exp["plan"]["pairs"] else ""
        return _card("押退判断", "防守避铳" if sa > sb else "迂回兜牌", lead, None,
                     efficiency, risk, dora_fact, ("牌形", pairs))

    route = None if bonus else yaku_route(view, c)
    ai_keeps_route = bool(route) and route["keep"] == c["ai_pai"]
    kind, direction, structure = hand_direction(view, c)
    other = hand_direction(view, dict(ai_pai=c["user_pai"], user_pai=c["ai_pai"]))[1] if kind else ""
    value = ""
    if ai_keeps_dora:
        value = bonus
    elif ai_keeps_route:
        value = route["tip"]["lead"]
    elif kind and direction != other:
        value = f"切{a}后，{direction}"

    warning = ""
    if p["alternative"]:
        warning = f"{b}是{p['alternative']}的现物，切{a}尚未确认安全"
    if warning or (p["riskier"] and p["target"]):
        attack = speed if sa < sb or (sa == sb and delta > 0) else value
        if attack:
            return _card("押退判断", "攻守对攻", attack, None, ("风险", warning), risk,
                         dora_fact if ai_loses_dora else ("打点", value), efficiency)

    if route:
        exp["plan"]["yaku_route"] = {k: v for k, v in route.items() if k not in ("diagram", "tip")}
    if ai_keeps_route:
        return _card("做役路线", "打点做役", route["tip"]["lead"], route["diagram"],
                     efficiency, ("风险", warning), risk, ("牌形", route["tip"]["follow"]))

    diagram = hand_diagram(view, c, exp, ar, ur) if structure or bonus else None
    topic = "手牌路线" if structure or bonus else "牌效何切"
    shape = shape_detail(view, c, exp, diagram)
    if ai_keeps_dora or value:
        lead = shape if ai_keeps_dora and "宝牌" in shape else (bonus if ai_keeps_dora else value)
        return _card(topic, "打点做役", lead, diagram, efficiency, ("风险", warning), risk, ("牌形", shape))

    tc = c["tenpai_compare"]
    waits = ""
    waits_favor_ai = False
    if tc and min(c["ai_ukeire"], c["user_ukeire"]) and tc["ai_avg_waits"] != tc["user_avg_waits"]:
        waits = f"进听后切{a}平均等{tc['ai_avg_waits']:g}枚，切{b}等{tc['user_avg_waits']:g}枚"
        waits_favor_ai = tc["ai_avg_waits"] > tc["user_avg_waits"]
    model = attribution(c, p["gains"])
    speed_favor_ai = speed if (sa < sb or (sa == sb and delta > 0)) else ""
    lead = (speed_favor_ai if sa < sb else "") or shape or speed_favor_ai or (waits if waits_favor_ai else "") or model
    theme = "牌效推进" if lead else ""
    axes_note = ("", "")
    if not lead:
        gains = p["gains"]
        top_axes = [
            label for key, label in sorted(
                (("speed", "速"), ("shape", "形"), ("win", "和"), ("value", "番"), ("safety", "守"), ("control", "控")),
                key=lambda item: -gains.get(item[0], 0),
            )
            if gains.get(key, 0) > 1
        ][:2] if gains else []
        if top_axes:
            theme = "六维综合"
            lead = f"同为{da}且进张相近，{MODEL_DISPLAY_NAME} 综合更偏向切{a}"
            axes_note = ("六维", f"切{a}在{'、'.join(top_axes)}上领先切{b}")
        else:
            lead = speed or "两手进张枚数相同，单看牌效难以解释首选"
    route_cost = ("代价", route["tip"]["lead"]) if route and not ai_keeps_route else ("", "")
    return _card(topic, theme, lead, diagram, axes_note, dora_fact if ai_loses_dora else ("", ""),
                 route_cost, efficiency, ("风险", warning), risk, ("牌形", shape),
                 ("代价" if waits and not waits_favor_ai else "听口", waits), ("牌形", model),
                 ("打点" if kind else "牌形", direction))


def compose(view, c, ar, ur, evidence):
    card = _compose(view, c, ar, ur, evidence)
    if card.get("native_comparison"):
        return card
    # Keep the structural explanation and its cost. Never repeat a risk line
    # already supplied by pressure_read or crowd out a concrete teaching point.
    points = card["points"]
    if len(points) < 2:
        original_count = len(points)
        facts = outcome_points(evidence)
        for fact in reversed(facts):
            if len(points) < 2 and all(p["label"] != fact["label"] for p in points):
                points.append(fact)
        if len(points) > original_count:
            card["tip"]["follow"] = "；".join(p["text"] for p in points) + "。"
    return card
