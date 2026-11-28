import math
import random
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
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
    DISP_TEMP,
    MortalModel,
    TILE_NAMES_37,
    V4PlayerState,
    match_idx_to_legal,
)


class PuzzleBank:
    """Generates high-signal 4xMortal puzzles on demand (with full replay seeds for cross-mode
    import into live play) and prepares ONLY the next 1 puzzle + its 50-rollout Mortal intent
    analysis in the background while the user solves the current puzzle.
    """

    POOL_CAP = 40
    ANALYSIS_CACHE_LIMIT = 20
    ROLLOUTS_BY_CHOICES = {2: 50, 4: 40, 6: 30}

    @classmethod
    def _rollouts_for_choices(cls, n: int) -> int:
        return cls.ROLLOUTS_BY_CHOICES.get(n, 40)

    def __init__(self):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.pool: Dict[str, List[dict]] = {"early": [], "mid": [], "late": []}

        # Background worker state: analyzes current puzzle first (with instant cancellation on next-puzzle),
        # then pre-warms a small queue of ready puzzles for the active (stage, num_choices)
        self._prefetch_depth = self.model.hw_profile["prefetch_depth"]
        self._batch_rounds = self.model.hw_profile["batch_rounds"]
        self._worker_cv = threading.Condition()
        self._worker_started = False
        self._active_gen = 0
        self._pending_jobs: List[dict] = []
        self._prefetch_target: Optional[Tuple[str, int]] = ("mid", 4)
        self._next_ready: Dict[Tuple[str, int], List[dict]] = {}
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

    def _run_analysis(
        self,
        job_meta: dict,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Optional[Dict[str, Any]]:
        n_rollouts = int(job_meta.get("n_rollouts") or self._rollouts_for_choices(len(job_meta["ranked"])))
        res = analyze_puzzle_options(
            job_meta["env_snap"],
            job_meta["kyoku_events"],
            job_meta["pov_seat"],
            job_meta["board"],
            job_meta["ranked"],
            n_rollouts=n_rollouts,
            cancel_check=cancel_check,
        )
        if res is None:
            return None
        return {str(k): v for k, v in res.items()}

    def _worker_loop(self):
        while True:
            job = None
            prefetch_key = None

            with self._worker_cv:
                while not self._pending_jobs and (
                    self._prefetch_target is None
                    or len(self._next_ready.get(self._prefetch_target, [])) >= self._prefetch_depth
                ):
                    self._worker_cv.wait(timeout=3.0)

                if self._pending_jobs:
                    job = self._pending_jobs.pop(0)
                elif (
                    self._prefetch_target is not None
                    and len(self._next_ready.get(self._prefetch_target, [])) < self._prefetch_depth
                ):
                    prefetch_key = self._prefetch_target

            if job is not None:
                pid = job["puzzle_id"]
                job_gen = job.get("gen")
                cancel_fn = (lambda g=job_gen: self._active_gen != g) if job_gen is not None else None
                t0 = time.time()
                try:
                    str_res = self._run_analysis(job, cancel_check=cancel_fn)
                    if str_res is None:
                        print(f"[Mortal 推演] 已切题，即时中止旧题 {pid} ({time.time() - t0:.2f}s)", flush=True)
                    else:
                        self._store_analysis(pid, "ready", str_res)
                        n_r = job.get("n_rollouts", 40)
                        print(f"[Mortal 推演] 当前题 {pid} 完成 ({time.time() - t0:.2f}s, {n_r}盘/项)", flush=True)
                except Exception as exc:
                    print(f"[Mortal 推演] 当前题 {pid} 失败: {exc}", flush=True)
                    self._store_analysis(pid, "error", {"error": str(exc)})
                continue

            if prefetch_key is not None:
                st, n_ch = prefetch_key
                cancel_fn = lambda k=prefetch_key: bool(self._pending_jobs) or self._prefetch_target != k
                t0 = time.time()
                try:
                    built = self._build_one_puzzle(st, n_ch, cancel_check=cancel_fn)
                    if built is None:
                        continue
                    pz_obj, job_meta = built
                    str_res = self._run_analysis(job_meta, cancel_check=cancel_fn)
                    if str_res is None:
                        continue
                    pz_obj["analysis"] = str_res
                    pz_obj["analysis_status"] = "ready"
                    self._store_analysis(pz_obj["puzzle_id"], "ready", str_res)
                    with self._worker_cv:
                        if self._prefetch_target == prefetch_key:
                            q = self._next_ready.setdefault(prefetch_key, [])
                            if len(q) < self._prefetch_depth:
                                q.append(pz_obj)
                            # Keep at most 3 recently used (stage, n_choices) buckets in memory
                            while len(self._next_ready) > 3:
                                oldest_k = next(k for k in self._next_ready if k != prefetch_key)
                                self._next_ready.pop(oldest_k, None)
                            cnt = len(q)
                            mode_str = "6选2" if n_ch == 6 else f"{n_ch}选1"
                            print(
                                f"[Mortal 预热] 下一题 ({st}/{mode_str}) 已就绪 [{cnt}/{self._prefetch_depth}] ({time.time() - t0:.2f}s)",
                                flush=True,
                            )
                except Exception as exc:
                    print(f"[Mortal 预热] 失败: {exc}", flush=True)
                    time.sleep(0.5)

    TARGET_TURN_POOL = {
        "early": [2, 3, 3, 4, 4, 5],
        "mid": [6, 7, 7, 8, 8, 9, 10],
        "late": [10, 11, 11, 12, 12, 13, 13, 14],
    }

    @classmethod
    def _sample_target_turn(cls, stage: str) -> int:
        return random.choice(cls.TARGET_TURN_POOL.get(stage, [7, 8, 9]))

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
        exps = [math.exp((q - max_q) / DISP_TEMP) for q in qs]
        s_exp = sum(exps) or 1.0
        return [round(100.0 * e / s_exp, 1) for e in exps]

    @staticmethod
    def _matches_any_window_np(q_row: np.ndarray, prob_row: np.ndarray, mask_row: np.ndarray) -> bool:
        """Fast numeric pre-filter avoiding candidate dict construction on ~95% non-matching turns."""
        valid = np.flatnonzero(mask_row)
        nv = len(valid)
        if nv < 2:
            return False
        qs = q_row[valid]
        ps = prob_row[valid] * 100.0
        order = np.argsort(-qs)
        q0, q1 = float(qs[order[0]]), float(qs[order[1]])
        p0, p1 = float(ps[order[0]]), float(ps[order[1]])
        # Quick check 2-choice window
        if p0 + p1 >= 77.0:
            e1 = math.exp((q1 - q0) / DISP_TEMP)
            d2 = 100.0 * (1.0 - e1) / (1.0 + e1)
            if 9.5 < d2 < 25.5:
                return True
        # Quick check 4-choice window
        if nv >= 4:
            q3 = float(qs[order[3]])
            if float(ps[order[:4]].sum()) >= 74.0 and (q0 - q3) <= 3.25:
                ex = [math.exp((float(qs[order[k]]) - q0) / DISP_TEMP) for k in range(4)]
                d4 = 100.0 * (ex[0] - ex[1]) / sum(ex)
                if 7.5 < d4 < 25.5:
                    return True
        # Quick check 6-choice window
        if nv >= 6:
            q4, q5 = float(qs[order[4]]), float(qs[order[5]])
            if p1 >= 9.5 and (q1 - q4) >= 0.68 and (q0 - q5) <= 4.85:
                return True
        return False

    @classmethod
    def _matches_window(cls, all_cands: List[dict], num_choices: int) -> bool:
        if len(all_cands) < num_choices:
            return False
        sub = all_cands[:num_choices]

        if num_choices == 2:
            # Pure 2-way dilemma: Top2 covers >=78%, rel diff in (10%, 25%)
            if (sub[0]["prob"] + sub[1]["prob"]) < 78.0:
                return False
            rels = cls._calc_rel_probs(sub)
            return 10.0 < round(rels[0] - rels[1], 1) < 25.0

        if num_choices == 4:
            # Clean 4-way fight calibrated for Mortal-S42 Q scale: Top4 covers >=75%, Q1-Q4<=3.2, rel diff in (8%, 25%)
            if sum(c["prob"] for c in sub) < 75.0 or (sub[0]["q"] - sub[3]["q"]) > 3.2:
                return False
            rels = cls._calc_rel_probs(sub)
            return 8.0 < round(rels[0] - rels[1], 1) < 25.0

        if num_choices == 6:
            # 6选2 (#1/#2 best vs #5/#6 trap): #2>=10%, Q2-Q5>=0.7, Q1-Q6<=4.8
            return (
                sub[1]["prob"] >= 10.0
                and (sub[1]["q"] - sub[4]["q"]) >= 0.7
                and (sub[0]["q"] - sub[5]["q"]) <= 4.8
            )

        if sub[0]["prob"] < 10.0 or sub[1]["prob"] < 10.0:
            return False
        rels = cls._calc_rel_probs(sub)
        return 10.0 < round(rels[0] - rels[1], 1) < 25.0

    def _rollout_batch_rounds(
        self,
        target_stage: Optional[str] = None,
        target_n: int = 2,
        n_rounds: Optional[int] = None,
        min_turn: int = 1,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> List[tuple]:
        """Play n_rounds (24 on GPU, 8 on CPU) in parallel with batched Mortal-S42 inference
        and full replay step tracking for cross-mode import.
        """
        if n_rounds is None:
            n_rounds = self._batch_rounds
        game_mode = "4p-red-half"
        rounds = []
        for _ in range(n_rounds):
            seed = random.randint(1, 2147483647)
            env = riichienv.RiichiEnv(game_mode=game_mode, seed=seed)
            obs_map = env.reset()
            rounds.append({
                "seed": seed,
                "env": env,
                "obs_map": obs_map,
                "states": [V4PlayerState(i, quick_eval=True) for i in range(4)],
                "step_id": 0,
                "synced_step": [-1, -1, -1, -1],
                "init_round_key": (int(env.round_wind), int(env.kyoku_idx), int(env.honba)),
                "replay_steps": [],
                "done": False,
            })

        collected: List[tuple] = []
        max_steps = 110 if target_stage != "early" else 42
        found_target = False

        for _ in range(max_steps):
            if cancel_check is not None and cancel_check():
                break
            active = [r for r in rounds if not r["done"]]
            if not active or found_target:
                break

            batch_items = []
            batch_refs = []  # (idx_in_active, p, obs)
            step_actions = [{} for _ in active]

            for ri, r in enumerate(active):
                env = r["env"]
                if (
                    env.done()
                    or bool(env.needs_initialize_next_round)
                    or (int(env.round_wind), int(env.kyoku_idx), int(env.honba)) != r["init_round_key"]
                ):
                    r["done"] = True
                    continue

                for p, obs in r["obs_map"].items():
                    evs = list(obs.new_events()) if r["synced_step"][p] != r["step_id"] else []
                    r["synced_step"][p] = r["step_id"]
                    legal = obs.legal_actions()
                    if not legal:
                        if evs:
                            r["states"][p].update_events(evs, encode_last=False)
                        continue
                    if len(legal) == 1:
                        if evs:
                            r["states"][p].update_events(evs, encode_last=False)
                        step_actions[ri][p] = legal[0]
                        continue
                    if evs:
                        r["states"][p].queue_events(evs)
                    diff = "saint" if p % 2 == 1 else "konten"
                    batch_items.append((r["states"][p], p, diff))
                    batch_refs.append((ri, p, obs, legal))

            if batch_items:
                batch_res = self.model.evaluate_batch(batch_items, cand_filter=self._matches_any_window_np)
                for (ri, p, obs, legal), res in zip(batch_refs, batch_res):
                    r = active[ri]
                    step_actions[ri][p] = match_idx_to_legal(
                        legal, res["chosen_idx"], res["kan_tile_idx"], obs=obs, state=r["states"][p], actor=p
                    )
                    all_cands = res["candidates"]
                    if len(all_cands) >= 2 and any(self._matches_window(all_cands, k) for k in (2, 4, 6)):
                        turn = max(1, int(r["states"][p].at_turn))
                        if turn > 15:
                            continue
                        env = r["env"]
                        any_opp_r = any(bool(env.riichi_declared[s]) for s in range(4) if s != p)
                        st_key = self._classify_stage(turn, any_opp_r)
                        # Skip expensive snapshot cloning for non-target stages whose pool is already full
                        if st_key != target_stage and len(self.pool[st_key]) >= self.POOL_CAP:
                            continue
                        log = env.mjai_log
                        k_start = 0
                        for idx_l in range(len(log) - 1, -1, -1):
                            if log[idx_l].get("type") == "start_kyoku":
                                k_start = idx_l
                                break
                        kyoku_slice = list(log[k_start:])
                        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                        hand_p = list(env.hands[p])
                        sh = int(riichienv.calculate_shanten(hand_p))
                        waits = (
                            [TILE_NAMES_37[i] for i, w in enumerate(list(r["states"][p].waits)) if w]
                            if (sh == 0 and len(hand_p) % 3 == 1)
                            else []
                        )
                        collected.append((
                            st_key,
                            {
                                "stage": st_key,
                                "turn": turn,
                                "shanten": sh,
                                "waits": waits,
                                "at_furiten": bool(r["states"][p].at_furiten),
                                "board": board,
                                "valid_cands": all_cands[:6],
                                "env_snap": r["env"].clone(),
                                "kyoku_events": kyoku_slice,
                                "pov_seat": p,
                                "replay": {
                                    "seed": r["seed"],
                                    "game_mode": game_mode,
                                    "difficulties": ["saint", "saint", "saint"],
                                    "pov_seat": p,
                                    "steps": list(r["replay_steps"]),
                                },
                            },
                        ))
                        if (
                            target_stage == st_key
                            and turn >= min_turn
                            and self._matches_window(all_cands, target_n)
                        ):
                            found_target = True

            for ri, r in enumerate(active):
                if r["done"]:
                    continue
                acts = step_actions[ri]
                if not acts:
                    r["done"] = True
                    continue
                step_rec = {str(p): find_legal_idx(r["obs_map"][p], act) for p, act in acts.items() if p in r["obs_map"]}
                r["replay_steps"].append(step_rec)
                r["obs_map"] = r["env"].step(acts)
                r["step_id"] += 1
                if r["env"].done():
                    r["done"] = True

        return collected

    def _pop_matching(
        self,
        stage: str,
        num_choices: int,
        target_turn: Optional[int] = None,
        max_turn_diff: Optional[int] = None,
    ) -> Optional[dict]:
        cands = []
        for i, item in enumerate(self.pool[stage]):
            if not self._matches_window(item["valid_cands"], num_choices):
                continue
            dist = abs(item["turn"] - target_turn) if target_turn is not None else 0
            if max_turn_diff is not None and dist > max_turn_diff:
                continue
            cands.append((dist, random.random(), i))
        if not cands:
            return None
        cands.sort()
        return self.pool[stage].pop(cands[0][2])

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
        n_cands = len(cands)
        is_best_worst = n_cands == 6
        n_rollouts = self._rollouts_for_choices(n_cands)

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
                "is_best": (idx_r < 2) if is_best_worst else (idx_r == 0),
                "is_worst": is_best_worst and (idx_r >= n_cands - 2),
                **uke,
            })

        shuffled = list(ranked)
        random.shuffle(shuffled)
        letters = ["A", "B", "C", "D", "E", "F"]
        for i, opt in enumerate(shuffled):
            opt["letter"] = letters[i]

        stage_cn = {"early": "初盘 (1~5巡)", "mid": "中盘 (6~10巡)", "late": "残局 (11巡+/押引)"}[stage]
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "_imported": imported,
            "mode": "best_worst" if is_best_worst else "single",
            "n_rollouts": n_rollouts,
            "stage": stage,
            "stage_cn": stage_cn,
            "turn": turn,
            "num_choices": n_cands,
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
            "n_rollouts": n_rollouts,
        }
        return pz_obj, job_meta

    def _build_one_puzzle(
        self,
        stage: str,
        num_choices: int,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Optional[Tuple[dict, dict]]:
        picked = None
        target_turn = self._sample_target_turn(stage)
        max_batches = 8 if num_choices == 6 else 5
        for attempt in range(max_batches):
            if cancel_check is not None and cancel_check():
                return None
            with self.lock:
                # Prefer a pooled puzzle near target_turn; relax distance on later attempts
                max_diff = 1 if attempt == 0 else (2 if attempt == 1 else None)
                picked = self._pop_matching(stage, num_choices, target_turn=target_turn, max_turn_diff=max_diff)
            if picked is not None:
                break
            collected = self._rollout_batch_rounds(
                target_stage=stage,
                target_n=num_choices,
                n_rounds=self._batch_rounds,
                min_turn=target_turn if attempt < 2 else 1,
                cancel_check=cancel_check,
            )
            if collected:
                with self.lock:
                    for st_key, snap in collected:
                        if len(self.pool[st_key]) >= self.POOL_CAP:
                            self.pool[st_key].pop(0)
                        self.pool[st_key].append(snap)
            if cancel_check is not None and cancel_check():
                return None

        if picked is None:
            with self.lock:
                if self.pool[stage]:
                    def _score_fallback(item):
                        vc = item["valid_cands"]
                        k = min(num_choices, len(vc))
                        if num_choices == 6 and len(vc) >= 6:
                            q16 = vc[0]["q"] - vc[5]["q"]
                            q15 = vc[0]["q"] - vc[4]["q"]
                            return (1, 1 if q15 >= 0.5 else 0, -abs(q16 - 2.0))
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
        pov = int(pov_seat) % 4
        env, obs_map, states, kyoku_start = replay_env_to_steps(seed, game_mode, steps, encode_seat=pov)
        if env.done() or pov not in obs_map:
            raise ValueError("该局面当前不是可操作回合，无法转为一念之间题目")

        res = self.model.evaluate_state(states[pov], pov, "konten")
        all_cands = res.get("candidates") or res["top"]
        if len(all_cands) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        target_k = 6 if max_choices >= 6 else (4 if max_choices >= 4 else 2)
        if target_k == 6 and len(all_cands) >= 6:
            cands = all_cands[:6]
        else:
            cands = all_cands[: max(2, min(len(all_cands), target_k))]

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = max(1, int(states[pov].at_turn))
        any_opp_r = any(ev.get("type") == "reach" and ev.get("actor") != pov for ev in kyoku_slice)
        stage = self._classify_stage(turn, any_opp_r)
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        hand_pov = list(env.hands[pov])
        sh_pov = int(riichienv.calculate_shanten(hand_pov))
        waits = (
            [TILE_NAMES_37[i] for i, w in enumerate(list(states[pov].waits)) if w]
            if (sh_pov == 0 and len(hand_pov) % 3 == 1)
            else []
        )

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
            shanten=sh_pov,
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
            self._active_gen += 1
            job_meta["gen"] = self._active_gen
            self._pending_jobs = [job_meta]
            self._worker_cv.notify()
        return pz_obj

    def get_puzzle(self, stage: str = "mid", num_choices: int = 4) -> dict:
        stage = stage if stage in ("early", "mid", "late") else "mid"
        n_int = int(num_choices)
        num_choices = 6 if n_int >= 6 else (4 if n_int >= 4 else 2)
        key = (stage, num_choices)
        self.start_worker()

        with self._worker_cv:
            self._active_gen += 1
            ready_q = self._next_ready.get(key)
            if ready_q:
                ready = ready_q.pop(0)
                self._prefetch_target = key
                self._worker_cv.notify()
                return ready
            self._prefetch_target = key

        built = self._build_one_puzzle(stage, num_choices)
        if built is None:
            raise RuntimeError("未能生成足够有效选项的题目，请重试")
        pz_obj, job_meta = built
        self._store_analysis(pz_obj["puzzle_id"], "computing", None)
        with self._worker_cv:
            job_meta["gen"] = self._active_gen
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
