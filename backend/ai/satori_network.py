"""Satori 2.0 inference modules. Only policy_scores is captured for CUDA replay."""
from itertools import permutations
from typing import NamedTuple

import torch
from torch import Tensor, nn
from torch.nn import functional as F

ACTION_SPACE = 46
COMPONENTS = ("speed", "shape", "value", "risk", "residual")
OBS_CHANNELS = 1012
OBS_WIDTH = 34
CONV_CHANNELS = 192
NUM_BLOCKS = 40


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


class Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.encoder = _ResNet()
        self.actv = nn.Mish(inplace=True)

    def forward(self, obs: Tensor) -> Tensor:
        return self.actv(self.encoder(obs))


def centered(x, mask):
    active = mask.unsqueeze(2)
    z = x.masked_fill(~active, 0.)
    mean = z.sum(1, keepdim=True) / active.sum(1, keepdim=True).clamp_min(1)
    return (z - mean).masked_fill(~active, 0.)


OUTCOME_COMPONENTS = ("p_win", "p_deal_in_now", "p_deal_in_round", "ev_rank")


def contrast(x, mask):
    return centered(x.unsqueeze(-1), mask).squeeze(-1)


DISCARD_TILE34 = torch.tensor([*range(34), 4, 13, 22], dtype=torch.long)


DISCARD_IS_RED = torch.tensor([0.] * 34 + [1.] * 3, dtype=torch.float32)


class V21Output(NamedTuple):
    q: Tensor
    attr: Tensor
    outcomes: Tensor


def encode_with_spatial(brain: Encoder, obs):
    x = obs
    for i, layer in enumerate(brain.encoder.net):
        x = layer(x)
        if i == 42:  # stem, 40 blocks, BN, Mish. Layer 43 projects to 32.
            spatial = x
    return brain.actv(x), spatial


def project(n, width):
    return nn.Sequential(nn.Linear(n, width), nn.LayerNorm(width), nn.Mish())


