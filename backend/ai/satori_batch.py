"""Bounded four-seat actor rollout. A shard owns its rows until the next yield."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import AbstractContextManager, contextmanager
from copy import deepcopy
import os
from threading import Condition, Event, RLock, Timer, get_ident
from weakref import finalize

import numpy as np

from .satori_actions import decode_actions, _slot
from .satori_state import _parse_event
from .rollout_bridge import GraphInputs, project

_GIB = 1 << 30
_GPU_LOCK = RLock()


class _RolloutSlot:
    """One live CUDA rollout allocation, including suspended shard iterators.

    Acquire before taking any model lock. Never close another model's runner
    while holding this condition or the allocator lock.
    """
    def __init__(self):
        self.cv = Condition()
        self.active = self.thread = self.idle = None
        self._timer = None

    def _cancel_timer(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def acquire(self, token, model=None, cancelled=None):
        with self.cv:
            while self.active is not None:
                if self.thread == get_ident():
                    raise RuntimeError("Finish the active CUDA rollout before opening another")
                if cancelled and cancelled():
                    raise InterruptedError("Cancelled queued rollout")
                self.cv.wait(.1)
            if cancelled and cancelled():
                raise InterruptedError("Cancelled before rollout allocation")
            self.active, self.thread = token, get_ident()
            self._cancel_timer()
            owner, self.idle = self.idle, None
            if owner is None:
                return None
            lane, owner._actor_scheduler = owner._actor_scheduler, None
        if owner is model:
            return lane
        try:
            if lane is not None:
                lane.release()
        except BaseException:
            self.finish(token)
            raise
        return None

    def finish(self, token, model=None, lane=None):
        with self.cv:
            if self.active is not token:
                return
            if lane is not None and not lane._closed:
                model._actor_scheduler = lane
                self.idle = model
                # A cancelled callback may already be waiting for this lock.
                timer = Timer(60., lambda: self.evict(model, timer))
                timer.daemon = True
                self._timer = timer
                timer.start()
            self.active = self.thread = None
            self.cv.notify_all()

    def forget(self, model, lane):
        with self.cv:
            if self.idle is model and model._actor_scheduler is lane:
                self._cancel_timer()
                model._actor_scheduler = self.idle = None

    def evict(self, model, timer=None):
        token = object()
        with self.cv:
            if self.idle is not model or (timer is not None and timer is not self._timer):
                return False
            self._cancel_timer()
            self.active, self.thread = token, get_ident()
            lane, model._actor_scheduler = model._actor_scheduler, None
            self.idle = None
        try:
            lane.release()
            return True
        finally:
            self.finish(token)


GPU_ROLLOUT_SLOT = _RolloutSlot()


def _sequence_batches(rows, frame_limit=960):
    """Keep full histories intact. Charge every right-padded frame to the budget."""
    batch, longest = [], 0
    for row in rows:
        length = len(row[1])
        if batch and (len(batch) >= 12 or max(length, longest) * (len(batch) + 1) > frame_limit):
            yield batch
            batch, longest = [], 0
        batch.append(row)
        longest = max(longest, length)
    if batch:
        yield batch


@contextmanager
def _budget(cuda):
    if not cuda:
        yield
        return
    import torch
    # The allocator limit is process-wide. Never raise a pre-existing tighter limit.
    with _GPU_LOCK:
        mem = torch.cuda.memory
        old = mem.get_per_process_memory_fraction()
        total = torch.cuda.get_device_properties(torch.cuda.current_device()).total_memory
        limit = min(old, 4.5 * _GIB / total)  # leave 0.5 GiB for context within 5 GiB ceiling
        cap = int(limit * total)
        if mem.memory_allocated() > cap:
            raise MemoryError("Insufficient Satori rollout GPU budget")
        if mem.memory_reserved() > cap:
            mem.empty_cache()
        mem.set_per_process_memory_fraction(limit)
        try:
            yield
        finally:
            mem.set_per_process_memory_fraction(old)


def _events(row):
    if row is None:
        return ()
    return (row,) if isinstance(row, (dict, str)) else tuple(row)


class CudaBatchRunner:
    """Protect direct facade allocations as well as scheduler-owned runners."""
    def __init__(self, runner):
        self._runner = runner
        self._lease = None

    def __getattr__(self, name):
        return getattr(self._runner, name)

    @staticmethod
    def _release(runner, token):
        try:
            runner.close()
            import torch
            torch.cuda.empty_cache()
        finally:
            GPU_ROLLOUT_SLOT.finish(token)

    def _claim(self):
        if self._lease is None:
            token = object()
            GPU_ROLLOUT_SLOT.acquire(token)
            self._lease = finalize(self, self._release, self._runner, token)

    def alloc(self, n=None):
        self._claim()
        try:
            with _budget(True):
                self._runner.alloc(n)
            return self
        except BaseException:
            self.close()
            raise

    def iter_batches(self, seats, *, group_size=4, root=None):
        batches = self._runner.iter_batches(seats, group_size=group_size, root=root)
        self._claim()
        try:
            while True:
                with _budget(True):
                    shard = next(batches, None)
                if shard is None:
                    break
                yield shard
                if self._lease is None:
                    raise InterruptedError("Closed batch runner")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._lease is not None:
            self._lease()
            self._lease = None


class RolloutScheduler(AbstractContextManager):
    """Iterate fork_world(prefix, worlds) or iter_batches(seats). Supply local
    rows in table-major order to advance(), with None for idle seats. Each row
    is one MJAI event or a sequence. The returned menu choice is owned by caller.
    Use a context manager so early loop exits release the native resources.
    """
    def __init__(self, model, max_batch=192, bot=None, use_cuda_graph=True):
        if not 4 <= max_batch <= 192 or max_batch % 4:
            raise ValueError("Expected 4..192 rows in complete tables")
        self.model = model
        self.engine = getattr(model, "engine", model)
        self.bot = bot or self.engine.bot
        self.cuda = self.engine.device == "cuda"
        self.width = max_batch
        self.graph = bool(self.cuda and use_cuda_graph)
        self._lock = getattr(model, "_infer_lock", RLock())
        self._pool = ThreadPoolExecutor(min(16, max(1, (os.cpu_count() or 2) - 2)),
                                        thread_name_prefix="satori-project")
        self._inputs = None
        self._menus = None
        self._requested = None
        self.cancel_check = None
        self._cancel = Event()
        self._runner = self._root = None
        self._projectors = []
        self._closed = False
        self._iterating = False
        self.root_actions = None
        self.size = 0
        if hasattr(model, "_register"):
            model._register(self)

    def _check(self):
        if self._cancel.is_set():
            raise InterruptedError("Satori rollout cancelled")
        if self._closed:
            raise RuntimeError("Closed rollout scheduler")

    def _new(self, n, graph):
        runner = self.engine.create_batch_runner(max_batch=n, bot=self.bot, use_cuda_graph=graph)
        try:
            return runner.alloc(n)
        except BaseException:
            runner.close()
            raise

    def _allocate_shard(self, width):
        """Called under _budget. Reclaim idle segments only at allocation boundaries."""
        if not self.cuda:
            return self._new(width, False)
        import torch
        mem = torch.cuda.memory
        if width == 192 and mem.memory_reserved() > mem.memory_allocated():
            mem.empty_cache()
        # Retry the original graph width after a transient OOM. Leave the except
        # block before reclaiming memory so the failed capture's frames are gone.
        retry = True
        while True:
            self._check()
            try:
                return self._new(width, self.graph and width in (64, 96, 192))
            except (torch.cuda.OutOfMemoryError, MemoryError):
                if width == 4 and not retry:
                    raise
            mem.empty_cache()
            if not retry:
                width = max(4, width // 8 * 4)
            retry = False

    def _project(self, job):
        projector, seat, events, emit, offset = job
        frames = []
        for i, raw in enumerate(events):
            self._check()
            frame = project(projector, raw, seat, emit and i == len(events)-1, buffer_slot=offset+i)
            frames.append((raw["type"] in ("start_game", "start_kyoku"), frame))
        return frames

    def _pipeline(self, runner, rows, previous=None):
        # A projector belongs to exactly one worker at a time. Independent
        # projectors can prepare t+1 while the device consumes t.
        streams = []
        for row in rows:
            events = (_parse_event(e) if isinstance(e, str) else e for e in _events(row))
            streams.append(tuple(e for e in events if e["type"] != "none"))
        depth = max(map(len, streams), default=0)
        futures = []

        # Amortize Future/ctypes scheduling on long prefixes. Two bounded
        # blocks overlap projection and inference without retaining a whole game.
        block = 8

        def project_table(jobs):
            return [(i, self._project(job)) for i, job in jobs]

        def submit(j):
            jobs = []
            for i, events in enumerate(streams):
                if j < len(events):
                    emit = len(events) <= j+block and (self._requested is None or i in self._requested)
                    job = (self._projectors[i], i % 4, events[j:j+block], emit, j % (2 * block))
                    jobs.append((i, job))
            for start in range(0, len(jobs), 4):
                futures.append(self._pool.submit(project_table, jobs[start:start+4]))

        picks = previous
        readbacks, decisions = [], []
        try:
            submit(0)
            for j in range(0, depth, block):
                if self.cancel_check and self.cancel_check():
                    raise InterruptedError('Cancelled rollout')
                projected = [()] * len(rows)
                for future in futures:
                    for i, frames in future.result():
                        projected[i] = frames
                futures.clear()
                submit(j + block)
                picks = self._step(runner, projected, picks, readbacks, decisions,
                                   emit={i for i, s in enumerate(streams) if j < len(s) <= j + block})
            if readbacks:
                # Each row emits only its last event. Different row lengths must
                # not force separate synchronization points for the same tick.
                if self.cuda:
                    import torch
                    values = (readbacks[0] if len(readbacks) == 1 else torch.cat(readbacks)).cpu().numpy()
                else:
                    values = np.concatenate(readbacks)
                for (i, k, move), (z, prob) in zip(decisions, values, strict=True):
                    slot = _slot(move)
                    self._menus[i].append(dict(action_id=k, idx=slot, action_idx=slot, slot=slot,
                                               native_mjai=move, mjai=move, logit=float(z), prob=float(prob)))
                for i, menu in enumerate(self._menus):
                    if menu:
                        menu.sort(key=lambda a: (-a["logit"], a["action_id"]))
                        picks[i] = menu[0]
            return picks
        finally:
            # A projector must never be closed under a running ctypes call.
            wait(futures)

    def _prepare(self, n):
        self._cells = np.empty((n, 39, 72), dtype=np.int16)
        self._masks = np.empty((n, 684), dtype=np.uint8)
        self._active = np.empty(n, dtype=bool)

    def _step(self, runner, projected, previous, readbacks, decisions, emit):
        n = runner.n
        if getattr(self, "_cells", None) is None or len(self._cells) != n:
            self._prepare(n)
        choices = list(previous) if previous is not None else [None] * len(projected)
        for j in range(max(map(len, projected), default=0)):
            self._check()
            self._cells.fill(-1)
            self._masks.fill(0)
            self._masks[:, 683] = 1
            self._active.fill(False)
            menus, reset = {}, []
            for i, frames in enumerate(projected):
                if j >= len(frames):
                    continue
                clear, frame = frames[j]
                if clear:
                    reset.append(i)
                choices[i] = None
                if self._menus is not None:
                    self._menus[i] = []
                if frame is None:
                    continue
                self._cells[i], self._masks[i], self._active[i] = frame.cells, frame.mask, True
                if i in emit and j == len(frames) - 1:
                    menus[i] = {int(k): m for k, m in frame.actions if k < 682}
            graph = self.cuda and runner.graph is not None
            if reset and not graph:
                runner.reset(reset)
            elif reset and not self._active.any():
                if len(reset) == n:
                    runner.cache.position.zero_()
                else:
                    runner.reset(reset)
            if not self._active.any():
                continue
            compact = None
            pairs = [(i, k) for i, menu in menus.items() for k in menu] if self._menus is not None else []
            if graph:
                if self._inputs is None or self._inputs.n != n:
                    self._inputs = GraphInputs(n)
                out, index = self._inputs.run(runner, self._cells, self._masks, self._active, reset, pairs)
            elif not self.cuda and self._menus is not None and not self._active.all():
                # The DLL runner normally clones every idle ring to preserve its
                # clock. Send only active rings for sparse response/late-game ticks.
                active = np.flatnonzero(self._active)
                compact = {int(i): k for k, i in enumerate(active)}
                native = self.engine.model.advance_batch(
                    [runner.rings[i] for i in active], self._cells[active, None],
                    self._masks[active, None], with_outcome=False)
                out = dict(logits=native.logits[:, 0], probabilities=native.probabilities[:, 0])
            else:
                out = runner.step_batch(self._cells, self._masks, need_outcome=False,
                                        active=None if self._active.all() else self._active)
            if not any(menus.values()):
                continue
            if self._menus is not None:
                # Gather only playable logits, copying before the next Graph invocation.
                seats, ids = zip(*pairs)
                if self.cuda:
                    import torch
                    if not graph:
                        index = torch.from_numpy(np.asarray(pairs, dtype=np.int64)).to("cuda").T
                    values = torch.stack([out[k][index[0], index[1]]
                                          for k in ("logits", "probabilities")], 1)
                else:
                    if compact is not None:
                        seats = tuple(compact[i] for i in seats)
                    values = np.stack([out[k][seats, ids] for k in ("logits", "probabilities")], 1)
                readbacks.append(values)
                decisions.extend((i, k, menus[i][k]) for i, k in pairs)
                continue
            # Reduce the borrowed Graph output before another replay overwrites it.
            logits, probs = out["logits"], out["probabilities"]
            if self.cuda:
                import torch
                ids = logits[:, :682].argmax(-1, keepdim=True)
                picked = torch.cat((ids.float(), logits.gather(1, ids), probs.gather(1, ids)), 1)
                picked = picked.cpu().numpy()
            else:
                ids = logits[:, :682].argmax(-1)
                picked = np.column_stack((ids, logits[np.arange(n), ids], probs[np.arange(n), ids]))
            for i, menu in menus.items():
                if not menu:
                    continue
                native, z, prob = picked[i]
                move = menu[int(native)]
                row = dict(action_id=int(native), slot=_slot(move), mjai=move,
                           logit=float(z), prob=float(prob))
                choices[i] = decode_actions({"actions": [row]})[0]
        return choices

    def _drop_views(self):
        for proj in self._projectors:
            proj.close()
        self._projectors.clear()
        self.size = 0

    def _views(self, n):
        self._drop_views()
        for i in range(n):
            self._projectors.append(self.engine.projector(i % 4, self.bot))
        self.size = n

    def begin_job(self, cancelled):
        """Exclusive actor_lane lease. Never reuse private projectors or clocks."""
        with self._lock, _budget(self.cuda):
            self._check()
            self.cancel_check = cancelled
            if self._runner is None:
                self._runner = self._allocate_shard(self.width)
            if self.cuda:
                self._runner.cache.position.zero_()
            else:
                self._runner.reset()
            self._views(self._runner.n)
            self._last = [None] * self.size

    def end_job(self):
        with self._lock:
            self.cancel_check = None
            self._drop_views()
            self._last = []
            if self.cuda and self._runner is not None:
                # Make the lease safe across worker threads and CUDA streams.
                import torch
                torch.cuda.current_stream().synchronize()
                # Return temporary sequence workspaces, never the hot graph.
                if torch.cuda.memory_reserved() - torch.cuda.memory_allocated() > _GIB // 4:
                    torch.cuda.empty_cache()

    def fork_world(self, root_events, branch_count):
        """Only for branches of the SAME full sampled world, never distinct private deals."""
        prefix = tuple(root_events)
        if not prefix:
            raise ValueError("Empty root")
        return self.iter_batches(4 * branch_count, root_events=prefix)

    def iter_batches(self, seats, *, root_events=None):
        if seats <= 0 or seats % 4:
            raise ValueError("Expected whole tables")
        prefix = tuple(root_events or ())
        with self._lock:
            self._check()
            if self._iterating:
                raise RuntimeError("Finish the active shard iteration first")
            self._iterating = True
        try:
            if self.cuda:
                GPU_ROLLOUT_SLOT.acquire(self, cancelled=self._cancel.is_set)
            with self._lock, _budget(self.cuda):
                self._check()
                if prefix:
                    self._root = self._new(4, False)
                    self._views(4)
                    self.root_actions = self._pipeline(self._root, [prefix] * 4)
                    self._drop_views()
                # Fixed width prevents the last shard from destroying a captured graph.
                self._runner = self._allocate_shard(min(seats, self.width))
                width = self._runner.n
                rounded = (seats + width - 1) // width * width
                shards = self._runner.iter_batches(rounded, group_size=4, root=self._root)
            for start in range(0, seats, width):
                with self._lock, _budget(self.cuda):
                    self._check()
                    next(shards)
                    real = range(start, min(start + width, seats))
                    self._views(len(real))
                    if prefix:
                        # The DLL has no projector.clone(). Replay CPU state only.
                        self._restore(prefix)
                    self._last = [deepcopy(self.root_actions[i % 4]) if prefix else None
                                  for i in range(self.size)]
                yield real
        finally:
            with self._lock:
                self._release_shard()
                self._iterating = False

    def _restore(self, prefix):
        def replay(item):
            i, proj = item
            for event in prefix:
                self._check()
                project(proj, event, i % 4, False)
        futures = []
        try:
            for item in enumerate(self._projectors):
                futures.append(self._pool.submit(replay, item))
            for f in futures:
                f.result()
        finally:
            wait(futures)

    def sequence_gaps(self, histories, by_actor):
        """One causal prefix per world and observed seat. No KV or actor state mutations."""
        from contextlib import closing
        import torch

        def project_sites(job):
            world, seat, sites = job
            frames, targets = [], []
            ends = dict(sites)
            with closing(self.engine.projector(seat, self.bot)) as proj:
                for end, raw in enumerate(histories[world][:max(ends)], 1):
                    self._check()
                    frame = project(proj, raw, seat, end in ends)
                    if frame is not None:
                        frames.append(frame)
                    if end in ends:
                        legal = [(k, m) for k, m in frame.actions if k < 682] if frame else []
                        matches = [k for k, m in legal if _slot(m) == ends[end] and not m.get("tsumogiri")]
                        targets.append((len(frames)-1, [k for k, _ in legal], matches))
            return world, frames, targets

        losses = np.zeros(len(histories))
        pending, targets_out = [], []

        def score(batch):
            t = max(len(row[1]) for row in batch)
            cells = torch.empty((len(batch), t, 39, 72), dtype=torch.int16, pin_memory=True)
            mask = torch.empty((len(batch), t, 684), dtype=torch.uint8, pin_memory=True)
            c, m = cells.numpy(), mask.numpy()
            observations = []
            for i, (world, frames, targets) in enumerate(batch):
                for j, frame in enumerate(frames):
                    c[i, j], m[i, j] = frame.cells, frame.mask
                # Initialize only the causal right padding, not the real frames.
                c[i, len(frames):] = -1
                m[i, len(frames):] = 0
                m[i, len(frames):, 683] = 1
                observations.extend((i, j, world, legal, matches) for j, legal, matches in targets if matches)
            if not observations:
                return
            out = self.engine.model.forward_sequence(cells.to("cuda", non_blocking=True),
                                                     mask.to("cuda", non_blocking=True), need_outcome=False)
            # Own just the observed logits until one D2H transfer for the entire pool.
            pending.append(torch.stack([out["logits"][i, j] for i, j, *_ in observations]))
            targets_out.extend(observations)

        # Project independent CPU prefixes outside the shared inference lock.
        # Keep seat-major ordering and the same padded batch boundaries.
        jobs = [(w, seat, sites) for seat, sites in by_actor.items() for w in range(len(histories))]
        with self._lock:
            self._check()
            projected = self._pool.map(project_sites, jobs)
        for batch in _sequence_batches(projected):
            for world, _, targets in batch:
                losses[world] += 4. * sum(not matches for _, _, matches in targets)
            with self._lock, _budget(True), torch.inference_mode():
                self._check()
                work = [batch]
                while work:
                    if self.cancel_check and self.cancel_check():
                        raise InterruptedError("Cancelled world scoring")
                    part = work.pop()
                    try:
                        score(part)
                        continue
                    except torch.cuda.OutOfMemoryError:
                        if len(part) == 1:
                            raise
                    # Unwind failed tensors before retrying. Never split a history.
                    torch.cuda.empty_cache()
                    mid = len(part) // 2
                    work.extend((part[mid:], part[:mid]))
        if pending:
            with self._lock, _budget(True), torch.inference_mode():
                self._check()
                logits = torch.cat(pending).float().cpu().numpy()
            for z, (_, _, world, legal, matches) in zip(logits, targets_out, strict=True):
                losses[world] += min(4., max(0., float(z[legal].max()) - float(z[matches].max())))
        return losses

    def advance_menus(self, rows, requested=None):
        """Actor menus for difficulty sampling and coarse screening, in local seat order."""
        with self._lock:
            self._requested = requested
            self._menus = [[] for _ in range(self.size)]
            try:
                self.advance(rows)
                return self._menus
            finally:
                self._menus = self._requested = None

    def _fork_cuda_tables(self, worlds, branches):
        """Copy disjoint table slices in-place, avoiding one allocation per seat.

        Bundle FTT stores [layer, K/V, row, ...] and one position per row.
        Preserve the captured graph's storage and ignore padded tables.
        """
        cache = self._runner.cache
        used = 4 * worlds * branches
        layout = (worlds, branches, 4)
        kv = cache.kv[:, :, :used].unflatten(2, layout)
        times = cache.position[:used].view(layout)
        kv[:, :, :, 1:].copy_(kv[:, :, :, :1])
        times[:, 1:].copy_(times[:, :1])

    def seed_worlds(self, histories, branches):
        """One four-seat FTT prefix per sampled deal, replicated only within that deal."""
        with self._lock, _budget(self.cuda):
            self._check()
            if not histories or branches < 1 or len(histories) * branches * 4 > self.size:
                raise ValueError("Invalid rollout geometry")
            self._views(self.size)
            self._last = [None] * self.size
            rows = [None] * self.size
            for w, history in enumerate(histories):
                if not history or history[0]["type"] not in ("start_kyoku", "start_game"):
                    raise ValueError("A complete world prefix is required")
                base = w * branches * 4
                rows[base:base+4] = [history] * 4
            menus = self.advance_menus(rows)
            if branches > 1:
                if self.cuda:
                    self._fork_cuda_tables(len(histories), branches)
                # The trusted DLL has no projector clone. Replay only its CPU state.
                jobs = []
                for w, history in enumerate(histories):
                    for seat in range(4):
                        src = w * branches * 4 + seat
                        dst = list(range(src+4, src+4*branches, 4))
                        if not self.cuda:
                            self._runner.clone_from(src, dst)
                        for i in dst:
                            menus[i] = menus[src]
                            self._last[i] = self._last[src]
                            jobs.append((self._projectors[i], seat, history))

                def restore(job):
                    proj, seat, history = job
                    for raw in history:
                        self._check()
                        project(proj, raw, seat, False)
                futures = []
                try:
                    for job in jobs:
                        futures.append(self._pool.submit(restore, job))
                    for future in futures:
                        future.result()
                finally:
                    wait(futures)
            return menus


    def advance(self, rows):
        with self._lock:
            self._check()
            rows = list(rows)
            if not self.size or len(rows) != self.size:
                raise ValueError("One event stream per live seat required")
            try:
                with _budget(self.cuda):
                    self._last = self._pipeline(self._runner, rows, self._last)
                if self._menus is None:
                    return deepcopy(self._last)
            except BaseException:
                self._cancel.set()
                self._release_shard()
                raise

    def _release_shard(self):
        with self._lock:
            self._drop_views()
            allocated = self._runner is not None or self._root is not None
            for runner in (self._runner, self._root):
                if runner is not None:
                    runner.close()
            self._runner = self._root = self.root_actions = None
            self._last = []
            if self.cuda:
                self._inputs = None
                if allocated:
                    import torch
                    torch.cuda.empty_cache()
                GPU_ROLLOUT_SLOT.finish(self)

    def cancel(self):
        self._cancel.set()
        self.release()

    def release(self):
        self._cancel.set()
        with self._lock:
            if not self._closed:
                self._release_shard()
                self._pool.shutdown(wait=True, cancel_futures=True)
                self._inputs = None
                self.engine = None
                self._closed = True
                if self.cuda:
                    GPU_ROLLOUT_SLOT.forget(self.model, self)

    close = release

    def __exit__(self, *exc):
        self.release()
