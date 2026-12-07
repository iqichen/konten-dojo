import math
from typing import Any, Dict, List, Optional, Tuple

import riichienv

from mortal_engine import TILE_NAMES_37, V4PlayerState, mjai_to_deaka, tile136_to_mjai

WIND_CN = ["东", "南", "西", "北"]
BAKAZE_MAP = {"E": "东", "S": "南", "W": "西", "N": "北"}


def find_last_kyoku_start(mjai_log: List[dict]) -> int:
    """Return index of the most recent start_kyoku event in mjai_log (reverse scan)."""
    for i in range(len(mjai_log) - 1, -1, -1):
        if mjai_log[i].get("type") == "start_kyoku":
            return i
    return 0


def compute_hand_shanten_waits(hand_136: List[int], state: Any) -> Tuple[int, List[str]]:
    """Compute exact shanten and wait tile names for a seat's closed hand + V4PlayerState."""
    sh = int(riichienv.calculate_shanten(hand_136))
    waits = (
        [TILE_NAMES_37[i] for i, w in enumerate(state.waits) if w]
        if (sh == 0 and len(hand_136) % 3 == 1)
        else []
    )
    return sh, waits


def find_legal_idx(obs, chosen_act) -> int:
    """Return deterministic index of chosen_act within obs.legal_actions()."""
    key = (chosen_act.action_type, chosen_act.tile, tuple(chosen_act.consume_tiles))
    for i, la in enumerate(obs.legal_actions()):
        if (la.action_type, la.tile, tuple(la.consume_tiles)) == key:
            return i
    return 0


def extract_hidden_hands(env: riichienv.RiichiEnv, pov_seat: int) -> Dict[str, List[str]]:
    """Extract sorted opponent closed hands relative to pov_seat (god-view, for reveal/export)."""
    return {
        "下家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 1) % 4]], key=sort_tile_key),
        "对家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 2) % 4]], key=sort_tile_key),
        "上家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 3) % 4]], key=sort_tile_key),
    }


def compute_ron_tiles(env_snap: riichienv.RiichiEnv, pov_seat: int) -> List[str]:
    """Exact Rust-verified list of normalized discard tiles in pov's hand that immediately deal into Ron.

    Fast-path: if no opponent is currently tenpai, returns [] in ~0.01ms without cloning.
    """
    try:
        if env_snap.done() or len(env_snap.hands[pov_seat]) % 3 != 2:
            return []
        any_opp_tenpai = any(
            len(env_snap.hands[o]) % 3 == 1 and int(riichienv.calculate_shanten(list(env_snap.hands[o]))) == 0
            for o in range(4)
            if o != pov_seat
        )
        if not any_opp_tenpai:
            return []
        base = env_snap.clone()
        obs_p = base.get_observations().get(pov_seat)
        if obs_p is None:
            return []
        ron_set = set()
        checked = set()
        for a in obs_p.legal_actions():
            if a.action_type != riichienv.ActionType.DISCARD or a.tile is None:
                continue
            np = mjai_to_deaka(tile136_to_mjai(int(a.tile)))
            if np in checked:
                continue
            checked.add(np)
            next_obs = base.clone().step({pov_seat: a})
            for s, ob in next_obs.items():
                if s != pov_seat and any(x.action_type == riichienv.ActionType.RON for x in ob.legal_actions()):
                    ron_set.add(np)
                    break
        return sorted(ron_set)
    except Exception:
        return []


