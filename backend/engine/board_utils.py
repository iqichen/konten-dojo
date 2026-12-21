import math
from typing import Any, Dict, List, Optional, Tuple

import riichienv

from backend.ai.satori_engine import TILE_NAMES_37, V4PlayerState, mjai_to_deaka, tile136_to_mjai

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
    reach_offsets = [None] * 4

    def remove_tile(seat: int, pai: str):
        if pai in hands[seat]:
            hands[seat].remove(pai)
        elif "?" in hands[seat]:
            # A public prefix masks both the initial hand and each opponent draw.
            # A discard or exposed meld still consumes the corresponding slots.
            hands[seat].remove("?")
        else:
            d = mjai_to_deaka(pai)
            for i, x in enumerate(hands[seat]):
                if mjai_to_deaka(x) == d:
                    hands[seat].pop(i)
                    break

    for ev in kyoku_events:
        t = ev.get("type")
        if t == "start_kyoku":
            reach_offsets = [None] * 4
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
            # Counts, not tile identities. The suffix of each river contains
            # only discards after this player's accepted riichi.
            reach_offsets[a] = [len(river) for river in discards]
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
            last_actor = a
            last_tile = pai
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
        "reach_offsets": reach_offsets,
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
        "reach_offsets": [
            [snap["reach_offsets"][s][r] for r in order] if snap.get("reach_offsets") and snap["reach_offsets"][s] else None
            for s in order
        ],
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


def hand_to_136(hand_mjai: List[str]) -> List[int]:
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


