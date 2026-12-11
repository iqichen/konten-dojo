import base64
from collections import OrderedDict
import gzip
import json
import logging
import os
import random
import re
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import riichienv

from board_utils import (
    aggregate_game_luck,
    compute_hand_shanten_waits,
    compute_kyoku_luck,
    compute_macro_play_bonus,
    compute_play_score,
    compute_ron_tiles,
    decision_leverage_weight,
    dora_from_marker,
    extract_hidden_hands,
    find_legal_idx,
    reconstruct_kyoku_state,
    rotate_kyoku_state,
    sort_tile_key,
)
from intent_analyzer import compute_discard_ukeire, count_visible_tiles
from mortal_engine import (
    DIFFICULTY_PRESETS,
    MortalModel,
    Q_BAD_MIN,
    Q_BEST_MAX,
    TILE_NAMES_37,
    V4PlayerState,
    action_idx_to_label,
    match_idx_to_legal,
    mjai_to_deaka,
    riichienv_action_to_mortal_idx,
    tile136_to_mjai,
)
from majsoul_bridge import build_majsoul_replay_spec
import paipu_store
from puzzle_gen import PuzzleBank, get_puzzle_bank
from review_paipu import evaluate_all_seats, load_paipu_bytes, round_label

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
APP_VERSION = "3.9.1"


def _normalize_diffs(diffs: List[str]) -> List[str]:
    return [d if d in DIFFICULTY_PRESETS else "saint" for d in (list(diffs) + ["saint", "saint", "saint"])[:3]]


def compute_q_rating(q_loss_sum: float, weight_sum: float) -> int:
    """Unified 0..100 Mortal-S42 Q-loss rating shared with review_paipu."""
    return compute_play_score(q_loss_sum, weight_sum)


_ACTION_KIND_MAP = {
    riichienv.ActionType.DISCARD: "discard",
    riichienv.ActionType.RIICHI: "riichi",
    riichienv.ActionType.PON: "pon",
    riichienv.ActionType.CHI: "chi",
    riichienv.ActionType.ANKAN: "ankan",
    riichienv.ActionType.KAKAN: "kakan",
    riichienv.ActionType.DAIMINKAN: "daiminkan",
    riichienv.ActionType.RON: "ron",
    riichienv.ActionType.TSUMO: "tsumo",
    riichienv.ActionType.PASS: "pass",
    riichienv.ActionType.KYUSHU_KYUHAI: "kyushu",
}


def action_to_ui(idx: int, act) -> dict:
    at = act.action_type
    t_str = tile136_to_mjai(act.tile) if act.tile is not None else None
    cons = [tile136_to_mjai(c) for c in act.consume_tiles]
    return {
        "idx": idx,
        "kind": _ACTION_KIND_MAP.get(at, str(at)),
        "tile": t_str,
        "tile_id": act.tile,
        "consume": cons,
    }


