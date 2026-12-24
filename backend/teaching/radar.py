"""Shared, action-local teaching evidence. All rates are fractions."""
from math import isfinite

from backend.engine.board_utils import no_yaku_waits
from backend.analysis.intent_analyzer import compute_discard_ukeire, compute_discard_comparison


def _score(value):
    if not isinstance(value, (int, float)) or not isfinite(value):
        return None
    return round(max(0., min(100., value)), 2)


def build_teaching_axes(board, action, previews, shape_cache=None):
    """Fixed rule scales: one shanten band is 15 points. Shape measures live
    breadth and, at one shanten, the weighted wait after reaching tenpai.
    No per-menu rescaling, so changing the comparison cannot move a spoke.
    """
    mj = action.get("mjai", {})
    pai = action.get("pai") or mj.get("pai")
    cut = (action.get("mjai_type") or mj.get("type")) in ("dahai", "reach", "reach_dahai")
    waits = missing = []
    speed = shape = kinds = sh = count = average = None
    if cut and shape_cache is not None and pai in shape_cache:
        speed, shape, kinds, sh, count, average, waits, missing = shape_cache[pai]
    elif cut and pai in board.get("human_hand", ()):
        info = (previews or {}).get(pai, {})
        if "ukeire_kinds" not in info:
            info = compute_discard_ukeire(board, pai, include_waits=True)
        waits = info.get("waits", [])
        missing = info.get("no_yaku_waits")
        if missing is None:
            missing = no_yaku_waits(board, waits, pai)
        sh, count, kinds = info["shanten"], info["ukeire"], info["ukeire_kinds"]
        speed = _score(85 - 15 * sh + 15 * min(1., count / (8 * (sh + 1))))
        shape = 100 * min(1., kinds / (2 + 4 * sh))
        if sh == 1 and count:
            comp = compute_discard_comparison(board, pai, pai).get("tenpai_compare")
            if comp:
                average = comp["ai_avg_waits"]
                shape = .5 * shape + 50 * min(1., average / 8)
        shape = _score(shape)
        if shape_cache is not None:
            shape_cache[pai] = speed, shape, kinds, sh, count, average, waits, missing
    defense = action.get("defense") or {}
    risk = action.get("p_deal_in_now", defense.get("p_deal_in_now"))
    model = action.get("model_axes") or {}
    axes = dict(speed=speed, shape=shape)
    for key, source in (("win", "win_chance"), ("value", "hand_value"),
                        ("safety", "deal_in_safety"), ("control", "loss_control")):
        axes[key] = _score(model.get(source, {}).get("score"))
    if risk is None:
        axes["safety"] = axes["control"] = None
    return dict(action_id=action["action_id"], action_idx=action["action_idx"], radar_v=3,
                axes=axes, teaching_axes=axes, p_deal_in_now=risk, ukeire_kinds=kinds,
                shanten=sh, ukeire=count, avg_tenpai_waits=average,
                waits=waits, no_yaku_waits=missing,
                wait_count=count if sh == 0 else None, relative_pt=action.get("relative_pt"),
                conditional_loss=action.get("conditional_loss", defense.get("conditional_loss")),
                opponents=action.get("opponents", defense.get("opponents", [])),
                attack=action.get("attack"), ledger_vs_best=action.get("ledger_vs_best"))
