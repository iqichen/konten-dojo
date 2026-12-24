"""Calibrated UI deltas are available only with the outcome head."""
from copy import deepcopy
import math
from numbers import Real

from backend.analysis.opponent_pressure import estimate_opponent_pressure, seat_riichi
from .satori_actions import TILE_NAMES_37, _decode_actions, copy_payload, mjai_to_deaka
from .satori_identity import MODEL_TAG

DISP_TEMP = 0.85
Q_BEST_MAX = 0.25
Q_BAD_MIN = 1.25


EXCELLENT_MAX_PT = .014
BAD_MIN_PT = .070
PT_TO_DELTA_Q = 17.76328491467708


def decision_eligible(rows, choice, trigger):
    if len(rows) <= 1:
        return False
    if trigger == "dahai" and choice["idx"] == 43 and choice["action_id"] == rows[0]["action_id"]:
        passed = next((a for a in rows if a["idx"] == 45), None)
        if passed is not None:
            pt = passed.get("relative_pt")
            gap = -pt if pt is not None else (choice["q"] - passed["q"]) / PT_TO_DELTA_Q
            return gap <= EXCELLENT_MAX_PT
    return True


def weighted_loss(loss, weight):
    return min(loss, 2.2) * weight


def grade_q(best_q, chosen_q, relative_pt=None):
    """Return display loss in Q units, but classify C moves before conversion."""
    if relative_pt is not None:
        if isinstance(relative_pt, bool) or not isinstance(relative_pt, Real) or not math.isfinite(relative_pt):
            return None, ""
        loss = max(0., -float(relative_pt))
        return loss * PT_TO_DELTA_Q, ("ok" if loss <= EXCELLENT_MAX_PT else
                                      "bad" if loss >= BAD_MIN_PT else "mid")
    if not all(isinstance(q, Real) and not isinstance(q, bool) and math.isfinite(q)
               for q in (best_q, chosen_q)):
        return None, ""
    loss = max(0., float(best_q) - float(chosen_q))
    return loss, "ok" if loss <= Q_BEST_MAX else "bad" if loss >= Q_BAD_MIN else "mid"


def display_weight(loss):
    return math.exp(-loss / DISP_TEMP)


def decision_loss(action):
    if action.get("relative_pt") is not None:
        return grade_q(0., None, action["relative_pt"])[0]
    delta = action.get("equiv_delta_q")
    if delta is None:
        return grade_q(0., action.get("q"))[0]
    if not math.isfinite(delta) or delta < 0:
        raise ValueError("Invalid calibrated policy loss")
    return float(delta)


def build_table_danger(decision, riichi_declared=None, hand_tiles=None, board=None):
    """Summarize native defense in POV order, using all rows for seat pressure."""
    defense = (decision or {}).get("defense")
    threats = (decision or {}).get("opponent_threats")
    if not defense or not threats or len(threats) != 3:
        return None

    seats = [None]
    flags = (board or {}).get("riichi_declared")
    for j, th in enumerate(threats):
        s = j + 1
        mass = sum(row["opponents"][j]["deal_in_prob"] for row in defense)
        riichi = seat_riichi(s, riichi_declared, flags)
        pressure = estimate_opponent_pressure(board, s, mass, riichi=riichi)
        top5 = (th.get("top5") or [])[:5]
        seats.append(dict(
            seat=s, relative=th.get("relative"), riichi=riichi, **pressure,
            top5=top5,
            mean_loss=round(th.get("mean_cond_loss_points") or 0),
            mangan_prob=round(float(th.get("mangan_plus_prob") or 0), 3),
            mangan_threat=bool(th.get("mangan_threat")),
            top3=[dict(pai=t["pai"], p=round(float(t["deal_in_prob"]), 4))
                  for t in top5[:3] if (t.get("deal_in_prob") or 0) >= .005],
        ))

    rows = {row.get("pai") or TILE_NAMES_37[row.get("tile", i)]: row
            for i, row in enumerate(defense)}
    tiles = {}
    for pai in rows if hand_tiles is None else dict.fromkeys(hand_tiles):
        row = rows.get(pai) or rows.get(mjai_to_deaka(pai))
        if not row:
            continue
        p = row.get("calibrated_deal_in_prob", row.get("joint_deal_in_prob", 0.))
        if p is None or p < .03:
            continue
        opponents = [dict(relative=o["relative"], p=round(float(o["deal_in_prob"]), 4),
                          loss=round(float(o.get("cond_loss_points") or 0)))
                     for o in row["opponents"] if o["deal_in_prob"] >= .005]
        opponents.sort(key=lambda o: o["p"], reverse=True)
        tiles[pai] = dict(p=round(float(p), 4), opponents=opponents,
                          tier="max" if p >= .15 else "hi" if p >= .08 else "mid")
    return dict(seats=seats, tiles=tiles)


def normalize_decision(analysis):
    return _normalize_decision(analysis, deepcopy)


def normalize_puzzle_decision(analysis, *, owned=False):
    """Only transfer metadata from a freshly decoded, single-use native result."""
    return _normalize_decision(analysis, copy_payload, owned=owned)


def _normalize_decision(analysis, clone, *, owned=False):
    if analysis is None:
        return None
    rows = _decode_actions(analysis, clone)
    if not rows:
        return None
    for row in rows:
        loss = decision_loss(row)
        p = float(row["prob"])
        if not 0 <= p <= 1:
            raise ValueError("Invalid actor probability")
        d = row.get("defense") or {}
        joint = d.get("joint_deal_in_prob")
        immediate = d.get("calibrated_deal_in_prob", joint)
        if immediate is not None and not 0 <= immediate <= 1:
            raise ValueError("Invalid immediate risk")
        conditional = d["joint_expected_loss"] / joint if joint and "joint_expected_loss" in d else None
        # prob is the historical dojo percentage. policy_prob and risk are fractions.
        row.update(q=None if loss is None else -loss, q_loss=loss, policy_prob=p,
                   prob=100 * p, relative_pt=row.get("relative_pt"), p_deal_in_now=immediate,
                   conditional_loss=conditional, opponents=d.get("opponents", []),
                   attack=row.get("attack"), model_axes=row.get("model_axes"),
                   ledger_vs_best=row.get("ledger_vs_best"))
        row["p_win"] = (row["attack"] or {}).get("total_win_prob")
    best = rows[0]
    if best["q_loss"] not in (None, 0.):
        raise ValueError("Best action must have zero relative loss")
    # analyze() allocates these trees per decision. Actions above already own
    # separate copies of the table entries, moves and ledgers they reference.
    def field(name, default=None):
        value = analysis.get(name, default)
        return value if owned else clone(value)

    return dict(model_tag=MODEL_TAG, metadata=field("metadata", {}),
                policy=field("policy"), actions=rows, candidates=rows,
                top=rows[:5], num_legal=len(rows), best_q=0., chosen_q=best["q"],
                greedy_idx=best["idx"], chosen_idx=best["idx"], mjai=best["mjai"],
                best_action_id=best["action_id"], chosen_action_id=best["action_id"],
                chosen=best, kan_tile_idx=None,
                value_dist=field("value_dist"),
                opponent_threats=field("opponent_threats"),
                defense=field("defense"), model_axes=best["model_axes"],
                ledger_vs_best=field("ledger_vs_best"))
