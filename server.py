import base64
import json
import logging
import os
import random
import socket
import sys
import threading
import time
import webbrowser
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import riichienv

from board_utils import (
    WIND_CN,
    compute_hand_shanten_waits,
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
from puzzle_gen import get_puzzle_bank
from review_paipu import review_paipu_to_png

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def _normalize_diffs(diffs: List[str]) -> List[str]:
    return [d if d in DIFFICULTY_PRESETS else "saint" for d in (list(diffs) + ["saint", "saint", "saint"])[:3]]


def compute_q_rating(q_loss_sum: float, decisions: int) -> int:
    """Unified 0..100 Mortal-S42 Q-loss rating shared with 一念之间."""
    if decisions <= 0:
        return 80
    avg_loss = q_loss_sum / decisions
    return int(round(max(0.0, min(100.0, 108.0 - avg_loss * 120.0))))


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
        human_seat: int = 0,
        init_state: Optional[dict] = None,
    ):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.game_mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
        self.human_seat = int(human_seat) % 4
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
        self._human_match_eval = {"decisions": 0, "top1_hits": 0, "bad_moves": 0, "q_loss_sum": 0.0, "recent": []}
        self._match_eval = [{"play": [], "luck": []} for _ in range(4)]
        self._undo_stack: List[dict] = []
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
        self.pending_round_summary: Optional[dict] = None
        self.last_hint: Optional[dict] = None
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
        is_best = (chosen_idx == res["greedy_idx"] or q_loss <= Q_BEST_MAX)
        is_bad = (q_loss >= Q_BAD_MIN)
        ev = self._round_eval
        ev["decisions"][seat] += 1
        if is_best:
            ev["top1_hits"][seat] += 1
        ev["q_loss_sum"][seat] += capped_loss
        if seat == self.human_seat:
            hme = self._human_match_eval
            hme["decisions"] += 1
            if is_best:
                hme["top1_hits"] += 1
            if is_bad:
                hme["bad_moves"] += 1
            hme["q_loss_sum"] += capped_loss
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
                play_scores.append(compute_q_rating(ev["q_loss_sum"][s], d))
                match_rates.append(round(100.0 * mr, 0))

        # Compute exact initial shanten for all 4 seats from start_kyoku
        init_shantens = [3, 3, 3, 3]
        start_ev = next((x for x in kyoku_slice if x.get("type") == "start_kyoku"), None)
        if start_ev is not None:
            for s in range(4):
                try:
                    ps = V4PlayerState(s, quick_eval=True)
                    ps.update(json.dumps(start_ev, separators=(",", ":")))
                    init_shantens[s] = int(ps.shanten)
                except Exception:
                    init_shantens[s] = 3

        # Compute luck score (10..99) per player
        dora_set = snap["dora_tiles"]
        ura_tiles = [dora_from_marker(m) for m in ura_markers]
        tsumo_winners = {he["actor"] for he in hora_evs if he["actor"] == he["target"]}
        ron_losers = {he["target"] for he in hora_evs if he["actor"] != he["target"]}
        winners_set = {he["actor"] for he in hora_evs}

        luck_scores = []
        luck_tags = []
        for s in range(4):
            luck = 50.0
            # 1) Starting hand quality (avg shanten ~3.4)
            sh = init_shantens[s]
            if sh <= 1:
                luck += 18
            elif sh == 2:
                luck += 11
            elif sh == 3:
                luck += 3
            elif sh == 4:
                luck -= 5
            else:
                luck -= 12

            # 2) Dora + Red 5 tiles held in final hand + melds
            all_tiles = list(snap["hands"][s])
            for m in snap["melds"][s]:
                all_tiles.extend(m.get("tiles", []))
            dora_cnt = sum(1 for t in all_tiles if t.endswith("r"))
            for dt in dora_set:
                dora_cnt += sum(1 for t in all_tiles if mjai_to_deaka(t) == dt)
            luck += (dora_cnt - 1) * 5.0

            # 3) Ura dora bonus for riichi winners
            if s in winners_set and ura_tiles:
                ura_hits = sum(sum(1 for t in all_tiles if mjai_to_deaka(t) == ut) for ut in ura_tiles)
                luck += ura_hits * 9.0

            # 4) Outcome luck (tsumo, AOE victim, good-play bad-beat)
            delta = total_deltas[s]
            if s in tsumo_winners:
                luck += 14 + min(12, delta / 1000.0)
            elif s in winners_set:
                luck += 8 + min(10, delta / 1200.0)
            elif tsumo_winners and delta < 0:
                # Victim of opponent's tsumo AOE without dealing in
                luck -= min(18, 6 + abs(delta) / 500.0)
            elif s in ron_losers:
                if play_scores[s] >= 82:
                    # Played great yet still got hit -> bad beat
                    luck -= min(18, 8 + abs(delta) / 1000.0)
                else:
                    luck -= 5

            sc_int = int(round(max(10.0, min(99.0, luck))))
            luck_scores.append(sc_int)
            if sc_int >= 78:
                luck_tags.append("欧皇")
            elif sc_int >= 62:
                luck_tags.append("顺风")
            elif sc_int >= 42:
                luck_tags.append("正常")
            elif sc_int >= 28:
                luck_tags.append("偏背")
            else:
                luck_tags.append("天谴")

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
                        self.human_stats["deal_ins"] += 1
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

            # Advance kyoku_start_idx to the next start_kyoku if it's already in log
            for offset, ev in enumerate(new_evs):
                abs_idx = self.mjai_cursor + offset
                if abs_idx > end_idx_in_log and ev.get("type") == "start_kyoku":
                    self.kyoku_start_idx = abs_idx
                    self._round_flags = {"riichi": False, "call": False}
                    self.human_stats["rounds"] += 1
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
            ended = self._process_new_log_events()
            if not ended and self._needs_bot_step():
                self._step_one_bot_unlocked()
            return self.get_ui_state()

    def continue_next_round(self):
        with self.lock:
            self.pending_round_summary = None
            self._undo_stack.clear()
            if self._needs_bot_step():
                self._step_one_bot_unlocked()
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
            self.last_hint = {
                "available": True,
                "model_tag": self.model.tag,
                "shanten": cur_sh,
                "top": res["top"],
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
        cur_play_score = compute_q_rating(self._round_eval["q_loss_sum"][h], d_h) if d_h > 0 else None
        hme = self._human_match_eval
        m_dec = hme["decisions"]
        match_play_score = compute_q_rating(hme["q_loss_sum"], m_dec) if m_dec > 0 else None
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
            standings = sorted(
                [
                    {
                        "seat": (s - h) % 4,
                        "name": self.names[s],
                        "difficulty": self.difficulties[s],
                        "score": sc[s],
                        "rank": rks[s],
                        "avg_play": round(sum(self._match_eval[s]["play"]) / max(1, len(self._match_eval[s]["play"])), 1),
                        "avg_luck": round(sum(self._match_eval[s]["luck"]) / max(1, len(self._match_eval[s]["luck"])), 1),
                    }
                    for s in range(4)
                ],
                key=lambda x: x["rank"],
            )
            game_over_info = {
                "standings": standings,
                "human_stats": self.human_stats,
            }

        ui_diffs = self._ui_diffs()
        return {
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


app = FastAPI(title="魂天道场 · 本地日麻决策与实战训练台")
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
    stage: str = "mid"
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


class ReviewPaipuReq(BaseModel):
    filename: str = "paipu.json"
    content_b64: str
    seat: Optional[int] = None


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/favicon.ico")
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "tiles", "Chun.svg"), media_type="image/svg+xml")


@app.get("/api/state")
def api_state():
    return get_session().get_ui_state()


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
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/review_paipu")
def api_review_paipu(req: ReviewPaipuReq):
    try:
        raw_bytes = base64.b64decode(req.content_b64)
        report, png_bytes = review_paipu_to_png(raw_bytes, out_path=None, seat=req.seat, model=MortalModel.get())
        stem = os.path.splitext(os.path.basename(req.filename or "paipu"))[0]
        return {
            "report": report,
            "image_b64": base64.b64encode(png_bytes).decode("ascii"),
            "download_name": f"复盘_{stem}.png",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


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

    logging.getLogger("uvicorn.access").addFilter(_QuietPollFilter())
    # Warm up Mortal weights BEFORE binding port and opening browser
    print("正在加载 Mortal-S42 (v4) 模型权重，请稍候...", flush=True)
    m = MortalModel.get()
    get_puzzle_bank().start_worker()
    print(f"模型加载完成 ({m.device_label})，正在启动本地服务 http://127.0.0.1:8765 ...", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=("127.0.0.1", 8765), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)
