"""Visible settlement, furiten and rank opportunities when considering a declined win."""
from functools import lru_cache
from types import SimpleNamespace

from riichienv import ActionType as A, _riichienv as core
from riichienv.convert import tid_to_mjai
from riichienv.hand import WINDS

from backend.ai.satori_engine import TILE_CN

ROLES = {7: "役牌白", 8: "役牌发", 9: "役牌中", 10: "自风", 11: "场风", 12: "断幺九",
         15: "混全带幺九", 16: "一气通贯", 17: "三色同顺", 21: "对对和",
         22: "三暗刻", 27: "混一色", 29: "清一色"}


@lru_cache(maxsize=16)
def _conditions(player_wind, round_wind):
    # Reuse the native scorer's immutable inputs across copies and decisions.
    return tuple(core.Conditions(player_wind=WINDS[player_wind],
                                 round_wind=WINDS[round_wind],
                                 riichi=reach, tsumo=tsumo)
                 for reach in (False, True) for tsumo in (False, True))


def _copies(waits, seen):
    # One score calculation per class of interchangeable physical tiles.
    for kind in waits:
        start = 4 * kind
        end = start + 4
        if start in (16, 52, 88):
            if start not in seen:
                yield start, 1
            start += 1
        copies = [t for t in range(start, end) if t not in seen]
        if copies:
            yield copies[0], len(copies)


def rank(scores, p):
    return 1 + sum((s > scores[p] or (s == scores[p] and j < p)) for j,s in enumerate(scores))


def project(o, win):
    """Ordinary single-winner settlement without ura or situational bonuses.

    Returning None is an abstention, never a claim that a legal win is invalid.
    Opponents' hands, hidden dora, future events and final standings are not inputs.
    """
    if win.action_type not in (A.TSUMO,A.RON):
        raise ValueError("Expected a winning action")
    p = o.player_id
    tsumo = win.action_type == A.TSUMO
    hand = list(o.hand)
    if tsumo:
        tile = o.drawn_tile
        if tile is None or tile not in hand:
            return None
        hand.remove(tile)
        payer = None
    else:
        last = next((e for e in reversed(o.events) if e["type"] in
                     ("dahai","ankan","kakan","start_kyoku")),None)
        if last is None or last["type"]!="dahai" or o.last_discard is None:
            return None
        payer,tile = last["actor"],o.last_discard
        if payer == p:
            raise ValueError("Ron against self")
    wind = (p-o.oya)%4
    conditions = _conditions(wind,o.round_wind)[2*int(o.riichi_declared[p])+int(tsumo)]
    score = core.HandEvaluator(hand,o.melds[p]).calc(tile,o.dora_indicators,[],conditions)
    if not score.is_win:
        return None
    before = list(o.scores)
    after = before.copy()
    for j in range(4):
        if j == p or (not tsumo and j!=payer):
            continue
        if tsumo:
            cost = score.tsumo_agari_oya if j==o.oya else score.tsumo_agari_ko
            cost += 100*o.honba
        else:
            cost = score.ron_agari + 300*o.honba
        after[j] -= cost
        after[p] += cost
    after[p] += 1000*o.riichi_sticks
    return dict(gain=after[p]-before[p],before_rank=rank(before,p),after_rank=rank(after,p),
                tsumo=tsumo,riichi=bool(o.riichi_declared[p]),leader_after=max(after),
                target_relative=0 if tsumo else (payer-p)%4)


def _turns(o, passed, live, timing):
    """Own draws, opponent turns after the next own draw, and ron-eligible seats."""
    p = o.player_id
    # After declining tsumo our discard starts a fresh four-seat cycle.
    first_draw = 4
    if passed:
        last = next((e for e in reversed(o.events) if e["type"] in
                     ("dahai", "ankan", "kakan", "start_kyoku")), None)
        if last is None or last["type"] != "dahai" or o.last_discard is None:
            # A robbed kan, for example, involves a replacement draw. Do not
            # guess the next turn from an earlier ordinary discard.
            return None, [], []
        first_draw = (p - last["actor"]) % 4
    draws = 0 if live < first_draw else 1 + (live - first_draw) // 4

    def seats(remaining):
        return [(p + step) % 4 for step in range(1, min(remaining, 3) + 1)]

    after = seats(live - first_draw)
    eligible = [] if timing == "blocked" else after if passed else seats(live)
    return draws, after, eligible


