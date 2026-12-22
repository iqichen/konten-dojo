"""
Unified local replay library manager (`data/replays/{majsoul,puzzles,plays}/` + `data/replays/index.json`).

Pure-ASCII directory layout with chronological human-readable filenames and a lightweight
JSON index so the right-sidebar Paipu Library opens in 0ms even with dozens of Majsoul replays.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from typing import List, Tuple

from backend import ROOT
from backend.ai.satori_identity import MODEL_TAG


REPLAYS_DIR = ROOT / "data" / "replays"
LEGACY_REPLAYS_DIR = ROOT / "replays"
SUBDIRS = {
    "majsoul": REPLAYS_DIR / "majsoul",
    "puzzle": REPLAYS_DIR / "puzzles",
    "play": REPLAYS_DIR / "plays",
}
INDEX_PATH = REPLAYS_DIR / "index.json"

_lock = threading.Lock()
_legacy_migrated = False


def _migrate_legacy_replays_unlocked():
    """One-time lossless merge from pre-v4.1 `replays/` into `data/replays/`."""
    global _legacy_migrated
    if _legacy_migrated:
        return
    _legacy_migrated = True
    if not LEGACY_REPLAYS_DIR.is_dir():
        return
    try:
        copied = 0
        for sub in ("majsoul", "puzzles", "plays"):
            src_dir = LEGACY_REPLAYS_DIR / sub
            if not src_dir.is_dir():
                continue
            dst_dir = REPLAYS_DIR / sub
            dst_dir.mkdir(parents=True, exist_ok=True)
            for item in src_dir.iterdir():
                if not item.is_file():
                    continue
                target = dst_dir / item.name
                if not target.exists():
                    shutil.copy2(item, target)
                    copied += 1

        legacy_idx = LEGACY_REPLAYS_DIR / "index.json"
        if legacy_idx.is_file():
            legacy_entries = json.loads(legacy_idx.read_text(encoding="utf-8"))
            if isinstance(legacy_entries, list):
                cur_entries = []
                if INDEX_PATH.is_file():
                    raw_cur = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
                    if isinstance(raw_cur, list):
                        cur_entries = raw_cur
                seen_ids = {e.get("id") for e in cur_entries if isinstance(e, dict) and e.get("id")}
                seen_paths = {e.get("rel_path") for e in cur_entries if isinstance(e, dict) and e.get("rel_path")}
                added = []
                for e in legacy_entries:
                    if not isinstance(e, dict):
                        continue
                    rel = e.get("rel_path")
                    if not rel or not (REPLAYS_DIR / rel).is_file():
                        continue
                    if e.get("id") in seen_ids or rel in seen_paths:
                        continue
                    added.append(e)
                    if e.get("id"):
                        seen_ids.add(e["id"])
                    seen_paths.add(rel)
                if added:
                    merged = cur_entries + added
                    tmp = INDEX_PATH.with_suffix(".tmp")
                    tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
                    os.replace(tmp, INDEX_PATH)
                    print(f"[牌谱] 已自动迁移旧版牌谱 {len(added)} 条至 data/replays/", flush=True)
        elif copied:
            print(f"[牌谱] 已自动迁移旧版牌谱文件 {copied} 个至 data/replays/", flush=True)
    except Exception as exc:
        print(f"[牌谱] 自动迁移旧版 replays/ 目录时跳过：{exc}", flush=True)


def _ensure_dirs():
    REPLAYS_DIR.mkdir(parents=True, exist_ok=True)
    for d in SUBDIRS.values():
        d.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_replays_unlocked()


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


_DECISION_FIELDS = ("match_rate", "decisions", "best_count", "wins", "deal_ins")
_POV_FIELDS = (*_DECISION_FIELDS, "overall_luck", "overall_luck_tag")


def _compact_seats(seats: list) -> List[dict]:
    """Use the same per-seat summaries for a first review and a later re-score."""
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
            **{key: s.get(key) for key in _DECISION_FIELDS},
            "overall_play": int(s.get("overall_play", 0)),
            "overall_luck": int(s["overall_luck"]) if s.get("overall_luck") is not None else None,
            "luck_version": s.get("luck_version"),
            "overall_luck_tag": s.get("overall_luck_tag"),
            "luck_summary": (s.get("luck_summary") or [])[:1],
            "bad_count": len(bads_flat),
            "bads": bads_flat,
        })
    return compact_seats


def archive_majsoul(raw_bytes: bytes, review_res: dict, source_uuid: str = "", source: str = "majsoul") -> dict:
    """Auto-archive a reviewed Majsoul or Tenhou replay into `data/replays/majsoul/` (deduplicated by uuid)."""
    _ensure_dirs()
    is_xml = raw_bytes.lstrip()[:1] == b"<"
    try:
        parsed = {} if is_xml else json.loads(raw_bytes.decode("utf-8"))
    except Exception:
        parsed = {}
    ms_uuid = str(source_uuid or parsed.get("uuid") or "").strip()
    short_id = _safe_name(ms_uuid.split("-")[-1] if ms_uuid else uuid.uuid4().hex[:6], 8)

    pov_seat = int(review_res.get("pov_seat", 0))
    compact_seats = _compact_seats(review_res.get("seats") or [])
    pov_data = next((s for s in compact_seats if s["seat"] == pov_seat), None)
    if pov_data is None:
        raise ValueError("评分缺少本家座位")

    if source == "dojo":
        src = "dojo"
    elif source == "tenhou" or is_xml or str(review_res.get("room") or "").startswith("天凤"):
        src = "tenhou"
    else:
        src = "majsoul"
    room = str(review_res.get("room") or ("天凤" if src == "tenhou" else "雀魂")).strip()
    rank = pov_data["rank"]
    play_sc = pov_data["overall_play"]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ext = ".mjlog" if is_xml else ".json"
    fname = f"{ts}_{_safe_name(room, 10)}_{rank}位_{short_id}_{uuid.uuid4().hex[:8]}{ext}"
    rel_path = f"majsoul/{fname}"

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
            "model_tag": review_res.get("model_tag"),
            "source": src,
            "ms_uuid": ms_uuid,
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "room": room,
            "pov_seat": pov_seat,
            "pov_name": pov_data["name"],
            "rank": rank,
            "score": pov_data["score"],
            "overall_play": play_sc,
            **{key: pov_data[key] for key in _POV_FIELDS},
            "bad_count": pov_data["bad_count"],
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


def refresh_review(entry_id: str, raw_bytes: bytes, review_res: dict) -> dict:
    """Replace only the saved assessment, preserving the original POV and replay."""
    if review_res.get("model_tag") != MODEL_TAG:
        raise ValueError("重评结果与当前模型不符")
    seats = _compact_seats(review_res.get("seats") or [])
    updated = {s["seat"]: s for s in seats}
    if len(seats) != len(updated) or set(updated) != set(range(4)):
        raise ValueError("重评结果必须包含四个不同座位")
    with _lock:
        entries = _load_index_unlocked()
        entry = next((e for e in entries if e.get("id") == entry_id), None)
        if entry is None:
            raise FileNotFoundError("未找到该牌谱记录")
        if entry.get("category") != "majsoul":
            raise ValueError("仅支持完整牌谱重评")
        # Inference runs outside this lock. A new import can retain the ID
        # while replacing the original bytes or changing the selected POV.
        if (REPLAYS_DIR / entry["rel_path"]).read_bytes() != raw_bytes:
            raise ValueError("牌谱已变更，请重新复盘")
        pov = updated.get(int(entry.get("pov_seat", 0)))
        if pov is None:
            raise ValueError("存档座位无效")
        saved = {int(s["seat"]): s for s in entry.get("seats") or []}
        if saved.keys() - updated.keys():
            raise ValueError("存档含无效座位")
        for i, seat in updated.items():
            prior = saved.setdefault(i, seat)
            for key in (*_POV_FIELDS, "overall_play", "luck_version", "luck_summary", "bad_count", "bads"):
                prior[key] = seat[key]
        entry.update(model_tag=MODEL_TAG, overall_play=pov["overall_play"],
                     bad_count=pov["bad_count"], seats=list(saved.values()),
                     **{key: pov[key] for key in _POV_FIELDS})
        _save_index_unlocked(entries)
        return entry


def save_dojo_snapshot(payload: dict, category: str) -> dict:
    """Save a Dojo puzzle or live-play snapshot JSON into `data/replays/puzzles/` or `data/replays/plays/`."""
    _ensure_dirs()
    cat = "puzzle" if category == "puzzle" else "play"
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rd_lbl = (payload.get("round") or {}).get("label") or "东1局"
    turn = (payload.get("round") or {}).get("turn") or 0
    entry_id = f"{cat[:2]}_{uuid.uuid4().hex[:10]}"
    if cat == "puzzle":
        stage = payload.get("stage") or "何切"
        fname = f"{ts}_{_safe_name(stage, 10)}_{_safe_name(rd_lbl, 8)}_第{turn}巡_{entry_id[-6:]}.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = stage
    else:
        sc = (payload.get("self") or {}).get("score")
        sc_str = f"{sc}点" if sc is not None else ""
        fname = f"{ts}_{_safe_name(rd_lbl, 8)}_第{turn}巡_{_safe_name(sc_str, 10)}_{entry_id[-6:]}.json"
        title = f"{rd_lbl} · 第{turn}巡"
        subtitle = sc_str or "全局存档"

    sub_name = "puzzles" if cat == "puzzle" else "plays"
    rel_path = f"{sub_name}/{fname}"

    with _lock:
        entries = _load_index_unlocked()
        with (REPLAYS_DIR / rel_path).open("x", encoding="utf-8") as out:
            json.dump(payload, out, ensure_ascii=False, indent=2)
        entry = {
            "id": entry_id,
            "category": cat,
            "model_tag": payload.get("model"),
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


def _visible_entry(entry: dict) -> dict:
    """Older summaries can include scores in filenames as well as in seat data."""
    if entry.get("model_tag") == MODEL_TAG:
        if entry.get("category") == "majsoul":
            entry = dict(entry)
            pov = next((s for s in entry.get("seats") or [] if s["seat"] == entry.get("pov_seat")), {})
            entry.setdefault("match_rate", None)
            for key in ("overall_luck", "overall_luck_tag"):
                if entry.get(key) is None:
                    entry[key] = pov.get(key)
        return entry
    fields = ("id", "category", "source", "created_at", "time_str", "title",
              "room", "pov_seat", "pov_name", "rank", "score")
    return {key: entry[key] for key in fields if key in entry}


def list_entries(category: str = "all") -> List[dict]:
    """Return all saved replay entries (auto-pruning any deleted files)."""
    with _lock:
        entries = _load_index_unlocked()
        kept = [e for e in entries if (REPLAYS_DIR / e.get("rel_path", "")).is_file()]
        if len(kept) != len(entries):
            _save_index_unlocked(kept)
    if category in SUBDIRS:
        kept = [e for e in kept if e.get("category") == category]
    return [_visible_entry(e) for e in kept]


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