class Residual(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.block = nn.Sequential(project(width, width), nn.Linear(width, width))

    def forward(self, x):
        return x + self.block(x)


def tile_net(n, outputs, depth):
    return nn.Sequential(project(n, 256), *(Residual(256) for _ in range(depth)),
                         nn.Linear(256, outputs))


def broadcast(ctx):
    return ctx[:, None].expand(-1, 37, -1)


class OutcomeHead(nn.Module):
    def __init__(self):
        super().__init__()
        self.base_trunk = nn.Sequential(project(1024, 512), Residual(512))
        self.base = nn.Linear(512, 3)
        self.out_ctx = project(1024, 128)
        self.disc_adv_net = tile_net(323, 3, 1)
        self.special_adv_net = nn.Sequential(project(521, 128), nn.Linear(128, 27))
        self.cal_win = nn.Parameter(torch.tensor([1., 0.]), requires_grad=False)
        self.cal_fut = nn.Parameter(torch.tensor([1., 0.]), requires_grad=False)

    def logits(self, phi, tiles, mask, q, now):
        h = self.base_trunk(phi)
        q = q.detach()
        x = torch.cat((tiles, broadcast(self.out_ctx(phi)), q[:, :37, None],
                       now.detach().unsqueeze(-1)), -1)
        special = self.special_adv_net(torch.cat((h, q[:, 37:]), -1))
        adv = centered(torch.cat((self.disc_adv_net(x), special.reshape(-1, 9, 3)), 1), mask)
        return self.base(h)[:, None] + adv, adv

    def forward(self, phi, tiles, mask, q, now):
        logits, _ = self.logits(phi, tiles, mask, q, now)
        w, f, r = logits.unbind(-1)
        win = torch.sigmoid(self.cal_win[0]*w + self.cal_win[1])
        future = torch.sigmoid(self.cal_fut[0]*f + self.cal_fut[1])
        immediate = F.pad(now, (0, 9))
        # Equivalent to 1-(1-now)*(1-future), avoiding cancellation for tiny now.
        total = (immediate + (1-immediate)*future).clamp_max(1.)
        return torch.stack((win, immediate, total, 1 + 3*r.sigmoid()), -1).masked_fill(
            ~mask[..., None], 0.)


class SatoriV21Head(nn.Module):
    def __init__(self):
        super().__init__()
        self.register_buffer("slots", DISCARD_TILE34.clone(), persistent=False)
        self.register_buffer("red", DISCARD_IS_RED.clone(), persistent=False)
        self.policy_head = nn.Linear(1024, 46)
        nn.init.zeros_(self.policy_head.weight)
        nn.init.zeros_(self.policy_head.bias)
        self.imm_ctx = project(1024, 128)
        self.imm_head = tile_net(321, 1, 1)
        self.imm_cal_scale = nn.Parameter(torch.tensor(1.), requires_grad=False)
        self.imm_cal_bias = nn.Parameter(torch.tensor(0.), requires_grad=False)
        self.outcome_head = OutcomeHead()
        self.attr_ctx = project(1024, 128)
        self.attr_head = tile_net(322, 4, 2)

    def policy(self, phi, mask):
        return contrast(self.policy_head(phi), mask)

    def tiles(self, spatial):
        tile = spatial.index_select(2, self.slots).transpose(1, 2)
        return torch.cat((tile, self.red[None, :, None].expand(len(tile), -1, -1)), -1)

    def imm_logits(self, phi, tiles):
        return self.imm_head(torch.cat((tiles, broadcast(self.imm_ctx(phi))), -1)).squeeze(-1)

    def immediate(self, phi, tiles, mask):
        logits = self.imm_logits(phi, tiles)
        return (self.imm_cal_scale*logits + self.imm_cal_bias).sigmoid() * mask[:, :37]

    def discard_parts(self, phi, tiles, mask, now):
        x = torch.cat((tiles, broadcast(self.attr_ctx(phi)), now.detach().unsqueeze(-1)), -1)
        return centered(self.attr_head(x), mask[:, :37])

    def forward(self, phi, spatial, mask):
        q = self.policy(phi, mask)
        tiles = self.tiles(spatial)
        now = self.immediate(phi, tiles, mask)
        outcomes = self.outcome_head(phi, tiles, mask, q, now)
        parts = F.pad(self.discard_parts(phi, tiles, mask, now), (0, 0, 0, 9))
        # Reconstruct the policy score for display only. Special slots have no attribution.
        residual = q.detach() - parts.sum(-1)
        return V21Output(q, torch.cat((parts, residual[..., None]), -1), outcomes)


PERMS = list(permutations(range(4)))


def expected_utility(probs, pts=(6., 4., 2., 0.)):
    return probs @ probs.new_tensor(pts)


def expected_ranks(probs):
    return expected_utility(probs, (1., 2., 3., 4.))


class MahjongGRP(nn.Module):
    def __init__(self):
        super().__init__()
        self.gru = nn.GRU(7, 64, num_layers=2, batch_first=True)
        self.head = nn.Sequential(nn.Linear(64, 64), nn.Mish(), nn.Linear(64, 24))
        self.register_buffer("perms", torch.tensor(PERMS))
        self.register_buffer("marginals", F.one_hot(self.perms, 4).flatten(1).float())

    def forward(self, x, hidden=None, *, return_hidden=False):
        y, hidden = self.gru(x, hidden)
        logits = self.head(y)
        return (logits, hidden) if return_hidden else logits

    def step(self, x, hidden=None):
        """One [B,7] snapshot. The returned hidden state can be reused across branches."""
        logits, hidden = self(x.unsqueeze(1), hidden, return_hidden=True)
        return logits[:, 0], hidden

    def rank_probs(self, logits):
        weights = logits.softmax(-1)
        return (weights @ self.marginals.to(weights)).unflatten(-1, (4, 4))

    expected_ranks = staticmethod(expected_ranks)
    expected_utility = staticmethod(expected_utility)

    @torch.inference_mode()
    def delta(self, next_x, hidden):
        """Next minus current expected ranks from a cached prefix. Negative improves."""
        current = self.head(hidden[-1])
        future, _ = self.step(next_x, hidden)
        return expected_ranks(self.rank_probs(future)) - expected_ranks(self.rank_probs(current))


class BeliefLogits(NamedTuple):
    shanten_logits: Tensor
    wait_logits: Tensor
    furiten_logits: Tensor
    dora_raw: Tensor


class BeliefOutput(NamedTuple):
    shanten_probs: Tensor
    p_tenpai: Tensor
    expected_shanten: Tensor
    p_wait_given_tenpai: Tensor
    p_wait_uncond: Tensor
    p_furiten_given_tenpai: Tensor
    expected_dora: Tensor
    union_wait_danger: Tensor


class OpponentBeliefHead(nn.Module):
    def __init__(self, drop=.2):
        super().__init__()
        self.trunk = nn.Sequential(nn.Linear(1051, 256), nn.LayerNorm(256), nn.GELU(),
                                   nn.Dropout(drop), Residual(256), nn.Linear(256, 128),
                                   nn.LayerNorm(128), nn.GELU())
        self.shanten = nn.Linear(128, 21)
        self.wait = nn.Linear(128, 102)
        self.furiten = nn.Linear(128, 3)
        self.dora = nn.Linear(128, 3)
        self.register_buffer("temp_shanten", torch.ones(3))
        for kind in ("wait", "furiten"):
            self.register_buffer(f"cal_{kind}_scale", torch.ones(3))
            self.register_buffer(f"cal_{kind}_bias", torch.zeros(3))

    def forward(self, phi, vis_ctx):
        h = self.trunk(torch.cat((phi, vis_ctx), -1))
        return BeliefLogits(self.shanten(h).unflatten(-1, (3, 7)),
                            self.wait(h).unflatten(-1, (3, 34)), self.furiten(h), self.dora(h))

    def calibrated(self, raw):
        s, w, f, d = raw
        return BeliefLogits(s / self.temp_shanten[:, None],
                            w * self.cal_wait_scale[:, None] + self.cal_wait_bias[:, None],
                            f * self.cal_furiten_scale + self.cal_furiten_bias, d)

    def probabilities(self, raw):
        s, w, f, d = self.calibrated(raw)
        probs = s.softmax(-1)
        tenpai = probs[..., 0]
        waits = w.sigmoid()
        uncond = (tenpai[..., None] * waits).clamp(0., 1.)
        return BeliefOutput(probs, tenpai, (probs * torch.arange(7, device=s.device)).sum(-1),
                            waits, uncond, f.sigmoid(), F.softplus(d), 1 - (1 - uncond).prod(1))

    def predict(self, phi, vis_ctx):
        return self.probabilities(self(phi, vis_ctx))


class Satori2Network(nn.Module):
    def __init__(self):
        super().__init__()
        self.brain = Encoder().requires_grad_(False).eval()
        self.head = SatoriV21Head()
        self.belief = OpponentBeliefHead()
        self.grp = MahjongGRP().requires_grad_(False).eval()

    def train(self, mode=True):
        super().train(mode)
        self.brain.eval()
        self.grp.eval()
        return self

    def policy_scores(self, obs, mask):
        return self.head.policy(self.brain(obs), mask)

    def forward(self, obs, mask, vis_ctx=None):
        phi, spatial = encode_with_spatial(self.brain, obs)
        out = self.head(phi, spatial, mask)
        return out, None if vis_ctx is None else self.belief.predict(phi, vis_ctx)
