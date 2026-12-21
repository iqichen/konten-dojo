"""Choose teaching examples from an existing pool using the visible board only.

No replay, environment, outcome or rollout enters the selector.  The weights
below rank *questions* and never change an action's score or its grade.
"""

from collections import Counter

from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka
from backend.analysis.public_context import compare_public_context


LEVELS = ("standard", "guided", "challenge")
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


def _contrast(board, first, second):
    """Return guided clarity, challenge trade-off strength and a neutral prompt."""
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
    left, right = [compute_discard_ukeire(board, p, include_tiles=True, visible=visible)
                   for p in (a, b)]
    speed_a = (-left["shanten"], left["ukeire"])
    speed_b = (-right["shanten"], right["ukeire"])
    context = compare_public_context(board, a, b)
    defense = context["defense"]
    safe_a, safe_b = set(defense["ai_safe"]), set(defense["user_safe"])
    if safe_a != safe_b:
        trade = ((safe_a > safe_b and speed_a < speed_b)
                 or (safe_b > safe_a and speed_b < speed_a)
                 or (not safe_a <= safe_b and not safe_b <= safe_a))
        return 3, 4 if trade else 2, "对照立直家的牌河，权衡安全和速度"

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
    first, second = candidates[:2]
    # A two-choice riichi question always includes the declaration, even
    # when the two highest raw actions are both ordinary discards.
    if stage == "riichi" and num_choices == 2 and first["mjai"]["type"] != "reach":
        second = next((c for c in candidates if c["mjai"]["type"] == "reach"), second)
    gap = round(first["q"] - second["q"], 3)
    clarity, trade, _ = _contrast(board, first["mjai"], second["mjai"])
    if level == "guided":
        return (gap >= .50, clarity, gap)
    return (.15 <= gap <= .45, trade, -abs(gap - .25))


def practice_goal(stage, board, ranked):
    """Use the actual displayed pair after expansion, never name the best tile."""
    if stage == "all_last":
        return "看看点差，想想这局需要多少打点"
    if stage == "defense":
        return "对照牌河，权衡推进手牌和避铳"
    pair = [{"type": opt["mjai_type"], "pai": opt.get("pai")} for opt in ranked[:2]]
    return _contrast(board, *pair)[2]
