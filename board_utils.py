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
    """Extract sorted opponent closed hands relative to pov_seat (god-view, for export only)."""
    return {
        "下家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 1) % 4]], key=sort_tile_key),
        "对家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 2) % 4]], key=sort_tile_key),
        "上家": sorted([tile136_to_mjai(t) for t in env.hands[(pov_seat + 3) % 4]], key=sort_tile_key),
    }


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
