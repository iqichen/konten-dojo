"""Contrast two legal discards using only the player's view at decision time."""

from backend.engine.board_utils import no_yaku_waits
from backend.analysis.dama_evidence import evaluate_dama
from backend.analysis.intent_analyzer import compute_discard_comparison
from backend.ai.satori_engine import TILE_CN
from backend.analysis.public_context import compare_public_context
from backend.teaching.hand_plan import plan_hand
from backend.analysis.win_values import win_values
from backend.analysis.pressure_read import distance
from backend.teaching.explanation_composer import compose


# No replay, puzzle classification, opponent hands, post-decision events or rollout
# statistics are inputs to the deterministic explanation.
_VISIBLE = (
    "human_hand", "discards", "melds", "dora_markers", "riichi_declared",
    "round_label", "seat_winds", "oya", "scores", "kyotaku", "honba", "live_left", "reach_offsets",
)


def _contrast(c: dict, context: dict, dama: dict, riichi: bool) -> tuple[str, str]:
    a, b = TILE_CN[c["ai_pai"]], TILE_CN[c["user_pai"]]
    sa, sb = c["ai_shanten"], c["user_shanten"]
    ua, ub = c["ai_ukeire"], c["user_ukeire"]
    fa, fb = c["ai_furiten"], c["user_furiten"]
    delta = ua - ub
    if sa != sb:
        text = f"切{a}{distance(sa)}，切{b}{distance(sb)}。"
        if sa == 0 or sb == 0:
            waiting = a if sa == 0 else b
            if (ua if sa == 0 else ub) == 0:
                return "exhausted", text + f"切{waiting}的待牌已全部可见。"
            if fa or fb:
                return "furiten", text + f"切{waiting}会振听，不能荣和。"
        return "shanten", text + (context["defense"]["summary"] or "两手进张通往不同阶段，枚数不能直接比。")

    if fa or fb:
        if fa and fb:
            return "furiten", "两手都因自家舍牌振听，不能荣和。立直也无法解除舍牌振听。" if riichi else "两手都因自家舍牌振听，不能荣和。"
        return "furiten", f"切{a if fa else b}会因自家舍牌振听，不能荣和。切{b if fa else a}避开了这处振听。"
    if sa == 0 and min(ua, ub) == 0:
        if ua == ub:
            return "exhausted", "两手都已听牌，但所有待牌均已可见。"
        return "exhausted", f"切{a if not ua else b}的待牌已全部可见，切{b if not ua else a}还有 {max(ua, ub)} 枚未见。"

    if riichi and a == b:
        note = dama.get("ai") or dama.get("user")
        return "riichi", f"同切{a}，待牌不变。" + (note["summary"] if note else "立直成立后手牌受限，默听可改听或退守。")

    if dama.get("ai") and dama.get("user"):
        live = {
            side: sum(t["rem"] for t in c[f"{side}_waits"] if t["pai"] in dama[side]["with_yaku"])
            for side in ("ai", "user")
        }
        if live["ai"] != live["user"] and (live["ai"] < ua or live["user"] < ub):
            return "yaku", (f"同为听牌。按通常默听荣和有役的待牌计，切{a}有 {live['ai']} 枚未见，"
                            f"切{b}有 {live['user']} 枚。")

    prefix = f"同为{distance(sa)}"
    metric = "待牌" if sa == 0 else "进张"
    if delta:
        focus = f"切{a}{'多' if delta > 0 else '少'} {abs(delta)} 枚{metric}"
    elif c["ai_only"] or c["user_only"]:
        focus = f"两手都有 {ua} 枚{metric}，牌种不同"
    else:
        focus = f"两手{metric}相同，共 {ua} 枚"

    for key in ("defense", "dora"):
        if context[key]["summary"]:
            return key, focus + "。" + context[key]["summary"]

    tc = c["tenpai_compare"]
    if tc and ua and ub:
        wa, wb = tc["ai_avg_waits"], tc["user_avg_waits"]
        if wa != wb:
            return "next_wait", f"{prefix}，{focus}。进听后，切{a}平均等 {wa:g} 枚，切{b}等 {wb:g} 枚。"
        for row in tc["rows"]:
            if row["ai"] and row["user"] and row["ai"]["furiten"] != row["user"]["furiten"]:
                risky = a if row["ai"]["furiten"] else b
                return "next_furiten", focus + f"。先切{risky}再摸{TILE_CN[row['draw_pai']]}，若取最宽听口会振听。"

    if delta > 0:
        tiles = c["ai_only"]
        top = max(tiles, key=lambda t: t["rem"])
        return "ukeire", f"{prefix}，{focus}。其中{TILE_CN[top['pai']]}有 {top['rem']} 枚未见，仅切{a}保留。"
    return "unresolved", f"{focus}。单看{metric}无法解释首选。"


