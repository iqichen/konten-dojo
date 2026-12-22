"""Immediate teaching feedback for a completed decision. No lookahead or extra rollouts."""

from backend.analysis.intent_analyzer import compute_discard_ukeire
from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.live_calls import call_feedback
from backend.teaching.discard_explanation import explain_discard
from backend.ai.satori_engine import (TILE_CN, display_weight, grade_q, mjai_to_deaka,
                                      riichienv_action_to_satori_idx, tile136_to_mjai)

_CUTS = {"dahai", "reach"}
_CALLS = {"none", "chi", "pon", "daiminkan"}
_NAMES = {"none": "过", "chi": "吃", "pon": "碰", "daiminkan": "大明杠", "ankan": "暗杠",
          "kakan": "加杠", "hora": "和牌", "ryukyoku": "九种九牌", "reach": "立直", "dahai": "切"}


def _candidate(c, legal, chosen=None):
    """Match a policy action to a legal action, keeping the exact tiles spent by the player."""
    mj = c["mjai"]
    kind, idx = mj["type"], c["idx"]
    if kind not in _NAMES:
        return None
    pai, used = mj.get("pai"), []
    if kind == "reach":
        if pai not in TILE_CN:
            return None
    else:
        choices = [a for a in legal if riichienv_action_to_satori_idx(a) == idx]
        if not choices:
            return None
        if chosen is not None:
            act = chosen
        else:
            act = next((a for a in choices
                        if sorted(tile136_to_mjai(t) for t in a.consume_tiles) == sorted(mj.get("consumed", []))
                        and (not pai or a.tile is None or tile136_to_mjai(a.tile) == pai)), None)
            if act is None:
                if len(choices) > 1:
                    return None
                act = choices[0]
        if kind in _CALLS - {"none"} or kind in ("ankan", "kakan"):
            used = [tile136_to_mjai(t) for t in act.consume_tiles]
        if kind not in ("none", "ryukyoku", "hora") and act.tile is not None:
            pai = tile136_to_mjai(act.tile)
    label = _NAMES[kind] + TILE_CN.get(pai, "")
    if kind == "chi":
        label = "吃" + "".join(TILE_CN[mjai_to_deaka(t)][0]
                              for t in sorted([pai, *used])) + TILE_CN[pai][-1]
    return dict(mjai_type=kind, pai=pai, consumed=used, label=label)


def _cut(view, first, other, evidence=None):
    a, b = first["pai"], other["pai"]
    if a not in view["human_hand"] or b not in view["human_hand"]:
        return None
    c = explain_discard(view, a, b, evidence=evidence, ai_reach=first["mjai_type"] == "reach",
                        user_reach=other["mjai_type"] == "reach", details=False)
    for move, side in ((first, "ai"), (other, "user")):
        for key in ("shanten", "ukeire"):
            move[key] = c[f"{side}_{key}"]
    return c["explanation"]


def _explain(view, first, other, pick):
    kinds = {first["mjai_type"], other["mjai_type"]}
    if kinds <= _CALLS:
        note = call_feedback(view, first, other, pick)
        if note:
            return note
    if "hora" in kinds and pick["mjai_type"] != "hora":
        if view["last_actor"] != 0:
            cost = "立直后过和，本局只能靠自摸。" if view["riichi_declared"][0] else "过和会造成同巡振听，暂时不能荣和。"
            return "和牌取舍", "这张原本可以荣和。" + cost, "", None
        return "和牌取舍", "这手可以直接自摸。继续打就要重新承担放铳和没能和牌的风险。", "", None
    if kinds & {"ankan", "kakan", "daiminkan"}:
        return "鸣牌取舍", "开杠能补摸一张岭上牌，也可能给别家翻出新宝牌。", "", None
    return None


def _win_comparison(observation, legal, chosen, mine, compare):
    if observation is None or 43 not in (mine["idx"], compare["idx"]):
        return None
    other = compare if mine["idx"] == 43 else mine
    if other["idx"] != 45 and not 0 <= other["idx"] < 37:
        return None
    from backend.teaching.win_lesson import lesson
    by_slot = {riichienv_action_to_satori_idx(a): a for a in reversed(legal)}
    alternative = chosen if other is mine else by_slot[other["idx"]]
    return lesson(observation, by_slot[43], alternative)


