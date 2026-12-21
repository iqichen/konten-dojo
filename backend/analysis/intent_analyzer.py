import json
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
) -> Dict[str, Any]:
    """Count unseen improving tiles. Moving a discard from hand to river preserves visibility."""
    vis = count_visible_tiles(board) if visible is None else visible
    hand = [_mjai_to_t34(p) for p in board["human_hand"]]
    shanten, improvements = _discard_shape(hand, _mjai_to_t34(discard_pai))
    live = {t: 4 - vis[t] for t in improvements if vis[t] < 4}
    res: Dict[str, Any] = {"shanten": shanten, "ukeire": sum(live.values()), "ukeire_kinds": len(live)}
    if include_tiles:
        res["tiles"] = [{"pai": TILE_NAMES_37[t], "rem": n} for t, n in live.items()]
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


def _is_non_furiten_tenpai(hand_tids: List[int], disc_t34: set) -> bool:
    """Reject waits ruled out by the sampled player's public discard history."""
    if int(riichienv.calculate_shanten(hand_tids)) != 0:
        return False
    used = Counter(t // 4 for t in hand_tids)
    for t34 in disc_t34:
        if used[t34] >= 4:
            continue
        cand_tid = t34 * 4 + min(3, used[t34])
        if int(riichienv.calculate_shanten(hand_tids + [cand_tid])) == -1:
            return False
    return True


def _sampling_context(events, pov_seat, hands):
    """Trace the source of each surviving private tile through the public actions.

    A duplicate tile drawn and immediately discarded cannot be replaced in
    retrospect, even if its other copy is still in the concealed hand.
    """
    context = {}
    for p in range(4):
        if p == pov_seat or not events or events[0]["type"] != "start_kyoku":
            continue
        # (event index, initial-hand offset). Later private draws have no offset.
        slots = {}
        for i, tile in enumerate(events[0]["tehais"][p]):
            slots.setdefault(tile, []).append((0, i))
        accepted, blocked = False, set()
        valid = True
        for i, e in enumerate(events[1:], 1):
            kind = e["type"]
            if kind == "dahai" and (e["actor"] == p or (accepted and i < len(events)-1)):
                # A final discard may still have a pending ron response.
                blocked.add(_mjai_to_t34(e["pai"]))
            if e.get("actor") != p:
                continue
            if kind == "tsumo":
                slots.setdefault(e["pai"], []).append((i, None))
            elif kind == "reach_accepted":
                accepted = True
            elif kind == "ankan" and accepted:
                # A post-riichi kan would require proving that the wait was unchanged.
                valid = False
                break
            elif kind in ("dahai", "chi", "pon", "ankan", "daiminkan", "kakan"):
                used = [e["pai"]] if kind in ("dahai", "kakan") else e["consumed"]
                for tile in used:
                    sources = slots.get(tile)
                    drawn = kind == "dahai" and e.get("tsumogiri")
                    prev = i-1
                    while drawn and prev > 0 and events[prev]["type"] in ("reach","dora"):
                        prev -= 1
                    if not sources or (drawn and sources[-1][0] != prev):
                        valid = False
                        break
                    sources.pop(-1 if drawn else 0)
                if not valid:
                    break
        if valid and Counter({tile:len(v) for tile,v in slots.items() if v}) == Counter(
                tile136_to_mjai(t) for t in hands[p]):
            context[p] = (slots, blocked)
    return context


def _replace_private_slots(events, seat, slots, new_hand):
    """Change only the sources of removed tiles. Preserve all intervening discards."""
    old = Counter({tile:len(sources) for tile,sources in slots.items() if sources})
    new = Counter(tile136_to_mjai(t) for t in new_hand)
    replacements = iter((new - old).elements())
    for tile, n in (old - new).items():
        for event, pos in slots[tile][:n]:
            if event:
                events[event]["pai"] = next(replacements)
            else:
                events[0]["tehais"][seat][pos] = next(replacements)


def _perturb_opponents_minimal(
    base_env: riichienv.RiichiEnv,
    base_events: List[dict],
    pov_seat: int,
    rng: random.Random,
    context=None,
) -> Tuple[riichienv.RiichiEnv, List[dict]]:
    """Conditional hidden-hand perturbation anchored to the original hands:
    - Uncommitted opponents swap k in [1, min(L // 2, L - 4)] tiles.
    - Seats with pending responses must keep the original physical copies.
    - Uniform constraints: exact same shanten (new_sh == orig_sh), never inject own river discards,
    and sampled riichi waits exclude own discards and confirmed passed tiles.
    Fall back to the original hand when no valid exchange is found.
    """
    env = base_env.clone()
    dora_set = set(env.dora_indicators)
    wall = list(env.wall)
    mutable_idxs = [i for i, tid in enumerate(wall) if tid not in dora_set]

    opp_seats = [p for p in range(4) if p != pov_seat]
    # RiichiEnv caches a claim's physical tile IDs when a discard occurs.
    # Assigning env.hands does not recompute those claims. A competing caller
    # could otherwise consume a tile that was already moved into the wall.
    pending = set(env.current_claims)
    old_hands = {p: list(env.hands[p]) for p in opp_seats}
    if context is None:
        context = _sampling_context(base_events, pov_seat, old_hands)
    pool = [wall[i] for i in mutable_idxs]
    rng.shuffle(pool)

    new_hands: Dict[int, List[int]] = {}
    for p in opp_seats:
        hand = old_hands[p]
        L = len(hand)
        max_swap = max(0, min(L // 2, L - 4))
        if p in pending or max_swap <= 0 or p not in context:
            new_hands[p] = list(hand)
            continue

        orig_sh = int(riichienv.calculate_shanten(hand))
        is_riichi = bool(env.riichi_declared[p])
        disc_t34 = {tid // 4 for tid in env.discards[p]}
        forbidden_waits = disc_t34 | context[p][1]
        k = rng.randint(1, max_swap)

        drop_idxs = set(rng.sample(range(L), k))
        kept = [hand[i] for i in range(L) if i not in drop_idxs]
        dropped = [hand[i] for i in range(L) if i in drop_idxs]
        old_t34_sorted = sorted(t // 4 for t in hand)

        cand_pool = [t for t in pool if (t // 4) not in disc_t34]
        picked_add = None
        if len(cand_pool) >= k:
            max_tries = 150 if (orig_sh == 0 or is_riichi) else 65
            for _ in range(max_tries):
                cand_add = rng.sample(cand_pool, k)
                cand_hand = kept + cand_add
                if sorted(t // 4 for t in cand_hand) == old_t34_sorted:
                    continue
                if is_riichi:
                    if _is_non_furiten_tenpai(cand_hand, forbidden_waits):
                        picked_add = cand_add
                        break
                else:
                    if int(riichienv.calculate_shanten(cand_hand)) == orig_sh:
                        picked_add = cand_add
                        break

        if picked_add is not None:
            for tid in picked_add:
                pool.remove(tid)
            pool.extend(dropped)
            new_hands[p] = sorted(kept + picked_add)
        else:
            new_hands[p] = list(hand)

    rng.shuffle(pool)
    hands_list = [list(env.hands[p]) for p in range(4)]
    for p in opp_seats:
        hands_list[p] = new_hands[p]
    if any(not set(action.consume_tiles or ()).issubset(hands_list[p])
           for p, actions in env.current_claims.items() for action in actions):
        raise ValueError("鸣牌动作与手中的实体牌不符，已停止本题原局推演")
    env.hands = hands_list
    for wi, tid in zip(mutable_idxs, pool):
        wall[wi] = tid
    env.wall = wall

    # Fast targeted shallow copy (15x faster than copy.deepcopy; only start_kyoku tehais & opp tsumo mutate)
    mod_events = []
    for ev in base_events:
        t = ev.get("type")
        if t == "start_kyoku":
            ev2 = dict(ev)
            ev2["tehais"] = [list(h) for h in ev["tehais"]]
            mod_events.append(ev2)
        elif t == "tsumo" and ev.get("actor") != pov_seat:
            mod_events.append(dict(ev))
        else:
            mod_events.append(ev)
    for p in opp_seats:
        if new_hands[p] == old_hands[p]:
            continue
        _replace_private_slots(mod_events, p, context[p][0], new_hands[p])
    return env, mod_events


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


def paired_summary(diffs):
    n = len(diffs)
    return dict(paired_n=n,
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
        win_rate = round(100.0 * wins / n, 1) if n else 0.0
        deal_in_rate = round(100.0 * st["deal_ins"] / n, 1) if n else 0.0
        robust_win_pts = _soft_winsorized_mean(st["win_pts_list"], is_oya)
        worlds = st["world_winsor_deltas"]
        robust_ev = int(round(sum(worlds.values()) / n)) if n else 0
        riichi_rate = round(100.0 * st["riichis"] / n, 1) if n else 0.0
        call_rate = round(100.0 * st["calls"] / n, 1) if n else 0.0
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
            "win_rate": win_rate,
            "deal_in_rate": deal_in_rate,
            "robust_win_pts": robust_win_pts,
            "robust_ev": robust_ev,
            "riichi_rate": riichi_rate,
            "call_rate": call_rate,
            "top_yaku": top_yaku,
            "is_fold": is_fold,
            "truncated": st["truncated"],
            "early_stopped": st.get("early_stopped", False),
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


def analyze_puzzle_options(
    base_env: riichienv.RiichiEnv,
    kyoku_events: List[dict],
    pov_seat: int,
    board: dict,
    ranked_options: List[dict],
    n_rollouts: int = 100,
    cancel_check: Optional[Callable[[], bool]] = None,
    on_partial: Optional[Callable[[Dict[int, Dict[str, Any]], int, int], None]] = None,
    force_all_options: bool = False,
    public_worlds=None,
    policy_seed=None,
    *,
    model=None,
) -> Optional[Dict[int, Dict[str, Any]]]:
    """Run batched rollouts with the puzzle's policy and common random numbers.

    Standalone callers use the same Satori policy as the puzzle generator.
    Supports immediate cancellation via cancel_check() and auto-scales batch size for GPU vs CPU.
    Returns dict keyed by action_idx (or None if cancelled).
    """
    if public_worlds is not None:
        if base_env is not None or len(public_worlds) != n_rollouts or policy_seed is None:
            raise ValueError("公开推演仅接受完整重建的模拟局面")
        base_env = public_worlds[0][0]
        force_all_options = True
    if model is None:
        model = SatoriModel.get()
    model_tag = getattr(model, "tag", None)
    is_oya = int(base_env.oya) == pov_seat

    # 1) Exact 0ms static ukeire for discard options
    static_info: Dict[int, dict] = {}
    vis = None
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if opt.get("mjai_type") in ("dahai", "reach") and opt.get("pai"):
            if "shanten" in opt and "ukeire" in opt:
                static_info[aidx] = {k: opt[k] for k in ("shanten", "ukeire", "ukeire_kinds", "tiles") if k in opt}
            else:
                if vis is None:
                    vis = count_visible_tiles(board)
                static_info[aidx] = compute_discard_ukeire(board, opt["pai"], visible=vis)
        else:
            static_info[aidx] = {}

    # 2) Run N_rollouts x N_options in hardware-optimal chunks
    base_seed = policy_seed if public_worlds is not None else random.randint(1, 2_000_000_000)
    stats: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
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
            "yaku_cnt": Counter(),
        }
        if public_worlds is not None:
            stats[aidx]["outcomes"] = {}
            stats[aidx]["replies"] = {}

    # Weak options participate only in the first chunk, when comparing many options.
    deep_opt_idxs = {
        opt["action_idx"] for oi, opt in enumerate(ranked_options)
        if force_all_options or oi < 2 or abs(float(opt.get("q_diff", 0.0) or 0.0)) < 2.0
    }
    has_weak = any(o["action_idx"] not in deep_opt_idxs for o in ranked_options)
    chunk_cap = model.hw_profile["rollout_chunk_cap"]
    if chunk_cap <= 0:
        if on_partial is not None and n_rollouts > 120:
            step_r = 100
            chunk_ranges = [(s, min(n_rollouts, s + step_r)) for s in range(0, n_rollouts, step_r)]
        elif n_rollouts > 24 and (on_partial is not None or has_weak):
            chunk_ranges = [(0, 20), (20, n_rollouts)]
        else:
            chunk_ranges = [(0, n_rollouts)]
    else:
        cs = max(10, min(20, chunk_cap // max(1, len(ranked_options))))
        chunk_ranges = [(s, min(n_rollouts, s + cs)) for s in range(0, n_rollouts, cs)]
    max_ticks = 95
    sampling_context = (_sampling_context(kyoku_events, pov_seat, base_env.hands)
                        if public_worlds is None else None)
    if len(chunk_ranges) > 1:
        for idx in stats.keys() - deep_opt_idxs:
            stats[idx]["early_stopped"] = True

    for chunk_idx, (start_r, end_r) in enumerate(chunk_ranges):
        if cancel_check is not None and cancel_check():
            return None
        active_opts = ranked_options if chunk_idx == 0 else [
            o for o in ranked_options if o["action_idx"] in deep_opt_idxs
        ]
        if not active_opts:
            break

        def _build_world_games(r: int):
            if public_worlds is None:
                rng_r = random.Random(base_seed + r * 7919)
                det_env, world_events = _perturb_opponents_minimal(
                    base_env, kyoku_events, pov_seat, rng_r, sampling_context)
            else:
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
            for opt_i, opt in enumerate(active_opts):
                g_env = det_env if opt_i == len(active_opts) - 1 else det_env.clone()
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
                    "world": r,
                    "rngs": ([random.Random(base_seed + r*7919 + p) for p in range(4)]
                             if public_worlds is not None else None),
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
                })
            return out_g

        r_indices = list(range(start_r, end_r))
        games = []
        for g_list in model._encode_pool.map(_build_world_games, r_indices):
            games.extend(g_list)

        # 3) Step all games in this chunk with the same policy that scored the options.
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
                if public_worlds is None:
                    idx_results = model.evaluate_batch_indices(batch_items)
                else:
                    streams = [active[gi]["rngs"][p] for gi,p,_,_ in batch_refs]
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

                if pov_dealt_in:
                    st["deal_ins"] += 1
                st["n"] += 1
                delta = int(env.scores()[pov_seat]) - g["init_score"]
                if public_worlds is not None:
                    final = env.scores()
                    change = g["ahead"] - sum(v > final[pov_seat] for v in final)
                    st["replies"][g["world"]] = _next_discard(new_evs, pov_seat)
                    st["outcomes"][g["world"]] = dict(win=pov_won, instant=instant,
                        later=pov_dealt_in and not instant, up=change > 0, down=change < 0)
                st["world_winsor_deltas"][g["world"]] = _soft_winsorize(delta, is_oya)
                if pov_riichi and not g["init_riichi"]:
                    st["riichis"] += 1
                if pov_called and g["init_calls"] == 0:
                    st["calls"] += 1

        # Count any rare unfinished games cleanly
        for g in games:
            if not g["done"]:
                stats[g["opt_idx"]]["truncated"] += 1

        # Emit progressive partial result right after first chunk!
        if on_partial is not None and end_r < n_rollouts:
            on_partial(_summarize_rollout_stats(ranked_options, stats, static_info, is_oya,
                                                model_tag=model_tag), end_r, n_rollouts)

    # 4) Format clean outlier-resistant results per option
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
