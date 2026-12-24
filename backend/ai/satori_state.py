"""A private, incremental four-player MJAI view. No model import at module load."""
from contextlib import AbstractContextManager, contextmanager
from copy import deepcopy
from functools import lru_cache
import json
from threading import RLock

import riichienv

from .satori_actions import TILE_NAMES_37, mjai_to_deaka

_FIELDS = {
    "start_game": (), "end_game": (), "end_kyoku": (),
    "start_kyoku": ("bakaze", "kyoku", "honba", "kyotaku", "scores", "oya", "dora_marker"),
    "tsumo": ("actor", "pai"), "dahai": ("actor", "pai", "tsumogiri"),
    "dora": ("dora_marker",), "reach": ("actor",), "reach_accepted": ("actor",),
    "hora": ("actor", "target", "deltas"), "ryukyoku": ("reason", "deltas"),
    "none": (),
    **{t: ("actor", "target", "pai", "consumed") for t in
       ("chi", "pon", "daiminkan", "ankan", "kakan")},
}


@lru_cache(maxsize=1024)
def _parse_event(raw):
    # Never expose the cached dict. visible_event copies only permitted fields.
    return json.loads(raw)


def visible_event(event, seat):
    if seat not in range(4):
        raise ValueError("Invalid seat")
    raw = _parse_event(event) if isinstance(event, str) else event
    kind = raw["type"]
    if kind not in _FIELDS:
        raise ValueError(f"Unsupported MJAI event {kind}")
    # MJAI whitelisted fields are scalars or flat arrays of tiles/points.
    view = {"type": kind}
    for key in _FIELDS[kind]:
        if key in raw:
            value = raw[key]
            view[key] = value.copy() if isinstance(value, list) else value
    if kind == "start_kyoku":
        hand = list(raw["tehais"][seat])
        if len(hand) != 13 or any(t not in TILE_NAMES_37 for t in hand):
            raise ValueError("A real 13-tile seat-local start hand is required")
        view["tehais"] = [hand if i == seat else ["?"] * 13 for i in range(4)]
    elif kind == "tsumo" and raw["actor"] != seat:
        view["pai"] = "?"
    return view


def _tile(pai):
    return TILE_NAMES_37.index(mjai_to_deaka(pai))


