"""Hot path for the pinned Mikiri projector ABI and fixed-width CUDA graphs."""
import ctypes
from functools import lru_cache
import json
from types import SimpleNamespace

import numpy as np

from .satori_state import visible_event


@lru_cache(maxsize=4096)
def _payload(kind, fields):
    return json.dumps(dict(type=kind, **dict(fields)), separators=(",", ":")).encode()


def project(proj, raw, seat, need_actions=True, *, buffer_slot=None):
    event = visible_event(raw, seat)
    kind = event["type"]
    if kind == "none":
        return None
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
    if buffers is None or buffer_slot not in buffers:
        cells = np.empty(proj.shape[:2], dtype=np.int16)
        mask = np.empty(proj.shape[2], dtype=np.uint8)
        if buffers is not None:
            buffers[buffer_slot] = cells, mask
    else:
        cells, mask = buffers[buffer_slot]
    response = proj._lib._lib.mikiri_projector_step(
        proj._ptr, payload, False, cells.ctypes.data_as(ctypes.POINTER(ctypes.c_int16)),
        mask.ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)))
    if not response:
        raise RuntimeError(proj._lib.last_error())
    if response == b"null":
        return None
    # The decision JSON includes the held hand. Never cache it across viewpoints.
    actions = json.loads(response)["actions"] if need_actions and mask[:682].any() else ()
    return SimpleNamespace(cells=cells, mask=mask, actions=actions)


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
