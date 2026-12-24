import base64
from contextlib import asynccontextmanager
from collections import OrderedDict
from functools import wraps
import gzip
import json
import os
import re
import threading
import urllib.parse
import urllib.request
import uuid
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from auto_update import check_remote_version, read_update_status
from backend import APP_VERSION, ROOT
from backend.engine.session import GameSession, InvalidGameAction
from backend.teaching.discard_explanation import explain_discard
from backend.teaching.live_calls import call_feedback, puzzle_call_options
from backend.ai.satori_identity import MODEL_DISPLAY_NAME, MODEL_TAG
from backend.ai.satori_engine import DIFFICULTY_PRESETS, SatoriModel
from backend.replay.majsoul_bridge import build_majsoul_replay_spec
from backend.replay import paipu_store
from backend.puzzle.puzzle_gen import PuzzleSuperseded, get_puzzle_bank, pause_prefetch
from backend.replay.review_paipu import evaluate_all_seats, load_paipu_bytes
from backend.api.schemas import (
    NewGameReq,
    ActionReq, SessionRevision, UndoReq,
    DiffReq,
    PuzzleReq,
    ExplainDiffReq,
    ExplainCallReq,
    PublicRolloutReq,
    ImportGameReq,
    ReviewPaipuReq,
    MajsoulImportJobReq,
    MajsoulLoadTurnReq,
    SavePaipuReq,
    PaipuMetaReq,
    PaipuTagManageRequest,
    OpenSavedMajsoulReq,
    ImportPaipuUrlReq,
    JobReq,
)


STATIC_DIR = ROOT / "frontend"


def _normalize_diffs(diffs: List[str]) -> List[str]:
    return [d if d in DIFFICULTY_PRESETS else "saint" for d in (list(diffs) + ["saint", "saint", "saint"])[:3]]