def live_feedback(history, seat, turn, legal, chosen, candidates, *, declared=False,
                  observation=None):
    """history is a pre-action public_history prefix. A riichi choice spans two UI actions."""
    idx = riichienv_action_to_satori_idx(chosen) + (100 if declared else 0)
    if len(candidates) < 2:
        return None
    best = candidates[0]
    mine = next((c for c in candidates if c["idx"] == idx), None)
    if mine is None or (mine["idx"] == 43 and (best is mine or observation is None)):
        return None
    agreed = best is mine
    compare = candidates[1] if agreed else best
    if agreed and mine["mjai"]["type"] in _CUTS:
        # Match the puzzle's default contrast, including declaration on the same tile.
        cuts = [c for c in candidates[1:] if c["mjai"]["type"] in _CUTS and c["mjai"].get("pai")]
        if cuts:
            compare = next((c for c in cuts if c["mjai"]["pai"] == mine["mjai"].get("pai")
                            and c["mjai"]["type"] != mine["mjai"]["type"]), cuts[0])
    if observation is not None and not declared and agreed:
        compare = next((c for c in candidates if c["idx"] == 43), compare)
    pick = _candidate(mine, legal, chosen)
    alt = _candidate(compare, legal)
    if not pick or not alt:
        return None
    first, other = (pick, alt) if agreed else (alt, pick)
    view = rotate_kyoku_state(reconstruct_kyoku_state(history), seat)
    result = None
    if not declared and observation is not None and observation.player_id == seat:
        result = _win_comparison(observation, legal, chosen, mine, compare)
    theme, points = "", []
    defensive_ok = False
    if {first["mjai_type"], other["mjai_type"]} <= _CUTS:
        exp = _cut(view, first, other, (best, compare if agreed else mine))
        if not exp:
            return None
        result = exp["topic"], exp["tip"]["lead"], exp["tip"]["follow"], exp["diagram"]
        theme, points = exp.get("theme", ""), exp.get("points", [])
        defense = exp["public"]["defense"]
        defensive_ok = (not agreed and pick["mjai_type"] == "dahai"
                        and defense["threats"] == defense["user_safe"] != defense["ai_safe"])
    elif not result and mine["idx"] != 43:
        result = _explain(view, first, other, pick)
    if not result:
        result = ("行动取舍", f"这巡优先考虑{first['label']}。", "", None)
    topic, line, plan, diagram = result
    if pick["mjai_type"] in _CALLS and view["last_actor"] in (1, 2, 3):
        for move in (pick, alt):
            if move["mjai_type"] == "none" and view["last_tile"] in TILE_CN:
                move["label"] = "过" + TILE_CN[view["last_tile"]]
                move["pai"] = view["last_tile"]
    loss, grade = grade_q(best.get("q"), mine.get("q"))
    alt_loss, _ = grade_q(best.get("q"), compare.get("q"))
    if loss is None or alt_loss is None:
        return None
    pick["score"] = 100 * display_weight(loss)
    alt["score"] = 100 * display_weight(alt_loss)
    for move, candidate in ((pick, mine), (alt, compare)):
        if move["mjai_type"] in _CUTS and "shanten" not in move:
            move.update(compute_discard_ukeire(view, move["pai"]))
        move.update(action_idx=candidate["idx"], q=candidate["q"],
                    disp_prob=candidate.get("prob"), components=candidate.get("components"),
                    attribution_available=candidate.get("attribution_available", False),
                    p_deal_in_now=candidate.get("p_deal_in_now"),
                    shanten=move.get("shanten"), ukeire=move.get("ukeire"),
                    grade=grade_q(best["q"], candidate["q"])[1],
                    defensive_ok=move is pick and defensive_ok)
    return dict(turn=turn, topic=topic, grade=grade, agreed=agreed, pick=pick, other=alt,
                defensive_ok=defensive_ok, text=line, plan=plan, theme=theme, points=points,
                diagram=diagram, dora=view["dora_tiles"])

