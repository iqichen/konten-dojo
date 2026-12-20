import json
import os
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from queue import LifoQueue
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import riichi
import riichienv
import torch
from torch import Tensor, nn

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEIGHTS_PATH = os.path.join(BASE_DIR, "weights", "s42-inference.pth")

# Pure Mortal-S42 (v4) architecture constants
OBS_CHANNELS = 1012
OBS_WIDTH = 34
ACTION_SPACE = 46
CONV_CHANNELS = 192
NUM_BLOCKS = 40
DISP_TEMP = 0.85  # Softmax display temperature calibrated for Mortal-S42 Q-scale
Q_BEST_MAX = 0.10  # Unified 妙手 threshold (q_loss <= 0.10)
Q_BAD_MIN = 1.00   # Unified 恶手 threshold (q_loss >= 1.00)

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
        "label": "魂天 (满血 Mortal-S42)",
        "short": "魂天",
        "epsilon": 0.0,
        "temp": 0.15,
        "top_p": 1.0,
    },
    "saint": {
        "label": "雀圣 (微扰动)",
        "short": "雀圣",
        "epsilon": 0.30,
        "temp": 0.60,
        "top_p": 0.88,
    },
    "master": {
        "label": "雀豪 (中等难度)",
        "short": "雀豪",
        "epsilon": 0.55,
        "temp": 1.20,
        "top_p": 0.90,
    },
    "expert": {
        "label": "雀杰 (入门难度)",
        "short": "雀杰",
        "epsilon": 0.80,
        "temp": 2.10,
        "top_p": 0.92,
    },
}


