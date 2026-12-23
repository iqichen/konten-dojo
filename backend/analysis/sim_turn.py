#!/usr/bin/env python3
"""
魂天道场 · 单步 500 盘同牌山配对蒙特卡洛验算工具 (sim_turn.py)

支持格式：雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml（复用 review_paipu.py 统一解析）
原理：
  按行动席的真实公开历史采样隐藏世界，每个世界共享牌山和四座 Satori 3.0 决策前缀，
  强制对比候选切牌并打完本局，输出和了率、自摸数、放铳率、立直率、和牌均点、局均净点与 t 检验结论。

用法示例：
  python -m backend.analysis.sim_turn 牌谱.json --round 7 --turn 1 --tiles 3m 6z
  python -m backend.analysis.sim_turn 牌谱.json --round 7 --event-index 12 --tiles 3m 6z
  python -m backend.analysis.sim_turn 牌谱.json --round 7 --turn 1 --tiles 3m 6z --trials 500 --ai master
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

from backend.ai.satori_state import TurnCounter
from backend.engine.seat_history import public_history
from backend.analysis.public_worlds import PublicPosition
from backend.analysis.rollout_driver import actor_lane, advance_tables, table_actions, step_table
from backend.ai.satori_engine import (
    DIFFICULTY_PRESETS,
    SatoriModel,
    TILE_NAMES_37,
)
from backend.replay.review_paipu import load_paipu_bytes, ms_to_mjai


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
    raise ValueError(f"无法识别的牌名：{t}（示例：3m、6z、0p、F、5mr）")


def extract_turn_snapshot(game: dict, round_idx: int, turn_no: Optional[int] = None, seat: Optional[int] = None,
                          event_index: Optional[int] = None) -> dict:
    pov = game["pov_seat"] if seat is None else int(seat) % 4
    rd = next((r for r in game["rounds"] if r["idx"] == round_idx), None)
    if rd is None:
        raise ValueError(f"牌谱中不存在第 {round_idx} 局（共 {len(game['rounds'])} 局）")

    evs = rd["events"]
    # Review ev_idx points to the chosen discard/declaration. Accept it as
    # well as the triggering draw/call, without feeding the choice to the AI.
    if event_index is not None:
        if not 0 <= event_index < len(evs):
            raise ValueError(f"事件索引越界：{event_index}")
        action = evs[event_index]
        if action.get("actor") == pov and action["type"] in ("dahai", "reach", "ankan", "kakan"):
            event_index -= 1
            while event_index >= 0 and evs[event_index]["type"] in ("dora", "reach_accepted", "none", "reach"):
                event_index -= 1
    sk = evs[0]
    hand = list(sk["tehais"][pov])
    dora_marker = sk["dora_marker"]
    counter = TurnCounter()

    for i, ev in enumerate(evs):
        et = ev["type"]
        actor = ev.get("actor", -1)
        if actor != pov:
            continue
        counter.advance(et)
        if et == "tsumo":
            hand.append(ev["pai"])
        elif et in ("chi", "pon", "daiminkan", "ankan"):
            for tile in ev.get("consumed") or []:
                hand.remove(tile)
        elif et in ("dahai", "kakan"):
            hand.remove(ev["pai"])
        if et in ("tsumo", "chi", "pon"):
            if (turn_no is None or counter.turn == turn_no) and (event_index is None or i == event_index):
                actual_discard = None
                for nxt in evs[i + 1:]:
                    if nxt.get("actor") == pov and nxt["type"] == "dahai":
                        actual_discard = nxt["pai"]
                        break
                    if nxt["type"] in ("end_kyoku", "hora", "ryukyoku", "ankan", "kakan"):
                        break
                return {
                    "events": public_history(evs[:i+1], pov),
                    "round_idx": round_idx,
                    "label": rd["label"],
                    "turn": counter.turn,
                    "event_index": i,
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

    raise ValueError(f"第 {round_idx} 局找不到对应摸牌或吃碰事件（巡目 {turn_no}，事件 {event_index}）")


def run_paired_simulation(
    model: SatoriModel,
    snap: dict,
    choices_mjai: List[str],
    trials: int = 500,
    difficulty: str = "master",
):
    if trials <= 0:
        raise ValueError("trials 必须为正数")
    if not snap.get("events"):
        raise ValueError("缺少真实局面历史，无法进行时序推演")
    pov = snap["pov"]
    position = PublicPosition.from_events(snap["events"], pov)
    if not choices_mjai or len(set(choices_mjai)) != len(choices_mjai):
        raise ValueError("需要不同的候选切牌")
    diff_label = DIFFICULTY_PRESETS.get(difficulty, {}).get("short", difficulty)
    print(f"同牌山配对蒙特卡洛验算（{trials} 组 · 全员 {diff_label} AI）")
    print(f"局面：R{snap['round_idx']:02d} {snap['label']} T{snap['turn']:02d} | 宝牌指示：{snap['dora_marker']} | 手牌：{' '.join(snap['hand_mjai'])}")
    print(f"对比切牌：{' vs '.join(choices_mjai)}\n")

    t0 = time.time()
    by_tile = {c: [None] * trials for c in choices_mjai}
    with actor_lane(model) as lane:
        branches = len(choices_mjai)
        size = lane.size // (branches * 4)
        if not size:
            raise ValueError("候选数量超过批处理容量")
        for start in range(0, trials, size):
            stop = min(start + size, trials)
            worlds = list(model._encode_pool.map(position.sample, range(5000+start, 5000+stop)))
            menus = lane.seed_worlds([h for _, h, _ in worlds], branches)
            games = []
            for j, (source, history, _) in enumerate(worlds):
                for tile in choices_mjai:
                    env = source.clone()
                    menu = menus[4*len(games)+pov]
                    # CLI names only a tile. Prefer the highest-policy legal origin.
                    move = next((r for r in menu if r["idx"] == TILE_NAMES_37.index(tile)), None)
                    if move is None:
                        raise ValueError(f"无法切出 {tile}")
                    games.append(dict(env=env, obs_map=env.get_observations(), pending={}, done=False,
                                      tile=tile, world=start+j, cursor=len(env.mjai_log), forced=move,
                                      initial=env.scores()[pov], offset=len(env.mjai_log),
                                      rngs=[random.Random((5000+start+j)*4+p) for p in range(4)]))
            for tick in range(256):
                if all(g["done"] for g in games):
                    break
                if tick:
                    menus = advance_tables(lane, games)
                steps = [(g, table_actions(g, menus, i, [difficulty]*4,
                          {pov: g["forced"]} if not tick else None))
                         for i, g in enumerate(games) if not g["done"]]
                list(model._encode_pool.map(step_table, steps))
                for g, _ in steps:
                    env = g["env"]
                    if not (env.done() or env.needs_initialize_next_round or
                            any(e["type"] == "end_kyoku" for e in env.mjai_log[-8:])):
                        continue
                    g["done"] = True
                    events = env.mjai_log[g["offset"]:]
                    wins = [e for e in events if e["type"] == "hora"]
                    by_tile[g["tile"]][g["world"]] = (
                        env.scores()[pov] - g["initial"], any(e["actor"] == pov for e in wins),
                        any(e["actor"] == e["target"] == pov for e in wins),
                        any(e["actor"] != pov == e["target"] for e in wins),
                        any(e["type"] == "reach" and e["actor"] == pov for e in events))
            if not all(g["done"] for g in games):
                raise RuntimeError("配对模拟未完整结束")
            print(f"进度：{stop}/{trials} 组（{time.time() - t0:.1f}s）…", flush=True)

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
            f"  切 {c:<4s} | 和了={wins:3d}/{n}（{100*wins/n:4.1f}%，自摸{tsumos:3d}） | "
            f"放铳={d_ins:3d}（{100*d_ins/n:4.1f}%） | 立直={100*riichis/n:4.1f}% | "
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
        verdict = "平局" if mean_d == 0 else f"胜出：切 {c0 if mean_d > 0 else c1}"
        print(f"\n配对期望差（切 {c0} − 切 {c1}） = {mean_d:+.1f} ± {se:.1f} 点/局（t = {t_stat:+.2f}，{sig}，{verdict}）")
    print(f"总耗时：{time.time() - t0:.1f}s")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="雀魂 / 天凤牌谱单步 500 盘蒙特卡洛配对验算工具")
    parser.add_argument("input", type=Path, help="牌谱文件路径（支持雀魂 JSON / 天凤 JSON / 天凤 .mjlog/.xml）")
    parser.add_argument("--round", type=int, required=True, help="局号（从 1 开始，如 --round 7）")
    parser.add_argument("--turn", type=int, help="本家巡目（从 1 开始，如 --turn 1）")
    parser.add_argument("--event-index", type=int, help="局内事件索引（从 0 开始，本家摸牌、吃碰或复盘打牌索引，区分同巡岭上）")
    parser.add_argument("--tiles", nargs="+", required=True, help="要对比的 2~3 张切牌（如 --tiles 3m 6z）")
    parser.add_argument("--trials", type=int, default=500, help="配对模拟组数（默认 500 组 = 1000 局）")
    parser.add_argument("--ai", type=str, default="master", choices=list(DIFFICULTY_PRESETS.keys()), help="AI 水平：expert/master/saint/konten（默认 master 雀豪）")
    parser.add_argument("--seat", type=int, default=None, help="可选覆盖座位号 0-3（默认自动本家）")
    args = parser.parse_args()

    if args.turn is None and args.event_index is None:
        parser.error("请提供 --turn 或 --event-index")
    if args.trials <= 0:
        parser.error("--trials 必须为正数")
    if not args.input.exists():
        print(f"找不到牌谱文件：{args.input}", file=sys.stderr)
        return 1

    game = load_paipu_bytes(args.input.read_bytes())
    snap = extract_turn_snapshot(game, args.round, args.turn, seat=args.seat, event_index=args.event_index)
    choices = [normalize_tile_arg(t) for t in args.tiles]
    model = SatoriModel.get()
    run_paired_simulation(model, snap, choices, trials=args.trials, difficulty=args.ai)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
