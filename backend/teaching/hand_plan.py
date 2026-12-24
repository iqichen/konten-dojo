"""Public table pressure and illustrative sequences, independent of model scores."""
from collections import Counter

from backend.engine.board_utils import dora_from_marker
from backend.engine.board_utils import no_yaku_waits
from backend.analysis.dama_evidence import evaluate_dama
from backend.analysis.intent_analyzer import compute_discard_comparison, compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, mjai_to_deaka
from backend.analysis.public_context import safe_tiles
from backend.analysis.win_values import target_seat
from backend.teaching.listening_tip import furiten_reason

_SEATS = ("自家", "下家", "对家", "上家")


def _placing(board):
    """Strict pass by ron in this hand only. Deal totals include honba."""
    scores = board.get("scores")
    sticks = board.get("kyotaku")
    seat = target_seat(scores)
    if not seat or type(sticks) is not int or sticks < 0:
        return ""
    gap = scores[seat] - scores[0]
    needed = gap - sticks * 1000
    if needed < 0:
        return f"收下场上 {sticks} 根供托即可跨过与{_SEATS[seat]}的分差，仍须先和牌。"
    direct = (needed // 200 + 1) * 100
    other = needed + 100
    return (f"若要本局超过{_SEATS[seat]}，直击该家需收取至少 {direct} 点，荣和另两家之一需 {other} 点。"
            f"含本场，另计 {sticks} 根供托。按严格超过计算，不计同分顺序与后续连庄。")


def _furiten_causes(board, comparison):
    return list(dict.fromkeys(
        furiten_reason(board, comparison[side+"_pai"], comparison[side+"_waits"])
        for side in ("ai", "user") if comparison[side+"_furiten"]
    ))


def _draw(board, discard, draw):
    """Advance one hypothetical own turn. Keep discarded copies visible."""
    hand = board["human_hand"].copy()
    hand.remove(discard)
    rivers = (board.get("discards") or [[]]).copy()
    rivers[0] = rivers[0] + [{"pai": discard}]
    if draw.startswith("5"):
        seen = Counter(board["human_hand"])
        for river in board.get("discards", []):
            seen.update(d["pai"] for d in river if not d.get("called"))
        for melds in board.get("melds", []):
            for m in melds:
                seen.update(m["tiles"])
        seen.update(board.get("dora_markers", []))
        if seen[draw] == 3 and not seen[draw+"r"]:
            draw += "r"
    return dict(board, human_hand=hand+[draw], discards=rivers)


def _next_cut(board):
    vis = count_visible_tiles(board)
    moves = [(p, compute_discard_ukeire(board, p, True, vis))
             for p in sorted(set(board["human_hand"]))]
    return min(moves, key=lambda item: (item[1]["shanten"], -item[1]["ukeire"], item[0].endswith("r")))


def _finish(board, cut, waits, furiten):
    if furiten:
        return "舍牌振听，不能荣和"
    if not any(t["rem"] for t in waits):
        return "待牌已见尽"
    missing = no_yaku_waits(board, [t["pai"] for t in waits if t["rem"]], cut)
    if missing:
        return "、".join(TILE_CN[t] for t in missing) + "通常无役"
    dama = evaluate_dama(board, cut, waits)
    if not dama:
        return "只验牌形，仍需核对役"
    live = [t["pai"] for t in waits if t["rem"]]
    valid = [TILE_CN[p] for p in live if p in dama["with_yaku"]]
    if not valid:
        return "通常默听荣和无役"
    if len(valid) < len(live):
        return "通常默听仅" + "、".join(valid) + "荣和有役"
    return "可保留默听，通常荣和有役"


def _path(board, c, side):
    """Show a concrete line, not a forecast or a policy for subsequent turns."""
    first = c[side+"_pai"]
    sh = c[side+"_shanten"]
    if first not in board["human_hand"] or sh < 1 or c[side+"_ukeire"] == 0:
        return None
    known_left = board.get("live_left")
    turns = min(sh, 2)
    if type(known_left) is int:
        turns = min(turns, max(0, known_left // 4))
    if not turns:
        return None
    steps = []
    pos, cut = board, first
    draws = (c["shared"] if sh >= 2 and c["shared"] else c[side+"_only"] or c["shared"])
    if c["tenpai_compare"]:
        # The most illustrative exclusive draw for this line, then a shared
        # draw. Prefer a live, non-furiten continuation where possible.
        rows = [r for r in c["tenpai_compare"]["rows"] if r[side]]
        if not rows:
            return None
        row = max(rows, key=lambda r: (r[side]["wait_rem"] > 0, not r[side]["furiten"],
                                      not r["user" if side == "ai" else "ai"],
                                      r["draw_rem"], r[side]["wait_rem"]))
        draws = [{"pai": row["draw_pai"], "rem": row["draw_rem"]}]
    furiten = False
    for _ in range(turns):
        if not draws:
            break
        draw = max(draws, key=lambda t: t["rem"])["pai"]
        pos = _draw(pos, cut, draw)
        if c["tenpai_compare"]:
            info = row[side]
            cut = info["discard"]
            vis = count_visible_tiles(pos)
            draws = [{"pai": w, "rem": 4-vis[TILE_NAMES_37.index(w)]} for w in info["waits"]]
            sh, furiten = 0, info["furiten"]
        else:
            cut, opt = _next_cut(pos)
            sh, draws = opt["shanten"], opt["tiles"]
            if sh == 0:
                # Include exhausted shapes when checking our own discard history.
                wait_info = compute_discard_comparison(pos, cut, cut)
                draws, furiten = wait_info["ai_waits"], wait_info["ai_furiten"]
        steps.append({"draw": draw, "cut": cut})
        if sh == 0:
            break
    line = f"切{TILE_CN[first]}" + "".join(f"，摸{TILE_CN[s['draw']]}打{TILE_CN[s['cut']]}" for s in steps)
    if sh == 0:
        names = [TILE_CN[t["pai"]] for t in draws if t["rem"]]
        if names:
            line += "，听" + "、".join(names)
        line += "。" + _finish(pos, cut, draws, furiten) + "。"
    else:
        line += f"，到 {sh} 向听。"
    return {"first": first, "steps": steps, "shanten": sh, "waits": draws if sh == 0 else [], "line": line}


def _wait_profile(board, c):
    """Count draws that give a flexible next wait along the displayed lines."""
    tc = c["tenpai_compare"]
    if not tc or not min(c["ai_ukeire"], c["user_ukeire"]):
        return ""
    vis = count_visible_tiles(board)
    counts = []
    for side in ("ai", "user"):
        wide = 0
        for row in tc["rows"]:
            path = row[side]
            if path and not path["furiten"]:
                live = sum(vis[TILE_NAMES_37.index(p)] + int(p == row["draw_pai"]) < 4 for p in path["waits"])
                if live >= 2:
                    wide += row["draw_rem"]
        counts.append((wide, c[side+"_ukeire"]))
    if counts[0] == counts[1]:
        return ""
    return (f"按最宽听口续切，能留至少两种未见待牌且无舍牌振听的进张，"
            f"切{TILE_CN[c['ai_pai']]}占 {counts[0][0]}/{counts[0][1]} 枚，"
            f"切{TILE_CN[c['user_pai']]}占 {counts[1][0]}/{counts[1][1]} 枚。")


def _pairs(board, c):
    hand = board["human_hand"]
    if len(hand) != 14 or any(c[s+"_pai"] not in hand for s in ("ai", "user")):
        return ""
    counts = Counter(map(mjai_to_deaka, hand))
    pairs = {p for p, n in counts.items() if n == 2}
    if len(pairs) < 4 or any(counts[mjai_to_deaka(c[s+"_pai"])] != 1 for s in ("ai", "user")):
        return ""
    # Only name pairs kept by either first discard. Red and table dora can stack.
    markers = board.get("dora_markers") or []
    dora = sum(2 for m in markers if dora_from_marker(m) in pairs)
    dora += sum(p.endswith("r") and mjai_to_deaka(p) in pairs for p in hand)
    bonus = f"，对子里已有 {dora} 番宝牌" if dora else ""
    return f"两手都保留 {len(pairs)} 对{bonus}，可以沿七对子路线发展。"


def _cover(tile, safety):
    return [s for s, tiles in safety.items() if mjai_to_deaka(tile) in tiles]


def _retreat_note(moves):
    notes = []
    for move in moves:
        best, back = move["forward"], move["retreat"]
        if not back or best["shanten"] != back["shanten"]:
            continue
        extra = "、".join(_SEATS[s] for s in back["safe"] if s not in best["safe"])
        delta = best["ukeire"] - back["ukeire"]
        metric = "进张" if best["shanten"] else "待牌"
        cost = f"少 {delta} 枚{metric}" if delta else f"{metric}枚数不变"
        msg = f"改切{TILE_CN[back['cut']]}还能防{extra}，向听不变，{cost}。"
        notes.append(msg)
    return notes[0] if len(notes) == 2 and notes[0] == notes[1] else ""


def _branch(board, safety):
    """Compare a shape-first line with one that covers additional riichi players."""
    vis = count_visible_tiles(board)
    options = []
    for tile in sorted(set(board["human_hand"])):
        opt = compute_discard_ukeire(board, tile, True, vis)
        opt.update(cut=tile, safe=_cover(tile, safety))
        if opt["shanten"] == 0:
            info = compute_discard_comparison(board, tile, tile, vis)
            opt.update(furiten=info["ai_furiten"], waits=info["ai_waits"])
        options.append(opt)

    def key(o):
        return (o["shanten"], -o["ukeire"], o.get("furiten", False), -len(o["safe"]), o["cut"].endswith("r"))

    forward = min(options, key=key)
    # A defence which loses coverage against another riichi is not a strict improvement.
    alternatives = [o for o in options if set(o["safe"]) > set(forward["safe"])]
    retreat = min(alternatives, key=lambda o: (-len(o["safe"]), key(o)), default=None)
    escape = None
    if forward.get("furiten"):
        escape = min((o for o in options if o.get("furiten") is False and o["ukeire"]),
                     key=key, default=None)
    for o in (forward, retreat, escape):
        if o is None:
            continue
        if "waits" in o:
            o["finish"] = _finish(board, o["cut"], o["waits"], o["furiten"])
        if safety:
            o["unknown"] = sorted(safety.keys() - set(o["safe"]))
    if escape is not None:
        if escape is retreat:
            retreat["avoids_furiten"] = True
        else:
            forward["escape"] = {k: v for k, v in escape.items() if k != "tiles"}
    return forward, retreat


def _draw_menu(board, effects):
    visible = count_visible_tiles(board)
    pools = [{t["pai"] for t in group} for group in effects]
    menu = []
    for idx, n in enumerate(visible):
        if n < 4:
            tile = TILE_NAMES_37[idx]
            mask = int(tile in pools[0]) + 2 * int(tile in pools[1])
            menu.append({"pai": tile, "rem": 4-n, "mask": mask})
    return sorted(menu, key=lambda t: (t["mask"] != 3, not t["mask"], -t["rem"]))


def _common_line(board, c, safety, requested):
    """Pick the same unseen tile for both branches. No future game events are used."""
    if len(requested) > 2:
        raise ValueError("最多指定两次摸牌")
    sides = ("ai", "user")
    cuts = [c[s+"_pai"] for s in sides]
    positions = [board, board]
    if (any(t not in board["human_hand"] for t in cuts)
            or not min(c["ai_shanten"], c["user_shanten"])
            or (board.get("riichi_declared") or [False])[0]):
        return []
    effects = [c[s+"_only"] + c["shared"] for s in sides]
    rounds = []
    for turn in range(2):
        if type(board.get("live_left")) is int and board["live_left"] < (turn+1)*4:
            break
        menu = _draw_menu(positions[0], effects)
        if not menu:
            break
        draw = menu[0]["pai"]
        if turn == 0 and c["tenpai_compare"]:
            shared = [r for r in c["tenpai_compare"]["rows"] if r["ai"] and r["user"]]
            if shared:
                # A contrastive example, not a claim about the most likely draw.
                draw = max(shared, key=lambda r: (
                    r["ai"]["furiten"] != r["user"]["furiten"],
                    abs(r["ai"]["wait_rem"] - r["user"]["wait_rem"]),
                    r["draw_rem"]))["draw_pai"]
        if turn < len(requested):
            draw = requested[turn]
            if not any(t["pai"] == draw for t in menu):
                raise ValueError("所选摸牌已全部可见或牌名无效")
        moves = []
        finished = False
        for i in range(2):
            pos = positions[i] = _draw(positions[i], cuts[i], draw)
            forward, retreat = _branch(pos, safety)
            cuts[i] = forward["cut"]
            effects[i] = forward.pop("tiles")
            if retreat:
                retreat.pop("tiles")
            finished |= forward["shanten"] == 0
            moves.append({"forward": forward, "retreat": retreat})
        rounds.append({"draw": draw, "menu": menu, "moves": moves, "note": _retreat_note(moves)})
        if finished:
            break
    if len(requested) > len(rounds):
        raise ValueError("已到达听牌或剩余巡目不足")
    return rounds


def plan_hand(board, comparison, context, draws=None, *, details=True):
    pairs = _pairs(board, comparison)
    if not details:
        return {"pairs": pairs}
    lines = [_path(board, comparison, side) for side in ("ai", "user")]
    routes = [r for r in lines if r]
    defense = context["defense"]
    reserve = []
    safety = {seat: safe_tiles(board, seat) for seat in defense["threats"]}
    for seat, safe in safety.items():
        if len(board.get("discards", [])) != 4:
            continue
        counts = [sum(mjai_to_deaka(p) in safe for p in board["human_hand"])
                  - int(mjai_to_deaka(comparison[s+"_pai"]) in safe) for s in ("ai", "user")]
        reserve.append(f"面对{_SEATS[seat]}，两手分别留 {counts[0]} / {counts[1]} 枚现物。")
    return {"routes": routes, "reserve": reserve,
            "placing": _placing(board), "furiten": _furiten_causes(board, comparison),
            "line": _common_line(board, comparison, safety, draws or []),
            "pairs": pairs,
            "profile": _wait_profile(board, comparison) if routes else ""}