def _warmup_puzzles():
    try:
        get_puzzle_bank().warmup()
    except Exception as exc:
        print(f"[Satori] 首题预热失败 {exc}", flush=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("DOJO_SKIP_WARMUP") != "1":
        threading.Thread(target=_warmup_puzzles, name="puzzle-warmup", daemon=True).start()
    yield


app = FastAPI(lifespan=lifespan, version=APP_VERSION, title="魂天道场 · 本地日麻训练台")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.exception_handler(InvalidGameAction)
async def _invalid_game_action(request: Request, exc: InvalidGameAction):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.middleware("http")
async def _response_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    if request.headers.get("access-control-request-private-network"):
        response.headers["Access-Control-Allow-Private-Network"] = "true"
    p = request.url.path
    if p == "/" or p.startswith("/static/js/") or p.startswith("/static/css/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

_session: Optional[GameSession] = None
_session_lock = threading.RLock()


def get_session() -> GameSession:
    global _session
    with _session_lock:
        if _session is None:
            _session = GameSession("4p-red-half", ["saint", "saint", "saint"])
        return _session


_import_lock = threading.Lock()
_paipu_cache: "OrderedDict[str, dict]" = OrderedDict()
_import_jobs: "OrderedDict[str, dict]" = OrderedDict()


def _cache_paipu_game(game: dict) -> str:
    pid = uuid.uuid4().hex[:12]
    with _import_lock:
        _paipu_cache[pid] = game
        while len(_paipu_cache) > 20:
            _paipu_cache.popitem(last=False)
    return pid


def _get_cached_paipu(paipu_id: Optional[str], content_b64: Optional[str]) -> dict:
    with _import_lock:
        if paipu_id and paipu_id in _paipu_cache:
            _paipu_cache.move_to_end(paipu_id)
            return _paipu_cache[paipu_id]
    if content_b64:
        raw_bytes = base64.b64decode(content_b64)
        return load_paipu_bytes(raw_bytes)
    raise HTTPException(status_code=404, detail="牌谱缓存已过期，请在雀魂页面重新点开该牌谱后再导入")


@app.get("/")
def index():
    with open(os.path.join(STATIC_DIR, "index.html"), "r", encoding="utf-8") as f:
        html = f.read()
    html = re.sub(r"\?v=[^\"']+", f"?v={APP_VERSION}", html)
    html = re.sub(
        r'(<span id="brandVer"[^>]*>)v[^<]+(</span>)',
        rf"\g<1>v{APP_VERSION}\g<2>",
        html,
        count=1,
    )
    return HTMLResponse(content=html, headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return FileResponse(os.path.join(STATIC_DIR, "tiles", "Chun.svg"), media_type="image/svg+xml")


@app.get("/konten-dojo.user.js")
def userscript_file():
    script_path = os.path.join(ROOT, "integrations", "konten-dojo.user.js")
    if not os.path.isfile(script_path):
        raise HTTPException(status_code=404, detail="未找到油猴脚本文件")
    return FileResponse(
        script_path,
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


def _stale(req, sess):
    return req is not None and (
        (req.session_id is not None and req.session_id != sess._match_uid)
        or (req.rev is not None and req.rev != sess._state_version)
    )


def _update_session(req, update):
    with _session_lock:
        sess = get_session()
        if _stale(req, sess):
            return dict(sess.get_ui_state(), stale=True)
        return update(sess)


def _replace_session(sess, state, req=None):
    global _session
    with _session_lock:
        if _session is not None and _stale(req, _session):
            sess.close()
            return dict(_session.get_ui_state(), stale=True)
        if _session is not None and _session is not sess:
            _session.close()
        _session = sess
        return state


def _resume(sess, steps):
    try:
        return sess.replay_from_steps(steps)
    except BaseException:
        sess.close()
        raise


def _foreground(handler):
    @wraps(handler)
    def run(*args, **kwargs):
        with pause_prefetch():
            return handler(*args, **kwargs)
    return run


@app.get("/api/state")
def api_state():
    with _session_lock:
        return get_session().get_ui_state()


@app.post("/api/new_game")
def api_new_game(req: NewGameReq):
    sess = GameSession(req.game_mode, req.difficulties, req.auto_riichi_tsumogiri)
    return _replace_session(sess, sess.get_ui_state())


@app.post("/api/action")
@_foreground
def api_action(req: ActionReq):
    return _update_session(req, lambda s: s.apply_human_action(req.action_idx, req.action_id))


@app.post("/api/undo")
@_foreground
def api_undo(req: Optional[UndoReq] = None):
    return _update_session(req, lambda s: s.undo_last_human_action(
        target_step=req.target_step if req else None))


@app.post("/api/step_bot")
@_foreground
def api_step_bot(req: Optional[SessionRevision] = None):
    return _update_session(req, lambda s: s.step_one_bot())


@app.post("/api/next_round")
@_foreground
def api_next_round(req: Optional[SessionRevision] = None):
    return _update_session(req, lambda s: s.continue_next_round())


@app.post("/api/set_difficulty")
@_foreground
def api_set_difficulty(req: DiffReq):
    return _update_session(req, lambda s: s.set_difficulties(req.difficulties))


def _userscript_version() -> Optional[str]:
    script_path = os.path.join(ROOT, "integrations", "konten-dojo.user.js")
    try:
        with open(script_path, "r", encoding="utf-8") as fh:
            for _ in range(25):
                line = fh.readline()
                if not line:
                    break
                if line.startswith("// @version"):
                    parts = line.split()
                    if len(parts) >= 3:
                        return parts[2].strip()
    except OSError:
        pass
    return None


@app.get("/api/health")
def api_health():
    return {
        "version": APP_VERSION,
        "model_tag": MODEL_TAG,
        "userscript_version": _userscript_version(),
        "model_display_name": MODEL_DISPLAY_NAME,
        "update_status": read_update_status(),
    }


@app.post("/api/check_update")
def api_check_update():
    status = check_remote_version()
    return {"ok": status["state"] in {"up_to_date", "update_available"}, **status}


@app.post("/api/puzzle_public_rollout")
@_foreground
def api_public_rollout(req: PublicRolloutReq):
    try:
        bank = get_puzzle_bank()
        inputs = (get_session().live_public_inputs(req.puzzle_id, req.n, req.other_idx, req.other_id)
                  if req.puzzle_id.startswith("live:") else bank.public_inputs(req.puzzle_id))
        return bank.start_analysis(*inputs, req.n, req.other_idx, other_id=req.other_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/puzzle/prefetch")
def api_puzzle_prefetch(enabled: bool, client_id: Optional[str] = None,
                        stage: Optional[str] = None, num_choices: Optional[int] = None,
                        level: Optional[str] = None, first_only: bool = False):
    try:
        bank = get_puzzle_bank()
        if enabled and first_only:
            bank.request_first(stage, num_choices, level)
        else:
            bank.set_prefetch(enabled, client_id, stage=stage, num_choices=num_choices, level=level)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/puzzle")
def api_puzzle(req: PuzzleReq):
    try:
        return get_puzzle_bank().get_puzzle(req.stage, req.num_choices, req.level)
    except PuzzleSuperseded as exc:
        raise HTTPException(status_code=499, detail=str(exc)) from None


@app.post("/api/puzzle_explain_diff")
@_foreground
def api_puzzle_explain_diff(req: ExplainDiffReq):
    try:
        evidence = req.evidence
        if (req.model_tag not in (None, MODEL_TAG) or not evidence or len(evidence) != 2
                or not all(o.get("radar_v") == 3 and o.get("action_id") is not None
                           and o.get("pai", tile) == tile for o, tile in
                           zip(evidence, (req.ai_pai, req.user_pai)))):
            evidence = None
        result = explain_discard(req.board, req.ai_pai, req.user_pai, evidence=evidence,
                                 ai_reach=req.ai_reach, user_reach=req.user_reach, draws=req.draws)
        return dict(result, model_tag=MODEL_TAG if evidence else None)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail=f"无效牌面或切牌：{exc}") from exc


@app.post("/api/puzzle_explain_call")
@_foreground
def api_puzzle_explain_call(req: ExplainCallReq):
    try:
        first, other = puzzle_call_options(req.first, req.other,
                                           req.evidence if req.model_tag in (None, MODEL_TAG) else None)
        selection = req.selection
        if req.picked_action_id is not None:
            matches = [key for key, row in (("first", first), ("other", other))
                       if row.get("action_id") == req.picked_action_id]
            matched = matches[0] if matches else "outside"
            if len(matches) > 1 or (selection and selection != matched):
                raise ValueError("鸣牌选择不匹配")
            selection = matched
        pick = {"first": first, "other": other, "outside": None}[selection or "first"]
        result = call_feedback(req.board, first, other, pick)
        if not result:
            return {"call": None}
        topic, lead, follow, diagram = result
        return {"call": {"topic": topic, "tip": {"lead": lead, "follow": follow}, "diagram": diagram}}
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=400, detail="无效的鸣牌局面") from exc


@app.get("/api/puzzle_analysis/{job_id}")
def api_puzzle_analysis(job_id: str):
    return get_puzzle_bank().get_analysis(job_id)


@app.post("/api/puzzle_cancel_analysis")
def api_puzzle_cancel_analysis(req: JobReq):
    return get_puzzle_bank().cancel_analysis(req.job_id)


@app.post("/api/import_game")
@_foreground
def api_import_game(req: ImportGameReq):
    sess = GameSession(
        req.game_mode,
        _normalize_diffs(req.difficulties),
        req.auto_riichi_tsumogiri,
        seed=req.seed,
        human_seat=req.pov_seat,
        init_state=req.init_state, defer_sync=True,
    )
    state = _resume(sess, req.steps)
    return _replace_session(sess, state, req)


@app.post("/api/import_as_puzzle")
@_foreground
def api_import_as_puzzle(req: ImportGameReq):
    try:
        return get_puzzle_bank().build_puzzle_from_replay(
            seed=req.seed,
            game_mode=req.game_mode,
            pov_seat=req.pov_seat,
            steps=req.steps,
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.max_choices,
            init_state=req.init_state,
            must_include_idx=req.actual_idx,
            must_include_id=req.actual_id,
            must_include_label=req.actual_label,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _review_and_archive_paipu(
    raw_bytes: bytes,
    *,
    source_uuid: str = "",
    source: str = "majsoul",
    pov_override: Optional[int] = None,
) -> tuple[dict, Optional[dict]]:
    """Unified review + cache + archive pipeline shared by Tampermonkey upload and URL import."""
    game = load_paipu_bytes(raw_bytes)
    if pov_override is not None:
        game["pov_seat"] = int(pov_override) % 4
    with get_puzzle_bank().pause_background():
        res = evaluate_all_seats(game, model=SatoriModel.get())
    if pov_override is not None:
        res["pov_seat"] = int(pov_override) % 4
    entry = None
    try:
        entry = paipu_store.archive_majsoul(raw_bytes, res, source_uuid=source_uuid,
                                           source=game.get("source", source))
        if not entry or not entry.get("id"):
            raise ValueError("缺少归档编号")
        res.update(archived_id=entry["id"], archive_ok=True, archive_error=None)
    except Exception as arch_exc:
        entry = None
        res.update(archived_id=None, archive_ok=False, archive_error=str(arch_exc) or "归档失败")
        print(f"[牌谱归档] 自动归档跳过: {arch_exc}", flush=True)
    # Keep the reviewed seats available even if archiving failed or the file is deleted.
    game["review_seats"] = paipu_store.review_seats(entry or res)
    if entry:
        game["archived_id"] = entry["id"]
        game["ms_uuid"] = entry.get("ms_uuid")
    res["paipu_id"] = _cache_paipu_game(game)
    return res, entry


@app.post("/api/review_all_seats")
def api_review_all_seats(req: ReviewPaipuReq):
    try:
        raw_bytes = base64.b64decode(req.content_b64)
        res, _ = _review_and_archive_paipu(raw_bytes, source="majsoul")
        us_ver = _userscript_version()
        if isinstance(res, dict) and us_ver:
            res = dict(res, userscript_version=us_ver)
        return res
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/review_current_play")
def api_review_current_play(req: Optional[SessionRevision] = None):
    sess = get_session()
    with sess.lock:
        if _stale(req, sess):
            raise HTTPException(status_code=409, detail="对局已更新，请同步牌面")
        if not sess.env.done():
            raise HTTPException(status_code=400, detail="当前对局尚未终局")
        if sess._full_review_cache is not None:
            return sess._full_review_cache
        version = sess._state_version
        payload = sess._export_full_game_mjai_unlocked()
        match_uid, human_seat = sess._match_uid, sess.human_seat
    try:
        if not payload.get("rounds"):
            raise ValueError("对局记录为空")
        raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        res, _ = _review_and_archive_paipu(
            raw_bytes,
            source_uuid=match_uid,
            source="dojo",
            pov_override=human_seat,
        )
        with _session_lock:
            if _session is sess:
                with sess.lock:
                    if sess._state_version == version and res["archive_ok"]:
                        sess._full_review_cache = res
        return res
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"终局四家复盘失败：{exc}")


@app.get("/api/paipu/list")
def api_paipu_list(category: str = "all"):
    return {"entries": paipu_store.list_entries(category)}


@app.post("/api/paipu/save")
def api_paipu_save(req: SavePaipuReq):
    try:
        entry = paipu_store.import_entry(vars(req), _review_and_archive_paipu)
        return {"ok": True, "entry": entry, "archived_id": entry["id"], "archive_ok": True, "archive_error": None}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/paipu/file/{entry_id}")
def api_paipu_file(entry_id: str):
    try:
        meta, payload = paipu_store.load_entry_payload(entry_id)
        return {"meta": meta, "payload": payload}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/paipu/tags/manage")
def api_paipu_manage_tag(req: PaipuTagManageRequest):
    try:
        return paipu_store.manage_tag(req.old_tag, req.new_tag)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/paipu/{entry_id}/meta")
def api_paipu_meta(entry_id: str, req: PaipuMetaReq):
    entry = paipu_store.update_meta(entry_id, req.starred, req.tags)
    if entry is None:
        raise HTTPException(status_code=404, detail="未找到该牌谱记录")
    return {"ok": True, "entry": entry}


@app.delete("/api/paipu/{entry_id}")
def api_paipu_delete(entry_id: str):
    ok = paipu_store.delete_entry(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail="未找到该牌谱记录")
    return {"ok": True}


@app.post("/api/paipu/import_url")
def api_paipu_import_url(req: ImportPaipuUrlReq):
    raw_url = (req.url or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="请粘贴天凤或雀魂牌谱链接")

    # Extract Tenhou log ID & optional tw=seat from URL or raw log ID
    log_id = None
    tw_seat: Optional[int] = None
    if "tenhou.net" in raw_url.lower():
        parsed = urllib.parse.urlparse(raw_url if "://" in raw_url else "https://" + raw_url)
        qs = urllib.parse.parse_qs(parsed.query)
        if "log" in qs and qs["log"]:
            log_id = qs["log"][0].strip()
        if "tw" in qs and qs["tw"]:
            try:
                tw_seat = int(qs["tw"][0]) % 4
            except ValueError:
                tw_seat = None
    else:
        m = re.search(r"(\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4,}-[0-9a-f]{8})", raw_url, re.I)
        if m:
            log_id = m.group(1)

    if not log_id:
        raise HTTPException(status_code=400, detail="未识别到有效的天凤牌谱链接（示例：https://tenhou.net/0/?log=...）")

    fetch_url = f"https://tenhou.net/0/log/?{urllib.parse.quote(log_id)}"
    try:
        http_req = urllib.request.Request(
            fetch_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) KontenDojo",
                "Accept-Encoding": "gzip",
            },
        )
        with urllib.request.urlopen(http_req, timeout=15) as resp:
            raw_bytes = resp.read()
        if raw_bytes[:2] == b"\x1f\x8b":
            raw_bytes = gzip.decompress(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取天凤牌谱失败（请检查网络/代理）：{exc}")

    if not raw_bytes or b"<mjloggm" not in raw_bytes[:256]:
        raise HTTPException(status_code=400, detail="天凤返回内容不是有效的 .mjlog 牌谱（可能链接已失效或为三麻）")

    try:
        res, entry = _review_and_archive_paipu(
            raw_bytes,
            source_uuid=log_id,
            source="tenhou",
            pov_override=tw_seat,
        )
        return {"ok": True, "entry": entry, "review": res,
                "archived_id": res["archived_id"], "archive_ok": res["archive_ok"],
                "archive_error": res["archive_error"]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"天凤牌谱复盘失败：{exc}")


@app.post("/api/paipu/review/{entry_id}")
def api_review_saved(entry_id: str):
    """Re-evaluate the local game without replacing its bytes or changing its ID."""
    try:
        meta, raw = paipu_store.load_entry_bytes(entry_id)
        if meta.get("category") != "majsoul":
            raise ValueError("仅完整牌谱可以重新复盘")
        game = load_paipu_bytes(raw)
        with get_puzzle_bank().pause_background():
            result = evaluate_all_seats(game, model=SatoriModel.get())
        entry = paipu_store.refresh_review(entry_id, raw, result)
        return {"ok": True, "entry": entry, "archived_id": entry["id"], "archive_ok": True, "archive_error": None}
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="未找到该牌谱记录") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paipu/open_majsoul")
def api_paipu_open_majsoul(req: OpenSavedMajsoulReq):
    try:
        meta, raw = paipu_store.load_entry_bytes(req.entry_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    if meta.get("category") != "majsoul":
        raise HTTPException(status_code=400, detail="该条目不是雀魂牌谱")
    if meta.get("model_tag") != MODEL_TAG:
        raise HTTPException(status_code=409, detail=f"请先用 {MODEL_DISPLAY_NAME} 重新复盘")
    seats = meta.get("seats") or []
    pov = int(req.pov_seat) if req.pov_seat is not None else int(meta.get("pov_seat", 0))
    s_rec = next((s for s in seats if int(s.get("seat", -1)) == pov), seats[0] if seats else None)
    if not s_rec or not s_rec.get("bads"):
        raise HTTPException(status_code=400, detail="该视角在本场没有可导入的恶手记录")

    bads = list(s_rec["bads"])
    if req.item_index is not None:
        idx = int(req.item_index)
        if idx < 0 or idx >= len(bads):
            raise HTTPException(status_code=400, detail="未找到这手恶手，请重新选择")
        items = [bads[idx]]
    else:
        items = bads

    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "game": load_paipu_bytes(raw),
        "archived_id": meta["id"],
        "ms_uuid": meta.get("ms_uuid"),
        "review_seats": paipu_store.review_seats(meta),
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "mistakes",
        "pov_seat": int(s_rec["seat"]) % 4,
        "player_name": s_rec.get("name") or "",
        "room": meta.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": items,
    }
    _store_import_job(job)
    return _public_import_job(job)


def _store_import_job(job):
    with _import_lock:
        _import_jobs[job["job_id"]] = job
        while len(_import_jobs) > 30:
            _import_jobs.popitem(last=False)


@app.post("/api/majsoul_import_job")
def api_majsoul_import_job(req: MajsoulImportJobReq):
    if not req.items:
        raise HTTPException(status_code=400, detail="没有可导入的对局巡目")
    game = _get_cached_paipu(req.paipu_id, req.content_b64)
    jid = uuid.uuid4().hex[:12]
    job = {
        "job_id": jid,
        "game": game,
        "mode": req.mode if req.mode in ("puzzle", "mistakes", "play") else "puzzle",
        "pov_seat": int(req.pov_seat) % 4,
        "player_name": req.player_name or "",
        "room": game.get("room") or "雀魂",
        "wall_mode": "random" if req.wall_mode == "random" else "original",
        "items": list(req.items),
    }
    _store_import_job(job)
    return {
        "job_id": jid,
        "source": game["source"],
        "is_hanchan": game["is_hanchan"],
        "wall_provenance": game["wall_provenance"],
        "url": f"http://127.0.0.1:8765/?import_job={jid}",
        "count": len(job["items"]),
    }


@app.get("/api/majsoul_import_job/{job_id}")
def api_get_majsoul_import_job(job_id: str):
    return _public_import_job(_import_job(job_id))


def _import_job(job_id):
    with _import_lock:
        job = _import_jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="导入任务不存在或已过期，请重新导入牌谱")
    return job


