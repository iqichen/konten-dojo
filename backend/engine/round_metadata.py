"""Presentation metadata from MJAI events and per-seat engine results."""

from collections import Counter

import riichienv as ri

from backend.analysis.intent_analyzer import YAKU_CN
from backend.engine.board_utils import dora_from_marker


_DORA = {31: "宝牌", 32: "赤宝牌", 33: "里宝牌", 34: "拔北宝牌"}
_NAMES = {**YAKU_CN, **_DORA, 41: "清老头", 47: "纯正九莲宝灯", 49: "国士无双十三面"}
_CLOSED = {**dict.fromkeys(range(15, 26), 2), 26: 3, 27: 3, 28: 3, 29: 6}
_REDUCED = {15, 16, 17, 26, 27, 29}


def _get(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def limit_name(event, result=None, dealer=False):
    # Settlement deltas include deposits, honba and possibly liability payments.
    han = _get(result, "han", None) or event.get("han") or event.get("fan") or 0
    fu = _get(result, "fu", None) or event.get("fu") or 0
    if _get(result, "yakuman", False) or event.get("yakuman") or han >= 13:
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


def _chankan(event, events):
    if "is_chankan" in event:
        return event["actor"] != event["target"] and bool(event["is_chankan"])
    # Multiple ron events share one triggering action.
    source = next((e for e in reversed(events) if e["type"] not in ("hora", "dora")), {})
    target = event["target"]
    robbed = source.get("type") == "kakan" and source.get("actor") == target
    return event["actor"] != target and robbed


def winner_metadata(event, events, result=None, dealer=False):
    return {
        "is_chankan": _chankan(event, events),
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


def _seat(item):
    return _get(item, "actor", _get(item, "player_id", _get(item, "seat")))


def _seat_result(data, actor, index, count):
    """Prefer explicit seat IDs, then four-seat arrays or ordered winners."""
    if isinstance(data, dict) and not {"han", "yaku", "result", "win_result"} & data.keys():
        data = data.get(actor, data.get(str(actor)))
        index, count = 0, 1  # Already addressed by seat.
    if isinstance(data, (list, tuple)):
        tagged = {}
        for item in data:
            if isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], int):
                tagged[item[0]] = item[1]
            elif _seat(item) is not None:
                tagged[_seat(item)] = item
        if tagged:
            data = tagged.get(actor)
        elif len(data) == 4:
            data = data[actor]
        elif len(data) == count:
            data = data[index]
        else:
            return None
    elif count > 1 and _seat(data) is None:
        return None
    if _seat(data) not in (None, actor):
        return None
    result = _get(data, "result", _get(data, "win_result", data))
    return result if _get(result, "is_win", True) and _get(result, "han") is not None else None


def _recalculate(events, snap, actor, hand, tile, ura, tsumo, robbed):
    """Score a completed MJAI hand when the environment has already reset."""
    from backend.analysis.dama_evidence import _COPIES

    used = Counter()

    def allocate(pai):
        used[pai] += 1
        return _COPIES[pai][used[pai] - 1]

    calls = {"chi", "pon", "daiminkan", "kakan", "ankan"}
    previous = last_action = None
    first = ippatsu = double = False
    uninterrupted = True
    for e in events:
        if e["type"] not in calls and e["type"] not in ("reach", "reach_accepted", "dahai", "tsumo"):
            continue
        kind, own = e["type"], e["actor"] == actor
        previous, last_action = last_action, kind
        if kind in calls or (own and kind == "dahai"):
            uninterrupted = ippatsu = False
        elif own and kind == "reach":
            double = uninterrupted
        elif own and kind == "reach_accepted":
            ippatsu = True
        if own and kind == "tsumo":
            first = uninterrupted
    rinshan = tsumo and previous in {"ankan", "kakan", "daiminkan"}
    reached = snap["riichi_accepted"][actor]
    last = snap["live_left"] == 0 and not (rinshan or robbed)
    cond = ri.Conditions(tsumo=tsumo, riichi=reached, double_riichi=double, ippatsu=ippatsu,
                         chankan=robbed, rinshan=rinshan, tsumo_first_turn=tsumo and first,
                         haitei=last and tsumo, houtei=last and not tsumo,
                         player_wind=(actor - snap["oya"]) % 4, round_wind="ESWN".index(snap["bakaze"]))
    melds = [ri.Meld(getattr(ri.MeldType, m["type"].capitalize()), sorted(map(allocate, m["tiles"])),
                     m["type"] != "ankan") for m in snap["melds"][actor]]
    evaluator = ri.HandEvaluator(list(map(allocate, hand)), melds)
    res = evaluator.calc(allocate(tile), dora_indicators=list(map(allocate, snap["dora_markers"])),
                         ura_indicators=list(map(allocate, ura)), conditions=cond)
    return res if res.is_win else None


