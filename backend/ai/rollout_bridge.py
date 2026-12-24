"""Hot path for the pinned Mikiri projector ABI and fixed-width CUDA graphs."""
import ctypes
from contextlib import closing
from functools import lru_cache
import json
import sys
from types import SimpleNamespace

import numpy as np

from .satori_state import visible_event

_CELL_PTR = ctypes.POINTER(ctypes.c_int16)
_MASK_PTR = ctypes.POINTER(ctypes.c_uint8)


@lru_cache(maxsize=4096)
def _payload(kind, fields):
    return json.dumps(dict(type=kind, **dict(fields)), separators=(",", ":")).encode()


def project(proj, raw, seat, need_actions=True, *, buffer_slot=None):
    event = visible_event(raw, seat)
    if event["type"] == "none":
        return None
    return _project_visible(proj, event, need_actions, buffer_slot)


def _project_visible(proj, event, need_actions, buffer_slot=None):
    kind = event["type"]
    if not hasattr(proj, "_ptr") or not hasattr(proj, "shape"):
        return proj.apply(event)
    # Same ABI as MikiriProjector._step. Only serialized public events are shared.
    if kind in ("start_kyoku", "hora", "ryukyoku"):
        payload = json.dumps(event, separators=(",", ":")).encode()
    else:
        payload = _payload(kind, tuple((k, tuple(v) if isinstance(v, list) else v)
                                      for k, v in event.items() if k != "type"))
    # Only the bounded rollout pipeline borrows frames. Sequence scoring keeps
    # its entire prefix and must receive independent arrays.
    buffers = None
    if buffer_slot is not None:
        if not hasattr(proj, "_rollout_buffers"):
            proj._rollout_buffers = {}
        buffers = proj._rollout_buffers
    slot = buffers.get(buffer_slot) if buffers is not None else None
    if slot is None:
        cells = np.empty(proj.shape[:2], dtype=np.int16)
        mask = np.empty(proj.shape[2], dtype=np.uint8)
        # Keep pointer lifetime tied to its backing arrays and projector.
        slot = cells, mask, cells.ctypes.data_as(_CELL_PTR), mask.ctypes.data_as(_MASK_PTR)
        if buffers is not None:
            buffers[buffer_slot] = slot
    cells, mask, cells_ptr, mask_ptr = slot
    response = proj._lib._lib.mikiri_projector_step(
        proj._ptr, payload, False, cells_ptr, mask_ptr)
    if not response:
        raise RuntimeError(proj._lib.last_error())
    if response == b"null":
        return None
    # The decision JSON includes the held hand. Never cache it across viewpoints.
    actions = json.loads(response)["actions"] if need_actions and mask[:682].any() else ()
    return SimpleNamespace(cells=cells, mask=mask, actions=actions)


def puzzle_event_filter(engine):
    # The bundle is loaded under a verified, version-specific package name.
    # Use its exact seat filter, including its event-specific field whitelist.
    package = sys.modules.get(type(engine).__module__)
    if getattr(package, "Satori3Engine", None) is type(engine):
        return getattr(package, "private", None)
    return None


def project_puzzle_history(engine, events, seat, bot, private):
    """Keep every frame, but decode the native decision JSON only at the end."""
    hands = []
    with closing(engine.projector(seat, bot)) as proj:
        for i, raw in enumerate(events):
            event = private(raw, seat)
            if event["type"] == "start_kyoku":
                hands.append([])
            # Keep the complete original final frame for the native decoder.
            frame = (proj.apply(event) if i == len(events) - 1
                     else _project_visible(proj, event, False))
            if frame is not None:
                if not hands:
                    raise ValueError("Missing start_kyoku")
                hands[-1].append((i, frame))
    return hands


class GraphInputs:
    """Queue one projection block. Fence host writes only when DMA is still pending."""
    def __init__(self, n):
        import torch
        self.n = n
        self.slots = []
        for _ in range(8):
            self.slots.append((
                torch.empty((n,39,72), dtype=torch.int16, pin_memory=True),
                torch.empty((n,684), dtype=torch.uint8, pin_memory=True),
                torch.empty((2,n), dtype=torch.bool, pin_memory=True),
                torch.empty((2,n*682), dtype=torch.long, pin_memory=True),
                torch.cuda.Event()))
        self.flags = torch.empty((2,n), device="cuda", dtype=torch.bool)
        self.indices = torch.empty((2,n*682), device="cuda", dtype=torch.long)
        self.next = 0

    def run(self, runner, cells, masks, active, reset, pairs):
        import torch
        c, m, flags, ids, fence = self.slots[self.next]
        self.next = (self.next + 1) % len(self.slots)
        if not fence.query():
            fence.synchronize()
        np.copyto(c.numpy(), cells)
        np.copyto(m.numpy(), masks)
        f = flags.numpy()
        f[0].fill(False)
        f[0, reset] = True
        np.logical_not(active, out=f[1])
        k = len(pairs)
        if k:
            ids.numpy()[:, :k] = np.asarray(pairs, dtype=np.int64).T
        graph = runner.graph
        graph.cells.copy_(c, non_blocking=True)
        graph.mask.copy_(m, non_blocking=True)
        self.flags.copy_(flags, non_blocking=True)
        if k:
            # Each row is contiguous. Avoid strided staging copies.
            for j in (0, 1):
                self.indices[j,:k].copy_(ids[j,:k], non_blocking=True)
        fence.record()
        runner.cache.position.masked_fill_(self.flags[0], 0)
        graph.graph.replay()
        runner.cache.position.sub_(self.flags[1].long())
        return graph.output, self.indices[:,:k]
