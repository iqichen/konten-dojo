"""Immediate teaching feedback for a completed decision. No lookahead or extra rollouts."""

from backend.analysis.intent_analyzer import compute_discard_ukeire
from backend.engine.board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from backend.teaching.live_calls import call_feedback
from backend.teaching.discard_explanation import explain_discard
from backend.ai.satori_engine import TILE_CN, display_weight, grade_q, mjai_to_deaka, resolve_legal, MODEL_TAG
from backend.ai.satori_actions import selected_row, cut_key, menu_label
from backend.teaching.radar import build_teaching_axes

_CUTS = {"dahai", "reach"}
_CALLS = {"none", "chi", "pon", "daiminkan"}
_NAMES = {"none": "过", "chi": "吃", "pon": "碰", "daiminkan": "大明杠", "ankan": "暗杠",
          "kakan": "加杠", "hora": "和牌", "ryukyoku": "九种九牌", "reach": "立直", "dahai": "切"}


def _candidate(c):
    mj = c["mjai"]
    kind, pai, used = mj["type"], mj.get("pai"), mj.get("consumed", [])
    if kind == "ankan" and used:
        pai = used[0]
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
    win = mine if mine["idx"] == 43 else compare
    return lesson(observation, resolve_legal(win, observation), resolve_legal(other, observation))


def live_feedback(history, seat, turn, legal, chosen, candidates, *, declared=False,
                  observation=None, actual_id=None):
    """history is a pre-action public_history prefix. A riichi choice spans two UI actions."""
    if len(candidates) < 2:
        return None
    best = candidates[0]
    mine = (selected_row(observation, chosen, candidates, declared=declared) if actual_id is None
            else next((c for c in candidates if c["action_id"] == actual_id), None))
    if mine is None or (mine["idx"] == 43 and (best is mine or observation is None)):
        return None
    agreed = best is mine
    compare = candidates[1] if agreed else best
    if agreed and mine["mjai"]["type"] in _CUTS:
        # Match the puzzle's default contrast, including declaration on the same tile.
        cuts = [c for c in candidates[1:] if cut_key(c) and cut_key(c) != cut_key(mine)]
        if not cuts and cut_key(compare) == cut_key(mine):
            compare = next((c for c in candidates[1:] if cut_key(c) != cut_key(mine)), None)
            if compare is None:
                return None
        if cuts:
            compare = next((c for c in cuts if c["mjai"]["pai"] == mine["mjai"].get("pai")
                            and c["mjai"]["type"] != mine["mjai"]["type"]), cuts[0])
    if observation is not None and not declared and agreed:
        compare = next((c for c in candidates if c["idx"] == 43), compare)
    pick = _candidate(mine)
    alt = _candidate(compare)
    if not pick or not alt:
        return None
    first, other = (pick, alt) if agreed else (alt, pick)
    view = rotate_kyoku_state(reconstruct_kyoku_state(history), seat)
    shapes = {}
    for move, candidate in ((pick, mine), (alt, compare)):
        move["label"] = menu_label(candidate, candidates, move["label"])
        move.update(build_teaching_axes(view, candidate, {}, shapes), native_mjai=candidate["native_mjai"])
    result = None
    if not declared and observation is not None and observation.player_id == seat:
        result = _win_comparison(observation, legal, chosen, mine, compare)
    theme, points, comparison = "", [], None
    defensive_ok = False
    if cut_key(mine) and cut_key(mine) == cut_key(compare):
        result = ("手切与摸切", "两种切法留下的牌形相同。", "摸切表示刚摸的牌没留下，手切会让对手推测你保留了新摸的牌。", None)
    elif {first["mjai_type"], other["mjai_type"]} <= _CUTS:
        exp = _cut(view, first, other, (first, other))
        if not exp:
            return None
        result = exp["topic"], exp["tip"]["lead"], exp["tip"]["follow"], exp["diagram"]
        theme, points = exp.get("theme", ""), exp.get("points", [])
        comparison = exp.get("native_comparison")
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
    loss, grade = grade_q(best.get("q"), mine.get("q"), mine.get("relative_pt"))
    alt_loss, _ = grade_q(best.get("q"), compare.get("q"), compare.get("relative_pt"))
    if loss is None or alt_loss is None:
        return None
    pick["score"] = 100 * display_weight(loss)
    alt["score"] = 100 * display_weight(alt_loss)
    for move, candidate in ((pick, mine), (alt, compare)):
        if move["mjai_type"] in _CUTS and move.get("shanten") is None:
            move.update(compute_discard_ukeire(view, move["pai"]))
        move.update(q=candidate["q"], disp_prob=candidate.get("prob"),
                    shanten=move.get("shanten"), ukeire=move.get("ukeire"),
                    grade=grade_q(best["q"], candidate["q"], candidate.get("relative_pt"))[1],
                    defensive_ok=move is pick and defensive_ok)
    return dict(model_tag=MODEL_TAG, turn=turn, topic=topic, grade=grade, agreed=agreed, pick=pick, other=alt,
                defensive_ok=defensive_ok, text=line, plan=plan, theme=theme, points=points,
                diagram=diagram, dora=view["dora_tiles"], native_comparison=comparison)

