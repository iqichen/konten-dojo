"""Actor preselection and displayed-menu difficulty gates for general and specialist puzzles."""
from collections import Counter
from math import fsum, isfinite

from backend.ai.satori_actions import mjai_to_deaka
from backend.ai.satori_scoring import BAD_MIN_PT, PT_TO_DELTA_Q, display_weight
from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.teaching.radar import build_teaching_axes
from .lesson_selection import TOPIC_ALIASES, TOPIC_NAMES, push_fold_alternative, threat_safety

CALLS = {"chi", "pon", "daiminkan"}
CUTS = {"reach", "dahai"}
RULE_TOPICS = {"efficiency"}


# Δ12, maximum Δ13, Δ14, maximum raw %, displayed favorite %.
WINDOWS = {
    "silver": ((.035, .130), None, (.080, .480), 100, (58, 88)),
    "gold":   ((.020, .058), .140, (.055, .240), 78, (46, 68)),
    "jade":   ((.008, .030), .075, (.032, .145), 62, (36, 54)),
    "throne": ((.0005, .016), .040, (.018, .088), 48, (26, 40)),
}
WIDE_WINDOWS = {
    "silver": ((.028, .170), None, (.065, .650), 100, (54, 92)),
    "gold":   ((.016, .072), .180, (.045, .300), 83, (43, 72)),
    "jade":   ((.006, .038), .095, (.026, .185), 68, (33, 58)),
    "throne": ((.0003, .022), .052, (.014, .115), 54, (26, 40)),
}
SHORT_WINDOWS = {
    "silver": ((.035, .130), (67, 93)),
    "gold":   ((.020, .058), (60, 77)),
    "jade":   ((.008, .030), (54, 65)),
    "throne": ((.0005, .014), (50, 57.5)),
}
TARGETS = {"silver": (.068, .160), "gold": (.035, .115),
           "jade": (.017, .075), "throne": (.006, .048)}


def calc_rel_probs(rows):
    """Use the same calibrated weights and rounding for selection and publication."""
    qs = [r["relative_pt"] * PT_TO_DELTA_Q if r.get("relative_pt") is not None else r["q"] for r in rows]
    peak = max(qs)
    weights = [display_weight(peak - q) for q in qs]
    total = fsum(weights)
    return [round(100 * w / total, 1) for w in weights]


def raw_percent(row):
    if "raw_prob" in row:
        return row["raw_prob"]
    if "policy_prob" in row:
        return 100 * row["policy_prob"]
    return row.get("prob")


def general_menu(ranked, num_choices):
    """Free play keeps all legal actions on the table and grades a representative menu."""
    if len(ranked) < 2:
        return []
    if move_key(ranked[0])[0] in CALLS | {"none"}:
        if num_choices == 4 or any(move_key(r)[0] not in CALLS | {"none"} for r in ranked):
            return []
        call = next((r for r in ranked if move_key(r)[0] in CALLS), None)
        skip = next((r for r in ranked if move_key(r)[0] == "none"), None)
        if call is None or skip is None:
            return []
        return [ranked[0], skip if ranked[0] is call else call]
    count = num_choices or min(4, len(ranked))
    selected = ranked[:count]
    if len(selected) == count and all(move_key(r)[0] in CUTS | {"ankan", "kakan"} for r in selected):
        return selected
    return []


def move_key(row):
    m = row["mjai"]
    kind = "reach" if m["type"] == "reach_dahai" else m["type"]
    if kind in CUTS:
        return kind, m["pai"]
    return kind, m.get("pai"), tuple(sorted(m.get("consumed", []))), m.get("target")


def rating(row):
    pt, q = row.get("relative_pt"), row.get("q")
    return (pt if pt is not None and isfinite(pt) else float("-inf"),
            q if q is not None and isfinite(q) else float("-inf"))


