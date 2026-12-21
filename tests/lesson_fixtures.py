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
