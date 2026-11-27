import json
import os
import random
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import torch
import mjai.mlibriichi as libriichi
import riichienv

# Alias mjai.mlibriichi as libriichi so upstream mortal/model.py imports seamlessly
sys.modules["libriichi"] = libriichi
sys.modules["libriichi.consts"] = libriichi.consts

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPSTREAM_MORTAL_DIR = os.path.join(BASE_DIR, "upstream", "mortal")
if UPSTREAM_MORTAL_DIR not in sys.path:
    sys.path.append(UPSTREAM_MORTAL_DIR)

from model import Brain, DQN  # noqa: E402
from engine import sample_top_p  # noqa: E402

WEIGHTS_PATH = os.path.join(BASE_DIR, "weights", "mortal_v3.pth")

# 37 tile names matching libriichi action indices 0..36
TILE_NAMES_37 = (
    [f"{i}m" for i in range(1, 10)]
    + [f"{i}p" for i in range(1, 10)]
    + [f"{i}s" for i in range(1, 10)]
    + ["E", "S", "W", "N", "P", "F", "C"]
    + ["5mr", "5pr", "5sr"]
)

TILE_CN = {
    "1m": "一万", "2m": "二万", "3m": "三万", "4m": "四万", "5m": "五万",
    "6m": "六万", "7m": "七万", "8m": "八万", "9m": "九万", "5mr": "赤五万",
    "1p": "一筒", "2p": "二筒", "3p": "三筒", "4p": "四筒", "5p": "五筒",
    "6p": "六筒", "7p": "七筒", "8p": "八筒", "9p": "九筒", "5pr": "赤五筒",
    "1s": "一索", "2s": "二索", "3s": "三索", "4s": "四索", "5s": "五索",
    "6s": "六索", "7s": "七索", "8s": "八索", "9s": "九索", "5sr": "赤五索",
    "E": "东", "S": "南", "W": "西", "N": "北", "P": "白", "F": "发", "C": "中",
}

DIFFICULTY_PRESETS = {
    "konten": {
        "label": "魂天 (满血 Mortal v3)",
        "short": "魂天",
        "epsilon": 0.0,
        "temp": 0.10,
        "top_p": 1.0,
    },
    "saint": {
        "label": "雀圣 (微扰动)",
        "short": "雀圣",
        "epsilon": 0.30,
        "temp": 0.45,
        "top_p": 0.88,
    },
    "master": {
        "label": "雀豪 (中等难度)",
        "short": "雀豪",
        "epsilon": 0.55,
        "temp": 0.90,
        "top_p": 0.90,
    },
    "expert": {
        "label": "雀杰 (入门难度)",
        "short": "雀杰",
        "epsilon": 0.80,
        "temp": 1.60,
        "top_p": 0.92,
    },
}


