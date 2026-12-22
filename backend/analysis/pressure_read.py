"""Compare public genbutsu coverage against actual progress and dora cost."""

from math import isfinite
from sys import float_info

from backend.ai.satori_engine import TILE_CN, mjai_to_deaka
from backend.analysis.public_context import opponent_threats, safe_tiles

_SEATS = ("自家", "下家", "对家", "上家")


def distance(shanten):
    return "听牌" if shanten == 0 else "一两三四五六七八"[shanten - 1] + "向听"


def model_evidence(c, evidence):
    """Validate both model rows once, without treating missing scores as zero."""
    def number(x):
        return type(x) in (int, float) and isfinite(x)

    gap, estimate, gains = None, "", {}
    if not evidence or len(evidence) != 2 or any(o.get("attribution_available") is False for o in evidence):
        return gap, estimate, gains
    x, y = (o.get("p_deal_in_now") for o in evidence)
    if all(number(p) and 0 <= p <= 1 for p in (x, y)):
        gap = y - x
        if abs(gap) >= .02 - float_info.epsilon:
            a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
            estimate = f"预计即铳率：切{a}约 {x:.1%}，切{b}约 {y:.1%}"
    left, right = (o.get("components") for o in evidence)
    keys = ("speed", "shape", "value", "risk", "residual")
    if all(isinstance(row, dict) and all(number(row.get(k)) for k in keys) for row in (left, right)):
        gains = {k: left[k] - right[k] for k in keys}
    return gap, estimate, gains


def pressure_read(view, c, evidence):
    """Keep both coverage and probability differences in recommendation order."""
    riichi, opened = opponent_threats(view)
    threats = riichi + opened
    tiles = {i: safe_tiles(view, i) for i in threats}
    r_ai, r_user = ({i for i in riichi if mjai_to_deaka(c[s+"_pai"]) in tiles[i]}
                    for s in ("ai", "user"))
    o_ai, o_user = ({i for i in opened if mjai_to_deaka(c[s+"_pai"]) in tiles[i]}
                    for s in ("ai", "user"))

    def describe(seats):
        return "、".join(_SEATS[i] + ("立直" if i in riichi else "副露") for i in sorted(seats))

    gap, estimate, gains = model_evidence(c, evidence)
    dominant = bool(gains) and gains["risk"] >= 1.5 and gains["risk"] > max(
        gains["speed"], gains["shape"], gains["value"])
    safer = (gap is not None and gap >= .04 - float_info.epsilon) or (dominant and (gap is None or gap >= 0))
    riskier = gap is not None and gap <= -.04 + float_info.epsilon

    # Unconditional genbutsu defense applies to riichi threats; open-meld genbutsu
    # activates only when model risk evidence confirms defense drove the choice.
    active_threats = threats if safer else riichi
    ai = (r_ai | o_ai) if safer else r_ai
    user = (r_user | o_user) if safer else r_user
    return dict(target=describe(threats), cover=describe(ai - user) if len(ai) > len(user) else "",
                exposed=describe(set(active_threats) - ai),
                alternative="、".join(_SEATS[i] for i in sorted(r_user - r_ai)),
                safer=safer, riskier=riskier, estimate=estimate, gains=gains)
