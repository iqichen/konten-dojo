import logging
import random
import threading
import uuid
from typing import Dict, List, Optional
import riichienv
from backend.engine.board_utils import (
    LUCK_VERSION,
    aggregate_game_luck,
    aggregate_play_score,
    compute_hand_shanten_waits,
    compute_kyoku_luck,
    compute_macro_play_bonus,
    compute_play_score,
    compute_ron_tiles,
    menu_weight,
    discard_maps,
    table_waits,
    dora_from_marker,
    extract_hidden_hands,
    find_legal_idx,
    reconstruct_kyoku_state,
    rule_snapshot,
    rotate_kyoku_state,
    sort_tile_key,
)
from backend.teaching.round_lesson import record_choice, round_lesson
from backend.ai.satori_identity import MODEL_TAG
from backend.ai.satori_scoring import build_table_danger, decision_eligible, weighted_loss
from backend.engine.session_snapshot import DecisionSnapshot
from backend.engine.seat_history import public_history
from backend.teaching.live_coach import live_feedback
from backend.analysis.intent_analyzer import compute_discard_ukeire, count_visible_tiles
from backend.ai.satori_engine import (
    DIFFICULTY_PRESETS,
    SatoriModel,
    grade_q,
    TILE_NAMES_37,
    PlayerState,
    mjai_to_deaka,
    tile136_to_mjai,
)
from backend.ai.satori_actions import menu_label, selected_row, play_action
from backend.replay.review_paipu import review_round_totals, round_label
from backend import APP_VERSION
from backend.engine.round_metadata import draw_label, settlement_details


class InvalidGameAction(ValueError):
    """A request cannot be applied to the current game."""


