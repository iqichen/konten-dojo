"""One shared actor lane per simulation job. Table indices never move mid-hand."""
from contextlib import contextmanager

from backend.ai.satori_actions import play_action
from backend.ai.satori_batch import GPU_ROLLOUT_SLOT, _RolloutSlot
from backend.ai.satori_engine import RolloutScheduler, _choose

_CPU_LANE = _RolloutSlot()


@contextmanager
def actor_lane(model, cancelled=None, existing=None, *, large=False):
    if existing is not None:
        yield existing
        return
    width = (192 if large else 96) if model.is_cuda else 32
    slot = GPU_ROLLOUT_SLOT if model.is_cuda else _CPU_LANE
    token = object()
    lane = slot.acquire(token, model, cancelled)
    keep = None
    try:
        if lane is not None and lane.width != width:
            lane.release()
            lane = None
        if lane is None or lane._closed:
            lane = RolloutScheduler(model, max_batch=width)
        lane.begin_job(cancelled)
        yield lane
        lane.end_job()
        if model.is_cuda and lane._runner is not None and lane._runner.graph is not None:
            keep = lane
        else:
            lane.release()
    except BaseException:
        if lane is not None:
            lane.release()
        raise
    finally:
        slot.finish(token, model, keep)


def advance_tables(lane, games):
    """A new observation can contain a seat's entire backlog. Use one common
    event cursor per table instead, including all forced moves and dora reveals.
    """
    rows = [None] * lane.size
    requested = set()
    for i, game in enumerate(games):
        if game["done"]:
            continue
        log = game["env"].mjai_log
        if "turn_counts" in game:
            game["tick_log"] = log
        events = log[game["cursor"]:]
        game["cursor"] = len(log)
        if events:
            if "turn_counts" in game:
                for event in events:
                    if event.get("actor") is not None:
                        game["turn_counts"][event["actor"]].advance(event["type"])
            if "closed_seats" in game:
                # Concealed kans preserve eligibility for riichi.
                for event in events:
                    if event["type"] in ("chi", "pon", "daiminkan", "kakan", "reach"):
                        game["closed_seats"].discard(event["actor"])
            rows[4*i:4*i+4] = [events] * 4
            # All four private histories advance. Only decisions with a choice
            # require deserializing the native menu and gathering device logits.
            game["legal"] = {p: obs.legal_actions() for p, obs in game["obs_map"].items()}
            requested.update(4*i+p for p, legal in game["legal"].items()
                             if p not in game["pending"] and len(legal) > 1)
    return lane.advance_menus(rows, requested=requested)


def table_actions(game, menus, index, difficulty, forced=None):
    actions = {}
    pending = game["pending"]
    cached = game.pop("legal", {})
    for p, obs in game["obs_map"].items():
        legal = cached[p] if p in cached else obs.legal_actions()
        if not legal:
            continue
        row = (forced or {}).get(p)
        if row is None and len(legal) > 1 and p not in pending:
            menu = menus[4*index + p]
            if not menu:
                raise ValueError(f"No native policy for seat {p} at event {game['cursor']}")
            row = _choose(menu, difficulty[p], game["rngs"][p])
        actions[p] = play_action(obs, row, pending, p, legal=legal)
    return actions


def step_table(item):
    game, actions = item
    game["obs_map"] = game["env"].step(actions)


def option_key(option):
    return option["action_id"] if option.get("action_id") is not None else option["action_idx"]


def forced_choice(option, menu):
    """The sampled world's private seat menu must contain the requested physical move."""
    if option.get("action_id") is not None:
        matches = [a for a in menu if a["action_id"] == option["action_id"]]
    else:
        matches = [a for a in menu if a["idx"] == option["action_idx"]]
    if len(matches) != 1:
        raise ValueError("缺少唯一的原生模拟动作")
    row = matches[0]
    if row["idx"] != option["action_idx"]:
        raise ValueError("原生模拟动作与展示动作不一致")
    return row