class GameSession:
    def __init__(
        self,
        game_mode: str = "4p-red-half",
        difficulties: Optional[List[str]] = None,
        auto_riichi_tsumogiri: bool = True,
        seed: Optional[int] = None,
        human_seat: Optional[int] = None,
        init_state: Optional[dict] = None,
    ):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.game_mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
        self.human_seat = (int(human_seat) % 4) if human_seat is not None else random.randint(0, 3)
        diffs = difficulties or ["saint", "saint", "saint"]
        self.difficulties = ["saint"] * 4
        self.names = [""] * 4
        self._apply_difficulties_unlocked(diffs)
        self.auto_riichi_tsumogiri = auto_riichi_tsumogiri
        self.seed = int(seed) if seed is not None else random.randint(1, 2147483647)
        self.init_state = dict(init_state) if init_state else None
        self.human_stats = {"rounds": 0, "wins": 0, "tsumos": 0, "deal_ins": 0, "riichis": 0, "calls": 0}
        self._round_flags = {"riichi": False, "call": False}
        self._round_eval = self._make_empty_round_eval()
        self._human_match_eval = {"decisions": 0, "top1_hits": 0, "bad_moves": 0, "q_loss_sum": 0.0, "weight_sum": 0.0, "recent": []}
        self._match_eval = [{"play": [], "luck": []} for _ in range(4)]
        self._undo_stack: List[dict] = []
        self._match_uid: str = f"dojo_{self.seed}_{uuid.uuid4().hex[:6]}"
        self._full_review_cache: Optional[dict] = None
        self._init_env_unlocked(fast_only=False)

    def _init_env_unlocked(self, fast_only: bool = False):
        self.replay_steps: List[Dict[str, int]] = []
        self.env = riichienv.RiichiEnv(game_mode=self.game_mode, seed=self.seed)
        self.obs_map = self.env.reset(**self.init_state) if self.init_state else self.env.reset()
        self._step_id = 0
        self._synced_step = [-1, -1, -1, -1]
        self.states = [V4PlayerState(i, quick_eval=False) for i in range(4)]
        self.mjai_cursor = 0
        self.kyoku_start_idx = 0
        self._pending_round_end_idx: Optional[int] = None
        self._pending_next_kyoku_idx: Optional[int] = None
        self.pending_round_summary: Optional[dict] = None
        self.last_hint: Optional[dict] = None
        self._full_review_cache = None
        self._sync_all_present(fast_only=fast_only)
        self._process_new_log_events()

    def _ui_order(self) -> List[int]:
        return [(self.human_seat + i) % 4 for i in range(4)]

    def _ui_diffs(self) -> List[str]:
        return [self.difficulties[(self.human_seat + i) % 4] for i in (1, 2, 3)]

    def _apply_difficulties_unlocked(self, diffs: List[str]):
        h = self.human_seat
        self.difficulties[h] = "human"
        self.names[h] = "你 (自家)"
        pos_names = ["下家", "对家", "上家"]
        for i in range(3):
            seat = (h + i + 1) % 4
            d = diffs[i] if i < len(diffs) and diffs[i] in DIFFICULTY_PRESETS else "saint"
            self.difficulties[seat] = d
            self.names[seat] = f"{DIFFICULTY_PRESETS[d]['short']} ({pos_names[i]})"

    @staticmethod
    def _make_empty_round_eval():
        return {
            "decisions": [0, 0, 0, 0],
            "top1_hits": [0, 0, 0, 0],
            "q_loss_sum": [0.0, 0.0, 0.0, 0.0],
            "weight_sum": [0.0, 0.0, 0.0, 0.0],
            "human_worst": None,
        }

    def _record_eval(self, seat: int, res: dict, chosen_idx: int):
        if res.get("num_legal", 0) <= 1:
            return
        q_all = res["q_all"]
        mask = res["mask"]
        best_q = res["best_q"]
        if 0 <= chosen_idx < len(q_all) and mask[chosen_idx]:
            chosen_q = float(q_all[chosen_idx])
        else:
            chosen_q = best_q
        q_loss = max(0.0, best_q - chosen_q)
        capped_loss = min(q_loss, 2.2)
        w = decision_leverage_weight(q_all, mask, res.get("num_legal", 0))
        is_best = (chosen_idx == res["greedy_idx"] or q_loss <= Q_BEST_MAX)
        is_bad = (q_loss >= Q_BAD_MIN)
        ev = self._round_eval
        ev["decisions"][seat] += 1
        if is_best:
            ev["top1_hits"][seat] += 1
        ev["q_loss_sum"][seat] += capped_loss * w
        ev["weight_sum"][seat] += w
        if seat == self.human_seat:
            hme = self._human_match_eval
            hme["decisions"] += 1
            if is_best:
                hme["top1_hits"] += 1
            if is_bad:
                hme["bad_moves"] += 1
            hme["q_loss_sum"] += capped_loss * w
            hme["weight_sum"] += w
            hme["recent"].append("ok" if is_best else ("bad" if is_bad else "mid"))
            if len(hme["recent"]) > 10:
                del hme["recent"][:-10]

            if is_bad:
                h = self.human_seat
                turn_num = max(1, int(self.states[h].at_turn))
                prev = ev["human_worst"]
                if prev is None or q_loss > prev["q_loss"]:
                    ev["human_worst"] = {
                        "turn": turn_num,
                        "you": action_idx_to_label(chosen_idx, self.states[h]),
                        "mortal": action_idx_to_label(res["greedy_idx"], self.states[h]),
                        "q_loss": round(q_loss, 2),
                    }

    def _compute_round_ratings(self, kyoku_slice: List[dict], snap: dict, hora_evs: List[dict], total_deltas: List[int], ura_markers: List[str]) -> dict:
        ev = self._round_eval
        play_scores = []
        match_rates = []
        decisions = list(ev["decisions"])
        for s in range(4):
            d = ev["decisions"][s]
            if d == 0:
                play_scores.append(80)
                match_rates.append(None)
            else:
                mr = ev["top1_hits"][s] / d
                play_scores.append(compute_q_rating(ev["q_loss_sum"][s], ev["weight_sum"][s]))
                match_rates.append(round(100.0 * mr, 0))

        # Compute 5-dimension Process Luck Score v2 (10..99) + initial shanten per player
        init_shantens = [3, 3, 3, 3]
        luck_scores = []
        luck_tags = []
        for s in range(4):
            lk = compute_kyoku_luck(kyoku_slice, s, hora_evs, total_deltas, ura_markers)
            init_shantens[s] = lk["init_shanten"]
            sc_int = lk["score"]
            luck_scores.append(sc_int)
            luck_tags.append(lk["tag"])
            self._match_eval[s]["play"].append(play_scores[s])
            self._match_eval[s]["luck"].append(sc_int)

        order = self._ui_order()
        return {
            "play_scores": [play_scores[s] for s in order],
            "match_rates": [match_rates[s] for s in order],
            "decisions": [decisions[s] for s in order],
            "luck_scores": [luck_scores[s] for s in order],
            "luck_tags": [luck_tags[s] for s in order],
            "init_shantens": [init_shantens[s] for s in order],
            "human_worst_mistake": ev["human_worst"],
        }

    def _step_env(self, actions: dict):
        step_rec = {}
        for p, act in actions.items():
            if p in self.obs_map:
                step_rec[str(p)] = find_legal_idx(self.obs_map[p], act)
        self.replay_steps.append(step_rec)
        self.obs_map = self.env.step(actions)
        self._step_id += 1

    def _replay_steps_unlocked(self, steps: List[Dict[str, int]]):
        total = len(steps)
        for idx_s, sr in enumerate(steps):
            if self.env.done():
                break
            actions = {}
            for p_str, act_idx in sr.items():
                p = int(p_str)
                if p not in self.obs_map:
                    raise HTTPException(status_code=400, detail=f"回放步骤 {idx_s} 座位不匹配")
                la = self.obs_map[p].legal_actions()
                if act_idx < 0 or act_idx >= len(la):
                    raise HTTPException(status_code=400, detail=f"回放步骤 {idx_s} 动作序号越界")
                actions[p] = la[act_idx]
            self._step_env(actions)
            self._sync_all_present(fast_only=(idx_s < total - 1))
            self._process_new_log_events()
            if self.pending_round_summary is not None and idx_s < total - 1:
                self.pending_round_summary = None

    def replay_from_steps(self, steps: List[Dict[str, int]]):
        """Deterministically fast-forward this session to an exported exact turn."""
        with self.lock:
            self._replay_steps_unlocked(steps)
            return self.get_ui_state()

    def _push_undo_snapshot(self):
        ev = self._round_eval
        self._undo_stack.append({
            "step_count": len(self.replay_steps),
            "human_stats": dict(self.human_stats),
            "round_flags": dict(self._round_flags),
            "round_eval": {
                "decisions": list(ev["decisions"]),
                "top1_hits": list(ev["top1_hits"]),
                "q_loss_sum": list(ev["q_loss_sum"]),
                "weight_sum": list(ev["weight_sum"]),
                "human_worst": dict(ev["human_worst"]) if ev["human_worst"] else None,
            },
            "human_match_eval": {
                **self._human_match_eval,
                "recent": list(self._human_match_eval["recent"]),
            },
            "match_eval": [{"play": list(m["play"]), "luck": list(m["luck"])} for m in self._match_eval],
        })

    def undo_last_human_action(self):
        """Rewind the current round back to the previous human decision point and roll back its eval."""
        with self.lock:
            if not self._undo_stack:
                raise HTTPException(status_code=400, detail="本局暂无可撤销的操作")
            snap = self._undo_stack.pop()
            target_steps = list(self.replay_steps[: snap["step_count"]])

            self._init_env_unlocked(fast_only=bool(target_steps))
            if target_steps:
                self._replay_steps_unlocked(target_steps)
            self._sync_all_present(fast_only=False)

            self.pending_round_summary = None
            self.human_stats = snap["human_stats"]
            self._round_flags = snap["round_flags"]
            self._round_eval = snap["round_eval"]
            self._human_match_eval = snap["human_match_eval"]
            self._match_eval = snap["match_eval"]
            return self.get_ui_state()

    def _sync_player(self, p: int, obs, fast_only: bool = False):
        if self._synced_step[p] == self._step_id:
            return
        evs = list(obs.new_events())
        do_enc = (not fast_only) and len(obs.legal_actions()) > 1
        self.states[p].update_events(evs, encode_last=do_enc)
        self._synced_step[p] = self._step_id

    def _sync_all_present(self, fast_only: bool = False):
        for p, obs in self.obs_map.items():
            self._sync_player(p, obs, fast_only=fast_only)

    def _process_new_log_events(self) -> bool:
        """Process new events from env.mjai_log. Returns True if a round just ended."""
        log = self.env.mjai_log
        if self.mjai_cursor >= len(log):
            return False

        new_evs = log[self.mjai_cursor:]
        round_ended = False
        hora_evs = []
        ryu_ev = None
        end_idx_in_log = None

        for offset, ev in enumerate(new_evs):
            abs_idx = self.mjai_cursor + offset
            t = ev.get("type")
            if t == "start_kyoku":
                if not round_ended:
                    self.kyoku_start_idx = abs_idx
                    self._round_flags = {"riichi": False, "call": False}
                    self.human_stats["rounds"] += 1
            elif t == "reach":
                if ev["actor"] == self.human_seat:
                    self._round_flags["riichi"] = True
            elif t in ("pon", "chi", "daiminkan", "ankan", "kakan"):
                if ev["actor"] == self.human_seat:
                    self._round_flags["call"] = True
            elif t == "hora":
                hora_evs.append(ev)
                round_ended = True
                end_idx_in_log = abs_idx
            elif t == "ryukyoku":
                ryu_ev = ev
                round_ended = True
                end_idx_in_log = abs_idx

        if round_ended:
            if self._round_flags["riichi"]:
                self.human_stats["riichis"] += 1
            if self._round_flags["call"]:
                self.human_stats["calls"] += 1

            # Reconstruct the exact board snapshot right before round end
            kyoku_slice = log[self.kyoku_start_idx : end_idx_in_log + 1]
            snap = reconstruct_kyoku_state(kyoku_slice)

            winners_info = []
            total_deltas = [0, 0, 0, 0]
            ura_markers = []
            if hora_evs:
                human_dealt_in = False
                for he in hora_evs:
                    actor = he["actor"]
                    target = he["target"]
                    deltas = he.get("deltas", [0, 0, 0, 0])
                    for i in range(4):
                        total_deltas[i] += deltas[i]
                    if he.get("ura_markers"):
                        ura_markers = list(he["ura_markers"])
                    is_tsumo = (actor == target)
                    if actor == self.human_seat:
                        self.human_stats["wins"] += 1
                        if is_tsumo:
                            self.human_stats["tsumos"] += 1
                    elif target == self.human_seat and not is_tsumo:
                        human_dealt_in = True
                    win_hand = list(snap["hands"][actor])
                    win_tile = snap["last_tile"]
                    if is_tsumo and win_tile and win_tile in win_hand:
                        win_hand.remove(win_tile)
                    win_hand.sort(key=sort_tile_key)
                    winners_info.append({
                        "actor": (actor - self.human_seat) % 4,
                        "actor_name": self.names[actor],
                        "target": (target - self.human_seat) % 4,
                        "target_name": self.names[target],
                        "is_tsumo": is_tsumo,
                        "delta": deltas[actor],
                        "hand": win_hand,
                        "win_tile": win_tile,
                        "melds": snap["melds"][actor],
                    })
                if human_dealt_in:
                    self.human_stats["deal_ins"] += 1
            elif ryu_ev:
                total_deltas = list(ryu_ev.get("deltas", [0, 0, 0, 0]))

            new_scores = [snap["scores"][i] + total_deltas[i] for i in range(4)]
            ratings = self._compute_round_ratings(kyoku_slice, snap, hora_evs, total_deltas, ura_markers)
            order = self._ui_order()
            self._round_eval = self._make_empty_round_eval()
            self.pending_round_summary = {
                "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局 {snap['honba']}本场",
                "is_ryukyoku": len(hora_evs) == 0,
                "winners": winners_info,
                "deltas": [total_deltas[s] for s in order],
                "scores": [new_scores[s] for s in order],
                "dora_markers": snap["dora_markers"],
                "dora_tiles": snap["dora_tiles"],
                "ura_markers": ura_markers,
                "ura_tiles": [dora_from_marker(m) for m in ura_markers],
                "all_hands": [sorted(snap["hands"][s], key=sort_tile_key) for s in order],
                "all_melds": [snap["melds"][s] for s in order],
                "ratings": ratings,
                "game_over": self.env.done(),
            }

            # Hold kyoku_start_idx on the finished round while settlement modal is open
            self._pending_round_end_idx = end_idx_in_log
            self._pending_next_kyoku_idx = None
            for offset, ev in enumerate(new_evs):
                abs_idx = self.mjai_cursor + offset
                if abs_idx > end_idx_in_log and ev.get("type") == "start_kyoku":
                    self._pending_next_kyoku_idx = abs_idx
                    break

        self.mjai_cursor = len(log)
        return round_ended

    def _is_human_auto_riichi_tsumogiri(self) -> bool:
        h = self.human_seat
        if h not in self.obs_map or not self.auto_riichi_tsumogiri:
            return False
        if not self.states[h].self_riichi_accepted:
            return False
        legal_h = self.obs_map[h].legal_actions()
        return len(legal_h) == 1 and legal_h[0].action_type == riichienv.ActionType.DISCARD

    def _needs_bot_step(self) -> bool:
        if self.env.done() or self.pending_round_summary is not None:
            return False
        self._sync_all_present()
        if self.human_seat not in self.obs_map:
            return True
        return self._is_human_auto_riichi_tsumogiri()

    def _step_one_bot_unlocked(self):
        """Advance exactly ONE visible move (discard/call/win/draw), skipping invisible PASS/reach-only ticks."""
        self.last_hint = None
        h = self.human_seat
        visible_types = {"dahai", "pon", "chi", "daiminkan", "ankan", "kakan", "hora", "ryukyoku"}
        safety = 0
        while self._needs_bot_step() and safety < 16:
            safety += 1
            log_before = len(self.env.mjai_log)
            actions = {}
            if h in self.obs_map and self._is_human_auto_riichi_tsumogiri():
                actions[h] = self.obs_map[h].legal_actions()[0]
            for p, obs in self.obs_map.items():
                if p == h:
                    continue
                legal_p = obs.legal_actions()
                if len(legal_p) == 1:
                    actions[p] = legal_p[0]
                    continue
                res = self.model.evaluate_state(self.states[p], p, self.difficulties[p])
                self._record_eval(p, res, res["chosen_idx"])
                actions[p] = match_idx_to_legal(legal_p, res["chosen_idx"], obs=obs, state=self.states[p], actor=p)
            self._step_env(actions)
            self._sync_all_present()
            new_evs = self.env.mjai_log[log_before:]
            ended = self._process_new_log_events()
            if ended:
                break
            if any(ev.get("type") in visible_types for ev in new_evs):
                break

    def step_one_bot(self):
        with self.lock:
            self._step_one_bot_unlocked()
            return self.get_ui_state()

    def apply_human_action(self, action_idx: int):
        with self.lock:
            h = self.human_seat
            if self.pending_round_summary is not None:
                raise HTTPException(status_code=400, detail="请先点击继续下一局")
            if self.env.done():
                raise HTTPException(status_code=400, detail="对局已结束")
            if h not in self.obs_map:
                return self.get_ui_state()

            self._sync_all_present()
            obs_h = self.obs_map[h]
            legal_h = obs_h.legal_actions()
            if action_idx < 0 or action_idx >= len(legal_h):
                raise HTTPException(status_code=400, detail="非法动作序号")

            self._push_undo_snapshot()
            self.last_hint = None
            chosen_act = legal_h[action_idx]
            if len(legal_h) > 1:
                try:
                    human_res = self.model.evaluate_state(self.states[h], h, "konten")
                    human_idx = riichienv_action_to_mortal_idx(chosen_act)
                    self._record_eval(h, human_res, human_idx)
                except Exception:
                    pass
            actions = {h: chosen_act}
            # Also get actions for any bots reacting simultaneously (e.g. concurrent Ron/Pon/Chi)
            for p, obs in self.obs_map.items():
                if p == h:
                    continue
                legal_p = obs.legal_actions()
                if len(legal_p) == 1:
                    actions[p] = legal_p[0]
                    continue
                res = self.model.evaluate_state(self.states[p], p, self.difficulties[p])
                self._record_eval(p, res, res["chosen_idx"])
                actions[p] = match_idx_to_legal(legal_p, res["chosen_idx"], obs=obs, state=self.states[p], actor=p)

            self._step_env(actions)
            self._sync_all_present()
            self._process_new_log_events()
            return self.get_ui_state()

    def continue_next_round(self):
        with self.lock:
            self.pending_round_summary = None
            if self._pending_next_kyoku_idx is not None:
                self.kyoku_start_idx = self._pending_next_kyoku_idx
                self._round_flags = {"riichi": False, "call": False}
                self.human_stats["rounds"] += 1
            self._pending_round_end_idx = None
            self._pending_next_kyoku_idx = None
            self._undo_stack.clear()
            return self.get_ui_state()

    def get_mortal_hint(self):
        with self.lock:
            h = self.human_seat
            if self.env.done() or h not in self.obs_map:
                return {"available": False, "top": []}
            self._sync_player(h, self.obs_map[h])
            legal_h = self.obs_map[h].legal_actions()
            cur_sh = int(riichienv.calculate_shanten(list(self.env.hands[h])))
            if len(legal_h) <= 1:
                top = []
                if legal_h:
                    idx0 = riichienv_action_to_mortal_idx(legal_h[0])
                    top = [{"idx": idx0, "label": action_idx_to_label(idx0, self.states[h]), "q": 0.0, "prob": 100.0}]
                self.last_hint = {
                    "available": True,
                    "model_tag": self.model.tag,
                    "shanten": cur_sh,
                    "top": top,
                }
                return self.last_hint
            res = self.model.evaluate_state(self.states[h], h, "konten")
            cands = res.get("candidates") or res["top"]
            if any(c.get("mjai", {}).get("type") == "reach" for c in cands):
                kyoku_slice = self.env.mjai_log[self.kyoku_start_idx :]
                expanded = get_puzzle_bank()._expand_riichi_candidates(cands, self.env, kyoku_slice, h)
                top = [
                    {"idx": c["idx"], "label": c["label"], "q": c["q"], "prob": c["prob"]}
                    for c in expanded[:5]
                ]
            else:
                top = res["top"]
            self.last_hint = {
                "available": True,
                "model_tag": self.model.tag,
                "shanten": cur_sh,
                "top": top,
            }
            return self.last_hint

    def set_difficulties(self, diffs: List[str]):
        with self.lock:
            self._apply_difficulties_unlocked(diffs)
            return self.get_ui_state()

    def get_ui_state(self) -> dict:
        h = self.human_seat
        order = self._ui_order()
        log = self.env.mjai_log
        if self.pending_round_summary is not None and self._pending_round_end_idx is not None:
            kyoku_evs = log[self.kyoku_start_idx : self._pending_round_end_idx + 1]
        else:
            kyoku_evs = log[self.kyoku_start_idx:]
        snap = reconstruct_kyoku_state(kyoku_evs)
        rot = rotate_kyoku_state(snap, h)

        human_hand = rot["human_hand"]
        legal_ui = []
        if not self.env.done() and self.pending_round_summary is None and h in self.obs_map:
            seen_legal = set()
            for idx, act in enumerate(self.obs_map[h].legal_actions()):
                item = action_to_ui(idx, act)
                if item["consume"]:
                    item["consume"] = sorted(item["consume"], key=sort_tile_key)
                dedup_key = (item["kind"], item["tile"], tuple(item["consume"]))
                if dedup_key in seen_legal:
                    continue
                seen_legal.add(dedup_key)
                legal_ui.append(item)

        shanten, waits = compute_hand_shanten_waits(list(self.env.hands[h]), self.states[h])

        # 1) Live unified Mortal-S42 Q-loss rating & stats for right sidebar
        d_h = self._round_eval["decisions"][h]
        cur_play_score = compute_q_rating(self._round_eval["q_loss_sum"][h], self._round_eval["weight_sum"][h]) if d_h > 0 else None
        hme = self._human_match_eval
        m_dec = hme["decisions"]
        match_play_score = compute_q_rating(hme["q_loss_sum"], hme["weight_sum"]) if m_dec > 0 else None
        my_score = snap["scores"][h]
        cur_rank = 1 + sum(1 for s in range(4) if s != h and snap["scores"][s] > my_score)
        live_eval = {
            "round_play_score": cur_play_score,
            "round_decisions": d_h,
            "match_play_score": match_play_score,
            "match_decisions": m_dec,
            "match_hits": hme["top1_hits"],
            "match_bad": hme["bad_moves"],
            "recent_10": list(hme["recent"]),
            "current_rank": cur_rank,
            "human_stats": dict(self.human_stats),
        }

        # 2) 0ms exact ukeire map & wait remaining counts (uses rotated board!)
        vis_counts = count_visible_tiles(rot)
        wait_counts = []
        if shanten == 0 and waits:
            for w in waits:
                w34 = TILE_NAMES_37.index(mjai_to_deaka(w))
                wait_counts.append({"pai": w, "rem": max(0, 4 - vis_counts[w34])})

        ukeire_map: Dict[str, dict] = {}
        waiting_bots = self._needs_bot_step()
        if not waiting_bots and not self.env.done() and self.pending_round_summary is None:
            seen_disc = set()
            for a in legal_ui:
                if a["kind"] == "discard" and a["tile"] and a["tile"] not in seen_disc:
                    seen_disc.add(a["tile"])
                    try:
                        ukeire_map[a["tile"]] = compute_discard_ukeire(rot, a["tile"], include_tiles=True, visible=vis_counts)
                    except Exception:
                        pass

        # 3) Exact genbutsu (现物) against any riichi opponents
        riichi_safe = []
        for ui_s in (1, 2, 3):
            eng_s = order[ui_s]
            if not snap["riichi_declared"][eng_s]:
                continue
            gen_set = {mjai_to_deaka(d["pai"]) for d in snap["discards"][eng_s]}
            seen_r = False
            for ev in kyoku_evs:
                et = ev.get("type")
                if et == "reach" and ev.get("actor") == eng_s:
                    seen_r = True
                elif seen_r and et == "dahai":
                    gen_set.add(mjai_to_deaka(ev["pai"]))
            safe_in_hand = []
            added_d = set()
            for p in human_hand:
                dp = mjai_to_deaka(p)
                if dp in gen_set and dp not in added_d:
                    safe_in_hand.append(p)
                    added_d.add(dp)
            riichi_safe.append({
                "seat": ui_s,
                "label": ["自家", "下家", "对家", "上家"][ui_s],
                "wind": rot["seat_winds"][ui_s],
                "safe_tiles": safe_in_hand,
            })

        game_over_info = None
        if self.env.done():
            sc = list(self.env.scores())
            rks = list(self.env.ranks())
            standings = []
            for s in range(4):
                g_luck = aggregate_game_luck(self._match_eval[s]["luck"])
                base_p = sum(self._match_eval[s]["play"]) / max(1, len(self._match_eval[s]["play"]))
                d_ins = self.human_stats["deal_ins"] if s == h else 0
                mb, mtag = compute_macro_play_bonus(g_luck, rks[s], sc[s], d_ins)
                standings.append({
                    "seat": (s - h) % 4,
                    "name": self.names[s],
                    "difficulty": self.difficulties[s],
                    "score": sc[s],
                    "rank": rks[s],
                    "avg_play": round(max(0.0, min(100.0, base_p + mb)), 1),
                    "avg_luck": g_luck,
                    "macro_tag": mtag,
                })
            standings.sort(key=lambda x: x["rank"])
            game_over_info = {
                "match_uid": self._match_uid,
                "standings": standings,
                "human_stats": self.human_stats,
            }

        ui_diffs = self._ui_diffs()
        return {
            "app_version": APP_VERSION,
            "game_mode": self.game_mode,
            "model_tag": self.model.tag,
            "difficulties": ui_diffs,
            "presets": DIFFICULTY_PRESETS,
            "names": [self.names[s] for s in order],
            "seat_winds": rot["seat_winds"],
            "round_label": rot["round_label"],
            "honba": rot["honba"],
            "kyotaku": rot["kyotaku"],
            "oya": rot["oya"],
            "live_left": rot["live_left"],
            "scores": rot["scores"],
            "dora_markers": rot["dora_markers"],
            "dora_tiles": rot["dora_tiles"],
            "riichi_declared": rot["riichi_declared"],
            "human_hand": human_hand,
            "has_drawn_gap": rot["has_drawn_gap"],
            "opp_hand_counts": rot["opp_hand_counts"],
            "melds": rot["melds"],
            "discards": rot["discards"],
            "last_actor": rot["last_actor"],
            "last_tile": rot["last_tile"],
            "turn": max(1, int(self.states[h].at_turn)),
            "legal_actions": [] if waiting_bots else legal_ui,
            "waiting_for_bots": waiting_bots,
            "shanten": shanten,
            "waits": waits,
            "wait_counts": wait_counts,
            "ukeire_map": ukeire_map,
            "riichi_safe": riichi_safe,
            "live_eval": live_eval,
            "at_furiten": bool(self.states[h].at_furiten),
            "pending_round_summary": self.pending_round_summary,
            "game_over": game_over_info,
            "hint": self.last_hint,
            "hidden_hands": extract_hidden_hands(self.env, h),
            "ron_tiles": compute_ron_tiles(self.env, h),
            "can_undo": len(self._undo_stack) > 0,
            "auto_riichi_tsumogiri": self.auto_riichi_tsumogiri,
            "replay": {
                "seed": self.seed,
                "game_mode": self.game_mode,
                "difficulties": ui_diffs,
                "pov_seat": h,
                "init_state": self.init_state,
                "steps": self.replay_steps,
            },
        }

    def export_full_game_mjai(self) -> dict:
        """Export the full live-play match as a `dojo_mjai` dict compatible with `review_paipu.py`."""
        with self.lock:
            all_evs = list(self.env.mjai_log)
            final_scores = [int(x) for x in self.env.scores()]
            names = list(self.names)
            human_seat = self.human_seat
            game_mode = self.game_mode
            match_uid = self._match_uid

        bakaze_map = {"E": 0, "S": 1, "W": 2, "N": 3}
        raw_rounds: List[List[dict]] = []
        cur: List[dict] = []
        for ev in all_evs:
            et = ev.get("type")
            if et == "start_kyoku":
                if cur:
                    raw_rounds.append(cur)
                cur = [ev]
            elif cur:
                cur.append(ev)
        if cur:
            raw_rounds.append(cur)

        rounds_out: List[dict] = []
        for ridx, evs in enumerate(raw_rounds, 1):
            sk = evs[0]
            chang = bakaze_map.get(sk.get("bakaze", "E"), 0)
            ju = max(0, int(sk.get("kyoku", 1)) - 1)
            ben = int(sk.get("honba", 0))
            liqibang = int(sk.get("kyotaku", 0))
            oya = int(sk.get("oya", 0))
            scores_start = [int(x) for x in (sk.get("scores") or [25000] * 4)]
            doras: List[str] = [sk["dora_marker"]] if sk.get("dora_marker") else []
            uras: List[str] = []
            deltas = [0, 0, 0, 0]
            hora_info: List[dict] = []
            has_end_kyoku = False

            for ev in evs[1:]:
                et = ev.get("type")
                if et == "dora" and ev.get("dora_marker"):
                    doras.append(ev["dora_marker"])
                elif et == "hora":
                    ev_deltas = [int(x) for x in (ev.get("deltas") or [0, 0, 0, 0])]
                    for i in range(4):
                        deltas[i] += ev_deltas[i]
                    if ev.get("ura_markers") and not uras:
                        uras = list(ev["ura_markers"])
                    hora_info.append({
                        "actor": int(ev.get("actor", 0)),
                        "target": int(ev.get("target", ev.get("actor", 0))),
                        "deltas": ev_deltas,
                    })
                elif et == "ryukyoku":
                    ev_deltas = [int(x) for x in (ev.get("deltas") or [0, 0, 0, 0])]
                    for i in range(4):
                        deltas[i] += ev_deltas[i]
                elif et == "end_kyoku":
                    has_end_kyoku = True

            if not has_end_kyoku:
                evs = list(evs) + [{"type": "end_kyoku"}]

            rounds_out.append({
                "idx": ridx,
                "label": round_label(chang, ju, ben),
                "chang": chang,
                "ju": ju,
                "ben": ben,
                "liqibang": liqibang,
                "oya": oya,
                "scores_start": scores_start,
                "dora_markers": doras,
                "ura_markers": uras,
                "deltas": deltas,
                "hora_info": hora_info,
                "events": evs,
            })

        room = "道场·半庄" if game_mode == "4p-red-half" else "道场·东风"
        return {
            "format": "dojo_mjai",
            "source": "dojo",
            "uuid": match_uid,
            "room": room,
            "players": names,
            "pov_seat": human_seat,
            "final_scores": final_scores,
            "rounds": rounds_out,
        }


