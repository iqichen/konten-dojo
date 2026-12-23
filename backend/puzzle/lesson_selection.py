"""Visible-board cues and room identifiers shared by selection and replay."""

from collections import Counter

from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka
from backend.analysis.public_context import compare_public_context, open_meld_count, safe_tiles


LEVELS = ("silver", "gold", "jade", "throne")
LEVEL_ALIASES = {"guided": "silver", "standard": "gold", "challenge": "jade"}
SAMPLE_SIZE = 8
TOPIC_NAMES = {
    "all": "综合演练", "efficiency": "牌理手筋", "speed_value": "速攻打点",
    "call": "副露抉择", "riichi": "立直决断", "push_fold": "押引攻防",
    "defense": "弃和避铳", "placement": "终局顺位",
}
ROOM_TOPICS = {level: tuple(TOPIC_NAMES) for level in LEVELS}
TOPIC_ALIASES = {
    "basic_eff": "efficiency", "shape_value": "speed_value", "safe_fold": "defense",
    "all_last": "placement", "counter_intuitive": "all", "counterintuitive": "all",
    "genbutsu": "defense", "no_genbutsu": "defense", "calls": "call", "oras": "placement",
    "early": "efficiency", "mid": "all", "late": "defense",
}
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


def _open_threat(board, seat, melds, turn):
    count = open_meld_count(melds)
    if turn < 6 or count < 2:
        return False
    winds = board.get("seat_winds") or [""] * 4
    if count >= 3 or board.get("oya") == seat or winds[seat] in ("东", "E"):
        return True
    tiles = [p for m in melds if m["type"] != "ankan" for p in m.get("tiles", [])]
    round_wind = (board.get("round_label") or "")[:1]
    honors = {"P", "F", "C", _WINDS.get(round_wind, round_wind), _WINDS.get(winds[seat], winds[seat])}
    suits = {p[1] for p in tiles if len(p) > 1}
    return len(suits) == 1 or any(
        p in honors or p.endswith("r") or mjai_to_deaka(p) in board.get("dora_tiles", [])
        for p in tiles
    )


def threat_safety(board):
    """One genbutsu set per visible opponent threat, in relative seat order."""
    declared = board.get("riichi_declared") or [False] * 4
    melds = board.get("melds") or [[], [], [], []]
    rivers = board.get("discards") or [[], [], [], []]
    turn = board.get('turn', len(rivers[0]) + 1)
    safe = []
    for seat in range(1, 4):
        if declared[seat]:
            safe.append(set(safe_tiles(board, seat)))
        elif _open_threat(board, seat, melds[seat], turn):
            # No riichi acceptance time, so only that player's river counts.
            safe.append({mjai_to_deaka(d["pai"]) for d in rivers[seat]})
    return safe


def push_fold_alternative(board, candidates, safe, rules=None):
    """Require a safer cut that gives up live progress or a valuable tile."""
    if not safe or len(candidates) < 2:
        return None
    cache = {} if rules is None else rules
    visible = None

    def shape(pai):
        nonlocal visible
        if pai not in cache:
            if visible is None:
                visible = count_visible_tiles(board)
            cache[pai] = compute_discard_ukeire(board, pai, visible=visible)
        return cache[pai]

    def coverage(row):
        move = row["mjai"]
        if move["type"] in ("dahai", "reach", "reach_dahai") and move.get("pai") in board["human_hand"]:
            return {i for i, tiles in enumerate(safe) if mjai_to_deaka(move["pai"]) in tiles}
        return set()

    def value(pai):
        return int(pai.endswith("r")) + board.get("dora_tiles", []).count(mjai_to_deaka(pai))

    first = candidates[0]
    baseline = coverage(first)
    for candidate in candidates[1:]:
        other = coverage(candidate)
        if not (baseline < other or other < baseline):
            continue
        push, fold = (first, candidate) if baseline < other else (candidate, first)
        a, b = push["mjai"].get("pai"), fold["mjai"].get("pai")
        if a not in board["human_hand"] or b not in board["human_hand"]:
            continue
        fast, slow = shape(a), shape(b)
        if not 0 <= fast["shanten"] <= 2 or fast["ukeire"] <= 0:
            continue
        if (fast["shanten"] < slow["shanten"] or
                (fast["shanten"] == slow["shanten"] and
                 (fast["ukeire"] > slow["ukeire"] or value(a) < value(b)))):
            return candidate
    return None


def lesson_choices(stage, num_choices, board, candidates):
    """Keep the best move and include the decision named by the topic."""
    stage = TOPIC_ALIASES.get(stage, stage)
    offered = candidates[:num_choices or 4]
    if not num_choices or len(offered) < 2:
        return offered
    alternative = None
    types = {c["mjai"]["type"] for c in offered}
    if stage == "push_fold" and num_choices == 2:
        alternative = push_fold_alternative(board, candidates, threat_safety(board))
    elif stage == "defense":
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


def practice_goal(stage, board, ranked):
    """Use the actual displayed pair after expansion, never name the best tile."""
    stage = TOPIC_ALIASES.get(stage, stage)
    if stage == "defense":
        return "先找各家共同现物，再比较危险度和放铳代价"
    if stage == "speed_value":
        return "比较和牌率与预期打点，留意宝牌和役种路线"
    if stage == "efficiency":
        return "比较向听数、有效进张和听口质量"
    if stage == "placement":
        return "算上本场和供托，看看多少点能改变顺位"
    if stage == "riichi":
        return "比较即立、默听与拆听改良的收益"
    if stage == "call":
        return "鸣牌能提速多少？还剩哪些役和打点？"
    if stage == "push_fold":
        return "对照牌河，权衡推进手牌和避铳"
    other = next((o for o in ranked if o.get("is_contrast")), ranked[1])
    pair = [{"type": opt["mjai_type"], "pai": opt.get("pai")} for opt in (ranked[0], other)]
    return _contrast(board, *pair)[2]
