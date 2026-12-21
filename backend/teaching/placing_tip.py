"""South-four point thresholds from the two actual tenpai lines."""

from backend.ai.satori_engine import TILE_CN
from backend.analysis.win_values import target_seat

_SEATS = ("自家", "下家", "对家", "上家")


def _tile(pai):
    # A normal five and a red five can be on opposite sides of the threshold.
    return ("普通" if pai in ("5m", "5p", "5s") else "") + TILE_CN[pai]


def _threshold(ron):
    """Distinguish a strict pass from a tie, for the specified winning tile."""
    if ron["other"] > 0:
        return 4, "荣和另外两家之一也能超过"
    if ron["other"] == 0:
        return 3, "荣和另两家之一同点，直击才能超过"
    if ron["direct"] > 0:
        return 2, "要直击才能超过"
    if ron["direct"] == 0:
        return 1, "直击也只能同点"
    return 0, f"直击还差{-ron['direct']}点"


def _example(left, right):
    # Match the exact winning tile. Different waits are comparable here only
    # when each line has just one live outcome, so we cannot cherry-pick a tile.
    pairs = [(a, b) for a in left for b in right if a["pai"] == b["pai"]]
    if not pairs and len(left) == len(right) == 1:
        pairs = [(left[0], right[0])]
    choices = []
    for rows in pairs:
        if not all(r["rem"] > 0 and r["ron"] for r in rows):
            continue  # Defer no-yaku waits to the ordinary listening tip.
        low, high = sorted(range(2), key=lambda i: rows[i]["ron"]["points"])
        a, b = (_threshold(rows[i]["ron"]) for i in (low, high))
        if b[0] <= a[0]:
            continue
        key = (b[0] > 1, min(r["rem"] for r in rows), b[0] - a[0])
        choices.append((key, rows, low, high, a[1], b[1]))
    return max(choices, key=lambda item: item[0], default=None)


def placing_tip(view, c, exp, ai_reach, user_reach) -> dict | None:
    """Compare one ordinary ron against a named opponent, never final placement."""
    if view.get("round_label") != "南4局":
        return None
    scores = view.get("scores")
    target = target_seat(scores)
    if not target or scores[target] <= scores[0]:
        return None
    gap = scores[target] - scores[0]
    sticks = view.get("kyotaku")
    if type(sticks) is not int or sticks < 0:
        return None
    left = view.get("live_left")
    if type(left) is int and left < 2:
        return None  # No ordinary later discard before the last-tile bonus.
    if ai_reach or user_reach:
        if scores[0] < 1000 or type(left) is not int or left < 4:
            return None
        # The first four uninterrupted draws may qualify for double riichi.
        if left >= 66 and not (view.get("discards") or [[]])[0] and not any(view.get("melds") or []):
            return None
    try:
        tables = []
        labels = []
        for side, declared in (("ai", ai_reach), ("user", user_reach)):
            if c[side+"_shanten"] != 0 or c[side+"_furiten"] is not False or not c[side+"_ukeire"]:
                return None
            # Never borrow a higher score from "若改立直" on a dama line.
            table = exp["values"][side][0]
            mode = "立直" if declared else "默听"
            if table["mode"] != mode or table["target"] != target:
                return None
            tables.append(table["rows"])
            label = "" if c["ai_pai"] == c["user_pai"] else "切" + TILE_CN[c[side+"_pai"]]
            labels.append(label + mode)
        example = _example(*tables)
        if not example:
            return None
        _, rows, low, high, need, gain = example
        base = f"落后{_SEATS[target]}{gap}点"
        if sticks:
            base += f"，场上有{sticks}根供托"
        same = rows[low]["pai"] == rows[high]["pai"]
        if same:
            base += f"，以荣和{_tile(rows[low]['pai'])}为例"
        if (ai_reach, user_reach)[low] or ((ai_reach or user_reach) and rows[high]["ron"]["other"] <= 0):
            base += "，不计一发和里宝"

        def line(i, effect):
            label = labels[i]
            if not same:
                label += "，荣和" + _tile(rows[i]["pai"]) + "收"
            # A standard riichi payment excludes hidden/conditional bonuses.
            points = rows[i]["ron"]["points"]
            qualifier = "至少" if (ai_reach, user_reach)[i] and rows[i]["ron"]["other"] > 0 else ""
            return f"{label}{qualifier}{points}点，{effect}。"

        return dict(lead=base + "，" + line(low, need), follow=line(high, gain))
    except (KeyError, IndexError, TypeError):
        return None
