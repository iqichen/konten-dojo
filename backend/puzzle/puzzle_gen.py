import json
import random
import threading
import time
import uuid
from collections import OrderedDict, deque
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from random import Random
import riichienv

from backend.engine.board_utils import (
    discard_maps,
    table_waits,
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
    LEVELS, LEVEL_ALIASES, SAMPLE_SIZE, TOPIC_NAMES, lesson_choices, TOPIC_ALIASES, practice_goal,
    push_fold_alternative, threat_safety,
)
from backend.puzzle.lesson_quality import (
    CUTS, actor_menu_fit, actor_screen, calc_rel_probs, general_menu, move_key, ranked_unique,
    is_counter_intuitive, raw_percent, screen_topic, select_lesson,
)
from backend.analysis.public_rollout import PublicRun
from backend.ai.satori_state import TurnCounter
from backend.ai.satori_actions import copy_payload, decode_screen_actions
from backend.ai.satori_scoring import build_table_danger
from backend.engine.seat_history import public_history
from backend.engine.board_utils import rule_snapshot
from backend.analysis.rollout_driver import actor_lane, advance_tables, option_key, table_actions, step_table
from backend.teaching.radar import build_teaching_axes
from backend.ai.satori_engine import (
    grade_q,
    SatoriModel,
    TILE_CN,
    mjai_to_deaka,
    tile136_to_mjai,
)


PrefetchKey = Tuple[str, int, str]


class PuzzleSuperseded(RuntimeError):
    """A newer foreground request owns the generation lane."""

    def __init__(self):
        super().__init__("puzzle request superseded")


@dataclass
class _Generation:
    promoted: threading.Event = field(default_factory=threading.Event)
    request_epoch: Optional[int] = None
    first: bool = False
    claimed: Optional[dict] = None
    exhausted: bool = False