def _project(o, hand, tile, payer):
    # Use exactly the same ordinary settlement as the available win. Only the
    # winning tile and its source change. No hypothetical opponent hand is used.
    tsumo = payer is None
    view = SimpleNamespace(
        player_id=o.player_id, oya=o.oya, scores=o.scores, round_wind=o.round_wind,
        riichi_declared=o.riichi_declared, honba=o.honba, riichi_sticks=o.riichi_sticks,
        melds=o.melds, dora_indicators=o.dora_indicators,
        hand=hand + [tile] if tsumo else hand, drawn_tile=tile if tsumo else None,
        last_discard=None if tsumo else tile,
        events=[] if tsumo else [dict(type="dahai", actor=payer)],
    )
    return project(view, SimpleNamespace(action_type=A.TSUMO if tsumo else A.RON))


def options(o, win, alternative):
    """Evaluate a legal RON/PASS or TSUMO/DISCARD pair on this seat's observation.

    waits counts shape completions, even when ordinary ron has no yaku. tsumo
    and ron contain only rank improvements over the current scoreboard. A ron
    after passing requires a new own draw and retaining the wait. beats_now
    compares to winning now and is unknown for situational-only current wins.
    own_draws is None if ordinary turn order cannot be established. The seat
    lists use absolute seat numbers and count each possible payer only once.
    """
    passed = win.action_type == A.RON
    if not ((passed and alternative.action_type == A.PASS) or
            (win.action_type == A.TSUMO and alternative.action_type == A.DISCARD)):
        raise ValueError("Expected RON/PASS or TSUMO/DISCARD")

    p = o.player_id
    hand = list(o.hand)
    seen = set(hand)  # Include the proposed discard, even if it changes the wait.
    seen.update(o.dora_indicators)
    for river, calls in zip(o.discards, o.melds):
        seen.update(river)
        for meld in calls:
            seen.update(meld.tiles)
    own_discards = {t // 4 for t in o.discards[p]}
    discard = None
    if passed:
        if o.last_discard is not None:
            seen.add(o.last_discard)
    else:
        hand.remove(alternative.tile)
        own_discards.add(alternative.tile // 4)
        discard = tid_to_mjai(alternative.tile)

    now = project(o, win)
    before = rank(o.scores, p)
    kinds = set(core.HandEvaluator(hand, o.melds[p]).get_waits())
    # Even a dead wait or a black five matching a discarded red induces furiten.
    own = bool(kinds & own_discards)
    missed = passed and bool(o.riichi_declared[p])
    blocked = own or missed
    timing = "blocked" if blocked else "after_draw" if passed else "immediate"
    # Opponents' concealed tile counts follow from meld counts at these two
    # decision points. Each kan's replacement tile leaves a 14-tile dead wall.
    hidden = sum(13 - 3 * len(o.melds[j]) for j in range(4) if j != p)
    live = 136 - len(seen) - (14 - len(o.dora_indicators)) - hidden
    draws, after_draw_seats, ron_seats = _turns(o, passed, live, timing)
    payers = ([None] if draws else []) + ron_seats
    waits, tsumo, ron = [], [], []
    available = {}
    for tile, count in _copies(sorted(kinds), seen):
        wait = dict(tile=tid_to_mjai(tile), unseen=count)
        available[wait["tile"]] = tile
        waits.append(wait)
        for payer in payers:
            score = _project(o, hand, tile, payer)
            if score is None or score["after_rank"] >= before:
                continue
            after = score["after_rank"]
            routes = tsumo if payer is None else ron
            routes.append(dict(**wait, payer=payer, after_rank=after, gain=score["gain"],
                               beats_now=None if now is None else after < now["after_rank"]))

    def order(row):
        return row["after_rank"], -row["gain"], -row["unseen"], row["tile"], row["payer"]

    tsumo.sort(key=order)
    ron.sort(key=order)
    # Explain the first reachable improvement with a newly formed yaku, if any.
    route = next((w for w in tsumo + ron if w["beats_now"]), None)
    extra = []
    if route:
        def roles(tiles, target, draw):
            cond = _conditions((p-o.oya)%4, o.round_wind)[2*int(o.riichi_declared[p])+int(draw)]
            result = core.HandEvaluator(tiles,o.melds[p]).calc(target,o.dora_indicators,[],cond)
            return set(result.yaku)
        original = list(o.hand)
        tile = o.last_discard if passed else o.drawn_tile
        if not passed:
            original.remove(tile)
        extra = sorted(roles(hand,available[route["tile"]],route["payer"] is None)
                       - roles(original,tile,not passed))
    return dict(now=now, before_rank=before, discard=discard, tenpai=bool(kinds),
                waits=waits, unseen=sum(w["unseen"] for w in waits), live_draws=live,
                own_draws=draws, after_draw_seats=after_draw_seats, ron_seats=ron_seats,
                discard_furiten=own, riichi_missed=missed, temporary=passed and not blocked,
                ron_timing=timing, tsumo=tsumo, ron=ron, extra_yaku=extra)


_RANK = ("", "一位", "二位", "三位", "四位")
_SEAT = ("自己", "下家", "对家", "上家")


def _cost(info):
    if info["riichi_missed"]:
        return "立直后见逃会振听到本局结束，只能自摸。"
    if info["temporary"]:
        if info["own_draws"] == 0:
            return "见逃会同巡振听，暂时不能荣和。"
        return "见逃会同巡振听，到自己下次摸牌前不能荣和。"
    cut = "放弃自摸切" + TILE_CN[info["discard"]]
    if info["discard_furiten"]:
        return cut + "会自舍振听，保持这个听口只能自摸。"
    if not info["tenpai"]:
        return cut + "会退听，得重新做牌。"
    return cut + "后仍能听牌，但可能等不到下一次和牌。"


def _chance(info, seat):
    # Prefer a route that doesn't rely on a particular opponent discarding.
    for route in info["tsumo"] + info["ron"]:
        if route["beats_now"] is not True:
            continue
        tile = TILE_CN[route["tile"]]
        if route["payer"] is None:
            how = "若能自摸" + tile
        else:
            who = _SEAT[(route["payer"] - seat) % 4]
            when = "下次摸牌解振后维持原听口，" if info["temporary"] else ""
            how = when + f"若能荣和{who}的{tile}"
        role = next((ROLES[y] for y in info["extra_yaku"] if y in ROLES), None)
        return how + (f"，就多了{role}" if role else "") + "，有机会升到" + _RANK[route["after_rank"]] + "。"
    if info["live_draws"] <= 0:
        return "已到最后一张，放过只能争流局听牌，或盼庄家连庄。"
    if info["own_draws"] == 0 and not info["ron_seats"]:
        return "若无人鸣牌，轮不到自己再摸，只能等别家失分或庄家连庄。"
    if info["now"]["after_rank"] == 1:
        return "和牌就能占住一位，继续打还有被反超的风险。"
    if info["now"]["after_rank"] < info["before_rank"]:
        return "继续打未必能再升一位，还会错过眼前的换位机会。"
    if info["riichi_missed"]:
        return "按明面打点，自摸也难换位，得等额外加番或别家失分。"
    if not info["tenpai"]:
        return "还得做出更高打点，或等别家失分。"
    return "按明面打点，原听口还难换位，得改听做大或等别家失分。"


def lesson(o, win, alternative):
    """Only describe the policy's real comparison, never settle using hidden tiles."""
    info = options(o, win, alternative)
    now = info["now"]
    if now is None:
        return None
    before, after = now["before_rank"], now["after_rank"]
    change = ("仍是" + _RANK[after] if before == after else
              "能从" + _RANK[before] + "升到" + _RANK[after])
    kind = "自摸" if now["tsumo"] else "荣和"
    south_four = o.round_wind == 1 and getattr(o, "kyoku_index", None) == 3
    final = south_four and o.player_id != o.oya and now["leader_after"] >= 30000
    value = "，" if info["live_draws"] <= 0 else f"约得 {now['gain']:,} 点，"
    result = "预计以" + _RANK[after] + "结束半庄" if final and before == after else change
    line = f"按明面估算，现在{kind}{value}{result}。"
    topic = "南四顺位" if south_four else "和牌取舍"
    cost = _cost(info).rstrip("。")
    follow = (cost + "，" if cost else "") + _chance(info, o.player_id)
    return topic, line, follow, None