@app.post("/api/paipu/save_mistake_set/{job_id}")
def api_save_mistake_set(job_id: str):
    job = _import_job(job_id)
    try:
        entry = paipu_store.mark_complete_mistake_set(job)
        deduplicated = entry is not None
        if not deduplicated:
            payload = _public_import_job(job)
            del payload["job_id"]
            payload.update(kind="mistake_set", mode="mistakes", rounds=job["game"]["rounds"])
            entry = paipu_store.save_mistake_set(payload, job=job)
        return {"ok": True, "entry": entry, "archived_id": entry["id"], "archive_ok": True,
                "archive_error": None, "deduplicated": deduplicated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/paipu/open_mistake_set/{entry_id}")
def api_open_mistake_set(entry_id: str):
    try:
        meta, payload = paipu_store.load_entry_payload(entry_id)
        if meta.get("category") != "mistake_set":
            raise ValueError("该条目不是错题集")
        job = paipu_store.mistake_job(payload)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    job["job_id"] = uuid.uuid4().hex[:12]
    _store_import_job(job)
    return _public_import_job(job)


def _public_import_job(job):
    return {
        "model_tag": MODEL_TAG,
        "job_id": job["job_id"],
        "mode": job["mode"],
        "pov_seat": job["pov_seat"],
        "player_name": job["player_name"],
        "room": job["room"],
        "wall_mode": job["wall_mode"],
        "source": job["game"]["source"],
        "wall_provenance": job["game"]["wall_provenance"],
        "is_hanchan": job["game"]["is_hanchan"],
        "items": job["items"],
    }


@app.post("/api/majsoul_load_turn")
@_foreground
def api_majsoul_load_turn(req: MajsoulLoadTurnReq):
    job = _import_job(req.job_id)
    game = job["game"]
    items = job["items"]
    idx = int(req.item_index)
    if idx < 0 or idx >= len(items):
        raise HTTPException(status_code=400, detail="未找到这道错题，请重新打开错题集")
    it = items[idx]
    w_mode = req.wall_mode if req.wall_mode in ("original", "random") else job["wall_mode"]
    try:
        spec = build_majsoul_replay_spec(
            game,
            round_idx=int(it["round_idx"]),
            ev_idx=int(it["ev_idx"]),
            pov_seat=int(job["pov_seat"]),
            wall_mode=w_mode,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    meta = {
        "model_tag": MODEL_TAG, "actual_id": it.get("actual_id", it.get("action_id")),
        "job_id": job["job_id"],
        "item_index": idx,
        "total_items": len(items),
        "room": job["room"],
        "player_name": job["player_name"],
        "wall_mode": w_mode,
        "source": spec["meta"]["source"],
        "wall_provenance": spec["meta"]["wall_provenance"],
        "is_hanchan": spec["meta"]["is_hanchan"],
        "label": it.get("label") or spec["meta"].get("round_label") or "",
        "turn": it.get("turn"),
        "actual": it.get("actual"),
        "best": it.get("best"),
        "q_loss": it.get("q_loss"),
    }

    if req.target_mode == "play":
        sess = GameSession(
            spec["game_mode"],
            _normalize_diffs(req.difficulties),
            True,
            seed=spec["seed"],
            human_seat=spec["pov_seat"],
            init_state=spec["init_state"], defer_sync=True,
        )
        state = _resume(sess, spec["steps"])
        state["majsoul_meta"] = meta
        return _replace_session(sess, state, req)

    try:
        pz = get_puzzle_bank().build_puzzle_from_replay(
            seed=spec["seed"],
            game_mode=spec["game_mode"],
            pov_seat=spec["pov_seat"],
            steps=spec["steps"],
            difficulties=_normalize_diffs(req.difficulties),
            max_choices=req.num_choices,
            init_state=spec["init_state"],
            must_include_idx=it.get("actual_idx"),
            must_include_id=meta["actual_id"],
            must_include_label=it.get("actual"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    pz["majsoul_meta"] = meta
    return pz
