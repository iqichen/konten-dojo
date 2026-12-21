"""Closed-hand payment examples from a public snapshot. No EV or wall lookup."""
from collections import Counter

import riichienv

from backend.engine.board_utils import WIND_CN
from backend.analysis.dama_evidence import _COPIES, evaluate_dama
from backend.ai.satori_engine import TILE_CN, mjai_to_deaka

_SEATS = ("自家", "下家", "对家", "上家")


def target_seat(scores):
    if (not isinstance(scores, list) or len(scores) != 4
            or not all(type(x) is int and x % 100 == 0 for x in scores)):
        return None
    return min((s for s in (1, 2, 3) if scores[s] >= scores[0]), key=scores.__getitem__, default=None)


def _payments(result, tsumo, dealer, target, gap, sticks):
    """Apply the point exchange once. Our own riichi deposit comes back on a win."""
    if not result.is_win:
        return None
    pay = {"han": result.han, "fu": result.fu, "yakuman": result.yakuman}
    if tsumo:
        shares = [result.tsumo_agari_oya if s == dealer else result.tsumo_agari_ko for s in (1, 2, 3)]
        pay.update(points=sum(shares), shares=shares)
        if target:
            pay["margin"] = sum(shares) + shares[target-1] + sticks*1000 - gap
    else:
        pay.update(points=result.ron_agari)
        if target:
            pay["direct"] = result.ron_agari*2 + sticks*1000 - gap
            pay["other"] = result.ron_agari + sticks*1000 - gap
    return pay


def _summary(cut, mode, rows, target):
    if not target or not rows:
        return ""
    name = _SEATS[target]
    wins = [r["ron"] for r in rows if r["ron"]]
    drawn = [r["tsumo"] for r in rows if r["tsumo"]]
    if not drawn:
        return ""
    def state(margin):
        if margin < 0:
            return f"还差 {-margin} 点"
        if margin == 0:
            return "恰好同点"
        return f"领先 {margin} 点"
    def line(kind, metric, title):
        live = [r for r in rows if r[kind]]
        sufficient = [TILE_CN[r["pai"]] for r in live if r[kind][metric] > 0]
        if 0 < len(sufficient) < len(live):
            return title + "，仅和" + "、".join(sufficient) + "能超过"
        margins = [r[kind][metric] for r in live]
        lo, hi = min(margins), max(margins)
        if lo == hi:
            payment = f"收 {live[0][kind]['points']} 点" if kind == "ron" and metric == "direct" else ""
            return title + payment + "，" + state(lo)
        return title + "，最好" + state(hi) + "，最低" + state(lo)

    parts = []
    if wins:
        parts.append(line("ron", "direct", f"直击{name}"))
        if max(r["direct"] for r in wins) > 0:
            parts.append(line("ron", "other", "荣和另两家之一"))
    parts.append(line("tsumo", "margin", "自摸后" if wins else f"自摸后与{name}相比"))
    return f"切{TILE_CN[cut]}{mode}，" + "。".join(parts) + "。"


def win_values(board, cut, waits, furiten, reach=False, *, dama=None, include_alternative=True):
    """Split red and normal fives. Require an intact four-player red-dora board."""
    if not waits or not any(w["rem"] for w in waits):
        return []
    if dama is None:
        dama = evaluate_dama(board, cut, waits)
    honba, sticks = board.get("honba"), board.get("kyotaku")
    markers = board.get("dora_markers")
    if (not all(type(n) is int and 0 <= n <= 100 for n in (honba, sticks))
            or not isinstance(markers, list) or not 1 <= len(markers) <= 5
            or len(board.get("discards", [])) != 4 or len(board.get("melds", [])) != 4
            or not dama):
        return []
    try:
        hand = board["human_hand"]
        # Allocate distinct physical copies for the hand, indicators and public tiles.
        seen = Counter()
        def allocate(p):
            tid = _COPIES[p][seen[p]]
            seen[p] += 1
            return tid
        ids = [allocate(p) for p in hand]
        ids.pop(hand.index(cut))
        indicators = [allocate(p) for p in markers]
        for river in board["discards"]:
            for d in river:
                if not d.get("called"):
                    allocate(d["pai"])
        for calls in board["melds"]:
            for m in calls:
                for tile in m["tiles"]:
                    allocate(tile)

        options = []
        for w in waits:
            kinds = [p for p in _COPIES if mjai_to_deaka(p) == w["pai"]]
            if sum(len(_COPIES[p]) - seen[p] for p in kinds) != w["rem"]:
                return []
            options.extend((p, _COPIES[p][-1], len(_COPIES[p])-seen[p])
                           for p in kinds if len(_COPIES[p]) > seen[p])

        scores = board.get("scores")
        target = target_seat(scores)
        gap = scores[target] - scores[0] if target else None
        dealer = board["oya"]
        seat = WIND_CN.index(board["seat_winds"][0])
        evaluator = riichienv.HandEvaluator(sorted(ids))
        modes = [(reach, "立直" if reach else "默听")]
        left = board.get("live_left")
        if (include_alternative and not reach and type(left) is int and left >= 4 and isinstance(scores, list)
                and len(scores) == 4 and type(scores[0]) is int and scores[0] >= 1000):
            modes.append((True, "若改立直"))

        result = []
        for declare, mode in modes:
            rows = []
            for p, tile, copies in options:
                row = dict(pai=p, rem=copies)
                for tsumo, key in ((False, "ron"), (True, "tsumo")):
                    if not tsumo and furiten:
                        row[key] = None
                        continue
                    conditions = riichienv.Conditions(tsumo=tsumo, riichi=declare,
                        player_wind=seat, round_wind=WIND_CN.index(board["round_label"][0]), honba=honba)
                    score = evaluator.calc(tile, dora_indicators=indicators, conditions=conditions)
                    if not score.has_win_shape or score.pao_payer is not None:
                        return []
                    row[key] = _payments(score, tsumo, dealer, target, gap, sticks)
                rows.append(row)
            result.append(dict(mode=mode, rows=rows, target=target,
                               summary=_summary(cut, mode, rows, target)))
        return result
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, RuntimeError):
        return []

