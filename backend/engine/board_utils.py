import math
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

import riichienv
from backend.analysis.intent_analyzer import compute_discard_ukeire

from backend.ai.satori_engine import TILE_NAMES_37, mjai_to_deaka, tile136_to_mjai
from backend.ai.satori_state import TurnCounter, seat_rules

WIND_CN = ["东", "南", "西", "北"]
BAKAZE_MAP = {"E": "东", "S": "南", "W": "西", "N": "北"}


def find_last_kyoku_start(mjai_log: List[dict]) -> int:
    """Return index of the most recent start_kyoku event in mjai_log (reverse scan)."""
    for i in range(len(mjai_log) - 1, -1, -1):
        if mjai_log[i].get("type") == "start_kyoku":
            return i
    raise ValueError("缺少本局起手事件")


def compute_hand_shanten_waits(hand_136: List[int], state: Any) -> Tuple[int, List[str]]:
    """Compute exact shanten and wait tile names for a seat's closed hand + rule snapshot."""
    sh = int(riichienv.calculate_shanten(hand_136))
    waits = (
        [TILE_NAMES_37[i] for i, w in enumerate(state.waits) if w]
        if (sh == 0 and len(hand_136) % 3 == 1)
        else []
    )
    return sh, waits


def no_yaku_waits(board, waits, discard=None):
    """Open hands only. Test ordinary wins independently of furiten and visibility."""
    calls = (board.get("melds") or [[]])[0]
    if not waits or not any(m.get("type") in ("chi", "pon", "daiminkan", "kakan") for m in calls):
        return []
    seat = (board.get("seat_winds") or [None])[0]
    wind = (board.get("round_label") or "")[:1]
    if seat not in WIND_CN or wind not in WIND_CN:
        return []  # Incomplete legacy snapshot: don't guess the value winds.

    from riichienv import _riichienv as core

    winds = (riichienv.Wind.East, riichienv.Wind.South, riichienv.Wind.West, riichienv.Wind.North)
    conditions = [core.Conditions(tsumo=tsumo, player_wind=winds[WIND_CN.index(seat)],
                                  round_wind=winds[WIND_CN.index(wind)]) for tsumo in (False, True)]
    # Red and ordinary fives have identical yaku. Use distinct physical IDs
    # across the hand and melds, reserving one unused copy for the win.
    used = [0] * 34

    def allocate(p):
        k = TILE_NAMES_37.index(mjai_to_deaka(p))
        used[k] += 1
        if used[k] > 4:
            raise ValueError("too many copies")
        return k * 4 + 4 - used[k]

    try:
        tiles = list(board["human_hand"])
        if discard is not None:
            tiles.remove(discard)
        if len(tiles) + 3 * len(calls) != 13:
            return []
        melds = [riichienv.Meld(getattr(riichienv.MeldType, m["type"].capitalize()),
                               sorted(map(allocate, m["tiles"])), m["type"] != "ankan") for m in calls]
        hand = list(map(allocate, tiles))
        missing = []
        for pai in waits:
            k = TILE_NAMES_37.index(pai)
            if used[k] == 4:
                continue
            tile = k * 4 + 3 - used[k]
            # Native scorer expects a completed hand, including after a kan.
            evaluator = core.HandEvaluator(sorted(hand + [tile]), melds)
            ron = evaluator.calc(tile, [], [], conditions[0])
            if ron.has_win_shape and not ron.is_win and not evaluator.calc(tile, [], [], conditions[1]).is_win:
                missing.append(pai)
        return missing
    except (KeyError, ValueError, AttributeError):
        return []  # Unknown meld or inconsistent imported hand.


def discard_maps(board, legal, visible, current_shanten, state):
    """Share one shape calculation per tile kind between live ukeire and previews."""
    if not legal:
        return {}, {}
    ukeire, previews = {}, {}
    river = {mjai_to_deaka(d["pai"]) for d in board["discards"][0]}
    # The state flag also includes river furiten on the previous waits.
    temporary = state.at_furiten and not any(
        w and TILE_NAMES_37[i] in river for i, w in enumerate(state.waits)
    )
    by_kind = {}
    for action in legal:
        pai = action.get("tile")
        if action["kind"] != "discard" or not pai or pai in previews:
            continue
        cut = mjai_to_deaka(pai)
        if cut not in by_kind:
            info = compute_discard_ukeire(board, pai, include_tiles=True, visible=visible,
                                          include_waits=True)
            waits = info["waits"]
            info["no_yaku_waits"] = no_yaku_waits(board, waits, pai)
            sh = info["shanten"]
            by_kind[cut] = info, {
                "shanten": sh, "waits": waits, "no_yaku_waits": info["no_yaku_waits"],
                "remaining": info["ukeire"] if sh == 0 else 0,
                "ukeire": info["ukeire"],
                "furiten": sh == 0 and (temporary or cut in waits or not river.isdisjoint(waits)),
                "backtrack": sh > current_shanten,
            }
        ukeire[pai], previews[pai] = by_kind[cut]
    return ukeire, previews


