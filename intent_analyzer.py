import copy
import json
import random
from collections import Counter
from typing import Any, Dict, List, Optional

import mjai.mlibriichi as libriichi
import riichienv

from mortal_engine import (
    MortalModel,
    TILE_NAMES_37,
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


def _mjai_to_t34(pai: str) -> int:
    d = mjai_to_deaka(pai)
    return TILE_NAMES_37.index(d)


def compute_discard_ukeire(board: dict, discard_pai: str) -> Dict[str, Any]:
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

    # Count all visible tiles across hand, all 4 rivers, all 4 melds, and dora markers
    visible = [0] * 34
    for p in hand:
        visible[_mjai_to_t34(p)] += 1
    visible[_mjai_to_t34(discard_pai)] += 1
    for s in range(4):
        for d in board.get("discards", [[], [], [], []])[s]:
            # Don't double-count called tiles (they appear inside melds)
            if not d.get("called"):
                visible[_mjai_to_t34(d["pai"])] += 1
        for m in board.get("melds", [[], [], [], []])[s]:
            for t in m.get("tiles", []):
                visible[_mjai_to_t34(t)] += 1
    for dm in board.get("dora_markers", []):
        visible[_mjai_to_t34(dm)] += 1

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
    for t34 in range(34):
        rem = max(0, 4 - visible[t34])
        if rem <= 0 or used_cnt[t34] >= 4:
            continue
        test_tiles = tiles_136 + [t34 * 4 + used_cnt[t34]]
        if int(riichienv.calculate_shanten(test_tiles)) < base_sh:
            ukeire += rem
            kinds += 1

    return {"shanten": base_sh, "ukeire": ukeire, "ukeire_kinds": kinds}


def _determinize_env_and_states(
    base_env: riichienv.RiichiEnv,
    kyoku_events: List[dict],
    pov_seat: int,
    rng: random.Random,
):
    """Clone base_env and freshly shuffle unseen wall + non-riichi opponent hidden tiles.

    Preserves all revealed tiles (pov hand, all past discards/melds, revealed dora indicators,
    and riichi opponents' hands) so every past event in kyoku_events replays 100% legally.
    """
    env = base_env.clone()
    dora_set = set(env.dora_indicators)

    # Identify mutable indices in wall (everything except revealed dora indicators)
    wall = list(env.wall)
    mutable_wall_idxs = [i for i, tid in enumerate(wall) if tid not in dora_set]

    # Track exact event slots for each still-in-hand tile of non-riichi opponents
    hands = [list(h) for h in env.hands]
    mod_events = copy.deepcopy(kyoku_events)

    # Map each opponent's remaining hand tiles to their originating slots in mod_events
    opp_slots: List[tuple] = []  # (seat, hand_idx, ev_idx, slot_kind, sub_idx, old_tid)
    riichi_flags = list(env.riichi_declared)

    for opp in range(4):
        if opp == pov_seat or riichi_flags[opp]:
            continue
        # Replay opp's hand slot origins through mod_events
        active_slots: List[tuple] = []  # (mjai_str, ev_idx, slot_kind, sub_idx)
        for ev_idx, ev in enumerate(mod_events):
            t = ev.get("type")
            if t == "start_kyoku":
                active_slots = [
                    (pai, ev_idx, "tehai", si)
                    for si, pai in enumerate(ev.get("tehais", [[], [], [], []])[opp])
                ]
            elif t == "tsumo" and ev.get("actor") == opp:
                active_slots.append((ev["pai"], ev_idx, "tsumo", -1))
            elif t == "dahai" and ev.get("actor") == opp:
                pai = ev["pai"]
                # Remove matching slot (tsumogiri prefers last slot)
                removed = False
                if ev.get("tsumogiri") and active_slots and active_slots[-1][0] == pai:
                    active_slots.pop()
                    removed = True
                if not removed:
                    for k, item in enumerate(active_slots):
                        if item[0] == pai:
                            active_slots.pop(k)
                            removed = True
                            break
                if not removed:
                    d = mjai_to_deaka(pai)
                    for k, item in enumerate(active_slots):
                        if mjai_to_deaka(item[0]) == d:
                            active_slots.pop(k)
                            break
            elif t in ("pon", "chi", "daiminkan", "ankan") and ev.get("actor") == opp:
                for c in ev.get("consumed", []):
                    for k, item in enumerate(active_slots):
                        if item[0] == c:
                            active_slots.pop(k)
                            break
            elif t == "kakan" and ev.get("actor") == opp:
                c = ev["pai"]
                for k, item in enumerate(active_slots):
                    if item[0] == c:
                        active_slots.pop(k)
                        break

        # Match active_slots 1-to-1 with env.hands[opp]
        if len(active_slots) == len(hands[opp]):
            used_h = [False] * len(hands[opp])
            matched = []
            ok = True
            for pai, ev_idx, skind, sidx in active_slots:
                found_hi = -1
                for hi, tid in enumerate(hands[opp]):
                    if not used_h[hi] and tile136_to_mjai(tid) == pai:
                        found_hi = hi
                        break
                if found_hi < 0:
                    ok = False
                    break
                used_h[found_hi] = True
                matched.append((opp, found_hi, ev_idx, skind, sidx, hands[opp][found_hi]))
            if ok:
                opp_slots.extend(matched)

    # Pool all unseen 136-tile IDs: mutable wall + tracked opponent hidden tiles
    pool_tids = [wall[i] for i in mutable_wall_idxs] + [x[5] for x in opp_slots]
    rng.shuffle(pool_tids)

    pos = 0
    for wi in mutable_wall_idxs:
        wall[wi] = pool_tids[pos]
        pos += 1
    for opp, hi, ev_idx, skind, sidx, _old_tid in opp_slots:
        new_tid = pool_tids[pos]
        pos += 1
        hands[opp][hi] = new_tid
        new_pai = tile136_to_mjai(new_tid)
        if skind == "tehai":
            mod_events[ev_idx]["tehais"][opp][sidx] = new_pai
        else:
            mod_events[ev_idx]["pai"] = new_pai

    env.wall = wall
    env.hands = hands

    # Build fresh consistent PlayerState for all 4 seats from mod_events
    states = [libriichi.state.PlayerState(i) for i in range(4)]
    for p in range(4):
        for ev in mod_events:
            t = ev.get("type")
            if t == "start_kyoku":
                ev_p = dict(ev)
                masked = [
                    ev["tehais"][s] if s == p else ["?"] * len(ev["tehais"][s])
                    for s in range(4)
                ]
                ev_p["tehais"] = masked
                states[p].update(json.dumps(ev_p, separators=(",", ":")))
            elif t == "tsumo" and ev.get("actor") != p:
                ev_p = {"type": "tsumo", "actor": ev["actor"], "pai": "?"}
                states[p].update(json.dumps(ev_p, separators=(",", ":")))
            else:
                states[p].update(json.dumps(ev, separators=(",", ":")))

    return env, states


def _extract_win_yaku(
    pre_hand: List[int],
    pre_melds: list,
    win_tile: int,
    dora_indicators: List[int],
    is_tsumo: bool,
    is_riichi: bool,
    player_wind: int,
    round_wind: int,
) -> List[int]:
    try:
        he = riichienv.HandEvaluator(pre_hand, pre_melds)
        cond = riichienv.Conditions(
            tsumo=is_tsumo,
            riichi=is_riichi,
            player_wind=player_wind,
            round_wind=round_wind,
        )
        res = he.calc(win_tile, dora_indicators=dora_indicators, conditions=cond)
        if res.is_win:
            return list(res.yaku)
    except Exception:
        pass
    return []


def analyze_puzzle_options(
    base_env: riichienv.RiichiEnv,
    kyoku_events: List[dict],
    pov_seat: int,
    board: dict,
    ranked_options: List[dict],
    n_rollouts: int = 20,
) -> Dict[int, Dict[str, Any]]:
    """Run batched Mortal v3 Monte Carlo rollouts with Common Random Numbers for each option.

    Returns dict keyed by action_idx with win_rate, deal_in_rate, avg_win_pts, riichi_rate,
    call_rate, top_yaku, is_fold, plus exact 0ms shanten/ukeire for discard options.
    """
    model = MortalModel.get()

    # 1) Exact 0ms static ukeire for discard options
    static_info: Dict[int, dict] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        if opt.get("mjai_type") == "dahai" and opt.get("pai"):
            static_info[aidx] = compute_discard_ukeire(board, opt["pai"])
        else:
            static_info[aidx] = {}

    # 2) Build N_rollouts x N_options determinized games using Common Random Numbers (CRN)
    # Seed each rollout index deterministically so option A/B/C share identical unseen worlds!
    base_seed = random.randint(1, 2_000_000_000)
    games = []
    stats: Dict[int, dict] = {}

    for opt in ranked_options:
        aidx = opt["action_idx"]
        stats[aidx] = {
            "n": 0,
            "wins": 0,
            "deal_ins": 0,
            "win_pts_sum": 0,
            "riichis": 0,
            "calls": 0,
            "yaku_cnt": Counter(),
        }

    for r in range(n_rollouts):
        rng_r = random.Random(base_seed + r * 7919)
        det_env, det_states = _determinize_env_and_states(base_env, kyoku_events, pov_seat, rng_r)
        # Re-seed per-option cloning from the exact same determinized world (CRN!)
        for opt_i, opt in enumerate(ranked_options):
            if opt_i == len(ranked_options) - 1:
                g_env, g_states = det_env, det_states
            else:
                g_env = det_env.clone()
                # Reconstruct states cheaply by cloning from same RNG seed
                _, g_states = _determinize_env_and_states(base_env, kyoku_events, pov_seat, random.Random(base_seed + r * 7919))

            obs_map = {p: obs for p, obs in g_env.get_observations().items() if obs.legal_actions()}
            if pov_seat not in obs_map:
                continue

            # Build forced MJAI action for pov_seat on step 0
            forced_mjai = _opt_to_mjai(opt, g_states[pov_seat], pov_seat)
            games.append({
                "opt_idx": opt["action_idx"],
                "env": g_env,
                "obs_map": obs_map,
                "states": g_states,
                "log_cursor": len(g_env.mjai_log),
                "forced_mjai": forced_mjai,
                "done": False,
                "pov_riichi": bool(g_env.riichi_declared[pov_seat]),
                "pov_called": len(g_env.melds[pov_seat]) > 0,
                "init_calls": len(g_env.melds[pov_seat]),
                "init_riichi": bool(g_env.riichi_declared[pov_seat]),
            })

    # 3) Step all games together using batched Mortal v3 CPU inference!
    max_ticks = 95
    for tick in range(max_ticks):
        active = [g for g in games if not g["done"]]
        if not active:
            break

        batch_items = []
        batch_refs = []  # (game_idx_in_active, seat, obs)
        step_actions = [{} for _ in active]

        for gi, g in enumerate(active):
            obs_map = g["obs_map"]
            for p, obs in obs_map.items():
                if tick > 0:
                    for ev_str in obs.new_events():
                        g["states"][p].update(ev_str)

                # Step 0 forced choice for pov_seat
                if tick == 0 and p == pov_seat and g["forced_mjai"] is not None:
                    step_actions[gi][p] = match_mjai_to_legal(obs, g["forced_mjai"])
                    continue

                legal = obs.legal_actions()
                if not legal:
                    continue
                if len(legal) == 1:
                    step_actions[gi][p] = legal[0]
                    continue

                # Non-trivial decision -> queue for batched Mortal v3 inference!
                diff = "konten" if p == pov_seat else "saint"
                batch_items.append((g["states"][p], p, diff))
                batch_refs.append((gi, p, obs))

        if batch_items:
            mjai_results = model.evaluate_batch(batch_items)
            for (gi, p, obs), mjai_act in zip(batch_refs, mjai_results):
                step_actions[gi][p] = match_mjai_to_legal(obs, mjai_act)

        # Advance every active game by 1 step and inspect round-end / events
        for gi, g in enumerate(active):
            env = g["env"]
            # Snapshot pre-step state for exact HandEvaluator yaku extraction if hora occurs
            pre_hand = list(env.hands[pov_seat])
            pre_melds = list(env.melds[pov_seat])
            pre_dora = list(env.dora_indicators)
            pre_riichi = bool(env.riichi_declared[pov_seat])
            pre_oya = int(env.oya)
            pre_round_wind = int(env.round_wind)
            pre_last_tile = env.last_discard
            pre_drawn = env.drawn_tile

            g["obs_map"] = env.step(step_actions[gi])
            new_evs = env.mjai_log[g["log_cursor"]:]
            g["log_cursor"] = len(env.mjai_log)

            st = stats[g["opt_idx"]]
            round_ended = False
            for ev in new_evs:
                et = ev.get("type")
                if et == "reach" and ev.get("actor") == pov_seat:
                    g["pov_riichi"] = True
                elif et in ("pon", "chi", "daiminkan") and ev.get("actor") == pov_seat:
                    g["pov_called"] = True
                elif et == "hora":
                    round_ended = True
                    actor = ev["actor"]
                    target = ev["target"]
                    deltas = ev.get("deltas", [0, 0, 0, 0])
                    if actor == pov_seat:
                        st["wins"] += 1
                        st["win_pts_sum"] += max(0, int(deltas[pov_seat]))
                        is_tsumo = (actor == target)
                        raw_last = pre_last_tile[1] if isinstance(pre_last_tile, (tuple, list)) else pre_last_tile
                        raw_drawn = pre_drawn[1] if isinstance(pre_drawn, (tuple, list)) else pre_drawn
                        win_tid = raw_drawn if (is_tsumo and raw_drawn is not None) else raw_last
                        if win_tid is not None:
                            p_wind = (pov_seat - pre_oya) % 4
                            yakus = _extract_win_yaku(
                                pre_hand,
                                pre_melds,
                                int(win_tid),
                                pre_dora,
                                is_tsumo,
                                pre_riichi,
                                p_wind,
                                pre_round_wind,
                            )
                            for yid in yakus:
                                if yid in YAKU_CN:
                                    st["yaku_cnt"][yid] += 1
                    elif target == pov_seat and actor != pov_seat:
                        st["deal_ins"] += 1
                elif et in ("ryukyoku", "end_kyoku"):
                    round_ended = True

            if round_ended or env.done():
                g["done"] = True
                st["n"] += 1
                if g["pov_riichi"] and not g["init_riichi"]:
                    st["riichis"] += 1
                if g["pov_called"] and g["init_calls"] == 0:
                    st["calls"] += 1

    # Count any rare unfinished games cleanly
    for g in games:
        if not g["done"]:
            stats[g["opt_idx"]]["n"] += 1

    # 4) Format clean results per option
    out: Dict[int, Dict[str, Any]] = {}
    for opt in ranked_options:
        aidx = opt["action_idx"]
        st = stats[aidx]
        n = max(1, st["n"])
        wins = st["wins"]
        win_rate = round(100.0 * wins / n, 1)
        deal_in_rate = round(100.0 * st["deal_ins"] / n, 1)
        avg_win_pts = int(round(st["win_pts_sum"] / wins)) if wins > 0 else 0
        riichi_rate = round(100.0 * st["riichis"] / n, 1)
        call_rate = round(100.0 * st["calls"] / n, 1)

        # Rank yaku: prioritize major defining yaku slightly over 门前自摸/一发 when close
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
            "avg_win_pts": avg_win_pts,
            "riichi_rate": riichi_rate,
            "call_rate": call_rate,
            "top_yaku": top_yaku,
            "is_fold": win_rate < 6.0 and deal_in_rate <= 12.0,
        }
        entry.update(static_info.get(aidx, {}))
        out[aidx] = entry

    return out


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