def ranked_unique(rows, *, actual=None):
    distinct = {}
    for row in sorted(rows, key=rating, reverse=True):
        distinct.setdefault(move_key(row), row)
    ranked = list(distinct.values())
    if actual is not None and all(r["action_id"] != actual["action_id"] for r in ranked):
        ranked.append(actual)
        ranked.sort(key=rating, reverse=True)
    return ranked


def level_fit_score(level, topic, ranked_rows, contrast_pair, *, relaxed=False):
    """None rejects a menu. Check native gaps and the actual displayed menu."""
    if len(ranked_rows) < 2 or ranked_rows[0].get("relative_pt") != 0:
        return None
    if any(r.get("relative_pt") is None or not isfinite(r["relative_pt"]) for r in ranked_rows):
        return None
    gaps = [max(0., -r["relative_pt"]) for r in ranked_rows]
    if any(a >= b for a, b in zip(gaps, gaps[1:])):
        return None
    if any(r.get("q") is not None and not isfinite(r["q"]) for r in ranked_rows):
        return None
    target, spread = TARGETS[level]
    score = 1 - abs(gaps[1] - target) / target
    if len(gaps) >= 4:
        (lo, hi), third, (floor, ceiling), cap, (low, high) = (WIDE_WINDOWS if relaxed else WINDOWS)[level]
        topic = TOPIC_ALIASES.get(topic, topic)
        if relaxed and level == "throne" and topic in TOPIC_NAMES and topic != "all":
            hi, third, ceiling, cap, high = .030, .100, .240, 58, 46
        raw = raw_percent(ranked_rows[0])
        if raw is None or not 0 <= raw <= cap:
            return None
        if third is not None and gaps[2] > third:
            return None
        if not floor <= gaps[3] <= ceiling:
            return None
        score -= .25 * abs(gaps[3] - spread) / spread
    else:
        (lo, hi), (low, high) = SHORT_WINDOWS[level]
    if not lo <= gaps[1] <= hi:
        return None
    displayed = calc_rel_probs(ranked_rows)
    if not low <= displayed[0] <= high or (level == "throne" and min(displayed) == 0):
        return None
    if contrast_pair:
        score -= .1 * ranked_rows.index(contrast_pair[1])
    return score


def _policy(rows):
    """A drawn copy and a hand copy share the same human decision."""
    mass = Counter()
    for row in rows:
        mass[move_key(row)] += row.get("policy_prob", row.get("prob", 0.))
    total = fsum(mass.values())
    return {k: v / total for k, v in mass.items()} if total > 0 else {}


def _runaway(policy, topic, level):
    if level == "silver" and topic == "defense":
        return False
    limit = {"silver": .99, "gold": .96, "jade": .94, "throne": .92}[level]
    return max(policy.values(), default=0.) >= limit - 1e-9


def actor_screen(rows, *, topic=None, level="silver"):
    """Combine equivalent cuts before measuring the favorite's policy share."""
    policy = _policy(rows)
    if len(policy) < 2 or _runaway(policy, TOPIC_ALIASES.get(topic, topic), level):
        return [], 0.
    choices = []
    for row in ranked_unique(rows):
        prob = policy[move_key(row)]
        choices.append(dict(row, prob=prob, policy_prob=prob))
    choices.sort(key=lambda row: -row["prob"])
    if topic == "all":
        return choices, actor_fit(policy.values(), level)
    return choices, 1 - choices[0]["prob"]


def actor_fit(probabilities, level):
    """Prioritize promising menus without imposing Outcome limits on Actor."""
    target = {"silver": .75, "gold": .55, "jade": .40, "throne": .30}[level]
    shares = sorted(probabilities, reverse=True)
    if not shares:
        return 0.
    target = max(target, 1 / len(shares))
    return 1 - abs(shares[0] - target) + .25 * sum(shares[2:4])


def actor_menu_fit(rows, level):
    return actor_fit(_policy(rows).values(), level)