def discard_waits(previews):
    """Keep alternate lines separate from the player's actual waits."""
    lines = {frozenset(p["waits"]) for p in previews.values()
             if p["shanten"] == 0 and p["waits"]}
    tiles = sorted(set().union(*lines), key=sort_tile_key)
    return (tiles, []) if len(lines) == 1 else ([], tiles)


def table_waits(board, shanten, waits, previews):
    """A tile is unconditionally yakuless only if every cut offering it is."""
    if shanten != 0 or waits or not previews:
        return waits, [], no_yaku_waits(board, waits) if shanten == 0 else []
    direct, options = discard_waits(previews)
    viable = {w for p in previews.values() for w in p["waits"] if w not in p["no_yaku_waits"]}
    if direct and any(viable.intersection(p["no_yaku_waits"]) for p in previews.values()):
        # Identical shapes can still need different cuts to secure a yaku.
        direct, options = [], direct
    return direct, options, [w for w in direct or options if w not in viable]


def find_legal_idx(obs, chosen_act) -> int:
    """Return deterministic index of chosen_act within obs.legal_actions()."""
    key = (chosen_act.action_type, chosen_act.tile, tuple(chosen_act.consume_tiles))
    for i, la in enumerate(obs.legal_actions()):
        if (la.action_type, la.tile, tuple(la.consume_tiles)) == key:
            return i
    raise ValueError("所选动作不在当前合法菜单内")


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


def rule_snapshot(env, seat):
    """Read rules directly when only a final replay position needs evaluation."""
    waits, furiten = seat_rules(env, seat)
    counter = TurnCounter()
    log = env.mjai_log
    for event in log[find_last_kyoku_start(log):]:
        if event.get("actor") == seat:
            counter.advance(event["type"])
    return SimpleNamespace(waits=waits, at_furiten=furiten, at_turn=counter.turn)


def menu_weight(rows):
    return decision_leverage_weight([row["q"] for row in rows], [True] * len(rows), len(rows))


def replay_env_to_steps(
    seed: int,
    game_mode: str,
    steps: List[Dict[str, int]],
    encode_seat: Optional[int] = None,
    init_state: Optional[dict] = None,
) -> Tuple[riichienv.RiichiEnv, dict, List[Any], int]:
    """Deterministically recreate a RiichiEnv + rule snapshots at the exact step."""
    mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
    env = riichienv.RiichiEnv(game_mode=mode, seed=int(seed))
    obs_map = env.reset(**init_state) if init_state else env.reset()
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
    states = [rule_snapshot(env, p) if encode_seat in (None, p) else None for p in range(4)]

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
        "riichi_accepted": [offsets is not None for offsets in reach_offsets],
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
        "riichi_accepted": [snap["riichi_accepted"][s] for s in order],
        "reach_offsets": [
            [snap["reach_offsets"][s][r] for r in order] if snap.get("reach_offsets") and snap["reach_offsets"][s] else None
            for s in order
        ],
        "last_actor": rot_last_actor,
        "last_tile": snap["last_tile"],
        "names": ["你 (视角)", "下家", "对家", "上家"],
    }


def luck_tag_for(sc: int) -> str:
    if sc >= 80:
        return "天选"
    if sc >= 62:
        return "好调"
    if sc >= 39:
        return "平常"
    return "小背" if sc >= 21 else "天谴"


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


LUCK_VERSION = 2


