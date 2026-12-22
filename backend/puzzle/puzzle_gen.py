import json
import random
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import riichienv

from backend.engine.board_utils import (
    discard_maps,
    hand_to_136,
    compute_hand_shanten_waits,
    compute_ron_tiles,
    extract_hidden_hands,
    find_last_kyoku_start,
    find_legal_idx,
    reconstruct_kyoku_state,
    replay_env_to_steps,
    rotate_kyoku_state,
)
from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.puzzle.lesson_selection import (
    LEVELS, LEVEL_ALIASES, SAMPLE_SIZE, lesson_choices, lesson_rank, practice_goal,
    push_fold_alternative, threat_safety,
)
from backend.analysis.public_rollout import PublicRun
from backend.engine.seat_history import public_history
from backend.ai.satori_network import OUTCOME_COMPONENTS
from backend.ai.satori_engine import (
    Q_BAD_MIN,
    Q_BEST_MAX,
    display_weight,
    grade_q,
    SatoriModel,
    TILE_CN,
    V4PlayerState,
    match_idx_to_legal,
    mjai_to_deaka,
    riichienv_action_to_satori_idx,
    tile136_to_mjai,
)


PrefetchKey = Tuple[str, int, str]


@dataclass
class Job:
    run: PublicRun
    options: list
    other: Optional[dict] = None
    stop: threading.Event = field(default_factory=threading.Event)
    prewarm_stop: threading.Event = field(default_factory=threading.Event)
    prewarm_done: bool = False
    status: str = "computing"
    result: dict = field(default_factory=dict)


def puzzle_trigger_cue(events, pov, board, candidates):
    """Only highlight a verified opponent action at the current decision."""
    kinds = {c["mjai"]["type"] for c in candidates}
    own_draw = False
    for raw in reversed(events):
        event = json.loads(raw) if isinstance(raw, str) else raw
        action = event["type"]
        if action == "tsumo" and event["actor"] == pov:
            own_draw = True
            continue
        if action in ("dora", "reach_accepted"):
            continue
        if action not in ("dahai", "kakan") or event["actor"] == pov:
            return None
        seat = (event["actor"] - pov) % 4
        if action == "kakan":
            if "hora" in kinds and not own_draw:
                for index, meld in enumerate(board["melds"][seat]):
                    added = meld.get("added_idx")
                    if meld["type"] == "kakan" and added is not None and meld["tiles"][added] == event["pai"]:
                        return dict(kind="chankan", seat=seat, index=index, added_idx=added)
            return None
        river = board["discards"][seat]
        if not river or river[-1]["pai"] != event["pai"] or river[-1].get("called"):
            return None
        if "hora" in kinds and not own_draw:
            kind = "ron"
        elif not own_draw and kinds.intersection({"chi", "pon", "daiminkan"}):
            kind = "call"
        elif river[-1]["riichi"]:
            kind = "riichi"
        else:
            return None
        return dict(kind=kind, seat=seat, index=len(river) - 1)
    return None


