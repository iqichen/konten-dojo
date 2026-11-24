import random
import threading
import time
from typing import Dict, List, Optional

import mjai.mlibriichi as libriichi
import riichienv

from board_utils import reconstruct_kyoku_state, rotate_kyoku_state
from mortal_engine import (
    MortalModel,
    TILE_NAMES_37,
    match_mjai_to_legal,
)


def _describe_context(board: dict, shanten: int, top_cands: List[dict], turn: int) -> str:
    opp_riichi = [board["names"][i] for i in (1, 2, 3) if board["riichi_declared"][i]]
    opp_melds = [f"{board['names'][i]}({len(board['melds'][i])}副露)" for i in (1, 2, 3) if len(board["melds"][i]) >= 2]
    tags = [f"第 {turn} 巡", f"{shanten} 向听" if shanten > 0 else "听牌中"]
    if opp_riichi:
        tags.append("⚡ " + "/".join(opp_riichi) + "已立直")
    if opp_melds:
        tags.append("🔔 " + "/".join(opp_melds))
    action_types = {c["mjai"].get("type") for c in top_cands}
    if "reach" in action_types:
        tags.append("立直 vs 默听")
    elif action_types & {"pon", "chi", "daiminkan", "ankan", "kakan"}:
        tags.append("鸣牌 vs 跳过")
    elif opp_riichi:
        tags.append("攻守 / 押引判断")
    else:
        tags.append("牌效 / 打点取舍")
    return " ｜ ".join(tags)


