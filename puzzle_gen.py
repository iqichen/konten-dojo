import math
import random
import threading
import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import riichienv

from board_utils import (
    compute_hand_shanten_waits,
    extract_hidden_hands,
    find_last_kyoku_start,
    find_legal_idx,
    reconstruct_kyoku_state,
    replay_env_to_steps,
    rotate_kyoku_state,
)
from intent_analyzer import analyze_puzzle_options, compute_discard_ukeire, count_visible_tiles
from mortal_engine import (
    DISP_TEMP,
    MortalModel,
    Q_BEST_MAX,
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
    def _normalize_num_choices(n: int) -> int:
        n_int = int(n)
        return 6 if n_int >= 6 else (4 if n_int >= 4 else 2)

    @staticmethod
    def _matches_q_window(qs, ps, num_choices: int) -> bool:
        """Single source of truth for Q-loss geometry puzzle selection across 2/4/6-choice modes."""
        if len(qs) < num_choices:
            return False
        q0, q1 = float(qs[0]), float(qs[1])
        dq01 = q0 - q1
        if num_choices == 2:
            return (float(ps[0]) + float(ps[1])) >= 75.0 and 0.20 <= dq01 <= 0.90
        if num_choices == 4:
            dq03 = q0 - float(qs[3])
            return float(sum(ps[:4])) >= 75.0 and 0.15 <= dq01 <= 0.85 and 0.65 <= dq03 <= 2.80
        if num_choices == 6:
            return float(ps[1]) >= 10.0 and (q1 - float(qs[4])) >= 0.70 and (q0 - float(qs[5])) <= 4.50
        return 0.15 <= dq01 <= 0.85

    @classmethod
    def _matches_any_window_np(cls, q_row: np.ndarray, prob_row: np.ndarray, mask_row: np.ndarray) -> bool:
        """Fast numeric pre-filter avoiding candidate dict construction on ~95% non-matching turns."""
        valid = np.flatnonzero(mask_row)
        if len(valid) < 2:
            return False
        qs = q_row[valid]
        order = np.argsort(-qs)[:6]
        top_qs = qs[order]
        top_ps = prob_row[valid[order]] * 100.0
        return any(cls._matches_q_window(top_qs, top_ps, k) for k in (2, 4, 6))

    @classmethod
    def _matches_window(cls, all_cands: List[dict], num_choices: int) -> bool:
        if len(all_cands) < num_choices:
            return False
        sub = all_cands[:num_choices]
        return cls._matches_q_window([c["q"] for c in sub], [c["prob"] for c in sub], num_choices)

    @staticmethod
    def _sample_kyoku_init() -> dict:
        """Sample realistic Hanchan round conditions (Scheme A):
        40% East 1-4 (flat/small spread) | 45% South 1-3 (mid/large spread) | 15% South 4 All-Last.
        """
        r = random.random()
        honba = random.choices([0, 1, 2], weights=[68, 24, 8])[0]
        kyotaku = random.choices([0, 1, 2], weights=[76, 18, 6])[0]
        total = 100000 - kyotaku * 1000

        def _rebalance(raw: List[int], lo: int, hi: int) -> List[int]:
            scores = [max(lo, min(hi, int(round(x / 100.0)) * 100)) for x in raw]
            diff = total - sum(scores)
            step = 100 if diff > 0 else -100
            for _ in range(abs(diff) // 100):
                idx = random.randrange(4)
                if lo <= scores[idx] + step <= hi:
                    scores[idx] += step
                else:
                    for k in range(4):
                        if lo <= scores[k] + step <= hi:
                            scores[k] += step
                            break
            return scores

        if r < 0.40:
            round_wind = 0
            oya = random.choices([0, 1, 2, 3], weights=[35, 25, 20, 20])[0]
            if oya == 0 and random.random() < 0.55:
                return {"round_wind": 0, "oya": 0, "scores": [25000, 25000, 25000, 25000], "honba": 0, "kyotaku": 0}
            std_pts = 5000 if oya <= 1 else 7200
            scores = _rebalance([random.gauss(25000, std_pts) for _ in range(4)], 12000, 44000)
        elif r < 0.85:
            round_wind = 1
            oya = random.choice([0, 1, 2])
            scores = _rebalance([random.gauss(25000, 9500) for _ in range(4)], 6000, 52000)
        else:
            round_wind = 1
            oya = 3
            tpl = random.choice([
                [28500, 26500, 23500, 21500],
                [36000, 33500, 18500, 12000],
                [42000, 23500, 18500, 16000],
                [38000, 28000, 21000, 13000],
            ])
            random.shuffle(tpl)
            scores = _rebalance([a + random.gauss(0, 1400) for a in tpl], 4000, 60000)

        return {
            "round_wind": round_wind,
            "oya": oya,
            "scores": scores,
            "honba": honba,
            "kyotaku": kyotaku,
        }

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
            init_st = self._sample_kyoku_init()
            env = riichienv.RiichiEnv(game_mode=game_mode, seed=seed)
            obs_map = env.reset(**init_st)
            rounds.append({
                "seed": seed,
                "init_state": init_st,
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
                        kyoku_slice = list(log[find_last_kyoku_start(log):])
                        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                        sh, waits = compute_hand_shanten_waits(list(env.hands[p]), r["states"][p])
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
                                    "init_state": r["init_state"],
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
        min_q = min(c["q"] for c in cands)
        n_cands = len(cands)
        is_best_worst = n_cands == 6
        n_rollouts = self._rollouts_for_choices(n_cands)
        vis_counts = count_visible_tiles(board)

        ranked = []
        for idx_r, (c, rp) in enumerate(zip(cands, rel_probs)):
            m = c["mjai"]
            mtype = m.get("type")
            pai = m.get("pai") if mtype in ("dahai", "pon", "chi", "daiminkan", "kakan") else None
            uke = compute_discard_ukeire(board, pai, visible=vis_counts) if (mtype == "dahai" and pai) else {}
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
                "is_best": (max_q - c["q"]) <= Q_BEST_MAX,
                "is_worst": is_best_worst and (c["q"] - min_q) <= Q_BEST_MAX,
                **uke,
            })

        hand_pos: Dict[str, int] = {}
        for idx_h, p in enumerate(board["human_hand"]):
            if p not in hand_pos:
                hand_pos[p] = idx_h
        non_discard_order = {"reach": 0, "pon": 1, "chi": 2, "daiminkan": 3, "ankan": 4, "kakan": 5, "none": 9}

        def _opt_order_key(opt: dict):
            if opt["mjai_type"] == "dahai" and opt.get("pai") in hand_pos:
                return (0, hand_pos[opt["pai"]], "")
            return (1, non_discard_order.get(opt["mjai_type"], 8), opt.get("label", ""))

        ordered = sorted(ranked, key=_opt_order_key)
        letters = ["A", "B", "C", "D", "E", "F"]
        for i, opt in enumerate(ordered):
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
            "options": ordered,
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
                        enough = 1 if len(vc) >= num_choices else 0
                        if num_choices == 6 and len(vc) >= 6:
                            return (enough, 1 if (vc[1]["q"] - vc[4]["q"]) >= 0.5 else 0, -abs((vc[0]["q"] - vc[5]["q"]) - 2.2))
                        dq01 = vc[0]["q"] - vc[1]["q"]
                        has_trap = 1 if (num_choices == 4 and len(vc) >= 4 and (vc[0]["q"] - vc[3]["q"]) >= 0.60) else 0
                        return (enough, has_trap, -abs(dq01 - 0.35))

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

    def _enqueue_analysis(self, pz_obj: dict, job_meta: dict, prefetch_key: Optional[Tuple[str, int]] = None) -> dict:
        self._store_analysis(pz_obj["puzzle_id"], "computing", None)
        with self._worker_cv:
            if prefetch_key is None:
                self._active_gen += 1
            else:
                self._prefetch_target = prefetch_key
            job_meta["gen"] = self._active_gen
            self._pending_jobs = [job_meta]
            self._worker_cv.notify()
        return pz_obj

    def build_puzzle_from_replay(
        self,
        seed: int,
        game_mode: str,
        pov_seat: int,
        steps: List[Dict[str, int]],
        difficulties: Optional[List[str]] = None,
        max_choices: int = 4,
        init_state: Optional[dict] = None,
    ) -> dict:
        """Convert ANY live-game replay snapshot into an interactive 一念之间 puzzle with rollout analysis."""
        self.start_worker()
        pov = int(pov_seat) % 4
        env, obs_map, states, kyoku_start = replay_env_to_steps(
            seed, game_mode, steps, encode_seat=pov, init_state=init_state
        )
        if env.done() or pov not in obs_map:
            raise ValueError("该局面当前不是可操作回合，无法转为一念之间题目")

        res = self.model.evaluate_state(states[pov], pov, "konten")
        all_cands = res.get("candidates") or res["top"]
        if len(all_cands) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        target_k = self._normalize_num_choices(max_choices)
        cands = all_cands[: max(2, min(len(all_cands), target_k))]

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = max(1, int(states[pov].at_turn))
        any_opp_r = any(ev.get("type") == "reach" and ev.get("actor") != pov for ev in kyoku_slice)
        stage = self._classify_stage(turn, any_opp_r)
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        sh_pov, waits = compute_hand_shanten_waits(list(env.hands[pov]), states[pov])

        replay_info = {
            "seed": int(seed),
            "game_mode": game_mode,
            "difficulties": difficulties or ["saint", "saint", "saint"],
            "pov_seat": pov,
            "init_state": init_state,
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
        return self._enqueue_analysis(pz_obj, job_meta)

    def get_puzzle(self, stage: str = "mid", num_choices: int = 4) -> dict:
        stage = stage if stage in ("early", "mid", "late") else "mid"
        num_choices = self._normalize_num_choices(num_choices)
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
        return self._enqueue_analysis(pz_obj, job_meta, prefetch_key=key)


_bank: Optional[PuzzleBank] = None


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    if _bank is None:
        _bank = PuzzleBank()
    return _bank