def replay_env_to_steps(
    seed: int,
    game_mode: str,
    steps: List[Dict[str, int]],
    encode_seat: Optional[int] = None,
    init_state: Optional[dict] = None,
) -> Tuple[riichienv.RiichiEnv, dict, List[Any], int]:
    """Deterministically recreate a RiichiEnv + 4 synced V4PlayerStates at the exact step."""
    mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
    env = riichienv.RiichiEnv(game_mode=mode, seed=int(seed))
    obs_map = env.reset(**init_state) if init_state else env.reset()
    states = [V4PlayerState(i, quick_eval=False) for i in range(4)]
    step_id = 0
    synced = [-1, -1, -1, -1]
    total_steps = len(steps)

    def sync_all(is_final: bool = False):
        for p, obs in obs_map.items():
            if synced[p] != step_id:
                evs = list(obs.new_events())
                do_enc = is_final and encode_seat is not None and p == encode_seat and len(obs.legal_actions()) > 1
                states[p].update_events(evs, encode_last=do_enc)
                synced[p] = step_id

    sync_all(is_final=(total_steps == 0))
    for idx_s, sr in enumerate(steps):
        if env.done():
            break
        actions = {}
        for p_str, act_idx in sr.items():
            p = int(p_str)
            if p not in obs_map:
                raise ValueError(f"回放步骤 {idx_s} 座位 {p} 不匹配")
            la = obs_map[p].legal_actions()
            if act_idx < 0 or act_idx >= len(la):
                raise ValueError(f"回放步骤 {idx_s} 动作序号 {act_idx} 越界")
            actions[p] = la[act_idx]
        obs_map = env.step(actions)
        step_id += 1
        sync_all(is_final=(idx_s == total_steps - 1))

    return env, obs_map, states, find_last_kyoku_start(env.mjai_log)


_DORA_NEXT_MAP: Dict[str, str] = {
    "E": "S", "S": "W", "W": "N", "N": "E",
    "P": "F", "F": "C", "C": "P",
    **{f"{n}{s}": f"{(n % 9) + 1}{s}" for s in ("m", "p", "s") for n in range(1, 10)},
}

_SORT_KEY_MAP: Dict[str, Tuple[int, int, int]] = {
    **{f"{n}{s}": (si, n, 1) for si, s in enumerate(("m", "p", "s")) for n in range(1, 10)},
    "5mr": (0, 5, 0), "5pr": (1, 5, 0), "5sr": (2, 5, 0),
    **{z: (3, zi, 0) for zi, z in enumerate(("E", "S", "W", "N", "P", "F", "C"))},
}


def dora_from_marker(marker: str) -> str:
    return _DORA_NEXT_MAP[mjai_to_deaka(marker)]


def sort_tile_key(pai: str):
    return _SORT_KEY_MAP.get(pai, (4, 0, 0))


