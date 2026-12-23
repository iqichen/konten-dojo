"""Calibrated UI deltas are available only with the outcome head."""
from copy import deepcopy
import math
from numbers import Real

from .satori_actions import decode_actions
from .satori_identity import MODEL_TAG

DISP_TEMP = 0.85
Q_BEST_MAX = 0.25
Q_BAD_MIN = 1.25


EXCELLENT_MAX_PT = .020
BAD_MIN_PT = .090
PT_TO_DELTA_Q = 17.76328491467708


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


def normalize_decision(analysis):
    if analysis is None:
        return None
    rows = decode_actions(analysis)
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
                   ledger_vs_best=row.get("ledger_vs_best"), attribution_available=False)
        row["p_win"] = (row["attack"] or {}).get("total_win_prob")
    best = rows[0]
    if best["q_loss"] not in (None, 0.):
        raise ValueError("Best action must have zero relative loss")
    return dict(model_tag=MODEL_TAG, metadata=deepcopy(analysis.get("metadata", {})),
                policy=deepcopy(analysis.get("policy")), actions=rows, candidates=rows,
                top=rows[:5], num_legal=len(rows), best_q=0., chosen_q=best["q"],
                greedy_idx=best["idx"], chosen_idx=best["idx"], mjai=best["mjai"],
                best_action_id=best["action_id"], chosen_action_id=best["action_id"],
                chosen=best, kan_tile_idx=None,
                value_dist=deepcopy(analysis.get("value_dist")),
                opponent_threats=deepcopy(analysis.get("opponent_threats")),
                defense=deepcopy(analysis.get("defense")), model_axes=best["model_axes"],
                ledger_vs_best=deepcopy(analysis.get("ledger_vs_best")))