def tile136_to_mjai(tid: int) -> str:
    if tid == 16:
        return "5mr"
    if tid == 52:
        return "5pr"
    if tid == 88:
        return "5sr"
    return TILE_NAMES_37[tid // 4]


def mjai_to_deaka(s: str) -> str:
    if s.endswith("r"):
        return s[:-1]
    return s


def tile_next(s: str) -> str:
    d = mjai_to_deaka(s)
    num = int(d[0])
    return f"{num + 1}{d[1]}"


def tile_prev(s: str) -> str:
    d = mjai_to_deaka(s)
    num = int(d[0])
    return f"{num - 1}{d[1]}"


def akaize_if_5(s: str) -> str:
    if s in ("5m", "5p", "5s"):
        return s + "r"
    return s


def action_idx_to_label(idx: int, state) -> str:
    if 0 <= idx <= 36:
        return f"切 {TILE_CN.get(TILE_NAMES_37[idx], TILE_NAMES_37[idx])} ({TILE_NAMES_37[idx]})"
    if idx == 37:
        return "立直"
    if idx == 38:
        return "吃 (低位)"
    if idx == 39:
        return "吃 (中位)"
    if idx == 40:
        return "吃 (高位)"
    if idx == 41:
        return "碰"
    if idx == 42:
        return "杠"
    if idx == 43:
        return "和了 (胡!)"
    if idx == 44:
        return "九种九牌流局"
    return "跳过"


def action_idx_to_mjai(action_idx: int, state, actor: int, kan_tile_idx: Optional[int] = None) -> dict:
    cans = state.last_cans
    akas = state.akas_in_hand  # [bool, bool, bool] for 5m, 5p, 5s

    if 0 <= action_idx <= 36:
        pai = TILE_NAMES_37[action_idx]
        last_tsumo = state.last_self_tsumo()
        tsumogiri = (last_tsumo == pai)
        return {"type": "dahai", "actor": actor, "pai": pai, "tsumogiri": tsumogiri}

    if action_idx == 37:
        return {"type": "reach", "actor": actor}

    if action_idx == 38:  # chi low
        pai = state.last_kawa_tile()
        first = tile_next(pai)
        second = tile_next(first)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("3m", "4m") and akas[0]) or (d in ("3p", "4p") and akas[1]) or (d in ("3s", "4s") and akas[2])
        consumed = [akaize_if_5(first), akaize_if_5(second)] if use_aka else [first, second]
        return {"type": "chi", "actor": actor, "target": cans.target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 39:  # chi mid
        pai = state.last_kawa_tile()
        prev_t = tile_prev(pai)
        next_t = tile_next(pai)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("4m", "6m") and akas[0]) or (d in ("4p", "6p") and akas[1]) or (d in ("4s", "6s") and akas[2])
        consumed = [akaize_if_5(prev_t), akaize_if_5(next_t)] if use_aka else [prev_t, next_t]
        return {"type": "chi", "actor": actor, "target": cans.target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 40:  # chi high
        pai = state.last_kawa_tile()
        last = tile_prev(pai)
        first = tile_prev(last)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("6m", "7m") and akas[0]) or (d in ("6p", "7p") and akas[1]) or (d in ("6s", "7s") and akas[2])
        consumed = [akaize_if_5(first), akaize_if_5(last)] if use_aka else [first, last]
        return {"type": "chi", "actor": actor, "target": cans.target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 41:  # pon
        pai = state.last_kawa_tile()
        d = mjai_to_deaka(pai)
        use_aka = (pai == "5m" and akas[0]) or (pai == "5p" and akas[1]) or (pai == "5s" and akas[2])
        consumed = [akaize_if_5(d), d] if use_aka else [d, d]
        return {"type": "pon", "actor": actor, "target": cans.target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 42:  # kan
        ankans = state.ankan_candidates()
        kakans = state.kakan_candidates()
        if kan_tile_idx is not None and 0 <= kan_tile_idx <= 36:
            tile = mjai_to_deaka(TILE_NAMES_37[kan_tile_idx])
        elif cans.can_daiminkan:
            tile = state.last_kawa_tile()
        elif cans.can_ankan and ankans:
            tile = ankans[0]
        elif kakans:
            tile = kakans[0]
        else:
            return {"type": "none"}

        if cans.can_daiminkan:
            d = mjai_to_deaka(tile)
            consumed = [d, d, d] if tile.endswith("r") else [akaize_if_5(d), d, d]
            return {"type": "daiminkan", "actor": actor, "target": cans.target_actor, "pai": tile, "consumed": consumed}
        elif cans.can_ankan and mjai_to_deaka(tile) in [mjai_to_deaka(x) for x in ankans]:
            d = mjai_to_deaka(tile)
            consumed = [akaize_if_5(d), d, d, d] if d in ("5m", "5p", "5s") else [d, d, d, d]
            return {"type": "ankan", "actor": actor, "consumed": consumed}
        else:
            d = mjai_to_deaka(tile)
            use_aka = (d == "5m" and akas[0]) or (d == "5p" and akas[1]) or (d == "5s" and akas[2])
            if use_aka:
                return {"type": "kakan", "actor": actor, "pai": akaize_if_5(d), "consumed": [d, d, d]}
            return {"type": "kakan", "actor": actor, "pai": d, "consumed": [akaize_if_5(d), d, d] if d in ("5m", "5p", "5s") else [d, d, d]}

    if action_idx == 43:
        return {"type": "hora", "actor": actor, "target": cans.target_actor}

    if action_idx == 44:
        return {"type": "ryukyoku"}

    return {"type": "none"}


class MortalModel:
    _instance = None
    _CUDA_GRAPH_BUCKETS = (1, 16, 48, 96, 192)

    def __init__(self, weights_path: str = WEIGHTS_PATH):
        env_dev = os.environ.get("MORTAL_DEVICE", "").strip().lower()
        if env_dev == "cpu":
            self.device = torch.device("cpu")
        elif env_dev.startswith("cuda") and torch.cuda.is_available():
            self.device = torch.device(env_dev)
        elif torch.cuda.is_available():
            self.device = torch.device("cuda")
        else:
            self.device = torch.device("cpu")

        self.is_cuda = self.device.type == "cuda"
        self._infer_lock = threading.Lock()
        self._cuda_graphs: Dict[int, Dict[str, Any]] = {}
        self._graph_amp = False
        # Single source of truth for CPU vs GPU batch/prefetch sizing across all modules
        self.hw_profile = {
            "batch_rounds": 24 if self.is_cuda else 8,
            "prefetch_depth": 3 if self.is_cuda else 2,
            "rollout_chunk_cap": 0 if self.is_cuda else 90,  # 0 = full GPU single-chunk rollout
        }

        if self.is_cuda:
            # Dynamic batch sizes in eager fallback must not trigger cuDNN re-autotuning;
            # fixed CUDA Graph buckets eliminate WDDM per-kernel launch overhead (~10x faster!).
            torch.backends.cudnn.benchmark = False
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
            self.use_amp = os.environ.get("MORTAL_FP32", "").strip() != "1"
            self.amp_dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
            gpu_name = torch.cuda.get_device_name(self.device)
            prec = ("BF16" if self.amp_dtype == torch.bfloat16 else "FP16") if self.use_amp else "FP32"
            self.device_label = f"{gpu_name} (CUDA {prec})"
        else:
            self.use_amp = False
            self.amp_dtype = torch.float32
            req_t = os.environ.get("MORTAL_CPU_THREADS", "").strip()
            if req_t.isdigit() and int(req_t) > 0:
                torch.set_num_threads(int(req_t))
            else:
                n_cpu = os.cpu_count() or 4
                opt_t = min(12, max(4, n_cpu // 2)) if n_cpu >= 12 else n_cpu
                torch.set_num_threads(opt_t)
            self.device_label = f"CPU (FP32, {torch.get_num_threads()} 线程)"

        ckpt = torch.load(weights_path, map_location="cpu", weights_only=False)
        cfg = ckpt["config"]
        self.version = cfg["control"].get("version", 3)
        self.tag = ckpt.get("tag", f"mortal-v{self.version}")
        self.brain = Brain(
            version=self.version,
            conv_channels=cfg["resnet"]["conv_channels"],
            num_blocks=cfg["resnet"]["num_blocks"],
        ).eval()
        self.dqn = DQN(version=self.version).eval()
        self.brain.load_state_dict(ckpt["mortal"])
        self.dqn.load_state_dict(ckpt["current_dqn"])
        self.brain.to(self.device)
        self.dqn.to(self.device)

        if self.is_cuda:
            if os.environ.get("MORTAL_NO_CUDAGRAPH", "").strip() != "1":
                self._init_cuda_graphs()
            else:
                in_ch = libriichi.consts.obs_shape(self.version)[0]
                dummy_obs = np.zeros((1, in_ch, 34), dtype=np.float32)
                dummy_mask = np.ones((1, libriichi.consts.ACTION_SPACE), dtype=np.bool_)
                self._forward_q_cpu(dummy_obs, dummy_mask)

        print(f"[Mortal] 模型 {self.tag} 已就绪 -> {self.device_label}", flush=True)

    def _init_cuda_graphs(self):
        """Capture fixed-batch CUDA Graphs with cuDNN autotuned kernels to eliminate WDDM launch overhead."""
        in_ch = libriichi.consts.obs_shape(self.version)[0]
        act_dim = libriichi.consts.ACTION_SPACE
        prev_bench = torch.backends.cudnn.benchmark
        try:
            # Autotune cuDNN ONCE per fixed bucket size before capturing into the static CUDA Graph
            torch.backends.cudnn.benchmark = True
            s = torch.cuda.Stream(device=self.device)
            s.wait_stream(torch.cuda.current_stream(self.device))
            with torch.inference_mode():
                for cap in self._CUDA_GRAPH_BUCKETS:
                    static_obs = torch.zeros((cap, in_ch, 34), dtype=torch.float32, device=self.device)
                    # All-True padding mask guarantees mask_sum >= 1 so DQN never divides by zero
                    static_mask = torch.ones((cap, act_dim), dtype=torch.bool, device=self.device)
                    host_obs = torch.zeros((cap, in_ch, 34), dtype=torch.float32, pin_memory=True)
                    host_mask = torch.ones((cap, act_dim), dtype=torch.bool, pin_memory=True)

                    with torch.cuda.stream(s):
                        for _ in range(3):
                            with torch.amp.autocast(device_type="cuda", dtype=self.amp_dtype, enabled=self.use_amp):
                                _ = self.dqn(self.brain(static_obs), static_mask).float()
                    torch.cuda.current_stream(self.device).wait_stream(s)

                    g = torch.cuda.CUDAGraph()
                    with torch.cuda.graph(g):
                        with torch.amp.autocast(device_type="cuda", dtype=self.amp_dtype, enabled=self.use_amp):
                            phi = self.brain(static_obs)
                            static_q = self.dqn(phi, static_mask).float()

                    self._cuda_graphs[cap] = {
                        "graph": g,
                        "obs": static_obs,
                        "mask": static_mask,
                        "q": static_q,
                        "host_obs": host_obs,
                        "host_mask": host_mask,
                        "host_obs_np": host_obs.numpy(),
                        "host_mask_np": host_mask.numpy(),
                    }
            torch.cuda.synchronize(self.device)
            self._graph_amp = self.use_amp
            self.device_label = self.device_label.replace(")", " · CUDAGraph)")
        except Exception as exc:
            self._cuda_graphs.clear()
            print(f"[Mortal] CUDA Graph 初始化降级为普通 CUDA: {exc}", flush=True)
        finally:
            torch.backends.cudnn.benchmark = prev_bench

    def _can_use_graphs(self) -> bool:
        return bool(self.is_cuda and self._cuda_graphs and self.use_amp == self._graph_amp)

    def _run_graph_chunk(self, obs_np: np.ndarray, mask_np: np.ndarray) -> torch.Tensor:
        n = obs_np.shape[0]
        cap = next(c for c in self._CUDA_GRAPH_BUCKETS if c >= n)
        entry = self._cuda_graphs[cap]
        entry["host_obs_np"][:n] = obs_np
        entry["host_mask_np"][:n] = mask_np
        entry["obs"][:n].copy_(entry["host_obs"][:n], non_blocking=True)
        entry["mask"][:n].copy_(entry["host_mask"][:n], non_blocking=True)
        entry["graph"].replay()
        return entry["q"][:n].cpu()

    def _forward_q_cpu(self, obs_np: np.ndarray, mask_np: np.ndarray) -> torch.Tensor:
        """Thread-safe forward pass returning FP32 Q-values on CPU in a single transfer."""
        with self._infer_lock, torch.inference_mode():
            if self._can_use_graphs():
                n = obs_np.shape[0]
                max_cap = self._CUDA_GRAPH_BUCKETS[-1]
                if n <= max_cap:
                    return self._run_graph_chunk(obs_np, mask_np)
                parts = [
                    self._run_graph_chunk(obs_np[i:i + max_cap], mask_np[i:i + max_cap])
                    for i in range(0, n, max_cap)
                ]
                return torch.cat(parts, dim=0)

            obs_t = torch.from_numpy(np.ascontiguousarray(obs_np, dtype=np.float32))
            mask_t = torch.from_numpy(np.ascontiguousarray(mask_np, dtype=np.bool_))
            if self.is_cuda:
                obs_t = obs_t.to(self.device, non_blocking=True)
                mask_t = mask_t.to(self.device, non_blocking=True)
                with torch.amp.autocast(device_type="cuda", dtype=self.amp_dtype, enabled=self.use_amp):
                    phi = self.brain(obs_t)
                    q_out = self.dqn(phi, mask_t)
                return q_out.float().cpu()
            phi = self.brain(obs_t)
            return self.dqn(phi, mask_t)

    def _encode_and_forward(self, states: List[Any]) -> Tuple[torch.Tensor, np.ndarray]:
        """Encode states directly into pinned staging memory (zero intermediate np.stack copy) and run inference."""
        n = len(states)
        if self._can_use_graphs() and n <= self._CUDA_GRAPH_BUCKETS[-1]:
            cap = next(c for c in self._CUDA_GRAPH_BUCKETS if c >= n)
            with self._infer_lock, torch.inference_mode():
                entry = self._cuda_graphs[cap]
                h_obs = entry["host_obs_np"]
                h_mask = entry["host_mask_np"]
                for i, st in enumerate(states):
                    obs, mask = st.encode_obs(self.version, False)
                    h_obs[i] = obs
                    h_mask[i] = mask
                mask_copy = h_mask[:n].copy()
                entry["obs"][:n].copy_(entry["host_obs"][:n], non_blocking=True)
                entry["mask"][:n].copy_(entry["host_mask"][:n], non_blocking=True)
                entry["graph"].replay()
                return entry["q"][:n].cpu(), mask_copy

        in_ch = libriichi.consts.obs_shape(self.version)[0]
        obs_np = np.empty((n, in_ch, 34), dtype=np.float32)
        mask_np = np.empty((n, libriichi.consts.ACTION_SPACE), dtype=np.bool_)
        for i, st in enumerate(states):
            obs, mask = st.encode_obs(self.version, False)
            obs_np[i] = obs
            mask_np[i] = mask
        return self._forward_q_cpu(obs_np, mask_np), mask_np

    def _sample_action_idx(
        self,
        q_row: torch.Tensor,
        mask_row: torch.Tensor,
        greedy_idx: int,
        num_legal: int,
        difficulty: str,
    ) -> int:
        """Shared epsilon + top-p difficulty sampling (always preserves Mortal greedy hora)."""
        preset = DIFFICULTY_PRESETS.get(difficulty, DIFFICULTY_PRESETS["konten"])
        eps = preset["epsilon"]
        if eps > 0 and greedy_idx != 43 and num_legal > 1 and random.random() < eps:
            logits = (q_row / preset["temp"]).masked_fill(~mask_row, -torch.inf)
            return int(sample_top_p(logits.unsqueeze(0), preset["top_p"]).item())
        return greedy_idx

    def _resolve_kan_tile_idx(self, state, chosen_idx: int, mask_row: np.ndarray, force_check: bool = False) -> Optional[int]:
        if chosen_idx != 42 and not (force_check and bool(mask_row[42])):
            return None
        cans = state.last_cans
        if (cans.can_ankan or cans.can_kakan) and (
            len(state.ankan_candidates()) + len(state.kakan_candidates()) > 1
        ):
            kf, km = state.encode_obs(self.version, True)
            k_q = self._forward_q_cpu(np.expand_dims(kf, axis=0), np.expand_dims(km, axis=0))[0]
            return int(k_q.argmax(-1).item())
        return None

    @staticmethod
    def _build_candidates(
        state,
        actor: int,
        q_list: List[float],
        prob_list: List[float],
        mask_row: np.ndarray,
        kan_tile_idx: Optional[int],
    ) -> List[dict]:
        cands = []
        for idx in range(46):
            if mask_row[idx]:
                cands.append({
                    "idx": idx,
                    "label": action_idx_to_label(idx, state),
                    "mjai": action_idx_to_mjai(idx, state, actor, kan_tile_idx),
                    "q": round(float(q_list[idx]), 3),
                    "prob": round(float(prob_list[idx]) * 100, 1),
                })
        cands.sort(key=lambda x: -x["q"])
        return cands

    @classmethod
    def get(cls) -> "MortalModel":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def evaluate_state(self, state, actor: int, difficulty: str = "konten") -> Dict[str, Any]:
        q_cpu, mask_np = self._encode_and_forward([state])
        q_out = q_cpu[0]
        mask = mask_np[0]
        mask_cpu = torch.as_tensor(mask, dtype=torch.bool)
        greedy_idx = int(q_out.argmax(-1).item())
        num_legal = int(mask.sum())
        chosen_idx = self._sample_action_idx(q_out, mask_cpu, greedy_idx, num_legal, difficulty)
        kan_tile_idx = self._resolve_kan_tile_idx(state, chosen_idx, mask, force_check=True)

        disp_logits = (q_out / 0.65).masked_fill(~mask_cpu, -torch.inf)
        disp_probs = torch.softmax(disp_logits, dim=-1).tolist()
        q_list = q_out.tolist()
        candidates = self._build_candidates(state, actor, q_list, disp_probs, mask, kan_tile_idx)

        return {
            "chosen_idx": chosen_idx,
            "greedy_idx": greedy_idx,
            "best_q": float(q_list[greedy_idx]),
            "chosen_q": float(q_list[chosen_idx]),
            "q_all": q_list,
            "mask": [bool(x) for x in mask],
            "num_legal": num_legal,
            "mjai": action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx),
            "top": candidates[:5],
            "candidates": candidates,
        }

    def evaluate_batch_indices(self, items: List[tuple]) -> List[Tuple[int, Optional[int]]]:
        """Ultra-fast batched rollout inference returning (chosen_idx, kan_tile_idx) with zero MJAI dict/JSON overhead."""
        if not items:
            return []
        states = [x[0] for x in items]
        q_cpu, mask_np = self._encode_and_forward(states)
        mask_cpu = torch.as_tensor(mask_np, dtype=torch.bool)
        greedy_all = q_cpu.argmax(dim=-1).tolist()

        out: List[Tuple[int, Optional[int]]] = []
        for i, (state, _actor, difficulty) in enumerate(items):
            greedy_idx = int(greedy_all[i])
            num_legal = int(mask_np[i].sum())
            chosen_idx = self._sample_action_idx(q_cpu[i], mask_cpu[i], greedy_idx, num_legal, difficulty)
            kan_tile_idx = self._resolve_kan_tile_idx(state, chosen_idx, mask_np[i], force_check=False)
            out.append((chosen_idx, kan_tile_idx))
        return out

    def evaluate_batch(self, items: List[tuple], return_full: bool = False) -> List[dict]:
        """Unified batched inference (auto GPU CUDAGraph / CPU) for rollouts and batched puzzle generation."""
        if not items:
            return []
        states = [x[0] for x in items]
        q_cpu, mask_np = self._encode_and_forward(states)
        mask_cpu = torch.as_tensor(mask_np, dtype=torch.bool)
        greedy_all = q_cpu.argmax(dim=-1).tolist()
        if return_full:
            disp_logits = (q_cpu / 0.65).masked_fill(~mask_cpu, -torch.inf)
            disp_probs_all = torch.softmax(disp_logits, dim=-1).tolist()
            q_all_list = q_cpu.tolist()

        results = []
        for i, (state, actor, difficulty) in enumerate(items):
            greedy_idx = int(greedy_all[i])
            num_legal = int(mask_np[i].sum())
            chosen_idx = self._sample_action_idx(q_cpu[i], mask_cpu[i], greedy_idx, num_legal, difficulty)
            kan_tile_idx = self._resolve_kan_tile_idx(state, chosen_idx, mask_np[i], force_check=return_full)
            chosen_mjai = action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx)
            if not return_full:
                results.append(chosen_mjai)
            else:
                cands = (
                    self._build_candidates(state, actor, q_all_list[i], disp_probs_all[i], mask_np[i], kan_tile_idx)
                    if (num_legal >= 2 and greedy_idx != 43)
                    else []
                )
                results.append({
                    "mjai": chosen_mjai,
                    "chosen_idx": chosen_idx,
                    "kan_tile_idx": kan_tile_idx,
                    "greedy_idx": greedy_idx,
                    "num_legal": num_legal,
                    "candidates": cands,
                })
        return results


def riichienv_action_to_mortal_idx(act) -> int:
    """Convert a riichienv.Action into Mortal's 0..45 action index."""
    at = act.action_type
    if at == riichienv.ActionType.DISCARD:
        pai = tile136_to_mjai(act.tile)
        return TILE_NAMES_37.index(pai)
    if at == riichienv.ActionType.RIICHI:
        return 37
    if at == riichienv.ActionType.CHI:
        t34 = act.tile // 4
        c34 = [c // 4 for c in act.consume_tiles]
        if t34 < min(c34):
            return 38
        if t34 > max(c34):
            return 40
        return 39
    if at == riichienv.ActionType.PON:
        return 41
    if at in (riichienv.ActionType.ANKAN, riichienv.ActionType.KAKAN, riichienv.ActionType.DAIMINKAN):
        return 42
    if at in (riichienv.ActionType.TSUMO, riichienv.ActionType.RON):
        return 43
    if at == riichienv.ActionType.KYUSHU_KYUHAI:
        return 44
    return 45


def match_idx_to_legal(legal: list, chosen_idx: int, kan_tile_idx: Optional[int] = None, obs=None, state=None, actor: int = 0):
    """Direct O(len(legal)) integer action matching (avoids MJAI dict + JSON dumps/parse in rollouts)."""
    if chosen_idx == 42 and kan_tile_idx is not None and 0 <= kan_tile_idx <= 36:
        want_t34 = TILE_NAMES_37.index(mjai_to_deaka(TILE_NAMES_37[kan_tile_idx]))
        for a in legal:
            if a.action_type in (riichienv.ActionType.ANKAN, riichienv.ActionType.KAKAN, riichienv.ActionType.DAIMINKAN):
                tid = a.tile if a.tile is not None else (a.consume_tiles[0] if a.consume_tiles else -1)
                if tid >= 0 and (tid // 4) == want_t34:
                    return a

    for a in legal:
        if riichienv_action_to_mortal_idx(a) == chosen_idx:
            return a

    # Fallback: deaka match for red/black 5 discards or full MJAI fallback
    if 0 <= chosen_idx <= 36:
        want_d = mjai_to_deaka(TILE_NAMES_37[chosen_idx])
        for a in legal:
            if a.action_type == riichienv.ActionType.DISCARD and mjai_to_deaka(tile136_to_mjai(a.tile)) == want_d:
                return a
    if obs is not None and state is not None:
        return match_mjai_to_legal(obs, action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx))
    for a in legal:
        if a.action_type == riichienv.ActionType.PASS:
            return a
    return legal[0]


def match_mjai_to_legal(obs, mjai_dict: dict):
    """Map an MJAI reaction dict to a legal riichienv.Action with safe fallbacks."""
    mjai_str = json.dumps(mjai_dict, separators=(",", ":"))
    act = obs.select_action_from_mjai(mjai_str)
    if act is not None:
        return act

    # Fallback matching by action_type + tile
    legal = obs.legal_actions()
    mtype = mjai_dict.get("type")
    if mtype == "hora":
        for a in legal:
            if a.action_type in (riichienv.ActionType.TSUMO, riichienv.ActionType.RON):
                return a
    if mtype == "reach":
        for a in legal:
            if a.action_type == riichienv.ActionType.RIICHI:
                return a
    if mtype == "none":
        for a in legal:
            if a.action_type == riichienv.ActionType.PASS:
                return a
    if mtype == "dahai":
        want_pai = mjai_dict.get("pai", "")
        want_deaka = mjai_to_deaka(want_pai)
        for a in legal:
            if a.action_type == riichienv.ActionType.DISCARD and tile136_to_mjai(a.tile) == want_pai:
                return a
        for a in legal:
            if a.action_type == riichienv.ActionType.DISCARD and mjai_to_deaka(tile136_to_mjai(a.tile)) == want_deaka:
                return a
    if mtype in ("pon", "chi", "daiminkan", "ankan", "kakan"):
        type_map = {
            "pon": riichienv.ActionType.PON,
            "chi": riichienv.ActionType.CHI,
            "daiminkan": riichienv.ActionType.DAIMINKAN,
            "ankan": riichienv.ActionType.ANKAN,
            "kakan": riichienv.ActionType.KAKAN,
        }
        want_t = type_map[mtype]
        want_consumed = sorted(mjai_to_deaka(x) for x in mjai_dict.get("consumed", []))
        for a in legal:
            if a.action_type == want_t:
                got_consumed = sorted(mjai_to_deaka(tile136_to_mjai(x)) for x in a.consume_tiles)
                if not want_consumed or got_consumed == want_consumed:
                    return a
        for a in legal:
            if a.action_type == want_t:
                return a
    if mtype == "ryukyoku":
        for a in legal:
            if a.action_type == riichienv.ActionType.KYUSHU_KYUHAI:
                return a

    # Ultimate safe fallback: PASS if available else first legal
    for a in legal:
        if a.action_type == riichienv.ActionType.PASS:
            return a
    return legal[0]


def _self_test():
    """Run 1 complete 4-player East game with 4 Mortal agents at different difficulties."""
    model = MortalModel.get()
    env = riichienv.RiichiEnv(game_mode="4p-red-east")
    obs_map = env.reset()
    states = [libriichi.state.PlayerState(i) for i in range(4)]
    step_id = 0
    synced_step = [-1, -1, -1, -1]
    diffs = ["konten", "saint", "master", "expert"]

    def sync_player(p: int, obs):
        if synced_step[p] == step_id:
            return
        for ev_str in obs.new_events():
            states[p].update(ev_str)
        synced_step[p] = step_id

    steps = 0
    t0 = time.time()
    while not env.done():
        actions = {}
        for p, obs in obs_map.items():
            sync_player(p, obs)
            res = model.evaluate_state(states[p], p, diffs[p])
            actions[p] = match_mjai_to_legal(obs, res["mjai"])
        obs_map = env.step(actions)
        step_id += 1
        steps += 1
        if steps > 5000:
            raise RuntimeError("Game exceeded 5000 steps")

    dt = time.time() - t0
    print(f"4xMortal East game finished cleanly in {steps} steps ({dt:.2f}s)!")
    print("Final scores:", env.scores(), "ranks:", env.ranks())


if __name__ == "__main__":
    _self_test()