class PuzzleBank:
    """Generates & caches real 4xMortal high-signal decision spots for early / mid / late stages."""

    POOL_CAP = 60

    def __init__(self):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.pool: Dict[str, List[dict]] = {"early": [], "mid": [], "late": []}
        self._prewarm_started = False
        self._prewarm_event = threading.Event()

    def start_prewarm(self):
        """Start a lightweight background thread to keep the puzzle pool warm for instant UX."""
        if self._prewarm_started:
            return
        self._prewarm_started = True
        self._prewarm_event.set()
        t = threading.Thread(target=self._prewarm_loop, name="puzzle-prewarm", daemon=True)
        t.start()

    def _needs_prewarm(self) -> bool:
        with self.lock:
            for st in ("early", "mid", "late"):
                items = self.pool[st]
                if len(items) < 10:
                    return True
                if sum(1 for x in items if self._matches_window(x["valid_cands"], 3)) < 3:
                    return True
                if sum(1 for x in items if self._matches_window(x["valid_cands"], 4)) < 1:
                    return True
            return False

    def _prewarm_loop(self):
        # Give server startup a brief moment before background rollouts begin
        time.sleep(0.5)
        while True:
            self._prewarm_event.wait(timeout=5.0)
            self._prewarm_event.clear()
            rounds = 0
            while self._needs_prewarm() and rounds < 8:
                try:
                    collected = self._rollout_one_round()
                    if collected:
                        with self.lock:
                            for st_key, snap in collected:
                                if len(self.pool[st_key]) < self.POOL_CAP:
                                    self.pool[st_key].append(snap)
                except Exception:
                    break
                rounds += 1
                time.sleep(0.08)

    @staticmethod
    def _classify_stage(turn: int, any_opp_riichi: bool) -> str:
        if turn <= 5:
            return "early"
        if turn <= 10 and not (turn >= 9 and any_opp_riichi):
            return "mid"
        return "late"

    @staticmethod
    def _calc_rel_probs(cands: List[dict]) -> List[float]:
        qs = [c["q"] for c in cands]
        max_q = max(qs)
        exps = [pow(2.718281828, (q - max_q) / 0.65) for q in qs]
        s_exp = sum(exps) or 1.0
        return [round(100.0 * e / s_exp, 1) for e in exps]

    @classmethod
    def _matches_window(cls, valid: List[dict], num_choices: int) -> bool:
        if len(valid) < num_choices:
            return False
        sub = valid[:num_choices]
        if any(c["prob"] < 10.0 for c in sub):
            return False
        rels = cls._calc_rel_probs(sub)
        diff = round(rels[0] - rels[1], 1)
        return 10.0 < diff < 25.0

    def _rollout_one_round(
        self,
        target_stage: Optional[str] = None,
        target_n: int = 3,
    ) -> List[tuple]:
        """Play 1 fast round of 4xMortal and return matching (stage, snapshot) pairs without holding pool lock."""
        env = riichienv.RiichiEnv(game_mode="4p-red-half")
        obs_map = env.reset()
        states = [libriichi.state.PlayerState(i) for i in range(4)]
        step_id = 0
        synced_step = [-1, -1, -1, -1]
        kyoku_start = 0

        collected: List[tuple] = []
        steps = 0
        max_steps = 110 if target_stage != "early" else 42

        while not env.done() and steps < max_steps:
            steps += 1
            log = env.mjai_log
            if any(ev.get("type") in ("hora", "ryukyoku", "end_kyoku") for ev in log[kyoku_start:]):
                break
            for idx_l, ev in enumerate(log):
                if ev.get("type") == "start_kyoku":
                    kyoku_start = idx_l

            actions = {}
            found_target = False
            for p, obs in obs_map.items():
                if synced_step[p] != step_id:
                    for ev_str in obs.new_events():
                        states[p].update(ev_str)
                    synced_step[p] = step_id

                res = self.model.evaluate_state(states[p], p, "saint" if p % 2 == 1 else "konten")
                actions[p] = match_mjai_to_legal(obs, res["mjai"])

                if res["num_legal"] >= 2 and res["greedy_idx"] != 43:
                    valid = [c for c in res["top"] if c["prob"] >= 10.0]
                    if len(valid) >= 2:
                        ok_any = any(
                            self._matches_window(valid, k)
                            for k in range(2, min(4, len(valid)) + 1)
                        )
                        if ok_any:
                            turn = int(states[p].at_turn) + 1
                            kyoku_slice = log[kyoku_start:]
                            any_opp_r = any(
                                ev.get("type") == "reach" and ev.get("actor") != p
                                for ev in kyoku_slice
                            )
                            st_key = self._classify_stage(turn, any_opp_r)
                            board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                            sh = int(states[p].shanten)
                            waits = [TILE_NAMES_37[i] for i, w in enumerate(list(states[p].waits)) if w]
                            collected.append((
                                st_key,
                                {
                                    "stage": st_key,
                                    "turn": turn,
                                    "shanten": sh,
                                    "waits": waits,
                                    "at_furiten": bool(states[p].at_furiten),
                                    "board": board,
                                    "valid_cands": valid,
                                },
                            ))
                            if target_stage == st_key and self._matches_window(valid, target_n):
                                found_target = True

            obs_map = env.step(actions)
            step_id += 1
            if found_target:
                break

        return collected

    def _pop_matching(self, stage: str, num_choices: int) -> Optional[dict]:
        exact_idx = None
        ge_idx = None
        for i, item in enumerate(self.pool[stage]):
            vc = len(item["valid_cands"])
            if not self._matches_window(item["valid_cands"], num_choices):
                continue
            if vc == num_choices:
                exact_idx = i
                break
            if vc > num_choices and ge_idx is None:
                ge_idx = i
        pick_i = exact_idx if exact_idx is not None else ge_idx
        if pick_i is not None:
            return self.pool[stage].pop(pick_i)
        return None

    def get_puzzle(self, stage: str = "mid", num_choices: int = 3) -> dict:
        stage = stage if stage in ("early", "mid", "late") else "mid"
        num_choices = max(2, min(4, int(num_choices)))

        picked = None
        for attempt in range(30):
            with self.lock:
                picked = self._pop_matching(stage, num_choices)
            if picked is not None:
                break
            collected = self._rollout_one_round(
                target_stage=None if attempt >= 6 else stage,
                target_n=num_choices,
            )
            if collected:
                with self.lock:
                    for st_key, snap in collected:
                        if len(self.pool[st_key]) < self.POOL_CAP:
                            self.pool[st_key].append(snap)

        if picked is None:
            with self.lock:
                if self.pool[stage]:
                    def _score_fallback(item):
                        vc = item["valid_cands"]
                        k = min(num_choices, len(vc))
                        rels = self._calc_rel_probs(vc[:k])
                        diff = rels[0] - rels[1]
                        in_win = 1 if (10.0 < diff < 25.0) else 0
                        return (1 if len(vc) >= num_choices else 0, in_win, -abs(diff - 17.5))

                    best_i = max(range(len(self.pool[stage])), key=lambda i: _score_fallback(self.pool[stage][i]))
                    picked = self.pool[stage].pop(best_i)

        # Wake up background pre-warmer to replenish consumed cache
        self._prewarm_event.set()

        if picked is None:
            raise RuntimeError("未能生成足够有效选项的题目，请重试")

        cands = picked["valid_cands"][:num_choices]
        rel_probs = self._calc_rel_probs(cands)
        max_q = max(c["q"] for c in cands)

        ranked = []
        for idx_r, (c, rp) in enumerate(zip(cands, rel_probs)):
            m = c["mjai"]
            pai = m.get("pai") if m.get("type") == "dahai" else (
                m.get("pai") if m.get("type") in ("pon", "chi", "daiminkan", "kakan") else None
            )
            ranked.append({
                "rank": idx_r + 1,
                "action_idx": c["idx"],
                "label": c["label"],
                "mjai_type": m.get("type"),
                "pai": pai,
                "consumed": m.get("consumed", []),
                "q": c["q"],
                "rel_prob": rp,
                "raw_prob": c["prob"],
                "q_diff": round(c["q"] - max_q, 2),
                "is_best": idx_r == 0,
            })

        shuffled = list(ranked)
        random.shuffle(shuffled)
        letters = ["A", "B", "C", "D"]
        for i, opt in enumerate(shuffled):
            opt["letter"] = letters[i]

        stage_cn = {"early": "前期 (1~5巡)", "mid": "中期 (6~10巡)", "late": "后期 (11巡+/立直对攻)"}[picked["stage"]]
        context_desc = _describe_context(picked["board"], picked["shanten"], cands, picked["turn"])

        return {
            "stage": picked["stage"],
            "stage_cn": stage_cn,
            "turn": picked["turn"],
            "num_choices": len(shuffled),
            "context_desc": context_desc,
            "shanten": picked["shanten"],
            "waits": picked["waits"],
            "at_furiten": picked["at_furiten"],
            "board": picked["board"],
            "options": shuffled,
            "ranked": ranked,
            "model_tag": self.model.tag,
        }


_bank: Optional[PuzzleBank] = None


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    if _bank is None:
        _bank = PuzzleBank()
    return _bank


if __name__ == "__main__":
    bank = get_puzzle_bank()
    for st in ("early", "mid", "late"):
        for n in (2, 3, 4):
            t0 = time.time()
            p = bank.get_puzzle(st, n)
            dt = time.time() - t0
            rk = p["ranked"]
            diff = round(rk[0]["rel_prob"] - rk[1]["rel_prob"], 1)
            print(f"[{st:5s} {n}选1] ({dt:.2f}s) diff={diff}% | {p['context_desc']} -> {rk[0]['label']} ({rk[0]['rel_prob']}%)")
