import random
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

import mjai.mlibriichi as libriichi
import riichienv

from board_utils import (
    extract_hidden_hands,
    find_legal_idx,
    reconstruct_kyoku_state,
    replay_env_to_steps,
    rotate_kyoku_state,
)
from intent_analyzer import analyze_puzzle_options, compute_discard_ukeire
from mortal_engine import (
    MortalModel,
    TILE_NAMES_37,
    match_mjai_to_legal,
)


class PuzzleBank:
    """Generates high-signal 4xMortal puzzles on demand (with full replay seeds for cross-mode
    import into live play) and prepares ONLY the next 1 puzzle + its 50-rollout Mortal intent
    analysis in the background while the user solves the current puzzle.
    """

    POOL_CAP = 24
    ANALYSIS_CACHE_LIMIT = 20
    N_ROLLOUTS = 50

    def __init__(self):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.pool: Dict[str, List[dict]] = {"early": [], "mid": [], "late": []}

        # Background worker state: analyzes current puzzle first, then prepares ONLY 1 next puzzle
        self._worker_cv = threading.Condition()
        self._worker_started = False
        self._pending_jobs: List[dict] = []
        self._prefetch_target: Optional[Tuple[str, int]] = None
        self._next_ready: Dict[Tuple[str, int], dict] = {}
        self._analyses: Dict[str, Dict[str, Any]] = {}
        self._analysis_order: List[str] = []

    def start_worker(self):
        if self._worker_started:
            return
        self._worker_started = True
        t = threading.Thread(target=self._worker_loop, name="puzzle-intent-worker", daemon=True)
        t.start()

    def _store_analysis(self, puzzle_id: str, status: str, data: Optional[dict] = None):
        with self.lock:
            self._analyses[puzzle_id] = {"status": status, "data": data}
            if puzzle_id not in self._analysis_order:
                self._analysis_order.append(puzzle_id)
            while len(self._analysis_order) > self.ANALYSIS_CACHE_LIMIT:
                old_id = self._analysis_order.pop(0)
                self._analyses.pop(old_id, None)

    def get_analysis(self, puzzle_id: str) -> Dict[str, Any]:
        with self.lock:
            rec = self._analyses.get(puzzle_id)
            if rec is None:
                return {"status": "not_found", "data": None}
            return {"status": rec["status"], "data": rec["data"]}

    def _run_analysis(self, job_meta: dict) -> Dict[str, Any]:
        res = analyze_puzzle_options(
            job_meta["env_snap"],
            job_meta["kyoku_events"],
            job_meta["pov_seat"],
            job_meta["board"],
            job_meta["ranked"],
            n_rollouts=self.N_ROLLOUTS,
        )
        return {str(k): v for k, v in res.items()}

    def _worker_loop(self):
        while True:
            job = None
            prefetch_key = None

            with self._worker_cv:
                while not self._pending_jobs and (
                    self._prefetch_target is None or self._prefetch_target in self._next_ready
                ):
                    self._worker_cv.wait(timeout=3.0)

                if self._pending_jobs:
                    job = self._pending_jobs.pop(0)
                elif self._prefetch_target is not None and self._prefetch_target not in self._next_ready:
                    prefetch_key = self._prefetch_target

            if job is not None:
                pid = job["puzzle_id"]
                t0 = time.time()
                try:
                    str_res = self._run_analysis(job)
                    self._store_analysis(pid, "ready", str_res)
                    print(f"[Mortal 推演] 当前题 {pid} 完成 ({time.time() - t0:.1f}s, {self.N_ROLLOUTS}盘/项)", flush=True)
                except Exception as exc:
                    print(f"[Mortal 推演] 当前题 {pid} 失败: {exc}", flush=True)
                    self._store_analysis(pid, "error", {"error": str(exc)})
                continue

            if prefetch_key is not None:
                st, n_ch = prefetch_key
                t0 = time.time()
                try:
                    pz_obj, job_meta = self._build_one_puzzle(st, n_ch)
                    str_res = self._run_analysis(job_meta)
                    pz_obj["analysis"] = str_res
                    pz_obj["analysis_status"] = "ready"
                    self._store_analysis(pz_obj["puzzle_id"], "ready", str_res)
                    with self._worker_cv:
                        self._next_ready.clear()
                        if self._prefetch_target == prefetch_key:
                            self._next_ready[prefetch_key] = pz_obj
                    print(f"[Mortal 预热] 下一题 ({st}/{n_ch}选1) 已就绪 ({time.time() - t0:.1f}s)", flush=True)
                except Exception as exc:
                    print(f"[Mortal 预热] 失败: {exc}", flush=True)
                    time.sleep(0.5)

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
        """Play 1 fast round of 4xMortal with explicit seed & step log for full cross-mode replay."""
        seed = random.randint(1, 2147483647)
        game_mode = "4p-red-half"
        env = riichienv.RiichiEnv(game_mode=game_mode, seed=seed)
        obs_map = env.reset()
        states = [libriichi.state.PlayerState(i) for i in range(4)]
        step_id = 0
        synced_step = [-1, -1, -1, -1]
        kyoku_start = 0
        replay_steps: List[Dict[str, int]] = []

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
                            kyoku_slice = list(log[kyoku_start:])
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
                                    "env_snap": env.clone(),
                                    "kyoku_events": kyoku_slice,
                                    "pov_seat": p,
                                    "replay": {
                                        "seed": seed,
                                        "game_mode": game_mode,
                                        "difficulties": ["saint", "saint", "saint"],
                                        "pov_seat": p,
                                        "steps": list(replay_steps),
                                    },
                                },
                            ))
                            if target_stage == st_key and self._matches_window(valid, target_n):
                                found_target = True

            step_rec = {str(p): find_legal_idx(obs_map[p], act) for p, act in actions.items() if p in obs_map}
            replay_steps.append(step_rec)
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

    def _finalize_puzzle_obj(
        self,
        *,
        stage: str,
        turn: int,
        shanten: int,
        waits: List[str],
        at_furiten: bool,
        board: dict,
        cands: List[dict],
        env_snap: riichienv.RiichiEnv,
        kyoku_events: List[dict],
        pov_seat: int,
        replay_info: dict,
        imported: bool = False,
    ) -> Tuple[dict, dict]:
        rel_probs = self._calc_rel_probs(cands)
        max_q = max(c["q"] for c in cands)

        ranked = []
        for idx_r, (c, rp) in enumerate(zip(cands, rel_probs)):
            m = c["mjai"]
            mtype = m.get("type")
            pai = m.get("pai") if mtype == "dahai" else (
                m.get("pai") if mtype in ("pon", "chi", "daiminkan", "kakan") else None
            )
            uke = compute_discard_ukeire(board, pai) if (mtype == "dahai" and pai) else {}
            ranked.append({
                "rank": idx_r + 1,
                "action_idx": c["idx"],
                "label": c["label"],
                "mjai_type": mtype,
                "pai": pai,
                "consumed": m.get("consumed", []),
                "q": c["q"],
                "rel_prob": rp,
                "raw_prob": c["prob"],
                "q_diff": round(c["q"] - max_q, 2),
                "is_best": idx_r == 0,
                **uke,
            })

        shuffled = list(ranked)
        random.shuffle(shuffled)
        letters = ["A", "B", "C", "D"]
        for i, opt in enumerate(shuffled):
            opt["letter"] = letters[i]

        stage_cn = {"early": "序盘 (1~5巡)", "mid": "中盘 (6~10巡)", "late": "终盘 (11巡+/押引)"}[stage]
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "_imported": imported,
            "stage": stage,
            "stage_cn": stage_cn,
            "turn": turn,
            "num_choices": len(shuffled),
            "shanten": shanten,
            "waits": waits,
            "at_furiten": at_furiten,
            "board": board,
            "hidden_hands": extract_hidden_hands(env_snap, pov_seat),
            "replay": replay_info,
            "options": shuffled,
            "ranked": ranked,
            "model_tag": self.model.tag,
            "analysis_status": "computing",
            "analysis": None,
        }
        job_meta = {
            "puzzle_id": puzzle_id,
            "env_snap": env_snap,
            "kyoku_events": kyoku_events,
            "pov_seat": pov_seat,
            "board": board,
            "ranked": ranked,
        }
        return pz_obj, job_meta

    def _build_one_puzzle(self, stage: str, num_choices: int) -> Tuple[dict, dict]:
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

        if picked is None:
            raise RuntimeError("未能生成足够有效选项的题目，请重试")

        return self._finalize_puzzle_obj(
            stage=picked["stage"],
            turn=picked["turn"],
            shanten=picked["shanten"],
            waits=picked["waits"],
            at_furiten=picked["at_furiten"],
            board=picked["board"],
            cands=picked["valid_cands"][:num_choices],
            env_snap=picked["env_snap"],
            kyoku_events=picked["kyoku_events"],
            pov_seat=picked["pov_seat"],
            replay_info=picked["replay"],
        )

    def build_puzzle_from_replay(
        self,
        seed: int,
        game_mode: str,
        pov_seat: int,
        steps: List[Dict[str, int]],
        difficulties: Optional[List[str]] = None,
        max_choices: int = 3,
    ) -> dict:
        """Convert ANY live-game replay snapshot into an interactive 一念之间 puzzle with 50-rollout analysis!"""
        self.start_worker()
        env, obs_map, states, kyoku_start = replay_env_to_steps(seed, game_mode, steps)
        pov = int(pov_seat) % 4
        if env.done() or pov not in obs_map:
            raise ValueError("该局面当前不是可操作回合，无法转为一念之间题目")

        res = self.model.evaluate_state(states[pov], pov, "konten")
        top = res["top"]
        if len(top) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        # Prefer contenders >= 5% (up to 4 choices), always keeping at least Top-2..3
        strong = [c for c in top if c["prob"] >= 5.0]
        if len(strong) >= 2:
            cands = strong[: max(2, min(4, max_choices))]
        else:
            cands = top[: max(2, min(len(top), max_choices))]

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = int(states[pov].at_turn) + 1
        any_opp_r = any(ev.get("type") == "reach" and ev.get("actor") != pov for ev in kyoku_slice)
        stage = self._classify_stage(turn, any_opp_r)
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        waits = [TILE_NAMES_37[i] for i, w in enumerate(list(states[pov].waits)) if w]

        replay_info = {
            "seed": int(seed),
            "game_mode": game_mode,
            "difficulties": difficulties or ["saint", "saint", "saint"],
            "pov_seat": pov,
            "steps": list(steps),
        }
        pz_obj, job_meta = self._finalize_puzzle_obj(
            stage=stage,
            turn=turn,
            shanten=int(states[pov].shanten),
            waits=waits,
            at_furiten=bool(states[pov].at_furiten),
            board=board,
            cands=cands,
            env_snap=env.clone(),
            kyoku_events=kyoku_slice,
            pov_seat=pov,
            replay_info=replay_info,
            imported=True,
        )
        self._store_analysis(pz_obj["puzzle_id"], "computing", None)
        with self._worker_cv:
            self._pending_jobs.insert(0, job_meta)
            self._worker_cv.notify()
        return pz_obj

    def get_puzzle(self, stage: str = "mid", num_choices: int = 3) -> dict:
        stage = stage if stage in ("early", "mid", "late") else "mid"
        num_choices = max(2, min(4, int(num_choices)))
        key = (stage, num_choices)
        self.start_worker()

        with self._worker_cv:
            ready = self._next_ready.pop(key, None)
            if ready is not None:
                self._prefetch_target = key
                self._worker_cv.notify()
                return ready

        pz_obj, job_meta = self._build_one_puzzle(stage, num_choices)
        self._store_analysis(pz_obj["puzzle_id"], "computing", None)
        with self._worker_cv:
            self._pending_jobs = [job_meta]
            self._prefetch_target = key
            self._worker_cv.notify()
        return pz_obj


_bank: Optional[PuzzleBank] = None


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    if _bank is None:
        _bank = PuzzleBank()
    return _bank
