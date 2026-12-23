"""One optional observation in the existing settlement, never a live prompt."""
from dataclasses import dataclass

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.call_lesson import explain_call
from backend.engine.seat_history import public_history
from backend.teaching.discard_explanation import explain_discard
from backend.ai.satori_scoring import grade_q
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


def record_choice(end, turn, mine, res):
    if len(res["actions"]) < 2:
        return None
    agreed = mine["action_id"] == res["best_action_id"]
    other = next((a for a in res["actions"] if a["action_id"] != mine["action_id"]
                  and (a["mjai_type"], a.get("pai")) != (mine["mjai_type"], mine.get("pai"))), None)
    if not other or (not agreed and other["action_id"] != res["best_action_id"]):
        return None
    kinds = {mine["mjai_type"], other["mjai_type"]}
    if not (kinds <= {"reach", "dahai"} or kinds in ({"none", "chi"}, {"none", "pon"})):
        return None
    return Moment(end, turn, mine, other, agreed, mine["q_loss"])


def _discard(view, moment):
    a, b = moment.pick["pai"], moment.other["pai"]
    if any(t not in view["human_hand"] for t in (a, b)):
        return None
    first, second = (moment.pick, moment.other) if moment.agreed else (moment.other, moment.pick)
    shapes = {}
    evidence = [build_teaching_axes(view, r, {}, shapes) for r in (first, second)]
    exp = explain_discard(view, first["pai"], second["pai"], details=False,
                          ai_reach=first["mjai_type"] == "reach", user_reach=second["mjai_type"] == "reach",
                          evidence=evidence)["explanation"]
    priority = {"南四顺位": 5, "押退判断": 5, "立直抉择": 5, "听口取舍": 5,
                "做役路线": 4, "手牌路线": 3}.get(exp["topic"])
    if priority:
        tip = exp["tip"]
        return priority, dict(turn=moment.turn, tile=a, text=tip["lead"] + tip["follow"],
                              **evidence[0 if moment.agreed else 1])


def _call(view, moment):
    if view["last_actor"] not in (1, 2, 3):
        return None
    passed = moment.pick["mjai_type"] == "none"
    call = moment.other if passed else moment.pick
    result = explain_call(view, moment.pick, moment.other)
    if not result:
        return None
    route = result["diagram"]["rows"][int(passed)]["note"]
    if passed and moment.agreed and route in ("没有更接近听牌", "反而离听牌更远"):
        return None
    action = {"none": "你选跳过", "chi": "你选吃", "pon": "你选碰"}[moment.pick["mjai_type"]]
    source = _SEATS[view["last_actor"]]
    tip = result["tip"]
    line = tip["lead"] + tip["follow"]
    if view["melds"][0] and not any(view["riichi_declared"]):
        line = tip["follow"] if passed else tip["lead"]
    return 2, dict(source=source, tile=call["pai"], action=action, text=line,
                   **build_teaching_axes(view, moment.pick, {}))


def round_lesson(events, seat, moments):
    """Use only pre-decision public information, including for successful plays."""
    best, rank = None, ()
    # Bound work at settlement, while keeping room for good plays later in the hand.
    for m in sorted(moments, key=lambda m: (grade_q(0, -m.loss, m.pick.get("relative_pt"))[1] == "bad", m.end), reverse=True)[:6]:
        if not 0 < m.end <= len(events):
            continue
        history = public_history(events[:m.end], seat)
        view = rotate_kyoku_state(reconstruct_kyoku_state(history), seat)
        if view["riichi_declared"][0]:
            continue
        result = _discard(view, m) if m.pick["mjai_type"] in ("dahai", "reach") else _call(view, m)
        if result:
            priority, note = result
            key = (priority, grade_q(0, -m.loss, m.pick.get("relative_pt"))[1] == "bad", m.loss)
            if key > rank:
                best, rank = note, key
    return best

