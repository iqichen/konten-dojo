"""
Unified local replay library manager (`data/replays/{majsoul,puzzles,plays,mistakes}/` + `data/replays/index.json`).

Pure-ASCII directory layout with chronological human-readable filenames and a lightweight
JSON index so the right-sidebar Paipu Library opens in 0ms even with dozens of Majsoul replays.
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import threading
import time
import uuid
from datetime import datetime
from typing import List, Optional, Tuple

from backend import ROOT
from backend.ai.satori_identity import MODEL_TAG


REPLAYS_DIR = ROOT / "data" / "replays"
LEGACY_REPLAYS_DIR = ROOT / "replays"
SUBDIRS = {
    "majsoul": REPLAYS_DIR / "majsoul",
    "puzzle": REPLAYS_DIR / "puzzles",
    "play": REPLAYS_DIR / "plays",
    "mistake_set": REPLAYS_DIR / "mistakes",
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


def _compact_seats(seats: list, model_tag=None) -> List[dict]:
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
                        "actual_id": b.get("actual_id", b.get("action_id")), "best_id": b.get("best_id"),
                        **{k: b[k] for k in ("p_deal_in_now", "conditional_loss", "opponents") if k in b},
                        "actual_idx": b.get("actual_idx"),
                        "label": rd.get("label", ""),
                        "turn": b.get("turn", 0),
                        "actual": b.get("actual_label") or "",
                        "best": b.get("best_label") or "",
                        "q_loss": b.get("q_loss", 0),
                        "relative_pt": b.get("relative_pt"),
                        "model_tag": b.get("model_tag") or rd.get("model_tag") or s.get("model_tag") or model_tag,
                    })
        compact_seats.append({
            "seat": int(s.get("seat", 0)),
            "name": str(s.get("name") or ""),
            "rank": int(s.get("rank", 1)),
            "score": int(s.get("score", 25000)),
            **{key: s.get(key) for key in _DECISION_FIELDS},
            "overall_play": int(s["overall_play"]) if s.get("overall_play") is not None else None,
            "overall_luck": int(s["overall_luck"]) if s.get("overall_luck") is not None else None,
            "luck_version": s.get("luck_version"),
            "overall_luck_tag": s.get("overall_luck_tag"),
            "luck_summary": (s.get("luck_summary") or [])[:1],
            "bad_count": len(bads_flat),
            "bads": bads_flat,
        })
    return compact_seats


def _clean_tag(value):
    return re.sub(r"^[#\s]+", "", value.strip()) if isinstance(value, str) else ""


_MISTAKE_TAG = "错题集"


def _normalize_tags(raw):
    tags = []
    ordinary = 0
    for value in raw if isinstance(raw, list) else ():
        tag = _clean_tag(value)[:5].rstrip()
        # The mistake marker must never displace either user tag.
        if tag and tag not in tags and (tag == _MISTAKE_TAG or ordinary < 2):
            tags.append(tag)
            if tag != _MISTAKE_TAG:
                ordinary += 1
            if len(tags) == 3:
                break
    return tags


def _metadata(entry):
    return dict(starred=entry.get("starred") is True, tags=_normalize_tags(entry.get("tags")))


def manage_tag(old_tag: str, new_tag: Optional[str] = None) -> dict:
    """Rename, merge or remove a tag without touching replay files."""
    old = _clean_tag(old_tag)
    new = (_clean_tag(new_tag)[:5].rstrip() or None) if old else None
    result = {"updated": 0, "old_tag": old, "new_tag": new}
    if not old or old == new:
        return result
    with _lock:
        entries = _load_index_unlocked()
        for entry in entries:
            tags = _normalize_tags(entry.get("tags"))
            if old in tags:
                if old == _MISTAKE_TAG and len(tags) == 3 and new and new not in tags:
                    raise ValueError("已有两个普通标签，请先腾出标签位置再重命名错题集")
                entry["tags"] = _normalize_tags([new if tag == old else tag for tag in tags])
                result["updated"] += 1
        if result["updated"]:
            _save_index_unlocked(entries)
    return result


def update_meta(entry_id, starred=None, tags=None) -> dict | None:
    with _lock:
        entries = _load_index_unlocked()
        entry = next((e for e in entries if e["id"] == entry_id), None)
        if entry is None:
            return None
        return _update_meta_unlocked(entries, entry, starred, tags)


def _update_meta_unlocked(entries, entry, starred, tags):
    if starred is not None:
        entry["starred"] = bool(starred)
    if tags is not None:
        entry["tags"] = _normalize_tags(tags)
    if starred is not None or tags is not None:
        _save_index_unlocked(entries)
    return _visible_entry(entry)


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
    compact_seats = _compact_seats(review_res.get("seats") or [], review_res.get("model_tag"))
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
        previous = {}
        if ms_uuid:
            for old in list(entries):
                if old.get("category") == "majsoul" and old.get("ms_uuid") == ms_uuid:
                    old_files.append(REPLAYS_DIR / old["rel_path"])
                    entry_id = old["id"]
                    previous = old
                    entries.remove(old)

        new_file = REPLAYS_DIR / rel_path
        entry = {
            "id": entry_id,
            "category": "majsoul",
            **_metadata(previous),
            "model_tag": review_res.get("model_tag"),
            "source": src,
            **{k: review_res[k] for k in ("is_hanchan", "wall_provenance") if k in review_res},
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
    seats = _compact_seats(review_res.get("seats") or [], review_res.get("model_tag"))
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
        entry.update(**_metadata(entry), model_tag=MODEL_TAG, overall_play=pov["overall_play"],
                     bad_count=pov["bad_count"], seats=list(saved.values()),
                     **{key: pov[key] for key in _POV_FIELDS})
        _save_index_unlocked(entries)
        return entry


def save_dojo_snapshot(payload: dict, category: str) -> dict:
    """Save a Dojo puzzle or live-play snapshot JSON into `data/replays/puzzles/` or `data/replays/plays/`."""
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

    return _save_snapshot(payload, cat, entry_id, fname, title, subtitle)


def _save_snapshot(payload, cat, entry_id, fname, title, subtitle, **metadata):
    rel_path = f"{SUBDIRS[cat].name}/{fname}"

    raw = json.dumps(payload, ensure_ascii=False, indent=None if cat == "mistake_set" else 2)
    with _lock:
        entries = _load_index_unlocked()
        with (REPLAYS_DIR / rel_path).open("x", encoding="utf-8") as out:
            out.write(raw)
        entry = {
            "id": entry_id,
            "category": cat,
            "starred": False,
            "tags": [],
            "model_tag": payload.get("model_tag") or payload.get("model"),
            "filename": fname,
            "rel_path": rel_path,
            "created_at": int(time.time()),
            "time_str": datetime.now().strftime("%m-%d %H:%M"),
            "title": title,
            "subtitle": subtitle,
            **metadata,
        }
        entries.insert(0, entry)
        _save_index_unlocked(entries)
    return entry


def mistake_job(payload):
    """Validate both imported and local archives before registering a fresh job."""
    if (not isinstance(payload, dict) or payload.get("kind") != "mistake_set"
            or payload.get("model_tag") != MODEL_TAG):
        raise ValueError("错题集格式或模型版本不匹配")
    rounds, items = payload.get("rounds"), payload.get("items")
    seat = payload.get("pov_seat")
    if (type(seat) is not int or not 0 <= seat < 4
            or not isinstance(rounds, list) or not rounds or not isinstance(items, list) or not items
            or not isinstance(payload.get("is_hanchan"), bool)
            or payload.get("wall_mode") not in ("original", "random")
            or not all(isinstance(payload.get(k), str) for k in ("source", "room", "player_name", "wall_provenance"))):
        raise ValueError("错题集缺少有效的牌局或视角")
    by_id = {}
    for i, rd in enumerate(rounds):
        if (not isinstance(rd, dict) or not isinstance(rd.get("events"), list)
                or not all(isinstance(e, dict) and isinstance(e.get("type"), str) for e in rd["events"])
                or type(rd.get("idx", i)) is not int):
            raise ValueError("错题集牌局事件无效")
        by_id.setdefault(rd.get("idx", i), rd)
    for item in items:
        if not isinstance(item, dict) or any(type(item.get(k)) is not int for k in ("round_idx", "ev_idx")):
            raise ValueError("错题集题目位置无效")
        idx = item["round_idx"]
        rd = by_id.get(idx) or (rounds[idx] if 0 <= idx < len(rounds) else None)
        if (not rd or not 1 <= item["ev_idx"] <= len(rd["events"])
                or rd["events"][0]["type"] != "start_kyoku"):
            raise ValueError("错题集题目位置超出牌局范围")
    game = {key: payload[key] for key in ("rounds", "source", "room", "wall_provenance", "is_hanchan")}
    return dict(mode="mistakes", game=game, items=items, pov_seat=seat, room=payload["room"],
                review_seats=review_seats(payload),
                wall_mode=payload["wall_mode"], player_name=payload["player_name"])


_LEDGER_FIELDS = ("rank", "score", "overall_play", *_POV_FIELDS)


def review_seats(review):
    """Retain four-seat metrics without caching the full AI review or its bad moves."""
    fields = ("seat", "name", "luck_summary", *_LEDGER_FIELDS)
    seats = review.get("seats") or []
    if not isinstance(seats, list):
        raise ValueError("无效的四家评分")
    return [{k: s.get(k) for k in fields} for s in seats
            if isinstance(s, dict) and type(s.get("seat")) is int and 0 <= s["seat"] < 4]


def _archive_for_job(entries, job):
    game = job["game"]
    entry_id = job.get("archived_id") or game.get("archived_id")
    uid = job.get("ms_uuid") or game.get("ms_uuid")
    if not entry_id and not uid:
        return None
    for entry in entries:
        if entry.get("category") != "majsoul" or entry.get("model_tag") != MODEL_TAG:
            continue
        if entry_id and entry["id"] != entry_id:
            continue
        if uid and entry.get("ms_uuid") != uid:
            continue
        if (REPLAYS_DIR / entry["rel_path"]).is_file():
            return entry
    return None


def _positions(moves):
    if not moves or not all(isinstance(m, dict) and type(m.get("round_idx")) is int
                            and type(m.get("ev_idx")) is int for m in moves):
        return None
    keys = {(m["round_idx"], m["ev_idx"]) for m in moves}
    return keys if len(keys) == len(moves) else None


def mark_complete_mistake_set(job):
    """Compare and mark under one lock so a concurrent re-review cannot change the target."""
    with _lock:
        entries = _load_index_unlocked()
        entry = _archive_for_job(entries, job)
        if not entry:
            return None
        seat = next((s for s in entry.get("seats") or [] if s["seat"] == job["pov_seat"]), None)
        positions = _positions(job["items"])
        if not seat or not positions or positions != _positions(seat.get("bads")):
            return None
        tags = [*_metadata(entry)["tags"], _MISTAKE_TAG]
        return _update_meta_unlocked(entries, entry, starred=True, tags=tags)


def _job_seats(job):
    game = job["game"]
    seats = job.get("review_seats") or game.get("review_seats")
    if seats:
        return seats
    if any(job.get(k) or game.get(k) for k in ("archived_id", "ms_uuid")):
        with _lock:
            match = _archive_for_job(_load_index_unlocked(), job)
        if match:
            return review_seats(match)
    return review_seats(game)


def _mistake_ledger(payload, job):
    game = job["game"]
    pov = payload["pov_seat"]
    players = game.get("players") or []
    scores = game.get("final_scores") or []
    ranks = {}
    if len(scores) == 4 and all(type(n) is int for n in scores):
        order = sorted(range(4), key=lambda i: (-scores[i], i))
        ranks = {seat: pos for pos, seat in enumerate(order, 1)}
    reviewed = {s["seat"]: s for s in _job_seats(job)}
    seats = []
    for i in range(4):
        row = reviewed.get(i, {})
        name = row.get("name") or (players[i] if i < len(players) else "")
        bads = payload["items"] if i == pov else []
        seat = {k: row.get(k) for k in _LEDGER_FIELDS}
        if seat["score"] is None and i < len(scores):
            seat["score"] = scores[i]
        if seat["rank"] is None:
            seat["rank"] = ranks.get(i)
        seats.append(dict(seat, seat=i, name=str(name or (payload["player_name"] if i == pov else "")),
                          luck_summary=row.get("luck_summary") or [], bads=bads, bad_count=len(bads)))
    own = seats[pov]
    return {**{k: own[k] for k in _LEDGER_FIELDS}, "seats": seats, "pov_name": own["name"],
            "bad_count": len(payload["items"]), "mistake_count": len(payload["items"])}


def save_mistake_set(payload, *, job=None):
    restored = mistake_job(payload)
    ledger = _mistake_ledger(payload, job or restored)
    payload = dict(payload, **ledger)
    source, room = payload["source"], payload["room"]
    name = {"tenhou": "天凤", "dojo": "全局"}.get(source, "雀魂")
    title = f"{room} · 错题集" if room else f"{name}错题集"
    count = ledger["mistake_count"]
    entry_id = f"ms_{uuid.uuid4().hex[:12]}"
    return _save_snapshot(payload, "mistake_set", entry_id, f"{entry_id}.json", title, f"{count}道错题",
                          source=source, room=room, pov_seat=payload["pov_seat"],
                          is_hanchan=payload["is_hanchan"], **ledger)


def _visible_entry(entry: dict) -> dict:
    """Older summaries can include scores in filenames as well as in seat data."""
    entry = dict(entry, **_metadata(entry))
    if entry.get("model_tag") == MODEL_TAG:
        if entry.get("category") == "majsoul":
            pov = next((s for s in entry.get("seats") or [] if s["seat"] == entry.get("pov_seat")), {})
            entry.setdefault("match_rate", None)
            for key in ("overall_luck", "overall_luck_tag"):
                if entry.get(key) is None:
                    entry[key] = pov.get(key)
        return entry
    fields = ("id", "starred", "tags", "ms_uuid", "category", "source", "created_at", "time_str", "title",
              "room", "pov_seat", "pov_name", "rank", "score")
    return dict({key: entry[key] for key in fields if key in entry},
                model_tag=entry.get("model_tag"), read_only=True)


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


def load_entry_payload(entry_id):
    meta, raw = load_entry_bytes(entry_id)
    payload = (dict(format="tenhou-xml", content_b64=base64.b64encode(raw).decode("ascii"))
               if raw.lstrip().startswith(b"<") else json.loads(raw))
    if meta.get("model_tag") != MODEL_TAG:
        meta = dict(meta, read_only=True)
    return meta, payload


def export_bundle(entry_ids=None):
    ids = [e["id"] for e in list_entries()] if entry_ids is None else entry_ids
    entries = []
    for entry_id in ids:
        meta, payload = load_entry_payload(entry_id)
        item = {k: meta[k] for k in ("category", "source", "pov_seat") if k in meta}
        entries.append(dict(item, payload=payload, **_metadata(meta)))
    return dict(format="konten-dojo-paipu-bundle", version=1, entries=entries)


def import_entry(item, review_and_archive=None):
    """Inject the normal review pipeline for games. Snapshots need no model."""
    category, payload = item["category"], item["payload"]
    if category == "majsoul":
        raw = (base64.b64decode(payload["content_b64"], validate=True)
               if payload.get("format") == "tenhou-xml"
               else json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        if review_and_archive is None:
            raise ValueError("完整牌谱需要复盘回调")
        _, entry = review_and_archive(raw, source=item.get("source") or "majsoul",
                                      pov_override=item.get("pov_seat"))
        if entry is None:
            raise ValueError("牌谱归档失败")
    elif category == "mistake_set":
        entry = save_mistake_set(payload)
    elif category in ("play", "puzzle"):
        entry = save_dojo_snapshot(payload, category)
    else:
        raise ValueError("无效的牌谱分类")
    starred, tags = item.get("starred"), item.get("tags")
    if starred is not None or tags is not None:
        entry = update_meta(entry["id"], starred, tags)
        if entry is None:
            raise ValueError("牌谱元数据更新失败")
    return entry


def import_bundle(bundle, review_and_archive=None):
    # The index prepends each entry. Restore oldest first and return the original order.
    saved = [import_entry(item, review_and_archive) for item in reversed(bundle["entries"])]
    saved.reverse()
    return saved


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