def _ukeire_for_hand(
    hand_mjai: List[str], visible_cnt: List[int], *, cache=None, shanten_cache=None, waits_only=False,
) -> Tuple[int, set, int]:
    """Cache structural improvements only. Visibility changes even on tsumogiri."""
    h136 = hand_to_136(hand_mjai)
    if not h136:
        return 6, set(), 0
    counts = [0] * 34
    for tid in h136:
        counts[tid // 4] += 1
    key = tuple(counts)
    cached = cache.get(key) if cache is not None else None
    if cached is None:
        sh = shanten_cache.get(key) if shanten_cache is not None else None
        if sh is None:
            sh = int(riichienv.calculate_shanten(h136))
            if shanten_cache is not None:
                shanten_cache[key] = sh
        if sh < 0 or (waits_only and sh != 0):
            return sh, set(), 0
        # hand_to_136 assigns consecutive copies starting at zero.
        effective = frozenset(
            t for t, count in enumerate(counts)
            if count < 4 and int(riichienv.calculate_shanten(h136 + [4 * t + count])) < sh
        )
        if cache is not None:
            cache[key] = (sh, effective)
    else:
        sh, effective = cached
        if waits_only and sh != 0:
            return sh, set(), 0
    live = {t for t in effective if visible_cnt[t] < 4}
    return sh, live, sum(4 - visible_cnt[t] for t in live)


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
    """2-component universal process-based Luck Score (5..99, aligned mean ~66 平常):
      1) Resource Luck (~35%): opening shanten, dora count, excess effective draws
      2) Realized-vs-Expected Surprise (~65%): tenpai win vs dry vs expected prob,
         dead-wall wait surprise, opponent win scarcity surprise (deal-in/tsumo AOE),
         and non-genbutsu push survival.
    """
    hands: List[List[str]] = [[], [], [], []]
    melds_tiles: List[List[str]] = [[], [], [], []]
    visible_cnt = [0] * 34
    unseen_wall = [4] * 34
    dora_markers: List[str] = []
    riichi_declared = [False, False, False, False]
    genbutsu: List[set] = [set(), set(), set(), set()]
    opp_turns = [0, 0, 0, 0]
    live_left = 70

    init_shanten = 3
    draw_excess = 0.0
    tenpai_turn: Optional[int] = None
    tenpai_is_riichi = False
    tenpai_live_waits = 0
    tenpai_vis_waits = 0
    tenpai_live_left = 70
    push_events: List[Tuple[float, str]] = []  # (p_tot, pai)
    win_wait_real: Dict[int, int] = {}

    def _consume_wall(pai: str):
        if not pai or pai == "?":
            return
        t34 = _T34_FROM_DEAKA.get(mjai_to_deaka(pai))
        if t34 is not None and unseen_wall[t34] > 0:
            unseen_wall[t34] -= 1

    def _add_vis(pai: str):
        if not pai or pai == "?":
            return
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
                    return
            if hands[s]:
                hands[s].pop()

    hand_cache: Dict[Tuple[int, ...], Tuple[int, frozenset[int]]] = {}
    # A tenpai check can know shanten before a draw needs the full effective set.
    shanten_cache: Dict[Tuple[int, ...], int] = {}

    def _ukeire(hand, *, waits_only=False):
        return _ukeire_for_hand(
            hand, visible_cnt, cache=hand_cache, shanten_cache=shanten_cache, waits_only=waits_only,
        )

    def _true_waits_for_hand(h_list: List[str]) -> Tuple[set, int, int]:
        if len(h_list) % 3 != 1:
            return set(), 0, 0
        sh, eff_set, w_vis = _ukeire(h_list, waits_only=True)
        if sh != 0 or not eff_set:
            return set(), 0, 0
        w_real = sum(max(0, unseen_wall[idx]) for idx in eff_set if 0 <= idx < 34)
        return eff_set, w_vis, w_real

    for ev in kyoku_events:
        et = ev.get("type")
        if et == "start_kyoku":
            hands = [list(h) for h in ev.get("tehais", [[], [], [], []])]
            melds_tiles = [[], [], [], []]
            visible_cnt = [0] * 34
            unseen_wall = [4] * 34
            for s_idx, h in enumerate(hands):
                for p in h:
                    _consume_wall(p)
                    if s_idx == seat:
                        _add_vis(p)
            dm = ev.get("dora_marker", "1m")
            dora_markers = [dm]
            _consume_wall(dm)
            _add_vis(dm)
            if hand_to_136(hands[seat]):
                init_shanten, _, _ = _ukeire(hands[seat], waits_only=True)
            else:
                init_shanten = 3
            if init_shanten == 0:
                tenpai_turn = 0
                _, tenpai_vis_waits, tenpai_live_waits = _true_waits_for_hand(hands[seat])
                tenpai_live_left = 70
            live_left = 70
        elif et == "dora":
            dm = ev.get("dora_marker")
            if dm:
                dora_markers.append(dm)
                _consume_wall(dm)
                _add_vis(dm)
        elif et == "tsumo":
            a = ev["actor"]
            p = ev["pai"]
            _consume_wall(p)
            live_left = max(0, live_left - 1)
            opp_turns[a] += 1
            if a == seat and len(hands[seat]) % 3 == 1:
                sh_b, eff_set, u_rem = _ukeire(hands[seat])
                any_opp_r = any(riichi_declared[o] for o in range(4) if o != seat)
                if sh_b >= 1 and not (any_opp_r and sh_b >= 2) and eff_set:
                    r_unseen = max(14, live_left + 1 + 39)
                    prob = min(0.85, u_rem / float(r_unseen))
                    drawn_t34 = _T34_FROM_DEAKA.get(mjai_to_deaka(p), -1)
                    draw_excess += (1.0 - prob) if drawn_t34 in eff_set else (-prob)
            hands[a].append(p)
            if a == seat:
                _add_vis(p)
        elif et == "reach":
            a = ev["actor"]
            riichi_declared[a] = True
            if a == seat:
                tenpai_is_riichi = True
        elif et == "dahai":
            a = ev["actor"]
            p = ev["pai"]
            dp = mjai_to_deaka(p)
            _rm_hand(a, p)
            if a != seat:
                _add_vis(p)
            if a == seat:
                surv_prob = 1.0
                pushed = False
                for o in range(4):
                    if o != seat and riichi_declared[o] and dp not in genbutsu[o]:
                        pushed = True
                        surv_prob *= (1.0 - _tile_hazard_against_riichi(p, genbutsu[o], visible_cnt))
                if pushed:
                    push_events.append((1.0 - surv_prob, p))
                if len(hands[seat]) % 3 == 1:
                    _, w_vis, w_real = _true_waits_for_hand(hands[seat])
                    if w_vis > 0 or w_real > 0:
                        if tenpai_turn is None:
                            tenpai_turn = opp_turns[seat]
                            tenpai_live_left = max(1, live_left)
                        tenpai_vis_waits = max(1, w_vis)
                        tenpai_live_waits = w_real
            genbutsu[a].add(dp)
            for o in range(4):
                if riichi_declared[o]:
                    genbutsu[o].add(dp)
        elif et in ("pon", "chi", "daiminkan"):
            a = ev["actor"]
            consumed = ev.get("consumed", [])
            for c in consumed:
                _rm_hand(a, c)
                if a != seat:
                    _add_vis(c)
            melds_tiles[a].extend([ev["pai"]] + list(consumed))
        elif et == "ankan":
            a = ev["actor"]
            consumed = ev.get("consumed", [])
            for c in consumed:
                _rm_hand(a, c)
                if a != seat:
                    _add_vis(c)
            melds_tiles[a].extend(consumed)
        elif et == "kakan":
            a = ev["actor"]
            p = ev["pai"]
            _rm_hand(a, p)
            if a != seat:
                _add_vis(p)
            melds_tiles[a].append(p)
        elif et == "hora":
            w_act = ev.get("actor", -1)
            if 0 <= w_act < 4 and w_act not in win_wait_real:
                h_w = list(hands[w_act])
                if len(h_w) % 3 == 2:
                    h_w.pop()
                _, _, w_real = _true_waits_for_hand(h_w)
                win_wait_real[w_act] = max(1, w_real)

    # 1. Resource Luck (~35% weight): starting hand + dora + excess effective draws
    res_luck = (3.0 - init_shanten) * 2.4
    dora_tiles = [dora_from_marker(m) for m in dora_markers]
    all_t = hands[seat] + melds_tiles[seat]
    dora_cnt = sum(1 for t in all_t if t.endswith("r"))
    for dt in dora_tiles:
        dora_cnt += sum(1 for t in all_t if mjai_to_deaka(t) == dt)
    res_luck += max(-4.0, min(9.0, (dora_cnt - 1.2) * 2.5))
    res_luck += max(-10.0, min(10.0, draw_excess * 4.5))
    res_luck = max(-14.0, min(16.0, res_luck))

    # 2. Realized-vs-Expected Conversion & Surprise (~65% weight)
    conv_luck = 0.0
    tsumo_winners = {h["actor"] for h in hora_evs if h["actor"] == h["target"]}
    ron_losers = {h["target"] for h in hora_evs if h["actor"] != h["target"]}
    winners_set = {h["actor"] for h in hora_evs}

    if tenpai_turn is not None:
        exp_live = tenpai_vis_waits * (tenpai_live_left / float(tenpai_live_left + 39))
        conv_luck += max(-6.0, min(6.0, (tenpai_live_waits - exp_live) * 2.2))

        rem_self = max(1.0, (70 - tenpai_turn * 4) / 4.0)
        rem_opp = rem_self * (3.0 if tenpai_is_riichi else 1.5)
        p_per_tile = min(0.28, (rem_self + 0.55 * rem_opp) / max(24.0, float(tenpai_live_left + 14)))
        p_win_exp = max(0.05, min(0.82, 1.0 - (1.0 - p_per_tile) ** max(0.5, float(tenpai_live_waits))))

        if seat in winners_set:
            conv_luck += 24.0 * (1.0 - p_win_exp) + (4.0 if seat in tsumo_winners else 0.0)
            if ura_markers:
                ura_tiles = [dora_from_marker(m) for m in ura_markers]
                ura_hits = sum(sum(1 for t in all_t if mjai_to_deaka(t) == ut) for ut in ura_tiles)
                conv_luck += min(16.0, max(0.0, ura_hits - 0.25) * 6.5)
        else:
            conv_luck -= (26.0 if tenpai_is_riichi else 18.0) * p_win_exp
    elif seat in winners_set:
        conv_luck += 16.0

    # Opponent Win Surprise (deal-in or tsumo AOE, scaled by winner's remaining wait scarcity)
    for h in hora_evs:
        w_act = h["actor"]
        tgt = h["target"]
        if w_act == seat:
            continue
        w_real = win_wait_real.get(w_act, 4)
        p_opp_easy = min(0.85, w_real / 8.0)
        scarcity_mult = 1.0 + 0.85 * (1.0 - p_opp_easy)

        if tgt == seat:
            if not tenpai_is_riichi and push_events:
                last_p, _ = push_events[-1]
                base_pen = max(6.0, (1.0 - last_p * 3.5) * 14.0)
            else:
                base_pen = 12.0
            conv_luck -= min(24.0, base_pen * scarcity_mult * 0.75)
        elif w_act == tgt:
            d_self = deltas[seat] if seat < len(deltas) else 0
            if d_self < 0:
                conv_luck -= min(22.0, (5.0 + abs(d_self) / 550.0) * scarcity_mult * 0.85)

    if push_events and seat not in ron_losers:
        surv_bonus = sum(p_tot * 14.0 for p_tot, _ in push_events)
        conv_luck += min(12.0, surv_bonus)

    # Baseline 73.5 aligns empirical aggregate mean across normal games to ~66 (平常)
    luck = 73.5 + res_luck + max(-38.0, min(32.0, conv_luck))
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
    """Macro narrative tag with zero score distortion (Skill Score stays 100% pure Satori Q-loss)."""
    if overall_luck < 60:
        if rank == 1:
            return 0, "逆天改命"
        if rank == 2:
            return 0, "绝境连对"
        if rank == 3:
            return 0, "艰难避四"
        return 0, "无铳吃四" if deal_ins == 0 else "负重前行"
    if overall_luck >= 75:
        if rank == 1:
            return 0, "势如破竹" if final_score >= 45000 else "顺风夺魁"
        if rank == 2:
            return 0, "顺水推舟"
        return 0, "得势未收"
    if rank == 1:
        return 0, "稳扎稳打"
    if rank == 2:
        return 0, "守二有度"
    if rank == 3:
        return 0, "平稳过关"
    return 0, "防铳失利" if deal_ins == 0 else "遗憾吃四"


def decision_leverage_weight(q_all: Any, mask: Any, num_legal: int) -> float:
    """Leverage weight in [0.35, 1.35] so routine 2-choice skips don't dilute critical discards."""
    if num_legal <= 1:
        return 0.0
    legal_qs = []
    for i, m in enumerate(mask):
        if m:
            legal_qs.append(float(q_all[i]))
    if len(legal_qs) <= 1:
        return 0.0
    legal_qs.sort(reverse=True)
    gap = max(0.0, legal_qs[0] - legal_qs[1])
    choice_factor = min(1.0, 0.40 + 0.12 * min(num_legal, 5))
    sharp_factor = min(1.35, 0.70 + 0.65 * min(1.0, gap / 0.60))
    return max(0.35, min(1.35, choice_factor * sharp_factor))


def compute_play_score(q_loss_sum: float, weight_sum: float) -> int:
    """0..100 skill score from leverage-weighted Satori Q-loss."""
    if weight_sum <= 0.0:
        return 80
    # Mild smoothing (2.0 * 0.08) prevents 1 mistake in a 3-turn round from collapsing the round score
    avg_loss = (q_loss_sum + 0.16) / (weight_sum + 2.0)
    return int(round(max(0.0, min(100.0, 108.0 - avg_loss * 120.0))))