def _luck_report(f: dict) -> dict:
    # Keep full precision for pooling. Only the displayed score is rounded.
    f["draw_z"] = f["draw_excess"] / math.sqrt(f["draw_variance"] + 1e-9)
    f["draw"] = 9.5 * f["draw_z"]
    score = max(5, min(99, round(50 + f["opening"] + f["draw"] + f["outcome"])))
    reasons = []
    if abs(f["opening"]) >= 4:
        reasons.append((abs(f["opening"]), "配牌偏佳" if f["opening"] > 0 else "配牌偏差"))
    if abs(f["draw"]) >= 4 and abs(f["draw_excess"]) >= .05:
        label = "摸牌顺畅" if f["draw"] > 0 else "摸牌不顺"
        reasons.append((abs(f["draw"]), f"{label}({f['draw_excess']:+.1f}进张)"))
    if f["tsumo_loss"]:
        reasons.append((abs(f["loss_points"]), f"被自摸 -{f['tsumo_loss']}"))
    if f["tsumo_hits"]:
        reasons.append((f["tsumo_points"], f"自摸×{f['tsumo_hits']}"))
    for key, label, weight in (("ura_hits", "里宝", 1.5), ("ippatsu_hits", "一发", 2)):
        if f[key]:
            reasons.append((weight * f[key] / math.sqrt(f["rounds"]), f"{label}×{f[key]}"))
    if abs(f["conversion"]) >= 4:
        reasons.append((abs(f["conversion"]), "听牌兑现" if f["conversion"] > 0 else "听牌未和"))
    reasons.sort(key=lambda item: -item[0])
    return {"score": score, "tag": luck_tag_for(score), "luck_version": LUCK_VERSION,
            "luck_factors": f, "luck_summary": [label for _, label in reasons[:3]]}