def reconstruct_kyoku_state(kyoku_events: List[dict]) -> Dict[str, Any]:
    """Reconstruct exact hands, melds, discards, dora, and last tile from a kyoku's MJAI log."""
    hands: List[List[str]] = [[], [], [], []]
    melds: List[List[dict]] = [[], [], [], []]
    discards: List[List[dict]] = [[], [], [], []]
    riichi_declared = [False, False, False, False]
    dora_markers: List[str] = []
    bakaze = "E"
    kyoku = 1
    honba = 0
    kyotaku = 0
    oya = 0
    scores = [25000, 25000, 25000, 25000]
    live_left = 70
    last_actor = -1
    last_tile = None
    last_drawn: List[Any] = [None, None, None, None]
    reach_pending = [False, False, False, False]

    def remove_tile(seat: int, pai: str):
        if pai in hands[seat]:
            hands[seat].remove(pai)
        else:
            d = mjai_to_deaka(pai)
            for i, x in enumerate(hands[seat]):
                if mjai_to_deaka(x) == d:
                    hands[seat].pop(i)
                    break

    for ev in kyoku_events:
        t = ev.get("type")
        if t == "start_kyoku":
            bakaze = ev.get("bakaze", "E")
            kyoku = ev.get("kyoku", 1)
            honba = ev.get("honba", 0)
            kyotaku = ev.get("kyotaku", 0)
            oya = ev.get("oya", 0)
            scores = list(ev.get("scores", [25000] * 4))
            dora_markers = [ev.get("dora_marker", "1m")]
            hands = [list(h) for h in ev.get("tehais", [[], [], [], []])]
            melds = [[], [], [], []]
            discards = [[], [], [], []]
            riichi_declared = [False, False, False, False]
            reach_pending = [False, False, False, False]
            last_drawn = [None, None, None, None]
            live_left = 70
        elif t == "tsumo":
            a = ev["actor"]
            p = ev["pai"]
            hands[a].append(p)
            last_drawn[a] = p
            live_left = max(0, live_left - 1)
            last_actor = a
            last_tile = p
        elif t == "dahai":
            a = ev["actor"]
            p = ev["pai"]
            tsumogiri = bool(ev.get("tsumogiri", False))
            remove_tile(a, p)
            last_drawn[a] = None
            is_r_decl = reach_pending[a]
            if is_r_decl:
                reach_pending[a] = False
            discards[a].append({"pai": p, "tsumogiri": tsumogiri, "riichi": is_r_decl, "called": False})
            last_actor = a
            last_tile = p
        elif t == "reach":
            a = ev["actor"]
            reach_pending[a] = True
            riichi_declared[a] = True
        elif t == "reach_accepted":
            a = ev["actor"]
            scores[a] -= 1000
            kyotaku += 1
        elif t in ("pon", "chi", "daiminkan"):
            a = ev["actor"]
            target = ev.get("target", -1)
            pai = ev["pai"]
            consumed = ev.get("consumed", [])
            for c in consumed:
                remove_tile(a, c)
            if 0 <= target < 4 and discards[target]:
                discards[target][-1]["called"] = True
                if discards[target][-1].get("riichi"):
                    # If the riichi declaration discard was called away, the next discard becomes sideways (Tenhou/Majsoul rule)
                    discards[target][-1]["riichi"] = False
                    reach_pending[target] = True
            from_rel = 3 if t == "chi" else ((target - a) % 4 if 0 <= target < 4 else 3)
            rest = sorted(list(consumed), key=sort_tile_key)
            if from_rel == 3:
                tiles_all, called_idx = [pai] + rest, 0
            elif from_rel == 2:
                tiles_all, called_idx = [rest[0], pai] + rest[1:], 1
            else:
                tiles_all, called_idx = rest + [pai], len(rest)
            melds[a].append({
                "type": t,
                "tiles": tiles_all,
                "called": pai,
                "called_idx": called_idx,
                "from": target,
                "from_rel": from_rel,
            })
            last_actor = a
            last_tile = pai
        elif t == "ankan":
            a = ev["actor"]
            consumed = ev.get("consumed", [])
            for c in consumed:
                remove_tile(a, c)
            melds[a].append({"type": "ankan", "tiles": sorted(list(consumed), key=sort_tile_key)})
        elif t == "kakan":
            a = ev["actor"]
            pai = ev["pai"]
            remove_tile(a, pai)
            d = mjai_to_deaka(pai)
            updated = False
            for m in melds[a]:
                if m["type"] == "pon" and mjai_to_deaka(m["tiles"][0]) == d:
                    m["type"] = "kakan"
                    cidx = m.get("called_idx", 0)
                    new_tiles = list(m["tiles"])
                    new_tiles.insert(cidx + 1, pai)
                    m["tiles"] = new_tiles
                    m["called_idx"] = cidx
                    m["added_idx"] = cidx + 1
                    updated = True
                    break
            if not updated:
                melds[a].append({"type": "kakan", "tiles": [pai] * 4})
        elif t == "dora":
            dora_markers.append(ev["dora_marker"])

    return {
        "bakaze": bakaze,
        "bakaze_cn": BAKAZE_MAP.get(bakaze, "东"),
        "kyoku": kyoku,
        "honba": honba,
        "kyotaku": kyotaku,
        "oya": oya,
        "scores": scores,
        "dora_markers": dora_markers,
        "dora_tiles": [dora_from_marker(m) for m in dora_markers],
        "live_left": live_left,
        "hands": hands,
        "melds": melds,
        "discards": discards,
        "riichi_declared": riichi_declared,
        "last_actor": last_actor,
        "last_tile": last_tile,
        "last_drawn": last_drawn,
    }


