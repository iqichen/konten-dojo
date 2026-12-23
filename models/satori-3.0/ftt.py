"""Inference-only Mikiri v1 FTT. Inputs are device tensors from a trusted projector."""
import json
from pathlib import Path
from types import SimpleNamespace

import torch
import torch.nn.functional as F

GRAPH_WIDTHS = (64, 96, 192)
_BMM_FP32 = "out_dtype" in (torch.bmm.__doc__ or "")


def _decode(q, k, v, invalid):
    """One row per (table seat, key, KV head), G queries share one KV view."""
    bk, h, _, d = q.shape
    m, w = k.shape[1:3]
    groups = h // m
    queries = q.reshape(bk * m, groups, d)
    keys = k.flatten(0, 1).transpose(1, 2)
    if _BMM_FP32 and q.is_cuda and q.dtype == torch.bfloat16:
        scores = torch.bmm(queries, keys, out_dtype=torch.float32)
    else:
        scores = torch.bmm(queries, keys).float()
    # Broadcast the seat clock over keys and heads without repeating the mask.
    scores.mul_(d ** -.5).view(len(invalid), -1, w).masked_fill_(invalid[:, None, :], -torch.inf)
    probs = scores.softmax(-1).to(v.dtype)
    return torch.bmm(probs, v.flatten(0, 1)).view(bk, h, 1, d)


def _weights(path):
    # Respect actual safetensors offsets, including the unaligned header of 2613.
    data = bytearray(Path(path).read_bytes())
    start = 8 + int.from_bytes(data[:8], "little")
    header = json.loads(data[8:start])
    manifest = json.loads(header.pop("__metadata__")["mikiri"])
    tensors = {}
    for name, spec in header.items():
        dtype = {"F32": torch.float32, "BF16": torch.bfloat16}[spec["dtype"]]
        lo, hi = spec["data_offsets"]
        view = memoryview(data)[start + lo:start + hi]
        tensors[name] = torch.frombuffer(view, dtype=dtype).view(spec["shape"])
    return manifest, tensors


def _rotate(x, phase):
    a, b = x.chunk(2, -1)
    c, s = phase
    return torch.cat((a * c - b * s, b * c + a * s), -1)


def cache_bytes(model, batch):
    """Exact live tensor payload, excluding allocator rounding and graph pools."""
    if batch < 1:
        raise ValueError("Empty batch")
    a = model.a
    elements = 2 * a.layers * batch * a.keys * a.temporal_kv_heads * a.window * a.temporal_head_dim
    return elements * (2 if model.ring_dtype == torch.bfloat16 else 4) + 8 * (batch + a.window)


class BatchFttCache:
    """Each row owns its clock. W physical slots include the current scratch slot.

    Before step p, p % W is outside the last W-1 historical frames. Thus staging
    new K/V there cannot invalidate live history. RoPE is absolute, so attention
    may read physical order without gathering chronological copies after wrap.
    """
    def __init__(self, model, batch):
        self.nbytes = cache_bytes(model, batch)
        a = model.a
        self.model = model
        self.static_window = False
        self.position = torch.zeros(batch, device=model.device, dtype=torch.long)
        self.slots = torch.arange(a.window, device=model.device)
        self.kv = torch.zeros(a.layers, 2, batch, a.keys, a.temporal_kv_heads,
                              a.window, a.temporal_head_dim,
                              device=model.device, dtype=model.ring_dtype)

    def close(self):
        self.kv = self.position = self.slots = self.model = None
        self.nbytes = 0

    def reset_indices(self, indices):
        ids = torch.as_tensor(indices, device=self.position.device, dtype=torch.long).flatten()
        self.position.index_fill_(0, ids, 0)  # stale slots are masked until replaced

    def clone_from(self, src_idx, dst_indices):
        ids = torch.as_tensor(dst_indices, device=self.position.device, dtype=torch.long).flatten()
        # Snapshot one row only, even if src_idx is among the destinations.
        src = self.kv[:, :, src_idx].clone().unsqueeze(2)
        self.kv.index_copy_(2, ids, src.expand(-1, -1, ids.numel(), -1, -1, -1, -1))
        self.position.index_copy_(0, ids, self.position[src_idx].clone().expand_as(ids))


