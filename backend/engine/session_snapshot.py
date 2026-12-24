"""Single-use live decision snapshots. The session lock protects the undo stack."""
from copy import deepcopy
from dataclasses import dataclass
import logging

import riichienv


_GAME_FIELDS = (
    "_step_id", "_synced_step", "mjai_cursor", "kyoku_start_idx", "_bot_reach",
    "_human_eval_cache", "_table_danger", "human_stats", "_round_flags", "_round_eval",
    "_human_match_eval", "_match_eval", "pending_round_summary", "_pending_feedback_history",
    "_pending_round_end_idx", "_pending_next_kyoku_idx",
)
_PLAYER_FIELDS = ("_hand", "_pending", "_pending_seq", "event_count", "last_decision",
                  "_started", "_last_seq")


def _copy_fields(obj, names):
    return deepcopy({name: getattr(obj, name) for name in names})


@dataclass
class _Seat:
    fields: dict
    events: list
    hand: int
    index: int
    memory: object = None

    @classmethod
    def capture(cls, state):
        session = state._session
        return cls(_copy_fields(state, _PLAYER_FIELDS), deepcopy(session.events),
                   session.hand, session.index)

    def save_memory(self, runner):
        cache = runner.cache
        if cache is None:
            self.memory = runner.rings[0].clone()
        else:
            self.memory = (cache.kv.detach().cpu(), cache.position.detach().cpu())

    def restore(self, state, current_hand):
        session = state._session
        runner = session.runner
        session.reset_hand()  # fresh native projector, same graph-bound cache
        if self.memory is None and current_hand:
            if self.events:
                session.feed(self.events, need_outcome=False)
        else:
            for event in self.events:
                session.projector.apply(event)
            if self.memory is not None:
                if runner.cache is None:
                    runner.rings[0].close()
                    runner.rings[0] = self.memory
                else:
                    kv, position = self.memory
                    runner.cache.kv.copy_(kv)
                    runner.cache.position.copy_(position)
        session.events = self.events
        session.hand, session.index = self.hand, self.index
        vars(state).update(self.fields)


@dataclass
class DecisionSnapshot:
    step_count: int
    fields: dict
    seats: list
    env: object = None
    observations: dict | None = None

    @classmethod
    def capture(cls, game):
        with game.model._infer_lock:
            snap = cls(len(game.replay_steps), _copy_fields(game, _GAME_FIELDS),
                       [_Seat.capture(state) for state in game.states])
            try:
                snap.env = game.env.clone()
                # Keep the exact step result. Re-querying a clone may return empty
                # deltas, including for simultaneous responders still awaiting sync.
                snap.observations = dict(game.obs_map)
                for seat, state in zip(snap.seats, game.states):
                    seat.save_memory(state._session.runner)
            except Exception:
                logging.warning("Keeping replay-only undo point", exc_info=True)
                snap.evict()
            return snap

    def evict(self):
        self.env = self.observations = None
        for seat in self.seats:
            seat.memory = None

    def _replay_env(self, game):
        # Rebuild only the Rust environment. Seat histories already contain
        # exactly the private prefix each projector consumed at this boundary.
        env = riichienv.RiichiEnv(game_mode=game.game_mode, seed=game.seed)
        obs = env.reset(**(game.init_state or {}))
        start = self.fields["kyoku_start_idx"]
        # Reading mjai_log materializes the whole match in Python. Only inspect
        # the four saved seat boundaries, never every historical step.
        boundaries = set(self.fields["_synced_step"])
        current = {0} if len(env.mjai_log) > start else set()
        for step, record in enumerate(game.replay_steps[:self.step_count], 1):
            obs = env.step({int(p): obs[int(p)].legal_actions()[i] for p, i in record.items()})
            if step in boundaries and len(env.mjai_log) > start:
                current.add(step)
        if len(env.mjai_log) != self.fields["mjai_cursor"]:
            raise RuntimeError("Undo replay diverged")
        return env, obs, current

    def restore(self, game):
        env, obs = self.env, self.observations
        current = set(self.fields["_synced_step"])
        if env is None or len(env.mjai_log) != self.fields["mjai_cursor"]:
            env, obs, current = self._replay_env(game)
        with game.model._infer_lock:
            for seat, state, synced in zip(self.seats, game.states, self.fields["_synced_step"]):
                # A seat still in the previous hand will reset on its next start_kyoku.
                seat.restore(state, synced in current)
        game.env, game.obs_map = env, obs
        del game.replay_steps[self.step_count:]
        vars(game).update(self.fields)
        game._ui_cache = game._full_review_cache = None
        game._state_version += 1