def rotate_kyoku_state(snap: Dict[str, Any], pov_seat: int) -> Dict[str, Any]:
    """Rotate a reconstructed kyoku state so pov_seat becomes seat 0 (bottom)."""
    order = [(pov_seat + i) % 4 for i in range(4)]
    rot_oya = (snap["oya"] - pov_seat) % 4
    rot_last_actor = (snap["last_actor"] - pov_seat) % 4 if snap["last_actor"] >= 0 else -1

    my_hand = list(snap["hands"][pov_seat])
    drawn = snap["last_drawn"][pov_seat]
    if drawn and drawn in my_hand:
        my_hand.remove(drawn)
        my_hand.sort(key=sort_tile_key)
        my_hand.append(drawn)
        has_drawn_gap = True
    else:
        my_hand.sort(key=sort_tile_key)
        has_drawn_gap = False

    return {
        "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局",
        "honba": snap["honba"],
        "kyotaku": snap["kyotaku"],
        "oya": rot_oya,
        "seat_winds": [WIND_CN[(i - rot_oya) % 4] for i in range(4)],
        "scores": [snap["scores"][s] for s in order],
        "dora_markers": snap["dora_markers"],
        "dora_tiles": snap["dora_tiles"],
        "live_left": snap["live_left"],
        "human_hand": my_hand,
        "has_drawn_gap": has_drawn_gap,
        "opp_hand_counts": [len(snap["hands"][s]) for s in order],
        "melds": [snap["melds"][s] for s in order],
        "discards": [snap["discards"][s] for s in order],
        "riichi_declared": [snap["riichi_declared"][s] for s in order],
        "last_actor": rot_last_actor,
        "last_tile": snap["last_tile"],
        "names": ["你 (视角)", "下家", "对家", "上家"],
    }


def luck_tag_for(sc: int) -> str:
    if sc >= 90:
        return "天选"
    if sc >= 75:
        return "好调"
    if sc >= 60:
        return "平常"
    if sc >= 45:
        return "小背"
    if sc >= 30:
        return "恶调"
    return "天谴"


_T34_FROM_DEAKA: Dict[str, int] = {TILE_NAMES_37[i]: i for i in range(34)}


def _hand_to_136(hand_mjai: List[str]) -> List[int]:
    used = [0] * 34
    out: List[int] = []
    for p in hand_mjai:
        t34 = _T34_FROM_DEAKA.get(mjai_to_deaka(p))
        if t34 is None:
            continue
        k = used[t34]
        if k < 4:
            out.append(t34 * 4 + k)
            used[t34] = k + 1
    return out


def _ukeire_for_hand(hand_mjai: List[str], visible_cnt: List[int]) -> Tuple[int, set, int]:
    """Return (shanten, effective_t34_set, remaining_effective_tiles) for a 3k+1 closed hand."""
    h136 = _hand_to_136(hand_mjai)
    if not h136:
        return 6, set(), 0
    sh = int(riichienv.calculate_shanten(h136))
    if sh < 0:
        return sh, set(), 0
    in_hand = set(h136)
    eff = set()
    rem_total = 0
    for t34 in range(34):
        rem = 4 - visible_cnt[t34]
        if rem <= 0:
            continue
        cand_tid = next((t34 * 4 + k for k in range(4) if (t34 * 4 + k) not in in_hand), -1)
        if cand_tid < 0:
            continue
        if int(riichienv.calculate_shanten(h136 + [cand_tid])) < sh:
            eff.add(t34)
            rem_total += rem
    return sh, eff, rem_total


def _tile_hazard_against_riichi(pai: str, genbutsu: set, visible_cnt: List[int]) -> float:
    """Estimated single-tile deal-in probability for a non-genbutsu discard against one riichi opponent."""
    d = mjai_to_deaka(pai)
    t34 = _T34_FROM_DEAKA.get(d, 33)
    if t34 >= 27:  # Honor tile
        return 0.015 if visible_cnt[t34] >= 2 else 0.035
    num = (t34 % 9) + 1
    suit = d[1]
    # Check suji safety (1-4-7, 2-5-8, 3-6-9)
    is_suji = False
    if num in (1, 2, 3):
        is_suji = f"{num + 3}{suit}" in genbutsu
    elif num in (7, 8, 9):
        is_suji = f"{num - 3}{suit}" in genbutsu
    elif num in (4, 5, 6):
        is_suji = (f"{num - 3}{suit}" in genbutsu) and (f"{num + 3}{suit}" in genbutsu)
    if is_suji:
        return 0.038 if num in (1, 9) else 0.050
    if num in (4, 5, 6):
        return 0.115
    if num in (3, 7):
        return 0.088
    if num in (2, 8):
        return 0.068
    return 0.048