def rule_candidates(board, rows):
    """Cache physical ukeire by kind. Red and ordinary fives keep separate action IDs."""
    visible = count_visible_tiles(board)
    cache, by_kind = {}, {}
    for row in rows:
        move = row["mjai"]
        if move_key(row)[0] in CUTS:
            pai = move["pai"]
            key = mjai_to_deaka(pai)
            if key not in by_kind:
                by_kind[key] = compute_discard_ukeire(board, pai, visible=visible)
            cache[pai] = by_kind[key]
    return cache


def _efficiency_pair(best, other):
    """Shared by the cheap Actor screen and the final Outcome evidence check."""
    sh = other["shanten"] - best["shanten"]
    live = best["ukeire"] - other["ukeire"]
    return sh > 0 or (sh == 0 and live >= -3)


def screen_topic(topic, board, best, choices, potential):
    """Reject impossible lessons before Outcome and reuse the visible tile counts."""
    topic = TOPIC_ALIASES.get(topic, topic)
    kind, pai = move_key(best)[:2]
    if topic in RULE_TOPICS:
        if kind not in CUTS:
            return None
        rules = rule_candidates(board, choices)
        if not any(_efficiency_pair(rules[pai], info) for tile, info in rules.items() if tile != pai):
            return None
        return potential, rules
    if topic == "defense":
        threats = threat_safety(board)
        if not threats or kind != "dahai":
            return None
        safe = set.intersection(*threats) & set(map(mjai_to_deaka, board["human_hand"]))
        if safe and mjai_to_deaka(pai) not in safe:
            return None
    return potential, {}


def _loss(row):
    d = row.get("defense") or {}
    if d.get("joint_expected_loss") is not None:
        return d["joint_expected_loss"]
    opponents = row.get("opponents") or []
    if len(opponents) == 3 and all(o.get("expected_loss") is not None for o in opponents):
        return sum(o["expected_loss"] for o in opponents)
    if row.get("conditional_loss") is not None:
        return row["p_deal_in_now"] * row["conditional_loss"]
    return None


def _threat(row):
    return max((o["deal_in_prob"] * o["cond_loss_points"] for o in row.get("opponents", [])
                if o.get("relative") and o.get("cond_loss_points") and o.get("deal_in_prob")), default=0.)


def _share(attack, route):
    p = attack["total_win_prob"]
    return attack.get("route_probs", {}).get(route, 0.) / p if p else 0.


def _placement(board, a, b, *, favor_best=False):
    scores = board.get("scores", [])
    if not board.get("round_label", "").startswith(("南3", "南三", "南4", "南四")) or len(scores) != 4:
        return False
    bonus = 1000 * board.get("kyotaku", 0) + 300 * board.get("honba", 0)
    for score in scores[1:]:
        gap = score - scores[0]
        if gap > 0:
            def crosses(row):
                attack = row["attack"]
                return sum(p for route in ("riichi", "dama", "called")
                           for tier, p in zip((1000, 2000, 4000, 8000, 12000, 18000), attack.get(route, []))
                           if tier + bonus > gap)
            delta = crosses(a) - crosses(b)
            if (delta if favor_best else abs(delta)) >= .015 - 1e-8:
                return True
        elif gap < 0:
            def costly(row):
                total = 0.
                for o in row.get("opponents", []):
                    seat = {"shimocha": 1, "toimen": 2, "kamicha": 3}.get(o.get("relative"))
                    swing = 2 if seat is not None and scores[seat] == score else 1
                    for tier, p in zip((1000, 2000, 4000, 8000, 12000, 18000), o.get("tier_probs", [])):
                        if swing * (tier + 300 * board.get("honba", 0)) > -gap:
                            total += p
                return total
            delta = costly(b) - costly(a)
            if (delta if favor_best else abs(delta)) >= .015 - 1e-8:
                return True
    return False


