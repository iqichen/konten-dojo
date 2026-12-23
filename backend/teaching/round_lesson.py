"""One optional observation in the existing settlement, never a live prompt."""
from dataclasses import dataclass

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.call_lesson import explain_call
from backend.engine.seat_history import public_history
from backend.teaching.discard_explanation import explain_discard
from backend.ai.satori_scoring import grade_q, PT_TO_DELTA_Q
from backend.ai.satori_identity import MODEL_TAG
from backend.teaching.live_calls import call_feedback
from backend.teaching.radar import build_teaching_axes

_SEATS = ("自家", "下家", "对家", "上家")


@dataclass(frozen=True)
class Moment:
    end: int  # Exclusive event offset relative to start_kyoku, before the action.
    turn: int
    pick: dict
    other: dict
    agreed: bool
    loss: float
    feedback: dict | None = None


def record_choice(end, turn, mine, res, feedback=None):
    if len(res["actions"]) < 2:
        return None
    agreed = mine["action_id"] == res["best_action_id"]
    if feedback and feedback["other"]["action_id"] != mine["action_id"]:
        return Moment(end, turn, feedback["pick"], feedback["other"], agreed,
                      mine.get("q_loss") or 0., feedback)
    other = next((a for a in res["actions"] if a["action_id"] != mine["action_id"]
                  and (a["mjai_type"], a.get("pai")) != (mine["mjai_type"], mine.get("pai"))), None)
    if not other or (not agreed and other["action_id"] != res["best_action_id"]):
        return None
    kinds = {mine["mjai_type"], other["mjai_type"]}
    if not (kinds <= {"reach", "dahai"} or kinds in ({"none", "chi"}, {"none", "pon"})):
        return None
    return Moment(end, turn, mine, other, agreed, mine.get("q_loss") or 0.)


def _rank(moment):
    pt = moment.pick.get("relative_pt")
    loss = max(0., -pt) if pt is not None else moment.loss / PT_TO_DELTA_Q
    grade = grade_q(0, -moment.loss, pt)[1]
    other = moment.other.get("relative_pt")
    margin = max(0., -other) if moment.agreed and other is not None else 0.
    # Within each error band keep the largest loss. For praise prefer a
    # correct decision with a costly alternative over a near tie.
    return ({"bad": 3, "mid": 2}.get(grade, 1), loss if grade != "ok" else margin)


def _sides(moment, pick, other):
    # Keep the best action factual even when the table compares actual against other.
    return dict(best=pick if moment.agreed else other, actual=pick, other=other, pick=pick,
                agreed=moment.agreed, model_tag=MODEL_TAG, turn=moment.turn, event_end=moment.end,
                grade=grade_q(0, -moment.loss, pick.get("relative_pt"))[1])


def _move(view, row, shapes):
    move = {k: row[k] for k in ("pai", "mjai_type", "consumed", "native_mjai", "label") if k in row}
    move.setdefault("consumed", [])
    move.update(build_teaching_axes(view, row, {}, shapes))
    return move


def _discard(view, moment):
    a, b = moment.pick["pai"], moment.other["pai"]
    if any(t not in view["human_hand"] for t in (a, b)):
        return None
    first, second = (moment.pick, moment.other) if moment.agreed else (moment.other, moment.pick)
    shapes = {}
    evidence = [_move(view, r, shapes) for r in (first, second)]
    exp = explain_discard(view, first["pai"], second["pai"], details=False,
                          ai_reach=first["mjai_type"] == "reach", user_reach=second["mjai_type"] == "reach",
                          evidence=evidence)["explanation"]
    priority = {"南四顺位": 5, "押退判断": 5, "立直抉择": 5, "听口取舍": 5,
                "做役路线": 4, "手牌路线": 3}.get(exp["topic"], 2)
    tip = exp["tip"]
    pick, other = evidence if moment.agreed else evidence[::-1]
    return priority, dict(tile=a, text=tip["lead"] + tip["follow"], topic=exp["topic"],
                          native_comparison=exp.get("native_comparison"),
                          **pick, **_sides(moment, pick, other))


def _call(view, moment):
    if view["last_actor"] not in (1, 2, 3):
        return None
    passed = moment.pick["mjai_type"] == "none"
    call = moment.other if passed else moment.pick
    pick, other = (_move(view, row, {}) for row in (moment.pick, moment.other))
    sides = _sides(moment, pick, other)
    source = _SEATS[view["last_actor"]]
    action = {"none": "你选跳过", "chi": "你选吃", "pon": "你选碰"}[moment.pick["mjai_type"]]
    if pick.get("attack") and other.get("attack"):
        lesson = call_feedback(view, sides["best"], other if moment.agreed else pick, pick)
        if lesson:
            return 3, dict(source=source, tile=call["pai"], action=action, text=lesson[1]+lesson[2],
                           **pick, **sides)
    result = explain_call(view, moment.pick, moment.other)
    if not result:
        return None
    route = result["diagram"]["rows"][int(passed)]["note"]
    if passed and moment.agreed and route in ("没有更接近听牌", "反而离听牌更远"):
        return None
    tip = result["tip"]
    line = tip["lead"] + tip["follow"]
    if view["melds"][0] and not any(view["riichi_declared"]):
        line = tip["follow"] if passed else tip["lead"]
    return 2, dict(source=source, tile=call["pai"], action=action, text=line,
                   **pick, **sides)


def round_lesson(events, seat, moments):
    """Use only pre-decision public information, including for successful plays."""
    best, rank = None, ()
    for m in sorted(moments, key=_rank, reverse=True):
        if not 0 < m.end <= len(events):
            continue
        score = _rank(m)
        if rank and score < rank[:2]:
            break
        if m.feedback:
            note = dict(m.feedback)
            note.update(_sides(m, m.pick, m.other))
            note.update(tile=m.pick.get("pai"), teaching_axes=m.pick.get("teaching_axes"),
                        action_id=m.pick["action_id"])
            priority = 5 if note.get("topic") in ("押退判断", "立直抉择", "和牌取舍", "南四顺位") else 3
            if (*score, priority) > rank:
                best, rank = note, (*score, priority)
            continue
        history = public_history(events[:m.end], seat)
        view = rotate_kyoku_state(reconstruct_kyoku_state(history), seat)
        if view["riichi_declared"][0]:
            continue
        result = _discard(view, m) if m.pick["mjai_type"] in ("dahai", "reach") else _call(view, m)
        if result:
            priority, note = result
            key = (*score, priority)
            if key > rank:
                best, rank = note, key
    return best

