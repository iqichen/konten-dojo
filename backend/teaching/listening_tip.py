"""Short, decision-time explanations when both discards leave tenpai."""

from backend.ai.satori_engine import TILE_CN, mjai_to_deaka


def _names(tiles):
    if len(tiles) in (2, 3) and tiles[0][-1] in "mps" and len({p[-1] for p in tiles}) == 1:
        return "".join(TILE_CN[p][0] for p in tiles) + TILE_CN[tiles[0]][-1]
    return "、".join(TILE_CN[t] for t in tiles[:2]) + ("等牌" if len(tiles) > 2 else "")


def furiten_reason(board, cut, waits):
    """Even an exhausted wait matters. Only blame a discard we can identify."""
    river = {mjai_to_deaka(d["pai"]) for d in (board.get("discards") or [[]])[0]}
    causes = [w for w in waits if w["pai"] in river or w["pai"] == mjai_to_deaka(cut)]
    if not causes:
        return f"切{TILE_CN[cut]}会振听，整个听口都不能荣和。"
    cause = min(causes, key=lambda w: w["rem"])
    tile = cause["pai"]
    other = [w["pai"] for w in waits if w["rem"] and w["pai"] != tile]
    who = "你打过的" if tile in river else "刚打出的"
    why = "虽已见尽，仍会造成振听" if not cause["rem"] else "也在听口里，会振听"
    effect = f"连{TILE_CN[other[0]]}也不能荣和" if len(other) == 1 else "整个听口都不能荣和"
    return f"切{TILE_CN[cut]}后，{who}{TILE_CN[tile]}{why}，{effect}。"


def _open_warning(c, side, live):
    missing = [p for p in live if p in c.get(side+"_no_yaku_waits", [])]
    if not missing:
        return ""
    return "，但通常无役" if len(missing) == len(live) else f"，其中{_names(missing)}通常无役"


def ready_or_wait(c, exp, ai_reach, user_reach):
    """One discard reaches tenpai. State the real wait before discussing its cost."""
    if exp["reason"] != "shanten" or min(c["ai_shanten"], c["user_shanten"]) != 0:
        return None
    ready, slow = ("ai", "user") if c["ai_shanten"] == 0 else ("user", "ai")
    live = [w["pai"] for w in c[ready + "_waits"] if w["rem"]]
    if not live:
        return None
    a, b = TILE_CN[c[ready+"_pai"]], TILE_CN[c[slow+"_pai"]]
    declared = ai_reach if ready == "ai" else user_reach
    lead = f"切{a}{'立直' if declared else ''}听{_names(live)}"
    lead += _open_warning(c, ready, live)
    dama = exp["dama"].get(ready)
    if dama:
        yaku = dama["yaku_by_wait"]
        good = [t for t in live if t in yaku]
        if not good:
            lead += "，但默听通常无役"
        elif len(good) != len(live):
            lead += f"，默听通常只有{_names(good)}能荣和"
        else:
            common = set.intersection(*(set(yaku[t]) for t in good))
            name = next((s for s in ("三色同顺","一气通贯","七对子","一杯口","平和","断幺九") if s in common), "")
            lead += f"，默听就有{name or '役'}"
    defense = exp["public"]["defense"]
    dora = exp["public"]["dora"]
    if defense["summary"]:
        follow = defense["summary"]
    elif dora["summary"] and dora[ready+"_lost"] > dora[slow+"_lost"]:
        follow = f"切{b}能留下宝牌{a}，代价是还得等进张。"
    else:
        follow = f"切{b}还得等进张。"
    return dict(lead=lead+"。", follow=follow)


def _payment_example(board, values, quiet):
    """Compare the same physical winning tile, excluding possible double riichi."""
    if (not (board.get("discards") or [[]])[0] or not values.get(quiet)
            or (board.get("live_left") or 0) < 4 or (board.get("scores") or [0])[0] < 1000):
        return ""
    declared = "ai" if quiet == "user" else "user"
    if not values.get(declared):
        return ""
    plain = max(values[quiet][0]["rows"], key=lambda r: r["rem"])
    other = next((r for r in values[declared][0]["rows"] if r["pai"] == plain["pai"]), None)
    if not plain["ron"] or not other or not other["ron"]:
        return ""
    a, b = plain["ron"]["points"], other["ron"]["points"]
    name = TILE_CN[plain["pai"]]
    if a == b:
        return f"荣和{name}均为{a}点（不计一发和里宝），默听可退守。"
    return f"{name}默听荣和{a}点，立直至少{b}点，但难再退守。"


