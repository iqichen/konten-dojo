"""Replay a fully sampled four-player MJAI prefix in a fresh RiichiEnv."""

import random

from riichienv import ActionType, Phase, RiichiEnv
from riichienv.convert import tid_to_mjai


_TILES = tuple(map(tid_to_mjai, range(136)))
_COPIES = {t: tuple(i for i, p in enumerate(_TILES) if p == t) for t in set(_TILES)}
_CALLS = {"chi", "pon", "daiminkan"}
_KANS = {"daiminkan", "ankan", "kakan"}
_ACTIONS = {
    "dahai": ActionType.DISCARD, "reach": ActionType.RIICHI,
    "chi": ActionType.CHI, "pon": ActionType.PON, "daiminkan": ActionType.DAIMINKAN,
    "ankan": ActionType.ANKAN, "kakan": ActionType.KAKAN,
}


def _wall(events, rng):
    start = events[0]
    wall = [None] * 136
    copies = {p: list(ids) for p, ids in _COPIES.items()}

    def place(slot, pai):
        if not copies.get(pai) or wall[slot] is not None:
            raise ValueError("Invalid tile or exhausted copies")
        wall[slot] = copies[pai].pop()

    # Three packets of four and one last tile per seat, dealer first.
    for offset in range(4):
        hand = start["tehais"][(start["oya"] + offset) % 4]
        if not isinstance(hand, list) or len(hand) != 13:
            raise ValueError("Expected 13 starting tiles per player")
        for i, pai in enumerate(hand):
            place(16 * (i // 4) + 4 * offset + i % 4 if i < 12 else 48 + offset, pai)

    place(131, start["dora_marker"])
    draw, rinshan, indicator = 52, 135, 129
    after_kan = False
    for event in events[1:]:
        kind = event["type"]
        if kind in _KANS:
            after_kan = True
        elif kind == "dora":
            if indicator < 123:
                raise ValueError("Too many dora indicators")
            place(indicator, event["dora_marker"])
            indicator -= 2
        elif kind == "tsumo":
            if rinshan - draw < 14:
                raise ValueError("Live wall exhausted")
            if after_kan:
                if rinshan < 132:
                    raise ValueError("Too many rinshan draws")
                place(rinshan, event["pai"])
                rinshan -= 1
                after_kan = False
            else:
                place(draw, event["pai"])
                draw += 1

    # Include every unseen dead-wall slot, including ura and future kan markers.
    remaining = sorted(t for ids in copies.values() for t in ids)
    rng.shuffle(remaining)
    for i, tile in enumerate(wall):
        if tile is None:
            wall[i] = remaining.pop()
    return wall, wall[draw:rinshan + 1][::-1]


def _action(obs, event, drawn):
    kind = event["type"]
    for action in obs.legal_actions():
        if action.action_type != _ACTIONS[kind]:
            continue
        if kind == "dahai":
            # Same-name copies can represent either tedashi or tsumogiri.
            if _TILES[action.tile] != event["pai"] or (action.tile == drawn) is not event["tsumogiri"]:
                continue
        elif kind == "kakan":
            if _TILES[action.tile] != event["pai"]:
                continue
        elif kind != "reach":
            if sorted(_TILES[t] for t in action.consume_tiles) != sorted(event["consumed"]):
                continue
        return action
    raise ValueError(f"No legal {kind} for seat {event['actor']}")


def _passes(observations, except_seat=None):
    return {p: next(a for a in obs.legal_actions() if a.action_type == ActionType.PASS)
            for p, obs in observations.items() if p != except_seat}


def _verify(env, events, seat, remaining):
    # Read the log once. Draws, indicator reveals and riichi acceptance are
    # emitted by the engine and must agree with the supplied order as well.
    actual = env.mjai_log[1:]  # omit start_game
    if len(actual) != len(events):
        raise ValueError("Unexpected replay event count")
    start = events[0]
    hands = [h.copy() for h in start["tehais"]]
    markers = [start["dora_marker"]]
    scores = start["scores"].copy()
    declared = [False] * 4
    for i, (expected, emitted) in enumerate(zip(events, actual)):
        kind = expected["type"]
        for key, value in emitted.items():
            if key == "tehais":
                same = list(map(sorted, hands)) == list(map(sorted, value))
            elif key == "consumed":
                same = isinstance(expected[key], list) and sorted(expected[key]) == sorted(value)
            elif kind == "ankan" and key == "pai" and key not in expected:
                continue  # optional in MJAI, all four tiles are in consumed
            else:
                same = type(expected[key]) is type(value) and expected[key] == value
            if not same:
                raise ValueError(f"Event {i} differs on {key}")

        actor = expected.get("actor")
        if kind == "tsumo":
            hands[actor].append(expected["pai"])
        elif kind in ("dahai", "kakan"):
            hands[actor].remove(expected["pai"])
        elif kind in _CALLS or kind == "ankan":
            for pai in expected["consumed"]:
                hands[actor].remove(pai)
        elif kind == "dora":
            markers.append(expected["dora_marker"])
        elif kind == "reach_accepted":
            scores[actor] -= 1000
            declared[actor] = True

    draw = events[-1]["type"] == "tsumo"
    response = events[-1]["type"] == "dahai"
    if response:
        if env.phase != Phase.WaitResponse or seat not in env.active_players:
            raise ValueError("Missing response decision")
    elif env.phase != Phase.WaitAct or env.active_players != [seat]:
        raise ValueError("Missing self decision")
    if ((not response and draw != (env.drawn_tile is not None))
            or (draw and _TILES[env.drawn_tile] != events[-1]["pai"]) or env.wall != remaining
            or [sorted(_TILES[t] for t in hand) for hand in env.hands] != list(map(sorted, hands))
            or [_TILES[t] for t in env.dora_indicators] != markers
            or env.scores() != scores or env.riichi_declared != declared
            or env.riichi_sticks != start["kyotaku"] + sum(declared)):
        raise ValueError("Replay state differs from sampled history")


def replay_public_world(events: list[dict], seat: int, rng: random.Random) -> RiichiEnv:
    """Replay through a self action or response opportunity. Reject incomplete or illegal samples."""
    try:
        if (not isinstance(rng, random.Random) or type(seat) is not int or seat not in range(4)
                or len(events) < 2
                or not all(isinstance(e, dict) for e in events)
                or events[0]["type"] != "start_kyoku"):
            raise ValueError("Expected a complete four-player prefix")
        last = events[-1]
        if last["actor"] == seat:
            if last["type"] not in ("tsumo", "chi", "pon"):
                raise ValueError("Expected a self decision")
        elif last["type"] != "dahai":
            raise ValueError("Expected an opponent discard")
        start = events[0]
        if (start["oya"] not in range(4)
                or not isinstance(start["tehais"], list) or len(start["tehais"]) != 4
                or not isinstance(start["scores"], list) or len(start["scores"]) != 4
                or any(type(s) is not int for s in start["scores"])):
            raise ValueError("Invalid four-player starting position")
        wall, remaining = _wall(events, rng)
        env = RiichiEnv(game_mode="4p-red-half", seed=0, validate_actions=True)
        obs = env.reset(oya=start["oya"], wall=wall, scores=start["scores"],
                        round_wind="ESWN".index(start["bakaze"]),
                        honba=start["honba"], kyotaku=start["kyotaku"])
        for event in events[1:]:
            kind = event["type"]
            if kind in ("dora", "reach_accepted"):
                continue
            if env.phase == Phase.WaitResponse and kind not in _CALLS:
                # Passing a legal ron must go through step to preserve furiten.
                obs = env.step(_passes(obs))
            if kind == "tsumo":
                continue
            actor = event["actor"]
            actions = _passes(obs, actor)
            actions[actor] = _action(obs[actor], event, env.drawn_tile)
            obs = env.step(actions)
        _verify(env, events, seat, remaining)
        return env
    except (KeyError, TypeError, IndexError, OverflowError, RuntimeError, StopIteration) as exc:
        raise ValueError("Malformed or illegal sampled history") from exc