app = FastAPI(title="魂天道场 · 本地日麻决策与实战训练台")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.middleware("http")
async def _response_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.headers.get("access-control-request-private-network"):
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    p = request.url.path
    if p == "/" or p.startswith("/static/js/") or p.startswith("/static/css/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_session: Optional[GameSession] = None


def get_session() -> GameSession:
    global _session
    if _session is None:
        _session = GameSession("4p-red-half", ["saint", "saint", "saint"])
    return _session


class NewGameReq(BaseModel):
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["saint", "saint", "saint"]
    auto_riichi_tsumogiri: bool = True


class ActionReq(BaseModel):
    action_idx: int


class DiffReq(BaseModel):
    difficulties: List[str]


class PuzzleReq(BaseModel):
    stage: str = "all"
    num_choices: int = 4


class ImportGameReq(BaseModel):
    seed: int
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["saint", "saint", "saint"]
    auto_riichi_tsumogiri: bool = True
    pov_seat: int = 0
    init_state: Optional[dict] = None
    steps: List[Dict[str, int]] = []
    max_choices: int = 2
    actual_idx: Optional[int] = None
    actual_label: Optional[str] = None


class ReviewPaipuReq(BaseModel):
    filename: str = "paipu.json"
    content_b64: str


class MajsoulImportJobReq(BaseModel):
    paipu_id: Optional[str] = None
    content_b64: Optional[str] = None
    mode: str = "puzzle"  # "puzzle" | "mistakes" | "play"
    pov_seat: int = 0
    player_name: str = ""
    wall_mode: str = "original"  # "original" | "random"
    items: List[dict] = []


class MajsoulLoadTurnReq(BaseModel):
    job_id: str
    item_index: int = 0
    target_mode: str = "puzzle"  # "puzzle" | "play"
    wall_mode: Optional[str] = None  # override job wall_mode ("original" | "random")
    num_choices: int = 4
    difficulties: List[str] = ["konten", "konten", "konten"]
    background: bool = False


class SavePaipuReq(BaseModel):
    category: str = "puzzle"  # "puzzle" | "play"
    payload: dict


class OpenSavedMajsoulReq(BaseModel):
    entry_id: str
    mode: str = "mistakes"  # "mistakes" | "puzzle" | "play"
    pov_seat: Optional[int] = None
    item_index: Optional[int] = None  # if single turn from seat's bads list
    wall_mode: str = "original"


class ImportPaipuUrlReq(BaseModel):
    url: str


class DeepAnalysisReq(BaseModel):
    puzzle_id: Optional[str] = None
    replay: Optional[dict] = None
    ranked: Optional[List[dict]] = None
    n_rollouts: Optional[int] = None


_import_lock = threading.Lock()
_paipu_cache: "OrderedDict[str, dict]" = OrderedDict()
_import_jobs: "OrderedDict[str, dict]" = OrderedDict()


def _cache_paipu_game(game: dict) -> str:
    pid = uuid.uuid4().hex[:12]
    with _import_lock:
        _paipu_cache[pid] = game
        while len(_paipu_cache) > 20:
            _paipu_cache.popitem(last=False)
    return pid


def _get_cached_paipu(paipu_id: Optional[str], content_b64: Optional[str]) -> tuple:
    with _import_lock:
        if paipu_id and paipu_id in _paipu_cache:
            _paipu_cache.move_to_end(paipu_id)
            return paipu_id, _paipu_cache[paipu_id]
    if content_b64:
        raw_bytes = base64.b64decode(content_b64)
        game = load_paipu_bytes(raw_bytes)
        pid = _cache_paipu_game(game)
        return pid, game
    raise HTTPException(status_code=404, detail="牌谱缓存已过期，请在雀魂页面重新点开该牌谱后再导入")


@app.get("/")
def index():
    with open(os.path.join(STATIC_DIR, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    html = re.sub(r"\?v=[^\"']+", f"?v={APP_VERSION}", html)
    html = re.sub(
        r'(<span id="brandVer"[^>]*>)v[^<]+(</span>)',
        rf"\g<1>v{APP_VERSION}\g<2>",
        html,
        count=1,
    )
    return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "tiles", "Chun.svg"), media_type="image/svg+xml")


@app.get("/konten-dojo.user.js")
def userscript_file():
    script_path = os.path.join(BASE_DIR, "scripts", "konten-dojo.user.js")
    if not os.path.isfile(script_path):
        raise HTTPException(status_code=404, detail="未找到油猴脚本文件")
    return FileResponse(
        script_path,
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/state")
def api_state():
    st = get_session().get_ui_state()
    st["deep_rollouts"] = PuzzleBank.DEEP_ROLLOUTS_GPU if getattr(MortalModel.get(), "is_cuda", False) else PuzzleBank.DEEP_ROLLOUTS_CPU
    return st


@app.post("/api/new_game")
def api_new_game(req: NewGameReq):
    global _session
    _session = GameSession(req.game_mode, req.difficulties, req.auto_riichi_tsumogiri)
    return _session.get_ui_state()


@app.post("/api/action")
def api_action(req: ActionReq):
    return get_session().apply_human_action(req.action_idx)


@app.post("/api/undo")
def api_undo():
    return get_session().undo_last_human_action()


@app.post("/api/step_bot")
def api_step_bot():
    return get_session().step_one_bot()


@app.post("/api/next_round")
def api_next_round():
    return get_session().continue_next_round()


@app.post("/api/hint")
def api_hint():
    return get_session().get_mortal_hint()


@app.post("/api/set_difficulty")
def api_set_difficulty(req: DiffReq):
    return get_session().set_difficulties(req.difficulties)


@app.post("/api/puzzle")
def api_puzzle(req: PuzzleReq):
    return get_puzzle_bank().get_puzzle(req.stage, req.num_choices)


@app.get("/api/puzzle_analysis/{puzzle_id}")
def api_puzzle_analysis(puzzle_id: str):
    return get_puzzle_bank().get_analysis(puzzle_id)


@app.post("/api/puzzle_deep_analysis")
def api_puzzle_deep_analysis(req: DeepAnalysisReq):
    try:
        return get_puzzle_bank().start_deep_analysis(
            puzzle_id=req.puzzle_id,
            replay=req.replay,
            ranked=req.ranked,
            n_rollouts=req.n_rollouts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/puzzle_cancel_analysis")
def api_puzzle_cancel_analysis():
    return get_puzzle_bank().cancel_active_analysis()


@app.post("/api/import_game")
def api_import_game(req: ImportGameReq):
    global _session
    sess = GameSession(
        req.game_mode,
        _normalize_diffs(req.difficulties),
        req.auto_riichi_tsumogiri,
        seed=req.seed,
        human_seat=req.pov_seat,
        init_state=req.init_state,
    )
    state = sess.replay_from_steps(req.steps)
    _session = sess
    return state


@app.post("/api/import_as_puzzle")
def api_import_as_puzzle(req: ImportGameReq):
    try:
        return get_puzzle_bank().build_puzzle_from_replay(
            seed=req.seed,
            game_mode=req.game_mode,
            pov_seat=req.pov_seat,
            steps=req.steps,
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.max_choices,
            init_state=req.init_state,
            must_include_idx=req.actual_idx,
            must_include_label=req.actual_label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _review_and_archive_paipu(
    raw_bytes: bytes,
    *,
    source_uuid: str = "",
    source: str = "majsoul",
    pov_override: Optional[int] = None,
) -> tuple[dict, Optional[dict]]:
    """Unified review + cache + archive pipeline shared by Tampermonkey upload and URL import."""
    game = load_paipu_bytes(raw_bytes)
    if pov_override is not None:
        game["pov_seat"] = int(pov_override) % 4
    pid = _cache_paipu_game(game)
    with get_puzzle_bank().pause_background():
        res = evaluate_all_seats(game, model=MortalModel.get())
    if pov_override is not None:
        res["pov_seat"] = int(pov_override) % 4
    res["paipu_id"] = pid
    entry = None
    try:
        entry = paipu_store.archive_majsoul(raw_bytes, res, source_uuid=source_uuid, source=source)
        res["archived_id"] = entry["id"]
    except Exception as arch_exc:
        print(f"[牌谱归档] 自动归档跳过: {arch_exc}", flush=True)
    return res, entry


@app.post("/api/review_all_seats")
def api_review_all_seats(req: ReviewPaipuReq):
    try:
        raw_bytes = base64.b64decode(req.content_b64)
        res, _ = _review_and_archive_paipu(raw_bytes, source="majsoul")
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/review_current_play")
def api_review_current_play():
    sess = get_session()
    if not sess.env.done():
        raise HTTPException(status_code=400, detail="当前对局尚未终局")
    if sess._full_review_cache is not None:
        return sess._full_review_cache
    try:
        payload = sess.export_full_game_mjai()
        if not payload.get("rounds"):
            raise ValueError("对局记录为空")
        raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        res, _ = _review_and_archive_paipu(
            raw_bytes,
            source_uuid=sess._match_uid,
            source="dojo",
            pov_override=sess.human_seat,
        )
        sess._full_review_cache = res
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"终局四家复盘失败：{exc}")


@app.get("/api/paipu/list")
def api_paipu_list(category: str = "all"):
    return {"entries": paipu_store.list_entries(category)}


@app.post("/api/paipu/save")
def api_paipu_save(req: SavePaipuReq):
    try:
        entry = paipu_store.save_dojo_snapshot(req.payload, req.category)
        return {"ok": True, "entry": entry}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/paipu/file/{entry_id}")
def api_paipu_file(entry_id: str):
    try:
        meta, raw = paipu_store.load_entry_bytes(entry_id)
        import json as _json
        return {"meta": meta, "payload": _json.loads(raw.decode("utf-8"))}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.delete("/api/paipu/{entry_id}")
def api_paipu_delete(entry_id: str):
    ok = paipu_store.delete_entry(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该牌谱记录")
    return {"ok": True}


@app.post("/api/paipu/import_url")
def api_paipu_import_url(req: ImportPaipuUrlReq):
    raw_url = (req.url or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="请粘贴天凤或雀魂牌谱链接")

    # Extract Tenhou log ID & optional tw=seat from URL or raw log ID
    log_id = None
    tw_seat: Optional[int] = None
    if "tenhou.net" in raw_url.lower():
        parsed = urllib.parse.urlparse(raw_url if "://" in raw_url else "https://" + raw_url)
        qs = urllib.parse.parse_qs(parsed.query)
        if "log" in qs and qs["log"]:
            log_id = qs["log"][0].strip()
        if "tw" in qs and qs["tw"]:
            try:
                tw_seat = int(qs["tw"][0]) % 4
            except ValueError:
                tw_seat = None
    else:
        m = re.search(r"(\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4,}-[0-9a-f]{8})", raw_url, re.I)
        if m:
            log_id = m.group(1)

    if not log_id:
        raise HTTPException(status_code=400, detail="未识别到有效的天凤牌谱链接（示例：https://tenhou.net/0/?log=...）")

    fetch_url = f"https://tenhou.net/0/log/?{urllib.parse.quote(log_id)}"
    try:
        http_req = urllib.request.Request(
            fetch_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KontenDojo",
                "Accept-Encoding": "gzip",
            },
        )
        with urllib.request.urlopen(http_req, timeout=15) as resp:
            raw_bytes = resp.read()
        if raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取天凤牌谱失败（请检查网络/代理）：{exc}")

    if not raw_bytes or b"<mjloggm" not in raw_bytes[:256]:
        raise HTTPException(status_code=400, detail="天凤返回内容不是有效的 .mjlog 牌谱（可能链接已失效或为三麻）")

    try:
        res, entry = _review_and_archive_paipu(
            raw_bytes,
            source_uuid=log_id,
            source="tenhou",
            pov_override=tw_seat,
        )
        return {"ok": True, "entry": entry, "review": res}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"天凤牌谱复盘失败：{exc}")


@app.post("/api/paipu/open_majsoul")
def api_paipu_open_majsoul(req: OpenSavedMajsoulReq):
    try:
        meta, raw = paipu_store.load_entry_bytes(req.entry_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if meta.get("category") != "majsoul":
        raise HTTPException(status_code=400, detail="该条目不是雀魂牌谱")
    game = load_paipu_bytes(raw)
    pid = _cache_paipu_game(game)

    seats = meta.get("seats") or []
    pov = int(req.pov_seat) if req.pov_seat is not None else int(meta.get("pov_seat", 0))
    s_rec = next((s for s in seats if int(s.get("seat", -1)) == pov), seats[0] if seats else None)
    if not s_rec or not s_rec.get("bads"):
        raise HTTPException(status_code=400, detail="该视角在本场没有可导入的恶手记录")

    bads = list(s_rec["bads"])
    if req.item_index is not None:
        idx = int(req.item_index)
        if idx < 0 or idx >= len(bads):
            raise HTTPException(status_code=400, detail="恶手索引越界")
        items = [bads[idx]]
    else:
        items = bads

    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "paipu_id": pid,
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "mistakes",
        "pov_seat": int(s_rec["seat"]) % 4,
        "player_name": s_rec.get("name") or "",
        "room": meta.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": items,
    }
    with _import_lock:
        _import_jobs[jid] = job
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)
    return {
        "job_id": jid,
        "mode": job["mode"],
        "pov_seat": job["pov_seat"],
        "player_name": job["player_name"],
        "room": job["room"],
        "wall_mode": job["wall_mode"],
        "items": job["items"],
    }


@app.post("/api/majsoul_import_job")
def api_majsoul_import_job(req: MajsoulImportJobReq):
    if not req.items:
        raise HTTPException(status_code=400, detail="没有可导入的对局巡目")
    pid, game = _get_cached_paipu(req.paipu_id, req.content_b64)
    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "paipu_id": pid,
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "puzzle",
        "pov_seat": int(req.pov_seat) % 4,
        "player_name": req.player_name or "",
        "room": game.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": list(req.items),
    }
    with _import_lock:
        _import_jobs[jid] = job
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)
    return {
        "job_id": jid,
        "url": f"http://127.0.0.1:8765/?import_job={jid}",
        "count": len(job["items"]),
    }


