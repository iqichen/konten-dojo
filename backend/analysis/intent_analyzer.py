import random
from math import sqrt
from statistics import mean, stdev
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Tuple

import riichienv

from backend.engine.seat_history import serialize_events_by_seat as _serialize_events_by_seat
from backend.ai.satori_engine import (
    SatoriModel,
    TILE_NAMES_37,
    V4PlayerState,
    match_idx_to_legal,
    match_mjai_to_legal,
    mjai_to_deaka,
    tile136_to_mjai,
)

# Concise Simplified Chinese yaku names (excluding raw dora/aka/ura so strategic yaku stand out)
YAKU_CN: Dict[int, str] = {
    1: "门前自摸",
    2: "立直",
    3: "抢杠",
    4: "岭上开花",
    5: "海底摸月",
    6: "河底捞鱼",
    7: "役牌(白)",
    8: "役牌(发)",
    9: "役牌(中)",
    10: "自风",
    11: "场风",
    12: "断幺九",
    13: "一杯口",
    14: "平和",
    15: "混全带",
    16: "一气通贯",
    17: "三色同顺",
    18: "两立直",
    19: "三色同刻",
    20: "三杠子",
    21: "对对和",
    22: "三暗刻",
    23: "小三元",
    24: "混老头",
    25: "七对子",
    26: "纯全带",
    27: "混一色",
    28: "二杯口",
    29: "清一色",
    30: "一发",
    # 31=ドラ, 32=赤ドラ, 33=裏ドラ, 34=抜きドラ intentionally omitted from strategic yaku list
    35: "天和",
    36: "地和",
    37: "大三元",
    38: "四暗刻",
    39: "字一色",
    40: "绿一色",
    41: "清老頭",
    42: "国士无双",
    43: "小四喜",
    44: "四杠子",
    45: "九莲宝灯",
    47: "纯正九莲",
    48: "四暗刻单骑",
    49: "国士十三面",
    50: "大四喜",
}

# Strategic yaku priority boost when tie-breaking display order (put defining hand routes ahead of 门前自摸/一发)
_MINOR_YAKU = {1, 30}  # 门前自摸, 一发


_TILE_TO_T34: Dict[str, int] = {
    **{TILE_NAMES_37[i]: i for i in range(34)},
    "5mr": 4, "5pr": 13, "5sr": 22,
}


def _mjai_to_t34(pai: str) -> int:
    return _TILE_TO_T34[pai]


def count_visible_tiles(board: dict) -> List[int]:
    """Count public tiles plus our hand. Called discards already appear in the meld."""
    visible = [0] * 34
    for p in board.get("human_hand", []):
        visible[_mjai_to_t34(p)] += 1
    for river in board.get("discards", []):
        for d in river:
            if not d.get("called"):
                visible[_mjai_to_t34(d["pai"])] += 1
    for melds in board.get("melds", []):
        for m in melds:
            for t in m.get("tiles", []):
                visible[_mjai_to_t34(t)] += 1
    for dm in board.get("dora_markers", []):
        visible[_mjai_to_t34(dm)] += 1
    return visible


def _discard_shape(
    hand: List[int], discard: int, *, tenpai_only: bool = False,
) -> Tuple[int, List[int]]:
    """Return structural shanten and improving tile kinds, even if all copies are visible."""
    remaining = hand.copy()
    remaining.remove(discard)
    # Only the concealed tiles go to riichienv. It infers the fixed meld count
    # from their length. Red fives share a kind with the other fives.
    used_cnt = [0] * 34
    tiles_136 = []
    for t34 in remaining:
        if used_cnt[t34] >= 4:
            raise ValueError("同种牌不能超过四枚")
        tiles_136.append(t34 * 4 + used_cnt[t34])
        used_cnt[t34] += 1

    base_sh = int(riichienv.calculate_shanten(tiles_136))
    if tenpai_only and base_sh != 0:
        return base_sh, []
    improvements = []
    tiles_136.append(0)
    for t34, count in enumerate(used_cnt):
        if count >= 4:
            continue
        tiles_136[-1] = t34 * 4 + count
        if riichienv.calculate_shanten(tiles_136) < base_sh:
            improvements.append(t34)
    return base_sh, improvements


