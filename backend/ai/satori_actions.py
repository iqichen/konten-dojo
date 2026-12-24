"""Physical MJAI actions. A dojo slot is a display category, never an identity."""
from collections import Counter
from copy import deepcopy

import riichienv
from riichienv import ActionType as AT

ACTION_SPACE = 684
TILE_NAMES_37 = (
    [f"{i}m" for i in range(1, 10)]
    + [f"{i}p" for i in range(1, 10)]
    + [f"{i}s" for i in range(1, 10)]
    + ["E", "S", "W", "N", "P", "F", "C"]
    + ["5mr", "5pr", "5sr"]
)

TILE_CN = {
    "1m": "一万", "2m": "二万", "3m": "三万", "4m": "四万", "5m": "五万",
    "6m": "六万", "7m": "七万", "8m": "八万", "9m": "九万", "5mr": "赤五万",
    "1p": "一筒", "2p": "二筒", "3p": "三筒", "4p": "四筒", "5p": "五筒",
    "6p": "六筒", "7p": "七筒", "8p": "八筒", "9p": "九筒", "5pr": "赤五筒",
    "1s": "一索", "2s": "二索", "3s": "三索", "4s": "四索", "5s": "五索",
    "6s": "六索", "7s": "七索", "8s": "八索", "9s": "九索", "5sr": "赤五索",
    "E": "东", "S": "南", "W": "西", "N": "北", "P": "白", "F": "发", "C": "中",
}