@dataclass
class Job:
    run: PublicRun
    first: dict
    other: dict
    stop: threading.Event = field(default_factory=threading.Event)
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
    """Keep static puzzles ready. Only a displayed puzzle requests a public run."""

    READY_PER_KEY = 2
    READY_LIMIT = 24
    DEFAULT_KEY = ("all", 4, "gold")
    MAX_BATCHES = 8
    SCORE_GROUP = 4
    NO_LESSON = "未能生成足够有效选项的题目，请重试"
    POOL_CAP = 40
    ANALYSIS_CACHE_LIMIT = 20
    SCENARIO_CN = TOPIC_NAMES
    SCENARIO_KEYS = tuple(TOPIC_NAMES)

    def __init__(self):
        self.lock = threading.Lock()
        self.model = SatoriModel.get()
        self.pool: Dict[str, List[dict]] = {k: [] for k in self.SCENARIO_KEYS}

        self._batch_rounds = self.model.hw_profile["batch_rounds"]
        self._worker_cv = threading.Condition()
        # One actor lane. Serialize misses, but allow ready hits during inference.
        self._request_lock = threading.Lock()
        self._request_epoch = 0
        self._inflight: Dict[PrefetchKey, _Generation] = {}
        self._worker_started = False
        self._pause_bg = 0
        self._foreground_epoch = 0
        self._jobs: dict[str, Job] = {}
        self._prefetch_clients = None  # Until the first explicit toggle, retain startup prefetch.
        self._prefetch_after = 0.
        self._prefetch_active = False
        self._prefetch_target: Optional[PrefetchKey] = None
        self._first_target: Optional[PrefetchKey] = None
        self._ready = OrderedDict()
        self._retry = {}
        self._job_metas: Dict[str, dict] = {}
        self._recent_seeds = deque(maxlen=60)

    def start_worker(self):
        with self._worker_cv:
            if self._worker_started:
                return
            t = threading.Thread(target=self._worker_loop, name="puzzle-intent-worker", daemon=True)
            t.start()
            self._worker_started = True

    @staticmethod
    def _public_actions(options):
        keys = ("action_idx", "action_id", "native_mjai", "mjai_type", "pai", "consumed")
        counts = ("shanten", "ukeire", "ukeire_kinds")
        return [{**{k: copy_payload(o.get(k)) for k in keys}, **{k: o[k] for k in counts if k in o}}
                for o in options]

    def _store_job_meta(self, puzzle_id: str, job_meta: dict):
        # Retain only the detached fields used by public_inputs, never the
        # published option trees or their mutable native actions.
        record = dict(kyoku_events=copy_payload(job_meta["kyoku_events"]),
                      pov_seat=job_meta["pov_seat"],
                      all_legal=self._public_actions(job_meta["all_legal"]),
                      ranked_keys=tuple(option_key(row) for row in job_meta.get("ranked") or ()))
        with self.lock:
            self._job_metas[puzzle_id] = record
            if len(self._job_metas) > self.ANALYSIS_CACHE_LIMIT:
                del self._job_metas[next(iter(self._job_metas))]

    def public_inputs(self, puzzle_id):
        with self.lock:
            meta = self._job_metas.get(puzzle_id)
            if not meta:
                raise ValueError("这道题的模拟数据已过期，请重新打开题目")
            seat = meta["pov_seat"]
            actions = self._public_actions(meta["all_legal"])
            # Displayed contrasts can differ from policy ranks. Keep every free
            # action addressable by its native ID after the displayed pair.
            order = {key: i for i, key in enumerate(meta.get("ranked_keys", ()))}
            actions.sort(key=lambda row: order.get(option_key(row), len(order)))
            return copy_payload(public_history(meta["kyoku_events"], seat)), seat, actions

    def start_analysis(self, events, seat, options, n, other_idx=None, other_id=None):
        if n != 500 or len(options) < 2:
            raise ValueError("500盘推演需要两个不同的候选动作")
        other = self._select(options, other_idx, other_id)
        self.start_worker()
        job_id = uuid.uuid4().hex
        job = Job(PublicRun(events, seat, n, self.model), options[0], other)
        with self._worker_cv:
            if len(self._jobs) >= self.ANALYSIS_CACHE_LIMIT:
                old = next((k for k, v in self._jobs.items()
                            if v.status != "computing"), None)
                if old is None:
                    raise ValueError("模拟任务已满")
                del self._jobs[old]
            self._jobs[job_id] = job
            self._worker_cv.notify_all()
        return {"job_id": job_id, "model_tag": self.model.tag}

    @staticmethod
    def _select(options, idx, action_id=None):
        if idx is None and action_id is None:
            return options[1]
        matches = [o for o in options[1:] if (idx is None or o["action_idx"] == idx)
                   and (action_id is None or o.get("action_id") == action_id)]
        if len(matches) != 1:
            raise ValueError("模拟选项不匹配")
        return matches[0]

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
                return dict(job_id=job_id, status=job.status, completed=job.run.completed, n=job.run.n,
                            model_tag=self.model.tag)
            return dict(job.result, job_id=job_id, status=job.status, model_tag=self.model.tag)

    @contextmanager
    def pause_background(self, request_key=None, request_epoch=None):
        """Signal even a request that finishes between two prefetch ticks."""
        with self._worker_cv:
            if request_epoch is not None and request_epoch != self._request_epoch:
                raise PuzzleSuperseded()
            task = self._inflight.get(request_key)
            if request_key is not None:
                self._first_target = None
                self._prefetch_target = request_key
                if task is not None:
                    task.request_epoch = self._request_epoch
                    task.promoted.set()
            self._pause_bg += 1
            self._foreground_epoch += 1
            self._worker_cv.notify_all()
        try:
            yield task
        finally:
            with self._worker_cv:
                self._prefetch_after = time.monotonic() + .15
                self._pause_bg -= 1
                self._worker_cv.notify_all()

    def _pending(self):
        return next((j for j in self._jobs.values() if j.status == "computing"), None)

    @property
    def _prefetch_enabled(self):
        if self._prefetch_clients is None:
            return True
        now = time.monotonic()
        return any(expiry > now for expiry in self._prefetch_clients.values())

    def _begin_generation(self, key, *, first=False):
        # All publication and ownership changes happen under _worker_cv.
        self._prefetch_active = True
        task = self._inflight[key] = _Generation(first=first)
        return task

    def _finish_generation(self, key, puzzle):
        with self._worker_cv:
            task = self._inflight.pop(key)
            try:
                if task.promoted.is_set() and task.request_epoch != self._request_epoch:
                    return
                if puzzle is not None:
                    if self._first_target == key:
                        self._first_target = None
                    if task.promoted.is_set():
                        task.claimed = puzzle
                    else:
                        self._enqueue(key, puzzle)
                    self._retry.pop(key, None)
            finally:
                self._prefetch_active = False
                self._worker_cv.notify_all()

    def warmup(self):
        """One normal actor batch captures the default 96-seat graph on CUDA."""
        with self._worker_cv:
            if (self._prefetch_active or self._prefetch_target
                    or self._pause_bg or self._worker_started or self._ready.get(self.DEFAULT_KEY)):
                return
            task = self._begin_generation(self.DEFAULT_KEY, first=True)
            epoch = self._foreground_epoch

        def cancelled():
            with self._worker_cv:
                if task.promoted.is_set():
                    return task.request_epoch != self._request_epoch
                target = self._first_target or self._prefetch_target
                return bool(epoch != self._foreground_epoch or self._pause_bg or self._pending()
                            or (target and target != self.DEFAULT_KEY))

        built = None
        try:
            stage, count, level = self.DEFAULT_KEY
            built = self._build_one_puzzle(stage, count, cancelled, level, max_batches=1,
                                           generation=task)
        except InterruptedError:
            pass
        finally:
            self._finish_generation(self.DEFAULT_KEY, built[0] if built else None)

    def request_first(self, stage=None, num_choices=None, level=None):
        """One live puzzle for the opening play screen, independent of tab leases."""
        room = LEVEL_ALIASES.get(level, level) if level is not None else self.DEFAULT_KEY[2]
        if room not in LEVELS:
            raise ValueError("未知的训练场")
        count = self.DEFAULT_KEY[1] if num_choices is None else self._normalize_num_choices(num_choices)
        key = (self._normalize_stage(stage), count, room)
        with self._worker_cv:
            # A late startup hint must not override a subsequent puzzle request.
            if ((self._pause_bg and self._prefetch_target)
                    or (self._prefetch_clients and self._prefetch_enabled)):
                return
            self._first_target = None if self._ready.get(key) else key
            if self._first_target:
                self.start_worker()
            self._worker_cv.notify_all()

    def set_prefetch(self, enabled, client_id=None, *, stage=None, num_choices=None, level=None):
        with self._worker_cv:
            old_stage, old_count, old_level = self._prefetch_target or self.DEFAULT_KEY
            room = old_level if level is None else LEVEL_ALIASES.get(level, level)
            if room not in LEVELS:
                raise ValueError("未知的训练场")
            now = time.monotonic()
            self._prefetch_clients = {key: end for key, end in (self._prefetch_clients or {}).items()
                                      if end > now}
            if enabled:
                self._prefetch_clients[client_id] = now + 75 if client_id else float("inf")
            else:
                self._prefetch_clients.pop(client_id, None)
            self._prefetch_after = time.monotonic() + .15
            if enabled:
                self._first_target = None
                self._prefetch_target = (
                    old_stage if stage is None else self._normalize_stage(stage),
                    old_count if num_choices is None else self._normalize_num_choices(num_choices),
                    room,
                )
                self.start_worker()
            self._worker_cv.notify_all()

    def _enqueue(self, key, puzzle):
        # Keep the compact public record alive even after display history rotates.
        with self.lock:
            meta = self._job_metas.get(puzzle["puzzle_id"])
        queue = self._ready.setdefault(key, deque(maxlen=self.READY_PER_KEY))
        queue.append((puzzle, meta))
        self._ready.move_to_end(key)
        while sum(map(len, self._ready.values())) > self.READY_LIMIT:
            self._ready.popitem(last=False)

    def _dequeue(self, key):
        queue = self._ready.get(key)
        if not queue:
            return None
        puzzle, meta = queue.popleft()
        if queue:
            self._ready.move_to_end(key)
        else:
            del self._ready[key]
        if meta is not None:
            with self.lock:
                pid = puzzle["puzzle_id"]
                self._job_metas.pop(pid, None)
                self._job_metas[pid] = meta
                if len(self._job_metas) > self.ANALYSIS_CACHE_LIMIT:
                    del self._job_metas[next(iter(self._job_metas))]
        return puzzle

    def _worker_loop(self):
        while True:
            with self._worker_cv:
                while True:
                    if self._prefetch_active:
                        self._worker_cv.wait()
                        continue
                    job = self._pending()
                    first = self._first_target
                    target = first or self._prefetch_target
                    if not self._pause_bg and job:
                        break
                    delay = None
                    if not self._pause_bg and target and (first or self._prefetch_enabled):
                        now = time.monotonic()
                        key = target
                        if len(self._ready.get(key, ())) < (1 if first else self.READY_PER_KEY):
                            retry_at = self._retry.get(key, (0, 0))[1]
                            delay = max(self._prefetch_after, retry_at) - now
                            if delay <= 0:
                                break
                    self._worker_cv.wait(delay)
                if not job:
                    task = self._begin_generation(key, first=bool(first))
                epoch = self._foreground_epoch
            if job:
                try:
                    result = job.run.compute(job.first, job.other, job.stop.is_set)
                    with self._worker_cv:
                        job.result = result
                        job.status = "ready"
                        self._worker_cv.notify_all()
                except InterruptedError:
                    continue
                except Exception as exc:
                    with self._worker_cv:
                        job.result = {"detail": str(exc)}
                        job.status = "error"
                        self._worker_cv.notify_all()
                finally:
                    with self._worker_cv:
                        self._prefetch_after = time.monotonic() + .15
                continue

            def cancelled():
                with self._worker_cv:
                    if task.promoted.is_set():
                        return task.request_epoch != self._request_epoch
                    return bool(epoch != self._foreground_epoch
                                or not (self._first_target or self._prefetch_enabled)
                                or self._pause_bg or self._pending()
                                or target != (self._first_target or self._prefetch_target))

            built = None
            try:
                built = self._build_one_puzzle(key[0], key[1], cancelled, key[2],
                                               generation=task)
                with self._worker_cv:
                    if not built and not cancelled():
                        raise RuntimeError("预取未生成题目")
            except InterruptedError:
                continue
            except Exception as exc:
                with self._worker_cv:
                    if self._first_target == key:
                        self._first_target = None
                    failures = min(6, self._retry.get(key, (0, 0))[0] + 1)
                    self._retry[key] = failures, time.monotonic() + 2 ** (failures - 1)
                print(f"[Satori] 预取题面失败 {exc}", flush=True)
            finally:
                self._finish_generation(key, built[0] if built else None)

    @classmethod
    def _normalize_stage(cls, stage: str) -> str:
        s = TOPIC_ALIASES.get(stage, stage)
        return s if s in cls.SCENARIO_CN else "all"

    @staticmethod
    def _classify_scenarios(
        env,
        all_cands: List[dict],
        board: dict,
    ) -> Tuple[str, List[str], int]:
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
        shanten = int(riichienv.calculate_shanten(hand_to_136(hand)))
        if (
            threats
            and not is_call
            and not declared[0]
            and len(hand) % 3 == 2
            and "dahai" in mtypes
        ):
            pressure = "defense"

        is_placement = int(env.round_wind) == 1 and int(env.kyoku_idx) in (2, 3)
        is_eff = mtypes == {"dahai"} and not threats and not declared[0]

        tags: List[str] = ["all"]
        if is_call:
            tags.append("call")
        if is_riichi:
            tags.append("riichi")
        if pressure:
            tags.append(pressure)
            if 0 <= shanten <= 2 and push_fold_alternative(board, all_cands, threats):
                tags.append("push_fold")
        if is_placement:
            tags.append("placement")
        if is_eff:
            tags.append("efficiency")
        if (is_eff or is_riichi) and not threats:
            tags.append("speed_value")

        if is_call:
            primary = "call"
        elif is_riichi:
            primary = "riichi"
        elif pressure:
            primary = pressure
        elif is_placement:
            primary = "placement"
        else:
            primary = "efficiency" if is_eff else "all"
        return primary, tags, shanten

    calc_rel_probs = staticmethod(calc_rel_probs)

    @staticmethod
    def _normalize_num_choices(n: int) -> int:
        n_int = int(n)
        if n_int == 0 or n_int >= 6:
            return 0  # 实战自选 (free discard/action)
        return 4 if n_int >= 4 else 2

    @staticmethod
    def _sample_kyoku_init(target_scenario: Optional[str] = None) -> dict:
        """Sample realistic Hanchan round conditions; sample South 3 or 4 for placement."""
        placement = TOPIC_ALIASES.get(target_scenario, target_scenario) == "placement"
        r = None if placement else random.random()
        honba = random.choices([0, 1, 2], weights=[68, 24, 8])[0]
        kyotaku = random.choices([0, 1, 2], weights=[76, 18, 6])[0]
        total = 100000 - kyotaku * 1000

        if placement:
            # Split the available points before setting both rank gaps.
            upper = random.randrange(30000, 36001, 100)
            lower = total // 2 - upper
            top = random.randrange(1000, 3001, 100)
            bottom = random.randrange(1000, 3001, 100)
            scores = [upper + top, upper - top, lower + bottom, lower - bottom]
            random.shuffle(scores)
            return {"round_wind": 1, "oya": random.choice((2, 3)), "scores": scores,
                    "honba": honba, "kyotaku": kyotaku}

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
        "all": range(4, 16), "efficiency": range(4, 11), "speed_value": range(5, 13),
        "call": range(4, 14), "riichi": range(5, 16), "push_fold": range(6, 16),
        "defense": range(6, 17), "placement": range(5, 15),
    }
    SCENARIO_SHANTEN = {
        "all": (0, 3), "efficiency": (1, 3), "speed_value": (0, 2),
        "push_fold": (0, 2), "placement": (0, 3), "riichi": (0, 0),
    }

    @classmethod
    def _in_window(cls, topic, turn, shanten):
        topic = TOPIC_ALIASES.get(topic, topic)
        bounds = cls.SCENARIO_SHANTEN.get(topic)
        return turn in cls.SCENARIO_TURN_POOL[topic] and (
            bounds is None or shanten is not None and bounds[0] <= shanten <= bounds[1])

    @classmethod
    def _eligible_topics(cls, stage, level, item, num_choices):
        topic = TOPIC_ALIASES.get(stage, stage)
        if not cls._in_window(topic, item["turn"], item.get("shanten")):
            return
        if topic == "all":
            if general_menu(ranked_unique(item["valid_cands"]), num_choices):
                yield topic
            return
        tags = item.get("tags") or [item["stage"]]
        if topic not in tags:
            return
        cuts = {key for key in map(move_key, item["valid_cands"]) if key[0] in CUTS}
        if topic not in ("riichi", "call") and len(cuts) < (num_choices or 4):
            return
        if topic == "placement" and not item["board"].get("round_label", "").startswith(("南3", "南三", "南4", "南四")):
            return
        yield topic

    @classmethod
    def _sample_target_turn(cls, stage: str) -> int:
        return random.choice(cls.SCENARIO_TURN_POOL.get(stage, [6, 7, 8, 9, 10, 11]))

    @staticmethod
    def _deal_round(game_mode, init_st):
        seed = random.randint(1, 2147483647)
        env = riichienv.RiichiEnv(game_mode=game_mode, seed=seed)
        return seed, env, env.reset(**init_st)

    def _rollout_batch_rounds(
        self,
        target_stage: Optional[str] = None,
        n_rounds: Optional[int] = None,
        min_turn: int = 0,
        cancel_check: Optional[Callable[[], bool]] = None,
        *,
        level: str = "gold",
        num_choices: int = 4,
        target_turn: Optional[int] = None,
        on_tick: Optional[Callable[[list], bool]] = None,
    ) -> List[tuple]:
        """Keep directed and incidental snapshots on separate budgets."""
        topic = TOPIC_ALIASES.get(target_stage, target_stage) or "all"
        turns = self.SCENARIO_TURN_POOL[topic]
        pressure_topic = topic in ("defense", "push_fold")
        needs_discard = topic not in ("all", "call")
        if n_rounds is None:
            n_rounds = self._batch_rounds
        game_mode = "4p-red-half"
        rounds = []
        for _ in range(n_rounds):
            if cancel_check and cancel_check():
                return []
            init_st = self._sample_kyoku_init(topic)
            seed, env, obs_map = self._deal_round(game_mode, init_st)
            rounds.append({
                "seed": seed, "target_turn": self._sample_target_turn(topic), "hits": 0,
                "shared": set(),
                "init_state": init_st,
                "env": env,
                "obs_map": obs_map,
                "turn_counts": [TurnCounter() for _ in range(4)],
                "cursor": 0, "pending": {}, "rngs": [Random(seed*4+p) for p in range(4)],
                "init_round_key": (int(env.round_wind), int(env.kyoku_idx), int(env.honba)),
                "replay_steps": [],
                "done": False,
            })
            if topic == "riichi":
                rounds[-1]["closed_seats"] = set(range(4))

        collected, shared = [], []
        near_seeds = set()
        # Keep several independent decisions per seed. The saved environment
        # must stay at the original frame while the live table advances.
        # Cancelling inside the native pipeline destroys its captured graph.
        # Interrupt the queue wait, then yield at tick boundaries with the graph intact.
        waiting = True
        def cancel_wait():
            return waiting and cancel_check()

        with actor_lane(self.model, cancel_wait if cancel_check else None) as lane:
            waiting = False
            rounds = rounds[:lane.size // 4]
            difficulty = ["konten_max"] * 4
            for tick in range(115):
                if cancel_check and cancel_check():
                    return shared + collected
                if all(r["done"] for r in rounds):
                    break
                try:
                    menus = advance_tables(lane, rounds)
                except InterruptedError:
                    if cancel_check and cancel_check():
                        return shared + collected
                    raise
                steps = []
                for ri, r in enumerate(rounds):
                    if cancel_check and cancel_check():
                        return shared + collected
                    if r["done"]:
                        continue
                    env = r["env"]
                    earliest = max(min_turn, turns[0], r["target_turn"] - 1)
                    # Passing a rare menu can close the hand or open it permanently.
                    if topic in ("riichi", "call", "push_fold") and r["hits"] < 2:
                        earliest = max(min_turn, turns[0])
                    seat_turns = [counter.turn for counter in r["turn_counts"]]
                    snapshot = None
                    for p in r["obs_map"]:
                        if cancel_check and cancel_check():
                            return shared + collected
                        if p in r["pending"]:
                            continue
                        turn = max(1, seat_turns[p])
                        if not max(4, min_turn) <= turn <= turns[-1]:
                            continue
                        menu = menus[4*ri+p]
                        if len(menu) < 2 or menu[0]["idx"] == 43:
                            continue
                        slots = {a["idx"] for a in menu}
                        cut = min(slots) < 37
                        reach = max(slots) >= 100
                        call = 45 in slots
                        pressure = any(env.riichi_declared) or any(len(m) >= 2 for m in env.melds)
                        directed = (turn >= earliest and (topic != "call" or call)
                                    and (topic != "riichi" or reach) and (not needs_discard or cut)
                                    and (not pressure_topic or pressure))
                        screen, room = topic, level
                        if topic == "all" and not directed:
                            continue
                        if not directed:
                            # At most one extra snapshot per family per table.
                            # Avoid reconstructing ordinary discard boards every tick.
                            if reach and cut and 5 <= turn <= 15:
                                screen, room = "riichi", "gold"
                            elif call and turn <= 13:
                                screen, room = "call", "gold"
                            elif cut and pressure and turn >= 6:
                                screen, room = "defense", "silver"
                            elif cut and r["init_round_key"][:2] in ((1, 2), (1, 3)) and 5 <= turn <= 14:
                                screen, room = "placement", "throne"
                            elif cut and not pressure and 4 <= turn <= 10:
                                screen, room = "efficiency", "gold"
                            else:
                                continue
                            if screen == topic or screen in r["shared"]:
                                continue
                        decoded = decode_screen_actions(menu)
                        all_cands, potential = actor_screen(decoded, topic=screen, level=room)
                        if not all_cands:
                            continue
                        if screen == "all":
                            if not general_menu(all_cands, num_choices):
                                continue
                            # Favor close Actor menus early, then let Outcome decide.
                            if turn < r["target_turn"] + 2 and potential < .78:
                                continue
                        if snapshot is None:
                            log = r["tick_log"] if "tick_log" in r else env.mjai_log
                            kyoku_slice = log[find_last_kyoku_start(log):]
                            snapshot = reconstruct_kyoku_state(kyoku_slice)
                        board = rotate_kyoku_state(snapshot, p)
                        board["turn"] = turn
                        if screen == "all":
                            shanten = int(riichienv.calculate_shanten(hand_to_136(board["human_hand"])))
                            if not self._in_window("all", turn, shanten):
                                continue
                            primary_st, tags, cached_rules = "all", ["all"], {}
                        else:
                            primary_st, tags, shanten = self._classify_scenarios(env, all_cands, board)
                            if not directed and screen == "defense":
                                screen = next((t for t in ("push_fold", "defense")
                                               if t in tags and self._in_window(t, turn, shanten)), "defense")
                            if screen not in tags or not self._in_window(screen, turn, shanten):
                                continue
                            screened = screen_topic(screen, board, all_cands[0], all_cands, potential)
                            if screened is None:
                                continue
                            potential, cached_rules = screened
                        snap = {
                            "stage": primary_st, "screened_for": screen, "potential": potential,
                            "screened_level": room,
                            "tags": tags, "turn": turn, "shanten": shanten, "rule_cache": cached_rules,
                            "target_turn": r["target_turn"],
                            "board": board, "valid_cands": copy_payload(all_cands),
                            "env_snap": env.clone(), "kyoku_events": kyoku_slice, "pov_seat": p,
                            "replay": {
                                "seed": r["seed"], "game_mode": game_mode,
                                "difficulties": ["saint", "saint", "saint"],
                                "pov_seat": p, "init_state": r["init_state"],
                                "steps": list(r["replay_steps"]),
                            },
                        }
                        if not directed:
                            r["shared"].add("defense" if screen == "push_fold" else screen)
                            shared.append((tags, snap))
                            continue
                        collected.append((tags, snap))
                        if target_turn is not None and abs(turn - target_turn) <= 2:
                            near_seeds.add(r["seed"])
                        r["hits"] += 1
                        if r["hits"] >= 3:
                            r["done"] = True
                            break
                    if min(seat_turns) > turns[-1]:
                        r["done"] = True
                    if topic == "riichi" and all(seat_turns[p] > turns[-1] for p in r["closed_seats"]):
                        r["done"] = True
                    if not r["done"]:
                        steps.append((r, table_actions(r, menus, ri, difficulty)))

                # Menus are on the host and every table has finished screening.
                # Outcome uses a fresh sequence, never the actor's live KV cache.
                if on_tick and on_tick(collected):
                    return shared + collected
                if len(collected) >= 2 * SAMPLE_SIZE and len(near_seeds) >= SAMPLE_SIZE:
                    break
                if cancel_check and cancel_check():
                    return shared + collected
                for r, acts in steps:
                    r["replay_steps"].append({str(p): find_legal_idx(r["obs_map"][p], act)
                                              for p, act in acts.items()})
                list(self.model._encode_pool.map(step_table, steps))
                for r, _ in steps:
                    env = r["env"]
                    r["done"] = (env.done() or bool(env.needs_initialize_next_round)
                                 or (env.round_wind, env.kyoku_idx, env.honba) != r["init_round_key"])

        if len(collected) > self.POOL_CAP:
            # Give late target turns the same chance as early ones. Keep a
            # second frame from a seed only after considering every table.
            random.shuffle(collected)
            if topic == "all":
                collected.sort(key=lambda pair: -pair[1]["potential"])
            else:
                collected.sort(key=lambda pair: abs(pair[1]["turn"] - pair[1]["target_turn"]))
            seen, first, extras = set(), [], []
            for pair in collected:
                seed = self._snap_seed(pair[1])
                (extras if seed in seen else first).append(pair)
                seen.add(seed)
            collected = (first + extras)[:self.POOL_CAP]
        # Insert directed samples last so side captures cannot evict them.
        return shared + collected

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
    ) -> Optional[dict]:
        stage = self._normalize_stage(stage)
        pool = self.pool[stage]
        recent = set(getattr(self, "_recent_seeds", ()))
        eligible = []
        for i, item in enumerate(pool):
            if self._snap_seed(item) in recent or len(item["valid_cands"]) < 2:
                continue
            topics = tuple(self._eligible_topics(stage, level, item, num_choices))
            if not topics:
                continue
            dist = abs(item["turn"] - target_turn) if target_turn is not None else 0
            if max_turn_diff is None or dist <= max_turn_diff:
                if stage == "all":
                    fit = (item["potential"] if item.get("screened_for") == "all"
                           and item.get("screened_level") == level else actor_menu_fit(item["valid_cands"], level))
                    eligible.append((fit, -dist, i))
                else:
                    eligible.append((-dist, item.get("screened_for") in topics, "outcome_rows" in item,
                                     item.get("potential", 0.), i))
        return pool.pop(max(eligible)[-1]) if eligible else None

    @staticmethod
    def _find_matching_candidate(
        all_cands: List[dict],
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
        must_include_id: Optional[int] = None,
    ) -> Optional[dict]:
        if must_include_id is not None:
            found = [c for c in all_cands if c["action_id"] == must_include_id]
            if len(found) != 1:
                raise ValueError("回放动作与原生菜单不一致")
            return found[0]
        rows = [c for c in all_cands if c["idx"] == must_include_idx]
        if len(rows) == 1:
            return rows[0]
        # Old saves have no physical identity. Never guess between tied variants.
        exact = [c for c in (rows or all_cands) if c["label"] == must_include_label]
        return exact[0] if len(exact) == 1 else None

    def _build_options(
        self, cands: List[dict], board: dict, max_q: float, uke_cache: Dict[str, dict],
        vis_counts: List[int], actual_idx: Optional[int] = None,
    ) -> List[dict]:
        options = []
        shapes = {}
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
                **uke,
                **build_teaching_axes(board, c, uke_cache, shapes),
                "native_mjai": c["native_mjai"],
                "p_win": c.get("p_win"),
                "rel_prob": rel_p,
                "raw_prob": raw_percent(c),
                "q_diff": round(c["q"] - max_q, 2),
                "is_best": grade_q(max_q, c["q"], c.get("relative_pt"))[1] == "ok",
                "is_actual": c["action_id"] == actual_idx,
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
        table_danger=None,
        selected=None,
        contrast_action_id=None,
        imported: bool = False,
        must_include_idx: Optional[int] = None,
        must_include_label: Optional[str] = None,
        must_include_id: Optional[int] = None,
    ) -> Tuple[dict, dict]:
        stage = self._normalize_stage(stage)
        is_free = (num_choices == 0)
        top_k = 4 if is_free else num_choices
        cands = selected or lesson_choices(stage, num_choices, board, ranked_unique(all_cands))
        if selected is None and not is_free and top_k >= 4:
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

        actual_cand = self._find_matching_candidate(all_cands, must_include_idx, must_include_label,
                                                    must_include_id)
        actual_idx = actual_cand["action_id"] if actual_cand else None
        cands = ranked_unique(cands, actual=actual_cand)
        max_q = max(c["q"] for c in all_cands)
        vis_counts = count_visible_tiles(board)
        cuts = [dict(kind="discard", tile=c["mjai"].get("pai"))
                for c in all_cands if c["mjai"]["type"] in ("dahai", "reach")]
        uke_cache, previews = discard_maps(board, cuts, vis_counts, shanten, state)
        waits, wait_options, missing = table_waits(board, shanten, waits, previews)
        cue = puzzle_trigger_cue(kyoku_events, pov_seat, board, all_cands)
        all_legal = self._build_options(all_cands, board, max_q, uke_cache, vis_counts, actual_idx)
        by_id = {option["action_id"]: option for option in all_legal}
        ranked = [dict(by_id[c["action_id"]], rank=i, rel_prob=prob,
                       is_contrast=c["action_id"] == contrast_action_id)
                  for i, (c, prob) in enumerate(zip(cands, self.calc_rel_probs(cands)), 1)]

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

        stage_cn = self.SCENARIO_CN.get(stage, "综合演练")
        puzzle_id = uuid.uuid4().hex[:12]

        pz_obj = {
            "puzzle_id": puzzle_id,
            "discard_previews": previews,
            "table_danger": table_danger,
            **({"trigger_cue": cue} if cue else {}),
            "_imported": imported,
            "mode": "free" if is_free else "single",
            "stage": stage,
            "stage_cn": stage_cn,
            "is_counter_intuitive": is_counter_intuitive(board, all_cands, uke_cache),
            "turn": turn,
            "num_choices": 0 if is_free else len(cands),
            "shanten": shanten,
            "waits": waits,
            "wait_options": wait_options,
            "no_yaku_waits": missing,
            "at_furiten": at_furiten,
            "board": board,
            "hidden_hands": extract_hidden_hands(env_snap, pov_seat) if env_snap is not None else {},
            "ron_tiles": compute_ron_tiles(env_snap, pov_seat) if env_snap is not None else [],
            "replay": replay_info,
            "options": ranked,
            "contrast_action_id": contrast_action_id,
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

    def _store_snapshots(self, snapshots):
        with self.lock:
            recent = set(self._recent_seeds)
            for tags, snap in snapshots:
                if self._snap_seed(snap) in recent:
                    continue
                for tag in tags:
                    pool = self.pool[tag]
                    if any(item is snap for item in pool):
                        continue
                    pool.append(snap)
                    del pool[:-self.POOL_CAP]

    def _find_lesson(self, stage, level, num_choices, target_turn, cancel_check, *,
                     fallback=None):
        """Drain matching groups before paying for another simulation."""
        stage = self._normalize_stage(stage)
        while not (cancel_check and cancel_check()):
            shortlist = []
            with self.lock:
                while len(shortlist) < self.SCORE_GROUP:
                    item = self._pop_matching(stage, num_choices, target_turn, level=level)
                    if item is None:
                        break
                    events = item.get("kyoku_events")
                    if events and events[0].get("type") == "start_kyoku":
                        shortlist.append(item)
            if not shortlist:
                return None
            winner = self._score_shortlist(shortlist, stage, level, num_choices, target_turn,
                                           cancel_check, fallback)
            if winner:
                return winner

    def _score_shortlist(self, shortlist, stage, level, num_choices, target_turn,
                         cancel_check, fallback):
        batch_size = self.SCORE_GROUP if getattr(self.model, "is_cuda", False) else 1

        def interrupted():
            if not cancel_check or not cancel_check():
                return False
            self._store_snapshots(([stage], item) for item in shortlist)
            return True

        pending = [item for item in shortlist if "outcome_rows" not in item]
        for start in range(0, len(pending), batch_size):
            if interrupted():
                return None
            group = pending[start:start + batch_size]
            inputs = [(public_history(item["kyoku_events"], item["pov_seat"]), item["pov_seat"])
                      for item in group]
            if interrupted():
                return None
            if batch_size > 1:
                results = self.model.evaluate_puzzle_batch(inputs)
            else:
                results = [self.model.evaluate_history(*inputs[0])]
            for item, result in zip(group, results, strict=True):
                item["outcome_rows"] = result["candidates"] if result else []
                board = item["board"]
                item["table_danger"] = build_table_danger(
                    result, hand_tiles=board.get("human_hand"), board=board)

        strict = []
        for item in shortlist:
            if interrupted():
                return None
            rows = item["outcome_rows"]
            if not rows:
                continue
            distance = 0 if stage == "all" else abs(item["turn"] - target_turn)
            allowed = tuple(self._eligible_topics(stage, level, item, num_choices))
            for relaxed in (False, True):
                if interrupted():
                    return None
                details = {}
                lesson = select_lesson(stage, level, item["board"], rows, num_choices,
                                       rules=item.get("rule_cache"), allowed_topics=allowed,
                                       relaxed=relaxed, details=details, cancel_check=cancel_check)
                if not lesson:
                    continue
                score = details["score"] - .06 * distance
                candidate = (score, item, lesson, details["contrast_action_id"])
                if not relaxed and distance <= 2:
                    strict.append(candidate)
                elif fallback is not None:
                    fallback.append(candidate)
                break

        if interrupted() or not strict:
            return None
        with self.lock:
            winner = self._take_best(strict)
            seed = self._snap_seed(winner[0])
            self.pool[stage].extend(c[1] for c in strict if c[1] is not winner[0]
                                     and (seed is None or self._snap_seed(c[1]) != seed))
            return winner

    def _take_best(self, candidates):
        # Called under self.lock. A seed can occur in several shared buckets.
        _, item, lesson, contrast_id = max(candidates, key=lambda c: c[0])
        item["contrast_action_id"] = contrast_id
        self._purge_seed(self._snap_seed(item))
        return item, lesson

    def _rollout_for_lesson(self, stage, level, num_choices, target_turn, cancel_check,
                            fallback, promoted):
        """Score complete groups at tick boundaries. Drain the tail via the pool."""
        cursor = 0
        pending = []
        evaluated = set()
        winner = None

        def score_tick(collected):
            nonlocal cursor, winner
            if promoted is not None and not promoted.is_set():
                return False
            # Keep the original list for the existing seed/turn diversity checks.
            for _, item in collected[cursor:]:
                cursor += 1
                if (self._snap_seed(item) in self._recent_seeds
                        or not any(self._eligible_topics(stage, level, item, num_choices))):
                    continue
                pending.append(item)
                if len(pending) == self.SCORE_GROUP:
                    winner = self._score_shortlist(pending, stage, level, num_choices,
                                                   target_turn, cancel_check, fallback)
                    evaluated.update(map(id, pending))
                    pending.clear()
                    if winner:
                        return True
            return False

        collected = self._rollout_batch_rounds(
            target_stage=stage, level=level, num_choices=num_choices, n_rounds=self._batch_rounds,
            cancel_check=cancel_check, target_turn=target_turn, on_tick=score_tick,
        )
        # Snapshots are shared by identity across topic pools. Only remove the
        # scored topic; other topics can reuse the same Outcome without inference.
        self._store_snapshots(
            ([t for t in tags if t != stage] if id(item) in evaluated else tags, item)
            for tags, item in collected
        )
        return winner

    def _build_one_puzzle(
        self,
        stage: str,
        num_choices: int,
        cancel_check: Optional[Callable[[], bool]] = None,
        level: str = "gold",
        *,
        max_batches: Optional[int] = None,
        generation: Optional[_Generation] = None,
    ) -> Optional[Tuple[dict, dict]]:
        stage = self._normalize_stage(stage)
        target_turn = self._sample_target_turn(stage)
        fallback = []
        promoted = generation.promoted if generation is not None else None

        def budget():
            if max_batches is None or (promoted is not None and promoted.is_set()):
                return self.MAX_BATCHES
            return max_batches

        def interrupted():
            if not cancel_check or not cancel_check():
                return False
            self._store_snapshots(([stage], c[1]) for c in fallback)
            return True

        attempt = 0
        while True:
            if interrupted():
                return None
            found = self._find_lesson(stage, level, num_choices, target_turn, cancel_check,
                                      fallback=fallback)
            if found:
                break
            if interrupted():
                return None
            if attempt >= min(2, budget()) and fallback:
                with self.lock:
                    viable = [c for c in fallback if self._snap_seed(c[1]) not in self._recent_seeds]
                    if viable:
                        found = self._take_best(viable)
                        break
            if attempt >= budget():
                break
            attempt += 1
            try:
                # Stream the first puzzle even before a click, while retaining
                # background cancellation and the regular warmup budget.
                wait_for_promotion = promoted if generation and not generation.first else None
                found = self._rollout_for_lesson(stage, level, num_choices, target_turn,
                                                 cancel_check, fallback, wait_for_promotion)
            except InterruptedError:
                self._store_snapshots(([stage], c[1]) for c in fallback)
                raise
            if found:
                break
        if not found:
            if generation is not None:
                generation.exhausted = attempt >= self.MAX_BATCHES
            if max_batches is not None:
                return None
            raise RuntimeError(self.NO_LESSON)

        picked, (display_stage, selected) = found
        events = picked["kyoku_events"]
        # Retain the full native legal menu for free play and paired rollouts.
        seat = picked["pov_seat"]
        env_snap = picked.get("env_snap")
        state = rule_snapshot(env_snap, seat) if env_snap is not None else picked.get("state")
        if state is None:
            raise ValueError("题目缺少牌局环境或规则快照")
        if env_snap is not None:
            shanten, waits = compute_hand_shanten_waits(list(env_snap.hands[seat]), state)
        else:
            shanten, waits = picked["shanten"], picked["waits"]
        pz_obj, job_meta = self._finalize_puzzle_obj(
            state=state,
            stage=display_stage, selected=selected, contrast_action_id=picked.get("contrast_action_id"),
            turn=picked["turn"],
            shanten=shanten,
            waits=waits,
            at_furiten=state.at_furiten,
            board=picked["board"],
            all_cands=picked["outcome_rows"],
            table_danger=picked.get("table_danger"),
            num_choices=num_choices,
            env_snap=env_snap,
            kyoku_events=events,
            pov_seat=picked["pov_seat"],
            replay_info=picked["replay"],
        )
        pz_obj["level"] = level
        pz_obj["lesson_topic"] = display_stage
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
        must_include_id: Optional[int] = None,
    ) -> dict:
        """Convert a replay snapshot into a static puzzle."""
        pov = int(pov_seat) % 4
        env, obs_map, states, kyoku_start = replay_env_to_steps(
            seed, game_mode, steps, encode_seat=pov, init_state=init_state
        )
        if env.done() or pov not in obs_map:
            raise ValueError("当前非操作回合，无法转为何切")

        kyoku_slice = list(env.mjai_log[kyoku_start:])
        res = self.model.evaluate_history(public_history(kyoku_slice, pov), pov)
        if not res:
            raise ValueError("缺少可评估的决策历史")
        all_cands = res.get("candidates") or res["top"]
        if len(all_cands) < 2:
            raise ValueError("该回合仅有 1 个合法动作，无需抉择")

        target_k = self._normalize_num_choices(max_choices)

        turn = max(1, int(states[pov].at_turn))
        board = rotate_kyoku_state(reconstruct_kyoku_state(kyoku_slice), pov)
        board["turn"] = turn
        stage, _, _ = self._classify_scenarios(env, all_cands, board)
        sh_pov, waits = compute_hand_shanten_waits(list(env.hands[pov]), states[pov])

        replay_info = {
            "seed": int(seed),
            "game_mode": game_mode,
            "difficulties": difficulties or ["saint", "saint", "saint"],
            "pov_seat": pov,
            "init_state": init_state,
            "steps": list(steps), "actual_id": must_include_id,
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
            env_snap=env,
            kyoku_events=kyoku_slice,
            pov_seat=pov,
            replay_info=replay_info,
            imported=True,
            table_danger=build_table_danger(res, hand_tiles=board["human_hand"], board=board),
            must_include_idx=must_include_idx,
            must_include_label=must_include_label,
            must_include_id=must_include_id,
        )
        return pz_obj

    def get_puzzle(self, stage: str = "all", num_choices: int = 4, level: str = "gold") -> dict:
        level = LEVEL_ALIASES.get(level, level)
        if level not in LEVELS:
            raise ValueError("未知的训练场")
        stage = self._normalize_stage(stage)
        num_choices = self._normalize_num_choices(num_choices)
        key = (stage, num_choices, level)
        with self._worker_cv:
            # Signal the current owner before waiting for the generation lane.
            # Even an immediate ready hit supersedes a slower previous request.
            self._request_epoch += 1
            req_epoch = self._request_epoch
            self._worker_cv.notify_all()
            ready = self._dequeue(key)
            if ready is not None:
                self._first_target = None
                self._prefetch_target = key
                self.start_worker()
                return ready

        def cancelled():
            with self._worker_cv:
                return req_epoch != self._request_epoch

        with self._request_lock, self.pause_background(key, req_epoch) as task:
            with self._worker_cv:
                self._worker_cv.wait_for(lambda: not self._prefetch_active)
                if cancelled():
                    raise PuzzleSuperseded()
                ready = task.claimed if task is not None else None
                if ready is None:
                    ready = self._dequeue(key)
                # A promoted job has already spent the foreground budget.
                if ready is None and task is not None and task.exhausted:
                    raise RuntimeError(self.NO_LESSON)
            if ready is None:
                try:
                    built = self._build_one_puzzle(stage, num_choices, cancel_check=cancelled, level=level)
                except InterruptedError:
                    if cancelled():
                        raise PuzzleSuperseded() from None
                    raise
                if cancelled():
                    raise PuzzleSuperseded()
                if not built:
                    raise RuntimeError(self.NO_LESSON)
                ready = built[0]
        self.start_worker()
        return ready


_bank: Optional[PuzzleBank] = None
_bank_lock = threading.Lock()
_startup_lock = threading.Lock()
_startup_pauses = set()


@contextmanager
def pause_prefetch():
    # A bot can arrive while the warmup thread is still constructing the bank.
    # Register its pause without waiting on the model constructor or creating a bank.
    with ExitStack() as lease:
        with _startup_lock:
            if _bank is None:
                _startup_pauses.add(lease)
            else:
                lease.enter_context(_bank.pause_background())
        try:
            yield
        finally:
            with _startup_lock:
                _startup_pauses.discard(lease)


def get_puzzle_bank() -> PuzzleBank:
    global _bank
    with _bank_lock:
        if _bank is None:
            bank = PuzzleBank()
            with _startup_lock:
                for lease in _startup_pauses:
                    lease.enter_context(bank.pause_background())
                _bank = bank
        return _bank