def seat_rules(env, seat):
    """HandEvaluator returns 34-kind IDs. Only physical river IDs need // 4."""
    hand = list(env.hands[seat])
    if len(hand) % 3 == 2 and getattr(env, "drawn_tile", None) in hand:
        hand.remove(env.drawn_tile)
    waits = (set(riichienv.HandEvaluator(hand, env.melds[seat]).get_waits())
             if len(hand) % 3 == 1 else set())
    if not waits.issubset(range(34)):
        raise ValueError("Invalid wait kind returned by HandEvaluator")
    missed_riichi = getattr(env, "missed_agari_riichi", None)
    furiten = (env.missed_agari_doujun[seat] or bool(missed_riichi and missed_riichi[seat])
               or any(t // 4 in waits for t in env.discards[seat]))
    return tuple(i in waits for i in range(34)), bool(furiten)


@lru_cache(maxsize=8192)
def _waits(kinds):
    counts = [0] * 34
    hand = []
    for t in kinds:
        hand.append(t * 4 + counts[t])
        counts[t] += 1
    if len(hand) % 3 != 1 or riichienv.calculate_shanten(hand) != 0:
        return (False,) * 34
    return tuple(n < 4 and riichienv.calculate_shanten(hand + [i * 4 + n]) == -1
                 for i, n in enumerate(counts))


class TurnCounter:
    """One seat. Only concealed and added kans extend the current turn."""
    def __init__(self):
        self.turn = 0
        self.skip_draw = False

    def advance(self, kind):
        if kind == "start_kyoku":
            self.turn = 0
            self.skip_draw = False
        elif kind in ("chi", "pon", "tsumo"):
            self.turn += int(kind != "tsumo" or not self.skip_draw)
            self.skip_draw = False
        elif kind in ("ankan", "kakan"):
            self.skip_draw = True
        return self.turn


class _Hand(TurnCounter):
    def __init__(self):
        self.tiles = []
        self.river = set()
        super().__init__()
        self.declared = self.accepted = self.passed = False
        self.draw = self.last_actor = self.last_tile = None
        self.exact = None

    def update(self, e, seat):
        kind, own = e["type"], e.get("actor") == seat
        self.exact = None
        if kind == "start_kyoku":
            self.tiles = list(e["tehais"][seat])
        if kind == "dahai":
            self.last_actor, self.last_tile = e["actor"], e["pai"]
        if not own:
            return
        self.advance(kind)
        if kind == "tsumo":
            self.draw = e["pai"]
            self.tiles.append(self.draw)
            if not self.accepted:
                self.passed = False
        elif kind == "dahai":
            self.tiles.remove(e["pai"])
            self.river.add(_tile(e["pai"]))
            self.draw = None
        elif kind in ("pon", "chi", "daiminkan", "ankan", "kakan"):
            consumed = [e["pai"]] if kind == "kakan" else e["consumed"]
            for t in consumed:
                self.tiles.remove(t)
            self.draw = None
        elif kind == "reach":
            self.declared = True
        elif kind == "reach_accepted":
            self.accepted = True

    def waits(self):
        if self.exact is not None:
            return self.exact[0]
        tiles = list(self.tiles)
        if self.draw is not None:
            tiles.remove(self.draw)
        return _waits(tuple(sorted(map(_tile, tiles))))


class _RonTracker:
    """Observe intermediate legal menus without decoding model outputs."""
    def __init__(self, projector, state):
        self.projector = projector
        self.state = state
        self.ron = state._ron_offered(state.last_decision)

    def apply(self, event):
        self.state._advance_hand(event, self.ron)
        frame = self.projector.apply(event)
        self.ron = frame is not None and any(
            i < 682 and move["type"] == "hora" and move.get("target") != self.state.seat
            for i, move in frame.actions)
        return frame


class PlayerState(AbstractContextManager):
    def __init__(self, seat, model, bot=None, *, live=False):
        if seat not in range(4):
            raise ValueError(seat)
        # Retain the live keyword for callers. All single-seat evaluations now share the lease path.
        self.seat, self.model = seat, model
        self.engine = getattr(model, "engine", model)
        self.bot = bot or self.engine.bot
        self._lock = getattr(model, "_infer_lock", RLock())
        with self._lock:
            if hasattr(model, "_register"):
                model._register(self)
            self._session = self._open_session()
        self._clear()

    def _open_session(self):
        opener = getattr(self.model, "open_live_session", None)
        return (opener or self.engine.open_session)(self.seat, self.bot)

    def _release(self, session):
        release = getattr(self.model, "release_live_session", None)
        if release is None:
            session.close()
        else:
            release(session)

    @contextmanager
    def _probe(self):
        session = self._open_session()
        try:
            yield session
        except BaseException:
            session.close()
            raise
        else:
            self._release(session)

    def _clear(self):
        self._hand = _Hand()
        self._pending = []
        self._pending_seq = None
        self.event_count = 0
        self.last_decision = None
        self._started = False
        self._last_seq = None

    def _check(self):
        if self._session is None:
            raise RuntimeError("Closed player state")

    def reset_hand(self):
        with self._lock:
            self._check()
            self._session.reset_hand()
            self._clear()

    def clone(self):
        with self._lock:
            self._check()
            other = object.__new__(PlayerState)
            other.__dict__ = self.__dict__.copy()
            other._hand = deepcopy(self._hand)
            other._pending = deepcopy(self._pending)
            other.last_decision = deepcopy(self.last_decision)
            source = self._session
            if getattr(self.model, "is_cuda", False) and hasattr(self.model, "open_live_session"):
                # A native clone allocates an eager runner. Lease a distinct
                # graph-bound ring and copy the exact same projector prefix.
                clone = self._open_session()
                try:
                    clone.hand, clone.index = source.hand, source.index
                    clone.events = deepcopy(source.events)
                    for event in clone.events:
                        clone.projector.apply(event)
                    clone.runner.cache.kv.copy_(source.runner.cache.kv)
                    clone.runner.cache.position.copy_(source.runner.cache.position)
                except BaseException:
                    clone.close()
                    raise
                other._session = clone
            else:
                other._session = source.clone()
            if hasattr(self.model, "_register"):
                self.model._register(other)
            return other

    def queue_events(self, events, *, sequence=None):
        with self._lock:
            self._check()
            if sequence is not None and sequence in (self._pending_seq, self._last_seq):
                return
            if isinstance(events, (dict, str)):
                events = [events]
            visible = [visible_event(e, self.seat) for e in events]
            self._pending.extend(e for e in visible if e["type"] != "none")
            if sequence is not None:
                self._pending_seq = sequence

    def queue_replay(self, events, sequence, env):
        """Keep only the most recent hand, retaining absolute native offsets."""
        with self._lock:
            start = len(self._pending)
            self.queue_events(events, sequence=sequence)
            for i in range(len(self._pending) - 1, start - 1, -1):
                if self._pending[i]["type"] == "start_kyoku":
                    skipped = self._pending[:i]
                    self._session.hand += sum(e["type"] == "start_kyoku" for e in skipped)
                    self._session.index += i
                    self.event_count += i
                    del self._pending[:i]
                    break
            # A seat may not be present at the takeover boundary.
            return seat_rules(env, self.seat)

    def finish_replay(self, rules, *, current, outcome):
        with self._lock:
            if current:
                self.update_events([], need_outcome=outcome)
            else:
                # The seat's next observation will reset the ring. Preserve
                # the last visible hand and projector for rules and undo only.
                session = self._session
                tracker = _RonTracker(session.projector, self)
                for event in self._pending:
                    if event["type"] == "start_kyoku":
                        session.events.clear()
                        session.hand += 1
                    session.index += 1
                    session.events.append(event)
                    tracker.apply(event)
                self._pending.clear()
                self._last_seq, self._pending_seq = self._pending_seq, None
                self.last_decision = None
            self._hand.exact = rules

    def _advance_hand(self, event, ron_offered):
        kind = event["type"]
        if kind in ("start_game", "start_kyoku"):
            self._hand = _Hand()
            self._started = kind == "start_kyoku"
        elif not self._started and kind != "end_game":
            raise ValueError("Missing start_kyoku")
        if ron_offered and kind in ("tsumo", "dahai", "chi", "pon", "daiminkan", "ankan", "kakan"):
            self._hand.passed = True
        self._hand.update(event, self.seat)
        self.event_count += 1
        if kind in ("end_kyoku", "end_game"):
            self._started = False

    def _feed(self, current, outcome):
        session = self._session
        if not hasattr(session, "projector"):
            # Minimal third-party sessions only accept individual events.
            result = self.last_decision
            for i, event in enumerate(current):
                self._advance_hand(event, self._ron_offered(result))
                result = session.feed(event, need_outcome=outcome and i == len(current) - 1)
            return result
        if len(current) == 1:
            self._advance_hand(current[0], self._ron_offered(self.last_decision))
            return session.feed(current, need_outcome=outcome)
        tracker = _RonTracker(session.projector, self)
        session.projector = tracker
        try:
            return session.feed(current, need_outcome=outcome)
        finally:
            session.projector = tracker.projector

    def _ron_offered(self, decision):
        return any(a["slot"] == 43 and a["mjai"].get("target") != self.seat
                   for a in (decision or {}).get("actions", ()))

    def update_events(self, events, encode_last=None, *, need_outcome=True, sequence=None):
        """sequence is an optional monotonic caller step. Equal masked events may be distinct."""
        with self._lock:
            self._check()
            if sequence is not None and self._last_seq is not None:
                if sequence == self._last_seq:
                    return self.last_decision
                if sequence < self._last_seq:
                    raise ValueError("Stale event sequence")
            self.queue_events(events, sequence=sequence)
            sequence, self._pending_seq = self._pending_seq, None
            if not self._pending:
                return self.last_decision
            current, self._pending = self._pending, []
            try:
                self.last_decision = self._feed(current, need_outcome and encode_last is not False)
                if sequence is not None:
                    self._last_seq = sequence
                return self.last_decision
            except BaseException:
                # A failed native step can leave the ring and projector at different clocks.
                self._session.close()
                self._session = None
                raise

    def decision(self, need_outcome=True):
        with self._lock:
            self._check()
            if self._pending:
                self.update_events([], need_outcome=need_outcome)
            cached = self.last_decision
            if cached and need_outcome and not cached["metadata"]["outcome"]:
                # An explicitly actor-only session has discarded the outcome taps.
                # Upgrade once on an isolated session, never advance the live ring twice.
                with self._probe() as probe:
                    full = probe.feed(self._session.events, need_outcome=True)
                    if full is None:
                        raise RuntimeError("Lost decision during outcome upgrade")
                    full["metadata"].update(cached["metadata"], outcome=True)
                    self.last_decision = full
            return self.last_decision

    def update(self, event):
        return self.update_events([event])

    def flush_only(self):
        self.update_events([], need_outcome=False)

    def sync_rules(self, env):
        """Optional exact RiichiEnv override at the current decision boundary."""
        with self._lock:
            self._hand.exact = seat_rules(env, self.seat)

    @property
    def waits(self):
        return self._hand.waits()

    @property
    def at_furiten(self):
        h = self._hand
        if h.exact is not None:
            return bool(h.exact[1])
        waits = self.waits
        return h.passed or any(waits[t] for t in h.river)

    @property
    def at_turn(self):
        return self._hand.turn

    @property
    def self_riichi_accepted(self):
        return self._hand.accepted

    @property
    def self_riichi_declared(self):
        return self._hand.declared

    @property
    def last_discard_actor(self):
        return self._hand.last_actor

    def last_self_tsumo(self):
        return self._hand.draw

    def last_kawa_tile(self):
        return self._hand.last_tile

    def close(self):
        with self._lock:
            if self._session is not None:
                self._release(self._session)
                self._session = None
                self.engine = None
                self._clear()

    def __exit__(self, *exc):
        self.close()
