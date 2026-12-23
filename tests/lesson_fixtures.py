"""Fixed public decisions and their saved Satori scores."""
import json
from pathlib import Path


ROOT = Path(__file__).parent / "fixtures"
LESSONS = sorted(path.stem for path in (ROOT / "events").glob("*.json"))
DEMO = "discard-6m-vs-3p"
PRESSURE = "riichi-pressure"


def saved_lesson(name):
    return json.loads((ROOT / f"scores/{name}.json").read_text(encoding="utf8"))


def example(name):
    data = json.loads((ROOT / f"events/{name}.json").read_text(encoding="utf8"))
    return data["events"], data["seat"], saved_lesson(name)["satori_options"][:2]


def native_cut(pai, q=0., *, reach=False, drawn=False):
    """Synthetic teaching row with an actual FTT discard identity."""
    from backend.ai.satori_actions import TILE_NAMES_37, mjai_to_deaka
    t = TILE_NAMES_37.index(pai)
    idx = t + 100 * reach
    aid = 20 * TILE_NAMES_37.index(mjai_to_deaka(pai)) + 4 * reach + 2 * drawn + int(t >= 34)
    mj = dict(type="reach" if reach else "dahai", pai=pai, tsumogiri=drawn)
    return dict(action_id=aid, action_idx=idx, idx=idx, slot=idx, label=pai, mjai=mj,
                mjai_type=mj["type"], pai=pai, q=q, q_loss=-q, relative_pt=None,
                native_mjai=dict(mj, type="reach_dahai") if reach else mj)
