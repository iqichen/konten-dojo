"""Discard evidence from the player's own hand, face-up indicators and rivers."""

from backend.engine.board_utils import dora_from_marker
from backend.ai.satori_engine import TILE_CN, mjai_to_deaka


_SEATS = ("自家", "下家", "对家", "上家")  # rotate_kyoku_state order
_OPEN_MELD_TYPES = frozenset(("chi", "pon", "daiminkan", "kakan"))


def _seats(indices: list[int]) -> str:
    return "、".join(_SEATS[i] for i in indices)


def open_meld_count(calls) -> int:
    """Count visible open melds (chi/pon/daiminkan/kakan), excluding closed ankans."""
    if not isinstance(calls, list):
        return 0
    return sum(1 for m in calls if isinstance(m, dict) and m.get("type") in _OPEN_MELD_TYPES)


def opponent_threats(board: dict) -> tuple[list[int], list[int]]:
    """Return (riichi_seats, open_meld_seats) among relative opponent seats 1..3."""
    declared = board.get("riichi_declared")
    riichi = ([i for i in range(1, 4) if declared[i] is True]
              if isinstance(declared, list) and len(declared) == 4 else [])
    melds = board.get("melds")
    open_seats = ([i for i in range(1, 4) if i not in riichi and open_meld_count(melds[i]) >= 2]
                  if isinstance(melds, list) and len(melds) == 4 else [])
    return riichi, open_seats


def safe_tiles(board, seat):
    """Map a normalized tile to the player who discarded it. Prefer own river."""
    rivers = board.get("discards")
    if not isinstance(rivers, list) or len(rivers) != 4 or not rivers[seat]:
        return {}
    safe = {mjai_to_deaka(t["pai"]): seat for t in rivers[seat]}
    declared = board.get("riichi_declared")
    is_riichi = isinstance(declared, list) and len(declared) == 4 and declared[seat] is True
    if not is_riichi:
        return safe
    timing = board.get("reach_offsets")
    offsets = timing[seat] if isinstance(timing, list) and len(timing) == 4 else None
    if (isinstance(offsets, list) and len(offsets) == 4
            and all(type(n) is int and 0 <= n <= len(river) for n, river in zip(offsets, rivers))
            and offsets[seat] > 0):
        for actor, river in enumerate(rivers):
            for t in river[offsets[actor]:]:
                safe.setdefault(mjai_to_deaka(t["pai"]), actor)
    return safe


def compare_defense(board: dict, ai: str | None, user: str | None) -> dict:
    threats, _ = opponent_threats(board)
    result = {"threats": threats, "ai_safe": [], "user_safe": [], "summary": "", "detail": ""}
    rivers = board.get("discards")
    if not (threats and ai and user and isinstance(rivers, list) and len(rivers) == 4):
        return result

    # A called tile is still its original owner's discard for furiten.
    seen = {}
    for seat in threats:
        river = rivers[seat]
        if not isinstance(river, list) or not river:
            return result
        for discard in river:
            pai = discard.get("pai") if isinstance(discard, dict) else None
            if not isinstance(pai, str) or pai not in TILE_CN:
                return result
        seen[seat] = safe_tiles(board, seat)

    ai_kind, user_kind = mjai_to_deaka(ai), mjai_to_deaka(user)
    a = result["ai_safe"] = [i for i in threats if ai_kind in seen[i]]
    u = result["user_safe"] = [i for i in threats if user_kind in seen[i]]
    if a != u:
        if a and u:
            summary = f"{TILE_CN[ai]}是{_seats(a)}的现物，{TILE_CN[user]}是{_seats(u)}的现物。"
        else:
            safe, other = (ai, user) if a else (user, ai)
            who = _seats(a or u)
            summary = f"{TILE_CN[safe]}是{who}的现物，{TILE_CN[other]}还不能确认对{who}安全。"
        result["summary"] = summary

    kinds = dict.fromkeys((ai_kind, user_kind))
    facts = []
    for seat in threats:
        hits = [TILE_CN[k] for k in kinds if seen[seat].get(k) == seat]
        if hits:
            facts.append(f"{_SEATS[seat]}打过{'、'.join(hits)}")
        for k in kinds:
            source = seen[seat].get(k)
            if source is not None and source != seat:
                facts.append(f"{_SEATS[seat]}立直后，{_SEATS[source]}打过{TILE_CN[k]}")
    if not facts:
        tiles = "、".join(TILE_CN[k] for k in kinds)
        result["detail"] = f"{_seats(threats)}立直，舍牌中未见{tiles}。不能据此判定危险。"
        return result
    note = "，赤五与普通五同种" if any(k.startswith("5") for k in kinds) else ""
    result["detail"] = (
        "。".join(facts) + f"。舍牌含被鸣走的牌{note}。"
        "按舍牌振听规则，现物只对相应一家安全，未打过也不代表危险。"
    )
    return result


def _dora(markers: list | None, ai: str | None, user: str | None) -> dict:
    result = {"ai_lost": None, "user_lost": None, "summary": "", "detail": ""}
    if not isinstance(markers, list) or not 1 <= len(markers) <= 5:
        return result
    if not all(isinstance(m, str) and m in TILE_CN for m in markers):
        return result

    # Count the discarded copy only. Repeated indicators stack with aka dora.
    dora = [dora_from_marker(m) for m in markers]
    facts = []
    for key, pai in (("ai_lost", ai), ("user_lost", user)):
        if not pai:
            continue
        normal = dora.count(mjai_to_deaka(pai))
        red = pai.endswith("r")
        result[key] = normal + int(red)
        parts = [f"表宝 {normal} 番"] if normal else []
        if red:
            parts.append("赤宝 1 番")
        facts.append(TILE_CN[pai] + ("计" + "、".join(parts) if parts else "不计宝牌"))

    a, u = result["ai_lost"], result["user_lost"]
    if a is None or u is None or not (a or u):
        return result
    if a != u:
        keep, lose = (ai, user) if a < u else (user, ai)
        result["summary"] = f"切{TILE_CN[keep]}比切{TILE_CN[lose]}多留 {abs(a - u)} 番宝牌。"
    shown = "、".join(TILE_CN[m] for m in markers)
    result["detail"] = f"宝指为{shown}。" + "，".join(dict.fromkeys(facts)) + "。宝牌本身不构成役。"
    return result


def compare_public_context(board: dict, ai_pai: str, user_pai: str) -> dict:
    """Return seat-specific genbutsu and current dora han lost by each discard."""
    hand = board.get("human_hand")

    def in_hand(pai: str) -> str | None:
        # Keep red and regular fives distinct when checking the actual discard.
        if isinstance(hand, list) and isinstance(pai, str) and pai in TILE_CN and pai in hand:
            return pai
        return None

    ai, user = in_hand(ai_pai), in_hand(user_pai)
    return {
        "defense": compare_defense(board, ai, user),
        "dora": _dora(board.get("dora_markers"), ai, user),
    }