# ---------------------------------------------------------------------------
# Standalone Mortal-S42 (v4) PyTorch network (zero upstream/mortal dependency)
# ---------------------------------------------------------------------------
class _ChannelAttention(nn.Module):
    def __init__(self, channels: int = CONV_CHANNELS, ratio: int = 16):
        super().__init__()
        self.shared_mlp = nn.Sequential(
            nn.Linear(channels, channels // ratio, bias=True),
            nn.Mish(inplace=True),
            nn.Linear(channels // ratio, channels, bias=True),
        )

    def forward(self, x: Tensor) -> Tensor:
        avg_out = self.shared_mlp(x.mean(-1))
        max_out = self.shared_mlp(x.amax(-1))
        weight = (avg_out + max_out).sigmoid()
        return weight.unsqueeze(-1) * x


class _ResBlock(nn.Module):
    def __init__(self, channels: int = CONV_CHANNELS):
        super().__init__()
        self.res_unit = nn.Sequential(
            nn.BatchNorm1d(channels, momentum=0.01, eps=1e-3),
            nn.Mish(inplace=True),
            nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm1d(channels, momentum=0.01, eps=1e-3),
            nn.Mish(inplace=True),
            nn.Conv1d(channels, channels, kernel_size=3, padding=1, bias=False),
        )
        self.ca = _ChannelAttention(channels)

    def forward(self, x: Tensor) -> Tensor:
        return self.ca(self.res_unit(x)) + x


class _ResNet(nn.Module):
    def __init__(self):
        super().__init__()
        blocks = [_ResBlock(CONV_CHANNELS) for _ in range(NUM_BLOCKS)]
        layers = [
            nn.Conv1d(OBS_CHANNELS, CONV_CHANNELS, kernel_size=3, padding=1, bias=False),
            *blocks,
            nn.BatchNorm1d(CONV_CHANNELS, momentum=0.01, eps=1e-3),
            nn.Mish(inplace=True),
            nn.Conv1d(CONV_CHANNELS, 32, kernel_size=3, padding=1),
            nn.Mish(inplace=True),
            nn.Flatten(),
            nn.Linear(32 * OBS_WIDTH, 1024),
        ]
        self.net = nn.Sequential(*layers)

    def forward(self, x: Tensor) -> Tensor:
        return self.net(x)


class S42Brain(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = _ResNet()
        self.actv = nn.Mish(inplace=True)

    def forward(self, obs: Tensor) -> Tensor:
        return self.actv(self.encoder(obs))


class S42DQN(nn.Module):
    def __init__(self):
        super().__init__()
        self.net = nn.Linear(1024, 1 + ACTION_SPACE)

    def forward(self, phi: Tensor, mask: Tensor) -> Tensor:
        v, a = self.net(phi).split((1, ACTION_SPACE), dim=-1)
        a_sum = a.masked_fill(~mask, 0.0).sum(-1, keepdim=True)
        mask_sum = mask.sum(-1, keepdim=True)
        a_mean = a_sum / mask_sum
        return (v + a - a_mean).masked_fill(~mask, -torch.inf)


def _sample_top_p(logits: Tensor, p: float) -> int:
    if p >= 1.0:
        return int(torch.distributions.Categorical(logits=logits).sample().item())
    if p <= 0.0:
        return int(logits.argmax(-1).item())
    probs = logits.softmax(-1)
    probs_sort, probs_idx = probs.sort(-1, descending=True)
    probs_sum = probs_sort.cumsum(-1)
    probs_sort[probs_sum - probs_sort > p] = 0.0
    sampled = probs_idx.gather(-1, probs_sort.multinomial(1)).squeeze(-1)
    return int(sampled.item())


# ---------------------------------------------------------------------------
# Ultra-fast Rust v4 observation capture wrapper (releases GIL for threading)
# ---------------------------------------------------------------------------
_ZERO_Q = [0.0] * ACTION_SPACE
_FALSE_MASK = [False] * ACTION_SPACE


class _CaptureEngine:
    engine_type = "mortal"
    version = 4
    is_oracle = False
    enable_rule_based_agari_guard = False
    name = "s42-cap"

    __slots__ = ("enable_quick_eval", "obs", "mask", "kan_obs", "kan_mask")

    def __init__(self, quick_eval: bool = True):
        self.enable_quick_eval = quick_eval
        self.obs: Optional[np.ndarray] = None
        self.mask: Optional[np.ndarray] = None
        self.kan_obs: Optional[np.ndarray] = None
        self.kan_mask: Optional[np.ndarray] = None

    def react_batch(self, obs, masks, _invisible_obs):
        n = len(obs)
        if n == 1:
            self.kan_obs = None
            self.kan_mask = None
            self.obs = obs[0]
            self.mask = masks[0]
        else:
            # Rust packs [kan_select, normal] when 2+ kan choices exist
            self.kan_obs = obs[0]
            self.kan_mask = masks[0]
            self.obs = obs[-1]
            self.mask = masks[-1]
        acts = [45 if m[45] else int(np.argmax(m)) for m in masks]
        return acts, [_ZERO_Q] * n, [_FALSE_MASK] * n, [True] * n


class V4PlayerState:
    """High-performance Mortal v4 PlayerState wrapper backed by prebuilt Rust riichi.mjai.Bot.

    - Non-acting updates run with can_act=False (<0.004ms pure Rust, zero SinglePlayerTables cost).
    - Acting events can be queued via queue_events() and encoded in parallel across CPU cores
      (Rust releases the Python GIL during v4 SinglePlayerTables feature computation!).
    """

    __slots__ = ("_cap", "_bot", "_pending_evs", "last_discard_actor")

    def __init__(self, seat: int, quick_eval: bool = True):
        self._cap = _CaptureEngine(quick_eval=quick_eval)
        self._bot = riichi.mjai.Bot(self._cap, int(seat))
        self._pending_evs: List[str] = []
        self.last_discard_actor: int = 0

    def _track_actor(self, ev_str: str):
        if '"dahai"' in ev_str:
            pos = ev_str.find('"actor"')
            if pos >= 0:
                colon = ev_str.find(":", pos + 7)
                if colon >= 0:
                    j = colon + 1
                    while j < len(ev_str) and ev_str[j] == " ":
                        j += 1
                    if j < len(ev_str) and "0" <= ev_str[j] <= "3":
                        self.last_discard_actor = ord(ev_str[j]) - 48

    def _reset_cap(self):
        cap = self._cap
        cap.obs = None
        cap.mask = None
        cap.kan_obs = None
        cap.kan_mask = None

    def update(self, ev_str: str):
        """Immediately update Rust state WITHOUT v4 feature encoding."""
        if self._pending_evs:
            self.flush_only()
        self._track_actor(ev_str)
        self._reset_cap()
        self._bot.react(ev_str, can_act=False)

    def update_events(self, ev_strs: List[str], encode_last: bool = False):
        """Feed a sequence of MJAI JSON strings, encoding ONLY the final event when encode_last=True."""
        if self._pending_evs:
            ev_strs = self._pending_evs + list(ev_strs)
            self._pending_evs = []
        if not ev_strs:
            return
        bot = self._bot
        last_i = len(ev_strs) - 1
        for i, s in enumerate(ev_strs):
            self._track_actor(s)
            if i < last_i or not encode_last:
                bot.react(s, can_act=False)
            else:
                self._reset_cap()
                bot.react(s, can_act=True)
        if not encode_last:
            self._reset_cap()

    def queue_events(self, ev_strs: List[str]):
        """Defer event ingestion + v4 feature encoding to the parallel thread pool in evaluate_batch."""
        if ev_strs:
            self._pending_evs.extend(ev_strs)

    def flush_only(self):
        if not self._pending_evs:
            return
        evs = self._pending_evs
        self._pending_evs = []
        bot = self._bot
        for s in evs:
            self._track_actor(s)
            bot.react(s, can_act=False)
        self._reset_cap()

    def flush_and_encode(self) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        """Run any queued events and capture the v4 (1012, 34) feature tensor (GIL released in Rust)."""
        if self._pending_evs:
            evs = self._pending_evs
            self._pending_evs = []
            bot = self._bot
            last_i = len(evs) - 1
            for i, s in enumerate(evs):
                self._track_actor(s)
                if i < last_i:
                    bot.react(s, can_act=False)
                else:
                    self._reset_cap()
                    bot.react(s, can_act=True)
        return self._cap.obs, self._cap.mask

    @property
    def has_pending(self) -> bool:
        return bool(self._pending_evs)

    @property
    def cached_obs(self) -> Optional[np.ndarray]:
        return self._cap.obs

    @property
    def cached_mask(self) -> Optional[np.ndarray]:
        return self._cap.mask

    @property
    def cached_kan_obs(self) -> Optional[np.ndarray]:
        return self._cap.kan_obs

    @property
    def cached_kan_mask(self) -> Optional[np.ndarray]:
        return self._cap.kan_mask

    # Transparent proxy to underlying Rust PlayerState properties/methods
    @property
    def _rs(self):
        if self._pending_evs:
            self.flush_only()
        return self._bot.state

    @property
    def akas_in_hand(self):
        return self._rs.akas_in_hand

    @property
    def shanten(self) -> int:
        return int(self._rs.shanten)

    @property
    def waits(self):
        return self._rs.waits

    @property
    def at_furiten(self) -> bool:
        return bool(self._rs.at_furiten)

    @property
    def at_turn(self) -> int:
        return int(self._rs.at_turn)

    @property
    def self_riichi_accepted(self) -> bool:
        return bool(self._rs.self_riichi_accepted)

    @property
    def self_riichi_declared(self) -> bool:
        return bool(self._rs.self_riichi_declared)

    def last_self_tsumo(self):
        return self._rs.last_self_tsumo()

    def last_kawa_tile(self):
        return self._rs.last_kawa_tile()

    def ankan_candidates(self):
        return self._rs.ankan_candidates()

    def kakan_candidates(self):
        return self._rs.kakan_candidates()


# ---------------------------------------------------------------------------
# Tile & action conversion helpers
# ---------------------------------------------------------------------------
def tile136_to_mjai(tid: int) -> str:
    if tid == 16:
        return "5mr"
    if tid == 52:
        return "5pr"
    if tid == 88:
        return "5sr"
    return TILE_NAMES_37[tid // 4]


def mjai_to_deaka(s: str) -> str:
    return s[:-1] if s.endswith("r") else s


def tile_next(s: str) -> str:
    d = mjai_to_deaka(s)
    return f"{int(d[0]) + 1}{d[1]}"


def tile_prev(s: str) -> str:
    d = mjai_to_deaka(s)
    return f"{int(d[0]) - 1}{d[1]}"


def akaize_if_5(s: str) -> str:
    return (s + "r") if s in ("5m", "5p", "5s") else s


def mjai_to_label(mj: dict, fallback_idx: int = 45) -> str:
    """Format a concrete MJAI action dict into a clear Chinese label with exact tile name(s)."""
    t = mj.get("type")
    if t == "dahai":
        p = mj.get("pai", "")
        return f"切 {TILE_CN.get(p, p)} ({p})"
    if t == "reach":
        p = mj.get("pai")
        return f"立直·切 {TILE_CN.get(p, p)} ({p})" if p else "立直"
    if t == "chi":
        p = mj.get("pai", "")
        cons = mj.get("consumed", [])
        c_str = "".join(cons)
        return f"吃 {TILE_CN.get(p, p)} ({c_str})" if c_str else f"吃 {TILE_CN.get(p, p)}"
    if t == "pon":
        p = mj.get("pai", "")
        return f"碰 {TILE_CN.get(p, p)} ({p})" if p else "碰"
    if t == "daiminkan":
        p = mj.get("pai", "")
        return f"大明杠 {TILE_CN.get(p, p)} ({p})" if p else "大明杠"
    if t == "ankan":
        cons = mj.get("consumed", [])
        p = cons[0] if cons else ""
        return f"暗杠 {TILE_CN.get(p, p)} ({p})" if p else "暗杠"
    if t == "kakan":
        p = mj.get("pai", "")
        return f"加杠 {TILE_CN.get(p, p)} ({p})" if p else "加杠"
    if t == "hora":
        return "自摸" if mj.get("actor") == mj.get("target") else "荣和"
    if t == "ryukyoku":
        return "九种九牌"
    if t == "none":
        return "跳过"
    if 0 <= fallback_idx <= 36:
        p = TILE_NAMES_37[fallback_idx]
        return f"切 {TILE_CN.get(p, p)} ({p})"
    return "跳过"


def action_idx_to_label(idx: int, state) -> str:
    if 0 <= idx <= 36:
        return f"切 {TILE_CN.get(TILE_NAMES_37[idx], TILE_NAMES_37[idx])} ({TILE_NAMES_37[idx]})"
    if idx == 37:
        return "立直"
    if idx in (38, 39, 40, 41, 42):
        try:
            if state is not None:
                mj = action_idx_to_mjai(idx, state, 0, None, None)
                if mj.get("type") != "none":
                    return mjai_to_label(mj, idx)
        except Exception:
            pass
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
        return "和牌"
    if idx == 44:
        return "九种九牌"
    return "跳过"


def action_idx_to_mjai(
    action_idx: int,
    state: V4PlayerState,
    actor: int,
    kan_tile_idx: Optional[int] = None,
    mask_row: Optional[np.ndarray] = None,
) -> dict:
    akas = state.akas_in_hand  # [bool, bool, bool] for 5m, 5p, 5s
    target_actor = state.last_discard_actor

    if 0 <= action_idx <= 36:
        pai = TILE_NAMES_37[action_idx]
        last_tsumo = state.last_self_tsumo()
        return {"type": "dahai", "actor": actor, "pai": pai, "tsumogiri": (last_tsumo == pai)}

    if action_idx == 37:
        return {"type": "reach", "actor": actor}

    if action_idx == 38:  # chi low
        pai = state.last_kawa_tile()
        first = tile_next(pai)
        second = tile_next(first)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("3m", "4m") and akas[0]) or (d in ("3p", "4p") and akas[1]) or (d in ("3s", "4s") and akas[2])
        consumed = [akaize_if_5(first), akaize_if_5(second)] if use_aka else [first, second]
        return {"type": "chi", "actor": actor, "target": target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 39:  # chi mid
        pai = state.last_kawa_tile()
        prev_t = tile_prev(pai)
        next_t = tile_next(pai)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("4m", "6m") and akas[0]) or (d in ("4p", "6p") and akas[1]) or (d in ("4s", "6s") and akas[2])
        consumed = [akaize_if_5(prev_t), akaize_if_5(next_t)] if use_aka else [prev_t, next_t]
        return {"type": "chi", "actor": actor, "target": target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 40:  # chi high
        pai = state.last_kawa_tile()
        last = tile_prev(pai)
        first = tile_prev(last)
        d = mjai_to_deaka(pai)
        use_aka = (d in ("6m", "7m") and akas[0]) or (d in ("6p", "7p") and akas[1]) or (d in ("6s", "7s") and akas[2])
        consumed = [akaize_if_5(first), akaize_if_5(last)] if use_aka else [first, last]
        return {"type": "chi", "actor": actor, "target": target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 41:  # pon
        pai = state.last_kawa_tile()
        d = mjai_to_deaka(pai)
        use_aka = (pai == "5m" and akas[0]) or (pai == "5p" and akas[1]) or (pai == "5s" and akas[2])
        consumed = [akaize_if_5(d), d] if use_aka else [d, d]
        return {"type": "pon", "actor": actor, "target": target_actor, "pai": pai, "consumed": consumed}

    if action_idx == 42:  # kan (daiminkan if pass is legal, else ankan/kakan)
        is_reaction = bool(mask_row[45]) if mask_row is not None else False
        ankans = state.ankan_candidates()
        kakans = state.kakan_candidates()
        if is_reaction:
            tile = state.last_kawa_tile()
            d = mjai_to_deaka(tile)
            consumed = [d, d, d] if tile.endswith("r") else [akaize_if_5(d), d, d]
            return {"type": "daiminkan", "actor": actor, "target": target_actor, "pai": tile, "consumed": consumed}

        if kan_tile_idx is not None and 0 <= kan_tile_idx <= 36:
            tile = mjai_to_deaka(TILE_NAMES_37[kan_tile_idx])
        elif ankans:
            tile = ankans[0]
        elif kakans:
            tile = kakans[0]
        else:
            return {"type": "none"}

        if mjai_to_deaka(tile) in [mjai_to_deaka(x) for x in ankans]:
            d = mjai_to_deaka(tile)
            consumed = [akaize_if_5(d), d, d, d] if d in ("5m", "5p", "5s") else [d, d, d, d]
            return {"type": "ankan", "actor": actor, "consumed": consumed}

        d = mjai_to_deaka(tile)
        use_aka = (d == "5m" and akas[0]) or (d == "5p" and akas[1]) or (d == "5s" and akas[2])
        if use_aka:
            return {"type": "kakan", "actor": actor, "pai": akaize_if_5(d), "consumed": [d, d, d]}
        return {"type": "kakan", "actor": actor, "pai": d, "consumed": [akaize_if_5(d), d, d] if d in ("5m", "5p", "5s") else [d, d, d]}

    if action_idx == 43:
        is_reaction = bool(mask_row[45]) if mask_row is not None else False
        return {"type": "hora", "actor": actor, "target": target_actor if is_reaction else actor}

    if action_idx == 44:
        return {"type": "ryukyoku"}

    return {"type": "none"}


# ---------------------------------------------------------------------------
# Pure Mortal-S42 (v4) High-Performance Inference Engine
# ---------------------------------------------------------------------------
_instance_lock = threading.Lock()


class MortalModel:
    _instance = None
    _CUDA_GRAPH_BUCKETS = (1, 16, 32, 64, 96, 192)

    def __init__(self, weights_path: str = WEIGHTS_PATH):
        env_dev = os.environ.get("MORTAL_DEVICE", "").strip().lower()
        mps_available = torch.backends.mps.is_available()
        if env_dev == "cpu":
            self.device = torch.device("cpu")
        elif env_dev == "mps":
            if not mps_available:
                raise RuntimeError("MORTAL_DEVICE=mps，但当前 PyTorch/系统不支持 MPS")
            self.device = torch.device("mps")
        elif env_dev.startswith("cuda") and torch.cuda.is_available():
            self.device = torch.device(env_dev)
        elif torch.cuda.is_available():
            self.device = torch.device("cuda")
        elif mps_available:
            self.device = torch.device("mps")
        else:
            self.device = torch.device("cpu")

        self.is_cuda = self.device.type == "cuda"
        self.is_mps = self.device.type == "mps"
        self._infer_lock = threading.Lock()
        self._staging = LifoQueue(maxsize=2)
        cap = self._CUDA_GRAPH_BUCKETS[-1]
        for _ in range(self._staging.maxsize):
            self._staging.put((
                torch.empty((cap, OBS_CHANNELS, OBS_WIDTH), dtype=torch.float32, pin_memory=self.is_cuda),
                torch.empty((cap, ACTION_SPACE), dtype=torch.bool, pin_memory=self.is_cuda),
            ))
        self._cuda_graphs: Dict[int, Dict[str, Any]] = {}
        self._graph_amp = False
        self.version = 4
        self.tag = "Mortal-S42"

        n_cpu = os.cpu_count() or 4
        self._enc_workers = min(12, max(4, n_cpu // 2)) if n_cpu >= 8 else max(4, n_cpu)
        self._encode_pool = ThreadPoolExecutor(max_workers=self._enc_workers, thread_name_prefix="s42-enc")

        # Hardware-adaptive batch/prefetch profile
        self.hw_profile = {
            "batch_rounds": 24 if self.is_cuda else 8,
            "prefetch_depth": 3 if self.is_cuda else 2,
            "rollout_chunk_cap": 0 if self.is_cuda else 90,
        }

        if self.is_mps:
            self.hw_profile.update({
                "batch_rounds": 24,
                "prefetch_depth": 3,
                "rollout_chunk_cap": 0,
            })

        self.pure_bf16 = False
        if self.is_cuda:
            torch.backends.cudnn.benchmark = False
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
            self.use_amp = os.environ.get("MORTAL_FP32", "").strip() != "1"
            self.amp_dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
            self.pure_bf16 = bool(self.use_amp and self.amp_dtype == torch.bfloat16)
            gpu_name = torch.cuda.get_device_name(self.device)
            prec = ("BF16" if self.pure_bf16 else "FP16") if self.use_amp else "FP32"
            self.device_label = f"{gpu_name} (CUDA {prec})"
        elif self.is_mps:
            self.use_amp = False
            self.amp_dtype = torch.float32
            self.device_label = "Apple Silicon (MPS FP32)"
        else:
            self.use_amp = False
            self.amp_dtype = torch.float32
            req_t = os.environ.get("MORTAL_CPU_THREADS", "").strip()
            if req_t.isdigit() and int(req_t) > 0:
                torch.set_num_threads(int(req_t))
            else:
                opt_t = min(12, max(4, n_cpu // 2)) if n_cpu >= 12 else n_cpu
                torch.set_num_threads(opt_t)
            self.device_label = f"CPU (FP32, {torch.get_num_threads()} 线程)"

        if not os.path.isfile(weights_path):
            raise FileNotFoundError(
                f"未找到 Mortal-S42 模型权重：{weights_path}\n"
                "请从 https://huggingface.co/haor/Mortal-S42 下载 weights/s42-inference.pth"
            )

        state = torch.load(weights_path, map_location="cpu", weights_only=True)
        self.brain = S42Brain().eval()
        self.dqn = S42DQN().eval()
        self.brain.load_state_dict(state["mortal"], strict=True)
        self.dqn.load_state_dict(state["current_dqn"], strict=True)

        if self.pure_bf16:
            self.brain.to(device=self.device, dtype=torch.bfloat16)
            self.dqn.to(device=self.device, dtype=torch.bfloat16)
        else:
            self.brain.to(self.device)
            self.dqn.to(self.device)

        if self.is_mps:
            try:
                self._check_mps_inference()
            except Exception as exc:
                self.device = torch.device("cpu")
                self.is_cuda = False
                self.is_mps = False
                self.hw_profile.update({
                    "batch_rounds": 8,
                    "prefetch_depth": 2,
                    "rollout_chunk_cap": 90,
                })
                self.use_amp = False
                self.amp_dtype = torch.float32
                req_t = os.environ.get("MORTAL_CPU_THREADS", "").strip()
                if req_t.isdigit() and int(req_t) > 0:
                    torch.set_num_threads(int(req_t))
                else:
                    opt_t = min(12, max(4, n_cpu // 2)) if n_cpu >= 12 else n_cpu
                    torch.set_num_threads(opt_t)
                self.device_label = f"CPU (FP32, {torch.get_num_threads()} 线程)"
                self.brain.to(self.device)
                self.dqn.to(self.device)
                print(f"[Mortal-S42] MPS 自检失败，已回退 CPU：{exc}", flush=True)

        if self.is_cuda:
            if os.environ.get("MORTAL_NO_CUDAGRAPH", "").strip() != "1":
                threading.Thread(
                    target=self._init_cuda_graphs,
                    daemon=True,
                    name="mortal-cudagraph-init",
                ).start()
            else:
                dummy_obs = np.zeros((1, OBS_CHANNELS, OBS_WIDTH), dtype=np.float32)
                dummy_mask = np.ones((1, ACTION_SPACE), dtype=np.bool_)
                self._forward_q_cpu(dummy_obs, dummy_mask)

        print(f"[Mortal-S42] 模型已就绪 -> {self.device_label} (Rust v4 并行编码: {self._enc_workers} 线程)", flush=True)

    def _check_mps_inference(self):
        obs = torch.zeros((1, OBS_CHANNELS, OBS_WIDTH), dtype=torch.float32, device=self.device)
        mask = torch.ones((1, ACTION_SPACE), dtype=torch.bool, device=self.device)
        with torch.inference_mode():
            self._forward_module(obs, mask).cpu()

    def _forward_module(self, obs_t: Tensor, mask_t: Tensor) -> Tensor:
        if self.pure_bf16:
            return self.dqn(self.brain(obs_t.to(torch.bfloat16)), mask_t).float()
        if self.is_cuda:
            with torch.amp.autocast(device_type="cuda", dtype=self.amp_dtype, enabled=self.use_amp):
                return self.dqn(self.brain(obs_t), mask_t).float()
        return self.dqn(self.brain(obs_t), mask_t)

    def _init_cuda_graphs(self):
        """Capture fixed-batch CUDA Graphs in the background (~8,500 pos/s on BF16) without blocking startup."""
        built: Dict[int, Dict[str, Any]] = {}
        try:
            s = torch.cuda.Stream(device=self.device)
            for cap in self._CUDA_GRAPH_BUCKETS:
                with self._infer_lock, torch.inference_mode():
                    prev_bench = torch.backends.cudnn.benchmark
                    try:
                        torch.backends.cudnn.benchmark = True
                        s.wait_stream(torch.cuda.current_stream(self.device))
                        static_obs = torch.zeros((cap, OBS_CHANNELS, OBS_WIDTH), dtype=torch.float32, device=self.device)
                        static_mask = torch.ones((cap, ACTION_SPACE), dtype=torch.bool, device=self.device)

                        with torch.cuda.stream(s):
                            for _ in range(2):
                                _ = self._forward_module(static_obs, static_mask)
                        torch.cuda.current_stream(self.device).wait_stream(s)

                        g = torch.cuda.CUDAGraph()
                        with torch.cuda.graph(g):
                            static_q = self._forward_module(static_obs, static_mask)

                        built[cap] = {
                            "graph": g,
                            "obs": static_obs,
                            "mask": static_mask,
                            "q": static_q,
                        }
                        torch.cuda.synchronize(self.device)
                    finally:
                        torch.backends.cudnn.benchmark = prev_bench
            with self._infer_lock:
                self._cuda_graphs = built
                self._graph_amp = self.use_amp
                if "CUDAGraph" not in self.device_label:
                    self.device_label = self.device_label.replace(")", " · CUDAGraph)")
            print("[Mortal-S42] CUDA Graph 后台加速已就绪", flush=True)
        except Exception as exc:
            with self._infer_lock:
                self._cuda_graphs.clear()
            print(f"[Mortal-S42] CUDA Graph 初始化降级为普通 CUDA: {exc}", flush=True)

    def _can_use_graphs(self) -> bool:
        return bool(self.is_cuda and self._cuda_graphs and self.use_amp == self._graph_amp)

    def _submit_chunk(self, obs: Tensor, mask: Tensor) -> Tensor:
        """The blocking result copy completes both transfers before staging reuse."""
        with self._infer_lock, torch.inference_mode():
            try:
                if self._can_use_graphs():
                    n = len(obs)
                    cap = next(c for c in self._CUDA_GRAPH_BUCKETS if c >= n)
                    entry = self._cuda_graphs[cap]
                    entry["obs"][:n].copy_(obs, non_blocking=True)
                    entry["mask"][:n].copy_(mask, non_blocking=True)
                    entry["graph"].replay()
                    return entry["q"][:n].cpu()
                if self.is_cuda:
                    obs = obs.to(self.device, non_blocking=True)
                    mask = mask.to(self.device, non_blocking=True)
                elif self.is_mps:
                    obs = obs.to(self.device)
                    mask = mask.to(self.device)
                return self._forward_module(obs, mask).cpu()
            except BaseException:
                if self.is_cuda:
                    torch.cuda.current_stream(self.device).synchronize()
                raise

    def forward_obs_batch(self, obs_np: np.ndarray, mask_np: np.ndarray) -> Tensor:
        """Return CPU Q values in input order for pre-encoded observations."""
        cap = self._CUDA_GRAPH_BUCKETS[-1]
        parts = []
        for i in range(0, len(obs_np), cap):
            obs = torch.from_numpy(np.ascontiguousarray(obs_np[i:i + cap], dtype=np.float32))
            mask = torch.from_numpy(np.ascontiguousarray(mask_np[i:i + cap], dtype=np.bool_))
            parts.append(self._submit_chunk(obs, mask))
        if not parts:
            return torch.empty((0, ACTION_SPACE), dtype=torch.float32)
        return parts[0] if len(parts) == 1 else torch.cat(parts)

    def _forward_q_cpu(self, obs_np: np.ndarray, mask_np: np.ndarray) -> Tensor:
        return self.forward_obs_batch(obs_np, mask_np)

    def _parallel_encode_into(
        self,
        states: List[V4PlayerState],
        dst_obs: np.ndarray,
        dst_mask: np.ndarray,
    ):
        """Encode all pending v4 states AND copy (1012, 34) tensors into dst buffers in parallel."""
        n = len(states)

        def _work(indices):
            for idx in indices:
                st = states[idx]
                obs, mask = st.flush_and_encode()
                if obs is not None and mask is not None:
                    dst_obs[idx] = obs
                    dst_mask[idx] = mask
                else:
                    # Safety fallback if Rust quick-eval skipped a forced 1-move turn
                    dst_obs[idx].fill(0.0)
                    dst_mask[idx].fill(False)
                if not dst_mask[idx].any():
                    dst_mask[idx, 45] = True

        if n >= 4:
            k = min(self._enc_workers, n)
            chunks = [range(i, n, k) for i in range(k)]
            futures = []
            try:
                for chunk in chunks:
                    futures.append(self._encode_pool.submit(_work, chunk))
            finally:
                # Even a partial submission or a failed worker must drain before reuse.
                wait(futures)
            for future in futures:
                future.result()
        else:
            _work(range(n))

    def _encode_and_forward(self, states: List[V4PlayerState]) -> Tuple[Tensor, np.ndarray]:
        cap = self._CUDA_GRAPH_BUCKETS[-1]
        masks = np.empty((len(states), ACTION_SPACE), dtype=np.bool_)
        parts = []
        if not states:
            return torch.empty((0, ACTION_SPACE), dtype=torch.float32), masks
        buf = self._staging.get()
        try:
            obs, mask = buf
            buf_obs, buf_mask = obs.numpy(), mask.numpy()
            for i in range(0, len(states), cap):
                chunk = states[i:i + cap]
                n = len(chunk)
                self._parallel_encode_into(chunk, buf_obs, buf_mask)
                masks[i:i + n] = buf_mask[:n]
                parts.append(self._submit_chunk(obs[:n], mask[:n]))
        finally:
            self._staging.put(buf)
        return (parts[0] if len(parts) == 1 else torch.cat(parts)), masks

    def _sample_action_idx(
        self,
        q_row: Tensor,
        mask_row: Tensor,
        greedy_idx: int,
        num_legal: int,
        difficulty: str,
    ) -> int:
        preset = DIFFICULTY_PRESETS.get(difficulty, DIFFICULTY_PRESETS["konten"])
        eps = preset["epsilon"]
        if eps > 0 and greedy_idx != 43 and num_legal > 1 and random.random() < eps:
            logits = (q_row / preset["temp"]).masked_fill(~mask_row, -torch.inf)
            return _sample_top_p(logits.unsqueeze(0), preset["top_p"])
        return greedy_idx

    def _resolve_kan_tile_idx(
        self,
        state: V4PlayerState,
        chosen_idx: int,
        mask_row: np.ndarray,
        force_check: bool = False,
    ) -> Optional[int]:
        if chosen_idx != 42 and not (force_check and bool(mask_row[42])):
            return None
        kf, km = state.cached_kan_obs, state.cached_kan_mask
        if kf is not None and km is not None and int(km.sum()) > 1:
            k_q = self._forward_q_cpu(np.expand_dims(kf, axis=0), np.expand_dims(km, axis=0))[0]
            return int(k_q.argmax(-1).item())
        return None

    @staticmethod
    def _build_candidates(
        state: V4PlayerState,
        actor: int,
        q_list: List[float],
        prob_list: List[float],
        mask_row: np.ndarray,
        kan_tile_idx: Optional[int],
    ) -> List[dict]:
        cands = []
        for idx in range(ACTION_SPACE):
            if mask_row[idx]:
                mj = action_idx_to_mjai(idx, state, actor, kan_tile_idx, mask_row)
                cands.append({
                    "idx": idx,
                    "label": mjai_to_label(mj, idx),
                    "mjai": mj,
                    "q": round(float(q_list[idx]), 3),
                    "prob": round(float(prob_list[idx]) * 100, 1),
                })
        cands.sort(key=lambda x: -x["q"])
        return cands

    @classmethod
    def get(cls) -> "MortalModel":
        if cls._instance is None:
            with _instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def evaluate_state(self, state: V4PlayerState, actor: int, difficulty: str = "konten") -> Dict[str, Any]:
        q_cpu, mask_np = self._encode_and_forward([state])
        q_out = q_cpu[0]
        mask = mask_np[0]
        mask_cpu = torch.as_tensor(mask, dtype=torch.bool)
        greedy_idx = int(q_out.argmax(-1).item())
        num_legal = int(mask.sum())
        chosen_idx = self._sample_action_idx(q_out, mask_cpu, greedy_idx, num_legal, difficulty)
        kan_tile_idx = self._resolve_kan_tile_idx(state, chosen_idx, mask, force_check=True)

        disp_logits = (q_out / DISP_TEMP).masked_fill(~mask_cpu, -torch.inf)
        disp_probs = torch.softmax(disp_logits, dim=-1).tolist()
        q_list = q_out.tolist()
        candidates = self._build_candidates(state, actor, q_list, disp_probs, mask, kan_tile_idx)

        return {
            "chosen_idx": chosen_idx,
            "greedy_idx": greedy_idx,
            "kan_tile_idx": kan_tile_idx,
            "best_q": float(q_list[greedy_idx]),
            "chosen_q": float(q_list[chosen_idx]),
            "q_all": q_list,
            "mask": [bool(x) for x in mask],
            "num_legal": num_legal,
            "mjai": action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx, mask),
            "top": candidates[:5],
            "candidates": candidates,
        }

    def _infer_batch_core(self, items: List[tuple]):
        """Shared batched forward + greedy/difficulty sampling across rollouts and puzzle generation."""
        states = [x[0] for x in items]
        q_cpu, mask_np = self._encode_and_forward(states)
        mask_cpu = torch.as_tensor(mask_np, dtype=torch.bool)
        greedy_all = q_cpu.argmax(dim=-1).tolist()
        chosen_all = greedy_all.copy()
        num_legal_all = mask_np.sum(axis=1).tolist()
        for i, (_, _, difficulty) in enumerate(items):
            preset = DIFFICULTY_PRESETS.get(difficulty, DIFFICULTY_PRESETS["konten"])
            eps = preset["epsilon"]
            if eps > 0 and greedy_all[i] != 43 and num_legal_all[i] > 1 and random.random() < eps:
                logits = (q_cpu[i] / preset["temp"]).masked_fill(~mask_cpu[i], -torch.inf)
                chosen_all[i] = _sample_top_p(logits.unsqueeze(0), preset["top_p"])
        return q_cpu, mask_cpu, mask_np, greedy_all, chosen_all, num_legal_all

    def evaluate_batch_indices(self, items: List[tuple]) -> List[Tuple[int, Optional[int]]]:
        """Ultra-fast batched rollout inference returning (chosen_idx, kan_tile_idx) with zero MJAI dict/JSON overhead."""
        if not items:
            return []
        _, _, mask_np, _, chosen_all, _ = self._infer_batch_core(items)
        return [
            (chosen_all[i], self._resolve_kan_tile_idx(items[i][0], chosen_all[i], mask_np[i], force_check=False))
            for i in range(len(items))
        ]

    def evaluate_batch(self, items: List[tuple], cand_filter=None) -> List[dict]:
        """Batched inference for puzzle generation; skips expensive candidate dict builds when cand_filter rejects a turn."""
        if not items:
            return []
        q_cpu, mask_cpu, mask_np, greedy_all, chosen_all, num_legal_all = self._infer_batch_core(items)
        disp_probs_np = torch.softmax((q_cpu / DISP_TEMP).masked_fill(~mask_cpu, -torch.inf), dim=-1).numpy()
        q_np = q_cpu.numpy()

        results = []
        for i, (state, actor, _) in enumerate(items):
            greedy_idx = int(greedy_all[i])
            chosen_idx = chosen_all[i]
            num_legal = num_legal_all[i]
            want_cands = num_legal >= 2 and greedy_idx != 43
            if want_cands and cand_filter is not None:
                want_cands = bool(cand_filter(q_np[i], disp_probs_np[i], mask_np[i]))
            kan_tile_idx = self._resolve_kan_tile_idx(state, chosen_idx, mask_np[i], force_check=want_cands)
            cands = (
                self._build_candidates(state, actor, q_np[i].tolist(), disp_probs_np[i].tolist(), mask_np[i], kan_tile_idx)
                if want_cands
                else []
            )
            results.append({
                "chosen_idx": chosen_idx,
                "kan_tile_idx": kan_tile_idx,
                "greedy_idx": greedy_idx,
                "num_legal": num_legal,
                "candidates": cands,
            })
        return results


_TID136_TO_IDX37 = tuple(
    34 if tid == 16 else (35 if tid == 52 else (36 if tid == 88 else tid // 4))
    for tid in range(136)
)
_IDX37_TO_T34 = tuple(4 if i == 34 else (13 if i == 35 else (22 if i == 36 else i)) for i in range(37))
_AT_DISCARD = riichienv.ActionType.DISCARD
_AT_RIICHI = riichienv.ActionType.RIICHI
_AT_CHI = riichienv.ActionType.CHI
_AT_PON = riichienv.ActionType.PON
_AT_KANS = (riichienv.ActionType.ANKAN, riichienv.ActionType.KAKAN, riichienv.ActionType.DAIMINKAN)
_AT_WINS = (riichienv.ActionType.TSUMO, riichienv.ActionType.RON)
_AT_KYUSHU = riichienv.ActionType.KYUSHU_KYUHAI
_AT_PASS = riichienv.ActionType.PASS


def riichienv_action_to_mortal_idx(act) -> int:
    """O(1) integer conversion from riichienv.Action to Mortal's 0..45 action index."""
    at = act.action_type
    if at == _AT_DISCARD:
        return _TID136_TO_IDX37[act.tile]
    if at == _AT_RIICHI:
        return 37
    if at == _AT_CHI:
        t34 = act.tile // 4
        c0, c1 = act.consume_tiles[0] // 4, act.consume_tiles[1] // 4
        if t34 < c0 and t34 < c1:
            return 38
        if t34 > c0 and t34 > c1:
            return 40
        return 39
    if at == _AT_PON:
        return 41
    if at in _AT_KANS:
        return 42
    if at in _AT_WINS:
        return 43
    if at == _AT_KYUSHU:
        return 44
    return 45


def match_idx_to_legal(
    legal: list,
    chosen_idx: int,
    kan_tile_idx: Optional[int] = None,
    obs=None,
    state: Optional[V4PlayerState] = None,
    actor: int = 0,
):
    """Direct O(len(legal)) integer action matching (zero string allocation on hot path)."""
    if chosen_idx == 42 and kan_tile_idx is not None and 0 <= kan_tile_idx <= 36:
        want_t34 = _IDX37_TO_T34[kan_tile_idx]
        for a in legal:
            if a.action_type in _AT_KANS:
                tid = a.tile if a.tile is not None else (a.consume_tiles[0] if a.consume_tiles else -1)
                if tid >= 0 and (tid // 4) == want_t34:
                    return a

    for a in legal:
        if riichienv_action_to_mortal_idx(a) == chosen_idx:
            return a

    if 0 <= chosen_idx <= 36:
        want_t34 = _IDX37_TO_T34[chosen_idx]
        for a in legal:
            if a.action_type == _AT_DISCARD and (a.tile // 4) == want_t34:
                return a
    if obs is not None and state is not None:
        return match_mjai_to_legal(obs, action_idx_to_mjai(chosen_idx, state, actor, kan_tile_idx, state.cached_mask))
    for a in legal:
        if a.action_type == _AT_PASS:
            return a
    return legal[0]


def match_mjai_to_legal(obs, mjai_dict: dict):
    """Map an MJAI reaction dict to a legal riichienv.Action with safe fallbacks."""
    mjai_str = json.dumps(mjai_dict, separators=(",", ":"))
    act = obs.select_action_from_mjai(mjai_str)
    if act is not None:
        return act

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

    for a in legal:
        if a.action_type == riichienv.ActionType.PASS:
            return a
    return legal[0]


def _self_test():
    """Run 1 complete 4-player East game with 4 Mortal-S42 agents at different difficulties."""
    model = MortalModel.get()
    env = riichienv.RiichiEnv(game_mode="4p-red-east")
    obs_map = env.reset()
    states = [V4PlayerState(i, quick_eval=False) for i in range(4)]
    diffs = ["konten", "saint", "master", "expert"]

    steps = 0
    t0 = time.time()
    while not env.done():
        actions = {}
        for p, obs in obs_map.items():
            evs = list(obs.new_events())
            legal = obs.legal_actions()
            if len(legal) == 1:
                states[p].update_events(evs, encode_last=False)
                actions[p] = legal[0]
            else:
                states[p].update_events(evs, encode_last=True)
                res = model.evaluate_state(states[p], p, diffs[p])
                actions[p] = match_idx_to_legal(legal, res["chosen_idx"], obs=obs, state=states[p], actor=p)
        obs_map = env.step(actions)
        steps += 1
        if steps > 5000:
            raise RuntimeError("Game exceeded 5000 steps")

    dt = time.time() - t0
    print(f"4xMortal-S42 East game finished cleanly in {steps} steps ({dt:.2f}s)!")
    print("Final scores:", env.scores(), "ranks:", env.ranks())


if __name__ == "__main__":
    _self_test()
