"""Check public sampling and hidden-information invariance on generated puzzles."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

from backend.analysis.public_rollout import public_rollout, sample_worlds
from backend.analysis.public_worlds import PublicPosition
from backend.puzzle.puzzle_gen import PuzzleBank


def check_pairs(bank):
    for name in ("efficiency", "defense", "riichi"):
        puzzle, _ = bank._build_one_puzzle(name, 4)
        events, seat, actions = bank.public_inputs(puzzle["puzzle_id"])
        opts = [o for o in actions if o["mjai_type"] in ("dahai", "reach")][:2]
        assert len(opts) == 2, name
        for seed in (51423,62105,92537):
            start = perf_counter()
            report = public_rollout(events,seat,*opts,seed=seed)
            rows = report["sides"]
            print(name,seed,round(perf_counter()-start,2),report["comparison"]["delta"],
                  report["comparison"]["half_width"],
                  [[r[k] for k in ("win","instant","later","up","down")] for r in rows],flush=True)
            if seed == 51423:
                changed = deepcopy(events)
                for p in range(4):
                    if p != seat:
                        changed[0]["tehais"][p] = ["1m"]*13
                for e in changed:
                    if e["type"]=="tsumo" and e["actor"] != seat:
                        e["pai"] = "5sr"
                changed[0]["wall"] = ["N"] * 136
                alt = [dict(o, q=-999, intent={}, action_idx=-1, shanten=7) for o in opts]
                assert report == public_rollout(changed,seat,*alt,seed=seed)
                print(name,"full report invariant",flush=True)


def sweep(bank):
    stats = Counter()
    errors = Counter()
    for stage in ("efficiency","defense","riichi","all_last"):
        for _ in range(16):
            puzzle,meta = bank._build_one_puzzle(stage,4)
            ev,seat = meta["kyoku_events"],meta["pov_seat"]
            try:
                position = PublicPosition.from_events(ev,seat)
                worlds,diag = sample_worlds(position,4,51423,bank.model)
                stats["positions"] += 1
                stats["riichi"] += bool(position.forbidden)
                stats["double_pressure"] += len(position.forbidden) >= 2
                stats["attempts"] += diag["attempts"]
                stats["accepted"] += diag["accepted"]
                stats["worlds"] += len(worlds)
                assert position.board["human_hand"] == puzzle["board"]["human_hand"]
                assert all(world.scores() == meta["env_snap"].scores() for world,_ in worlds)
            except ValueError as exc:
                errors[str(exc)] += 1
    print("sweep",dict(stats),dict(errors),flush=True)


if __name__ == "__main__":
    bank = PuzzleBank()
    check_pairs(bank)
    sweep(bank)
