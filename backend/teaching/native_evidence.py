"""Pairwise Satori evidence. Positive ledger deltas favor the first action."""
from math import isfinite

from backend.ai.satori_scoring import EXCELLENT_MAX_PT

_COMPONENTS = ("attack_eff", "attack_val", "defense_eff", "defense_val")
_ROUTES = {"riichi": "立直", "dama": "默听", "called": "副露"}


def _number(x):
    return type(x) in (int, float) and isfinite(x)


def _pair(rows, key, *, rate=False):
    values = tuple(r.get(key) for r in rows)
    if all(_number(v) and (not rate or 0 <= v <= 1) for v in values):
        return values


def _maps(rows, key):
    return tuple(r[key] if isinstance(r.get(key), dict) else {} for r in rows)


def _routes(attack):
    # Route masses are joint probabilities. Keep them on the win-rate scale.
    result = []
    for row, probs in zip(attack, _maps(attack, "route_probs")):
        routes = probs.copy()
        for key in _ROUTES:
            bins = row.get(key)
            if isinstance(bins, (list, tuple)) and len(bins) == 6 and all(
                    _number(p) and 0 <= p <= 1 for p in bins):
                routes.setdefault(key, sum(bins))
        result.append(routes)
    return result


def _main_threat(row):
    seats = {"shimocha": "下家", "toimen": "对家", "kamicha": "上家"}
    opponents = row.get("opponents")
    if not isinstance(opponents, (list, tuple)):
        return ""
    risks = []
    for opp in opponents:
        if not isinstance(opp, dict):
            continue
        seat = seats.get(str(opp.get("relative")))
        p, loss = opp.get("deal_in_prob"), opp.get("cond_loss_points")
        if seat and _number(p) and .001 <= p <= 1 and _number(loss) and loss > 0:
            risks.append((p * loss, f"打给{seat}的概率为{p:.1%}，铳时均损约 {loss:.0f} 点"))
    return max(risks)[1] if risks else ""


def native_contrast(rows, a, b, *, call=False):
    """Return a headline and ordered evidence, never infer yaku from score bins."""
    if not rows or len(rows) != 2 or not all(isinstance(r, dict) for r in rows):
        return None
    pt = _pair(rows, "relative_pt")
    attack = _maps(rows, "attack")
    ledger = _maps(rows, "ledger_vs_best")
    risk = _pair(rows, "p_deal_in_now", rate=True)
    if not (pt or all(attack) or all(ledger)):
        return None
    if pt:
        # A missing baseline is exactly zero only for the actual reference.
        ledger = tuple(dict.fromkeys(_COMPONENTS, 0.) if not row and score == 0 else row
                       for row, score in zip(ledger, pt))

    parts = {}
    for key in _COMPONENTS:
        pair = _pair(ledger, key)
        if pair:
            parts[key] = pair[0] - pair[1]
    offense = parts.get("attack_eff", 0) + parts.get("attack_val", 0)
    defense = parts.get("defense_eff", 0) + parts.get("defense_val", 0)
    win = _pair(attack, "total_win_prob", rate=True)
    value = _pair(attack, "expected_win_points")
    high = _pair(attack, "mangan_plus_prob", rate=True)
    loss = _pair(rows, "conditional_loss")
    routes = _routes(attack)
    route_pairs = {k: p for k in _ROUTES if (p := _pair(routes, k, rate=True))}

    def delta(pair):
        return pair[0] - pair[1] if pair else 0

    complete = len(parts) == 4
    safer = (complete and defense >= 100 and defense >= offense) or (
        -delta(risk) >= .02 - 1e-12 and (not complete or defense >= 0 and offense < 100))
    richer = (parts.get("attack_val", 0) >= 100 or delta(value) >= 300 or delta(high) >= .02)
    faster = complete and parts["attack_eff"] >= 100 and parts["attack_eff"] > parts["attack_val"]
    route = max(route_pairs, key=lambda k: abs(delta(route_pairs[k])), default=None)
    if call and "called" in route_pairs:
        route = "called"
    focus = ("防守" if safer else "和率" if faster else "打点" if richer else
             "路线" if route and abs(delta(route_pairs[route])) >= .01 else
             "和率" if delta(win) > 0 else "取舍")
    facts = []

    def rates(label, metric, pair):
        if pair and f"{pair[0]:.1%}" != f"{pair[1]:.1%}":
            facts.append((label, f"{metric}从{pair[1]:.1%}{'升' if delta(pair) > 0 else '降'}到{pair[0]:.1%}"))

    def payout():
        if value and abs(delta(value)) >= 1:
            facts.append(("打点", f"和牌均点 {delta(value):+.0f} 点"))
        rates("满贯", "满贯以上概率", high)

    def safety():
        rates("放铳", "即时放铳率", risk)
        if abs(defense) >= 1 and all(k in parts for k in _COMPONENTS[2:]):
            facts.append(("防守", f"防守{'挽回' if defense > 0 else '少收'}约 {abs(defense):.0f} 点"))
        threat = _main_threat(rows[1]) if -delta(risk) >= .02 else ""
        if threat:
            facts.append(("风险", b + threat))
        if loss and abs(delta(loss)) >= 1:
            facts.append(("铳损", f"放铳均损 {delta(loss):+.0f} 点"))

    if safer:
        safety()
    if focus == "路线":
        rates(_ROUTES[route], _ROUTES[route] + "和牌概率", route_pairs[route])
    if faster and not safer and delta(win) <= 0:
        facts.append(("和率", f"和率贡献 {parts['attack_eff']:+.0f} 点"))
    if richer and not faster:
        payout()
    rates("和率", "和牌率", win)
    if faster or not richer:
        payout()
    if parts.get("attack_val", 0) >= 100:
        facts.append(("打点", f"打点贡献 {parts['attack_val']:+.0f} 点"))
    if not safer:
        safety()
    if route and focus != "路线":
        rates(_ROUTES[route], _ROUTES[route] + "和牌概率", route_pairs[route])
    if complete:
        if abs(offense) >= 1:
            facts.append(("进攻", f"进攻期望 {offense:+.0f} 点"))
        for key, label in zip(_COMPONENTS, ("和率", "打点", "避铳", "铳损")):
            if abs(parts[key]) >= 100 and not any(text.startswith(label + "贡献") for _, text in facts):
                facts.append((label, f"{label}贡献 {parts[key]:+.0f} 点"))

    gap = abs(delta(pt))
    close = pt and gap <= EXCELLENT_MAX_PT + 1e-12 and min(pt) >= -EXCELLENT_MAX_PT - 1e-12
    suffix = f"{gap:.3f} pt" if gap == 0 or gap >= .0005 else "不足 0.001 pt"
    lead = f"{a}相比{b}"
    if close:
        lean = []
        for sign, label in ((1, a), (-1, b)):
            for metric, diff, threshold in (("防守", -delta(risk), .005), ("打点", delta(value), 100),
                                            ("和率", delta(win), .003)):
                if sign * diff >= threshold:
                    lean.append(label + "略偏" + metric)
                    break
        contrast = "，".join(lean) + "，" if len(lean) == 2 else ""
        difference = suffix if suffix.startswith("不足") else "仅 " + suffix
        lead = f"两手都可行，差距{difference}，{contrast}{lead}"
    elif pt:
        lead += f"（相差 {suffix}）"
    return dict(lead=lead, focus=focus, facts=facts, close=bool(close), components=parts,
                attack=offense if complete else None, defense=defense if complete else None)