def compute_kyoku_luck(
    kyoku_events: List[dict], seat: int, hora_evs: List[dict], deltas: List[int],
    ura_markers: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Score one four-player MJAI round from the seat's information before each draw."""
    hand, melds = [], []
    visible = [0] * 34
    cache, shanten_cache = {}, {}
    init_shanten, init_dora = 3, 0
    excess = variance = 0.0
    draws = 0
    snapshot = None
    reached = ippatsu = declaration_discard = False
    last_tile = None
    wins = {}

    def reveal(tile):
        idx = _T34_FROM_DEAKA.get(mjai_to_deaka(tile)) if tile else None
        if idx is not None:
            visible[idx] += 1

    def ukeire(waits_only=False):
        return _ukeire_for_hand(hand, visible, cache=cache, shanten_cache=shanten_cache,
                                waits_only=waits_only)

    def check_tenpai():
        nonlocal snapshot
        sh, waits, remaining = ukeire(True)
        if sh > 0:
            snapshot = None
        elif sh == 0 and snapshot is None:
            snapshot = {"waits": [TILE_NAMES_37[i] for i in sorted(waits)],
                        "remaining": remaining, "unknown": 136 - sum(visible)}
        return sh

    def remove(tile):
        if tile in hand:
            hand.remove(tile)
        else:
            for i, other in enumerate(hand):
                if mjai_to_deaka(other) == mjai_to_deaka(tile):
                    hand.pop(i)
                    break

    for ev in kyoku_events:
        kind = ev.get("type")
        own = ev.get("actor") == seat
        tile = ev.get("pai")
        if kind == "start_kyoku":
            hand = list(ev["tehais"][seat][:13])
            marker = ev.get("dora_marker")
            dora = dora_from_marker(marker) if marker and marker != "?" else None
            reveal(marker)
            for p in hand:
                reveal(p)
                init_dora += int(p.endswith("r")) + int(mjai_to_deaka(p) == dora)
            init_shanten = check_tenpai()
        elif kind == "dora":
            reveal(ev.get("dora_marker"))
        elif kind == "tsumo" and own:
            if len(hand) % 3 == 1 and tile and tile != "?":
                sh, effective, count = ukeire()
                if sh >= 1 and count:
                    # Includes concealed opponents and all unrevealed dead-wall tiles.
                    p = count / (136 - sum(visible))
                    excess += int(_T34_FROM_DEAKA.get(mjai_to_deaka(tile)) in effective) - p
                    variance += p * (1 - p)
                    draws += 1
            hand.append(tile)
            reveal(tile)
        elif kind == "reach" and own:
            reached = ippatsu = declaration_discard = True
        elif kind == "reach_accepted" and own and not reached:
            reached = ippatsu = True
        elif kind == "dahai":
            last_tile = tile
            if own:
                remove(tile)
                if not declaration_discard:
                    ippatsu = False
                declaration_discard = False
                check_tenpai()
            else:
                reveal(tile)
        elif kind in ("chi", "pon", "daiminkan", "ankan", "kakan"):
            ippatsu = False
            # Called discard was already exposed. Kakan only exposes the fourth tile.
            consumed = [tile] if kind == "kakan" else ev["consumed"]
            if kind in ("kakan", "ankan"):
                last_tile = consumed[0]
            if own:
                for c in consumed:
                    remove(c)
                melds.extend(consumed)
                if kind in ("chi", "pon", "daiminkan"):
                    melds.append(tile)
                if len(hand) % 3 == 1:
                    check_tenpai()
            else:
                for c in consumed:
                    reveal(c)
        elif kind == "hora":
            wins[ev["actor"]] = ev

    for h in hora_evs:
        wins[h["actor"]] = {**wins.get(h["actor"], {}), **h}
    win = wins.get(seat)
    tsumo = bool(win and win["target"] == seat)
    loss = 0
    for actor, h in wins.items():
        if actor != seat and h["target"] == actor:
            payments = h.get("deltas") or deltas
            loss = max(0, -payments[seat]) if len(payments) > seat else 0

    ura_hits = ippatsu_hits = 0
    rare = 0.0
    if win and reached:
        # Legacy single-winner logs can lack a per-hora field. An explicit [] wins.
        markers = win.get("ura_markers", ura_markers if len(wins) == 1 else None) or []
        tiles = hand + melds
        ron = win.get("pai") or last_tile
        if not tsumo and ron and len(hand) % 3 == 1:
            tiles.append(ron)
        for marker in markers:
            ura = dora_from_marker(marker)
            ura_hits += sum(mjai_to_deaka(t) == ura for t in tiles)
        ippatsu_hits = int(ippatsu)
        # Conditional reference rates per indicator and per riichi win.
        rare = min(4.5, 1.5 * (ura_hits - .4 * len(markers))) + 2 * (ippatsu_hits - .2)

    # Same mild conversion residual for dama and riichi. No penalty after folding.
    conversion = 12 * (int(bool(win)) - .45) if snapshot is not None else 0.0
    # Pair each payer's penalty with the winner's credit. This term sums to zero
    # across seats and large hands have diminishing marginal impact.
    loss_points = -2.0 * math.sqrt(loss / 500)
    tsumo_points = 0.0
    if tsumo:
        payments = win.get("deltas") or deltas
        tsumo_points = 2.0 * sum(math.sqrt(-d / 500) for i, d in enumerate(payments) if i != seat and d < 0)
    f = dict(rounds=1, init_shanten=init_shanten, init_dora=init_dora,
             opening=7 * (3.57 - init_shanten) + 4 * (init_dora - 0.68),
             draw_count=draws, draw_excess=excess, draw_variance=variance,
             tenpai_snapshot=snapshot, conversion=conversion, ura_hits=ura_hits,
             ippatsu_hits=ippatsu_hits, tsumo_hits=int(tsumo), tsumo_loss=loss,
             loss_points=loss_points, tsumo_points=tsumo_points, rare=rare,
             outcome=conversion + rare + tsumo_points + loss_points)
    return {**_luck_report(f), "init_shanten": init_shanten, "draw_excess": excess}


def aggregate_game_luck(round_lucks: List[dict]) -> dict:
    """Pool raw round statistics before standardization, clipping or rounding."""
    rows = [r["luck_factors"] for r in round_lucks]
    n = len(rows)
    f = {"rounds": n}
    for key in ("draw_count", "draw_excess", "draw_variance", "ura_hits", "ippatsu_hits",
                "tsumo_hits", "tsumo_loss", "opening", "conversion", "loss_points", "tsumo_points", "rare", "outcome",
                "init_shanten", "init_dora"):
        f[key] = sum(row[key] for row in rows)
    for key in ("opening", "conversion", "loss_points", "tsumo_points", "rare", "outcome"):
        f[key] /= math.sqrt(max(1, n))
    for key in ("init_shanten", "init_dora"):
        f[key] = f[key] / n if n else None
    return _luck_report(f)


def compute_macro_play_bonus(overall_luck: int, rank: int, final_score: int, deal_ins: int) -> Tuple[int, str]:
    """Macro narrative tag with zero score distortion (Skill Score stays 100% pure Satori Q-loss)."""
    if overall_luck < 39:
        if rank == 1:
            return 0, "逆天改命"
        if rank == 2:
            return 0, "绝境连对"
        if rank == 3:
            return 0, "艰难避四"
        return 0, "无铳吃四" if deal_ins == 0 else "负重前行"
    if overall_luck >= 62:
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


def aggregate_play_score(round_totals, bonus=0):
    loss = weight = 0.0
    for q, w in round_totals:
        loss += q
        weight += w
    base = compute_play_score(loss, weight)
    return None if base is None else max(0, min(100, base + bonus))


def compute_play_score(q_loss_sum: float, weight_sum: float) -> Optional[int]:
    """0..100 skill score from leverage-weighted Satori Q-loss."""
    if weight_sum <= 0.0:
        return None
    avg_loss = (q_loss_sum + 0.08) / (weight_sum + 1.5)
    return int(round(max(0.0, min(100.0, 100.0 * math.exp(-0.82 * avg_loss)))))
