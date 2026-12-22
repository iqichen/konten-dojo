"""Choose teaching examples from an existing pool using the visible board only.

No replay, environment, outcome or rollout enters the selector.  The weights
below rank *questions* and never change an action's score or its grade.
"""

from collections import Counter

from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka
from backend.analysis.public_context import compare_public_context, safe_tiles


LEVELS = ("silver", "gold", "jade", "throne")
LEVEL_ALIASES = {"guided": "silver", "standard": "gold", "challenge": "jade"}
SAMPLE_SIZE = 8
_WINDS = dict(zip("东南西北", "ESWN"))


def _yaku_choice(board, hand, a, b, visible):
    """Two concrete routes that can be spotted without predicting later draws."""
    winds = board.get("seat_winds") or [""]
    round_wind = (board.get("round_label") or "")[:1]
    honors = {"P", "F", "C", _WINDS.get(winds[0]), _WINDS.get(round_wind)}
    def can_pon(tile):
        return tile in honors and hand[tile] == 2 and visible[TILE_NAMES_37.index(tile)] < 4

    if can_pon(a) != can_pon(b):
        return "想想保留役牌对子能怎样做牌"
    fixed = [t for m in (board.get("melds") or [[]])[0] for t in m["tiles"]]
    outside = [t for t in [*hand.elements(), *fixed] if len(t) == 1 or t[0] in "19"]
    if len(outside) == 1 and outside[0] in (a, b):
        return "看看哪种牌形更容易做断幺九"
    return None


def threat_safety(board):
    """One genbutsu set per visible opponent threat, in relative seat order."""
    declared = board.get("riichi_declared") or [False] * 4
    melds = board.get("melds") or [[], [], [], []]
    rivers = board.get("discards") or [[], [], [], []]
    safe = []
    for seat in range(1, 4):
        if declared[seat]:
            safe.append(set(safe_tiles(board, seat)))
        elif sum(m["type"] in ("chi", "pon", "daiminkan", "kakan") for m in melds[seat]) >= 2:
            # No riichi acceptance time, so only that player's river counts.
            safe.append({mjai_to_deaka(d["pai"]) for d in rivers[seat]})
    return safe


def push_fold_alternative(board, candidates, safe):
    """Find the first discard trading speed for safety against the best move."""
    def coverage(move):
        if move["type"] == "dahai" and move.get("pai") in board["human_hand"]:
            return sum(mjai_to_deaka(move["pai"]) in tiles for tiles in safe)
        return None

    first = candidates[0]["mjai"]
    baseline = coverage(first)
    if baseline is None or not safe:
        return None
    visible = None
    for candidate in candidates[1:4]:
        move = candidate["mjai"]
        other = coverage(move)
        if other is None or other == baseline:
            continue
        if visible is None:
            visible = count_visible_tiles(board)
            best = compute_discard_ukeire(board, first["pai"], visible=visible)
        alt = compute_discard_ukeire(board, move["pai"], visible=visible)
        fast, slow = (best, alt) if baseline < other else (alt, best)
        if (-fast["shanten"], fast["ukeire"]) > (-slow["shanten"], slow["ukeire"]):
            return candidate
    return None


def lesson_choices(stage, num_choices, board, candidates):
    """Keep the best move and include the decision named by the topic."""
    offered = candidates[:num_choices or 4]
    if not num_choices or len(offered) < 2:
        return offered
    alternative = None
    types = {c["mjai"]["type"] for c in offered}
    if stage == "push_fold" and num_choices == 2:
        alternative = push_fold_alternative(board, candidates, threat_safety(board))
    elif stage == "safe_fold":
        threats = threat_safety(board)
        if threats:
            common = set.intersection(*threats)
            safe = next((c for c in candidates if c["mjai"]["type"] == "dahai"
                         and mjai_to_deaka(c["mjai"]["pai"]) in common), None)
            if safe is not None and all(c is not safe for c in offered):
                alternative = safe
    elif stage in ("call", "riichi"):
        required = "none" if stage == "call" else "reach"
        if stage == "riichi" and types == {"reach"}:
            required = "dahai"
        if required not in types:
            alternative = next((c for c in candidates if c["mjai"]["type"] == required), None)
    if alternative is not None:
        offered[-1] = alternative
    return offered