@app.get("/api/majsoul_import_job/{job_id}")
def api_get_majsoul_import_job(job_id: str):
    with _import_lock:
        job = _import_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="导入任务不存在或已过期，请从雀魂复盘面板重新点击导入")
    return {
        "job_id": job["job_id"],
        "mode": job["mode"],
        "pov_seat": job["pov_seat"],
        "player_name": job["player_name"],
        "room": job["room"],
        "wall_mode": job["wall_mode"],
        "items": job["items"],
    }


@app.post("/api/majsoul_load_turn")
def api_majsoul_load_turn(req: MajsoulLoadTurnReq):
    global _session
    with _import_lock:
        job = _import_jobs.get(req.job_id)
        game = _paipu_cache.get(job["paipu_id"]) if job else None
    if not job or not game:
        raise HTTPException(status_code=404, detail="导入任务或牌谱缓存已过期，请从雀魂重新点开导入")
    items = job["items"]
    idx = int(req.item_index)
    if idx < 0 or idx >= len(items):
        raise HTTPException(status_code=400, detail="错题索引越界")
    it = items[idx]
    w_mode = req.wall_mode if req.wall_mode in ("original", "random") else job["wall_mode"]
    try:
        spec = build_majsoul_replay_spec(
            game,
            round_idx=int(it["round_idx"]),
            ev_idx=int(it["ev_idx"]),
            pov_seat=int(job["pov_seat"]),
            wall_mode=w_mode,
            game_mode=("4p-red-east" if "东风" in str(game.get("room", "")) else "4p-red-half"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    meta = {
        "job_id": job["job_id"],
        "item_index": idx,
        "total_items": len(items),
        "room": job["room"],
        "player_name": job["player_name"],
        "wall_mode": w_mode,
        "label": it.get("label") or spec["meta"].get("round_label") or "",
        "turn": it.get("turn"),
        "actual": it.get("actual"),
        "best": it.get("best"),
        "q_loss": it.get("q_loss"),
    }

    if req.target_mode == "play":
        sess = GameSession(
            spec["game_mode"],
            _normalize_diffs(req.difficulties),
            True,
            seed=spec["seed"],
            human_seat=spec["pov_seat"],
            init_state=spec["init_state"],
        )
        state = sess.replay_from_steps(spec["steps"])
        _session = sess
        state["majsoul_meta"] = meta
        return state

    try:
        pz = get_puzzle_bank().build_puzzle_from_replay(
            seed=spec["seed"],
            game_mode=spec["game_mode"],
            pov_seat=spec["pov_seat"],
            steps=spec["steps"],
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.num_choices,
            init_state=spec["init_state"],
            background=req.background,
            must_include_idx=it.get("actual_idx"),
            must_include_label=it.get("actual"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    pz["majsoul_meta"] = meta
    return pz


class _QuietPollFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/puzzle_analysis/" not in record.getMessage()


def _open_browser_when_ready(host: str, port: int):
    """Wait until the HTTP server is actually listening, then open the browser."""
    url = f"http://{host}:{port}"
    for _ in range(120):
        try:
            with socket.create_connection((host, port), timeout=0.3):
                webbrowser.open(url)
                return
        except OSError:
            time.sleep(0.25)


if __name__ == "__main__":
    import uvicorn

    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(f"魂天道场 v{APP_VERSION}")
        except Exception:
            pass

    logging.getLogger("uvicorn.access").addFilter(_QuietPollFilter())
    print("=" * 62, flush=True)
    print(f"  魂天道场 v{APP_VERSION}  |  作者：B站UP主 忆灬曾经的过去", flush=True)
    print("  开源地址：https://github.com/iqichen/konten-dojo", flush=True)
    print("=" * 62, flush=True)
    # Warm up Mortal weights BEFORE binding port and opening browser
    print(f"魂天道场 v{APP_VERSION} · 正在加载 Mortal-S42 (v4) 模型权重，请稍候...", flush=True)
    m = MortalModel.get()
    get_puzzle_bank().start_worker()
    print(f"魂天道场 v{APP_VERSION} 就绪 ({m.device_label}) -> http://127.0.0.1:8765", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=("127.0.0.1", 8765), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)
