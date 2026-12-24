"""Satori 3.0 facade. Importing this module never opens the DLL or CUDA."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
import json
import math
import os
import random
from threading import RLock
from weakref import WeakSet

import numpy as np

from .bundle import load_bundle
from .rollout_bridge import project_puzzle_history, puzzle_event_filter
from .satori_live_runner import live_runner
from .satori_identity import DEFAULT_BOT, MODEL_DISPLAY_NAME, MODEL_TAG
from .satori_actions import (
    ACTION_SPACE, TILE_CN, TILE_NAMES_37, action_idx_to_label, action_idx_to_mjai,
    akaize_if_5, decode_actions, match_idx_to_legal, match_mjai_to_legal,
    mjai_to_deaka, mjai_to_label, resolve_actual, resolve_legal,
    riichienv_action_to_satori_idx, tile136_to_mjai, tile_next, tile_prev,
)
from .satori_batch import CudaBatchRunner, GPU_ROLLOUT_SLOT, RolloutScheduler, _budget, _sequence_batches
from .satori_scoring import (
    DISP_TEMP, Q_BAD_MIN, Q_BEST_MAX, decision_loss, display_weight, grade_q,
    normalize_decision, normalize_puzzle_decision,
)
from .satori_state import PlayerState, visible_event

DIFFICULTY_PRESETS = {
    "konten_max": {
        "label": f"魂天·极（{MODEL_DISPLAY_NAME}）", "short": "魂天·极",
        "epsilon": 0.0, "temp": 0.15, "top_p": 1.0, "fast_prob": 0.0,
    },
    "konten": {
        "label": "魂天（轻微弱化）", "short": "魂天",
        "epsilon": 0.55, "temp": 2.50, "top_p": 0.90, "fast_prob": 0.0,
    },
    "saint": {
        "label": "雀圣（中轻弱化）", "short": "雀圣",
        "epsilon": 0.70, "temp": 3.40, "top_p": 0.92, "fast_prob": 0.0,
    },
    "master": {
        "label": "雀豪（中等难度）", "short": "雀豪",
        "epsilon": 0.80, "temp": 4.60, "top_p": 0.94, "fast_prob": 0.25,
    },
    "expert": {
        "label": "雀杰（入门难度）", "short": "雀杰",
        "epsilon": 0.88, "temp": 6.20, "top_p": 0.96, "fast_prob": 0.55,
    },
}
DIFFICULTY_PROFILES = DIFFICULTY_PRESETS


def _last_outcome_arrays(torch, outputs, batch):
    """Gather the last real frame of each padded history, one transfer per dtype."""
    ends = [len(rows) - 1 for _, rows in batch]
    groups = {}
    for key, tensor in outputs.items():
        last = torch.stack([tensor[i, end] for i, end in enumerate(ends)])
        groups.setdefault(last.dtype, []).append((key, last))

    arrays = dict.fromkeys(outputs)
    for group in groups.values():
        if len(group) == 1:
            key, last = group[0]
            arrays[key] = last.cpu().numpy()
            continue
        # Flatten only after gathering. No padding, casting or numeric reduction.
        packed = torch.cat([last.reshape(-1) for _, last in group]).cpu().numpy()
        offset = 0
        for key, last in group:
            end = offset + math.prod(last.shape)
            arrays[key] = packed[offset:end].reshape(last.shape)
            offset = end
    return arrays


def _choose(rows, difficulty, rng):
    profile = DIFFICULTY_PROFILES.get(difficulty, DIFFICULTY_PROFILES["konten_max"])
    if (len(rows) == 1 or rows[0]["slot"] == 43 or not profile["epsilon"]
            or rng.random() >= profile["epsilon"]):
        return rows[0]
    weights = [math.exp((a["logit"] - rows[0]["logit"]) / profile["temp"]) for a in rows]
    cutoff = profile["top_p"] * sum(weights)
    total = 0.
    for i, weight in enumerate(weights):
        total += weight
        if total >= cutoff:
            break
    threshold = rng.random() * total
    for row, weight in zip(rows[:i + 1], weights):
        threshold -= weight
        if threshold <= 0:
            return row
    return rows[i]


class SatoriModel(AbstractContextManager):
    tag = MODEL_TAG
    MAX_BATCH_SIZE = 192
    _instance = None
    _instance_lock = RLock()

    @classmethod
    def get(cls):
        with cls._instance_lock:
            if cls._instance is None or cls._instance._closed:
                cls._instance = cls()
            return cls._instance

    def __init__(self, path=None, device="auto", bot=DEFAULT_BOT):
        self._infer_lock = RLock()
        self._closed = False
        self._clients = WeakSet()
        self._idle_sessions = {}
        self._actor_scheduler = None
        self.engine = load_bundle(path, device=device, bot=bot)
        self.bot, self.device = self.engine.bot, self.engine.device
        self.is_cuda = self.device == "cuda"
        self.device_label = "CUDA BF16" if self.is_cuda else "CPU DLL"
        workers = min(16, max(1, (os.cpu_count() or 2) - 2))
        self.hw_profile = {"batch_rounds": 24 if self.is_cuda else 8,
                           "rollout_chunk_cap": 24 if self.is_cuda else 4,
                           "encode_workers": workers}
        self._encode_pool = ThreadPoolExecutor(workers, thread_name_prefix="satori-encode")

    def _check(self):
        if self._closed:
            raise RuntimeError("Closed Satori model")

    def _register(self, client):
        with self._infer_lock:
            self._check()
            self._clients.add(client)

    def open_live_session(self, seat, bot):
        # PlayerState holds _infer_lock. Keep one spare per seat so a new
        # table can be prepared before committing the swap of the old one.
        self._check()
        session = self._idle_sessions.pop((bot, seat), None)
        if session is not None:
            session.runner.resume()
            return session
        session = self.engine.open_session(seat, bot)
        if self.is_cuda:
            session.runner = live_runner(session.runner)
        return session

    def release_live_session(self, session):
        if (not self._closed and self.is_cuda and hasattr(session.runner, "park")
                and (session.bot, session.seat) not in self._idle_sessions
                and len(self._idle_sessions) < 4):
            session.reset_hand()
            session.hand = -1
            session.runner.park()
            self._idle_sessions[session.bot, session.seat] = session
        else:
            session.close()

    def evaluate_state(self, state, actor, difficulty="konten_max", *, need_outcome=True):
        with self._infer_lock:
            self._check()
            if state.engine is not self.engine or actor != state.seat:
                raise ValueError("Foreign state or seat")
            result = normalize_decision(state.decision(need_outcome))
            if result is None:
                return None
            choice = _choose(result["actions"], difficulty, random)
            result.update(chosen_idx=choice["idx"], chosen_action_id=choice["action_id"],
                          chosen_q=choice["q"], chosen=choice, mjai=choice["mjai"])
            return result

    def evaluate_history(self, events, seat, *, need_outcome=True):
        """A hand snapshot without a real prefix is eligible only for rule-based teaching."""
        if isinstance(events, dict):
            return None
        history = [json.loads(e) if isinstance(e, str) else e for e in (events or ())]
        if not any(e["type"] == "start_kyoku" for e in history):
            return None
        with PlayerState(seat, self) as state:
            state.update_events(history, need_outcome=need_outcome)
            return self.evaluate_state(state, seat, need_outcome=need_outcome)

    def evaluate_puzzle_batch(self, items):
        """Score independent one-hand public prefixes. Only decode their final decisions."""
        items = list(items)
        if not self.is_cuda:
            return [self.evaluate_history(events, seat) for events, seat in items]
        import torch

        def project(item):
            events, seat = item
            if private is None:
                hands = engine._project(events, seat, self.bot)
            else:
                hands = project_puzzle_history(engine, events, seat, self.bot, private)
            if len(hands) != 1 or not hands[0] or hands[0][-1][0] != len(events) - 1:
                return []
            return hands[0]

        results = [None] * len(items)

        def score(batch):
            t = max(len(rows) for _, rows in batch)
            cells = torch.empty((len(batch), t, 39, 72), dtype=torch.int16, pin_memory=True)
            masks = torch.empty((len(batch), t, 684), dtype=torch.uint8, pin_memory=True)
            c, m = cells.numpy(), masks.numpy()
            for i, (_, rows) in enumerate(batch):
                for j, (_, frame) in enumerate(rows):
                    c[i, j], m[i, j] = frame.cells, frame.mask
                c[i, len(rows):] = -1
                m[i, len(rows):] = 0
                m[i, len(rows):, 683] = 1
            out = self.engine.model.forward_sequence(cells.to("cuda", non_blocking=True),
                                                     masks.to("cuda", non_blocking=True), need_outcome=True)
            # Right padding cannot affect earlier causal frames. Never decode padding.
            last = _last_outcome_arrays(torch, out, batch)
            for i, (index, rows) in enumerate(batch):
                final = {k: v[i:i+1] for k, v in last.items()}
                decoded = self.engine._decode_hand(rows[-1:], final, items[index][1], self.bot, 0)
                if decoded:
                    # Only the pinned decoder guarantees a fresh tree per frame.
                    results[index] = (normalize_puzzle_decision(decoded[0], owned=True)
                                      if private is not None else normalize_decision(decoded[0]))

        with self._infer_lock:
            self._check()
            engine = self.engine
            private = puzzle_event_filter(engine)
            projected = enumerate(self._encode_pool.map(project, items))
        for batch in _sequence_batches((pair for pair in projected if pair[1]), frame_limit=256):
            with self._infer_lock, _budget(True):
                self._check()
                try:
                    with torch.inference_mode():
                        score(batch)
                    continue
                except torch.cuda.OutOfMemoryError:
                    pass
                torch.cuda.empty_cache()
                for index, _ in batch:
                    results[index] = self.evaluate_history(*items[index])
        return results

    def evaluate_batch(self, items, cand_filter=None):
        """Collect incremental decisions. For synchronous multi-table steps use RolloutScheduler."""
        results = []
        for item in items:
            result = self.evaluate_state(*item)
            if result and cand_filter is not None:
                q = np.full(ACTION_SPACE, -np.inf, dtype=np.float64)
                prob = np.zeros(ACTION_SPACE, dtype=np.float64)
                for row in result["actions"]:
                    q[row["action_id"]] = row["q"]
                    prob[row["action_id"]] = row["prob"]
                if not cand_filter(q, prob, np.isfinite(q)):
                    result["candidates"] = []
            results.append(result)
        return results

    def evaluate_batch_indices(self, items, *, rngs=None):
        """Return full native action rows. Display slots alone lose discard origin and red calls."""
        items = list(items)
        streams = [random] * len(items) if rngs is None else list(rngs)
        results = []
        with self._infer_lock:
            self._check()
            for (state, actor, difficulty), rng in zip(items, streams, strict=True):
                if state.engine is not self.engine or actor != state.seat:
                    raise ValueError("Foreign state or seat")
                decision = state.decision(False)
                results.append(_choose(decode_actions(decision), difficulty, rng) if decision else None)
        return results

    def review_hanchan(self, events, seats=(0, 1, 2, 3), *, need_outcome=True):
        # The bundled review masks each seat before projection. Keep original event
        # offsets even if an importer emitted explicit pass markers.
        indexed = []
        for i, raw in enumerate(events):
            e = json.loads(raw) if isinstance(raw, str) else raw
            if e["type"] != "none":
                indexed.append((i, e))
        with self._infer_lock:
            self._check()
            reports = self.engine.review_hanchan(
                [e for _, e in indexed], seats=tuple(seats), bot=self.bot, need_outcome=need_outcome)
        # Native reports already own host values. Formatting them needs no GPU lease.
        result = {}
        for seat, analyses in reports.items():
            result[seat] = []
            for raw in analyses:
                decision = normalize_decision(raw)
                meta = decision["metadata"]
                meta["event"] = indexed[meta["event"]][0]
                result[seat].append(decision)
        return result

    def create_batch_runner(self, max_batch=192, *, use_cuda_graph=True):
        with self._infer_lock:
            self._check()
            runner = self.engine.create_batch_runner(
                max_batch=max_batch, bot=self.bot, use_cuda_graph=use_cuda_graph)
            if self.is_cuda and max_batch >= 64:
                runner = CudaBatchRunner(runner)
            self._register(runner)
            return runner

    def release_rollout_cache(self):
        """Drop only an idle graph. An in-flight lease owns its own cleanup."""
        return GPU_ROLLOUT_SLOT.evict(self)

    def close(self):
        with self._infer_lock:
            if self._closed:
                return
            self._closed = True
            for client in list(self._clients):
                client.close()
            self._clients.clear()
            for session in self._idle_sessions.values():
                session.runner.resume()
                session.close()
            self._idle_sessions.clear()
            self._actor_scheduler = None
            if not self.is_cuda:
                self.engine.model.close()
            self.engine = None
        self._encode_pool.shutdown(wait=True, cancel_futures=True)

    def __exit__(self, *exc):
        self.close()
