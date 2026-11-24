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
import mjai.mlibriichi as libriichi
import riichienv

from board_utils import (
    BAKAZE_MAP,
    WIND_CN,
    dora_from_marker,
    reconstruct_kyoku_state,
    sort_tile_key,
)
from intent_analyzer import compute_discard_ukeire, count_visible_tiles
from mortal_engine import (
    DIFFICULTY_PRESETS,
    MortalModel,
    TILE_CN,
    TILE_NAMES_37,
    action_idx_to_label,
    match_mjai_to_legal,
    mjai_to_deaka,
    riichienv_action_to_mortal_idx,
    tile136_to_mjai,
)
from puzzle_gen import get_puzzle_bank

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")


def action_to_ui(idx: int, act) -> dict:
    at = act.action_type
    t_str = tile136_to_mjai(act.tile) if act.tile is not None else None
    cons = [tile136_to_mjai(c) for c in act.consume_tiles]
    kind_map = {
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
    return {
        "idx": idx,
        "kind": kind_map.get(at, str(at)),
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
    ):
        self.lock = threading.Lock()
        self.model = MortalModel.get()
        self.game_mode = game_mode if game_mode in ("4p-red-half", "4p-red-east") else "4p-red-half"
        # seat 0 is human; seats 1,2,3 are Mortal bots
        diffs = difficulties or ["saint", "saint", "saint"]
        self.difficulties = ["human", diffs[0], diffs[1], diffs[2]]
        self.names = [
            "你 (自家)",
            f"Mortal·{DIFFICULTY_PRESETS[diffs[0]]['short']} (下家)",
            f"Mortal·{DIFFICULTY_PRESETS[diffs[1]]['short']} (对家)",
            f"Mortal·{DIFFICULTY_PRESETS[diffs[2]]['short']} (上家)",
        ]
        self.auto_riichi_tsumogiri = auto_riichi_tsumogiri
        self.seed = int(seed) if seed is not None else random.randint(1, 2147483647)
        self.replay_steps: List[Dict[str, int]] = []
        self.env = riichienv.RiichiEnv(game_mode=self.game_mode, seed=self.seed)
        self.obs_map = self.env.reset()
        self._step_id = 0
        self._synced_step = [-1, -1, -1, -1]
        self.states = [libriichi.state.PlayerState(i) for i in range(4)]
        self.mjai_cursor = 0
        self.kyoku_start_idx = 0
        self.pending_round_summary: Optional[dict] = None
        self.action_log: List[str] = []
        self.last_hint: Optional[dict] = None
        self.last_human_review: Optional[dict] = None
        self.human_stats = {"rounds": 0, "wins": 0, "tsumos": 0, "deal_ins": 0, "riichis": 0, "calls": 0}
        self._round_flags = {"riichi": False, "call": False}
        self._round_eval = self._make_empty_round_eval()
        self._match_eval = [{"play": [], "luck": []} for _ in range(4)]

        # Sync initial events (bots will step at 1s interval from frontend if not human's turn)
        self._sync_all_present()
        self._process_new_log_events()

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
        ev = self._round_eval
        ev["decisions"][seat] += 1
        if chosen_idx == res["greedy_idx"] or q_loss < 1e-4:
            ev["top1_hits"][seat] += 1
        ev["q_loss_sum"][seat] += min(q_loss, 4.0)
        if seat == 0:
            turn_num = int(self.states[0].at_turn) + 1
            you_lbl = action_idx_to_label(chosen_idx, self.states[0])
            mortal_lbl = action_idx_to_label(res["greedy_idx"], self.states[0])
            self.last_human_review = {
                "turn": turn_num,
                "you": you_lbl,
                "mortal": mortal_lbl,
                "is_best": (chosen_idx == res["greedy_idx"] or q_loss < 1e-4),
                "q_loss": round(q_loss, 2),
            }
            if q_loss >= 0.60:
                prev = ev["human_worst"]
                if prev is None or q_loss > prev["q_loss"]:
                    ev["human_worst"] = {
                        "turn": turn_num,
                        "you": you_lbl,
                        "mortal": mortal_lbl,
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
                avg_loss = ev["q_loss_sum"][s] / d
                mr = ev["top1_hits"][s] / d
                score = int(round(max(25.0, min(100.0, 100.0 - avg_loss * 16.0 - (1.0 - mr) * 18.0))))
                play_scores.append(score)
                match_rates.append(round(100.0 * mr, 0))

        # Compute exact initial shanten for all 4 seats from start_kyoku
        init_shantens = [3, 3, 3, 3]
        start_ev = next((x for x in kyoku_slice if x.get("type") == "start_kyoku"), None)
        if start_ev is not None:
            for s in range(4):
                try:
                    ps = libriichi.state.PlayerState(s)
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

        return {
            "play_scores": play_scores,
            "match_rates": match_rates,
            "decisions": decisions,
            "luck_scores": luck_scores,
            "luck_tags": luck_tags,
            "init_shantens": init_shantens,
            "human_worst_mistake": ev["human_worst"],
        }

    @staticmethod
    def _find_legal_idx(obs, chosen_act) -> int:
        key = (chosen_act.action_type, chosen_act.tile, tuple(chosen_act.consume_tiles))
        for i, la in enumerate(obs.legal_actions()):
            if (la.action_type, la.tile, tuple(la.consume_tiles)) == key:
                return i
        return 0

    def _step_env(self, actions: dict):
        step_rec = {}
        for p, act in actions.items():
            if p in self.obs_map:
                step_rec[str(p)] = self._find_legal_idx(self.obs_map[p], act)
        self.replay_steps.append(step_rec)
        self.obs_map = self.env.step(actions)
        self._step_id += 1

    def replay_from_steps(self, steps: List[Dict[str, int]]):
        """Deterministically fast-forward this session to an exported exact turn."""
        with self.lock:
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
                self._sync_all_present()
                self._process_new_log_events()
                if self.pending_round_summary is not None and idx_s < total - 1:
                    self.pending_round_summary = None
            self.action_log.append("📂 已从 JSON 精准复刻此对局，可继续打牌或问 Mortal")
            return self.get_ui_state()

    def _sync_player(self, p: int, obs):
        if self._synced_step[p] == self._step_id:
            return
        for ev_str in obs.new_events():
            self.states[p].update(ev_str)
        self._synced_step[p] = self._step_id

    def _sync_all_present(self):
        for p, obs in self.obs_map.items():
            self._sync_player(p, obs)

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
                    bk = BAKAZE_MAP.get(ev.get("bakaze", "E"), "东")
                    self.action_log.append(f"── {bk}{ev.get('kyoku',1)}局 {ev.get('honba',0)}本场 开始 ──")
            elif t == "reach":
                a = ev["actor"]
                if a == 0:
                    self._round_flags["riichi"] = True
                self.action_log.append(f"⚡ {self.names[a]} 宣言立直！")
            elif t in ("pon", "chi", "daiminkan", "ankan", "kakan"):
                a = ev["actor"]
                if a == 0:
                    self._round_flags["call"] = True
                cn = {"pon": "碰", "chi": "吃", "daiminkan": "大明杠", "ankan": "暗杠", "kakan": "加杠"}[t]
                pai = ev.get("pai") or (ev.get("consumed", [""])[0])
                self.action_log.append(f"🔔 {self.names[a]} {cn} {TILE_CN.get(pai, pai)}")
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
                    if actor == 0:
                        self.human_stats["wins"] += 1
                        if is_tsumo:
                            self.human_stats["tsumos"] += 1
                    elif target == 0 and not is_tsumo:
                        self.human_stats["deal_ins"] += 1
                    win_hand = sorted(list(snap["hands"][actor]), key=sort_tile_key)
                    win_tile = snap["last_tile"]
                    winners_info.append({
                        "actor": actor,
                        "actor_name": self.names[actor],
                        "target": target,
                        "target_name": self.names[target],
                        "is_tsumo": is_tsumo,
                        "delta": deltas[actor],
                        "hand": win_hand,
                        "win_tile": win_tile,
                        "melds": snap["melds"][actor],
                    })
                    kind_s = "自摸" if is_tsumo else f"荣和 {self.names[target]}"
                    self.action_log.append(f"🏆 {self.names[actor]} {kind_s} (+{deltas[actor]})")
            elif ryu_ev:
                total_deltas = list(ryu_ev.get("deltas", [0, 0, 0, 0]))
                self.action_log.append("🌊 本局流局")

            new_scores = [snap["scores"][i] + total_deltas[i] for i in range(4)]
            ratings = self._compute_round_ratings(kyoku_slice, snap, hora_evs, total_deltas, ura_markers)
            self._round_eval = self._make_empty_round_eval()
            self.last_human_review = None
            self.pending_round_summary = {
                "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局 {snap['honba']}本场",
                "is_ryukyoku": len(hora_evs) == 0,
                "winners": winners_info,
                "deltas": total_deltas,
                "scores": new_scores,
                "dora_markers": snap["dora_markers"],
                "ura_markers": ura_markers,
                "ura_tiles": [dora_from_marker(m) for m in ura_markers],
                "all_hands": [sorted(h, key=sort_tile_key) for h in snap["hands"]],
                "all_melds": snap["melds"],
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
                    bk = BAKAZE_MAP.get(ev.get("bakaze", "E"), "东")
                    self.action_log.append(f"── {bk}{ev.get('kyoku',1)}局 {ev.get('honba',0)}本场 开始 ──")
                    break

        self.mjai_cursor = len(log)
        if len(self.action_log) > 40:
            self.action_log = self.action_log[-40:]
        return round_ended

    def _is_human_auto_riichi_tsumogiri(self) -> bool:
        if 0 not in self.obs_map or not self.auto_riichi_tsumogiri:
            return False
        if not self.states[0].self_riichi_accepted:
            return False
        legal0 = self.obs_map[0].legal_actions()
        return len(legal0) == 1 and legal0[0].action_type == riichienv.ActionType.DISCARD

    def _needs_bot_step(self) -> bool:
        if self.env.done() or self.pending_round_summary is not None:
            return False
        self._sync_all_present()
        if 0 not in self.obs_map:
            return True
        return self._is_human_auto_riichi_tsumogiri()

    def _step_one_bot_unlocked(self):
        """Advance exactly ONE visible move (discard/call/win/draw), skipping invisible PASS/reach-only ticks."""
        self.last_hint = None
        visible_types = {"dahai", "pon", "chi", "daiminkan", "ankan", "kakan", "hora", "ryukyoku"}
        safety = 0
        while self._needs_bot_step() and safety < 16:
            safety += 1
            log_before = len(self.env.mjai_log)
            actions = {}
            if 0 in self.obs_map and self._is_human_auto_riichi_tsumogiri():
                actions[0] = self.obs_map[0].legal_actions()[0]
            for p, obs in self.obs_map.items():
                if p == 0:
                    continue
                res = self.model.evaluate_state(self.states[p], p, self.difficulties[p])
                self._record_eval(p, res, res["chosen_idx"])
                actions[p] = match_mjai_to_legal(obs, res["mjai"])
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
            if self.pending_round_summary is not None:
                raise HTTPException(status_code=400, detail="请先点击继续下一局")
            if self.env.done():
                raise HTTPException(status_code=400, detail="对局已结束")
            if 0 not in self.obs_map:
                return self.get_ui_state()

            self._sync_all_present()
            obs0 = self.obs_map[0]
            legal0 = obs0.legal_actions()
            if action_idx < 0 or action_idx >= len(legal0):
                raise HTTPException(status_code=400, detail="非法动作序号")

            self.last_hint = None
            chosen_act = legal0[action_idx]
            try:
                human_res = self.model.evaluate_state(self.states[0], 0, "konten")
                human_idx = riichienv_action_to_mortal_idx(chosen_act)
                self._record_eval(0, human_res, human_idx)
            except Exception:
                pass
            actions = {0: chosen_act}
            # Also get actions for any bots reacting simultaneously (e.g. concurrent Ron/Pon/Chi)
            for p, obs in self.obs_map.items():
                if p == 0:
                    continue
                res = self.model.evaluate_state(self.states[p], p, self.difficulties[p])
                self._record_eval(p, res, res["chosen_idx"])
                actions[p] = match_mjai_to_legal(obs, res["mjai"])

            self._step_env(actions)
            self._sync_all_present()
            ended = self._process_new_log_events()
            # Immediately let the next player (下家) play right after human's discard;
            # subsequent opponents (对家, 上家) will step every 1s via /api/step_bot.
            if not ended and self._needs_bot_step():
                self._step_one_bot_unlocked()
            return self.get_ui_state()

    def continue_next_round(self):
        with self.lock:
            self.pending_round_summary = None
            if self._needs_bot_step():
                self._step_one_bot_unlocked()
            return self.get_ui_state()

    def get_mortal_hint(self):
        with self.lock:
            if self.env.done() or 0 not in self.obs_map:
                return {"available": False, "top": []}
            self._sync_player(0, self.obs_map[0])
            res = self.model.evaluate_state(self.states[0], 0, "konten")
            self.last_hint = {
                "available": True,
                "model_tag": self.model.tag,
                "shanten": int(self.states[0].shanten),
                "top": res["top"],
            }
            return self.last_hint

    def set_difficulties(self, diffs: List[str]):
        with self.lock:
            for i in range(3):
                d = diffs[i] if diffs[i] in DIFFICULTY_PRESETS else "konten"
                self.difficulties[i + 1] = d
                pos_name = ["下家", "对家", "上家"][i]
                self.names[i + 1] = f"Mortal·{DIFFICULTY_PRESETS[d]['short']} ({pos_name})"
            return self.get_ui_state()

    def get_ui_state(self) -> dict:
        log = self.env.mjai_log
        kyoku_evs = log[self.kyoku_start_idx:]
        snap = reconstruct_kyoku_state(kyoku_evs)

        # Human hand sorted with newly drawn tile placed at far right
        human_hand = list(snap["hands"][0])
        drawn = snap["last_drawn"][0]
        if drawn and drawn in human_hand:
            human_hand.remove(drawn)
            human_hand.sort(key=sort_tile_key)
            human_hand.append(drawn)
            has_drawn_gap = True
        else:
            human_hand.sort(key=sort_tile_key)
            has_drawn_gap = False

        legal_ui = []
        if not self.env.done() and self.pending_round_summary is None and 0 in self.obs_map:
            for idx, act in enumerate(self.obs_map[0].legal_actions()):
                legal_ui.append(action_to_ui(idx, act))

        # Seat winds
        seat_winds = [WIND_CN[(s - snap["oya"]) % 4] for s in range(4)]

        # Human shanten & waits from libriichi
        shanten = int(self.states[0].shanten)
        waits_bool = list(self.states[0].waits)
        waits = [TILE_NAMES_37[i] for i, w in enumerate(waits_bool) if w]

        # Opponent hand counts (hidden tiles!)
        opp_hand_counts = [len(snap["hands"][s]) for s in range(4)]

        # 1) Live Mortal rating & stats for right sidebar
        d0 = self._round_eval["decisions"][0]
        if d0 > 0:
            avg_l0 = self._round_eval["q_loss_sum"][0] / d0
            mr0 = self._round_eval["top1_hits"][0] / d0
            cur_play_score = int(round(max(25.0, min(100.0, 100.0 - avg_l0 * 16.0 - (1.0 - mr0) * 18.0))))
            cur_match_rate = int(round(100.0 * mr0))
        else:
            cur_play_score = None
            cur_match_rate = None
        my_score = snap["scores"][0]
        cur_rank = 1 + sum(1 for s in range(1, 4) if snap["scores"][s] > my_score)
        hist_play = self._match_eval[0]["play"]
        live_eval = {
            "round_play_score": cur_play_score,
            "round_match_rate": cur_match_rate,
            "round_decisions": d0,
            "last_review": self.last_human_review,
            "current_rank": cur_rank,
            "match_avg_play": round(sum(hist_play) / len(hist_play), 1) if hist_play else None,
            "human_stats": dict(self.human_stats),
        }

        # 2) 0ms exact ukeire map (per discardable tile) & wait remaining counts
        board_for_uke = {
            "human_hand": human_hand,
            "discards": snap["discards"],
            "melds": snap["melds"],
            "dora_markers": snap["dora_markers"],
        }
        vis_counts = count_visible_tiles(board_for_uke)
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
                        ukeire_map[a["tile"]] = compute_discard_ukeire(board_for_uke, a["tile"], include_tiles=True)
                    except Exception:
                        pass

        # 3) Exact genbutsu (现物) against any riichi opponents
        riichi_safe = []
        for s in (1, 2, 3):
            if not snap["riichi_declared"][s]:
                continue
            gen_set = {mjai_to_deaka(d["pai"]) for d in snap["discards"][s]}
            # Also include all tiles discarded by any player AFTER s declared reach
            seen_r = False
            for ev in kyoku_evs:
                et = ev.get("type")
                if et == "reach" and ev.get("actor") == s:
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
                "seat": s,
                "label": ["自家", "下家", "对家", "上家"][s],
                "wind": seat_winds[s],
                "safe_tiles": safe_in_hand,
            })

        game_over_info = None
        if self.env.done():
            sc = list(self.env.scores())
            rks = list(self.env.ranks())
            standings = sorted(
                [
                    {
                        "seat": s,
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

        return {
            "game_mode": self.game_mode,
            "model_tag": self.model.tag,
            "difficulties": self.difficulties[1:],
            "presets": DIFFICULTY_PRESETS,
            "names": self.names,
            "seat_winds": seat_winds,
            "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局",
            "honba": snap["honba"],
            "kyotaku": snap["kyotaku"],
            "oya": snap["oya"],
            "live_left": snap["live_left"],
            "scores": snap["scores"],
            "dora_markers": snap["dora_markers"],
            "dora_tiles": snap["dora_tiles"],
            "riichi_declared": snap["riichi_declared"],
            "human_hand": human_hand,
            "has_drawn_gap": has_drawn_gap,
            "opp_hand_counts": opp_hand_counts,
            "melds": snap["melds"],
            "discards": snap["discards"],
            "last_actor": snap["last_actor"],
            "last_tile": snap["last_tile"],
            "legal_actions": [] if waiting_bots else legal_ui,
            "waiting_for_bots": waiting_bots,
            "shanten": shanten,
            "waits": waits,
            "wait_counts": wait_counts,
            "ukeire_map": ukeire_map,
            "riichi_safe": riichi_safe,
            "live_eval": live_eval,
            "at_furiten": bool(self.states[0].at_furiten),
            "pending_round_summary": self.pending_round_summary,
            "game_over": game_over_info,
            "action_log": self.action_log[-12:],
            "hint": self.last_hint,
            "auto_riichi_tsumogiri": self.auto_riichi_tsumogiri,
            "replay": {
                "seed": self.seed,
                "game_mode": self.game_mode,
                "difficulties": self.difficulties[1:],
                "steps": self.replay_steps,
            },
        }


app = FastAPI(title="Mortal v3 Local 1v3 Riichi Mahjong")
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
    num_choices: int = 3


class ImportGameReq(BaseModel):
    seed: int
    game_mode: str = "4p-red-half"
    difficulties: List[str] = ["saint", "saint", "saint"]
    auto_riichi_tsumogiri: bool = True
    steps: List[Dict[str, int]] = []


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
    diffs = [d if d in DIFFICULTY_PRESETS else "saint" for d in (req.difficulties + ["saint", "saint", "saint"])[:3]]
    sess = GameSession(req.game_mode, diffs, req.auto_riichi_tsumogiri, seed=req.seed)
    state = sess.replay_from_steps(req.steps)
    _session = sess
    return state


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
    print("正在加载 Mortal v3 模型权重，请稍候...", flush=True)
    MortalModel.get()
    get_puzzle_bank().start_worker()
    print("模型加载完成，正在启动本地服务 http://127.0.0.1:8765 ...", flush=True)
    if "--open" in sys.argv:
        threading.Thread(target=_open_browser_when_ready, args=("127.0.0.1", 8765), daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8765)
