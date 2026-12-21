"""Construct seat-local observation streams for analysis and four-seat reviews."""
import json
from collections import Counter
from typing import List


def serialize_events_by_seat(kyoku_events: List[dict]) -> List[List[str]]:
    """Pre-serialize MJAI events once per seat so multiple options reuse identical JSON strings."""
    by_seat: List[List[str]] = [[], [], [], []]
    for ev in kyoku_events:
        t = ev.get("type")
        if t == "start_kyoku":
            tehais = ev["tehais"]
            for p in range(4):
                ev_p = dict(ev)
                ev_p["tehais"] = [
                    tehais[s] if s == p else ["?"] * len(tehais[s])
                    for s in range(4)
                ]
                by_seat[p].append(json.dumps(ev_p, separators=(",", ":")))
        elif t == "tsumo":
            actor = ev.get("actor")
            full_s = json.dumps(ev, separators=(",", ":"))
            masked_s = json.dumps({"type": "tsumo", "actor": actor, "pai": "?"}, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(full_s if p == actor else masked_s)
        else:
            raw_s = json.dumps(ev, separators=(",", ":"))
            for p in range(4):
                by_seat[p].append(raw_s)
    return by_seat


def public_history(events, seat):
    """Mask a trusted MJAI prefix already sliced at the decision point."""
    public = []
    for ev in events:
        t = ev["type"]
        if t == "start_kyoku":
            ev = {k: ev[k] for k in ("type", "bakaze", "kyoku", "honba", "kyotaku",
                                      "oya", "scores", "dora_marker")}
            hands = [["?"] * 13 for _ in range(4)]
            hands[seat] = list(events[0]["tehais"][seat])
            ev["tehais"] = hands
        elif t == "tsumo":
            ev = dict(type=t, actor=ev["actor"], pai=ev["pai"] if ev["actor"] == seat else "?")
        elif t not in {"reach", "reach_accepted", "dahai", "pon", "chi", "daiminkan",
                        "ankan", "kakan", "dora"}:
            raise ValueError("局面含未支持的事件")
        else:
            ev = {k: ev[k] for k in ("type", "actor", "target", "pai", "consumed", "tsumogiri", "dora_marker") if k in ev}
        public.append(ev)
    return public


def visible_tile_counts(history, seat):
    """Count each visible physical tile once, keeping red fives distinct."""
    seen = Counter(history[0]["tehais"][seat])
    original = history[0]["dora_marker"]
    seen[original] += 1
    for e in history[1:]:
        t = e["type"]
        if t == "dora":
            seen[e["dora_marker"]] += 1
        if (t == "tsumo" and e["actor"] == seat) or (t == "dahai" and e["actor"] != seat):
            seen[e["pai"]] += 1
        if e.get("actor") != seat:
            if t in ("chi", "pon", "daiminkan", "ankan"):
                seen.update(e["consumed"])
            if t == "kakan":
                seen[e["pai"]] += 1
    # A claimed self-discard was already counted on entering our hand.
    return seen