def qualifies(topic, board, a, b):
    """a is the native best. Never substitute zero for unavailable risk or pt."""
    topic = TOPIC_ALIASES.get(topic, topic)
    pt = b.get("relative_pt")
    if pt is None or not isfinite(pt) or pt >= 0:
        return False
    x, y = a.get("attack"), b.get("attack")
    if not x or not y:
        return False
    win = x["total_win_prob"] - y["total_win_prob"]
    value = x["expected_win_points"] - y["expected_win_points"]
    kinds = {move_key(a)[0], move_key(b)[0]}
    eps = 1e-8
    if topic == "call":
        return ("none" in kinds and bool(kinds & CALLS)
                and abs(_share(x, "called") - _share(y, "called")) >= .08 - eps
                and (abs(win) >= .03 - eps or abs(value) >= 1200))
    if topic == "riichi":
        return kinds == CUTS and (abs(win) >= .03 - eps or abs(value) >= 1500)
    if topic == "speed_value":
        if not kinds <= CUTS or a["mjai"]["pai"] == b["mjai"]["pai"]:
            return False
        route = max(abs(_share(x, k) - _share(y, k)) for k in ("riichi", "dama", "called"))
        def dora(row):
            tile = row["mjai"]["pai"]
            return int(tile.endswith("r")) + board.get("dora_tiles", []).count(mjai_to_deaka(tile))
        return (win * value < 0 and abs(win) >= .015 - eps and abs(value) >= 700
                or abs(value) >= 1000 and (route >= .08 - eps or dora(a) != dora(b)))
    if topic == "placement":
        return _placement(board, a, b)
    if not kinds <= CUTS or any(r.get("p_deal_in_now") is None for r in (a, b)):
        return False
    risk = b["p_deal_in_now"] - a["p_deal_in_now"]
    if topic == "push_fold":
        if not threat_safety(board):
            return False
        ledger = b.get("ledger_vs_best") or {}
        atk = ledger.get("attack_eff", 0) + ledger.get("attack_val", 0)
        defense = ledger.get("defense_eff", 0) + ledger.get("defense_val", 0)
        return ((win * risk < 0 and min(abs(win), abs(risk)) >= .025 - eps)
                or (value * risk < 0 and abs(value) >= 1200 and abs(risk) >= .025 - eps)
                or (atk * defense < 0 and min(abs(atk), abs(defense)) >= 180))
    if topic == "defense" and kinds == {"dahai"}:
        threats = threat_safety(board)
        if not threats:
            return False
        safe = set.intersection(*threats) & set(map(mjai_to_deaka, board["human_hand"]))
        losses = [_loss(r) for r in (a, b)]
        diff = None if None in losses else losses[1] - losses[0]
        if safe:
            return (mjai_to_deaka(a["mjai"]["pai"]) in safe and mjai_to_deaka(b["mjai"]["pai"]) not in safe
                    and risk >= .06 - eps and diff is not None and diff >= 300)
        return _threat(b) > 0 and (risk >= .03 - eps or diff is not None and diff >= 250)
    if topic != "efficiency" or abs(risk) >= .02 - eps:
        return False
    if a["shanten"] != b["shanten"]:
        return a["shanten"] < b["shanten"]
    live = a["ukeire"] - b["ukeire"]
    left, right = (r.get("axes", {}).get("shape") for r in (a, b))
    return live >= 4 or (abs(live) <= 3 and left is not None and right is not None and left - right >= 6)


def is_counter_intuitive(board, rows, rules):
    """Compare the native winner against the fastest legal cuts, including hidden alternatives."""
    ranked = ranked_unique(rows)
    if not ranked or move_key(ranked[0])[0] not in CUTS:
        return False
    cuts = [r for r in ranked if move_key(r)[0] in CUTS]
    def speed(row):
        info = rules[row["mjai"]["pai"]]
        return -info["shanten"], info["ukeire"]

    best = cuts[0]
    fastest = max(map(speed, cuts))
    sh, live = speed(best)
    if sh == fastest[0] and live + 4 > fastest[1]:
        return False
    for other in cuts[1:]:
        pt = other.get("relative_pt")
        if speed(other) != fastest or pt is None or not -BAD_MIN_PT < pt < 0:
            continue
        a, b = best.get("attack"), other.get("attack")
        if not a or not b:
            continue
        risk, alt = best.get("p_deal_in_now"), other.get("p_deal_in_now")
        if (a["expected_win_points"] - b["expected_win_points"] >= 1200
                or any(_share(a, k) - _share(b, k) >= .08 - 1e-8 for k in ("riichi", "dama", "called"))
                or risk is not None and alt is not None and alt - risk >= .03 - 1e-8
                or _placement(board, best, other, favor_best=True)):
            return True
    return False