def _yaku_items(ids, han, melds, tiles, dora, ura, yakuman):
    counts = Counter(ids)
    if yakuman:
        return [dict(name=_NAMES[i], han=0, is_yakuman=True, is_dora=False,
                     yakuman_mult=2 if i >= 47 else 1) for i in counts if i >= 35]
    opened = any(m["type"] != "ankan" for m in melds)
    values = {i: _CLOSED.get(i, 1) - int(opened and i in _REDUCED)
              for i in counts if i not in _DORA}
    remaining = han - sum(values.values())
    bonus = {i: counts[i] for i in _DORA if counts[i]}
    if remaining > 0 and sum(bonus.values()) != remaining:
        # Some engine builds emit each bonus ID only once. Indicators stack.
        kinds = Counter(t.rstrip("r") for t in tiles if t)
        actual = {31: sum(kinds[t] for t in dora), 32: sum(t.endswith("r") for t in tiles if t),
                  33: sum(kinds[t] for t in ura), 34: counts[34]}
        if sum(actual.values()) == remaining:
            bonus = {i: n for i, n in actual.items() if n}
    if not han:
        return []
    if remaining < 0:
        values, remaining = {}, han
    if sum(bonus.values()) == remaining and values:
        values.update(bonus)
    elif remaining:
        # Never invent a specific bonus when a partial log cannot explain the total.
        values[0] = remaining
    return [dict(name=_NAMES.get(i, "未明细"), han=n, is_dora=i in _DORA, is_yakuman=False)
            for i, n in values.items()]


def _ids(raw):
    if not isinstance(raw, (list, tuple)):
        return []
    ids = [_get(item, "id", item) for item in raw]
    return [i for i in ids if isinstance(i, int) and i in _NAMES]


def settlement_details(env, event, events, snap, hand, tile, index, count):
    actor = event["actor"]
    dealer = actor == snap["oya"]
    tsumo = actor == event["target"]
    melds = snap["melds"][actor]
    ura = event.get("ura_markers") or []
    ura_tiles = [dora_from_marker(m) for m in ura]
    robbed = _chankan(event, events)
    result = None
    for key in ("agari_results", "last_agari_results"):
        result = _seat_result(getattr(env, key, None), actor, index, count)
        if result is not None:
            break
    ids = _ids(_get(result, "yaku")) or _ids(event.get("yaku") or event.get("yakus"))
    if not ids and tile and hand and snap.get("riichi_accepted"):
        try:
            scored = _recalculate(events, snap, actor, hand, tile, ura, tsumo, robbed)
            if scored and (not result or _get(result, "han") == scored.han):
                ids = _ids(scored.yaku)
                result = result or scored
        except (KeyError, IndexError, ValueError, TypeError, AttributeError):
            pass  # Partial legacy logs still have valid deltas.
    han = _get(result, "han") or event.get("han") or event.get("fan") or 0
    fu = _get(result, "fu") or event.get("fu") or 0
    yakuman = bool(_get(result, "yakuman") or event.get("yakuman") or any(i >= 35 for i in ids))
    items = _yaku_items(ids, han, melds, [*hand, tile, *(t for m in melds for t in m["tiles"])],
                        snap["dora_tiles"], ura_tiles, yakuman)
    limit = limit_name(dict(event, han=han, fu=fu, yakuman=yakuman), dealer=dealer)
    return dict(is_chankan=robbed, limit_name=limit, han=han, fu=fu, yakuman=yakuman, yaku=items,
                base_points=_get(result, "ron_agari") or event.get("ron_agari") or event.get("hora_points"),
                tsumo_oya=_get(result, "tsumo_agari_oya") or event.get("tsumo_agari_oya"),
                tsumo_ko=_get(result, "tsumo_agari_ko") or event.get("tsumo_agari_ko"),
                is_dealer=dealer, ura_markers=ura, ura_tiles=ura_tiles)
