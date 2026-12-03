#!/usr/bin/env python3
"""
魂天道场 · 单步 500 盘同牌山配对蒙特卡洛验算工具 (sim_turn.py)

支持格式：雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml（复用 review_paipu.py 统一解析）
原理：
  提取指定局指定巡本家的真实 14 张手牌、宝牌指示牌、场风/本场/供托与四家点数，
  构造 500 组完全相同的随机牌山，由 4× Mortal-S42 AI（默认雀豪 master，可选魂天/雀圣/雀杰）
  强制对比候选切牌并打完本局，输出和了率、自摸数、放铳率、立直率、和牌均点、局均净点与 t 检验结论。

用法示例：
  python sim_turn.py 牌谱.json --round 7 --turn 1
  python sim_turn.py 牌谱.json --round 7 --turn 1 --tiles 3m 6z --trials 500 --ai master
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

MORTAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(MORTAL_DIR))

import riichienv
from mortal_engine import (
    DIFFICULTY_PRESETS,
    MortalModel,
    TILE_NAMES_37,
    V4PlayerState,
    match_idx_to_legal,
    tile136_to_mjai,
)
from review_paipu import load_paipu_bytes, ms_to_mjai


def normalize_tile_arg(t: str) -> str:
    s = t.strip()
    if s in TILE_NAMES_37:
        return s
    m = ms_to_mjai(s.lower())
    if m in TILE_NAMES_37:
        return m
    u = s.upper()
    if u in TILE_NAMES_37:
        return u
    raise ValueError(f"无法识别的牌名: {t}（示例: 3m, 6z, 0p, F, 5mr）")


def extract_turn_snapshot(game: dict, round_idx: int, turn_no: int, seat: Optional[int] = None) -> dict:
    pov = game["pov_seat"] if seat is None else int(seat) % 4
    rd = next((r for r in game["rounds"] if r["idx"] == round_idx), None)
    if rd is None:
        raise ValueError(f"牌谱中不存在第 {round_idx} 局（共 {len(game['rounds'])} 局）")

    evs = rd["events"]
    sk = evs[0]
    hand = list(sk["tehais"][pov])
    dora_marker = sk["dora_marker"]
    cur_turn = 0

    for i, ev in enumerate(evs):
        et = ev["type"]
        actor = ev.get("actor", -1)
        if et == "tsumo" and actor == pov:
            cur_turn += 1
            hand.append(ev["pai"])
            if cur_turn == turn_no:
                actual_discard = None
                for nxt in evs[i + 1:]:
                    if nxt.get("actor") == pov and nxt["type"] == "dahai":
                        actual_discard = nxt["pai"]
                        break
                    if nxt["type"] in ("end_kyoku", "hora", "ryukyoku"):
                        break
                return {
                    "round_idx": round_idx,
                    "label": rd["label"],
                    "turn": turn_no,
                    "pov": pov,
                    "chang": rd["chang"],
                    "oya": rd["oya"],
                    "ben": rd["ben"],
                    "liqibang": rd["liqibang"],
                    "scores": list(rd["scores_start"]),
                    "dora_marker": dora_marker,
                    "hand_mjai": list(hand),
                    "actual_discard": actual_discard,
                }
        elif et == "dahai" and actor == pov:
            if ev["pai"] in hand:
                hand.remove(ev["pai"])
        elif et in ("chi", "pon", "daiminkan", "ankan") and actor == pov:
            for c in ev.get("consumed") or []:
                if c in hand:
                    hand.remove(c)
        elif et == "kakan" and actor == pov:
            if ev.get("pai") in hand:
                hand.remove(ev["pai"])

    raise ValueError(f"第 {round_idx} 局未达到第 {turn_no} 巡（本家最多摸到第 {cur_turn} 巡）")


def mjai_hand_to_tids136(hand_mjai: List[str], dora_mjai: str) -> Tuple[List[int], int]:
    used = set()

    def alloc(t: str) -> int:
        if t == "5mr":
            tid = 16
        elif t == "5pr":
            tid = 52
        elif t == "5sr":
            tid = 88
        else:
            t34 = TILE_NAMES_37.index(t)
            start = 1 if t34 in (4, 13, 22) else 0
            tid = -1
            for c in range(start, 4):
                cand = t34 * 4 + c
                if cand not in used:
                    tid = cand
                    break
            if tid < 0:
                for c in range(0, 4):
                    cand = t34 * 4 + c
                    if cand not in used:
                        tid = cand
                        break
        used.add(tid)
        return tid

    tids = [alloc(t) for t in hand_mjai]
    dora_tid = alloc(dora_mjai)
    return tids, dora_tid


def run_paired_simulation(
    model: MortalModel,
    snap: dict,
    choices_mjai: List[str],
    trials: int = 500,
    difficulty: str = "master",
):
    if len(snap["hand_mjai"]) != 14:
        raise ValueError(f"当前巡目手牌不是 14 张门清手牌（实际 {len(snap['hand_mjai'])} 张），暂不支持副露中途直接切牌模拟")

    pov = snap["pov"]
    rot_scores = [snap["scores"][(pov + i) % 4] for i in range(4)]
    hand_tids, dora_tid = mjai_hand_to_tids136(snap["hand_mjai"], snap["dora_marker"])

    probe_env = riichienv.RiichiEnv("4p-red-half")
    probe_obs = probe_env.reset(oya=0, round_wind=snap["chang"], scores=list(rot_scores), wall=list(range(136)))
    probe_evs = [json.loads(x) for x in probe_obs[0].new_events()]
    sk = next(e for e in probe_evs if e["type"] == "start_kyoku")
    seat0_slots = list(probe_obs[0].hand)
    dora_slot = next(idx for idx in range(122, 136) if tile136_to_mjai(idx) == sk["dora_marker"])

    def build_wall(seed: int) -> List[int]:
        rng = random.Random(seed)
        used = set(hand_tids) | {dora_tid}
        rem = [t for t in range(136) if t not in used]
        rng.shuffle(rem)
        wall = [None] * 136
        for pos, tid in zip(seat0_slots, hand_tids):
            wall[pos] = tid
        wall[dora_slot] = dora_tid
        it = iter(rem)
        for idx in range(136):
            if wall[idx] is None:
                wall[idx] = next(it)
        return wall

    def run_chunk(choice_mj: str, seeds: List[int]) -> List[Tuple[int, bool, bool, bool, bool]]:
        idx37 = TILE_NAMES_37.index(choice_mj)
        n = len(seeds)
        envs, obs_maps, states_list, active = [], [], [], []
        for s in seeds:
            env = riichienv.RiichiEnv("4p-red-half")
            obs_map = env.reset(
                oya=0,
                round_wind=snap["chang"],
                scores=list(rot_scores),
                honba=snap["ben"],
                kyotaku=snap["liqibang"],
                wall=build_wall(s),
            )
            sts = [V4PlayerState(p, quick_eval=False) for p in range(4)]
            evs0 = list(obs_map[0].new_events())
            sts[0].update_events(evs0, encode_last=False)
            act0 = match_idx_to_legal(obs_map[0].legal_actions(), idx37, obs=obs_map[0], state=sts[0], actor=0)
            obs_map = env.step({0: act0})
            envs.append(env)
            obs_maps.append(obs_map)
            states_list.append(sts)
            active.append(True)

        rows: List[Any] = [None] * n
        steps = 0
        while any(active) and steps < 260:
            steps += 1
            batch_items, batch_meta = [], []
            pending = [{} for _ in range(n)]
            for g in range(n):
                if not active[g]:
                    continue
                for p, obs in obs_maps[g].items():
                    evs = list(obs.new_events())
                    legal = obs.legal_actions()
                    if len(legal) == 1:
                        states_list[g][p].update_events(evs, encode_last=False)
                        pending[g][p] = legal[0]
                    else:
                        states_list[g][p].update_events(evs, encode_last=True)
                        batch_items.append((states_list[g][p], p, difficulty))
                        batch_meta.append((g, p, legal, obs))

            if batch_items:
                preds = model.evaluate_batch_indices(batch_items)
                for (g, p, legal, obs), (cidx, kidx) in zip(batch_meta, preds):
                    pending[g][p] = match_idx_to_legal(legal, cidx, kidx, obs=obs, state=states_list[g][p], actor=p)

            for g in range(n):
                if not active[g]:
                    continue
                if not pending[g]:
                    active[g] = False
                    rows[g] = (0, False, False, False, False)
                    continue
                obs_maps[g] = envs[g].step(pending[g])
                tail = envs[g].mjai_log[-8:]
                ended = envs[g].done() or any(
                    (json.loads(x) if isinstance(x, str) else x).get("type") == "end_kyoku" for x in tail
                )
                if ended:
                    active[g] = False
                    sc = envs[g].scores()
                    delta = sc[0] - rot_scores[0]
                    won = tsumo = dealt_in = riichi0 = False
                    for item in envs[g].mjai_log:
                        ev = json.loads(item) if isinstance(item, str) else item
                        t = ev.get("type")
                        if t == "reach" and ev.get("actor") == 0:
                            riichi0 = True
                        elif t == "hora":
                            if ev.get("actor") == 0:
                                won = True
                                if ev.get("target") == 0:
                                    tsumo = True
                            elif ev.get("target") == 0:
                                dealt_in = True
                    rows[g] = (delta, won, tsumo, dealt_in, riichi0)
        return rows

    diff_label = DIFFICULTY_PRESETS.get(difficulty, {}).get("short", difficulty)
    print(f"=== 同牌山配对蒙特卡洛验算 ({trials} 组 · 全员 {diff_label} AI) ===")
    print(f"局面: R{snap['round_idx']:02d} {snap['label']} T{snap['turn']:02d} | 宝牌指示: {snap['dora_marker']} | 手牌: {' '.join(snap['hand_mjai'])}")
    print(f"对比切牌: {' vs '.join(choices_mjai)}\n")

    t0 = time.time()
    all_seeds = [5000 + i for i in range(trials)]
    chunk_size = 250
    by_tile: Dict[str, List[Tuple[int, bool, bool, bool, bool]]] = {c: [] for c in choices_mjai}

    for start in range(0, trials, chunk_size):
        chunk = all_seeds[start:start + chunk_size]
        for c in choices_mjai:
            by_tile[c].extend(run_chunk(c, chunk))
        print(f"进度: {min(trials, start + chunk_size)}/{trials} 组 ({time.time() - t0:.1f}s)...", flush=True)

    print("")
    deltas_map: Dict[str, List[int]] = {}
    for c in choices_mjai:
        rows = by_tile[c]
        n = len(rows)
        ds = [r[0] for r in rows]
        deltas_map[c] = ds
        wins = sum(1 for r in rows if r[1])
        tsumos = sum(1 for r in rows if r[2])
        d_ins = sum(1 for r in rows if r[3])
        riichis = sum(1 for r in rows if r[4])
        wpts = [r[0] for r in rows if r[1]]
        avg_w = sum(wpts) / len(wpts) if wpts else 0.0
        avg_d = sum(ds) / n
        print(
            f"  切 {c:<4s} | 和了={wins:3d}/{n} ({100*wins/n:4.1f}%, 自摸{tsumos:3d}) | "
            f"放铳={d_ins:3d} ({100*d_ins/n:4.1f}%) | 立直={100*riichis/n:4.1f}% | "
            f"和牌均点={avg_w:+6.0f} | 局均净点={avg_d:+6.0f}"
        )

    if len(choices_mjai) >= 2:
        c0, c1 = choices_mjai[0], choices_mjai[1]
        diffs = [a - b for a, b in zip(deltas_map[c0], deltas_map[c1])]
        mean_d = sum(diffs) / len(diffs)
        var = sum((x - mean_d) ** 2 for x in diffs) / max(1, len(diffs) - 1)
        se = math.sqrt(var / len(diffs))
        t_stat = mean_d / se if se > 0 else 0.0
        sig = "统计显著" if abs(t_stat) >= 1.96 else "差异在统计波动范围内"
        win_c = c0 if mean_d > 0 else c1
        print(f"\n配对期望差 (切 {c0} - 切 {c1}) = {mean_d:+.1f} ± {se:.1f} 点/局 (t = {t_stat:+.2f}, {sig}, 胜出: 切 {win_c})")
    print(f"总耗时: {time.time() - t0:.1f}s")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="雀魂 / 天凤牌谱单步 500 盘蒙特卡洛配对验算工具")
    parser.add_argument("input", type=Path, help="牌谱文件路径（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")
    parser.add_argument("--round", type=int, required=True, help="局号（从 1 开始，如 --round 7）")
    parser.add_argument("--turn", type=int, required=True, help="本家巡目（从 1 开始，如 --turn 1）")
    parser.add_argument("--tiles", nargs="+", required=True, help="要对比的 2~3 张切牌（如 --tiles 3m 6z）")
    parser.add_argument("--trials", type=int, default=500, help="配对模拟组数（默认 500 组 = 1000 局）")
    parser.add_argument("--ai", type=str, default="master", choices=list(DIFFICULTY_PRESETS.keys()), help="AI 水平: expert/master/saint/konten（默认 master 雀豪）")
    parser.add_argument("--seat", type=int, default=None, help="可选覆盖座位号 0-3（默认自动本家）")
    args = parser.parse_args()

    if not args.input.exists():
        print(f"找不到牌谱文件: {args.input}", file=sys.stderr)
        return 1

    game = load_paipu_bytes(args.input.read_bytes())
    snap = extract_turn_snapshot(game, args.round, args.turn, seat=args.seat)
    choices = [normalize_tile_arg(t) for t in args.tiles]
    model = MortalModel.get()
    run_paired_simulation(model, snap, choices, trials=args.trials, difficulty=args.ai)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
