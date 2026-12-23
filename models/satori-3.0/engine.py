"""Four-player half-game inference. Only the benchmark imports the legacy opponent."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path

import numpy as np

from .protocol import analyze
from ._assets import PROBE, assets

CALLS = {"chi", "pon", "daiminkan", "ankan", "kakan"}


def private(event, seat):
    e = json.loads(event) if isinstance(event, str) else event
    kind = e["type"]
    if kind == "start_game":
        return {"type": kind}
    if kind in ("hora", "ryukyoku", "end_kyoku", "end_game"):
        return {k: e[k] for k in ("type", "actor", "target", "deltas", "reason") if k in e}
    if kind not in CALLS | {"start_kyoku", "dora", "tsumo", "dahai", "reach", "reach_accepted"}:
        raise ValueError(kind)
    out = {k: e[k] for k in ("type", "bakaze", "kyoku", "honba", "kyotaku", "scores",
                             "oya", "dora_marker", "actor", "target", "consumed", "tsumogiri") if k in e}
    if kind == "start_kyoku":
        out["tehais"] = [hand if i == seat else ["?"]*13 for i, hand in enumerate(e["tehais"])]
    if kind in CALLS | {"tsumo", "dahai"} and "pai" in e:
        out["pai"] = "?" if kind == "tsumo" and e["actor"] != seat else e["pai"]
    return out


def _native(out):
    return {key: x for key, x in zip(
        ("logits", "probabilities", "ending_probs", "danger_probs", "value_probs", "temperature"),
        (out.logits, out.probabilities, out.outcome_action_probs, out.outcome_tile_danger,
         out.outcome_value_probs, out.outcome_temperature)) if x is not None}


def _host(outputs):
    return {k: v if isinstance(v, np.ndarray) else v.cpu().numpy() for k, v in outputs.items()}


def _decision(frame):
    return frame is not None and any(i < 682 for i, _ in frame.actions)


class Satori3Engine:
    def __init__(self, bundle_dir, device="auto", bot="B"):
        if device not in ("cuda", "cpu", "dll", "auto"):
            raise ValueError(device)
        if device in ("cuda", "auto"):
            try:
                import torch
            except ImportError:
                if device == "cuda":
                    raise
                device = "cpu"
            else:
                if device == "auto":
                    device = "cuda" if torch.cuda.is_available() else "cpu"
        self.device = "cuda" if device == "cuda" else "cpu"
        bundle = Path(bundle_dir).resolve()
        library, binary, weights, settings = assets(bundle)
        self.weights = weights/"riichi-4p-2613.safetensors"
        self.dll = binary/"libmikiri_c.dll"
        self.config = json.loads((binary/"mikiri.json").read_text(encoding="utf-8"))
        cal = settings/"calibration.json"
        self.calibration = json.loads(cal.read_text(encoding="utf-8")) if cal.exists() else {}
        self.lib = library(self.dll)
        self.bot = self._bot(bot)
        if self.device == "cuda":
            from .ftt import MikiriFTT
            self.model = MikiriFTT(self.weights)
            self.support = self.model.o.value_support
        else:
            self.model = self.lib.load_file(self.weights)
            self.support = self.model.info.value_support

    def _bot(self, bot):
        if bot is None:
            return self.bot
        if bot not in ("A", "B", "C") or bot not in self.config["4"]:
            raise ValueError(bot)
        return bot

    def projector(self, seat, bot=None):
        if seat not in range(4):
            raise ValueError(seat)
        return self.lib.new_projector(players=4, seat=seat, east_only=False, bot=self._bot(bot))

    def open_session(self, seat, bot=None):
        return Session(self, seat, self._bot(bot))

    def create_batch_runner(self, max_batch=192, bot=None, use_cuda_graph=True):
        return BatchRolloutRunner(self, max_batch, self._bot(bot), use_cuda_graph)

    def _project(self, events, seat, bot):
        hands = []
        with closing(self.projector(seat, bot)) as proj:
            for i, raw in enumerate(events):
                event = private(raw, seat)
                if event["type"] == "start_kyoku":
                    hands.append([])
                frame = proj.apply(event)
                if frame is not None:
                    if not hands:
                        raise ValueError("Missing start_kyoku")
                    hands[-1].append((i, frame))
        return hands

    def _decode_hand(self, rows, out, seat, bot, h):
        scoring = self.lib.scoring(4, bot)
        return [analyze(frame, {k: v[j] for k, v in out.items()}, scoring,
                        self.support, self.calibration, seat=seat, hand=h,
                        event=i, bot=bot, device=self.device)
                for j, (i, frame) in enumerate(rows) if _decision(frame)]

    def _review_cpu(self, events, seat, bot, outcome):
        results = []
        for h, rows in enumerate(self._project(events, seat, bot)):
            if not rows:
                continue
            cells = np.stack([f.cells for _, f in rows])
            masks = np.stack([f.mask for _, f in rows])
            with closing(self.model.new_ring()) as ring:
                out = _native(self.model.advance(ring, cells, masks, with_outcome=outcome))
            results.extend(self._decode_hand(rows, out, seat, bot, h))
        return results

    def review_hanchan(self, mjai_events, seats=(0, 1, 2, 3), bot=None, need_outcome=True):
        events, seats, bot = list(mjai_events), tuple(seats), self._bot(bot)
        if not seats or len(set(seats)) != len(seats):
            raise ValueError("Expected distinct seats")
        if self.device == "cpu":
            def review(p):
                return self._review_cpu(events, p, bot, need_outcome)
            with ThreadPoolExecutor(4) as pool:
                return dict(zip(seats, pool.map(review, seats)))
        import torch
        projected = [self._project(events, p, bot) for p in seats]
        result = {p: [] for p in seats}
        a = self.model.a
        for h, hands in enumerate(zip(*projected, strict=True)):
            length = max(map(len, hands))
            if not length:
                continue
            # Right padding cannot affect earlier tokens under causal attention.
            cells = np.full((len(seats), length, a.keys, a.slots), -1, dtype=np.int16)
            masks = np.zeros((len(seats), length, a.actions), dtype=np.uint8)
            for i, rows in enumerate(hands):
                for j, (_, frame) in enumerate(rows):
                    cells[i, j], masks[i, j] = frame.cells, frame.mask
                masks[i, len(rows):, 683] = 1
            out = _host(self.model.forward_sequence(torch.as_tensor(cells, device="cuda"),
                                                     torch.as_tensor(masks, device="cuda"), need_outcome))
            for i, (p, rows) in enumerate(zip(seats, hands)):
                result[p].extend(self._decode_hand(rows, {k: v[i] for k, v in out.items()}, p, bot, h))
        return result


class BatchRolloutRunner:
    """alloc(n) owns n rows until close/realloc. Run large independent rollouts
    to completion per shard with iter_batches. Use runner.bot for projection.
    Pass active=False per idle row
    to keep its clock and all W-1 live tokens. Graph output is borrowed.
    """
    def __init__(self, engine, maximum, bot, graph):
        if maximum < 1:
            raise ValueError(maximum)
        self.engine, self.max_batch, self.bot = engine, maximum, bot
        self.use_graph = graph
        self.cache = self.graph = self.rings = None
        self.n = 0

    def iter_batches(self, seats, *, group_size=4, root=None):
        """Yield ranges of global seat IDs. Local row zero starts each range.

        Finish each shard before requesting the next. Optionally seed every
        table from a separate runner holding one row per seat at the root.
        """
        if group_size < 1 or seats < 1 or seats % group_size or group_size > self.max_batch:
            raise ValueError("Expected whole groups fitting the batch")
        if root is not None and (root is self or root.engine is not self.engine
                                 or root.bot != self.bot or root.n != group_size):
            raise ValueError("Incompatible rollout root")
        width = self.max_batch // group_size * group_size
        for start in range(0, seats, width):
            shard = range(start, min(start+width, seats))
            if self.n != len(shard):
                self.alloc(len(shard))
            else:
                self.reset()
            if root is not None:
                for i in range(group_size):
                    if self.cache is not None:
                        self.cache.kv[:, :, i::group_size].copy_(root.cache.kv[:, :, i:i+1])
                        self.cache.position[i::group_size].copy_(root.cache.position[i:i+1])
                    else:
                        for j in range(i, self.n, group_size):
                            ring = root.rings[i].clone()
                            self.rings[j].close()
                            self.rings[j] = ring
            yield shard

    def close(self):
        self.graph = None
        if self.cache is not None:
            self.cache.close()
        for ring in self.rings or ():
            ring.close()
        self.cache = self.rings = None
        self.n = 0

    def alloc(self, n=None):
        n = self.max_batch if n is None else n
        if not 1 <= n <= self.max_batch:
            raise ValueError(n)
        self.close()
        model = self.engine.model
        if self.engine.device == "cuda":
            self.cache = model.new_cache(n)
            from .ftt import CudaGraphStepRunner, GRAPH_WIDTHS
            if self.use_graph and n in GRAPH_WIDTHS:
                self.graph = CudaGraphStepRunner(self.cache)
        else:
            self.rings = [model.new_ring() for _ in range(n)]
        self.n = n
        return self

    def _indices(self, indices):
        ids = [int(indices)] if isinstance(indices, (int, np.integer)) else list(indices)
        if any(i not in range(self.n) for i in ids):
            raise IndexError(ids)
        return ids

    def reset(self, indices=None):
        ids = self._indices(range(self.n) if indices is None else indices)
        if self.cache is not None:
            self.cache.reset_indices(ids)
        else:
            for i in ids:
                self.rings[i].reset()

    reset_indices = reset

    def clone_from(self, src_idx, dst_indices):
        self._indices(src_idx)
        ids = self._indices(dst_indices)
        if self.cache is not None:
            self.cache.clone_from(src_idx, ids)
        else:
            for i in ids:
                if i != src_idx:
                    ring = self.rings[src_idx].clone()
                    self.rings[i].close()
                    self.rings[i] = ring

    def step_batch(self, cells_batch, mask_batch, need_outcome=False, *, active=None):
        if not self.n:
            self.alloc(len(cells_batch))
        if len(cells_batch) != self.n or len(mask_batch) != self.n:
            raise ValueError("Expected one frame per allocated row")
        if active is not None and np.shape(active) != (self.n,):
            raise ValueError("Invalid active mask")
        model = self.engine.model
        if self.cache is not None:
            import torch
            if self.graph is not None and not need_outcome:
                result = self.graph.step_batch(torch.as_tensor(cells_batch), torch.as_tensor(mask_batch))
            else:
                c = torch.as_tensor(cells_batch, device="cuda", dtype=torch.int16)
                m = torch.as_tensor(mask_batch, device="cuda", dtype=torch.uint8)
                result = model.step_batch(c, m, self.cache, need_outcome)
            if active is not None:
                idle = ~torch.as_tensor(active, device="cuda", dtype=torch.bool)
                self.cache.position.sub_(idle.long())
            return result
        cells, masks = np.asarray(cells_batch), np.asarray(mask_batch)
        temp = []
        rings = list(self.rings)
        try:
            if active is not None:
                for i, enabled in enumerate(active):
                    if not enabled:
                        rings[i] = rings[i].clone()
                        temp.append(rings[i])
            out = model.advance_batch(rings, cells[:, None], masks[:, None], with_outcome=need_outcome)
            return {k: v[:, 0] for k, v in _native(out).items()}
        finally:
            for ring in temp:
                ring.close()


BatchRunner = BatchRolloutRunner


class Session:
    def __init__(self, engine, seat, bot):
        self.engine, self.seat, self.bot = engine, seat, bot
        self.projector = engine.projector(seat, bot)
        self.runner = engine.create_batch_runner(1, bot).alloc()
        self.scoring = engine.lib.scoring(4, bot)
        self.events = []
        self.hand = self.index = -1

    def reset_hand(self):
        self.projector.close()
        self.projector = self.engine.projector(self.seat, self.bot)
        self.runner.reset()
        self.events.clear()
        self.index = -1

    def clone(self):
        other = self.engine.open_session(self.seat, self.bot)
        other.hand, other.index = self.hand, self.index
        other.events = deepcopy(self.events)
        for event in other.events:
            other.projector.apply(event)
        if self.runner.cache is not None:
            other.runner.cache.kv.copy_(self.runner.cache.kv)
            other.runner.cache.position.copy_(self.runner.cache.position)
        else:
            other.runner.rings[0].close()
            other.runner.rings[0] = self.runner.rings[0].clone()
        return other

    def feed(self, events, need_outcome=True):
        """Return the decision at the final event, or None on an idle event."""
        if isinstance(events, str):
            events = json.loads(events)
        events = [events] if isinstance(events, dict) else list(events)
        for j, raw in enumerate(events):
            e = private(raw, self.seat)
            self.index += 1
            if e["type"] in ("start_game", "start_kyoku"):
                self.runner.reset()
                self.events.clear()
                self.hand = -1 if e["type"] == "start_game" else self.hand+1
            self.events.append(deepcopy(e))
            frame = self.projector.apply(e)
            if frame is None:
                continue
            emit = j == len(events)-1 and _decision(frame)
            out = self.runner.step_batch(frame.cells[None], frame.mask[None], need_outcome and emit)
            if emit:
                return analyze(frame, {k: v[0] for k, v in _host(out).items()}, self.scoring,
                               self.engine.support, self.engine.calibration, seat=self.seat,
                               bot=self.bot, device=self.engine.device, hand=self.hand, event=self.index)
        return None

    def close(self):
        self.projector.close()
        self.runner.close()