def compute_discard_ukeire(
    board: dict,
    discard_pai: str,
    include_tiles: bool = False,
    visible: Optional[List[int]] = None,
    include_waits: bool = False,
) -> Dict[str, Any]:
    """Count unseen improving tiles. Moving a discard from hand to river preserves visibility."""
    vis = count_visible_tiles(board) if visible is None else visible
    hand = [_mjai_to_t34(p) for p in board["human_hand"]]
    shanten, improvements = _discard_shape(hand, _mjai_to_t34(discard_pai))
    live = {t: 4 - vis[t] for t in improvements if vis[t] < 4}
    res: Dict[str, Any] = {"shanten": shanten, "ukeire": sum(live.values()), "ukeire_kinds": len(live)}
    if include_tiles:
        res["tiles"] = [{"pai": TILE_NAMES_37[t], "rem": n} for t, n in live.items()]
    if include_waits:
        # Exhausted waits still count for furiten.
        res["waits"] = [TILE_NAMES_37[t] for t in improvements] if shanten == 0 else []
    return res


def compute_discard_comparison(
    board: dict, ai_pai: str, user_pai: str, visible: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Compare shapes using only the decision-time view. Furiten means own discards only."""
    vis = count_visible_tiles(board) if visible is None else visible
    hand = [_mjai_to_t34(p) for p in board["human_hand"]]
    cuts = {"ai": _mjai_to_t34(ai_pai), "user": _mjai_to_t34(user_pai)}
    if len(hand) not in (2, 5, 8, 11, 14) or any(t not in hand for t in cuts.values()):
        raise ValueError("请提供可切牌的手牌及两张候选切牌")
    if len(vis) != 34 or any(not 0 <= n <= 4 for n in vis):
        raise ValueError("每种牌最多可见四枚")

    # The board is rotated to our seat. Called discards remain part of our history.
    own_river = {_mjai_to_t34(d["pai"]) for d in (board.get("discards") or [[]])[0]}
    result: Dict[str, Any] = {"ai_pai": ai_pai, "user_pai": user_pai, "tenpai_compare": None}
    effective = {}
    for side, cut in cuts.items():
        shanten, kinds = _discard_shape(hand, cut)
        effective[side] = {t: 4 - vis[t] for t in kinds if vis[t] < 4}
        result[f"{side}_shanten"] = shanten
        result[f"{side}_ukeire"] = sum(effective[side].values())
        result[f"{side}_waits"] = [
            {"pai": TILE_NAMES_37[t], "rem": 4 - vis[t]} for t in kinds
        ] if shanten == 0 else []
        result[f"{side}_furiten"] = (
            any(t == cut or t in own_river for t in kinds) if shanten == 0 else None
        )

    a, u = effective["ai"], effective["user"]
    draws = a | u
    result["ukeire_diff"] = result["ai_ukeire"] - result["user_ukeire"]
    for key, kinds in (("ai_only", a.keys() - u.keys()), ("user_only", u.keys() - a.keys()),
                       ("shared", a.keys() & u.keys())):
        result[key] = [{"pai": TILE_NAMES_37[t], "rem": draws[t]} for t in sorted(kinds)]
        result[key + "_total"] = sum(draws[t] for t in kinds)
    if result["ai_shanten"] != 1 or result["user_shanten"] != 1:
        return result

    # A follow-up discard must be a copy still in hand. Keep a red five if
    # possible, but display it when it is the only five of that suit left.
    forced_red = {}
    for side, first in (("ai", ai_pai), ("user", user_pai)):
        remaining = list(board["human_hand"])
        if first in remaining:
            remaining.remove(first)
        forced_red[side] = {
            _mjai_to_t34(p): p for p in remaining
            if p.endswith("r") and mjai_to_deaka(p) not in remaining
        }

    def wait_key(choice: dict):
        return choice["wait_rem"], not choice["furiten"], len(choice["waits"])

    def best_tenpai(after_draw: List[int], vis_after: List[int], side: str) -> Optional[dict]:
        first_cut = cuts[side]
        choices = []
        for discard in sorted(set(after_draw)):
            shanten, waits = _discard_shape(after_draw, discard, tenpai_only=True)
            if shanten != 0:
                continue
            choices.append({
                "discard": forced_red[side].get(discard, TILE_NAMES_37[discard]),
                "waits": [TILE_NAMES_37[w] for w in waits],
                "wait_rem": sum(4 - vis_after[w] for w in waits),
                "furiten": any(w in own_river or w == first_cut or w == discard for w in waits),
            })
        # A wider wait can cause furiten even when a different discard avoids it.
        best = max(choices, key=wait_key, default=None)
        if best and best["furiten"]:
            alt = max((c for c in choices if not c["furiten"]), key=wait_key, default=None)
            if alt:
                best["non_furiten_alt"] = alt
        return best

    rows = []
    weighted = {"ai": 0, "user": 0}
    for draw in sorted(draws):
        rem = draws[draw]
        vis_after = vis.copy()
        vis_after[draw] = min(4, vis[draw] + 1)
        row = {"draw_pai": TILE_NAMES_37[draw], "draw_rem": rem, "ai": None, "user": None}
        for side, cut in cuts.items():
            if draw in effective[side]:
                tiles = hand.copy()
                tiles.remove(cut)
                best = best_tenpai(tiles + [draw], vis_after, side)
                row[side] = best
                if best:
                    weighted[side] += rem * best["wait_rem"]
        rows.append(row)

    def impact(row: dict) -> int:
        diff = (row["ai"] or {}).get("wait_rem", 0) - (row["user"] or {}).get("wait_rem", 0)
        return abs(diff) * row["draw_rem"]

    result["tenpai_compare"] = {
        "ai_avg_waits": round(weighted["ai"] / result["ai_ukeire"], 1) if result["ai_ukeire"] else 0.0,
        "user_avg_waits": round(weighted["user"] / result["user_ukeire"], 1) if result["user_ukeire"] else 0.0,
        "rows": sorted(rows, key=impact, reverse=True),
    }
    return result


def _build_states_from_serialized(
    ev_strs_by_seat: List[List[str]],
    defer_last_seats: Optional[set] = None,
) -> List[V4PlayerState]:
    states = [V4PlayerState(i, quick_eval=True) for i in range(4)]
    for p in range(4):
        evs = ev_strs_by_seat[p]
        if defer_last_seats and p in defer_last_seats and evs:
            if len(evs) > 1:
                states[p].update_events(evs[:-1], encode_last=False)
            states[p].queue_events([evs[-1]])
        else:
            states[p].update_events(evs, encode_last=False)
    return states


def _extract_win_yaku_and_bare_pts(
    pre_hand: List[int],
    pre_melds: list,
    win_tile: int,
    dora_indicators: List[int],
    is_tsumo: bool,
    is_riichi: bool,
    player_wind: int,
    round_wind: int,
    fallback_pts: int,
) -> Tuple[List[int], int]:
    """Return (yaku_ids, bare_hand_points) stripping random ura-dora & ippatsu noise."""
    try:
        he = riichienv.HandEvaluator(pre_hand, pre_melds)
        cond = riichienv.Conditions(
            tsumo=is_tsumo,
            riichi=is_riichi,
            ippatsu=False,
            player_wind=player_wind,
            round_wind=round_wind,
        )
        res = he.calc(win_tile, dora_indicators=dora_indicators, conditions=cond, ura_indicators=[])
        if res.is_win:
            if is_tsumo:
                pts = res.tsumo_agari_ko * 3 if player_wind == 0 else (res.tsumo_agari_oya + res.tsumo_agari_ko * 2)
            else:
                pts = res.ron_agari
            return list(res.yaku), (int(pts) if pts and pts > 0 else fallback_pts)
    except Exception:
        pass
    return [], fallback_pts


def _soft_winsorize(delta: int, is_oya: bool) -> float:
    cap = 12000.0 if is_oya else 8000.0
    bounded = max(-cap, min(cap, delta))
    return bounded + (delta - bounded) * 0.3


def _soft_winsorized_mean(values: List[int], is_oya: bool) -> int:
    if not values:
        return 0
    return int(round(sum(_soft_winsorize(v, is_oya) for v in values) / len(values)))


def _parts(counts, units):
    """Largest remainders keep rounded shares at exactly 100%."""
    n = sum(counts)
    if not n:
        return [0] * len(counts)
    parts = [c * units // n for c in counts]
    order = sorted(range(len(counts)), key=lambda i: counts[i] * units % n, reverse=True)
    for i in order[:units - sum(parts)]:
        parts[i] += 1
    return parts


def _track_tenpai(game, action, seat):
    """Keep a lower bound between hand changes, stop at the first ready hand."""
    kind = action.action_type
    if kind == riichienv.ActionType.RIICHI:
        game["declared"] = True
    elif kind == riichienv.ActionType.DISCARD:
        obs = game["obs_map"][seat]
        distance = game["distance"]
        if distance is not None and not game["declared"]:
            if action.tile == obs.drawn_tile:
                return
            # A single tile replacement improves shanten by at most one.
            if distance > 1:
                game["distance"] -= 1
                return
        hand = list(obs.hand)
        hand.remove(action.tile)
        game["distance"] = 0 if game["declared"] else riichienv.calculate_shanten(hand)
        if game["distance"] == 0:
            game["tenpai_hand"] = (hand, list(game["env"].melds[seat]))
    elif kind != riichienv.ActionType.PASS:
        # Calls and kans invalidate the bound.
        game["distance"] = None


def _tenpai_yaku(snapshot, riichi, seat_wind, round_wind):
    # Sample one ron wait without incidental bonuses, once per non-winning hand.
    ids = {2} if riichi else set()
    if snapshot:
        hand, melds = snapshot
        evaluator = riichienv.HandEvaluator(hand, melds)
        wait = next(iter(evaluator.get_waits()), None)
        if wait is not None:
            tile = next((t for t in range(wait * 4, wait * 4 + 4) if t not in hand), None)
            if tile is not None:
                cond = riichienv.Conditions(tsumo=False, riichi=riichi,
                    player_wind=seat_wind, round_wind=round_wind)
                result = evaluator.calc(tile, conditions=cond)
                if result.is_win:
                    ids.update(y for y in result.yaku if y in YAKU_CN)
    return ids


def paired_summary(diffs):
    n = len(diffs)
    loss = sum(d < 0 for d in diffs)
    tie = sum(d == 0 for d in diffs)
    a, t, b = _parts([loss, tie, n - loss - tie], 100) if n else (None,) * 3
    return dict(paired_n=n, paired_baseline_better_pct=a, paired_tie_pct=t,
                paired_selected_better_pct=b,
                paired_ev_diff=round(mean(diffs)) if n >= 2 else None,
                paired_ev_ci95=round(1.96 * stdev(diffs) / sqrt(n)) if n >= 2 else None)


def _summarize_rollout_stats(
    ranked_options: List[dict],
    stats: Dict[int, dict],
    static_info: Dict[int, dict],
    is_oya: bool,
    *,
    model_tag: Optional[str] = None,
) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    if not ranked_options:
        return out
    baseline_idx = ranked_options[0]["action_idx"]
    baseline = stats[baseline_idx]["world_winsor_deltas"]
    for opt in ranked_options:
        aidx = opt["action_idx"]
        st = stats[aidx]
        n = st["n"]
        wins = st["wins"]
        counts = st.get("counts", Counter())
        deals = st["deal_ins"]
        draws = n - wins - deals - counts["tsumo"] - counts["other"]
        parts = _parts([wins, deals, counts["tsumo"], counts["other"], draws], 1000)
        win_rate, deal_in_rate, tsumo_rate, other_rate, draw_rate = [x / 10 for x in parts]

        def rate(count):
            return round(100 * count / n, 1) if n else 0.0

        route_n = wins + counts["tenpai_only"]
        routes = Counter(st["yaku_cnt"]) + st.get("tenpai_yaku", Counter())
        route_yaku = [{"name": YAKU_CN[y], "pct": round(100 * c / route_n)}
                      for y, c in routes.most_common(4) if route_n and c * 10 >= route_n]
        robust_win_pts = _soft_winsorized_mean(st["win_pts_list"], is_oya)
        worlds = st["world_winsor_deltas"]
        robust_ev = int(round(sum(worlds.values()) / n)) if n else 0
        riichi_rate = rate(st["riichis"])
        diffs = [worlds[r] - baseline[r] for r in worlds.keys() & baseline.keys()] if aidx != baseline_idx else []

        top_yaku = []
        if wins > 0 and st["yaku_cnt"]:
            ranked_yaku = sorted(
                st["yaku_cnt"].items(),
                key=lambda kv: (kv[1] * (0.75 if kv[0] in _MINOR_YAKU else 1.0), kv[1]),
                reverse=True,
            )
            for yid, cnt in ranked_yaku[:4]:
                pct = int(round(100.0 * cnt / wins))
                if pct >= 10:
                    top_yaku.append({"name": YAKU_CN[yid], "pct": pct})

        st_sh = static_info.get(aidx, {}).get("shanten")
        is_fold = (
            n > 0
            and win_rate < 6.0
            and deal_in_rate <= 12.0
            and riichi_rate < 15.0
            and opt.get("mjai_type") != "reach"
            and (st_sh is None or st_sh >= 1)
        )
        entry = {
            "action_idx": aidx,
            "sampling_revision": 2,
            "n_rollouts": n,
            "wins": wins,
            "deal_ins": deals,
            "avg_deal_in_pts": round(counts["loss"] / deals) if deals and counts["loss"] else None,
            "instant_deal_in_rate": rate(counts["instant"]),
            "later_deal_in_rate": rate(deals - counts["instant"]),
            "tsumo_loss_rate": tsumo_rate,
            "other_ron_rate": other_rate,
            "draw_rate": draw_rate,
            "tenpai_rate": rate(route_n),
            "draw_tenpai_rate": round(100 * counts["draw_ready"] / draws, 1) if draws else None,
            "rank_up_rate": rate(counts["up"]),
            "rank_down_rate": rate(counts["down"]),
            "route_yaku_n": route_n,
            "route_yaku": route_yaku,
            "win_rate": win_rate,
            "deal_in_rate": deal_in_rate,
            "robust_win_pts": robust_win_pts,
            "robust_ev": robust_ev,
            "riichi_rate": riichi_rate,
            "call_rate": rate(st["calls"]),
            "top_yaku": top_yaku,
            "is_fold": is_fold,
            "truncated": st["truncated"],
            **paired_summary(diffs),
        }
        entry.update(static_info.get(aidx, {}))
        if model_tag:
            entry["model_tag"] = model_tag
        if "outcomes" in st:
            entry["outcomes"] = st["outcomes"]
            entry["replies"] = st["replies"]
            entry["world_points"] = worlds
        out[aidx] = entry
    return out


def _next_discard(events, seat):
    """Second self-discard and intervening public discards, stopping at hand end."""
    first = True
    passed = set()
    for event in events:
        if event["type"] in ("hora", "ryukyoku", "end_kyoku", "start_kyoku"):
            break
        if event["type"] != "dahai":
            continue
        if event["actor"] != seat:
            if not first:
                passed.add(mjai_to_deaka(event["pai"]))
        elif first:
            first = False
        else:
            return event["pai"], event.get("tsumogiri"), passed
    return None


def _copy_raw_stats(st):
    return dict(st, win_pts_list=list(st["win_pts_list"]),
                world_winsor_deltas=dict(st["world_winsor_deltas"]),
                outcomes=dict(st["outcomes"]), replies=dict(st["replies"]),
                counts=Counter(st.get("counts", {})),
                tenpai_yaku=Counter(st.get("tenpai_yaku", {})),
                yaku_cnt=Counter(st["yaku_cnt"]))


def analyze_puzzle_options(
    pov_seat: int,
    board: dict,
    ranked_options: List[dict],
    *,
    public_worlds,
    policy_seed: int,
    cancel_check: Optional[Callable[[], bool]] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    on_partial: Optional[Callable[[Dict[int, Dict[str, Any]], int, int], None]] = None,
    model=None,
    world_offset: int = 0,
    seed_raw_stats: Optional[Dict[int, dict]] = None,
    raw_stats_out: Optional[Dict[int, dict]] = None,
) -> Optional[Dict[int, Dict[str, Any]]]:
    """Compare every option on the same reconstructed public worlds.

    Standalone callers use the same Satori policy as the puzzle generator.
    Supports immediate cancellation via cancel_check() and auto-scales batch size for GPU vs CPU.
    Returns dict keyed by action_idx (or None if cancelled).
    """
    if not public_worlds or policy_seed is None:
        raise ValueError("公开信息模拟仅接受完整重建的模拟局面")
    n_rollouts = len(public_worlds)
    if model is None:
        model = SatoriModel.get()
    model_tag = getattr(model, "tag", None)
    is_oya = int(public_worlds[0][0].oya) == pov_seat

    # Only trusted puzzle options carry precomputed public counts.
    static_info: Dict[int, dict] = {}
    vis = None
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if opt.get("mjai_type") in ("dahai", "reach") and opt.get("pai"):
            fields = ("shanten", "ukeire", "ukeire_kinds")
            if all(k in opt for k in fields):
                static_info[aidx] = {k: opt[k] for k in fields}
            else:
                if vis is None:
                    vis = count_visible_tiles(board)
                static_info[aidx] = compute_discard_ukeire(board, opt["pai"], visible=vis)
        else:
            static_info[aidx] = {}

    stats: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if seed_raw_stats is not None and aidx in seed_raw_stats:
            stats[aidx] = _copy_raw_stats(seed_raw_stats[aidx])
            continue
        world_winsor_deltas: Dict[int, float] = {}
        stats[aidx] = {
            "n": 0,
            "wins": 0,
            "deal_ins": 0,
            "win_pts_list": [],
            "truncated": 0,
            "world_winsor_deltas": world_winsor_deltas,
            "riichis": 0,
            "calls": 0,
            "counts": Counter(),
            "tenpai_yaku": Counter(),
            "yaku_cnt": Counter(),
            "outcomes": {},
            "replies": {},
        }

    chunk_cap = model.hw_profile["rollout_chunk_cap"]
    if chunk_cap > 0:
        size = max(10, min(20, chunk_cap // max(1, len(ranked_options))))
        chunk_ranges = [(s, min(n_rollouts, s + size)) for s in range(0, n_rollouts, size)]
    elif on_progress is None and on_partial is None:
        chunk_ranges = [(0, n_rollouts)]
    elif n_rollouts > 20:
        chunk_ranges = [(s, min(n_rollouts, s + 20)) for s in range(0, n_rollouts, 20)]
    else:
        chunk_ranges = [(0, n_rollouts)]

    max_ticks = 95
    for start_r, end_r in chunk_ranges:
        if cancel_check is not None and cancel_check():
            return None

        def _build_world_games(r: int):
            world_id = world_offset + r
            source, world_events = public_worlds[r]
            det_env = source.clone()
            world_ev_strs = _serialize_events_by_seat(world_events)
            world_log_len = len(det_env.mjai_log)
            world_round_key = (int(det_env.round_wind), int(det_env.kyoku_idx), int(det_env.honba))
            world_init_score = int(det_env.scores()[pov_seat])
            ahead = sum(v > world_init_score for v in det_env.scores())
            world_init_riichi = bool(det_env.riichi_declared[pov_seat])
            world_init_calls = len(det_env.melds[pov_seat])
            out_g = []
            for opt_i, opt in enumerate(ranked_options):
                g_env = det_env if opt_i == len(ranked_options) - 1 else det_env.clone()
                obs_map = {p: obs for p, obs in g_env.get_observations().items() if obs.legal_actions()}
                if pov_seat not in obs_map:
                    continue
                defer_seats = {p for p, ob in obs_map.items() if p != pov_seat and len(ob.legal_actions()) > 1}
                g_states = _build_states_from_serialized(world_ev_strs, defer_last_seats=defer_seats or None)
                forced_mjai = _opt_to_mjai(opt, g_states[pov_seat], pov_seat)
                if forced_mjai["type"] != opt.get("mjai_type"):
                    continue
                if forced_mjai["type"] == "hora":
                    # The observation disambiguates wins even if quick_eval has no mask.
                    if any(a.action_type == riichienv.ActionType.TSUMO for a in obs_map[pov_seat].legal_actions()):
                        forced_mjai["target"] = pov_seat
                    else:
                        forced_mjai["target"] = getattr(g_states[pov_seat], "last_discard_actor", None)
                forced_mjai_2 = None
                if opt.get("mjai_type") == "reach" and opt.get("pai"):
                    rpai = opt["pai"]
                    forced_mjai_2 = {
                        "type": "dahai",
                        "actor": pov_seat,
                        "pai": rpai,
                        "tsumogiri": (g_states[pov_seat].last_self_tsumo() == rpai),
                    }
                out_g.append({
                    "world": world_id,
                    "rngs": [random.Random(policy_seed + world_id * 7919 + p) for p in range(4)],
                    "opt_idx": opt["action_idx"],
                    "env": g_env,
                    "obs_map": obs_map,
                    "states": g_states,
                    "init_log_len": world_log_len,
                    "init_round_key": world_round_key,
                    "forced_mjai": forced_mjai,
                    "forced_mjai_2": forced_mjai_2,
                    "done": False,
                    "init_score": world_init_score,
                    "ahead": ahead,
                    "init_calls": world_init_calls,
                    "init_riichi": world_init_riichi,
                    "seat_wind": (pov_seat - int(det_env.oya)) % 4,
                    "tenpai_hand": None,
                    "distance": None,
                    "declared": world_init_riichi,
                })
            return out_g

        r_indices = list(range(start_r, end_r))
        games = []
        for g_list in model._encode_pool.map(_build_world_games, r_indices):
            games.extend(g_list)

        # Use the same policy that scored the options.
        for tick in range(max_ticks):
            if cancel_check is not None and cancel_check():
                return None
            active = [g for g in games if not g["done"]]
            if not active:
                break

            batch_items = []
            batch_refs = []  # (game_idx_in_active, seat, obs)
            step_actions = [{} for _ in active]

            for gi, g in enumerate(active):
                obs_map = g["obs_map"]
                forced = g["forced_mjai"] if tick == 0 else g["forced_mjai_2"]
                if forced is not None:
                    obs = obs_map.get(pov_seat)
                    try:
                        act = match_mjai_to_legal(obs, forced) if obs is not None else None
                    except (ValueError, LookupError, StopIteration):
                        act = None
                    expected = _FORCED_TYPES.get(forced["type"])
                    if forced["type"] == "hora":
                        expected = (riichienv.ActionType.TSUMO if forced["target"] == pov_seat
                                    else riichienv.ActionType.RON)
                    # The general matcher may fall back to a different discard,
                    # e.g. an ordinary five instead of a red five on a stale replay.
                    if (act is None or expected is None or act.action_type != expected
                            or (forced["type"] == "dahai" and tile136_to_mjai(act.tile) != forced["pai"])):
                        g["done"] = True
                        continue
                    step_actions[gi][pov_seat] = act
                    if tick:
                        g["forced_mjai_2"] = None
                for p, obs in obs_map.items():
                    evs = list(obs.new_events()) if tick > 0 else []
                    if p == pov_seat and forced is not None:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        continue

                    legal = obs.legal_actions()
                    if not legal:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        continue
                    if len(legal) == 1:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        step_actions[gi][p] = legal[0]
                        continue

                    if evs:
                        g["states"][p].queue_events(evs)
                    diff = "konten" if p == pov_seat else "saint"
                    batch_items.append((g["states"][p], p, diff))
                    batch_refs.append((gi, p, obs, legal))

            if batch_items:
                streams = [active[gi]["rngs"][p] for gi, p, _, _ in batch_refs]
                idx_results = model.evaluate_batch_indices(batch_items, rngs=streams)
                for (gi, p, obs, legal), (st_obj, actor, _), (chosen_idx, kan_tile_idx) in zip(batch_refs, batch_items, idx_results):
                    step_actions[gi][p] = match_idx_to_legal(legal, chosen_idx, kan_tile_idx, obs=obs, state=st_obj, actor=actor)

            for gi, g in enumerate(active):
                if g["done"]:
                    continue
                env = g["env"]
                acts = step_actions[gi]
                pov_act = acts.get(pov_seat)
                pov_winning = (
                    pov_act is not None
                    and pov_act.action_type in (riichienv.ActionType.TSUMO, riichienv.ActionType.RON)
                )
                if pov_winning:
                    pre_hand = list(env.hands[pov_seat])
                    pre_melds = list(env.melds[pov_seat])
                    pre_dora = list(env.dora_indicators)
                    pre_riichi = bool(env.riichi_declared[pov_seat])
                    pre_oya = int(env.oya)
                    pre_round_wind = int(env.round_wind)
                    pre_last_tile = env.last_discard
                    pre_drawn = env.drawn_tile

                if pov_act is not None and not g["tenpai_hand"]:
                    _track_tenpai(g, pov_act, pov_seat)

                g["obs_map"] = env.step(acts)

                # O(1) Rust integer check for round end (avoids 20,000 full Rust->Python mjai_log copies!)
                round_ended = (
                    env.done()
                    or bool(env.needs_initialize_next_round)
                    or (int(env.round_wind), int(env.kyoku_idx), int(env.honba)) != g["init_round_key"]
                )
                if not round_ended:
                    continue

                g["done"] = True
                st = stats[g["opt_idx"]]
                new_evs = env.mjai_log[g["init_log_len"]:]
                pov_riichi = g["init_riichi"]
                pov_called = g["init_calls"] > 0
                pov_dealt_in = False
                pov_won = False
                first_discard = True
                instant = False
                tsumo = other = False
                counts = st["counts"]

                for ev in new_evs:
                    et = ev.get("type")
                    if et == "end_kyoku":
                        break
                    if et in ("tsumo", "pon", "chi", "daiminkan", "ankan", "kakan"):
                        first_discard = False
                    if et == "reach" and ev.get("actor") == pov_seat:
                        pov_riichi = True
                    elif et in ("pon", "chi", "daiminkan") and ev.get("actor") == pov_seat:
                        pov_called = True
                    elif et == "hora":
                        actor = ev["actor"]
                        target = ev["target"]
                        deltas = ev.get("deltas", [0, 0, 0, 0])
                        if actor == pov_seat:
                            pov_won = True
                            st["wins"] += 1
                            raw_pts = max(0, int(deltas[pov_seat]))
                            bare_pts = raw_pts
                            if pov_winning:
                                is_tsumo = (actor == target)
                                raw_last = pre_last_tile[1] if isinstance(pre_last_tile, (tuple, list)) else pre_last_tile
                                raw_drawn = pre_drawn[1] if isinstance(pre_drawn, (tuple, list)) else pre_drawn
                                win_tid = raw_drawn if (is_tsumo and raw_drawn is not None) else raw_last
                                if win_tid is not None:
                                    p_wind = (pov_seat - pre_oya) % 4
                                    yakus, bare_pts = _extract_win_yaku_and_bare_pts(
                                        pre_hand,
                                        pre_melds,
                                        int(win_tid),
                                        pre_dora,
                                        is_tsumo,
                                        pre_riichi,
                                        p_wind,
                                        pre_round_wind,
                                        raw_pts,
                                    )
                                    for yid in set(yakus):
                                        if yid in YAKU_CN:
                                            st["yaku_cnt"][yid] += 1
                            st["win_pts_list"].append(bare_pts)
                        elif target == pov_seat and actor != pov_seat:
                            pov_dealt_in = True
                            instant |= first_discard
                            counts["loss"] += max(0, -int(deltas[pov_seat]))
                        elif actor == target:
                            tsumo = True
                        else:
                            other = True

                if pov_dealt_in:
                    st["deal_ins"] += 1
                counts["instant"] += instant
                counts["tsumo"] += tsumo and not pov_won
                counts["other"] += other and not pov_won and not pov_dealt_in
                draw = not (pov_won or pov_dealt_in or tsumo or other)
                if not pov_won:
                    snapshot = g["tenpai_hand"]
                    if draw or g["distance"] is None:
                        hand = list(env.hands[pov_seat])
                        ready = len(hand) % 3 == 1 and (pov_riichi or riichienv.calculate_shanten(hand) == 0)
                        if ready and not snapshot:
                            snapshot = (hand, list(env.melds[pov_seat]))
                        counts["draw_ready"] += draw and ready
                    if pov_riichi or snapshot:
                        counts["tenpai_only"] += 1
                        st["tenpai_yaku"].update(_tenpai_yaku(
                            snapshot, pov_riichi, g["seat_wind"], g["init_round_key"][0]))
                st["n"] += 1
                final = env.scores()
                delta = int(final[pov_seat]) - g["init_score"]
                change = g["ahead"] - sum(v > final[pov_seat] for v in final)
                counts["up"] += change > 0
                counts["down"] += change < 0
                st["replies"][g["world"]] = _next_discard(new_evs, pov_seat)
                st["outcomes"][g["world"]] = dict(win=pov_won, instant=instant,
                    later=pov_dealt_in and not instant, up=change > 0, down=change < 0)
                st["world_winsor_deltas"][g["world"]] = _soft_winsorize(delta, is_oya)
                if pov_riichi and not g["init_riichi"]:
                    st["riichis"] += 1
                if pov_called and g["init_calls"] == 0:
                    st["calls"] += 1

        for g in games:
            if not g["done"]:
                stats[g["opt_idx"]]["truncated"] += 1

        if on_progress is not None:
            on_progress(world_offset + end_r)
        if on_partial is not None and end_r < n_rollouts:
            on_partial(_summarize_rollout_stats(ranked_options, stats, static_info, is_oya,
                                                model_tag=model_tag), world_offset + end_r, world_offset + n_rollouts)

    if raw_stats_out is not None:
        raw_stats_out.update({idx: _copy_raw_stats(st) for idx, st in stats.items()})
    return _summarize_rollout_stats(ranked_options, stats, static_info, is_oya, model_tag=model_tag)


_FORCED_TYPES = {
    "dahai": riichienv.ActionType.DISCARD,
    "reach": riichienv.ActionType.RIICHI,
    "pon": riichienv.ActionType.PON,
    "chi": riichienv.ActionType.CHI,
    "daiminkan": riichienv.ActionType.DAIMINKAN,
    "ankan": riichienv.ActionType.ANKAN,
    "kakan": riichienv.ActionType.KAKAN,
    "ryukyoku": riichienv.ActionType.KYUSHU_KYUHAI,
    "none": riichienv.ActionType.PASS,
}


def _opt_to_mjai(opt: dict, state, actor: int) -> dict:
    mtype = opt.get("mjai_type")
    if mtype == "hora":
        target = getattr(state, "last_discard_actor", None)
        hand = getattr(getattr(state, "_rs", None), "tehai", None)
        if hand is not None:
            size = sum(hand) if len(hand) == 34 else len(hand)
            is_tsumo = size % 3 == 2
        else:
            mask = getattr(state, "cached_mask", None)
            is_tsumo = bool(mask[45]) if mask is not None and len(mask) > 45 else target is None
        return {"type": "hora", "actor": actor, "target": actor if is_tsumo else target}
    if mtype == "dahai":
        pai = opt["pai"]
        tsumogiri = (state.last_self_tsumo() == pai)
        return {"type": "dahai", "actor": actor, "pai": pai, "tsumogiri": tsumogiri}
    if mtype == "reach":
        return {"type": "reach", "actor": actor}
    if mtype in ("pon", "chi", "daiminkan", "ankan", "kakan"):
        d = {"type": mtype, "actor": actor, "consumed": opt.get("consumed", [])}
        if opt.get("pai"):
            d["pai"] = opt["pai"]
        return d
    if mtype == "ryukyoku":
        return {"type": "ryukyoku"}
    return {"type": "none"}
