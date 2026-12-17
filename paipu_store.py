"""
Unified local replay library manager (`replays/{majsoul,puzzles,plays}/` + `replays/index.json`).

Pure-ASCII directory layout with chronological human-readable filenames and a lightweight
JSON index so the right-sidebar Paipu Library opens in 0ms even with dozens of Majsoul replays.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from platformdirs import user_data_path


BASE_DIR = user_data_path(appname='konten-dojo', appauthor='iqichen')
REPLAYS_DIR = BASE_DIR / "replays"
SUBDIRS = {
    "majsoul": REPLAYS_DIR / "majsoul",
    "puzzle": REPLAYS_DIR / "puzzles",
    "play": REPLAYS_DIR / "plays",
}
INDEX_PATH = REPLAYS_DIR / "index.json"

_lock = threading.Lock()


def _ensure_dirs():
    REPLAYS_DIR.mkdir(parents=True, exist_ok=True)
    for d in SUBDIRS.values():
        d.mkdir(parents=True, exist_ok=True)


def _safe_name(s: str, max_len: int = 24) -> str:
    s = re.sub(r'[\\/:*?"<>|\s]+', "_", str(s or "").strip())
    s = s.strip("_")
    return s[:max_len] if s else "item"


def _load_index_unlocked() -> List[dict]:
    _ensure_dirs()
    try:
        raw = INDEX_PATH.read_bytes()
    except FileNotFoundError:
        return []
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
            raise ValueError("索引应为对象列表")
        return data
    except ValueError as exc:
        backup = INDEX_PATH.with_name(f"{INDEX_PATH.name}.corrupt.{time.time_ns()}")
        with backup.open("xb") as out:
            out.write(raw)
        raise ValueError(f"牌谱索引损坏，已备份至 {backup}，请修复原索引") from exc


def _save_index_unlocked(entries: List[dict]):
    _ensure_dirs()
    tmp = INDEX_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, INDEX_PATH)


def archive_majsoul(raw_bytes: bytes, review_res: dict, source_uuid: str = "", source: str = "majsoul") -> dict:
    """Auto-archive a reviewed Majsoul or Tenhou replay into `replays/majsoul/` (deduplicated by uuid)."""
    _ensure_dirs()
    is_xml = raw_bytes.lstrip()[:1] == b"<"
    try:
        parsed = {} if is_xml else json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        parsed = {}
    ms_uuid = str(source_uuid or parsed.get("uuid") or "").strip()
    short_id = _safe_name(ms_uuid.split("-")[-1] if ms_uuid else uuid.uuid4().hex[:6], 8)

    pov_seat = int(review_res.get("pov_seat", 0))
    seats = review_res.get("seats") or []
    pov_data = next((s for s in seats if int(s.get("seat", -1)) == pov_seat), seats[0] if seats else {})

    if source == "dojo":
        src = "dojo"
    elif source == "tenhou" or is_xml or str(review_res.get("room") or "").startswith("天凤"):
        src = "tenhou"
    else:
        src = "majsoul"
    room = str(review_res.get("room") or ("天凤" if src == "tenhou" else "雀魂")).strip()
    rank = int(pov_data.get("rank", 1))
    play_sc = int(pov_data.get("overall_play", 0))
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ext = ".mjlog" if is_xml else ".json"
    fname = f"{ts}_{_safe_name(room, 10)}_{rank}位_操作{play_sc}_{short_id}_{uuid.uuid4().hex[:8]}{ext}"
    rel_path = f"majsoul/{fname}"

    # Extract compact per-seat bad_moves summary for instant right-sidebar accordion!
    compact_seats = []
    for s in seats:
        bads_flat = []
        for rd in s.get("rounds") or []:
            for b in rd.get("bad_moves") or []:
                if isinstance(b.get("ev_idx"), int):
                    bads_flat.append({
                        "round_idx": b.get("round_idx", rd.get("idx", 0)),
                        "ev_idx": b["ev_idx"],
                        "actual_idx": b.get("actual_idx"),
                        "label": rd.get("label", ""),
                        "turn": b.get("turn", 0),
                        "actual": b.get("actual_label") or "",
                        "best": b.get("best_label") or "",
                        "q_loss": b.get("q_loss", 0),
                    })
        compact_seats.append({
            "seat": int(s.get("seat", 0)),
            "name": str(s.get("name") or ""),
            "rank": int(s.get("rank", 1)),
            "score": int(s.get("score", 25000)),
            "overall_play": int(s.get("overall_play", 0)),
            "overall_luck": int(s.get("overall_luck", 50)),
            "bad_count": len(bads_flat),
            "bads": bads_flat,
        })

    entry_id = f"ms_{short_id}_{uuid.uuid4().hex[:6]}"
    with _lock:
        entries = _load_index_unlocked()
        old_files = []
        if ms_uuid:
            for old in list(entries):
                if old.get("category") == "majsoul" and old.get("ms_uuid") == ms_uuid:
                    old_files.append(REPLAYS_DIR / old["rel_path"])
                    entry_id = old["id"]
                    entries.remove(old)

        new_file = REPLAYS_DIR / rel_path
        entry = {
            "id": entry_id,
            "category": "majsoul",
            "source": src,
            "ms_uuid": ms_uuid,
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "room": room,
            "pov_seat": pov_seat,
            "pov_name": str(pov_data.get("name") or ""),
            "rank": rank,
            "score": int(pov_data.get("score", 25000)),
            "overall_play": play_sc,
            "bad_count": int(pov_data.get("bad_moves", 0)),
            "seats": compact_seats,
        }
        with new_file.open("xb") as out:
            out.write(raw_bytes)
        entries.insert(0, entry)
        _save_index_unlocked(entries)
        for old_file in old_files:
            if old_file != new_file:
                try:
                    old_file.unlink(missing_ok=True)
                except OSError:
                    pass
    return entry


def save_dojo_snapshot(payload: dict, category: str) -> dict:
    """Save a Dojo puzzle or live-play snapshot JSON into `replays/puzzles/` or `replays/plays/`."""
    _ensure_dirs()
    cat = "puzzle" if category == "puzzle" else "play"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rd_lbl = (payload.get("round") or {}).get("label") or "东1局"
    turn = (payload.get("round") or {}).get("turn") or 0
    entry_id = f"{cat[:2]}_{uuid.uuid4().hex[:10]}"
    if cat == "puzzle":
        stage = payload.get("stage") or "一念之间"
        fname = f"{ts}_{_safe_name(stage, 10)}_{_safe_name(rd_lbl, 8)}_第{turn}巡_{entry_id[-6:]}.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = stage
    else:
        sc = (payload.get("self") or {}).get("score")
        sc_str = f"{sc}点" if sc is not None else ""
        fname = f"{ts}_{_safe_name(rd_lbl, 8)}_第{turn}巡_{_safe_name(sc_str, 10)}_{entry_id[-6:]}.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = sc_str or "实战存档"

    sub_name = "puzzles" if cat == "puzzle" else "plays"
    rel_path = f"{sub_name}/{fname}"

    with _lock:
        entries = _load_index_unlocked()
        with (REPLAYS_DIR / rel_path).open("x", encoding="utf-8") as out:
            json.dump(payload, out, ensure_ascii=False, indent=2)
        entry = {
            "id": entry_id,
            "category": cat,
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "title": title,
            "subtitle": subtitle,
        }
        entries.insert(0, entry)
        _save_index_unlocked(entries)
    return entry


def list_entries(category: str = "all") -> List[dict]:
    """Return all saved replay entries (auto-pruning any deleted files)."""
    with _lock:
        entries = _load_index_unlocked()
        kept = [e for e in entries if (REPLAYS_DIR / e.get("rel_path", "")).is_file()]
        if len(kept) != len(entries):
            _save_index_unlocked(kept)
    if category in ("majsoul", "puzzle", "play"):
        return [e for e in kept if e.get("category") == category]
    return kept


def load_entry_bytes(entry_id: str) -> Tuple[dict, bytes]:
    with _lock:
        entries = _load_index_unlocked()
        meta = next((e for e in entries if e.get("id") == entry_id), None)
        if not meta:
            raise FileNotFoundError("未找到该牌谱记录")
        fpath = REPLAYS_DIR / meta["rel_path"]
        if not fpath.is_file():
            raise FileNotFoundError("本地牌谱文件已被移除")
        return meta, fpath.read_bytes()


def delete_entry(entry_id: str) -> bool:
    with _lock:
        entries = _load_index_unlocked()
        meta = next((e for e in entries if e.get("id") == entry_id), None)
        if not meta:
            return False
        fpath = REPLAYS_DIR / meta["rel_path"]
        if fpath.is_file():
            try:
                fpath.unlink()
            except Exception:
                pass
        entries = [e for e in entries if e.get("id") != entry_id]
        _save_index_unlocked(entries)
    return True
