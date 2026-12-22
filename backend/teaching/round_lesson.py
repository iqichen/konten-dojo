"""One optional observation in the existing settlement, never a live prompt."""
from dataclasses import dataclass

from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.call_lesson import explain_call
from backend.engine.seat_history import public_history
from backend.teaching.discard_explanation import explain_discard
from backend.ai.satori_engine import Q_BAD_MIN, riichienv_action_to_satori_idx, tile136_to_mjai

_SEATS = ("自家", "下家", "对家", "上家")


@dataclass(frozen=True)
class Moment:
    end: int  # Exclusive event offset relative to start_kyoku, before the action.
    turn: int
    pick: dict
    other: dict
    agreed: bool
    loss: float


def _option(act, idx):
    if 0 <= idx <= 36:
        return dict(mjai_type="dahai", pai=tile136_to_mjai(act.tile))
    if idx == 45:
        return dict(mjai_type="none")
    if 38 <= idx <= 41:
        return dict(mjai_type="pon" if idx == 41 else "chi", pai=tile136_to_mjai(act.tile),
                    consumed=sorted(tile136_to_mjai(t) for t in act.consume_tiles))


def record_choice(end, turn, legal, chosen, res):
    """Only compare actual legal actions. Keep red fives even when model indices alias."""
    idx = riichienv_action_to_satori_idx(chosen)
    pick = _option(chosen, idx)
    if not pick or res.get("num_legal", 0) <= 1 or not res["mask"][idx]:
        return None
    best = res["greedy_idx"]
    agreed = idx == best
    alt = next((c["idx"] for c in res["candidates"] if c["idx"] != idx), None) if agreed else best
    if alt is None:
        return None
    # Do not invent a specific combination when an action index is ambiguous.
    options = [_option(a, alt) for a in legal if riichienv_action_to_satori_idx(a) == alt]
    if not options or not options[0] or any(o != options[0] for o in options):
        return None
    other = options[0]
    for move, slot in ((pick, idx), (other, alt)):
        if move["mjai_type"] == "dahai":
            score = next((c for c in res["candidates"] if c["idx"] == slot), {})
            move.update({k: score[k] for k in ("components", "p_deal_in_now", "attribution_available") if k in score})
    kinds = {pick["mjai_type"], other["mjai_type"]}
    if kinds not in ({"dahai"}, {"none", "chi"}, {"none", "pon"}):
        return None
    return Moment(end, turn, pick, other, agreed, max(0., res["best_q"] - float(res["q_all"][idx])))


def _discard(view, moment):
    a, b = moment.pick["pai"], moment.other["pai"]
    if a == b or any(t not in view["human_hand"] for t in (a, b)):
        return None
    first, second = (moment.pick, moment.other) if moment.agreed else (moment.other, moment.pick)
    exp = explain_discard(view, first["pai"], second["pai"], details=False,
                          evidence=(first, second))["explanation"]
    priority = {"南四顺位": 5, "押退判断": 5, "立直抉择": 5, "听口取舍": 5,
                "做役路线": 4, "手牌路线": 3}.get(exp["topic"])
    if priority:
        tip = exp["tip"]
        return priority, dict(turn=moment.turn, tile=a, text=tip["lead"] + tip["follow"])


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
    return 2, dict(source=source, tile=call["pai"], action=action, text=line)


def round_lesson(events, seat, moments):
    """Use only pre-decision public information, including for successful plays."""
    best, rank = None, ()
    # Bound work at settlement, while keeping room for good plays later in the hand.
    for m in sorted(moments, key=lambda m: (m.loss >= Q_BAD_MIN, m.end), reverse=True)[:6]:
        if not 0 < m.end <= len(events):
            continue
        history = public_history(events[:m.end], seat)
        view = rotate_kyoku_state(reconstruct_kyoku_state(history), seat)
        if view["riichi_declared"][0]:
            continue
        result = _discard(view, m) if m.pick["mjai_type"] == "dahai" else _call(view, m)
        if result:
            priority, note = result
            key = (priority, m.loss >= Q_BAD_MIN, m.loss)
            if key > rank:
                best, rank = note, key
    return best

