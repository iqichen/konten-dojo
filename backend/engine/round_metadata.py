"""Presentation metadata from MJAI events and per-seat engine results."""


def limit_name(event, result=None, dealer=False):
    # Settlement deltas include deposits, honba and possibly liability payments.
    han = getattr(result, "han", None) or event.get("han") or event.get("fan") or 0
    fu = getattr(result, "fu", None) or event.get("fu") or 0
    if getattr(result, "yakuman", False) or event.get("yakuman") or han >= 13:
        return "役满"
    if han >= 11:
        return "三倍满"
    if han >= 8:
        return "倍满"
    if han >= 6:
        return "跳满"
    if han >= 5 or (han and fu * 2 ** (han + 2) >= 2000):
        return "满贯"
    if not han or not fu:
        points = event.get("hora_points") or event.get("points") or 0
        base = points / (6 if dealer else 4)
        for threshold, label in ((8000, "役满"), (6000, "三倍满"), (4000, "倍满"),
                                 (3000, "跳满"), (2000, "满贯")):
            if base >= threshold:
                return label
    return ""


def winner_metadata(event, events, result=None, dealer=False):
    # Multiple ron events share one triggering action.
    source = next((e for e in reversed(events) if e["type"] not in ("hora", "dora")), {})
    target = event["target"]
    robbed = source.get("type") == "kakan" and source.get("actor") == target
    return {
        "is_chankan": event["actor"] != target and bool(event.get("is_chankan", robbed)),
        "limit_name": limit_name(event, result, dealer),
    }


def draw_label(event):
    return {
        "kyushu_kyuhai": "九种九牌", "kyushukyuhai": "九种九牌", "yao9": "九种九牌",
        "sufuurenta": "四风连打", "suufon_renda": "四风连打", "sufon_renda": "四风连打", "kaze4": "四风连打",
        "suucha_riichi": "四家立直", "reach4": "四家立直",
        "suukansanra": "四杠散了", "suukan_sanra": "四杠散了", "kan4": "四杠散了",
        "sanchahou": "三家和了", "ron3": "三家和了", "nagashi_mangan": "流局满贯",
    }.get(event.get("reason"), "流局")
