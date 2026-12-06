import json
import random
from collections import Counter
from typing import Any, Callable, Dict, List, Optional, Tuple

import riichienv

from mortal_engine import (
    MortalModel,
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
    """Count all visible copies of each 34-tile index across hand, rivers, melds, and dora markers."""
    visible = [0] * 34
    for p in board.get("human_hand", []):
        visible[_mjai_to_t34(p)] += 1
    for s in range(4):
        for d in board.get("discards", [[], [], [], []])[s]:
            if not d.get("called"):
                visible[_mjai_to_t34(d["pai"])] += 1
        for m in board.get("melds", [[], [], [], []])[s]:
            for t in m.get("tiles", []):
                visible[_mjai_to_t34(t)] += 1
    for dm in board.get("dora_markers", []):
        visible[_mjai_to_t34(dm)] += 1
    return visible


def compute_discard_ukeire(
    board: dict,
    discard_pai: str,
    include_tiles: bool = False,
    visible: Optional[List[int]] = None,
) -> Dict[str, Any]:
    """Exact 0ms post-discard shanten and remaining unseen effective tile count (ukeire)."""
    hand = list(board.get("human_hand", []))
    if discard_pai in hand:
        hand.remove(discard_pai)
    else:
        d = mjai_to_deaka(discard_pai)
        for i, x in enumerate(hand):
            if mjai_to_deaka(x) == d:
                hand.pop(i)
                break

    if visible is None:
        visible = count_visible_tiles(board)

    # Build 136-tile IDs for remaining closed hand
    used_cnt = [0] * 34
    tiles_136 = []
    for p in hand:
        t34 = _mjai_to_t34(p)
        tiles_136.append(t34 * 4 + min(3, used_cnt[t34]))
        used_cnt[t34] += 1

    base_sh = int(riichienv.calculate_shanten(tiles_136))
    ukeire = 0
    kinds = 0
    eff_tiles = []
    test_tiles = tiles_136 + [0]
    for t34 in range(34):
        rem = 4 - visible[t34]
        if rem <= 0 or used_cnt[t34] >= 4:
            continue
        test_tiles[-1] = t34 * 4 + used_cnt[t34]
        if int(riichienv.calculate_shanten(test_tiles)) < base_sh:
            ukeire += rem
            kinds += 1
            if include_tiles:
                eff_tiles.append({"pai": TILE_NAMES_37[t34], "rem": rem})

    res: Dict[str, Any] = {"shanten": base_sh, "ukeire": ukeire, "ukeire_kinds": kinds}
    if include_tiles:
        res["tiles"] = eff_tiles
    return res


def _serialize_events_by_seat(kyoku_events: List[dict]) -> List[List[str]]:
    """Pre-serialize MJAI events once per seat so multiple options reuse identical JSON strings."""
    by_seat: List[List[str]] = [[], [], [], []]
    for ev in kyoku_events:
        t = ev.get("type")
        if t == "start_kyoku":
            tehais = ev["tehais"]
            for p in range(4):
                ev_p = dict(ev)
                ev_p["tehais"] = [
                    tehais[s] if s == p else ["?"] * len(tehais[s])
                    for s in range(4)
                ]
                by_seat[p].append(json.dumps(ev_p, separators=(",", ":")))
        elif t == "tsumo":
            actor = ev.get("actor")
            full_s = json.dumps(ev, separators=(",", ":"))
            masked_s = json.dumps({"type": "tsumo", "actor": actor, "pai": "?"}, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(full_s if p == actor else masked_s)
        else:
            raw_s = json.dumps(ev, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(raw_s)
    return by_seat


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
    """Verify a 0-shanten hand has no winning wait in the player's own discards."""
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


def _perturb_opponents_minimal(
    base_env: riichienv.RiichiEnv,
    base_events: List[dict],
    pov_seat: int,
    rng: random.Random,
) -> Tuple[riichienv.RiichiEnv, List[dict]]:
    """Minimalist, zero-yaku-bias hidden-hand perturbation:
    - Each opponent swaps k in [1, min(L // 2, L - 4)] tiles (always keeps >=50% and >=4 original tiles).
    - Uniform constraints: exact same shanten (new_sh == orig_sh), never inject own river discards,
      and already-riichi opponents stay non-furiten tenpai. Lossless fallback to original hand.
    """
    env = base_env.clone()
    dora_set = set(env.dora_indicators)
    wall = list(env.wall)
    mutable_idxs = [i for i, tid in enumerate(wall) if tid not in dora_set]

    opp_seats = [p for p in range(4) if p != pov_seat]
    old_hands = {p: list(env.hands[p]) for p in opp_seats}
    pool = [wall[i] for i in mutable_idxs]
    rng.shuffle(pool)

    new_hands: Dict[int, List[int]] = {}
    for p in opp_seats:
        hand = old_hands[p]
        L = len(hand)
        max_swap = max(0, min(L // 2, L - 4))
        if max_swap <= 0:
            new_hands[p] = list(hand)
            continue

        orig_sh = int(riichienv.calculate_shanten(hand))
        is_riichi = bool(env.riichi_declared[p])
        disc_t34 = {tid // 4 for tid in env.discards[p]}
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
                    if _is_non_furiten_tenpai(cand_hand, disc_t34):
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
        old_mjai = Counter(tile136_to_mjai(t) for t in old_hands[p])
        repl_queue = [tile136_to_mjai(t) for t in new_hands[p]]
        r_idx = 0
        for ev in reversed(mod_events):
            if r_idx >= len(repl_queue):
                break
            t = ev.get("type")
            if t == "tsumo" and ev.get("actor") == p:
                pai = ev["pai"]
                if old_mjai[pai] > 0:
                    old_mjai[pai] -= 1
                    ev["pai"] = repl_queue[r_idx]
                    r_idx += 1
            elif t == "start_kyoku":
                teh = ev["tehais"][p]
                for i in range(len(teh) - 1, -1, -1):
                    if r_idx >= len(repl_queue):
                        break
                    pai = teh[i]
                    if old_mjai[pai] > 0:
                        old_mjai[pai] -= 1
                        teh[i] = repl_queue[r_idx]
                        r_idx += 1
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


def _soft_winsorized_mean(values: List[int], is_oya: bool) -> int:
    """Scheme 2: Soft-Winsorized mean compressing extreme swings beyond Mangan
    (±12000 oya, ±8000 ko) by 0.3x so rare Baiman/Yakuman flukes don't skew estimates.
    """
    if not values:
        return 0
    cap = 12000.0 if is_oya else 8000.0
    total = 0.0
    for d in values:
        if d > cap:
            total += cap + (d - cap) * 0.3
        elif d < -cap:
            total += -cap + (d + cap) * 0.3
        else:
            total += float(d)
    return int(round(total / len(values)))


def _summarize_rollout_stats(
    ranked_options: List[dict],
    stats: Dict[int, dict],
    static_info: Dict[int, dict],
    is_oya: bool,
) -> Dict[int, Dict[str, Any]]:
    out: Dict[int, Dict[str, Any]] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        st = stats[aidx]
        n = max(1, st["n"])
        wins = st["wins"]
        win_rate = round(100.0 * wins / n, 1)
        deal_in_rate = round(100.0 * st["deal_ins"] / n, 1)
        robust_win_pts = _soft_winsorized_mean(st["win_pts_list"], is_oya) if st["win_pts_list"] else 0
        robust_ev = _soft_winsorized_mean(st["round_deltas"], is_oya)
        riichi_rate = round(100.0 * st["riichis"] / n, 1)
        call_rate = round(100.0 * st["calls"] / n, 1)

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

        entry = {
            "action_idx": aidx,
            "n_rollouts": n,
            "win_rate": win_rate,
            "deal_in_rate": deal_in_rate,
            "robust_win_pts": robust_win_pts,
            "robust_ev": robust_ev,
            "riichi_rate": riichi_rate,
            "call_rate": call_rate,
            "top_yaku": top_yaku,
            "is_fold": win_rate < 6.0 and deal_in_rate <= 12.0,
        }
        entry.update(static_info.get(aidx, {}))
        out[aidx] = entry
    return out


def analyze_puzzle_options(
    base_env: riichienv.RiichiEnv,
    kyoku_events: List[dict],
    pov_seat: int,
    board: dict,
    ranked_options: List[dict],
    n_rollouts: int = 50,
    cancel_check: Optional[Callable[[], bool]] = None,
    on_partial: Optional[Callable[[Dict[int, Dict[str, Any]], int, int], None]] = None,
    force_all_options: bool = False,
) -> Optional[Dict[int, Dict[str, Any]]]:
    """Run batched Mortal-S42 Monte Carlo rollouts with Common Random Numbers for each option.

    Supports immediate cancellation via cancel_check() and auto-scales batch size for GPU vs CPU.
    Returns dict keyed by action_idx (or None if cancelled).
    """
    model = MortalModel.get()
    is_oya = int(base_env.oya) == pov_seat

    # 1) Exact 0ms static ukeire for discard options
    static_info: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if opt.get("mjai_type") in ("dahai", "reach") and opt.get("pai"):
            static_info[aidx] = compute_discard_ukeire(board, opt["pai"])
        else:
            static_info[aidx] = {}

    # 2) Run N_rollouts x N_options in hardware-optimal chunks
    base_seed = random.randint(1, 2_000_000_000)
    stats: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        stats[aidx] = {
            "n": 0,
            "wins": 0,
            "deal_ins": 0,
            "win_pts_list": [],
            "round_deltas": [],
            "riichis": 0,
            "calls": 0,
            "yaku_cnt": Counter(),
        }

    # Minimalist same-shanten perturbed worlds + shuffled remaining wall (CRN across all options)
    # Use progressive 2-stage chunks when on_partial is provided so UI renders in ~0.8s!
    chunk_cap = model.hw_profile["rollout_chunk_cap"]
    if chunk_cap <= 0:
        if on_partial is not None and n_rollouts > 120:
            step_r = 100
            chunk_ranges = [(s, min(n_rollouts, s + step_r)) for s in range(0, n_rollouts, step_r)]
        elif on_partial is not None and n_rollouts > 24:
            chunk_ranges = [(0, 20), (20, n_rollouts)]
        else:
            chunk_ranges = [(0, n_rollouts)]
    else:
        cs = max(10, min(20, chunk_cap // max(1, len(ranked_options))))
        chunk_ranges = [(s, min(n_rollouts, s + cs)) for s in range(0, n_rollouts, cs)]
    max_ticks = 95

    # Clearly inferior options (q_diff >= 2.0, never top 2) only need the first chunk (~16 rollouts),
    # unless force_all_options is enabled (explicit deep rollout).
    deep_opt_idxs = set()
    for oi, opt in enumerate(ranked_options):
        if force_all_options or oi < 2 or float(opt.get("q_diff", 0.0) or 0.0) < 2.0:
            deep_opt_idxs.add(opt["action_idx"])

    for chunk_idx, (start_r, end_r) in enumerate(chunk_ranges):
        if cancel_check is not None and cancel_check():
            return None
        active_opts = ranked_options if chunk_idx == 0 else [
            o for o in ranked_options if o["action_idx"] in deep_opt_idxs
        ]
        if not active_opts:
            break

        def _build_world_games(r: int):
            rng_r = random.Random(base_seed + r * 7919)
            det_env, world_events = _perturb_opponents_minimal(base_env, kyoku_events, pov_seat, rng_r)
            world_ev_strs = _serialize_events_by_seat(world_events)
            world_log_len = len(det_env.mjai_log)
            world_round_key = (int(det_env.round_wind), int(det_env.kyoku_idx), int(det_env.honba))
            world_init_score = int(det_env.scores()[pov_seat])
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
                    "init_calls": world_init_calls,
                    "init_riichi": world_init_riichi,
                })
            return out_g

        r_indices = list(range(start_r, end_r))
        games = []
        for g_list in model._encode_pool.map(_build_world_games, r_indices):
            games.extend(g_list)

        # 3) Step all games in this chunk together using batched Mortal-S42 GPU/CPU inference!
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
                for p, obs in obs_map.items():
                    evs = list(obs.new_events()) if tick > 0 else []

                    if tick == 0 and p == pov_seat and g["forced_mjai"] is not None:
                        step_actions[gi][p] = match_mjai_to_legal(obs, g["forced_mjai"])
                        continue
                    if tick == 1 and p == pov_seat and g.get("forced_mjai_2") is not None:
                        if evs:
                            g["states"][p].update_events(evs, encode_last=False)
                        step_actions[gi][p] = match_mjai_to_legal(obs, g["forced_mjai_2"])
                        g["forced_mjai_2"] = None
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
                idx_results = model.evaluate_batch_indices(batch_items)
                for (gi, p, obs, legal), (st_obj, actor, _), (chosen_idx, kan_tile_idx) in zip(batch_refs, batch_items, idx_results):
                    step_actions[gi][p] = match_idx_to_legal(legal, chosen_idx, kan_tile_idx, obs=obs, state=st_obj, actor=actor)

            for gi, g in enumerate(active):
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

                for ev in new_evs:
                    et = ev.get("type")
                    if et == "end_kyoku":
                        break
                    if et == "reach" and ev.get("actor") == pov_seat:
                        pov_riichi = True
                    elif et in ("pon", "chi", "daiminkan") and ev.get("actor") == pov_seat:
                        pov_called = True
                    elif et == "hora":
                        actor = ev["actor"]
                        target = ev["target"]
                        deltas = ev.get("deltas", [0, 0, 0, 0])
                        if actor == pov_seat:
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

                if pov_dealt_in:
                    st["deal_ins"] += 1
                st["n"] += 1
                st["round_deltas"].append(int(env.scores()[pov_seat]) - g["init_score"])
                if pov_riichi and not g["init_riichi"]:
                    st["riichis"] += 1
                if pov_called and g["init_calls"] == 0:
                    st["calls"] += 1

        # Count any rare unfinished games cleanly
        for g in games:
            if not g["done"]:
                st = stats[g["opt_idx"]]
                st["n"] += 1
                st["round_deltas"].append(int(g["env"].scores()[pov_seat]) - g["init_score"])

        # Emit progressive partial result right after first chunk!
        if on_partial is not None and end_r < n_rollouts:
            on_partial(_summarize_rollout_stats(ranked_options, stats, static_info, is_oya), end_r, n_rollouts)

    # 4) Format clean outlier-resistant results per option
    return _summarize_rollout_stats(ranked_options, stats, static_info, is_oya)


def _opt_to_mjai(opt: dict, state, actor: int) -> dict:
    mtype = opt.get("mjai_type")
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