def listening_tip(board, c, exp, ai_reach, user_reach) -> tuple[str, str] | None:
    """Use existing structural waits and ordinary-ron yaku checks, never estimates."""
    if c.get("ai_shanten") != 0 or c.get("user_shanten") != 0:
        return None
    if (board.get("riichi_declared") or [False])[0]:
        return None
    sides = ("ai", "user")
    reach = dict(ai=ai_reach, user=user_reach)
    waits = {s: c[s+"_waits"] for s in sides}
    live = {s: [w["pai"] for w in waits[s] if w["rem"]] for s in sides}
    cut = {s: TILE_CN[c[s+"_pai"]] for s in sides}
    same = cut["ai"] == cut["user"]
    if same and ai_reach == user_reach:
        return None
    bad = [s for s in sides if c[s+"_furiten"]]
    dead = [s for s in sides if not live[s]]
    # A missing dama check (e.g. an open hand) does not imply absence of yaku.
    good, missing = {}, {}
    for s in sides:
        note = exp.get("dama", {}).get(s)
        if note and not reach[s]:
            good[s] = [t for t in live[s] if t in note["with_yaku"]]
            missing[s] = [t for t in live[s] if t in note["without_yaku"]]

    def shape(s):
        verb = "听" if len(live[s]) == len(waits[s]) else "还能等"
        return f"切{cut[s]}{verb}{_names(live[s])}" + _open_warning(c, s, live[s])

    def dama(s):
        if not good[s]:
            return "默听时通常无役"
        if missing[s]:
            return f"默听通常只有{_names(good[s])}能荣和"
        return "默听就有役"

    def alternative(s):
        line = "改" + shape(s)
        if s in bad:
            return line + "，但会振听，不能荣和。"
        if reach[s]:
            return line + "，立直能荣和，但难再换听。"
        if _open_warning(c, s, live[s]):
            return line + "。"
        if s not in good:
            return line + ("，能避开这次振听。" if bad else "，还得看有没有役。")
        if not good[s]:
            # win_values only adds this mode when sufficient points and draws remain.
            if any(v["mode"] == "若改立直" for v in exp.get("values", {}).get(s, [])):
                return line + "，想荣和可考虑立直补役。"
            return line + "，但默听通常无役，得靠自摸。"
        return line + "，" + dama(s) + "。"

    if len(dead) == 2:
        if same:
            return "两手的待牌都已见尽。", "立直后无法换听，默听仍可改良。"
        return "两手的待牌都已见尽，照这个听口和不了。", "先看哪张打出去更安全。"
    if dead:
        s = dead[0]
        names = _names([w["pai"] for w in waits[s]])
        return f"切{cut[s]}听{names}，待牌已经见尽。", alternative("user" if s == "ai" else "ai")
    if bad:
        s = bad[0]
        if len(bad) == 2 and not same:
            return "两种切法都会振听，整个听口都不能荣和。", "想接别人打的牌，得先换个听口避开自己的舍牌。"
        why = furiten_reason(board, c[s+"_pai"], waits[s])
        if same:
            return why, "立直也解不了振听，想换听就先默听。"
        return why, alternative("user" if s == "ai" else "ai")

    if any(_open_warning(c, s, live[s]) for s in sides):
        return shape("ai") + "。", shape("user") + "。"

    if ai_reach != user_reach:
        s = "user" if ai_reach else "ai"
        line = shape(s)
        if not same:
            if missing.get(s):
                return line + "，" + dama(s) + "。", alternative("ai" if ai_reach else "user")
            return line + ("，默听就有役。" if s in good else "。"), alternative("ai" if ai_reach else "user")
        if s not in good:
            return line + "，立直和默听等的牌一样。", "立直后难再改听，想留退路就先默听。"
        if not good[s]:
            return line + "，" + dama(s) + "。", "立直可补役，默听主要靠自摸。"
        if missing[s]:
            return (line + "，" + dama(s) + "。",
                    f"立直后，{_names(missing[s])}也能荣和。")
        payment = _payment_example(board, exp["values"], s)
        return line + "，默听就能荣和。", payment or "默听可退守，立直可提高打点。"

    if len(good) == 2 and len(good["ai"]) != len(good["user"]):
        fewer = min(sides, key=lambda s: len(good[s]))
        more = "user" if fewer == "ai" else "ai"
        if missing[fewer]:
            return shape(fewer) + "，" + dama(fewer) + "。", alternative(more)
    return None