class PuzzleBank:
    """Preload one generated puzzle. Only a displayed puzzle requests a public run."""

    POOL_CAP = 40
    ANALYSIS_CACHE_LIMIT = 20
    SCENARIO_KEYS = ("all", "efficiency", "call", "riichi", "safe_fold", "push_fold", "defense", "all_last")
    # Teaching preferences reuse broad buckets, including their turn sampling.
    SHARED_BUCKETS = {"basic_eff": "efficiency", "shape_value": "efficiency", "counter_intuitive": "all"}
    SCENARIO_CN = {
        "all": "本场综合",
        "efficiency": "基础牌效",
        "basic_eff": "基础牌效",
        "shape_value": "好形打点",
        "safe_fold": "现物避铳",
        "push_fold": "攻守押引",
        "counter_intuitive": "逆直觉切",
        "defense": "无现避铳",
        "riichi": "立直抉择",
        "call": "鸣牌判断",
        "all_last": "南四决胜",
    }
    LEGACY_STAGE_MAP = {"early": "efficiency", "mid": "all", "late": "defense"}

    def __init__(self):
        self.lock = threading.Lock()
        self.model = SatoriModel.get()
        self.pool: Dict[str, List[dict]] = {k: [] for k in self.SCENARIO_KEYS}

        self._batch_rounds = self.model.hw_profile["batch_rounds"]
        self._worker_cv = threading.Condition()
        self._worker_started = False
        self._pause_bg = 0
        self._jobs: dict[str, Job] = {}
        self._prefetch_active = False
        self._prefetch_target: Optional[PrefetchKey] = None
        self._next_ready = None
        self._job_metas: Dict[str, dict] = {}
        self._recent_seeds = deque(maxlen=60)

    def start_worker(self):
        with self._worker_cv:
            if self._worker_started:
                return
            t = threading.Thread(target=self._worker_loop, name="puzzle-intent-worker", daemon=True)
            t.start()
            self._worker_started = True

    def _store_job_meta(self, puzzle_id: str, job_meta: dict):
        with self.lock:
            self._job_metas[puzzle_id] = {k: job_meta[k] for k in (
                "kyoku_events", "pov_seat", "all_legal")}
            if len(self._job_metas) > self.ANALYSIS_CACHE_LIMIT:
                del self._job_metas[next(iter(self._job_metas))]

    def public_inputs(self, puzzle_id):
        with self.lock:
            meta = self._job_metas.get(puzzle_id)
            if not meta:
                raise ValueError("题目已离开缓存，无法取得公开记录")
            seat = meta["pov_seat"]
            keys = ("action_idx", "mjai_type", "pai", "consumed")
            counts = ("shanten", "ukeire", "ukeire_kinds")
            actions = [{**{k: o.get(k) for k in keys}, **{k: o[k] for k in counts if k in o}}
                       for o in meta["all_legal"]]
            return public_history(meta["kyoku_events"], seat), seat, actions

    def start_analysis(self, events, seat, options, n, other_idx=None, base_job_id=None):
        if n not in (80, 500) or (n == 80 and other_idx is not None):
            raise ValueError("仅支持80盘模拟和500盘模拟，80盘模拟从首选开始")
        self.start_worker()
        job_id = uuid.uuid4().hex
        with self._worker_cv:
            base = self._jobs.get(base_job_id) if n == 500 and base_job_id else None
            base_run = None
            if (base and base.status == "ready" and base.run.n == 80 and base.run.raw_stats
                    and base.run.position.seat == seat and base.run.position.events == events):
                base_run = base.run
            job = Job(PublicRun(events, seat, n, self.model, base_run=base_run), options)
            if other_idx is not None:
                self._select(job, other_idx)
            if len(self._jobs) >= self.ANALYSIS_CACHE_LIMIT:
                old = next((k for k, v in self._jobs.items()
                            if k != base_job_id and v.status != "computing"), None)
                if old is None:
                    raise ValueError("模拟任务已满")
                self._jobs[old].prewarm_stop.set()
                del self._jobs[old]
            for prior in self._jobs.values():
                if prior.status == "ready" and prior.other is None:
                    prior.prewarm_stop.set()
            self._jobs[job_id] = job
            self._worker_cv.notify_all()
        return {"job_id": job_id}

    @staticmethod
    def _select(job, idx):
        other = next((o for o in job.options[1:] if o["action_idx"] == idx), None)
        if other is None or job.other is not None or job.status == "error":
            raise ValueError("无法追加该动作")
        job.other = other
        job.status = "computing"

    def select_action(self, job_id, idx):
        with self._worker_cv:
            if job_id not in self._jobs:
                raise ValueError("模拟任务已失效")
            job = self._jobs[job_id]
            if job.run.n != 80:
                raise ValueError("500盘模拟不可追加动作")
            self._select(job, idx)
            if idx != job.options[1]["action_idx"]:
                job.prewarm_stop.set()
            self._worker_cv.notify_all()
        return {"job_id": job_id}

    def cancel_analysis(self, job_id):
        with self._worker_cv:
            job = self._jobs.pop(job_id, None)
            if job:
                job.stop.set()
            return {"ok": job is not None, "job_id": job_id}

    def get_analysis(self, job_id):
        with self._worker_cv:
            job = self._jobs.get(job_id)
            if not job:
                return {"job_id": job_id, "status": "not_found"}
            if job.status == "computing":
                # When a pick arrives mid-batch, count only worlds finished for both moves.
                completed = job.run.completed if job.run.n == 500 or job.run.other is job.other else 0
                return dict(job_id=job_id, status=job.status, completed=completed, n=job.run.n)
            return dict(job.result, job_id=job_id, status=job.status)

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

    def _pending(self):
        return next((j for j in self._jobs.values() if j.status == "computing"), None)

    def _pending_prewarm(self):
        return next((j for j in self._jobs.values()
                     if j.status == "ready" and j.run.n == 80 and j.other is None
                     and not j.prewarm_done and not j.stop.is_set() and not j.prewarm_stop.is_set()
                     and len(j.options) > 1 and j.options[1]["action_idx"] not in j.run.stats), None)

    def _worker_loop(self):
        while True:
            with self._worker_cv:
                self._worker_cv.wait_for(lambda: not self._pause_bg and (
                    self._pending() or self._pending_prewarm() or (self._prefetch_target and not self._next_ready)))
                job = self._pending()
                prewarm_job = None if job else self._pending_prewarm()
                key = self._prefetch_target
                self._prefetch_active = job is None and prewarm_job is None
            if job:
                try:
                    # A pick may arrive during the first batch. Check again at publication.
                    other = job.other if job.run.n == 500 or job.result else None
                    result = job.run.compute(job.options[0], other, job.stop.is_set)
                    with self._worker_cv:
                        job.result = result
                        if job.other is other:
                            job.status = "ready"
                        self._worker_cv.notify_all()
                except InterruptedError:
                    continue
                except Exception as exc:
                    with self._worker_cv:
                        job.result = {"detail": str(exc)}
                        job.status = "error"
                        self._worker_cv.notify_all()
                continue

            if prewarm_job:
                def prewarm_cancelled():
                    return (prewarm_job.stop.is_set() or prewarm_job.prewarm_stop.is_set()
                            or bool(self._pause_bg))

                try:
                    prewarm_job.run.prewarm_option(prewarm_job.options[1], prewarm_cancelled)
                except Exception:
                    # Speculative work must never invalidate a published result.
                    pass
                with self._worker_cv:
                    prewarm_job.prewarm_done = True
                    self._worker_cv.notify_all()
                continue

            def cancelled():
                with self._worker_cv:
                    return bool(self._pause_bg or self._pending() or key != self._prefetch_target)

            built = None
            try:
                built = self._build_one_puzzle(key[0], key[1], cancelled, key[2])
                with self._worker_cv:
                    if built and key == self._prefetch_target:
                        self._next_ready = built[0]
                        self._worker_cv.notify_all()
            except Exception as exc:
                print(f"[Satori] 预取题面失败 {exc}", flush=True)
            finally:
                with self._worker_cv:
                    self._prefetch_active = False
                    self._worker_cv.notify_all()
            if not built and not cancelled():
                time.sleep(.5)

    @classmethod
    def _normalize_stage(cls, stage: str) -> str:
        s = cls.LEGACY_STAGE_MAP.get(stage, stage)
        return s if s in cls.SCENARIO_CN else "all"

    @staticmethod
    def _classify_scenarios(
        env,
        all_cands: List[dict],
        board: dict,
    ) -> Tuple[str, List[str], Optional[int]]:
        """Classify a position into practical Riichi Mahjong training scenarios."""
        mtypes = {c["mjai"].get("type") for c in all_cands}
        is_call = bool(mtypes & {"chi", "pon", "daiminkan"}) and ("none" in mtypes)
        is_riichi = "reach" in mtypes
        # All seat numbers below are relative to the player on the rotated board.
        # A threat is visible pressure, independent of the actual waits or ron tiles.
        declared = board["riichi_declared"]
        threats = threat_safety(board)
        hand = board["human_hand"]
        pressure = None
        push_fold = False
        shanten = None
        if (
            threats
            and not is_call
            and not is_riichi
            and not declared[0]
            and len(hand) % 3 == 2
            and "dahai" in mtypes
        ):
            shanten = int(riichienv.calculate_shanten(hand_to_136(hand)))
            common_safe = set(map(mjai_to_deaka, hand)).intersection(*threats)
            pressure = "safe_fold" if common_safe else "defense"
            push_fold = push_fold_alternative(board, all_cands, threats) is not None

        is_all_last = int(env.round_wind) == 1 and int(env.kyoku_idx) == 3
        is_eff = mtypes == {"dahai"} and not threats and not declared[0]

        tags: List[str] = ["all"]
        if is_call:
            tags.append("call")
        if is_riichi:
            tags.append("riichi")
        if pressure:
            tags.append(pressure)
        if push_fold:
            tags.append("push_fold")
        if is_all_last:
            tags.append("all_last")
        if is_eff:
            tags.append("efficiency")

        if is_call:
            primary = "call"
        elif is_riichi:
            primary = "riichi"
        elif pressure:
            primary = pressure
        elif is_all_last:
            primary = "all_last"
        else:
            primary = "efficiency" if is_eff else "all"
        return primary, tags, shanten

    @staticmethod
    def calc_rel_probs(cands: List[dict]) -> List[float]:
        qs = [c["q"] for c in cands]
        max_q = max(qs)
        exps = [display_weight(max_q - q) for q in qs]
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
            return (float(ps[0]) + float(ps[1])) >= 72.0 and 0.18 <= dq01 <= Q_BAD_MIN
        if len(qs) < 4:
            return False
        dq03 = q0 - float(qs[3])
        return float(sum(ps[:4])) >= 72.0 and 0.15 <= dq01 <= Q_BAD_MIN and 0.60 <= dq03 <= 3.00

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
        "safe_fold": [7, 8, 9, 10, 11, 12, 13, 14],
        "push_fold": [7, 8, 9, 10, 11, 12, 13, 14],
        "defense": [7, 8, 9, 10, 11, 12, 13, 14, 15, 16],
        "riichi": [4, 5, 6, 7, 8, 9, 10, 11, 12, 13],
        "call": [4, 5, 6, 7, 8, 9, 10],
        "all_last": [5, 6, 7, 8, 9, 10, 11, 12, 13],
    }
    SCENARIO_MIN_TURN = {
        "all": 4,
        "efficiency": 3,
        "safe_fold": 6,
        "push_fold": 6,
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
        sample_lessons: bool = False,
    ) -> List[tuple]:
        """Play n_rounds (24 on GPU, 8 on CPU) in parallel with batched Satori 2.0 inference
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
        target_hits = 0
        extra_steps = 4 if sample_lessons else 0

        for _ in range(max_steps):
            if cancel_check is not None and cancel_check():
                break
            active = [r for r in rounds if not r["done"]]
            if not active or target_hits >= SAMPLE_SIZE:
                break
            if target_hits:
                # A cold lesson pool can collect nearby examples in this same
                # batch. Standard stops at the first hit, exactly as before.
                if not extra_steps:
                    break
                extra_steps -= 1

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
                if not any_past_early:
                    indices = self.model.evaluate_batch_indices(batch_items)
                    for (ri, p, obs, legal), (idx, kan_idx) in zip(batch_refs, indices):
                        step_actions[ri][p] = match_idx_to_legal(
                            legal, idx, kan_idx, obs=obs, state=active[ri]["states"][p], actor=p
                        )
                    batch_res = []
                else:
                    batch_res = self.model.evaluate_batch(batch_items, cand_filter=self._matches_any_window_np)
                for (ri, p, obs, legal), res in zip(batch_refs, batch_res):
                    r = active[ri]
                    step_actions[ri][p] = match_idx_to_legal(
                        legal, res["chosen_idx"], res["kan_tile_idx"], obs=obs, state=r["states"][p], actor=p
                    )
                    turn = max(1, int(r["states"][p].at_turn))
                    if turn < self.MIN_COLLECT_TURN or turn > 15:
                        continue
                    all_cands = res["candidates"]
                    if len(all_cands) >= 2 and any(self._matches_window(all_cands, k, "call") for k in (2, 4)):
                        env = r["env"]
                        log = env.mjai_log
                        kyoku_slice = list(log[find_last_kyoku_start(log):])
                        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), p)
                        primary_st, tags, sh = self._classify_scenarios(env, all_cands, board)
                        # For scarce riichi/defense decisions, any turn >= min_turn is an immediate high-value hit
                        scarce = target_stage in ("riichi", "defense", "safe_fold", "push_fold")
                        eff_min_turn = self.SCENARIO_MIN_TURN[target_stage] if scarce else min_turn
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
                        # Defense checks only run before a discard, when waits are empty.
                        if sh is None:
                            sh, waits = compute_hand_shanten_waits(list(env.hands[p]), r["states"][p])
                        else:
                            waits = []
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
                            target_hits += 1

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

    @staticmethod
    def _snap_seed(item: dict) -> Optional[int]:
        replay = item.get("replay")
        return replay.get("seed") if isinstance(replay, dict) else None

    def _purge_seed(self, seed: Optional[int]):
        if seed is None:
            return
        if hasattr(self, "_recent_seeds"):
            self._recent_seeds.append(seed)
        for items in self.pool.values():
            items[:] = [x for x in items if self._snap_seed(x) != seed]

    def _pop_matching(
        self,
        stage: str,
        num_choices: int,
        target_turn: Optional[int] = None,
        max_turn_diff: Optional[int] = None,
        level: str = "gold",
        relax_window: bool = False,
    ) -> Optional[dict]:
        cands = []
        pool = self.pool[self.SHARED_BUCKETS.get(stage, stage)]
        recent = set(getattr(self, "_recent_seeds", ()))
        for i, item in enumerate(pool):
            item_seed = self._snap_seed(item)
            if item_seed is not None and item_seed in recent and not relax_window:
                continue
            if relax_window:
                # Calls and riichi may have fewer than four legal choices.
                min_size = 2 if stage in ("call", "riichi") else (num_choices or 4)
                if len(item["valid_cands"]) < min_size:
                    continue
            elif not self._matches_window(item["valid_cands"], num_choices, stage):
                continue
            dist = abs(item["turn"] - target_turn) if target_turn is not None else 0
            if max_turn_diff is not None and dist > max_turn_diff:
                continue
            # Prefer distinct grades, but retain close calls for sparse pools.
            options = item["valid_cands"]
            tied = num_choices == 2 and options[0]["q"] - options[1]["q"] <= Q_BEST_MAX
            # For four choices favor a full spread within the same turn distance.
            spread = num_choices == 4 and len(options) >= 4 and options[0]["q"] - options[3]["q"] >= Q_BAD_MIN
            cands.append((tied, dist, not spread, random.random(), i))
        if not cands:
            return None
        cands.sort()
        if level == "gold" and stage != "shape_value":
            picked = pool.pop(cands[0][-1])
            self._purge_seed(self._snap_seed(picked))
            return picked

        def preference(entry):
            item = pool[entry[-1]]
            display_stage = item["stage"] if stage == "all" else stage
            return lesson_rank(level, display_stage, num_choices, item["board"], item["valid_cands"])

        chosen = max(cands[:SAMPLE_SIZE], key=preference)
        picked = pool.pop(chosen[-1])
        self._purge_seed(self._snap_seed(picked))
        return picked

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
                d_idx = riichienv_action_to_satori_idx(act)
                expanded_reach.append({
                    "q": reach_cand["q"],
                    "prob": reach_cand.get("prob", 0.0),
                    "attribution_available": False,
                    "idx": 100 + int(d_idx),
                    # The declaration uniquely determines this discard.
                    "p_deal_in_now": reach_cand["p_deal_in_now"],
                    "label": f"立直·切 {TILE_CN.get(pai, pai)} ({pai})",
                    "mjai": {"type": "reach", "actor": pov_seat, "pai": pai},
                })
            else:
                st_r = V4PlayerState(pov_seat, quick_eval=False)
                events = [json.loads(e) if isinstance(e, str) else e for e in kyoku_events]
                base_strs = [json.dumps(e) for e in public_history(events, pov_seat)]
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
                    q_val = q_reach - (max_q2 - float(c2["q"]))
                    p_val = round(p_reach * float(c2.get("prob", 0.0)) / 100.0, 1)
                    # Reach is one declaration followed by a conditional discard.
                    # Penalize only the difference vs its best legal discard.
                    expanded_reach.append({
                        "idx": 100 + d_idx,
                        "p_deal_in_now": c2["p_deal_in_now"],
                        "attribution_available": False,
                        "label": f"立直·切 {TILE_CN.get(pai, pai)} ({pai})",
                        "q": q_val,
                        "prob": p_val,
                        "mjai": {"type": "reach", "actor": pov_seat, "pai": pai},
                    })

            # Stable insertion preserves the network's actual winner on ties.
            out = [item for c in all_cands for item in (expanded_reach if c is reach_cand else [c])]
            out.sort(key=lambda c: -float(c["q"]))
            return out
        except (ValueError, KeyError, RuntimeError, TypeError) as exc:
            raise ValueError("Satori 无法重建立直后的合法切牌") from exc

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

    def _build_options(
        self, cands: List[dict], board: dict, max_q: float, uke_cache: Dict[str, dict],
        vis_counts: List[int], actual_idx: Optional[int] = None,
    ) -> List[dict]:
        options = []
        for rank, (c, rel_p) in enumerate(zip(cands, self.calc_rel_probs(cands)), 1):
            m = c["mjai"]
            mtype = m["type"]
            pai = m.get("pai")
            if mtype == "ankan" and not pai and m.get("consumed"):
                pai = m["consumed"][0]
            uke = {}
            if mtype in ("dahai", "reach") and pai:
                if pai not in uke_cache:
                    uke_cache[pai] = compute_discard_ukeire(board, pai, include_tiles=True, visible=vis_counts)
                uke = uke_cache[pai]
            options.append({
                "rank": rank,
                "action_idx": c["idx"],
                "label": c.get("label", ""),
                "mjai_type": mtype,
                "pai": pai,
                "consumed": m.get("consumed", []),
                "q": c["q"],
                "attribution_available": c.get("attribution_available", False),
                **{k: c[k] for k in ("components", *OUTCOME_COMPONENTS)
                   if k in c},
                "rel_prob": rel_p,
                "raw_prob": c.get("prob", 0.0),
                "q_diff": round(c["q"] - max_q, 2),
                "is_best": grade_q(max_q, c["q"])[1] == "ok",
                "is_actual": actual_idx is not None and c["idx"] == actual_idx,
                **uke,
            })
        return options

    def _finalize_puzzle_obj(
        self,
        *,
        stage: str,
        turn: int,
        shanten: int,
        waits: List[str],
        at_furiten: bool,
        state,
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
        cands = lesson_choices(stage, num_choices, board, all_cands)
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

        actual_cand = self._find_matching_candidate(all_cands, must_include_idx, must_include_label)
        actual_idx = actual_cand["idx"] if actual_cand is not None else None
        if actual_cand is not None and actual_cand["idx"] not in {c["idx"] for c in cands}:
            cands = cands + [actual_cand]
        max_q = max(c["q"] for c in all_cands)
        vis_counts = count_visible_tiles(board)
        cuts = [dict(kind="discard", tile=c["mjai"].get("pai"))
                for c in (all_cands if is_free else cands) if c["mjai"]["type"] == "dahai"]
        uke_cache, previews = discard_maps(board, cuts, vis_counts, shanten, state)
        cue = puzzle_trigger_cue(kyoku_events, pov_seat, board, all_cands)
        ranked = self._build_options(cands, board, max_q, uke_cache, vis_counts, actual_idx)
        all_legal = self._build_options(all_cands, board, max_q, uke_cache, vis_counts, actual_idx)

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

        stage_cn = self.SCENARIO_CN.get(stage, "本场综合")
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "discard_previews": previews,
            **({"trigger_cue": cue} if cue else {}),
            "_imported": imported,
            "mode": "free" if is_free else "single",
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
            "analysis": None,
        }
        job_meta = {
            "env_snap": env_snap,
            "kyoku_events": kyoku_events,
            "pov_seat": pov_seat,
            "board": board,
            "ranked": ranked,
            "all_legal": all_legal,
        }
        self._store_job_meta(puzzle_id, job_meta)
        return pz_obj, job_meta

    def _build_one_puzzle(
        self,
        stage: str,
        num_choices: int,
        cancel_check: Optional[Callable[[], bool]] = None,
        level: str = "gold",
    ) -> Optional[Tuple[dict, dict]]:
        picked = None
        bucket = self.SHARED_BUCKETS.get(stage, stage)
        sample_lessons = level != "gold" or stage == "shape_value"
        target_turn = self._sample_target_turn(bucket)
        max_batches = 6 if stage in ("call", "riichi", "defense") else 4
        for attempt in range(max_batches):
            if cancel_check is not None and cancel_check():
                return None
            with self.lock:
                max_diff = 2 if attempt == 0 else (3 if attempt == 1 else None)
                picked = self._pop_matching(stage, num_choices, target_turn=target_turn,
                                            max_turn_diff=None if sample_lessons else max_diff,
                                            level=level)
            if picked is not None:
                break
            collected = self._rollout_batch_rounds(
                target_stage=bucket,
                target_n=num_choices,
                n_rounds=self._batch_rounds,
                min_turn=target_turn if attempt < 2 else self.SCENARIO_MIN_TURN.get(bucket, self.MIN_COLLECT_TURN),
                cancel_check=cancel_check,
                sample_lessons=sample_lessons,
            )
            if collected:
                with self.lock:
                    recent = set(self._recent_seeds)
                    for tags, snap in collected:
                        snap_seed = self._snap_seed(snap)
                        if snap_seed is not None and snap_seed in recent:
                            continue
                        for t in tags:
                            bucket_pool = self.pool[t]
                            if snap_seed is not None:
                                dup_idx = next((i for i, x in enumerate(bucket_pool)
                                                if self._snap_seed(x) == snap_seed), None)
                                if dup_idx is not None:
                                    if random.random() < 0.5:
                                        bucket_pool[dup_idx] = snap
                                    continue
                            if len(bucket_pool) >= self.POOL_CAP:
                                bucket_pool.pop(0)
                            bucket_pool.append(snap)
            if cancel_check is not None and cancel_check():
                return None

        if picked is None:
            # Check the last batch as well. Relax only the original Q window,
            # never borrow another scenario or generate more for difficulty.
            with self.lock:
                picked = self._pop_matching(stage, num_choices, target_turn, level=level)
                if picked is None:
                    picked = self._pop_matching(stage, num_choices, target_turn, level=level, relax_window=True)

        if picked is None:
            raise RuntimeError("未能生成足够有效选项的题目，请重试")

        # Pool screening uses policy only. Reconstruct just the selected public decision.
        seat = picked["pov_seat"]
        state = V4PlayerState(seat, quick_eval=False)
        events = [json.loads(e) if isinstance(e, str) else e for e in picked["kyoku_events"]]
        state.update_events([json.dumps(e) for e in public_history(events, seat)], encode_last=True)
        explained = self.model.evaluate_state(state, seat)
        display_stage = picked["stage"] if stage == "all" else stage
        pz_obj, job_meta = self._finalize_puzzle_obj(
            state=state,
            stage=display_stage,
            turn=picked["turn"],
            shanten=picked["shanten"],
            waits=picked["waits"],
            at_furiten=picked["at_furiten"],
            board=picked["board"],
            all_cands=explained["candidates"],
            num_choices=num_choices,
            env_snap=picked["env_snap"],
            kyoku_events=picked["kyoku_events"],
            pov_seat=picked["pov_seat"],
            replay_info=picked["replay"],
        )
        pz_obj["level"] = level
        # Keep the specific scenario for action expansion and prompts, while
        # exporting the actual room filter, including 本场综合.
        pz_obj["stage"] = stage
        pz_obj["stage_cn"] = self.SCENARIO_CN[stage]
        if level != "gold":
            pz_obj["practice_goal"] = practice_goal(display_stage, pz_obj["board"], pz_obj["ranked"])
        return pz_obj, job_meta

    def build_puzzle_from_replay(
        self,
        seed: int,
        game_mode: str,
        pov_seat: int,
        steps: List[Dict[str, int]],
        difficulties: Optional[List[str]] = None,
        max_choices: int = 4,
        init_state: Optional[dict] = None,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
    ) -> dict:
        """Convert a replay snapshot into a static puzzle."""
        pov = int(pov_seat) % 4
        env, obs_map, states, kyoku_start = replay_env_to_steps(
            seed, game_mode, steps, encode_seat=pov, init_state=init_state
        )
        if env.done() or pov not in obs_map:
            raise ValueError("当前非操作回合，无法转为何切")

        res = self.model.evaluate_state(states[pov], pov, "konten")
        all_cands = res.get("candidates") or res["top"]
        if len(all_cands) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        target_k = self._normalize_num_choices(max_choices)

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        turn = max(1, int(states[pov].at_turn))
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        stage, _, sh_pov = self._classify_scenarios(env, all_cands, board)
        if sh_pov is None:
            sh_pov, waits = compute_hand_shanten_waits(list(env.hands[pov]), states[pov])
        else:
            waits = []

        replay_info = {
            "seed": int(seed),
            "game_mode": game_mode,
            "difficulties": difficulties or ["saint", "saint", "saint"],
            "pov_seat": pov,
            "init_state": init_state,
            "steps": list(steps),
        }
        pz_obj, _ = self._finalize_puzzle_obj(
            stage=stage,
            state=states[pov],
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
        return pz_obj

    def get_puzzle(self, stage: str = "all", num_choices: int = 4, level: str = "gold") -> dict:
        level = LEVEL_ALIASES.get(level, level)
        if level not in LEVELS:
            raise ValueError("未知的训练场")
        stage = self._normalize_stage(stage)
        if stage == "efficiency":
            stage = {"silver": "basic_eff", "gold": "shape_value"}.get(level, "efficiency")
        num_choices = self._normalize_num_choices(num_choices)
        key = (stage, num_choices, level)
        with self.pause_background():
            with self._worker_cv:
                if self._prefetch_target != key:
                    self._next_ready = None
                    self._prefetch_target = key
                # Let any in-flight prefetch finish its current batch and yield.
                self._worker_cv.wait_for(lambda: not self._prefetch_active)
                ready = None
                if self._prefetch_target == key:
                    ready, self._next_ready = self._next_ready, None
            if ready is None:
                ready = self._build_one_puzzle(stage, num_choices, level=level)[0]
        self.start_worker()
        return ready


_bank: Optional[PuzzleBank] = None
_bank_lock = threading.Lock()


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    with _bank_lock:
        if _bank is None:
            _bank = PuzzleBank()
        return _bank
