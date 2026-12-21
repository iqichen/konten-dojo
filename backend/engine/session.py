import logging
import random
import threading
import uuid
from typing import Dict, List, Optional, Tuple
import riichienv
from backend.engine.board_utils import (
    LUCK_VERSION,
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
from backend.teaching.round_lesson import record_choice, round_lesson
from backend.engine.seat_history import public_history
from backend.teaching.live_coach import live_feedback
from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import (
    DIFFICULTY_PRESETS,
    SatoriModel,
    grade_q,
    TILE_NAMES_37,
    V4PlayerState,
    action_idx_to_label,
    match_idx_to_legal,
    mjai_to_deaka,
    riichienv_action_to_satori_idx,
    tile136_to_mjai,
)
from backend.puzzle.puzzle_gen import get_puzzle_bank
from backend.replay.review_paipu import round_label
from backend import APP_VERSION


class InvalidGameAction(ValueError):
    """A request cannot be applied to the current game."""


def compute_q_rating(q_loss_sum: float, weight_sum: float) -> int:
    """Unified 0..100 Satori 2.0 Q-loss rating shared with review_paipu."""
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
        self.model = SatoriModel.get()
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
        self._state_version = 0
        self._init_env_unlocked(fast_only=False)

    def _init_env_unlocked(self, fast_only: bool = False):
        self._state_version += 1
        self._eval_cache: Optional[Tuple[int, int, dict]] = None
        self._ui_cache = None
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
            "moments": [],
            "feedback": None,
            "feedback_history": None,
            "reach_choice": None,
        }

    def _record_eval(self, seat: int, res: dict, chosen_idx: int, *, decision_q=None, score_only=False):
        if res.get("num_legal", 0) <= 1:
            return
        q_all = res.get("q_all", ())
        mask = res["mask"]
        best_q = res.get("best_q")
        limit = min(len(mask), len(q_all))
        if not (0 <= chosen_idx < limit and mask[chosen_idx]):
            alternate = {4: 34, 13: 35, 22: 36, 34: 4, 35: 13, 36: 22}.get(chosen_idx)
            if alternate is None or alternate >= limit or not mask[alternate]:
                return
            chosen_idx = alternate
        q_loss, grade = grade_q(best_q, q_all[chosen_idx])
        if q_loss is None:
            return
        capped_loss = min(q_loss, 2.2)
        w = decision_leverage_weight(q_all, mask, res.get("num_legal", 0))
        # Grade riichi with its chosen discard, keeping the two score weights separate.
        if decision_q is not None:
            q_loss, grade = grade_q(best_q, decision_q)
            if q_loss is None:
                return
        ev = self._round_eval
        ev["q_loss_sum"][seat] += capped_loss * w
        ev["weight_sum"][seat] += w
        if seat == self.human_seat:
            self._human_match_eval["q_loss_sum"] += capped_loss * w
            self._human_match_eval["weight_sum"] += w
        if score_only:
            return
        ev["decisions"][seat] += 1
        if grade == "ok":
            ev["top1_hits"][seat] += 1
        if seat == self.human_seat:
            hme = self._human_match_eval
            hme["decisions"] += 1
            if grade == "ok":
                hme["top1_hits"] += 1
            hme["recent"].append(grade)
            if len(hme["recent"]) > 10:
                del hme["recent"][:-10]

            if grade == "bad":
                hme["bad_moves"] += 1
                h = self.human_seat
                turn_num = max(1, int(self.states[h].at_turn))
                prev = ev["human_worst"]
                if prev is None or q_loss > prev["q_loss"]:
                    ev["human_worst"] = {
                        "turn": turn_num,
                        "you": action_idx_to_label(chosen_idx, self.states[h]),
                        "satori": action_idx_to_label(res["greedy_idx"], self.states[h]),
                        "q_loss": round(q_loss, 2),
                    }

    def _compute_round_ratings(self, kyoku_slice: List[dict], snap: dict, hora_evs: List[dict], total_deltas: List[int]) -> dict:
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

        init_shantens = [3, 3, 3, 3]
        luck = [compute_kyoku_luck(kyoku_slice, s, hora_evs, total_deltas) for s in range(4)]
        for s, lk in enumerate(luck):
            init_shantens[s] = lk["init_shanten"]
            self._match_eval[s]["play"].append(play_scores[s])
            self._match_eval[s]["luck"].append(lk)

        order = self._ui_order()
        try:
            lesson = round_lesson(kyoku_slice, self.human_seat, ev["moments"])
        except Exception:
            logging.exception("Could not prepare the optional round lesson")
            lesson = None
        return {
            "play_scores": [play_scores[s] for s in order],
            "match_rates": [match_rates[s] for s in order],
            "decisions": [decisions[s] for s in order],
            "luck_scores": [luck[s]["score"] for s in order],
            "luck_tags": [luck[s]["tag"] for s in order],
            "luck_version": LUCK_VERSION,
            "luck_factors": [luck[s]["luck_factors"] for s in order],
            "luck_summary": [luck[s]["luck_summary"] for s in order],
            "init_shantens": [init_shantens[s] for s in order],
            "human_worst_mistake": ev["human_worst"],
            "lesson": lesson,
        }

    def _step_env(self, actions: dict):
        step_rec = {}
        for p, act in actions.items():
            if p in self.obs_map:
                step_rec[str(p)] = find_legal_idx(self.obs_map[p], act)
        self.replay_steps.append(step_rec)
        self.obs_map = self.env.step(actions)
        self._step_id += 1
        self._state_version += 1
        self._full_review_cache = None
        self._eval_cache = None
        self._ui_cache = None

    def _replay_steps_unlocked(self, steps: List[Dict[str, int]], *, undo: bool = False):
        total = len(steps)
        for idx_s, sr in enumerate(steps):
            if self.env.done():
                break
            actions = {}
            for p_str, act_idx in sr.items():
                p = int(p_str)
                if p not in self.obs_map:
                    raise InvalidGameAction(f"回放步骤 {idx_s} 座位不匹配")
                la = self.obs_map[p].legal_actions()
                if act_idx < 0 or act_idx >= len(la):
                    raise InvalidGameAction(f"回放步骤 {idx_s} 动作序号越界")
                actions[p] = la[act_idx]
            self._step_env(actions)
            self._sync_all_present(fast_only=(idx_s < total - 1))
            historical = undo or idx_s < total - 1
            if self._process_new_log_events(skip_ratings=historical) and historical:
                self._advance_round_unlocked()

    def replay_from_steps(self, steps: List[Dict[str, int]]):
        """Deterministically fast-forward this session to an exported exact turn."""
        with self.lock:
            self._replay_steps_unlocked(steps)
            return self._get_ui_state_unlocked()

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
                "moments": list(ev["moments"]),
                "feedback": ev["feedback"],
                "feedback_history": ev["feedback_history"],
                "reach_choice": ev["reach_choice"],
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
                raise InvalidGameAction("本局暂无可撤销的操作")
            snap = self._undo_stack.pop()
            target_steps = list(self.replay_steps[: snap["step_count"]])

            self._init_env_unlocked(fast_only=bool(target_steps))
            if target_steps:
                self._replay_steps_unlocked(target_steps, undo=True)
            self._sync_all_present(fast_only=False)

            self.pending_round_summary = None
            self.human_stats = snap["human_stats"]
            self._round_flags = snap["round_flags"]
            self._round_eval = snap["round_eval"]
            self._human_match_eval = snap["human_match_eval"]
            self._match_eval = snap["match_eval"]
            return self._get_ui_state_unlocked()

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

    def _process_new_log_events(self, *, skip_ratings: bool = False) -> bool:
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
            ratings = None if skip_ratings else self._compute_round_ratings(
                kyoku_slice, snap, hora_evs, total_deltas
            )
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
                actions[p] = match_idx_to_legal(
                    legal_p, res["chosen_idx"], kan_tile_idx=res.get("kan_tile_idx"),
                    obs=obs, state=self.states[p], actor=p,
                )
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
            return self._get_ui_state_unlocked()

    def _review_human_choice(self, legal, chosen):
        """Freeze the public position before stepping, even on the final discard."""
        h, ev = self.human_seat, self._round_eval
        ev["feedback"] = None
        ev["feedback_history"] = None
        pending = ev["reach_choice"]
        ev["reach_choice"] = None
        if not pending and len(legal) <= 1:
            return
        idx = riichienv_action_to_satori_idx(chosen)
        end = self.mjai_cursor - self.kyoku_start_idx
        turn = max(1, int(self.states[h].at_turn))
        res = self._human_eval_unlocked(h) if len(legal) > 1 else None
        if pending:
            history, turn, before, options, original = pending
        else:
            before, original = legal, res
            options = res["candidates"]
            history = public_history(self.env.mjai_log[self.kyoku_start_idx:self.mjai_cursor], h)
            if any(c["idx"] == 37 for c in options):
                options = get_puzzle_bank()._expand_riichi_candidates(options, self.env, history, h)
            if idx == 37:
                # RiichiEnv requests the declaration tile in a separate action.
                ev["reach_choice"] = (history, turn, before, options, original)
                return
        try:
            ev["feedback"] = live_feedback(history, h, turn, before, chosen, options,
                                           declared=bool(pending),
                                           observation=None if pending else self.obs_map.get(h))
            note = ev["feedback"]
            if note and note["grade"] != "ok":
                note["puzzle_id"] = "live:" + uuid.uuid4().hex
                ev["feedback_history"] = history
        except Exception:
            logging.exception("Could not explain the last decision")
        if pending:
            decision_q = next((c.get("q") for c in options if c["idx"] == 100 + idx), None)
            self._record_eval(h, original, 37, decision_q=decision_q)
            if res:
                self._record_eval(h, res, idx, score_only=True)
        else:
            self._record_eval(h, original, idx)
            moment = record_choice(end, turn, legal, chosen, res)
            if moment:
                ev["moments"].append(moment)

    def apply_human_action(self, action_idx: int):
        with self.lock:
            h = self.human_seat
            if self.pending_round_summary is not None:
                raise InvalidGameAction("请先点击继续下一局")
            if self.env.done():
                raise InvalidGameAction("对局已结束")
            if h not in self.obs_map:
                return self._get_ui_state_unlocked()

            self._sync_all_present()
            obs_h = self.obs_map[h]
            legal_h = obs_h.legal_actions()
            if action_idx < 0 or action_idx >= len(legal_h):
                raise InvalidGameAction("非法动作序号")

            self._push_undo_snapshot()
            self.last_hint = None
            chosen_act = legal_h[action_idx]
            try:
                self._review_human_choice(legal_h, chosen_act)
            except Exception:
                logging.exception("Could not record human decision")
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
                actions[p] = match_idx_to_legal(
                    legal_p, res["chosen_idx"], kan_tile_idx=res.get("kan_tile_idx"),
                    obs=obs, state=self.states[p], actor=p,
                )

            self._step_env(actions)
            self._sync_all_present()
            feedback = self._round_eval["feedback"]
            if self._process_new_log_events() and feedback:
                # A human move can settle the hand before a single live frame.
                self.pending_round_summary["final_decision"] = feedback
            return self._get_ui_state_unlocked()

    def _advance_round_unlocked(self):
        self.pending_round_summary = None
        if self._pending_next_kyoku_idx is not None:
            self.kyoku_start_idx = self._pending_next_kyoku_idx
            self._round_flags = {"riichi": False, "call": False}
            self.human_stats["rounds"] += 1
        self._pending_round_end_idx = None
        self._pending_next_kyoku_idx = None

    def continue_next_round(self):
        with self.lock:
            if self.pending_round_summary is None:
                return self._get_ui_state_unlocked()
            self._advance_round_unlocked()
            self._undo_stack.clear()
            return self._get_ui_state_unlocked()

    def _human_eval_unlocked(self, seat: int) -> dict:
        if self._eval_cache is None or self._eval_cache[:2] != (self._step_id, seat):
            res = self.model.evaluate_state(self.states[seat], seat, "konten")
            self._eval_cache = (self._step_id, seat, res)
        return self._eval_cache[2]

    def live_public_inputs(self, puzzle_id, n, other_idx):
        with self.lock:
            note = self._round_eval["feedback"]
            if (not note or note.get("puzzle_id") != puzzle_id or n != 500
                    or other_idx != note["pick"]["action_idx"]):
                raise ValueError("上手复盘已失效或推演选项不匹配")
            keys = ("action_idx", "mjai_type", "pai", "consumed")
            actions = [{k: note[role][k] for k in keys} for role in ("other", "pick")]
            return self._round_eval["feedback_history"], self.human_seat, actions

    def get_satori_hint(self):
        with self.lock:
            h = self.human_seat
            if self.pending_round_summary is not None or self.env.done() or h not in self.obs_map:
                return {"available": False, "top": []}
            self._sync_player(h, self.obs_map[h])
            legal_h = self.obs_map[h].legal_actions()
            cur_sh = int(riichienv.calculate_shanten(list(self.env.hands[h])))
            if len(legal_h) <= 1:
                top = []
                if legal_h:
                    idx0 = riichienv_action_to_satori_idx(legal_h[0])
                    top = [{"idx": idx0, "label": action_idx_to_label(idx0, self.states[h]), "q": 0.0, "prob": 100.0,
                            "attribution_available": False}]
                self.last_hint = {
                    "available": True,
                    "model_tag": self.model.tag,
                    "shanten": cur_sh,
                    "top": top,
                }
                return self.last_hint
            res = self._human_eval_unlocked(h)
            cands = res.get("candidates") or res["top"]
            if any(c.get("mjai", {}).get("type") == "reach" for c in cands):
                kyoku_slice = self.env.mjai_log[self.kyoku_start_idx :]
                expanded = get_puzzle_bank()._expand_riichi_candidates(cands, self.env, kyoku_slice, h)
                top = expanded[:5]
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
            return self._get_ui_state_unlocked()

    def get_ui_state(self) -> dict:
        with self.lock:
            return self._get_ui_state_unlocked()

    def _get_ui_state_unlocked(self) -> dict:
        h = self.human_seat
        order = self._ui_order()
        key = (self._step_id, self.kyoku_start_idx, self._pending_round_end_idx)
        if self._ui_cache is None or self._ui_cache[0] != key:
            end = self._pending_round_end_idx
            kyoku_evs = self.env.mjai_log[self.kyoku_start_idx : end + 1 if end is not None else None]
            snap = reconstruct_kyoku_state(kyoku_evs)
            self._ui_cache = (key, kyoku_evs, snap, compute_ron_tiles(self.env, h))
        _, kyoku_evs, snap, ron_tiles = self._ui_cache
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

        # 1) Live unified Satori 2.0 Q-loss rating & stats for right sidebar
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
                mb, mtag = compute_macro_play_bonus(g_luck["score"], rks[s], sc[s], d_ins)
                standings.append({
                    "seat": (s - h) % 4,
                    "name": self.names[s],
                    "difficulty": self.difficulties[s],
                    "score": sc[s],
                    "rank": rks[s],
                    "avg_play": round(max(0.0, min(100.0, base_p + mb)), 1),
                    "avg_luck": g_luck["score"] if self._match_eval[s]["luck"] else None,
                    "overall_luck_tag": g_luck["tag"],
                    "luck_version": LUCK_VERSION,
                    "luck_factors": g_luck["luck_factors"],
                    "luck_summary": g_luck["luck_summary"],
                    "macro_tag": mtag,
                })
            standings.sort(key=lambda x: x["rank"])
            game_over_info = {
                "match_uid": self._match_uid,
                "standings": standings,
                "human_stats": dict(self.human_stats),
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
            "last_decision": self._round_eval["feedback"],
            "at_furiten": bool(self.states[h].at_furiten),
            "pending_round_summary": self.pending_round_summary,
            "game_over": game_over_info,
            "hint": self.last_hint,
            "hidden_hands": extract_hidden_hands(self.env, h),
            "ron_tiles": ron_tiles,
            "can_undo": len(self._undo_stack) > 0,
            "auto_riichi_tsumogiri": self.auto_riichi_tsumogiri,
            "replay": {
                "seed": self.seed,
                "game_mode": self.game_mode,
                "difficulties": ui_diffs,
                "pov_seat": h,
                "init_state": self.init_state,
                "steps": list(self.replay_steps),
            },
        }

    def export_full_game_mjai(self) -> dict:
        """Export the full live-play match as a `dojo_mjai` dict compatible with `review_paipu.py`."""
        with self.lock:
            return self._export_full_game_mjai_unlocked()

    def _export_full_game_mjai_unlocked(self) -> dict:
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
                        "ura_markers": list(ev.get("ura_markers") or []),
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
