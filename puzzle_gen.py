import json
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
    compute_ron_tiles,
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
    TILE_CN,
    V4PlayerState,
    match_idx_to_legal,
    mjai_to_deaka,
    riichienv_action_to_mortal_idx,
    tile136_to_mjai,
)


class PuzzleBank:
    """Generates high-signal 4xMortal puzzles on demand (with full replay seeds for cross-mode
    import into live play) and prepares ONLY the next 1 puzzle + its 50-rollout Mortal intent
    analysis in the background while the user solves the current puzzle.
    """

    POOL_CAP = 40
    ANALYSIS_CACHE_LIMIT = 20
    ROLLOUTS_BY_CHOICES_CPU = {0: 40, 2: 50, 4: 40}
    ROLLOUTS_BY_CHOICES_GPU = {0: 80, 2: 100, 4: 80}
    DEEP_ROLLOUTS_CPU = 200
    DEEP_ROLLOUTS_GPU = 500
    SCENARIO_KEYS = ("all", "efficiency", "call", "riichi", "defense", "all_last")
    SCENARIO_CN = {
        "all": "综合随机",
        "efficiency": "牌效何切",
        "defense": "无现避铳",
        "riichi": "立直抉择",
        "call": "鸣牌判断",
        "all_last": "南四决胜",
    }
    LEGACY_STAGE_MAP = {"early": "efficiency", "mid": "all", "late": "defense"}

    def _rollouts_for_choices(self, n: int) -> int:
        tbl = self.ROLLOUTS_BY_CHOICES_GPU if getattr(self.model, "is_cuda", False) else self.ROLLOUTS_BY_CHOICES_CPU
        return tbl.get(n, 80 if getattr(self.model, "is_cuda", False) else 40)

    def deep_rollouts_target(self) -> int:
        return self.DEEP_ROLLOUTS_GPU if getattr(self.model, "is_cuda", False) else self.DEEP_ROLLOUTS_CPU

    def __init__(self):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.pool: Dict[str, List[dict]] = {k: [] for k in self.SCENARIO_KEYS}

        # Background worker state: analyzes current puzzle first (with instant cancellation on next-puzzle),
        # then pre-warms a small queue of ready puzzles for the active (scenario, num_choices)
        self._prefetch_depth = self.model.hw_profile["prefetch_depth"]
        self._batch_rounds = self.model.hw_profile["batch_rounds"]
        self._worker_cv = threading.Condition()
        self._worker_started = False
        self._active_gen = 0
        self._pause_bg = 0
        self._pending_jobs: List[dict] = []
        self._prefetch_target: Optional[Tuple[str, int]] = ("all", 4)
        self._next_ready: Dict[Tuple[str, int], List[dict]] = {}
        self._analyses: Dict[str, Dict[str, Any]] = {}
        self._analysis_order: List[str] = []
        self._job_metas: Dict[str, dict] = {}
        self._job_meta_order: List[str] = []

    def start_worker(self):
        if self._worker_started:
            return
        self._worker_started = True
        t = threading.Thread(target=self._worker_loop, name="puzzle-intent-worker", daemon=True)
        t.start()

    def _store_analysis(
        self,
        puzzle_id: str,
        status: str,
        data: Optional[dict] = None,
        progress: Optional[Tuple[int, int]] = None,
    ):
        with self.lock:
            self._analyses[puzzle_id] = {
                "status": status,
                "data": data,
                "progress": list(progress) if progress else None,
            }
            if puzzle_id not in self._analysis_order:
                self._analysis_order.append(puzzle_id)
            while len(self._analysis_order) > self.ANALYSIS_CACHE_LIMIT:
                old_id = self._analysis_order.pop(0)
                self._analyses.pop(old_id, None)

    def _store_job_meta(self, puzzle_id: str, job_meta: dict):
        with self.lock:
            self._job_metas[puzzle_id] = job_meta
            if puzzle_id not in self._job_meta_order:
                self._job_meta_order.append(puzzle_id)
            while len(self._job_meta_order) > self.ANALYSIS_CACHE_LIMIT:
                old_id = self._job_meta_order.pop(0)
                self._job_metas.pop(old_id, None)

    def get_analysis(self, puzzle_id: str) -> Dict[str, Any]:
        with self.lock:
            rec = self._analyses.get(puzzle_id)
            if rec is None:
                return {"status": "not_found", "data": None, "progress": None}
            return {"status": rec["status"], "data": rec["data"], "progress": rec.get("progress")}

    def _run_analysis(
        self,
        job_meta: dict,
        cancel_check: Optional[Callable[[], bool]] = None,
        on_partial: Optional[Callable[[Dict[str, Any], int, int], None]] = None,
    ) -> Optional[Dict[str, Any]]:
        n_rollouts = int(job_meta.get("n_rollouts") or self._rollouts_for_choices(len(job_meta["ranked"])))
        partial_wrap = None
        if on_partial is not None:
            partial_wrap = lambda raw_res, d_n, t_n: on_partial({str(k): v for k, v in raw_res.items()}, d_n, t_n)
        res = analyze_puzzle_options(
            job_meta["env_snap"],
            job_meta["kyoku_events"],
            job_meta["pov_seat"],
            job_meta["board"],
            job_meta["ranked"],
            n_rollouts=n_rollouts,
            cancel_check=cancel_check,
            on_partial=partial_wrap,
            force_all_options=bool(job_meta.get("force_all_options", False)),
        )
        if res is None:
            return None
        return {str(k): v for k, v in res.items()}

    def pause_background(self):
        """Context manager to immediately yield background prefetch CPU/GPU to high-priority review requests."""
        bank = self
        class _PauseCtx:
            def __enter__(self):
                with bank._worker_cv:
                    bank._pause_bg += 1
                    bank._worker_cv.notify_all()
            def __exit__(self, exc_type, exc, tb):
                with bank._worker_cv:
                    bank._pause_bg = max(0, bank._pause_bg - 1)
                    bank._worker_cv.notify_all()
        return _PauseCtx()

    def _worker_loop(self):
        while True:
            job = None
            prefetch_key = None

            with self._worker_cv:
                while self._pause_bg > 0 or (
                    not self._pending_jobs
                    and (
                        self._prefetch_target is None
                        or len(self._next_ready.get(self._prefetch_target, [])) >= self._prefetch_depth
                    )
                ):
                    self._worker_cv.wait(timeout=3.0)

                if self._pending_jobs and self._pause_bg == 0:
                    job = self._pending_jobs.pop(0)
                elif (
                    self._pause_bg == 0
                    and self._prefetch_target is not None
                    and len(self._next_ready.get(self._prefetch_target, [])) < self._prefetch_depth
                ):
                    prefetch_key = self._prefetch_target

            if job is not None:
                pid = job["puzzle_id"]
                job_gen = job.get("gen")
                cancel_fn = (lambda g=job_gen: self._active_gen != g) if job_gen is not None else None
                t0 = time.time()
                try:
                    on_part = lambda p_res, d_n, t_n, _pid=pid: self._store_analysis(_pid, "partial", p_res, progress=(d_n, t_n))
                    str_res = self._run_analysis(job, cancel_check=cancel_fn, on_partial=on_part)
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
                cancel_fn = lambda k=prefetch_key: self._pause_bg > 0 or bool(self._pending_jobs) or self._prefetch_target != k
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
                            mode_str = "自由切" if n_ch == 0 else f"{n_ch}选1"
                            print(
                                f"[Mortal 预热] 下一题 ({self.SCENARIO_CN.get(st, st)}/{mode_str}) 已就绪 [{cnt}/{self._prefetch_depth}] ({time.time() - t0:.2f}s)",
                                flush=True,
                            )
                except Exception as exc:
                    print(f"[Mortal 预热] 失败: {exc}", flush=True)
                    time.sleep(0.5)

    @classmethod
    def _normalize_stage(cls, stage: str) -> str:
        s = cls.LEGACY_STAGE_MAP.get(stage, stage)
        return s if s in cls.SCENARIO_KEYS else "all"

    @staticmethod
    def _opp_genbutsu_set(kyoku_slice: Optional[List[dict]], target_seat: int) -> set:
        safe = set()
        if not kyoku_slice:
            return safe
        r_seen = False
        for e in kyoku_slice:
            et = e.get("type")
            if et == "reach" and e.get("actor") == target_seat:
                r_seen = True
            elif et == "dahai":
                if e.get("actor") == target_seat or r_seen:
                    safe.add(mjai_to_deaka(str(e.get("pai", ""))))
        return safe

    @classmethod
    def _classify_scenarios(
        cls,
        env,
        p: int,
        all_cands: List[dict],
        board: dict,
        kyoku_slice: Optional[List[dict]] = None,
    ) -> Tuple[str, List[str]]:
        """Classify a position into practical Riichi Mahjong training scenarios."""
        mtypes = {c["mjai"].get("type") for c in all_cands}
        is_call = bool(mtypes & {"chi", "pon", "daiminkan"}) and ("none" in mtypes)
        is_riichi = "reach" in mtypes
        any_opp_r = any(bool(env.riichi_declared[s]) for s in range(4) if s != p)
        any_opp_2m = any(len(board["melds"][i]) >= 2 for i in range(1, 4))
        any_opp_pressure = any_opp_r or any_opp_2m

        # 无现避铳 (Scheme B): opponent is in Riichi or >=2-meld tenpai, self is non-tenpai,
        # holds 0 common genbutsu against threat opponent(s), and holds >=1 real non-furiten Ron tile.
        is_defense = False
        if (
            any_opp_pressure
            and not is_call
            and not is_riichi
            and not bool(env.riichi_declared[p])
            and len(env.hands[p]) % 3 == 2
            and kyoku_slice
            and int(riichienv.calculate_shanten(list(env.hands[p]))) >= 1
        ):
            threat_opps = []
            for o in range(4):
                if o == p:
                    continue
                if bool(env.riichi_declared[o]):
                    threat_opps.append(o)
                elif len(env.melds[o]) >= 2 and len(env.hands[o]) % 3 == 1:
                    if int(riichienv.calculate_shanten(list(env.hands[o]))) == 0:
                        threat_opps.append(o)
            if threat_opps:
                my_hand_norm = {mjai_to_deaka(tile136_to_mjai(t)) for t in env.hands[p]}
                common_safe = set.intersection(*(cls._opp_genbutsu_set(kyoku_slice, o) for o in threat_opps))
                if not (my_hand_norm & common_safe) and compute_ron_tiles(env, p):
                    is_defense = True

        is_all_last = int(env.round_wind) == 1 and int(env.kyoku_idx) == 3
        is_eff = not is_call and not is_riichi and not any_opp_pressure

        tags: List[str] = ["all"]
        if is_call:
            tags.append("call")
        if is_riichi:
            tags.append("riichi")
        if is_defense:
            tags.append("defense")
        if is_all_last:
            tags.append("all_last")
        if is_eff:
            tags.append("efficiency")

        if is_call:
            primary = "call"
        elif is_riichi:
            primary = "riichi"
        elif is_defense:
            primary = "defense"
        elif is_all_last:
            primary = "all_last"
        else:
            primary = "efficiency"
        return primary, tags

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
        if n_int == 0 or n_int >= 6:
            return 0  # 自由切 (free discard/action)
        return 4 if n_int >= 4 else 2

    @staticmethod
    def _matches_q_window(qs, ps, num_choices: int, allow_small: bool = False) -> bool:
        """Single source of truth for Q-loss geometry puzzle selection across 2/4/free modes."""
        if len(qs) < 2:
            return False
        q0, q1 = float(qs[0]), float(qs[1])
        dq01 = q0 - q1
        if num_choices == 2 or (allow_small and len(qs) < 4):
            return (float(ps[0]) + float(ps[1])) >= 72.0 and 0.18 <= dq01 <= 0.95
        if len(qs) < 4:
            return False
        dq03 = q0 - float(qs[3])
        return float(sum(ps[:4])) >= 72.0 and 0.15 <= dq01 <= 0.90 and 0.60 <= dq03 <= 3.00

    @classmethod
    def _matches_any_window_np(cls, q_row: np.ndarray, prob_row: np.ndarray, mask_row: np.ndarray) -> bool:
        """Fast numeric pre-filter avoiding candidate dict construction on ~95% non-matching turns."""
        valid = np.flatnonzero(mask_row)
        if len(valid) < 2:
            return False
        qs = q_row[valid]
        order = np.argsort(-qs)[:4]
        top_qs = qs[order]
        top_ps = prob_row[valid[order]] * 100.0
        return any(cls._matches_q_window(top_qs, top_ps, k, allow_small=True) for k in (2, 4))

    @classmethod
    def _matches_window(cls, all_cands: List[dict], num_choices: int, scenario: str = "all") -> bool:
        allow_small = scenario in ("call", "riichi")
        eff_k = 4 if num_choices == 0 else num_choices
        if len(all_cands) < 2:
            return False
        sub = all_cands[: min(len(all_cands), eff_k)]
        return cls._matches_q_window([c["q"] for c in sub], [c["prob"] for c in sub], eff_k, allow_small=allow_small)

    @staticmethod
    def _sample_kyoku_init(target_scenario: Optional[str] = None) -> dict:
        """Sample realistic Hanchan round conditions; force South 4 when practicing 南四决胜."""
        r = 0.95 if target_scenario == "all_last" else random.random()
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
            if oya == 0 and (honba == 0 or random.random() < 0.55):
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
                [44000, 26000, 15800, 14200],  # 生死避四（3/4位差1000-2000点）
                [37500, 30200, 19300, 13000],  # 满贯逆一（1/2位差6000-8000点）
                [34200, 33100, 18700, 14000],  # 一二位贴身肉搏（千点逆一）
                [51000, 25000, 19500, 4500],   # 濒临击飞大顺差
                [49000, 18200, 16800, 16000],  # 一骑绝尘 + 三家混战
                [28500, 26200, 23800, 21500],  # 全员胶着大乱斗
            ])
            random.shuffle(tpl)
            scores = _rebalance([a + random.gauss(0, 800) for a in tpl], 2500, 62000)

        return {
            "round_wind": round_wind,
            "oya": oya,
            "scores": scores,
            "honba": honba,
            "kyotaku": kyotaku,
        }

    SCENARIO_TURN_POOL = {
        "all": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13],
        "efficiency": [3, 4, 5, 6, 7, 8],
        "defense": [7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
        "riichi": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13],
        "call": [4, 5, 6, 7, 8, 9, 10],
        "all_last": [5, 6, 7, 8, 9, 10, 11, 12, 13],
    }
    SCENARIO_MIN_TURN = {
        "all": 4,
        "efficiency": 3,
        "defense": 6,
        "riichi": 4,
        "call": 4,
        "all_last": 5,
    }
    MIN_COLLECT_TURN = 3

    @classmethod
    def _sample_target_turn(cls, stage: str) -> int:
        return random.choice(cls.SCENARIO_TURN_POOL.get(stage, [6, 7, 8, 9, 10, 11]))

    def _rollout_batch_rounds(
        self,
        target_stage: Optional[str] = None,
        target_n: int = 4,
        n_rounds: Optional[int] = None,
        min_turn: int = 7,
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
            init_st = self._sample_kyoku_init(target_stage)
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
        max_steps = 115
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
                # Fast-forward early turns (< MIN_COLLECT_TURN) without candidate filtering or cloning.
                # IMPORTANT: do NOT access states[p].at_turn here — that triggers flush_only() before
                # evaluate_batch() can encode _pending_evs! Read discard count from RiichiEnv instead.
                any_past_early = any(
                    len(active[ri]["env"].discards[p]) + 1 >= self.MIN_COLLECT_TURN
                    for ri, p, _, _ in batch_refs
                )
                batch_res = self.model.evaluate_batch(
                    batch_items,
                    cand_filter=(self._matches_any_window_np if any_past_early else None),
                )
                for (ri, p, obs, legal), res in zip(batch_refs, batch_res):
                    r = active[ri]
                    step_actions[ri][p] = match_idx_to_legal(
                        legal, res["chosen_idx"], res["kan_tile_idx"], obs=obs, state=r["states"][p], actor=p
                    )
                    if not any_past_early:
                        continue
                    turn = max(1, int(r["states"][p].at_turn))
                    if turn < self.MIN_COLLECT_TURN or turn > 15:
                        continue
                    all_cands = res["candidates"]
                    if len(all_cands) >= 2 and any(self._matches_window(all_cands, k, "call") for k in (2, 4)):
                        env = r["env"]
                        log = env.mjai_log
                        kyoku_slice = list(log[find_last_kyoku_start(log):])
                        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                        primary_st, tags = self._classify_scenarios(env, p, all_cands, board, kyoku_slice)
                        # For scarce riichi/defense decisions, any turn >= min_turn is an immediate high-value hit
                        eff_min_turn = self.SCENARIO_MIN_TURN.get(target_stage, min_turn) if target_stage in ("riichi", "defense") else min_turn
                        is_target_hit = (
                            target_stage in tags
                            and turn >= eff_min_turn
                            and self._matches_window(all_cands, target_n, target_stage)
                        )
                        # Downsample very early turns (3-4) for non-target hits so pool stays well-balanced
                        if not is_target_hit and turn <= 4 and "riichi" not in tags and random.random() > 0.35:
                            continue
                        need_any = (target_stage in tags) or any(len(self.pool[t]) < self.POOL_CAP for t in tags)
                        if not need_any:
                            continue
                        sh, waits = compute_hand_shanten_waits(list(env.hands[p]), r["states"][p])
                        snap = {
                            "stage": primary_st,
                            "tags": tags,
                            "turn": turn,
                            "shanten": sh,
                            "waits": waits,
                            "at_furiten": bool(r["states"][p].at_furiten),
                            "board": board,
                            "valid_cands": list(all_cands),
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
                        }
                        collected.append((tags, snap))
                        if is_target_hit:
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
            if not self._matches_window(item["valid_cands"], num_choices, stage):
                continue
            dist = abs(item["turn"] - target_turn) if target_turn is not None else 0
            if max_turn_diff is not None and dist > max_turn_diff:
                continue
            cands.append((dist, random.random(), i))
        if not cands:
            return None
        cands.sort()
        return self.pool[stage].pop(cands[0][2])

    def _expand_riichi_candidates(
        self,
        all_cands: List[dict],
        env_snap: riichienv.RiichiEnv,
        kyoku_events: List[dict],
        pov_seat: int,
    ) -> List[dict]:
        """Expand the single MJAI 'reach' action into concrete '立直·切 X' options with exact Step-2 Q-values."""
        reach_cand = next((c for c in all_cands if c.get("mjai", {}).get("type") == "reach"), None)
        if reach_cand is None:
            return all_cands
        try:
            tmp_env = env_snap.clone()
            obs0 = tmp_env.get_observations().get(pov_seat)
            if obs0 is None:
                return all_cands
            riichi_act = next(
                (a for a in obs0.legal_actions() if a.action_type == riichienv.ActionType.RIICHI),
                None,
            )
            if riichi_act is None:
                return all_cands
            obs_after = tmp_env.step({pov_seat: riichi_act}).get(pov_seat)
            if obs_after is None:
                return all_cands
            legal_discs = [
                a for a in obs_after.legal_actions() if a.action_type == riichienv.ActionType.DISCARD
            ]
            if not legal_discs:
                return all_cands

            expanded_reach: List[dict] = []
            if len(legal_discs) == 1:
                act = legal_discs[0]
                pai = tile136_to_mjai(act.tile)
                d_idx = riichienv_action_to_mortal_idx(act)
                expanded_reach.append({
                    **reach_cand,
                    "idx": 100 + int(d_idx),
                    "label": f"立直·切 {TILE_CN.get(pai, pai)} ({pai})",
                    "mjai": {"type": "reach", "actor": pov_seat, "pai": pai},
                })
            else:
                st_r = V4PlayerState(pov_seat, quick_eval=False)
                base_strs = [e if isinstance(e, str) else json.dumps(e) for e in kyoku_events]
                step2_evs = list(obs_after.new_events())
                st_r.update_events(base_strs + step2_evs, encode_last=True)
                res2 = self.model.evaluate_state(st_r, pov_seat)
                disc_cands = [
                    c2 for c2 in res2.get("candidates", [])
                    if c2.get("mjai", {}).get("type") == "dahai" and c2.get("mjai", {}).get("pai")
                ]
                if not disc_cands:
                    return all_cands
                max_q2 = max(float(c2["q"]) for c2 in disc_cands)
                q_reach = float(reach_cand["q"])
                p_reach = float(reach_cand.get("prob", 0.0))
                for c2 in disc_cands:
                    pai = c2["mjai"]["pai"]
                    d_idx = int(c2["idx"])
                    q_val = round(q_reach - (max_q2 - float(c2["q"])), 3)
                    p_val = round(p_reach * float(c2.get("prob", 0.0)) / 100.0, 1)
                    expanded_reach.append({
                        "idx": 100 + d_idx,
                        "label": f"立直·切 {TILE_CN.get(pai, pai)} ({pai})",
                        "q": q_val,
                        "prob": p_val,
                        "mjai": {"type": "reach", "actor": pov_seat, "pai": pai},
                    })

            out = [c for c in all_cands if c is not reach_cand] + expanded_reach
            out.sort(key=lambda c: -float(c["q"]))
            return out
        except Exception:
            return all_cands

    @staticmethod
    def _find_matching_candidate(
        all_cands: List[dict],
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
    ) -> Optional[dict]:
        """Find the player's actual move in all_cands by action_idx or label fallback."""
        if must_include_idx is not None:
            try:
                target_idx = int(must_include_idx)
                hit = next((c for c in all_cands if int(c["idx"]) == target_idx), None)
                if hit is not None:
                    return hit
            except (TypeError, ValueError):
                pass
        if must_include_label:
            raw = str(must_include_label).strip()
            hit = next((c for c in all_cands if str(c.get("label", "")).strip() == raw), None)
            if hit is not None:
                return hit
            # Strip trailing parentheticals or common prefixes ("打 "/"切 ") for fuzzy match
            norm = raw.split("(")[0].strip()
            for pfx in ("打 ", "切 ", "打", "切"):
                if norm.startswith(pfx) and len(norm) > len(pfx):
                    norm = norm[len(pfx):].strip()
                    break
            for c in all_cands:
                cl = str(c.get("label", "")).split("(")[0].strip()
                if cl == norm or cl.endswith(norm) or norm.endswith(cl):
                    return c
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
        all_cands: List[dict],
        num_choices: int,
        env_snap: riichienv.RiichiEnv,
        kyoku_events: List[dict],
        pov_seat: int,
        replay_info: dict,
        imported: bool = False,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
    ) -> Tuple[dict, dict]:
        all_cands = self._expand_riichi_candidates(all_cands, env_snap, kyoku_events, pov_seat)
        is_free = (num_choices == 0)
        top_k = 4 if is_free else num_choices
        cands = all_cands[: max(2, min(len(all_cands), top_k))]
        if not is_free and top_k >= 4:
            # Keep the 4 core choices intact AND attach any extra legal self-turn special actions
            # (立直·切 X / 暗杠 / 加杠 / 自摸) outside the 4 discard slots (up to 6 total options)
            has_discard = any(c["mjai"].get("type") == "dahai" for c in all_cands)
            if has_discard:
                chosen_idxs = {c["idx"] for c in cands}
                extra_special: List[dict] = []
                # Up to 2 best missing Riichi discards + any missing ankan/kakan/hora
                reach_added = 0
                for c in all_cands:
                    if c["idx"] in chosen_idxs:
                        continue
                    mt = c["mjai"].get("type")
                    if mt == "reach":
                        if reach_added < 2:
                            extra_special.append(c)
                            chosen_idxs.add(c["idx"])
                            reach_added += 1
                    elif mt in ("ankan", "kakan", "hora"):
                        extra_special.append(c)
                        chosen_idxs.add(c["idx"])
                    if len(cands) + len(extra_special) >= 6:
                        break
                if extra_special:
                    cands = cands + extra_special
        elif stage == "riichi" and not any(c["mjai"].get("type") == "reach" for c in cands):
            best_reach = next((c for c in all_cands if c["mjai"].get("type") == "reach"), None)
            if best_reach is not None and len(cands) >= 2:
                cands = cands[:-1] + [best_reach]

        actual_cand = self._find_matching_candidate(all_cands, must_include_idx, must_include_label)
        actual_idx = actual_cand["idx"] if actual_cand is not None else None
        if actual_cand is not None and actual_cand["idx"] not in {c["idx"] for c in cands}:
            cands = cands + [actual_cand]
        rel_probs = self._calc_rel_probs(cands)
        max_q = max(c["q"] for c in all_cands)
        n_rollouts = self._rollouts_for_choices(num_choices)
        vis_counts = count_visible_tiles(board)

        def _build_opt(c: dict, rank_idx: int, rel_p: float) -> dict:
            m = c["mjai"]
            mtype = m.get("type")
            pai = m.get("pai") if mtype in ("dahai", "reach", "pon", "chi", "daiminkan", "kakan") else (
                m.get("consumed", [None])[0] if mtype == "ankan" else None
            )
            uke = compute_discard_ukeire(board, pai, visible=vis_counts) if (mtype in ("dahai", "reach") and pai) else {}
            return {
                "rank": rank_idx + 1,
                "action_idx": c["idx"],
                "label": c["label"],
                "mjai_type": mtype,
                "pai": pai,
                "consumed": m.get("consumed", []),
                "q": c["q"],
                "rel_prob": rel_p,
                "raw_prob": c["prob"],
                "q_diff": round(c["q"] - max_q, 2),
                "is_best": (max_q - c["q"]) <= Q_BEST_MAX,
                "is_actual": (actual_idx is not None and c["idx"] == actual_idx),
                **uke,
            }

        ranked = [_build_opt(c, idx_r, rp) for idx_r, (c, rp) in enumerate(zip(cands, rel_probs))]
        all_rel_probs = self._calc_rel_probs(all_cands)
        all_legal = [_build_opt(c, idx_r, rp) for idx_r, (c, rp) in enumerate(zip(all_cands, all_rel_probs))]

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
        letters = ["A", "B", "C", "D", "E", "F", "G", "H"]
        for i, opt in enumerate(ordered):
            opt["letter"] = letters[i] if i < len(letters) else str(i + 1)

        stage_cn = self.SCENARIO_CN.get(stage, "综合随机")
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "_imported": imported,
            "mode": "free" if is_free else "single",
            "n_rollouts": n_rollouts,
            "deep_rollouts": self.deep_rollouts_target(),
            "stage": stage,
            "stage_cn": stage_cn,
            "turn": turn,
            "num_choices": 0 if is_free else len(cands),
            "shanten": shanten,
            "waits": waits,
            "at_furiten": at_furiten,
            "board": board,
            "hidden_hands": extract_hidden_hands(env_snap, pov_seat),
            "ron_tiles": compute_ron_tiles(env_snap, pov_seat),
            "replay": replay_info,
            "options": ordered,
            "ranked": ranked,
            "all_legal": all_legal,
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
        self._store_job_meta(puzzle_id, job_meta)
        return pz_obj, job_meta

    def _build_one_puzzle(
        self,
        stage: str,
        num_choices: int,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Optional[Tuple[dict, dict]]:
        picked = None
        target_turn = self._sample_target_turn(stage)
        max_batches = 6 if stage in ("call", "riichi", "defense") else 4
        for attempt in range(max_batches):
            if cancel_check is not None and cancel_check():
                return None
            with self.lock:
                max_diff = 2 if attempt == 0 else (3 if attempt == 1 else None)
                picked = self._pop_matching(stage, num_choices, target_turn=target_turn, max_turn_diff=max_diff)
            if picked is not None:
                break
            collected = self._rollout_batch_rounds(
                target_stage=stage,
                target_n=num_choices,
                n_rounds=self._batch_rounds,
                min_turn=target_turn if attempt < 2 else self.SCENARIO_MIN_TURN.get(stage, self.MIN_COLLECT_TURN),
                cancel_check=cancel_check,
            )
            if collected:
                with self.lock:
                    for tags, snap in collected:
                        for t in tags:
                            if len(self.pool[t]) >= self.POOL_CAP:
                                self.pool[t].pop(0)
                            self.pool[t].append(snap)
            if cancel_check is not None and cancel_check():
                return None

        if picked is None:
            with self.lock:
                pool_list = self.pool[stage] or self.pool["all"]
                if pool_list:
                    eff_k = 4 if num_choices == 0 else num_choices
                    def _score_fallback(item):
                        vc = item["valid_cands"]
                        enough = 1 if len(vc) >= eff_k else 0
                        dq01 = vc[0]["q"] - vc[1]["q"]
                        has_trap = 1 if (eff_k == 4 and len(vc) >= 4 and (vc[0]["q"] - vc[3]["q"]) >= 0.60) else 0
                        return (enough, has_trap, -abs(dq01 - 0.35))

                    best_i = max(range(len(pool_list)), key=lambda i: _score_fallback(pool_list[i]))
                    picked = pool_list.pop(best_i)

        if picked is None:
            raise RuntimeError("未能生成足够有效选项的题目，请重试")

        display_stage = picked["stage"] if stage == "all" else stage
        return self._finalize_puzzle_obj(
            stage=display_stage,
            turn=picked["turn"],
            shanten=picked["shanten"],
            waits=picked["waits"],
            at_furiten=picked["at_furiten"],
            board=picked["board"],
            all_cands=picked["valid_cands"],
            num_choices=num_choices,
            env_snap=picked["env_snap"],
            kyoku_events=picked["kyoku_events"],
            pov_seat=picked["pov_seat"],
            replay_info=picked["replay"],
        )

    def _enqueue_analysis(
        self,
        pz_obj: dict,
        job_meta: dict,
        prefetch_key: Optional[Tuple[str, int]] = None,
        background: bool = False,
    ) -> dict:
        self._store_analysis(pz_obj["puzzle_id"], "computing", None)
        with self._worker_cv:
            if background:
                job_meta["gen"] = self._active_gen
                self._pending_jobs.append(job_meta)
            else:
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
        background: bool = False,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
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

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = max(1, int(states[pov].at_turn))
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        stage, _ = self._classify_scenarios(env, pov, all_cands, board, kyoku_slice)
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
            all_cands=all_cands,
            num_choices=target_k,
            env_snap=env.clone(),
            kyoku_events=kyoku_slice,
            pov_seat=pov,
            replay_info=replay_info,
            imported=True,
            must_include_idx=must_include_idx,
            must_include_label=must_include_label,
        )
        return self._enqueue_analysis(pz_obj, job_meta, background=background)

    def cancel_active_analysis(self) -> dict:
        """Immediately cancel any in-flight puzzle/deep rollout analysis."""
        with self._worker_cv:
            self._active_gen += 1
            self._pending_jobs = []
            self._worker_cv.notify_all()
        return {"ok": True}

    def start_deep_analysis(
        self,
        puzzle_id: Optional[str] = None,
        replay: Optional[dict] = None,
        ranked: Optional[List[dict]] = None,
        n_rollouts: Optional[int] = None,
    ) -> dict:
        """Start a high-precision deep rollout (default 500 GPU / 200 CPU) for an active or imported puzzle."""
        self.start_worker()
        target_n = int(n_rollouts) if n_rollouts else self.deep_rollouts_target()
        target_n = max(50, min(1000, target_n))

        base_meta = None
        if puzzle_id:
            with self.lock:
                base_meta = self._job_metas.get(puzzle_id)

        if base_meta is not None:
            env_snap = base_meta["env_snap"]
            kyoku_events = base_meta["kyoku_events"]
            pov_seat = base_meta["pov_seat"]
            board = base_meta["board"]
            opts_to_run = list(base_meta["ranked"])
        elif replay and replay.get("seed") is not None:
            pov_seat = int(replay.get("pov_seat", 0)) % 4
            env, obs_map, states, kyoku_start = replay_env_to_steps(
                int(replay["seed"]),
                str(replay.get("game_mode") or "4p-red-half"),
                list(replay.get("steps") or []),
                encode_seat=pov_seat,
                init_state=replay.get("init_state"),
            )
            if env.done() or pov_seat not in obs_map:
                raise ValueError("该局面无法还原到可操作回合，无法启动深度推演")
            env_snap = env.clone()
            kyoku_events = list(env.mjai_log[kyoku_start:])
            board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_events), pov_seat)
            if ranked:
                opts_to_run = [dict(o) for o in ranked]
            else:
                res = self.model.evaluate_state(states[pov_seat], pov_seat, "konten")
                all_cands = res.get("candidates") or res["top"]
                opts_to_run = [
                    {
                        "action_idx": i,
                        "mjai_type": c.get("mjai_type"),
                        "pai": c.get("pai"),
                        "consumed": c.get("consumed", []),
                        "label": c.get("label", ""),
                        "q": c.get("q", 0.0),
                        "q_diff": round(all_cands[0]["q"] - c["q"], 3),
                    }
                    for i, c in enumerate(all_cands[:4])
                ]
        else:
            raise ValueError("缺少题目缓存或读档信息，无法启动深度推演")

        analysis_id = f"deep_{uuid.uuid4().hex[:10]}"
        job_meta = {
            "puzzle_id": analysis_id,
            "env_snap": env_snap,
            "kyoku_events": kyoku_events,
            "pov_seat": pov_seat,
            "board": board,
            "ranked": opts_to_run,
            "n_rollouts": target_n,
            "force_all_options": True,
        }
        self._store_analysis(analysis_id, "computing", None, progress=(0, target_n))
        with self._worker_cv:
            self._active_gen += 1
            job_meta["gen"] = self._active_gen
            self._pending_jobs = [job_meta]
            self._worker_cv.notify()
        return {
            "analysis_id": analysis_id,
            "n_rollouts": target_n,
            "status": "computing",
        }

    def get_puzzle(self, stage: str = "all", num_choices: int = 4) -> dict:
        stage = self._normalize_stage(stage)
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