def tile136_to_mjai(tid: int) -> str:
    if tid == 16:
        return "5mr"
    if tid == 52:
        return "5pr"
    if tid == 88:
        return "5sr"
    return TILE_NAMES_37[tid // 4]


def mjai_to_deaka(s: str) -> str:
    return s[:-1] if s.endswith("r") else s


def tile_next(s: str) -> str:
    d = mjai_to_deaka(s)
    return f"{int(d[0]) + 1}{d[1]}"


def tile_prev(s: str) -> str:
    d = mjai_to_deaka(s)
    return f"{int(d[0]) - 1}{d[1]}"


def akaize_if_5(s: str) -> str:
    return (s + "r") if s in ("5m", "5p", "5s") else s


def mjai_to_label(mj: dict, fallback_idx: int = 45) -> str:
    """Format a concrete MJAI action dict into a clear Chinese label with exact tile name(s)."""
    t = mj.get("type")
    if t == "dahai":
        p = mj.get("pai", "")
        return f"切 {TILE_CN.get(p, p)} ({p})"
    if t in ("reach", "reach_dahai"):
        p = mj.get("pai")
        return f"立直·切 {TILE_CN.get(p, p)} ({p})" if p else "立直"
    if t == "chi":
        p = mj.get("pai", "")
        cons = mj.get("consumed", [])
        c_str = "".join(cons)
        return f"吃 {TILE_CN.get(p, p)} ({c_str})" if c_str else f"吃 {TILE_CN.get(p, p)}"
    if t == "pon":
        p = mj.get("pai", "")
        return f"碰 {TILE_CN.get(p, p)} ({p})" if p else "碰"
    if t == "daiminkan":
        p = mj.get("pai", "")
        return f"大明杠 {TILE_CN.get(p, p)} ({p})" if p else "大明杠"
    if t == "ankan":
        cons = mj.get("consumed", [])
        p = cons[0] if cons else ""
        return f"暗杠 {TILE_CN.get(p, p)} ({p})" if p else "暗杠"
    if t == "kakan":
        p = mj.get("pai", "")
        return f"加杠 {TILE_CN.get(p, p)} ({p})" if p else "加杠"
    if t == "hora":
        return "自摸" if mj.get("actor") == mj.get("target") else "荣和"
    if t == "ryukyoku":
        return "九种九牌"
    if t == "none":
        return "跳过"
    if 0 <= fallback_idx <= 36:
        p = TILE_NAMES_37[fallback_idx]
        return f"切 {TILE_CN.get(p, p)} ({p})"
    return "跳过"


def action_idx_to_label(idx: int, state) -> str:
    if 0 <= idx <= 36:
        return f"切 {TILE_CN.get(TILE_NAMES_37[idx], TILE_NAMES_37[idx])} ({TILE_NAMES_37[idx]})"
    if 100 <= idx <= 136:
        return mjai_to_label(dict(type="reach", pai=TILE_NAMES_37[idx - 100]))
    if idx == 37:
        return "立直"
    if idx in (38, 39, 40, 41, 42):
        try:
            if state is not None:
                mj = action_idx_to_mjai(idx, state, 0, None, None)
                if mj.get("type") != "none":
                    return mjai_to_label(mj, idx)
        except Exception:
            pass
    if idx == 38:
        return "吃 (低位)"
    if idx == 39:
        return "吃 (中位)"
    if idx == 40:
        return "吃 (高位)"
    if idx == 41:
        return "碰"
    if idx == 42:
        return "杠"
    if idx == 43:
        return "和牌"
    if idx == 44:
        return "九种九牌"
    return "跳过"



_TID136_TO_IDX37 = tuple(
    34 if tid == 16 else (35 if tid == 52 else (36 if tid == 88 else tid // 4))
    for tid in range(136)
)
_IDX37_TO_T34 = tuple(4 if i == 34 else (13 if i == 35 else (22 if i == 36 else i)) for i in range(37))
_AT_DISCARD = riichienv.ActionType.DISCARD
_AT_RIICHI = riichienv.ActionType.RIICHI
_AT_CHI = riichienv.ActionType.CHI
_AT_PON = riichienv.ActionType.PON
_AT_KANS = (riichienv.ActionType.ANKAN, riichienv.ActionType.KAKAN, riichienv.ActionType.DAIMINKAN)
_AT_WINS = (riichienv.ActionType.TSUMO, riichienv.ActionType.RON)
_AT_KYUSHU = riichienv.ActionType.KYUSHU_KYUHAI
_AT_PASS = riichienv.ActionType.PASS


def riichienv_action_to_satori_idx(act) -> int:
    """O(1) integer conversion from riichienv.Action to a legacy display slot."""
    at = act.action_type
    if at == _AT_DISCARD:
        return _TID136_TO_IDX37[act.tile]
    if at == _AT_RIICHI:
        return 37
    if at == _AT_CHI:
        t34 = act.tile // 4
        c0, c1 = act.consume_tiles[0] // 4, act.consume_tiles[1] // 4
        if t34 < c0 and t34 < c1:
            return 38
        if t34 > c0 and t34 > c1:
            return 40
        return 39
    if at == _AT_PON:
        return 41
    if at in _AT_KANS:
        return 42
    if at in _AT_WINS:
        return 43
    if at == _AT_KYUSHU:
        return 44
    if at == _AT_PASS:
        return 45
    raise ValueError(at)


def _one(items, description):
    items = list(items)
    if len(items) != 1:
        raise ValueError(f"Expected one {description}, got {len(items)}")
    return items[0]


def _move(action):
    return action.get("native_mjai", action.get("mjai", action))


def _kind(move):
    if move["type"] == "reach" and move.get("pai"):
        return "reach_dahai"
    return move["type"]


def _slot(move):
    kind = _kind(move)
    if kind in ("dahai", "reach_dahai"):
        return TILE_NAMES_37.index(move["pai"]) + (100 if kind == "reach_dahai" else 0)
    if kind == "chi":
        return 38 + sum(t[0] < move["pai"][0] for t in move["consumed"])
    return {"pon": 41, "ankan": 42, "kakan": 42, "daiminkan": 42,
            "hora": 43, "ryukyoku": 44, "none": 45}[kind]


def _check_id(native, move, slot):
    if type(native) is not int or not 0 <= native < 682:
        raise ValueError(f"Invalid playable action id {native}")
    row, family = divmod(native, 20)
    if row == 34:
        expected = (45, 44)[family]
    elif family < 8:
        tile = 34 + (4, 13, 22).index(row) if family & 1 else row
        expected = tile + (100 if family >= 4 else 0)
        if bool(move.get("tsumogiri")) != bool(family & 2):
            raise ValueError("Discard origin disagrees with native id")
    else:
        expected = (42, 43, 43, 41, 41, 42, 38, 39, 40, 38, 39, 40)[family - 8]
    if slot != expected:
        raise ValueError(f"Native id {native} disagrees with slot {slot}")


def cut_key(row):
    move = row.get("mjai") or row
    kind = row.get("mjai_type") or move.get("type")
    if kind in ("dahai", "reach", "reach_dahai"):
        return ("dahai" if kind == "dahai" else "reach", move.get("pai"))


def menu_label(row, rows, fallback=None):
    key = cut_key(row)
    label = row.get("label", "") if fallback is None else fallback
    if not key:
        return label

    def origin(r):
        move = r.get("native_mjai") or r.get("mjai") or r
        if "tsumogiri" in move:
            return move["tsumogiri"]
        if isinstance(r.get("action_id"), int):
            return bool(r["action_id"] & 2)
        return None

    drawn = origin(row)
    if isinstance(drawn, bool) and any(cut_key(r) == key and origin(r) is not None and origin(r) != drawn for r in rows):
        prefix = "立直·切" if key[0] == "reach" else "切"
        return prefix + TILE_CN.get(key[1], key[1]) + ("（摸切）" if drawn else "（手切）")
    return label


def copy_payload(value):
    """Detach native JSON containers without deepcopy's per-scalar bookkeeping."""
    if type(value) is dict:
        return {k: copy_payload(v) for k, v in value.items()}
    if type(value) is list:
        return [copy_payload(v) for v in value]
    if value is None or type(value) in (str, int, float, bool):
        return value
    return deepcopy(value)


def decode_actions(analysis):
    """Keep native identity and raw probability even when several rows share a slot."""
    return _decode_actions(analysis, deepcopy)


def decode_screen_actions(menu):
    """Borrow nested actor data only for this tick. Detach before retaining a snapshot."""
    return _decode_actions({"actions": menu}, None)


def _decode_actions(analysis, clone):
    seen = set()
    rows = []
    table = analysis.get("defense")
    for source in analysis["actions"]:
        if clone is None:
            row = dict(source)
        elif table is not None and "defense" in source:
            # Native rows alias the table. The slot-specific copy below replaces
            # this field, so never traverse the same defense tree twice.
            row = clone(dict(source, defense=None))
        else:
            row = clone(source)
        move = _move(row)
        slot = _slot(move)
        native = row["action_id"]
        _check_id(native, move, slot)
        if native in seen or row.get("slot", slot) != slot:
            raise ValueError("Duplicate action or inconsistent dojo slot")
        seen.add(native)
        kind = "reach" if _kind(move) == "reach_dahai" else move["type"]
        display = dict(move, type=kind)
        row.update(slot=slot, idx=slot, action_idx=slot, native_mjai=move, mjai=display,
                   mjai_type=kind, pai=move.get("pai"), consumed=move.get("consumed", []),
                   label=mjai_to_label(display, slot))
        if kind in ("dahai", "reach"):
            if table is not None:
                row["defense"] = clone(table[slot % 100])
            defense = row.get("defense")
            if defense is not None and defense.get("tile", slot % 100) != slot % 100:
                raise ValueError("Defense table tile mismatch")
            if defense is None and analysis.get("metadata", {}).get("outcome"):
                raise ValueError("Missing discard defense")
        else:
            row["defense"] = None
        rows.append(row)
    # Validated native discard IDs differ only by bit 1 for a drawn copy.
    for row in rows:
        if row["mjai_type"] in ("dahai", "reach") and (row["action_id"] ^ 2) in seen:
            row["label"] = menu_label(row, rows)
    return rows


def _matches(event, move):
    if _kind(event) != _kind(move):
        return False
    if _kind(move) in ("dahai", "reach_dahai", "pon", "chi", "daiminkan", "kakan"):
        if event.get("pai") != move.get("pai"):
            return False
    if _kind(move) == "ankan" and event.get("pai") and move.get("consumed"):
        if mjai_to_deaka(event["pai"]) != mjai_to_deaka(move["consumed"][0]):
            return False
    for key in ("actor", "target", "pai", "tsumogiri"):
        if key in event and key in move and event[key] != move[key]:
            return False
    if _kind(move) in ("chi", "pon", "daiminkan", "ankan") and "consumed" in move:
        if "consumed" not in event:
            return False
    if "consumed" in event and "consumed" in move:
        return Counter(event["consumed"]) == Counter(move["consumed"])
    return True


def resolve_actual(event, actions, next_event=None):
    """Resolve one recorded action against the decision-time menu, returning its row."""
    if event["type"] == "reach" and not event.get("pai"):
        if not next_event or next_event["type"] != "dahai" or (
                "actor" in event and next_event.get("actor", event["actor"]) != event["actor"]):
            raise ValueError("Declaration requires the same player's discard")
        event = {**event, **next_event, "type": "reach_dahai"}
    return _one((a for a in actions if _matches(event, _move(a)) and
                 ("action_id" not in event or a["action_id"] == event["action_id"])),
                "matching native action")


def _legal_identity(a, drawn):
    if a.action_type == AT.DISCARD:
        return AT.DISCARD, tile136_to_mjai(a.tile), a.tile == drawn
    tile = tile136_to_mjai(a.tile) if a.tile is not None else None
    used = sorted(tile136_to_mjai(t) for t in a.consume_tiles)
    return a.action_type, getattr(a, "target", None), tile, used


def _physical_one(matches, drawn, description):
    """Collapse only interchangeable physical copies of one semantic move."""
    if len(matches) > 1 and matches[0].action_type in (AT.DISCARD, AT.CHI, AT.PON, *_AT_KANS):
        key = _legal_identity(matches[0], drawn)
        if all(_legal_identity(a, drawn) == key for a in matches[1:]):
            if matches[0].action_type == AT.DISCARD:
                return min(matches, key=lambda a: a.tile)
            return min(matches, key=lambda a: (a.tile if a.tile is not None else -1,
                                               sorted(a.consume_tiles), tuple(a.consume_tiles)))
    return _one(matches, description)


def resolve_legal(action, obs, *, legal=None):
    """For joint reach resolve the declaration first, then the exact discard on the next obs."""
    move = _move(action)
    kind = _kind(move)
    if legal is None:
        legal = list(obs.legal_actions())
    drawn = getattr(obs, "drawn_tile", None)
    actor = getattr(obs, "player_id", move.get("actor"))
    if actor is not None and move.get("actor", actor) != actor:
        raise ValueError("Wrong acting seat")
    if kind == "reach_dahai":
        kind = "reach" if any(a.action_type == AT.RIICHI for a in legal) else "dahai"
    if kind == "hora":
        target = move.get("target")
        types = _AT_WINS if target is None else (AT.TSUMO if actor == target else AT.RON,)
    else:
        types = ({"reach": AT.RIICHI, "dahai": AT.DISCARD, "pon": AT.PON,
                  "chi": AT.CHI, "ankan": AT.ANKAN, "kakan": AT.KAKAN,
                  "daiminkan": AT.DAIMINKAN, "none": AT.PASS, "ryukyoku": AT.KYUSHU_KYUHAI}[kind],)

    def matches(a):
        if a.action_type not in types:
            return False
        target = getattr(a, "target", None)
        if target is not None and move.get("target", target) != target:
            return False
        if kind == "dahai":
            return (tile136_to_mjai(a.tile) == move["pai"] and
                    (drawn is None or "tsumogiri" not in move or (a.tile == drawn) == move["tsumogiri"]))
        if kind in ("chi", "pon", "daiminkan", "ankan", "kakan"):
            consumed = [tile136_to_mjai(t) for t in a.consume_tiles]
            if kind == "ankan":
                if len(consumed) == 3 and a.tile is not None:
                    consumed.append(tile136_to_mjai(a.tile))
                if move.get("pai") and (not consumed or
                        mjai_to_deaka(consumed[0]) != mjai_to_deaka(move["pai"])):
                    return False
            elif a.tile is None or tile136_to_mjai(a.tile) != move["pai"]:
                return False
            # RiichiEnv may supply only the added tile for a kakan.
            if kind == "kakan" and not consumed:
                return True
            if kind == "kakan" and len(consumed) == 4 and move["pai"] in consumed:
                consumed.remove(move["pai"])
            if "consumed" in move and Counter(consumed) != Counter(move["consumed"]):
                return False
        return True

    return _physical_one([a for a in legal if matches(a)], drawn, f"legal {kind}")


def action_idx_to_mjai(action_idx, state, actor, kan_tile_idx=None, mask_row=None):
    if action_idx == 37:
        return dict(type="reach", actor=actor)
    rows = (state.last_decision or {}).get("actions", []) if state is not None else []
    matches = [a for a in rows if a["slot"] == action_idx]
    if kan_tile_idx is not None and action_idx == 42:
        matches = [a for a in matches if _kan_matches(_move(a), kan_tile_idx)]
    return dict(_move(_one(matches, "action for slot")))


def _kan_matches(move, idx):
    tile = move.get("pai") or move["consumed"][0]
    return mjai_to_deaka(tile) == mjai_to_deaka(TILE_NAMES_37[idx])


def match_mjai_to_legal(obs, mjai_dict):
    return resolve_legal(mjai_dict, obs)


def match_idx_to_legal(legal, chosen_idx, kan_tile_idx=None, obs=None, state=None, actor=0):
    if isinstance(chosen_idx, dict):
        return resolve_legal(chosen_idx, obs)
    if obs is not None and state is not None and state.last_decision:
        return resolve_legal(action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx), obs)
    matches = [a for a in legal if riichienv_action_to_satori_idx(a) == chosen_idx]
    if chosen_idx == 42 and kan_tile_idx is not None:
        matches = [a for a in matches if (a.tile if a.tile is not None else
                   a.consume_tiles[0]) // 4 == _IDX37_TO_T34[kan_tile_idx]]
    if obs is not None:
        return _physical_one(matches, obs.drawn_tile, "legal action for slot")
    return _one(matches, "legal action for slot")


def selected_row(obs, chosen, rows, *, declared=False):
    """Identify a physical environment choice in the frozen native menu."""
    slot = riichienv_action_to_satori_idx(chosen) + (100 if declared else 0)
    if chosen.action_type == AT.DISCARD:
        return resolve_actual(dict(type="reach_dahai" if declared else "dahai",
                                   pai=tile136_to_mjai(chosen.tile),
                                   tsumogiri=chosen.tile == obs.drawn_tile), rows)
    matches = []
    for row in rows:
        if row["slot"] != slot:
            continue
        try:
            act = resolve_legal(row, obs)
        except ValueError:
            continue
        if _legal_identity(act, obs.drawn_tile) == _legal_identity(chosen, obs.drawn_tile):
            matches.append(row)
    return _one(matches, "selected native action")


def play_action(obs, row, pending, seat, *, legal=None):
    """Consume a queued declaration tile before consulting any new policy."""
    if seat in pending:
        move = dict(pending.pop(seat), type="dahai")
        return resolve_legal(move, obs, legal=legal)
    if row is None:
        return _one(obs.legal_actions() if legal is None else legal, "forced action")
    action = resolve_legal(row, obs, legal=legal)
    if action.action_type == AT.RIICHI:
        pending[seat] = dict(_move(row))
    return action