def explain_discard(board: dict, ai_pai: str, user_pai: str, *,
                    ai_reach: bool = False, user_reach: bool = False, draws=None, details=True,
                    evidence=None) -> dict:
    """Choose one lesson. Only the puzzle needs optional draw paths and details."""
    view = {k: board[k] for k in _VISIBLE if k in board}
    c = compute_discard_comparison(view, ai_pai, user_pai)
    context = compare_public_context(view, ai_pai, user_pai)
    dama, values, checked = {}, {}, {}
    same_cut = ai_pai == user_pai and ai_reach != user_reach
    for side, reach in (("ai", ai_reach), ("user", user_reach)):
        if c[side+"_shanten"] != 0:
            if reach:
                raise ValueError("立直切牌后须听牌")
            continue
        cut, waits = c[side+"_pai"], c[side+"_waits"]
        c[side+"_no_yaku_waits"] = no_yaku_waits(view, [w["pai"] for w in waits], cut)
        if cut not in checked:
            checked[cut] = evaluate_dama(view, cut, waits)
        if not reach:
            dama[side] = checked[cut]
        values[side] = win_values(view, cut, waits, c[side+"_furiten"], reach,
                                  dama=checked[cut], include_alternative=not same_cut) if checked[cut] else []

    reason, summary = _contrast(c, context, dama, ai_reach != user_reach)
    c["explanation"] = {
        "reason": reason,
        "summary": summary,
        "plan": plan_hand(view, c, context, draws=draws, details=details),
        "public": context,
        "dama": dama,
        "values": values,
        "riichi": ("立直成立需供出 1000 点，增加立直役，通常只能摸切。默听保留换听与退守的选择。"
                   if ai_reach != user_reach else ""),
    }
    if evidence and len(evidence) == 2 and all(isinstance(o, dict) for o in evidence):
        c["explanation"]["evidence"] = [
            {k: row[k] for k in ("action_id", "action_idx", "radar_v", "teaching_axes", "p_deal_in_now",
                                  "shanten", "ukeire", "ukeire_kinds", "avg_tenpai_waits", "wait_count",
                                  "mjai_type", "native_mjai",
                                  "relative_pt", "pai", "conditional_loss", "opponents", "attack", "ledger_vs_best") if k in row}
            for row in evidence]
        # Older clients only return a subset of the rule metrics. The two
        # sides already share the exact visible-tile calculation above.
        for row, side in zip(c["explanation"]["evidence"], ("ai", "user")):
            row.update(waits=[w["pai"] for w in c[side+"_waits"]],
                       no_yaku_waits=c.get(side+"_no_yaku_waits", []),
                       shanten=c[side+"_shanten"], ukeire=c[side+"_ukeire"],
                       ukeire_kinds=len(c[side+"_only"]) + len(c["shared"]),
                       wait_count=c[side+"_ukeire"] if c[side+"_shanten"] == 0 else None)
            tc = c["tenpai_compare"]
            row.setdefault("avg_tenpai_waits", tc[side+"_avg_waits"] if tc and row["ukeire"] else None)
    c["explanation"].update(compose(view, c, ai_reach, user_reach, evidence))
    return c