def _contrast(board, first, second, shapes=None):
    """Return clarity, trade-off strength and a neutral prompt."""
    types = {first["type"], second["type"]}
    if "reach" in types and len(types) > 1:
        return 2, 3, "权衡立直的打点和不立直的灵活性"
    if types & {"chi", "pon", "daiminkan"}:
        if "none" in types:
            return 2, 3, "想想鸣牌后靠什么役和牌"
        return 2, 2, "比较鸣牌后各自留下的搭子"
    if types & {"ankan", "kakan"}:
        return 1, 2, "看看开杠会怎样改变牌形和风险"
    a, b = first.get("pai"), second.get("pai")
    raw = board.get("human_hand", [])
    if not types <= {"reach", "dahai"} or a not in raw or b not in raw:
        return 0, 0, "想想这局准备用什么役和牌"

    visible = count_visible_tiles(board)
    if shapes is None:
        shapes = {p: compute_discard_ukeire(board, p, include_tiles=True, visible=visible)
                  for p in (a, b)}
    left, right = shapes[a], shapes[b]
    speed_a = (-left["shanten"], left["ukeire"])
    speed_b = (-right["shanten"], right["ukeire"])
    context = compare_public_context(board, a, b)
    threats = threat_safety(board)
    safe_a, safe_b = ({i for i, tiles in enumerate(threats) if mjai_to_deaka(p) in tiles}
                      for p in (a, b))
    if safe_a != safe_b:
        trade = ((safe_a > safe_b and speed_a < speed_b)
                 or (safe_b > safe_a and speed_b < speed_a)
                 or (not safe_a <= safe_b and not safe_b <= safe_a))
        return 3, 4 if trade else 2, "对照对手的牌河，权衡安全和速度"

    dora = context["dora"]
    if dora["ai_lost"] != dora["user_lost"]:
        trade = (dora["ai_lost"] > dora["user_lost"]) == (speed_a > speed_b)
        return 3, 4 if speed_a != speed_b and trade else 1, "看看留住宝牌会怎样影响牌形"

    pa, pb = mjai_to_deaka(a), mjai_to_deaka(b)
    hand = Counter(map(mjai_to_deaka, raw))
    route = _yaku_choice(board, hand, pa, pb, visible)
    if route:
        return 3, 3, route
    if left["shanten"] != right["shanten"]:
        return 3, 2, "比较两种切法离听牌还有多远"
    live_a, live_b = [{t["pai"] for t in side["tiles"]} for side in (left, right)]
    exchange = bool(live_a - live_b and live_b - live_a)
    if left["shanten"] == 0 and live_a != live_b:
        return 3, 3 if exchange else 2, "看能听哪些牌，各有几张还没出现"
    if (hand[pa] == 2) != (hand[pb] == 2):
        return 2, 3 if exchange else 2, "想想拆对后，哪组牌能当雀头"
    if live_a != live_b:
        return 2, 3 if exchange else 1, "比较两种切法分别能接上哪些牌"
    return 1, 1, "比较两种切法各自保留的搭子"


def lesson_rank(level, stage, num_choices, board, candidates):
    """Soft preference within the existing legal window, before riichi expansion."""
    offered = lesson_choices(stage, num_choices, board, candidates)
    gap = offered[0]["q"] - offered[1]["q"]
    moves = [c["mjai"] for c in offered]
    hand = board.get("human_hand", [])
    visible = count_visible_tiles(board)
    shapes = {m["pai"]: compute_discard_ukeire(board, m["pai"], include_tiles=True, visible=visible)
              for m in moves if m["type"] in ("dahai", "reach") and m.get("pai") in hand}
    clarity, trade, _ = _contrast(board, *moves[:2], shapes)
    best = shapes.get(moves[0].get("pai")) if moves[0]["type"] == "dahai" else None
    aligned = counter = shape_choice = False
    sacrifice = 0
    if best and len(shapes) > 1:
        # Compare ukeire only at equal shanten. A step backwards often buys
        # many more improving tiles, but is still a sacrifice of speed.
        broken = any(s["shanten"] < best["shanten"] for s in shapes.values())
        sacrifice = max(s["ukeire"] - best["ukeire"] for s in shapes.values()
                        if s["shanten"] == best["shanten"])
        aligned = not broken and sacrifice == 0
        counter = broken or sacrifice >= 3
        if stage == "shape_value":
            counts = Counter(map(mjai_to_deaka, hand))
            for move in moves[1:]:
                alt = shapes.get(move.get("pai"))
                if not alt:
                    continue
                a, b = moves[0]["pai"], move["pai"]
                dora = compare_public_context(board, a, b)["dora"]
                shape_choice = (dora["ai_lost"] != dora["user_lost"]
                                or bool(_yaku_choice(board, counts, mjai_to_deaka(a), mjai_to_deaka(b), visible))
                                or (alt["shanten"] == best["shanten"] and alt["tiles"] != best["tiles"]))
                if shape_choice:
                    break
    if level == "silver":
        return (aligned and clarity >= 2 and gap >= .45, aligned, clarity, gap >= .45, gap)
    if level == "gold":
        return (shape_choice, trade, clarity)
    if level == "jade":
        return (trade, clarity, counter)
    return (counter or trade >= 4, counter, best is not None, trade, sacrifice)


def practice_goal(stage, board, ranked):
    """Use the actual displayed pair after expansion, never name the best tile."""
    if stage == "all_last":
        return "看看点差，想想这局需要多少打点"
    if stage in ("defense", "safe_fold", "push_fold"):
        return "对照牌河，权衡推进手牌和避铳"
    pair = [{"type": opt["mjai_type"], "pai": opt.get("pai")} for opt in ranked[:2]]
    return _contrast(board, *pair)[2]