def compute_kyoku_luck(
    kyoku_events: List[dict],
    seat: int,
    hora_evs: List[dict],
    deltas: List[int],
    ura_markers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """5-dimension process-based Luck Score v2 (10..99, mean ~50, skill-deconfounded):
      1) Opening hand shanten + dora count
      2) Excess effective draw luck: sum(hit - U/R) on non-folding turns
      3) Tenpai / Riichi conversion & speed + ippatsu / ura dora
      4) Non-genbutsu push survival & bad-beat deal-in vs riichi opponents
      5) External suppression (opponent early riichi <= T6, AOE tsumo damage)
    """
    hands: List[List[str]] = [[], [], [], []]
    melds_tiles: List[List[str]] = [[], [], [], []]
    visible_cnt = [0] * 34
    dora_markers: List[str] = []
    riichi_declared = [False, False, False, False]
    genbutsu: List[set] = [set(), set(), set(), set()]
    opp_turns = [0, 0, 0, 0]
    live_left = 70

    init_shanten = 3
    draw_excess = 0.0
    tenpai_turn: Optional[int] = None
    tenpai_waits_rem = 4
    tenpai_is_riichi = False
    seat_riichi_turn: Optional[int] = None
    ippatsu_alive = False
    early_opp_riichis = 0
    push_events: List[Tuple[float, str]] = []  # (p_tot, pai)

    def _add_vis(pai: str):
        t34 = _T34_FROM_DEAKA.get(mjai_to_deaka(pai))
        if t34 is not None and visible_cnt[t34] < 4:
            visible_cnt[t34] += 1

    def _rm_hand(s: int, pai: str):
        if pai in hands[s]:
            hands[s].remove(pai)
        else:
            d = mjai_to_deaka(pai)
            for idx_h, x in enumerate(hands[s]):
                if mjai_to_deaka(x) == d:
                    hands[s].pop(idx_h)
                    break

    for ev in kyoku_events:
        et = ev.get("type")
        if et == "start_kyoku":
            hands = [list(h) for h in ev.get("tehais", [[], [], [], []])]
            melds_tiles = [[], [], [], []]
            visible_cnt = [0] * 34
            dm = ev.get("dora_marker", "1m")
            dora_markers = [dm]
            _add_vis(dm)
            for p in hands[seat]:
                _add_vis(p)
            h136 = _hand_to_136(hands[seat])
            init_shanten = int(riichienv.calculate_shanten(h136)) if h136 else 3
            if init_shanten == 0:
                _, _, wrem = _ukeire_for_hand(hands[seat], visible_cnt)
                tenpai_turn = 0
                tenpai_waits_rem = max(1, wrem)
            live_left = 70
        elif et == "dora":
            dm = ev.get("dora_marker")
            if dm:
                dora_markers.append(dm)
                _add_vis(dm)
        elif et == "tsumo":
            a = ev["actor"]
            p = ev["pai"]
            live_left = max(0, live_left - 1)
            opp_turns[a] += 1
            if a == seat:
                # Evaluate effective draw luck BEFORE adding drawn tile
                if len(hands[seat]) % 3 == 1:
                    sh_b, eff_set, u_rem = _ukeire_for_hand(hands[seat], visible_cnt)
                    any_opp_r = any(riichi_declared[o] for o in range(4) if o != seat)
                    if sh_b >= 1 and not (any_opp_r and sh_b >= 2) and eff_set:
                        r_unseen = max(14, live_left + 1 + 39)
                        prob = min(0.85, u_rem / float(r_unseen))
                        drawn_t34 = _T34_FROM_DEAKA.get(mjai_to_deaka(p), -1)
                        draw_excess += (1.0 - prob) if drawn_t34 in eff_set else (-prob)
                hands[a].append(p)
                _add_vis(p)
            else:
                hands[a].append(p)
        elif et == "reach":
            a = ev["actor"]
            riichi_declared[a] = True
            if a == seat:
                seat_riichi_turn = opp_turns[seat]
                tenpai_is_riichi = True
                ippatsu_alive = True
            else:
                if opp_turns[a] <= 6 and tenpai_turn is None:
                    early_opp_riichis += 1
        elif et == "dahai":
            a = ev["actor"]
            p = ev["pai"]
            dp = mjai_to_deaka(p)
            _rm_hand(a, p)
            if a != seat:
                _add_vis(p)
            # Check non-genbutsu push against active riichi opponents
            if a == seat:
                surv_prob = 1.0
                pushed = False
                for o in range(4):
                    if o != seat and riichi_declared[o] and dp not in genbutsu[o]:
                        pushed = True
                        surv_prob *= (1.0 - _tile_hazard_against_riichi(p, genbutsu[o], visible_cnt))
                if pushed:
                    push_events.append((1.0 - surv_prob, p))
                # Update tenpai status after seat's discard
                if len(hands[seat]) % 3 == 1:
                    sh_a, _, wrem = _ukeire_for_hand(hands[seat], visible_cnt)
                    if sh_a == 0 and tenpai_turn is None:
                        tenpai_turn = opp_turns[seat]
                        tenpai_waits_rem = max(1, wrem)
                    elif sh_a == 0 and tenpai_turn is not None:
                        tenpai_waits_rem = max(1, wrem)
                if ippatsu_alive and seat_riichi_turn is not None and opp_turns[seat] > seat_riichi_turn:
                    ippatsu_alive = False
            # Update genbutsu sets for all active riichi players (plus own past discards)
            genbutsu[a].add(dp)
            for o in range(4):
                if riichi_declared[o]:
                    genbutsu[o].add(dp)
        elif et in ("pon", "chi", "daiminkan"):
            a = ev["actor"]
            ippatsu_alive = False
            consumed = ev.get("consumed", [])
            for c in consumed:
                _rm_hand(a, c)
                if a != seat:
                    _add_vis(c)
            melds_tiles[a].extend([ev["pai"]] + list(consumed))
        elif et == "ankan":
            a = ev["actor"]
            ippatsu_alive = False
            consumed = ev.get("consumed", [])
            for c in consumed:
                _rm_hand(a, c)
                if a != seat:
                    _add_vis(c)
            melds_tiles[a].extend(consumed)
        elif et == "kakan":
            a = ev["actor"]
            ippatsu_alive = False
            p = ev["pai"]
            _rm_hand(a, p)
            if a != seat:
                _add_vis(p)
            melds_tiles[a].append(p)

    # --- Combine the 5 pure-luck dimensions (6 tiers x 15 pts: 90/75/60/45/30; empirically centered ~66 平常) ---
    luck = 73.0

    # Dim 1: Opening hand shanten + final dora count
    if init_shanten <= 1:
        luck += 14.0
    elif init_shanten == 2:
        luck += 8.0
    elif init_shanten == 3:
        luck += 0.0
    elif init_shanten == 4:
        luck -= 5.0
    else:
        luck -= 10.0

    dora_tiles = [dora_from_marker(m) for m in dora_markers]
    all_t = hands[seat] + melds_tiles[seat]
    dora_cnt = sum(1 for t in all_t if t.endswith("r"))
    for dt in dora_tiles:
        dora_cnt += sum(1 for t in all_t if mjai_to_deaka(t) == dt)
    luck += max(-6.0, min(14.0, (dora_cnt - 1) * 4.0))

    # Dim 2: Process effective draw excess (actual hit - expected U/R)
    luck += max(-20.0, min(20.0, draw_excess * 8.0))

    # Dim 3: Tenpai / Riichi conversion & speed + Ippatsu / Ura
    tsumo_winners = {h["actor"] for h in hora_evs if h["actor"] == h["target"]}
    ron_losers = {h["target"] for h in hora_evs if h["actor"] != h["target"]}
    winners_set = {h["actor"] for h in hora_evs}
    cur_turn = max(1, opp_turns[seat])

    if seat in winners_set:
        turns_wait = max(1, cur_turn - (tenpai_turn if tenpai_turn is not None else cur_turn) + 1)
        wait_bonus = max(-2.0, min(8.0, (6.0 - tenpai_waits_rem) * 1.2))
        speed_bonus = max(0.0, 9.0 - turns_wait * 1.3)
        base_win = 9.0 if seat in tsumo_winners else 6.0
        luck += max(5.0, min(22.0, base_win + wait_bonus + speed_bonus))
        if ippatsu_alive and seat_riichi_turn is not None:
            luck += 7.0
        if ura_markers:
            ura_tiles = [dora_from_marker(m) for m in ura_markers]
            ura_hits = sum(sum(1 for t in all_t if mjai_to_deaka(t) == ut) for ut in ura_tiles)
            luck += min(18.0, ura_hits * 7.5)
    elif tenpai_turn is not None:
        turns_dry = max(0, cur_turn - tenpai_turn)
        dry_pen = (tenpai_waits_rem / 4.5) * (turns_dry * 1.35 + (3.5 if tenpai_is_riichi else 1.0))
        luck -= min(18.0, dry_pen)

    # Dim 4: Non-genbutsu push survival & bad-beat deal-in vs riichi
    push_luck = 0.0
    if push_events:
        if seat in ron_losers:
            for p_tot, _ in push_events[:-1]:
                push_luck += p_tot * 18.0
            last_p, _ = push_events[-1]
            push_luck -= max(6.0, (1.0 - last_p * 5.0) * 16.0)
        else:
            for p_tot, _ in push_events:
                push_luck += p_tot * 18.0
    elif seat in ron_losers:
        push_luck -= 6.0
    luck += max(-18.0, min(16.0, push_luck))

    # Dim 5: External suppression (opponent early riichi <= T6, AOE tsumo damage)
    luck -= min(9.0, early_opp_riichis * 4.5)
    delta = deltas[seat] if seat < len(deltas) else 0
    if tsumo_winners and seat not in tsumo_winners and seat not in ron_losers and delta < 0:
        luck -= min(18.0, 6.0 + abs(delta) / 450.0)

    sc = int(round(max(5.0, min(99.0, luck))))
    return {
        "score": sc,
        "tag": luck_tag_for(sc),
        "init_shanten": init_shanten,
        "draw_excess": round(draw_excess, 2),
        "pushes": len(push_events),
    }


def aggregate_game_luck(round_lucks: List[int]) -> int:
    """Whole-game luck score with sqrt(N) variance restoration around neutral midpoint 66.0."""
    if not round_lucks:
        return 66
    n = len(round_lucks)
    mean_s = sum(round_lucks) / float(n)
    scale = min(2.2, math.sqrt(n / 2.2))
    val = 66.0 + (mean_s - 66.0) * scale
    return int(round(max(5.0, min(99.0, val))))


def compute_macro_play_bonus(overall_luck: int, rank: int, final_score: int, deal_ins: int) -> Tuple[int, str]:
    """Bounded macro-awareness adjustment (+/-6 pts max) rewarding bad-luck 4th-avoidance & good-luck conversion."""
    if overall_luck < 60:
        if rank <= 2:
            return 6, "逆境掌控"
        if rank == 3:
            return 3, "逆风避四"
        if rank == 4 and deal_ins >= 2:
            return -3, "逆风失控"
        return 0, ""
    if overall_luck >= 75:
        if rank == 1 or final_score >= 35000:
            return 4, "顺风收割"
        if rank >= 3:
            return -4, "错失好局"
        return 0, ""
    return 0, ""