def select_lesson(stage, level, board, rows, num_choices, *, rules=None, relaxed=False,
                  allowed_topics=None, details=None, cancel_check=None):
    """Choose the strongest teaching pair without moving it ahead of better actions."""
    topic = TOPIC_ALIASES.get(stage, stage)
    ranked = ranked_unique(rows)
    if len(ranked) < 2 or ranked[0].get("relative_pt") != 0:
        return None
    if topic == "all":
        selected = general_menu(ranked, num_choices)
        score = level_fit_score(level, topic, selected, None, relaxed=relaxed)
        if score is None:
            return None
        if details is not None:
            details.update(score=score, contrast_action_id=selected[1].get("action_id"))
        return topic, selected

    if allowed_topics is not None and topic not in allowed_topics:
        return None
    if _runaway(_policy(rows), topic, level):
        return None
    best = ranked[0]
    best_score, result = float("-inf"), None
    kinds = CALLS | {"none"} if topic == "call" else CUTS
    legal = [r for r in ranked if move_key(r)[0] in kinds]
    if not legal or legal[0] is not best:
        return None
    if topic == "riichi" and {move_key(r)[0] for r in legal} != CUTS:
        return None
    threats = threat_safety(board) if topic in ("defense", "push_fold") else None
    if threats == []:
        return None
    silver_safe = (topic == "defense" and level == "silver"
                   and mjai_to_deaka(best["mjai"]["pai"]) in set.intersection(*threats))
    if topic == "defense" and level == "silver" and not silver_safe and _runaway(_policy(rows), None, level):
        return None
    count = num_choices or 4
    if topic == "call" and not num_choices:
        count = 2
    if topic in ("call", "riichi"):
        count = min(count, len(legal))
    if len(legal) < max(2, count) or any(rating(r)[0] == float("-inf") for r in legal):
        return None
    if topic in RULE_TOPICS or topic in ("push_fold", "riichi"):
        if not rules or any(r["mjai"]["pai"] not in rules for r in legal):
            computed = rule_candidates(board, legal)
            if rules is not None:
                # Strict and relaxed passes share the same board and legal cuts.
                rules.update(computed)
            else:
                rules = computed
    shapes = {}
    for other in legal[1:]:
        if cancel_check and cancel_check():
            return None
        pair = [best, other]
        first, second = pair
        if topic == "efficiency":
            first, second = [dict(r, **rules[r["mjai"]["pai"]]) for r in pair]
            if not _efficiency_pair(first, second):
                continue
            if first["shanten"] == second["shanten"] and abs(first["ukeire"] - second["ukeire"]) <= 3:
                for info in (first, second):
                    if "axes" not in info:
                        info["axes"] = build_teaching_axes(board, info, rules, shapes)["axes"]
        if topic == "riichi" and any(move_key(r)[0] == "reach" and rules[r["mjai"]["pai"]]["shanten"] != 0 for r in pair):
            continue
        if topic == "push_fold" and not push_fold_alternative(board, pair, threats, rules):
            continue
        if not qualifies(topic, board, first, second):
            continue
        # Keep the true runner-up for four choices, even if the contrast is #4 or lower.
        selected = legal[:count]
        if other not in selected:
            selected = selected[:-1] + [other]
        score = level_fit_score(level, topic, selected, pair, relaxed=relaxed)
        if score is None:
            continue
        if topic == "riichi" and best["mjai"]["pai"] == other["mjai"]["pai"]:
            score += 1
        if silver_safe:
            score += 1
        if score > best_score:
            best_score = score
            result = topic, selected
            if details is not None:
                details.update(score=score, contrast_action_id=other.get("action_id"))
    return result
