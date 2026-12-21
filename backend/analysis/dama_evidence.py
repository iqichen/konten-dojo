"""Yaku available on an ordinary ron after a closed-hand discard, without riichi."""

import re
from collections import Counter

import riichienv

from backend.engine.board_utils import WIND_CN
from backend.analysis.intent_analyzer import YAKU_CN
from backend.ai.satori_engine import TILE_CN, TILE_NAMES_37, tile136_to_mjai


# Preserve red fives in the actual hand. The wait set, by contrast, has 34 kinds.
_COPIES = {pai: [] for pai in TILE_NAMES_37}
for _tid in range(136):
    _COPIES[tile136_to_mjai(_tid)].append(_tid)


def evaluate_dama(board: dict, discard: str, waits: list[dict]) -> dict | None:
    """Check every structural wait, retaining exhausted kinds for inspection.

    Uses the rotated board at decision time. No river, hidden tiles, wall or
    simulation data enter this yaku test. The caller checks furiten separately.
    """
    if not isinstance(waits, list) or not 1 <= len(waits) <= 34:
        return None
    try:
        hand = board["human_hand"]
        if (not isinstance(hand, list) or len(hand) != 14 or discard not in hand
                or board["melds"][0] != [] or board["riichi_declared"][0] is not False):
            return None
        round_label = board["round_label"]
        if not re.fullmatch(r"[东南西北][1-4]局", round_label):
            return None
        seat = WIND_CN.index(board["seat_winds"][0])
        if "oya" in board and board["oya"] != (-seat) % 4:
            return None
        # Conditions defaults exclude riichi, tsumo, ippatsu, houtei, chankan etc.
        conditions = riichienv.Conditions(
            tsumo=False, riichi=False, player_wind=seat, round_wind=WIND_CN.index(round_label[0]),
        )

        ids = []
        for pai, n in Counter(hand).items():
            if n > len(_COPIES[pai]):
                return None
            ids.extend(_COPIES[pai][:n])
        counts = Counter(tid // 4 for tid in ids)  # The discard also remains visible.
        ids.remove(_COPIES[discard][0])
        evaluator = riichienv.HandEvaluator(sorted(ids))
        kinds = {TILE_NAMES_37[t]: t for t in evaluator.get_waits()}
        if len(kinds) != len(waits) or set(kinds) != {w["pai"] for w in waits}:
            return None

        with_yaku, without_yaku = [], []
        yaku_by_wait = {}
        live_yaku = []
        live_without = False
        example = ""
        for wait in waits:
            pai, rem = wait["pai"], wait["rem"]
            t = kinds[pai]
            if type(rem) is not int or not 0 <= rem <= 4 - counts[t]:
                return None
            # Any unused copy suffices. Even a red five cannot supply a yaku.
            tile = next(i for i in range(t * 4 + 3, t * 4 - 1, -1) if i not in ids)
            result = evaluator.calc(tile, conditions=conditions)
            if not result.has_win_shape:
                return None
            # A dora-only result may have han > 0. Only is_win checks for a yaku.
            if not result.is_win:
                without_yaku.append(pai)
                live_without |= rem > 0
                continue
            with_yaku.append(pai)
            yaku_by_wait[pai] = [YAKU_CN[y] for y in result.yaku if y in YAKU_CN]
            if rem > 0:
                live_yaku.append(pai)
                if not example:
                    name = next((YAKU_CN[y] for y in result.yaku if y in YAKU_CN), None)
                    if name:
                        example = f"{TILE_CN[pai]}可成{name}。"
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, RuntimeError, StopIteration):
        # Missing public fields, incompatible evaluator, or an inconsistent snapshot.
        return None

    if not live_yaku and not live_without:
        summary = "待牌已全部见尽。"
    elif not live_yaku:
        summary = "默听荣和时，未见待牌均无役。"
    elif not live_without:
        summary = "默听荣和时，未见待牌均有役。"
    else:
        names = "、".join(TILE_CN[p] for p in live_yaku)
        summary = f"默听荣和时，未见待牌中仅{names}有役。"
    return {
        "with_yaku": with_yaku,
        "yaku_by_wait": yaku_by_wait,
        "without_yaku": without_yaku,
        "summary": summary,
        "detail": example + "宝牌不算役。未计河底、抢杠等偶发役，振听另判。",
    }
