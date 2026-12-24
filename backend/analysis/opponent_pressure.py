"""Seat pressure from public progress and an existing Satori defense snapshot."""
import math

_MIDDLE = {f"{rank}{suit}" for suit in "mps" for rank in range(3, 8)}


def _suits(tiles):
    return {p[1] for p in tiles if len(p) >= 2 and p[1] in "mps"}


def _meld_signals(board, river, melds):
    tiles = [p for m in melds for p in m.get("tiles", [])]
    dora = board.get("dora_tiles") or []
    if not dora and board.get("dora_markers"):
        from backend.engine.board_utils import dora_from_marker
        dora = [dora_from_marker(p) for p in board["dora_markers"]]
    if any(p.endswith("r") or p in dora for p in tiles):
        yield "副露宝牌"

    suits = _suits(tiles)
    if len(river) >= 6 and len(suits) == 1:
        discarded = _suits(d.get("pai", "") for d in river)
        if len(discarded) == 2 and suits.isdisjoint(discarded):
            yield "染手迹象"


def _public_progress(board, river, melds, reasons):
    turn = len(river)
    # Increasing per-turn hazard. Each completed group roughly doubles the odds.
    hazard = .03 + .011 * turn + .00185 * turn ** 2
    odds = math.expm1(hazard) * math.exp(.72 * len(melds))
    progress = odds / (1 + odds)
    if melds:
        reasons.append(f"{len(melds)}副露")

    recent = river[-4:]
    middle = sum(1 for d in recent if d.get("tsumogiri") is False
                 and d.get("pai", "").removesuffix("r") in _MIDDLE)
    if middle:
        progress += .02 * middle
        reasons.append("中张手切")
    elif not melds and len(recent) == 4 and all(d.get("tsumogiri") for d in recent):
        progress = max(.03, progress - .10)
        reasons.append("连续摸切")

    if melds:
        for signal in _meld_signals(board, river, melds):
            progress += .03
            reasons.append(signal)
    return min(1., progress)


def seat_riichi(seat_idx, *declarations):
    return any(flags and seat_idx < len(flags) and flags[seat_idx] for flags in declarations)


def estimate_opponent_pressure(board, seat_idx, mass, riichi=False) -> dict:
    """Return a display score, not a calibrated probability of tenpai."""
    model_p = 1. - math.exp(-1.25 * max(0., mass))
    board = board or {}
    riichi = riichi or seat_riichi(seat_idx, board.get("riichi_declared"))
    reasons = ["已立直"] if riichi else []
    rivers = board.get("discards") or []
    public_p = 0.
    if seat_idx < len(rivers):
        river = rivers[seat_idx]
        reasons.append(f"第{len(river)}巡")
        if not riichi:
            calls = board.get("melds") or []
            melds = calls[seat_idx] if seat_idx < len(calls) else []
            public_p = _public_progress(board, river, melds, reasons)

    if riichi:
        meter = min(100, round(68 + 32 * model_p))
    else:
        combined = 1. - (1. - public_p) * (1. - model_p)
        meter = min(96, round(100 * combined))
    level = "low" if meter < 30 else "mid" if meter < 60 else "hi"
    return dict(meter=meter, level=level, reasons=reasons)