def compute_q_rating(q_loss_sum: float, weight_sum: float) -> Optional[int]:
    """Unified 0..100 Satori 3.0 Q-loss rating shared with review_paipu."""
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
        *, defer_sync: bool = False,
    ):
        self.lock = threading.Lock()
        self._model = None
        self._states = None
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
        self._undo_stack: List[DecisionSnapshot] = []
        self._match_uid: str = f"dojo_{self.seed}_{uuid.uuid4().hex[:6]}"
        self._full_review_cache: Optional[dict] = None
        self._state_version = 0
        self._init_env_unlocked(defer_sync=defer_sync)

    @property
    def model(self):
        if self._model is None:
            self._model = SatoriModel.get()
        return self._model

    @model.setter
    def model(self, value):
        self._model = value

    @property
    def states(self):
        # Keep the original observation deltas untouched until live AI/replay
        # actually needs them. Replay owns its own batched synchronization.
        if self._states is None:
            model = self.model
            seats = []
            try:
                for i in range(4):
                    seats.append(PlayerState(i, model, live=True))
                self._states = seats
                if not self._defer_sync:
                    self._sync_all_present()
            except BaseException:
                self._states = None
                for state in seats:
                    state.close()
                raise
        return self._states

    @states.setter
    def states(self, value):
        self._states = value

    def _init_env_unlocked(self, *, defer_sync=False):
        self._state_version += 1
        self._ui_cache = None
        self.replay_steps: List[Dict[str, int]] = []
        self.env = riichienv.RiichiEnv(game_mode=self.game_mode, seed=self.seed)
        self.obs_map = self.env.reset(**self.init_state) if self.init_state else self.env.reset()
        self._step_id = 0
        self._human_eval_cache = None
        self._table_danger = None
        self._synced_step = [-1, -1, -1, -1]
        for state in self._states or ():
            state.close()
        self._states = None
        self._defer_sync = defer_sync
        self._bot_reach = {}
        self.mjai_cursor = 0
        self.kyoku_start_idx = 0
        self._pending_round_end_idx: Optional[int] = None
        self._pending_next_kyoku_idx: Optional[int] = None
        self.pending_round_summary: Optional[dict] = None
        self._pending_feedback_history = None
        self._full_review_cache = None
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
            "last_valid": None,
            "reach_choice": None,
        }

    def _record_eval(self, seat, res, choice):
        trigger = None
        if choice["idx"] == 43:
            trigger = next((e["type"] for e in reversed(self.env.mjai_log)
                            if e["type"] not in ("dora", "reach_accepted", "none")), None)
        if not decision_eligible(res["actions"], choice, trigger):
            return
        q_loss, grade = grade_q(res["best_q"], choice["q"], choice.get("relative_pt"))
        if q_loss is None:
            return
        w = menu_weight(res["actions"])
        loss = weighted_loss(q_loss, w)
        ev = self._round_eval
        ev["q_loss_sum"][seat] += loss
        ev["weight_sum"][seat] += w
        if seat == self.human_seat:
            self._human_match_eval["q_loss_sum"] += loss
            self._human_match_eval["weight_sum"] += w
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
                        "you": menu_label(choice, res["actions"]), "action_id": choice["action_id"],
                        "satori": menu_label(res["actions"][0], res["actions"]),
                        "q_loss": round(q_loss, 2),
                        "relative_pt": choice.get("relative_pt"), "model_tag": MODEL_TAG,
                    }

    def _compute_round_ratings(self, kyoku_slice: List[dict], snap: dict, hora_evs: List[dict], total_deltas: List[int]) -> dict:
        ev = self._round_eval
        if kyoku_slice and callable(getattr(self.model, "review_hanchan", None)):
            bots = tuple(s for s in range(4) if s != self.human_seat)
            # Grading uses calibrated relative_pt, which requires Outcome temperature.
            for seat, totals in review_round_totals(kyoku_slice, bots, self.model).items():
                for key, value in totals.items():
                    ev[key][seat] = value
        play_scores = []
        match_rates = []
        decisions = list(ev["decisions"])
        for s in range(4):
            d = ev["decisions"][s]
            if d == 0:
                play_scores.append(None)
                match_rates.append(None)
            else:
                mr = ev["top1_hits"][s] / d
                play_scores.append(aggregate_play_score([(ev["q_loss_sum"][s], ev["weight_sum"][s])]))
                match_rates.append(round(100.0 * mr, 0))

        init_shantens = [3, 3, 3, 3]
        luck = [compute_kyoku_luck(kyoku_slice, s, hora_evs, total_deltas) for s in range(4)]
        for s, lk in enumerate(luck):
            init_shantens[s] = lk["init_shanten"]
            self._match_eval[s]["play"].append((ev["q_loss_sum"][s], ev["weight_sum"][s]))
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

    def _step_env(self, actions: dict, *, replay_record=None):
        step_rec = ({str(p): find_legal_idx(self.obs_map[p], act)
                     for p, act in actions.items() if p in self.obs_map}
                    if replay_record is None else {str(p): i for p, i in replay_record.items()})
        self.replay_steps.append(step_rec)
        self.obs_map = self.env.step(actions)
        self._step_id += 1
        self._human_eval_cache = None
        self._state_version += 1
        self._full_review_cache = None
        self._ui_cache = None

    def _replay_steps_unlocked(self, steps: List[Dict[str, int]]):
        if self._states is None:
            self._defer_sync = True
        total = len(steps)
        if not total:
            self._sync_all_present()
            return
        queued = {}
        round_start = self._step_id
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
            for p, obs in self.obs_map.items():
                if self._synced_step[p] != self._step_id:
                    rules = self.states[p].queue_replay(obs.new_events(), self._step_id, self.env)
                    queued[p] = self._step_id, rules
            if idx_s == total - 1:
                self._process_new_log_events(skip_ratings=True)
                # A saved live game may stop between reach and its declaration tile.
                # Restore the original joint menu while the pre-reach view still exists.
                for p, act in actions.items():
                    if act.action_type != riichienv.ActionType.RIICHI:
                        continue
                    if p in queued:
                        step, rules = queued[p]
                        self.states[p].finish_replay(rules, current=True, outcome=p == self.human_seat)
                        self._synced_step[p] = step
                    if p == self.human_seat:
                        self._review_human_choice(self.obs_map[p].legal_actions(), act)
                    else:
                        result = self.model.evaluate_state(self.states[p], p, need_outcome=False)
                        # Historical steps store only the reach button. Resume
                        # using the highest ranked legal joint declaration.
                        self._bot_reach[p] = next(a["native_mjai"] for a in result["actions"]
                                                  if a["mjai_type"] == "reach")
            key = (self.env.round_wind, self.env.kyoku_idx, self.env.honba)
            self._step_env(actions, replay_record=sr)
            changed = key != (self.env.round_wind, self.env.kyoku_idx, self.env.honba)
            if idx_s == total - 1 or self.env.done():
                if changed:
                    round_start = self._step_id
                for p, obs in self.obs_map.items():
                    rules = self.states[p].queue_replay(obs.new_events(), self._step_id, self.env)
                    queued[p] = self._step_id, rules
                for p, (step, rules) in queued.items():
                    if self._synced_step[p] == step:
                        continue
                    coach = (p == self.human_seat and p in self.obs_map
                             and self._round_eval["reach_choice"] is None
                             and len(self.obs_map[p].legal_actions()) > 1)
                    self.states[p].finish_replay(rules, current=step >= round_start, outcome=coach)
                    self._synced_step[p] = step
                self._process_new_log_events()
                break
            # Reading mjai_log materializes the entire match. Consume it once
            # per completed hand and at the final decision boundary.
            if self.env.needs_initialize_next_round or changed:
                if self._process_new_log_events(historical=True):
                    self._advance_round_unlocked()
                    round_start = self._step_id

    def replay_from_steps(self, steps: List[Dict[str, int]]):
        """Deterministically fast-forward this session to an exported exact turn."""
        with self.lock:
            self._replay_steps_unlocked(steps)
            return self._get_ui_state_unlocked()

    def close(self):
        with self.lock:
            self._undo_stack.clear()
            for state in self._states or ():
                state.close()

    def _push_undo_snapshot(self):
        # Bound host ring storage to about 1.1 GiB for four BF16 seats.
        limit = 20
        if len(self._undo_stack) >= limit:
            self._undo_stack[-limit].evict()
        self._undo_stack.append(DecisionSnapshot.capture(self))

    def undo_last_human_action(self, target_step: Optional[int] = None):
        with self.lock:
            for i in reversed(range(len(self._undo_stack))):
                snap = self._undo_stack[i]
                if target_step is None or snap.step_count == target_step:
                    snap.restore(self)
                    del self._undo_stack[i:]
                    return self._get_ui_state_unlocked()
            raise InvalidGameAction("本局暂无可撤销的操作")

    def _sync_player(self, p: int, obs, fast_only: bool = False):
        state = self.states[p]
        if self._synced_step[p] == self._step_id:
            return
        evs = list(obs.new_events())
        declaring = p == self.human_seat and self._round_eval["reach_choice"] is not None
        # Keep the native event stream current even when a heuristic picks the discard.
        legal = obs.legal_actions() if p == self.human_seat else ()
        # The first forced draw can carry reach_accepted in this very batch.
        auto_draw = (
            len(legal) == 1 and self.auto_riichi_tsumogiri and not declaring
            and legal[0].action_type == riichienv.ActionType.DISCARD
            and (state.self_riichi_accepted or getattr(state, "self_riichi_declared", False))
        )
        coach = auto_draw or (not fast_only and not declaring and len(legal) > 1)
        state.update_events(evs, encode_last=coach, need_outcome=coach, sequence=self._step_id)
        state.sync_rules(self.env)
        self._synced_step[p] = self._step_id

    def _sync_all_present(self, fast_only: bool = False):
        for p, obs in self.obs_map.items():
            self._sync_player(p, obs, fast_only=fast_only)

    def _prepare_live_turn(self):
        for p, obs in self.obs_map.items():
            if p == self.human_seat:
                self._sync_player(p, obs)
            else:
                # Explicit evaluations may consume these before the bot tick.
                self.states[p].queue_events(obs.new_events(), sequence=self._step_id)

    def _process_new_log_events(self, *, skip_ratings: bool = False, historical=False, log=None) -> bool:
        """Process new events from env.mjai_log. Returns True if a round just ended."""
        if log is None:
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

            for he in hora_evs:
                if he["actor"] == self.human_seat:
                    self.human_stats["wins"] += 1
                    if he["actor"] == he["target"]:
                        self.human_stats["tsumos"] += 1
            if any(he["target"] == self.human_seat and he["actor"] != self.human_seat for he in hora_evs):
                self.human_stats["deal_ins"] += 1

            # Preserve the exact settlement boundary even when replay skips the modal.
            self._pending_round_end_idx = end_idx_in_log
            self._pending_next_kyoku_idx = next(
                (i for i in range(end_idx_in_log + 1, len(log)) if log[i]["type"] == "start_kyoku"), None)
            if historical:
                self._round_eval = self._make_empty_round_eval()
                self.mjai_cursor = len(log)
                return True

            # Reconstruct the exact board snapshot right before round end
            kyoku_slice = log[self.kyoku_start_idx : end_idx_in_log + 1]
            snap = reconstruct_kyoku_state(kyoku_slice)

            winners_info = []
            total_deltas = [0, 0, 0, 0]
            ura_markers = []
            if hora_evs:
                for index, he in enumerate(hora_evs):
                    actor = he["actor"]
                    target = he["target"]
                    deltas = he.get("deltas", [0, 0, 0, 0])
                    for i in range(4):
                        total_deltas[i] += deltas[i]
                    if he.get("ura_markers"):
                        ura_markers = list(he["ura_markers"])
                    is_tsumo = (actor == target)
                    win_hand = list(snap["hands"][actor])
                    win_tile = he.get("pai") or snap["last_tile"]
                    if is_tsumo and win_tile and win_tile in win_hand:
                        win_hand.remove(win_tile)
                    win_hand.sort(key=sort_tile_key)
                    winners_info.append({
                        **settlement_details(self.env, he, kyoku_slice, snap, win_hand, win_tile,
                                             index, len(hora_evs)),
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
            ratings = None if skip_ratings else self._compute_round_ratings(
                kyoku_slice, snap, hora_evs, total_deltas
            )
            order = self._ui_order()
            ev = self._round_eval
            note, history = ev["feedback"], ev["feedback_history"]
            if not note and ev["last_valid"]:
                note, history = ev["last_valid"]
            lesson = (ratings or {}).get("lesson")
            if lesson:
                note = lesson
                history = public_history(kyoku_slice[:lesson["event_end"]], self.human_seat)
            self._pending_feedback_history = history
            self._round_eval = self._make_empty_round_eval()
            self._table_danger = None
            self.pending_round_summary = {
                "model_tag": self.model.tag,
                "round_label": f"{snap['bakaze_cn']}{snap['kyoku']}局 {snap['honba']}本场",
                "is_ryukyoku": len(hora_evs) == 0,
                "draw_label": draw_label(ryu_ev) if ryu_ev else "",
                "honba": snap["honba"],
                "kyotaku": snap["kyotaku"],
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

            if note:
                title = "本局一课" if note is lesson else "本局末次决策"
                label = f"{title} · 第{note['turn']}巡"
                final = dict(note, summary_label=label)
                if (history is not None and not final.get("puzzle_id")
                        and all("native_mjai" in final[k] for k in ("pick", "other"))):
                    final["puzzle_id"] = "live:" + uuid.uuid4().hex
                self.pending_round_summary["final_decision"] = final
                if note is lesson:
                    ratings["lesson"] = final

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

    def _needs_bot_step(self, *, sync=True) -> bool:
        if self.env.done() or self.pending_round_summary is not None:
            return False
        h = self.human_seat
        if h not in self.obs_map:
            return True
        if sync:
            self._sync_player(h, self.obs_map[h])
        elif self._states is None:
            return False
        return self._is_human_auto_riichi_tsumogiri()

    def _fast_discard(self, p, legal):
        prob = DIFFICULTY_PRESETS[self.difficulties[p]]["fast_prob"]
        if not prob or any(a.action_type != riichienv.ActionType.DISCARD for a in legal):
            return None
        if random.random() >= prob or riichienv.calculate_shanten(list(self.env.hands[p])) < 1:
            return None
        snap = reconstruct_kyoku_state(self.env.mjai_log[self.kyoku_start_idx:])
        for s in range(4):
            if s == p:
                continue
            if snap["riichi_declared"][s] or sum(m["type"] != "ankan" for m in snap["melds"][s]) >= 2:
                return None

        board = rotate_kyoku_state(snap, p)
        visible = count_visible_tiles(board)
        ranks = {}
        for action in legal:
            pai = tile136_to_mjai(action.tile)
            if pai not in ranks:
                shape = compute_discard_ukeire(board, pai, visible=visible)
                ranks[pai] = (-shape["shanten"], shape["ukeire"])
        best = max(ranks.values())
        return random.choice([a for a in legal if ranks[tile136_to_mjai(a.tile)] == best])

    def _bot_action(self, p, obs):
        self._sync_player(p, obs)
        legal = obs.legal_actions()
        if p in self._bot_reach or len(legal) == 1:
            return play_action(obs, None, self._bot_reach, p, legal=legal)
        discard = self._fast_discard(p, legal)
        if discard is not None:
            return discard
        result = self.model.evaluate_state(self.states[p], p, self.difficulties[p], need_outcome=False)
        if not result:
            raise InvalidGameAction("当前决策缺少模型动作")
        choice = result["chosen"]
        action = play_action(obs, choice, self._bot_reach, p, legal=legal)
        # Lightweight adapters may supply scored choices but no batch reviewer.
        if (not callable(getattr(self.model, "review_hanchan", None))
                and result.get("actions") and result.get("best_q") is not None
                and all(row.get("q") is not None for row in result["actions"])):
            self._record_eval(p, result, choice)
        return action

    def _step_one_bot_unlocked(self):
        """Advance exactly ONE visible move (discard/call/win/draw), skipping invisible PASS/reach-only ticks."""
        h = self.human_seat
        visible_types = {"dahai", "pon", "chi", "daiminkan", "ankan", "kakan", "hora", "ryukyoku"}
        safety = 0
        while self._needs_bot_step() and safety < 16:
            safety += 1
            log_before = self.mjai_cursor
            actions = {}
            if h in self.obs_map and self._is_human_auto_riichi_tsumogiri():
                # Preserve the draw's defense before the discard advances the state.
                snap = reconstruct_kyoku_state(self.env.mjai_log[self.kyoku_start_idx:])
                self._refresh_table_danger(rotate_kyoku_state(snap, h), forced=True)
                actions[h] = self.obs_map[h].legal_actions()[0]
            for p, obs in self.obs_map.items():
                if p == h:
                    continue
                actions[p] = self._bot_action(p, obs)
            self._step_env(actions)
            self._prepare_live_turn()
            log = self.env.mjai_log
            new_evs = log[log_before:]
            ended = self._process_new_log_events(log=log)
            if ended:
                break
            if any(ev.get("type") in visible_types for ev in new_evs):
                break

    def step_one_bot(self):
        with self.lock:
            self._step_one_bot_unlocked()
            return self._get_ui_state_unlocked()

    def _human_decision(self, *, forced=False):
        pending = self._round_eval["reach_choice"]
        if pending:
            return pending[-1]
        h = self.human_seat
        key = (self._step_id, self.kyoku_start_idx, h)
        if self._human_eval_cache is None or self._human_eval_cache[0] != key:
            # A forced move may only have actor data. Asking for an upgrade
            # would replay the native session just to populate the display.
            if forced:
                decision = self.model.evaluate_state(self.states[h], h, need_outcome=False)
            else:
                decision = self.model.evaluate_state(self.states[h], h)
            self._human_eval_cache = (key, decision)
        return self._human_eval_cache[1]

    def _refresh_table_danger(self, rot, *, forced):
        decision = self._human_decision(forced=forced)
        danger = build_table_danger(decision, hand_tiles=rot["human_hand"], board=rot)
        if danger is not None:
            self._table_danger = danger

    def _review_human_choice(self, legal, chosen):
        """Freeze the public position before stepping, even on the final discard."""
        h, ev = self.human_seat, self._round_eval
        # Forced moves can follow the last reviewable choice.
        if ev["feedback"]:
            ev["last_valid"] = (ev["feedback"], ev["feedback_history"])
        ev["feedback"] = None
        ev["feedback_history"] = None
        pending = ev["reach_choice"]
        ev["reach_choice"] = None
        if not pending and len(legal) <= 1:
            return
        obs = self.obs_map[h]
        if pending:
            history, turn, end, original = pending
        else:
            end = self.mjai_cursor - self.kyoku_start_idx
            turn = max(1, self.states[h].at_turn)
            original = self._human_decision()
            history = public_history(self.env.mjai_log[self.kyoku_start_idx:self.mjai_cursor], h)
            if chosen.action_type == riichienv.ActionType.RIICHI:
                ev["reach_choice"] = (history, turn, end, original)
                return
        options = original["actions"]
        mine = selected_row(obs, chosen, options, declared=bool(pending))
        self._record_eval(h, original, mine)
        note = live_feedback(history, h, turn, legal, chosen, options, declared=bool(pending),
                             observation=obs, actual_id=mine["action_id"])
        moment = record_choice(end, turn, mine, original, note)
        if moment:
            ev["moments"].append(moment)
        if note:
            ev["feedback"] = note
            ev["feedback_history"] = history
            if note["grade"] != "ok":
                note["puzzle_id"] = "live:" + uuid.uuid4().hex

    def _action_ids(self, act):
        h = self.human_seat
        if self._states is None:
            # Native discard identity encodes the tile kind, draw origin and red bit.
            def discard_id(tile):
                drawn = tile == self.obs_map[h].drawn_tile
                return 20 * (tile // 4) + 2 * drawn + int(tile in (16, 52, 88))

            if act.action_type == riichienv.ActionType.DISCARD:
                return [discard_id(act.tile)]
            if act.action_type == riichienv.ActionType.RIICHI:
                # The declaration and its discard are one native action. Ask
                # the rules engine for legal cuts without advancing the game.
                after = self.env.clone().step({h: act})
                return sorted({discard_id(a.tile) + 4 for a in after[h].legal_actions()
                               if a.action_type == riichienv.ActionType.DISCARD})
            return []
        pending = self._round_eval["reach_choice"]
        decision = pending[-1] if pending else self.states[h].last_decision
        if not decision:
            return []
        rows = decision["actions"]
        if act.action_type == riichienv.ActionType.RIICHI:
            return [r["action_id"] for r in rows if 100 <= r["slot"] <= 136]
        try:
            return [selected_row(self.obs_map[h], act, rows, declared=bool(pending))["action_id"]]
        except ValueError:
            return []

    def apply_human_action(self, action_idx: int, action_id=None):
        with self.lock:
            h = self.human_seat
            if self.pending_round_summary is not None:
                raise InvalidGameAction("请先点击继续下一局")
            if self.env.done():
                raise InvalidGameAction("对局已结束")
            if h not in self.obs_map:
                return self._get_ui_state_unlocked()

            obs_h = self.obs_map[h]
            self._sync_player(h, obs_h)
            legal_h = obs_h.legal_actions()
            if action_idx < 0 or action_idx >= len(legal_h):
                raise InvalidGameAction("非法动作序号")

            chosen_act = legal_h[action_idx]
            if action_id is not None:
                if action_id not in self._action_ids(chosen_act):
                    raise InvalidGameAction("原生动作与当前合法动作不匹配")
            self._push_undo_snapshot()
            try:
                self._review_human_choice(legal_h, chosen_act)
            except Exception:
                logging.exception("Could not record human decision")
            actions = {h: chosen_act}
            # Also get actions for any bots reacting simultaneously (e.g. concurrent Ron/Pon/Chi)
            for p, obs in self.obs_map.items():
                if p == h:
                    continue
                actions[p] = self._bot_action(p, obs)

            self._step_env(actions)
            self._prepare_live_turn()
            self._process_new_log_events()
            return self._get_ui_state_unlocked()

    def _advance_round_unlocked(self):
        self._human_eval_cache = None
        self._table_danger = None
        self.pending_round_summary = None
        self._pending_feedback_history = None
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
            self._state_version += 1
            self._undo_stack.clear()
            return self._get_ui_state_unlocked()

    def live_public_inputs(self, puzzle_id, n, other_idx, other_id=None):
        with self.lock:
            if self.pending_round_summary is not None:
                note = self.pending_round_summary.get("final_decision")
                history = self._pending_feedback_history
            else:
                note = self._round_eval["feedback"]
                history = self._round_eval["feedback_history"]
            roles = ("pick", "other") if note and note.get("agreed") else ("other", "pick")
            if (n != 500 or not note or history is None or not puzzle_id or note.get("puzzle_id") != puzzle_id
                    or (other_idx is None and other_id is None)
                    or (other_id is not None and other_id != note[roles[1]]["action_id"])
                    or (other_idx is not None and other_idx != note[roles[1]]["action_idx"])):
                raise ValueError("上手复盘已失效或模拟选项不匹配")
            keys = ("action_idx", "action_id", "mjai_type", "pai", "consumed", "native_mjai")
            actions = [{k: note[role][k] for k in keys} for role in roles]
            return history, self.human_seat, actions

    def set_difficulties(self, diffs: List[str]):
        with self.lock:
            self._apply_difficulties_unlocked(diffs)
            self._state_version += 1
            return self._get_ui_state_unlocked()

    def get_ui_state(self) -> dict:
        with self.lock:
            return self._get_ui_state_unlocked(read_only=True)

    def _get_ui_state_unlocked(self, *, read_only=False) -> dict:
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

        opening = self._states is None
        waiting_bots = self._needs_bot_step(sync=not (opening or read_only))
        rules = rule_snapshot(self.env, h) if opening else self.states[h]
        human_hand = rot["human_hand"]
        legal_ui = []
        if not self.env.done() and self.pending_round_summary is None and h in self.obs_map:
            seen_legal = set()
            for idx, act in enumerate(self.obs_map[h].legal_actions()):
                item = action_to_ui(idx, act)
                if item["kind"] == "discard":
                    item["tsumogiri"] = act.tile == self.obs_map[h].drawn_tile
                ids = self._action_ids(act)
                item["action_ids"] = ids
                item["action_id"] = ids[0] if len(ids) == 1 else None
                if item["consume"]:
                    item["consume"] = sorted(item["consume"], key=sort_tile_key)
                dedup_key = (item["kind"], item["tile"], tuple(item["consume"]), tuple(ids))
                if dedup_key in seen_legal:
                    continue
                seen_legal.add(dedup_key)
                legal_ui.append(item)

        shanten, waits = compute_hand_shanten_waits(list(self.env.hands[h]), rules)

        # 1) Live unified Satori 3.0 Q-loss rating & stats for right sidebar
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
        if not opening and not read_only and legal_ui and not waiting_bots:
            self._refresh_table_danger(rot, forced=len(legal_ui) == 1)
        ukeire_map, discard_previews = discard_maps(
            rot, [] if waiting_bots else legal_ui, vis_counts, shanten, rules
        )

        # A unique discard preview can populate the badge, but it is not
        # a committed 13-tile wait for the tenpai animation.
        preview_waits = shanten == 0 and not waits and bool(discard_previews)
        waits, wait_options, missing = table_waits(rot, shanten, waits, discard_previews)
        wait_counts = []
        if shanten == 0 and waits:
            for w in waits:
                w34 = TILE_NAMES_37.index(mjai_to_deaka(w))
                wait_counts.append({"pai": w, "rem": max(0, 4 - vis_counts[w34])})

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
                d_ins = self.human_stats["deal_ins"] if s == h else 0
                mb, mtag = compute_macro_play_bonus(g_luck["score"], rks[s], sc[s], d_ins)
                standings.append({
                    "seat": (s - h) % 4,
                    "name": self.names[s],
                    "difficulty": self.difficulties[s],
                    "score": sc[s],
                    "rank": rks[s],
                    "avg_play": aggregate_play_score(self._match_eval[s]["play"], mb),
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
            "session_id": self._match_uid,
            "rev": self._state_version,
            "game_mode": self.game_mode,
            "model_tag": MODEL_TAG if opening else self.model.tag,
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
            "riichi_accepted": rot["riichi_accepted"],
            "human_hand": human_hand,
            "table_danger": self._table_danger,
            "has_drawn_gap": rot["has_drawn_gap"],
            "opp_hand_counts": rot["opp_hand_counts"],
            "melds": rot["melds"],
            "discards": rot["discards"],
            "last_actor": rot["last_actor"],
            "last_tile": rot["last_tile"],
            "turn": max(1, int(rules.at_turn)),
            "legal_actions": [] if waiting_bots else legal_ui,
            "waiting_for_bots": waiting_bots,
            "shanten": shanten,
            "waits": waits,
            "no_yaku_waits": missing,
            "wait_counts": wait_counts,
            "wait_options": wait_options,
            "preview_waits": preview_waits,
            "ukeire_map": ukeire_map,
            "discard_previews": discard_previews,
            "riichi_safe": riichi_safe,
            "live_eval": live_eval,
            "last_decision": self._round_eval["feedback"],
            "at_furiten": bool(rules.at_furiten),
            "pending_round_summary": self.pending_round_summary,
            "game_over": game_over_info,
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
            "game_mode": game_mode,
            "is_hanchan": game_mode == "4p-red-half",
            "source": "dojo",
            "uuid": match_uid,
            "room": room,
            "players": names,
            "pov_seat": human_seat,
            "final_scores": final_scores,
            "rounds": rounds_out,
        }