class MikiriFTT:
    """FP32 matches native arithmetic boundaries. BF16 uses lower precision GEMM/SDPA."""
    def __init__(self, path, device="cuda", mode="bf16"):
        self.device = torch.device(device)
        self.dtype = {"fp32": torch.float32, "bf16": torch.bfloat16}[mode]
        self.manifest, tensors = _weights(path)
        m = self.manifest
        self.a = a = SimpleNamespace(**m["actor"])
        self.o = o = SimpleNamespace(**m["outcome"])
        if (m["schema"], m["game"], m["encoding"]) != ("mikiri_v1", "riichi_4p", "riichi-4p-2612"):
            raise ValueError("Expected Mikiri v1 four-player encoding")
        if (a.tile_keys * a.tile_families + a.global_actions != a.actions
                or a.temporal_heads % a.temporal_kv_heads or o.ffn_kind not in ("relu2", "swiglu")):
            raise ValueError("Invalid model geometry or FFN")
        self.ring_dtype = {"bf16": torch.bfloat16, "fp32": torch.float32}[m["matrix_dtype"]]
        self.w = {}
        for name, x in tensors.items():
            # Keep embeddings, gains, residuals and final heads in float32.
            dt = self.dtype if ".blocks." in name and name.endswith(".weight") else torch.float32
            self.w[name] = x.to(device=self.device, dtype=dt)
        self.red = torch.tensor(m["riichi"]["red_tile_rows"], device=self.device)

        def freq(d):
            return torch.tensor([1 / a.rope_base ** (i / (d // 2)) for i in range(d // 2)],
                                device=self.device, dtype=torch.float32)

        self.inv = freq(a.temporal_head_dim)
        self.entry = {}
        self.key_ids = (torch.arange(a.keys, device=self.device) + a.cell_vocab + 1)[:, None]
        for name, width in (("actor", a.width), ("outcome", o.width)):
            angle = torch.tensor(0.003, device=self.device).log() * freq(width)
            self.entry[name] = angle.cos(), angle.sin()
            key = name + ".embed.cell"
            # [zero, cell vocabulary, keys]. Put the key FIRST in each bag
            # to follow runtime.cpp's key initialization then slot additions.
            self.w[key] = torch.cat((F.pad(self.w[key], (0, 0, 1, 0)),
                                     self.w[name + ".embed.key"]))

    def new_cache(self, batch):
        return BatchFttCache(self, batch)

    def _embed(self, ids, name):
        cell = F.embedding_bag(ids.flatten(0, 2), self.w[name + ".embed.cell"],
                               mode="sum", padding_idx=0)
        x = cell.view(*ids.shape[:-1], -1)
        return _rotate(x, self.entry[name])

    def _norm(self, x, gain=None):
        x = x.float()
        return F.rms_norm(x, (x.size(-1),), self.w[gain] if gain else None, self.a.rms_eps)

    def _linear(self, x, name):
        w = self.w[name + ".weight"]
        y = F.linear(x.to(w.dtype), w)
        bias = self.w.get(name + ".bias")
        return y if bias is None else y.float() + bias

    def _ffn(self, x, name, kind="relu2"):
        z = self._norm(x)
        if kind == "swiglu":
            g, v = self._linear(z, name + ".gate_value").float().chunk(2, -1)
            return x + self._linear(F.silu(g) * v, name + ".output")
        z = self._linear(z, name + ".up").relu_().square_()
        return x + self._linear(z, name + ".down")

    def _attention(self, x, name, phase=None, mask=None, history=None, tap=None):
        """QKV projections for actor, query-only projections for decoder."""
        a = self.a
        temporal = phase is not None
        d = a.temporal_head_dim if temporal else a.spatial_head_dim
        h = a.temporal_heads if temporal else a.spatial_heads
        m = a.temporal_kv_heads if temporal else h
        b, t, keys, _ = x.shape

        def layout(z):
            # [B,T,K,H,D] -> [B*K,H,T,D] or [B*T,H,K,D]
            if temporal:
                z = z.transpose(1, 2)
            return z.flatten(0, 1).transpose(1, 2)

        z = self._norm(x)
        if tap is None:
            q, k, v = self._linear(z, name + ".qkv").unflatten(-1, (-1, d)).split((h, m, m), -2)
            k = self._norm(k, name + ".k_norm")
            if temporal:
                # Round even the current token before either attention sees it.
                k = _rotate(k, phase).to(self.ring_dtype)
                v = v.to(self.ring_dtype)
            k, v = layout(k), layout(v)
            if history is not None:
                buf, slot = history
                index = slot.view(b, 1, 1, 1, 1).expand(b, keys, m, 1, d)
                for dest, src in zip(buf.unbind(0), (k, v)):
                    dest.scatter_(3, index, src.view(b, keys, m, 1, d))
                k, v = (u.flatten(0, 1)[..., :mask.size(-1), :] for u in buf.unbind(0))
            k, v = k.to(self.dtype), v.to(self.dtype)
        else:
            q = self._linear(z, name + ".query").unflatten(-1, (h, d))
            k, v = tap
        if tap is None or self.o.qk_norm:
            q = self._norm(q, name + ".q_norm")
        if temporal:
            q = _rotate(q.float(), phase)
        q = layout(q.to(self.dtype))
        if temporal and t == 1 and mask is not None:
            # Includes the outcome decoder using the actor's temporal tap.
            y = _decode(q, k, v, mask)
        else:
            y = F.scaled_dot_product_attention(q, k, v, attn_mask=mask,
                                               is_causal=temporal and mask is None,
                                               enable_gqa=h != m)
        y = y.transpose(1, 2).reshape(b, keys if temporal else t, t if temporal else keys, h*d)
        if temporal:
            y = y.transpose(1, 2)
        return x + self._linear(y, name + ".output"), (k, v)

    def _heads(self, x, legal, name):
        a, o = self.a, self.o
        z = self._norm(x, name + ".output_norm")
        tiles, state = z[..., :a.tile_keys, :], z[..., -1, :]
        # action = tile_row * 20 + family, followed by global actions 680..683.
        tile = self._linear(tiles, name + ".readout.tile").flatten(-2)
        glob = self._linear(state, name + ".readout.global")
        raw = torch.cat((tile, glob), -1)
        if name == "actor":
            logits = raw.masked_fill(~legal, -1e30)
            return dict(logits=logits, probabilities=logits.softmax(-1))
        ending = raw.unflatten(-1, (a.actions, o.ending_classes)).softmax(-1)
        danger = self._linear(tiles, "outcome.tile_danger").unflatten(
            -1, (2, o.opponents, o.tile_danger_classes))
        normal, red = danger.unbind(-3)
        return dict(ending_probs=ending.masked_fill(~legal.unsqueeze(-1), 0),
                    danger_probs=torch.cat((normal, red.index_select(-3, self.red)), -3).softmax(-1),
                    value_probs=self._linear(state, "outcome.value").softmax(-1),
                    temperature=self._linear(state, "outcome.temperature").squeeze(-1).exp() * o.temperature_unit)

    def _run(self, cells, legal, cache, need_outcome):
        b, t, keys, slots = cells.shape
        a = self.a
        if (keys, slots) != (a.keys, a.slots) or legal.shape != (b, t, a.actions) or not b or not t:
            raise ValueError("Invalid frame geometry")
        mask = None
        if cache is None:
            pos = torch.arange(t, device=self.device)[None, :]
            if t > a.window:
                delta = pos.T - pos
                mask = (delta >= 0) & (delta < a.window)
        else:
            if cache.model is not self or cache.position.numel() != b or t != 1:
                raise ValueError("Cache/model or batch mismatch")
            pos = cache.position[:, None]
            slot = cache.position.remainder(a.window)
            # One scalar read per eager step, never during graph warmup/capture.
            width = a.window if cache.static_window else min(a.window, int(pos.max().item()) + 1)
            # Decode uses masked_fill_ (True hides a slot), unlike SDPA.
            mask = cache.slots[:width] > pos
        angle = pos.float()[:, :, None, None, None] * self.inv
        phase = angle.cos(), angle.sin()
        ids = torch.cat((self.key_ids.expand(b, t, -1, -1), cells.long() + 1), -1)
        legal = legal.bool()
        x = self._embed(ids, "actor")
        if need_outcome:
            y = self._embed(ids, "outcome")
        for i in range(a.layers):
            p = f"actor.blocks.{i}."
            x, _ = self._attention(x, p + "pre_spatial")
            x = self._ffn(x, p + "pre_ffn")
            history = None if cache is None else (cache.kv[i], slot)
            x, temporal = self._attention(x, p + "temporal", phase, mask, history)
            x = self._ffn(x, p + "mid_ffn")
            x, spatial = self._attention(x, p + "post_spatial")
            x = self._ffn(x, p + "post_ffn")
            # Consume this layer's taps immediately to bound sequence memory.
            if need_outcome:
                p = f"outcome.blocks.{i}."
                y, _ = self._attention(y, p + "temporal", phase, mask, tap=temporal)
                y, _ = self._attention(y, p + "spatial", tap=spatial)
                y = self._ffn(y, p + "ffn", self.o.ffn_kind)
        result = self._heads(x, legal, "actor")
        if need_outcome:
            result.update(self._heads(y, legal, "outcome"))
        if cache is not None:
            cache.position.add_(1)
        return result

    @torch.inference_mode()
    def step_batch(self, cells, mask, cache, need_outcome=False):
        """[B,K,S], [B,A] with at least one legal action each. Advances every row."""
        out = self._run(cells[:, None], mask[:, None], cache, need_outcome)
        return {k: v[:, 0] for k, v in out.items()}

    @torch.inference_mode()
    def forward_sequence(self, cells, mask, need_outcome=False):
        """[B,T,K,S], [B,T,A]. Independent fresh hands, fully parallel over T."""
        return self._run(cells, mask, None, need_outcome)


class CudaGraphStepRunner:
    """Capture on a fresh cache. Outputs are borrowed until the next replay."""
    def __init__(self, cache):
        model = cache.model
        n = cache.position.numel()
        if (n not in GRAPH_WIDTHS or model.device.type != "cuda" or model.dtype != torch.bfloat16
                or torch.any(cache.position).item()):
            raise ValueError(f"Graph requires a fresh BF16 CUDA cache of width {GRAPH_WIDTHS}")
        cache.static_window = True
        self.cache = cache
        self.cells = torch.full((n, model.a.keys, model.a.slots), -1,
                                device=model.device, dtype=torch.int16)
        self.mask = torch.ones(n, model.a.actions, device=model.device, dtype=torch.uint8)
        stream = torch.cuda.Stream(device=model.device)
        stream.wait_stream(torch.cuda.current_stream(model.device))
        with torch.cuda.stream(stream):
            for _ in range(3):
                model.step_batch(self.cells, self.mask, cache)
            cache.position.zero_()
            expected = model.step_batch(self.cells, self.mask, cache)
            slot = cache.kv[..., 0, :].clone()
            cache.kv[..., 0, :].zero_()
            cache.position.zero_()
        stream.synchronize()
        self.graph = torch.cuda.CUDAGraph()
        with torch.cuda.graph(self.graph, stream=stream):
            self.output = model.step_batch(self.cells, self.mask, cache)
        # A later eager outcome request may still use this cache.
        cache.static_window = False
        self.graph.replay()
        for key, tensor in expected.items():
            torch.testing.assert_close(self.output[key], tensor, atol=0, rtol=0)
        torch.testing.assert_close(cache.kv[..., 0, :], slot, atol=0, rtol=0)
        if not (cache.position == 1).all().item():
            raise RuntimeError("Graph clock mismatch")
        cache.position.zero_()

    def step_batch(self, cells, mask):
        if self.cache.kv is None or cells.shape != self.cells.shape or mask.shape != self.mask.shape:
            raise ValueError("Closed cache or invalid graph inputs")
        self.cells.copy_(cells)
        self.mask.copy_(mask)
        self.graph.replay()
        return self.output

