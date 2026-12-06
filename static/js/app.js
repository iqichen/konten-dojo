const DOCK_POPOVERS = [
  { pop: "playCfgPop", btn: "playCfgBtn" },
  { pop: "pzStatsPop", btn: "pzStatsPill" },
  { pop: "playStatsPop", btn: "playStatsPill" },
];

function closeAllDockPopovers(exceptId = null) {
  for (const item of DOCK_POPOVERS) {
    if (item.pop === exceptId) continue;
    const el = document.getElementById(item.pop);
    if (el) el.classList.remove("show");
  }
}

function toggleDockPopover(popId) {
  closeAllDockPopovers(popId);
  const el = document.getElementById(popId);
  if (el) el.classList.toggle("show");
}

function _applyDockModeUi(dockMode) {
  closeAllDockPopovers();

  const seg = document.getElementById("modeSeg");
  if (seg) {
    const idxMap = { puzzle: "0", play: "1", paipu: "2" };
    seg.setAttribute("data-idx", idxMap[dockMode] || "0");
    seg.querySelectorAll(".mode-seg-btn").forEach(b => {
      b.classList.toggle("active", b.getAttribute("data-mode") === dockMode);
    });
  }

  const isPz = dockMode === "puzzle";
  const isPl = dockMode === "play";
  const isPp = dockMode === "paipu";

  if (!isPp) {
    document.getElementById("pzTableWrap").style.display = isPz ? "flex" : "none";
    document.getElementById("playTableWrap").style.display = isPl ? "flex" : "none";
  }
  document.getElementById("subPuzzle").style.display = isPz ? "flex" : "none";
  document.getElementById("subPlay").style.display = isPl ? "flex" : "none";
  document.getElementById("subPaipu").style.display = isPp ? "flex" : "none";

  document.getElementById("puzzleSideBody").style.display = isPz ? "flex" : "none";
  document.getElementById("playSideBody").style.display = isPl ? "flex" : "none";
  document.getElementById("paipuSideBody").style.display = isPp ? "flex" : "none";

  const fabPz = document.getElementById("fabPuzzle");
  if (fabPz) fabPz.style.display = isPz ? "inline-flex" : "none";
  const fabPl = document.getElementById("fabPlay");
  if (fabPl) fabPl.style.display = isPl ? "inline-flex" : "none";
  const fabPp = document.getElementById("fabPaipu");
  if (fabPp) fabPp.style.display = isPp ? "inline-flex" : "none";
  if (!isPp && typeof setPaipuCleanMode === "function") setPaipuCleanMode(false);
}

function onMainModeChange(val) {
  if (val === "paipu") {
    _applyDockModeUi("paipu");
    if (typeof refreshPaipuLibrary === "function") refreshPaipuLibrary();
    return;
  }
  switchTab(val === "play" ? "play" : "puzzle");
}

function togglePlayCfgPop() {
  toggleDockPopover("playCfgPop");
}

function updatePlayCfgSummary() {
  const lbl = document.getElementById("playCfgLabel");
  if (!lbl) return;
  const modeEl = document.getElementById("modeSel");
  const mTxt = (modeEl && modeEl.value === "4p-red-east") ? "东风" : "半庄";
  const shortMap = { konten: "魂天", saint: "雀圣", master: "雀豪", expert: "雀杰" };
  const ds = ["diff1", "diff2", "diff3"].map(id => {
    const el = document.getElementById(id);
    return shortMap[el ? el.value : "saint"] || "雀圣";
  });
  const dTxt = (ds[0] === ds[1] && ds[1] === ds[2]) ? `${ds[0]}×3` : ds.join("/");
  lbl.textContent = `${mTxt} · ${dTxt}`;
}

async function convertPlayToPuzzle() {
  if (!gState || !gState.replay) {
    showToast("当前实战局面尚未就绪");
    return;
  }
  const built = buildCurrentExportPayload();
  if (!built || !built.payload) return;
  switchTab("puzzle");
  await applyImportedJson(built.payload);
}

function switchTab(tab) {
  if (activeTab === "puzzle" && tab !== "puzzle" && typeof stopDeepRolloutPoll === "function") {
    stopDeepRolloutPoll(true);
  }
  activeTab = tab;
  _applyDockModeUi(tab);
  if (tab === "puzzle") {
    renderPuzzleStats();
    if (!pzData && !pzLoading) loadPuzzle();
  } else if (tab === "play") {
    updatePlayCfgSummary();
  }
  requestAnimationFrame(rescaleAllTableStages);
}


function _formatRiverCompact(discards) {
  return (discards || []).map(d => {
    const tags = [];
    if (d.tsumogiri) tags.push("摸切");
    if (d.riichi) tags.push("立直");
    if (d.called) tags.push("被鸣");
    return tags.length ? `${d.pai}(${tags.join(",")})` : d.pai;
  });
}

function _formatMeldsCompact(melds) {
  return (melds || []).map(m => {
    const o = { type: m.type, tiles: m.tiles };
    if (m.called) o.called = m.called;
    return o;
  });
}

function _buildPlayersSummary(board) {
  const posLabels = ["自家", "下家", "对家", "上家"];
  return [0, 1, 2, 3].map(s => ({
    pos: posLabels[s],
    name: board.names[s],
    wind: board.seat_winds[s],
    is_oya: s === board.oya,
    score: board.scores[s],
    riichi: !!board.riichi_declared[s],
    hand_count: board.opp_hand_counts[s],
    melds: _formatMeldsCompact(board.melds[s]),
    discards: _formatRiverCompact(board.discards[s]),
  }));
}

function _pad2(n) { return String(n).padStart(2, "0"); }

function _buildUnifiedBaseSnapshot(board, meta) {
  const rawHand = board.human_hand || [];
  const hasDrawn = !!board.has_drawn_gap && rawHand.length > 0;
  const closedHand = hasDrawn ? rawHand.slice(0, -1) : rawHand.slice();
  const drawnTile = hasDrawn ? rawHand[rawHand.length - 1] : null;
  return {
    schema: "konten-dojo-v2",
    source: meta.source,
    exported_at: meta.exported_at,
    model: meta.model,
    round: {
      label: board.round_label,
      honba: board.honba,
      kyotaku: board.kyotaku,
      turn: meta.turn,
      live_left: board.live_left,
      dora_markers: board.dora_markers,
      dora_tiles: board.dora_tiles,
      last_actor: board.last_actor >= 0 ? ["自家", "下家", "对家", "上家"][board.last_actor] : null,
      last_tile: board.last_tile,
    },
    self: {
      wind: board.seat_winds[0],
      is_oya: board.oya === 0,
      score: board.scores[0],
      riichi: !!board.riichi_declared[0],
      hand: closedHand,
      drawn_tile: drawnTile,
      melds: _formatMeldsCompact(board.melds[0]),
      shanten: meta.shanten,
      waits: meta.waits || [],
      at_furiten: !!meta.at_furiten,
    },
    players: _buildPlayersSummary(board),
    hidden_hands: meta.hidden_hands || null,
    replay: meta.replay || null,
  };
}

function buildCurrentExportPayload() {
  const now = new Date();
  const tsDisplay = `${now.getFullYear()}-${_pad2(now.getMonth()+1)}-${_pad2(now.getDate())} ${_pad2(now.getHours())}:${_pad2(now.getMinutes())}:${_pad2(now.getSeconds())}`;
  const tsFile = `${now.getFullYear()}${_pad2(now.getMonth()+1)}${_pad2(now.getDate())}_${_pad2(now.getHours())}${_pad2(now.getMinutes())}${_pad2(now.getSeconds())}`;

  let payload = null;
  let filename = "";

  if (activeTab === "puzzle") {
    if (!pzData) return null;
    const b = pzData.board;
    const letterByAction = {};
    for (const o of pzData.options || []) letterByAction[o.action_idx] = o.letter;
    const pickedBestObj = pzBestPick ? (pzData.options || []).find(o => o.letter === pzBestPick) : null;
    const pickedWorstObj = pzWorstPick ? (pzData.options || []).find(o => o.letter === pzWorstPick) : null;

    payload = _buildUnifiedBaseSnapshot(b, {
      source: "一念之间",
      exported_at: tsDisplay,
      model: pzData.model_tag || modelTagStr,
      turn: pzData.turn,
      shanten: pzData.shanten,
      waits: pzData.waits,
      at_furiten: pzData.at_furiten,
      hidden_hands: pzData.hidden_hands,
      replay: pzData.replay,
    });
    payload.mode = pzData.mode || (isBestWorstPuzzle() ? "best_worst" : "single");
    payload.stage = pzData.stage_cn;
    payload.stage_key = pzData.stage;
    payload.mortal_options = (pzData.ranked || []).map(item => {
      const an = pzData.analysis ? pzData.analysis[String(item.action_idx)] : null;
      const o = {
        letter: letterByAction[item.action_idx] || null,
        label: item.label,
        pai: item.pai || (item.mjai && item.mjai.pai) || null,
        mjai_type: item.mjai_type || (item.mjai && item.mjai.type) || null,
        rel_prob: item.rel_prob,
        raw_prob: item.raw_prob,
        q: item.q,
        q_diff: item.q_diff,
        is_best: !!item.is_best,
        is_worst: !!item.is_worst,
      };
      if (an) {
        o.intent = {
          n_rollouts: an.n_rollouts,
          win_rate: an.win_rate,
          deal_in_rate: an.deal_in_rate,
          robust_win_pts: an.robust_win_pts,
          robust_ev: an.robust_ev,
          riichi_rate: an.riichi_rate,
          call_rate: an.call_rate,
          top_yaku: an.top_yaku,
          is_fold: an.is_fold,
          shanten: an.shanten,
          ukeire: an.ukeire,
        };
      } else if (item.ukeire !== undefined) {
        o.shanten = item.shanten;
        o.ukeire = item.ukeire;
      }
      return o;
    });
    if (isBestWorstPuzzle()) {
      payload.user_choice = pzRevealed && pickedBestObj
        ? {
            best: { letter: pickedBestObj.letter, label: pickedBestObj.label, is_best: !!pickedBestObj.is_best },
            worst: pickedWorstObj ? { letter: pickedWorstObj.letter, label: pickedWorstObj.label, is_worst: !!pickedWorstObj.is_worst } : null,
            all_correct: !!(pickedBestObj.is_best && pickedWorstObj && pickedWorstObj.is_worst),
          }
        : null;
    } else {
      payload.user_choice = pzRevealed && pickedBestObj
        ? { letter: pickedBestObj.letter, label: pickedBestObj.label, is_best: !!pickedBestObj.is_best }
        : null;
    }
    filename = `${tsFile}_${pzData.stage_cn || "考题"}_${b.round_label}_第${pzData.turn}巡.json`;
  } else {
    if (!gState) return null;
    const turnNum = gState.turn || ((gState.discards && gState.discards[0] ? gState.discards[0].length : 0) + 1);
    payload = _buildUnifiedBaseSnapshot(gState, {
      source: "实战练习",
      exported_at: tsDisplay,
      model: gState.model_tag || modelTagStr,
      turn: turnNum,
      shanten: gState.shanten,
      waits: gState.waits,
      at_furiten: gState.at_furiten,
      hidden_hands: gState.hidden_hands,
      replay: gState.replay,
    });
    payload.game_mode = gState.game_mode === "4p-red-half" ? "南风场 (半庄)" : "东风场";
    payload.mortal_hint = gState.hint && gState.hint.available ? gState.hint.top : null;
    filename = `${tsFile}_${gState.round_label}_第${turnNum}巡_${gState.scores ? gState.scores[0] + "点" : "实战"}.json`;
  }
  return { payload, filename };
}

function exportCurrentJson() {
  const built = buildCurrentExportPayload();
  if (!built) {
    alert("牌局尚未加载完成，请稍候再导出。");
    return;
  }
  const { payload, filename } = built;

  const jsonStr = JSON.stringify(payload, null, 2);
  const blob = new Blob([jsonStr], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  showToast(`已导出：${filename}`);
}

function triggerImportJson() {
  document.getElementById("jsonFileInput").click();
}

function _parseRiverCompact(arr) {
  return (arr || []).map(item => {
    if (item && typeof item === "object") return item;
    const str = String(item || "");
    const m = str.match(/^([^\(]+)(?:\((.*)\))?$/);
    const pai = m ? m[1] : str;
    const tagStr = m && m[2] ? m[2] : "";
    return {
      pai,
      tsumogiri: tagStr.includes("摸切"),
      riichi: tagStr.includes("立直"),
      called: tagStr.includes("被鸣"),
    };
  });
}

function _boardFromImportedJson(data) {
  const r = data.round || {};
  const s = data.self || {};
  const ps = Array.isArray(data.players) && data.players.length === 4
    ? data.players
    : [0, 1, 2, 3].map(i => ({ pos: ["自家","下家","对家","上家"][i], name: "", wind: ["东","南","西","北"][i], is_oya: i === 0, score: 25000, riichi: false, hand_count: 13, melds: [], discards: [] }));
  const posMap = { "自家": 0, "下家": 1, "对家": 2, "上家": 3 };
  const lastActor = (typeof r.last_actor === "string" && r.last_actor in posMap) ? posMap[r.last_actor] : -1;
  const oyaIdx = ps.findIndex(p => p.is_oya);
  const hand = Array.isArray(s.hand) ? s.hand.slice() : [];
  const hasDrawn = !!s.drawn_tile;
  if (hasDrawn) hand.push(s.drawn_tile);
  return {
    round_label: r.label || "东1局",
    honba: r.honba || 0,
    kyotaku: r.kyotaku || 0,
    live_left: r.live_left !== undefined ? r.live_left : 0,
    dora_markers: r.dora_markers || [],
    dora_tiles: r.dora_tiles || [],
    last_actor: lastActor,
    last_tile: r.last_tile || null,
    names: ps.map((p, i) => p.name || (i === 0 ? "你 (自家)" : `对手 ${i}`)),
    seat_winds: ps.map((p, i) => p.wind || ["东","南","西","北"][i]),
    scores: ps.map(p => p.score !== undefined ? p.score : 25000),
    oya: oyaIdx >= 0 ? oyaIdx : 0,
    riichi_declared: ps.map(p => !!p.riichi),
    opp_hand_counts: ps.map(p => p.hand_count !== undefined ? p.hand_count : 13),
    melds: ps.map(p => (p.melds || []).map(m => ({
      type: m.type,
      tiles: m.tiles || [],
      called: m.called || null,
      called_idx: (typeof m.called_idx === "number") ? m.called_idx : undefined,
      added_idx: (typeof m.added_idx === "number") ? m.added_idx : undefined,
    }))),
    discards: ps.map(p => _parseRiverCompact(p.discards)),
    human_hand: hand,
    has_drawn_gap: hasDrawn,
  };
}

async function loadReplayIntoPlay(replayObj, toastMsg) {
  if (!replayObj || replayObj.seed === undefined) {
    alert("该牌局文件缺少读档种子，无法切入实战。");
    return;
  }
  clearBotTimer();
  const res = await fetch("/api/import_game", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(replayObj),
  });
  if (!res.ok) throw new Error(await res.text());
  gState = await res.json();
  switchTab("play");
  await afterStateUpdate();
  showToast(toastMsg || `已进入实战：${gState.round_label}（可亲手继续打完）`);
}

async function takeOverPuzzleInPlay() {
  if (!pzData || !pzData.replay) {
    alert("当前题目缺少回放种子，无法接管实战。");
    return;
  }
  try {
    await loadReplayIntoPlay(pzData.replay, `已接管本局实战：${pzData.board.round_label} 第 ${pzData.turn} 巡`);
  } catch (e) {
    console.error(e);
    alert("切入实战失败：" + (e.message || e));
  }
}

async function applyImportedJson(data, targetTab = null) {
  if (!data || typeof data !== "object") throw new Error("无效的牌局 JSON 数据");

  const resolvedTab = targetTab || (
    activeTab === "play"
      ? "play"
      : (activeTab === "puzzle"
          ? "puzzle"
          : (Array.isArray(data.mortal_options) && data.mortal_options.length > 0 ? "puzzle" : "play"))
  );

  if (resolvedTab === "play") {
    if (data.replay && data.replay.seed !== undefined) {
      await loadReplayIntoPlay(data.replay);
      return;
    }
    alert("该牌局文件缺少读档种子，无法在「全局」中接管打牌（可切到「何切」导入复刻）。");
    return;
  }

  // Target tab is "puzzle" (何切)
  if (activeTab !== "puzzle") switchTab("puzzle");
  syncCurrentPuzzleHistory();
  stopPuzzlePoll();
  if (typeof stopDeepRolloutPoll === "function") stopDeepRolloutPoll(true);
  if (Array.isArray(data.mortal_options) && data.mortal_options.length > 0) {
    const board = _boardFromImportedJson(data);
    const rawOpts = data.mortal_options;
    const letters = ["A", "B", "C", "D", "E", "F"];
    const isBW = data.mode === "best_worst" || rawOpts.length === 6;
    const restoredAnalysis = {};
    let hasRestoredAnalysis = false;
    const maxQ = Math.max(...rawOpts.map(o => o.q));
    const minQ = Math.min(...rawOpts.map(o => o.q));
    const ranked = rawOpts.map((o, idx) => {
      if (o.intent) {
        restoredAnalysis[String(idx)] = { action_idx: idx, ...o.intent };
        hasRestoredAnalysis = true;
      }
      return {
        rank: idx + 1,
        action_idx: idx,
        letter: o.letter || letters[idx] || String(idx + 1),
        label: o.label || "",
        pai: o.pai || null,
        mjai_type: o.mjai_type || (o.pai ? "dahai" : "none"),
        q: o.q,
        rel_prob: o.rel_prob,
        raw_prob: o.raw_prob,
        q_diff: o.q_diff,
        is_best: (maxQ - o.q) <= Q_BEST_MAX,
        is_worst: isBW && (o.q - minQ) <= Q_BEST_MAX,
        shanten: o.shanten !== undefined ? o.shanten : (o.intent ? o.intent.shanten : undefined),
        ukeire: o.ukeire !== undefined ? o.ukeire : (o.intent ? o.intent.ukeire : undefined),
      };
    });
    const options = ranked.slice().sort((a, b) => String(a.letter).localeCompare(String(b.letter)));
    const stageKey = data.stage_key || (String(data.stage || "").includes("序") || String(data.stage || "").includes("前") ? "early" : (String(data.stage || "").includes("终") || String(data.stage || "").includes("后") ? "late" : "mid"));

    pzData = {
      _imported: true,
      mode: isBW ? "best_worst" : "single",
      imported_prev_choice: data.user_choice || null,
      puzzle_id: null,
      stage: stageKey,
      stage_cn: data.stage || "复刻题",
      turn: (data.round && data.round.turn) || 0,
      num_choices: options.length,
      shanten: (data.self && data.self.shanten !== undefined) ? data.self.shanten : 0,
      waits: (data.self && data.self.waits) || [],
      at_furiten: !!(data.self && data.self.at_furiten),
      board,
      hidden_hands: data.hidden_hands || null,
      replay: data.replay || null,
      options,
      ranked,
      model_tag: data.model || modelTagStr,
      analysis_status: hasRestoredAnalysis ? "ready" : "none",
      analysis: hasRestoredAnalysis ? restoredAnalysis : null,
    };
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();
    showToast(`已导入何切：${board.round_label} 第 ${pzData.turn} 巡`);
    return;
  }

  // No mortal_options yet (e.g. exported from 全局) -> convert via /api/import_as_puzzle + rollout!
  if (data.replay && data.replay.seed !== undefined) {
    showToast("正在转为当前局面何切并启动推演…");
    const res = await fetch("/api/import_as_puzzle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...data.replay, max_choices: pzNumChoices }),
    });
    if (!res.ok) throw new Error(await res.text());
    pzData = await res.json();
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();
    if (pzData.puzzle_id && pzData.analysis_status === "computing") {
      pollPuzzleAnalysis(pzData.puzzle_id);
    }
    showToast(`已转何切：${pzData.board.round_label} 第 ${pzData.turn} 巡`);
    return;
  }

  alert("无法识别的文件格式，请选择本网页导出的牌局文件。");
}

async function importJsonFile(file) {
  if (!file) return;
  try {
    const text = await file.text();
    let data = null;
    try { data = JSON.parse(text); } catch (_) {}
    if (!data) throw new Error("文件不是有效的 JSON 格式");
    await applyImportedJson(data);
  } catch (e) {
    console.error(e);
    alert("导入牌局失败：" + (e.message || e));
  }
}

async function handleImportJson(event) {
  const file = event.target.files && event.target.files[0];
  try {
    await importJsonFile(file);
  } finally {
    event.target.value = "";
  }
}

let dragDepth = 0;
window.addEventListener("dragenter", (e) => {
  e.preventDefault();
  dragDepth++;
  document.getElementById("dropOverlay").classList.add("show");
});
window.addEventListener("dragover", (e) => { e.preventDefault(); });
window.addEventListener("dragleave", () => {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) document.getElementById("dropOverlay").classList.remove("show");
});
window.addEventListener("drop", async (e) => {
  e.preventDefault();
  dragDepth = 0;
  document.getElementById("dropOverlay").classList.remove("show");
  const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
  if (file) await importJsonFile(file);
});


document.addEventListener("keydown", (e) => {
  if (activeTab === "play") {
    if (e.key === "Escape" && gState && !busy && !gState.waiting_for_bots && !gState.pending_round_summary && !gState.game_over) {
      const passAct = (gState.legal_actions || []).find(a => a.kind === "pass");
      if (passAct) {
        e.preventDefault();
        doAction(passAct.idx);
      }
    }
    return;
  }
  if (activeTab !== "puzzle" || !pzData) return;
  const k = e.key.toUpperCase();
  if (!pzRevealed) {
    if (isFreePuzzle()) return;
    const map = { "1": "A", "2": "B", "3": "C", "4": "D", "5": "E", "6": "F", "A": "A", "B": "B", "C": "C", "D": "D", "E": "E", "F": "F" };
    if (map[k]) {
      e.preventDefault();
      answerPuzzle(map[k]);
    }
  } else if (e.key === " " || e.key === "Enter") {
    e.preventDefault();
    loadPuzzle();
  }
});

/* ===== Majsoul One-Click Import (Play 1: Mistake Queue, Play 2: Original/Random Wall Takeover) ===== */
let msJob = null;
let msJobIdx = 0;
let msPlayContext = null;
let msPrewarmed = null; // { jobId, idx, numChoices, data }

function prewarmNextMajsoulMistake(jobId, nextIdx, numChoices) {
  if (!msJob || msJob.job_id !== jobId || nextIdx >= msJob.items.length) return;
  if (msPrewarmed && msPrewarmed.jobId === jobId && msPrewarmed.idx === nextIdx && msPrewarmed.numChoices === numChoices) return;
  fetch("/api/majsoul_load_turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      job_id: jobId,
      item_index: nextIdx,
      target_mode: "puzzle",
      wall_mode: "original",
      num_choices: numChoices,
      background: true,
    }),
  })
    .then(r => (r.ok ? r.json() : null))
    .then(data => {
      if (data && msJob && msJob.job_id === jobId) {
        msPrewarmed = { jobId, idx: nextIdx, numChoices, data };
      }
    })
    .catch(() => {});
}

function renderMajsoulQueueBar() {
  const bar = document.getElementById("msQueueBar");
  if (!bar) return;
  if (!msJob || !msJob.items || !msJob.items.length) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  const it = msJob.items[msJobIdx] || {};
  const total = msJob.items.length;
  const tag = total > 1
    ? `雀魂错题 ${msJobIdx + 1}/${total} · ${it.label || ""} 第${it.turn || "?"}巡`
    : `雀魂复刻 · ${it.label || ""} 第${it.turn || "?"}巡`;
  bar.style.display = "flex";
  bar.innerHTML = `
    <span class="ms-queue-title" title="${tag}">${tag}</span>
    <span class="ms-queue-btns">
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx - 1})" ${msJobIdx <= 0 || pzLoading ? "disabled" : ""}>◀</button>` : ""}
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx + 1})" ${msJobIdx >= total - 1 || pzLoading ? "disabled" : ""}>▶</button>` : ""}
      <button class="ms-q-btn" onclick="exitMajsoulQueue()">退出</button>
    </span>`;
}

function exitMajsoulQueue(silent = false) {
  msJob = null;
  msJobIdx = 0;
  renderMajsoulQueueBar();
  if (!silent) {
    showToast("已退出雀魂错题本，回到常规「一念之间」");
    loadPuzzle(true);
  }
}

function renderMajsoulPlayBar() {
  const bar = document.getElementById("msPlayBar");
  if (!bar) return;
  if (!msPlayContext) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  const m = msPlayContext;
  const modeTag = m.wall_mode === "random" ? "随机新牌山" : "原牌山";
  bar.style.display = "inline-flex";
  bar.innerHTML = `
    <span>雀魂 · ${m.label || ""} 第${m.turn || "?"}巡（${modeTag}）</span>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('original')" title="用雀魂原牌山从本巡重打">原牌山</button>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('random')" title="洗混剩余未知牌山从本巡重打">新牌山</button>
  `;
}

function clearMajsoulPlayBar() {
  msPlayContext = null;
  renderMajsoulPlayBar();
}

async function loadMajsoulMistakeItem(idx) {
  if (!msJob || !msJob.items || idx < 0 || idx >= msJob.items.length || pzLoading) return;
  msJobIdx = idx;
  stopPuzzlePoll();
  if (typeof stopDeepRolloutPoll === "function") stopDeepRolloutPoll(true);
  pzLoading = true;
  resetPuzzlePicks();
  renderMajsoulQueueBar();
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) { btn.textContent = "还原中…"; btn.disabled = true; }
  const optsEl = document.getElementById("pzOptions");
  if (optsEl) {
    optsEl.className = "pz-options";
    optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:12.5px;">正在还原雀魂原局盘面并启动 Mortal 推演…</span>`;
  }
  try {
    if (
      msPrewarmed &&
      msPrewarmed.jobId === msJob.job_id &&
      msPrewarmed.idx === idx &&
      msPrewarmed.numChoices === pzNumChoices
    ) {
      pzData = msPrewarmed.data;
      msPrewarmed = null;
    } else {
      const res = await fetch("/api/majsoul_load_turn", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: msJob.job_id,
          item_index: idx,
          target_mode: "puzzle",
          wall_mode: "original",
          num_choices: pzNumChoices,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      pzData = await res.json();
    }
    pushPuzzleToHistory();
    renderPuzzle();
    if (pzData.puzzle_id && (pzData.analysis_status === "computing" || pzData.analysis_status === "partial")) {
      pollPuzzleAnalysis(pzData.puzzle_id);
    }
    prewarmNextMajsoulMistake(msJob.job_id, idx + 1, pzNumChoices);
  } catch (e) {
    console.error(e);
    showToast("雀魂局面还原失败：" + (e.message || e));
  } finally {
    pzLoading = false;
    if (btn) {
      btn.textContent = (msJob && msJobIdx + 1 < msJob.items.length) ? "下一错题 →" : "下一题 →";
      btn.disabled = false;
    }
    renderMajsoulQueueBar();
  }
}

async function loadMajsoulPlayTurn(jobId, itemIndex, wallMode = "original") {
  clearBotTimer();
  const diffs = [
    document.getElementById("diff1").value || "konten",
    document.getElementById("diff2").value || "konten",
    document.getElementById("diff3").value || "konten",
  ];
  showToast(wallMode === "random" ? "正在以新牌山还原雀魂局面…" : "正在以原牌山还原雀魂局面…");
  try {
    const res = await fetch("/api/majsoul_load_turn", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        job_id: jobId,
        item_index: itemIndex,
        target_mode: "play",
        wall_mode: wallMode,
        difficulties: diffs,
      }),
    });
    if (!res.ok) throw new Error(await res.text());
    gState = await res.json();
    msPlayContext = gState.majsoul_meta || { job_id: jobId, item_index: itemIndex, wall_mode: wallMode };
    switchTab("play");
    renderMajsoulPlayBar();
    await afterStateUpdate();
    showToast(`已接管雀魂 ${msPlayContext.label || ""} 第${msPlayContext.turn || "?"}巡（${wallMode === "random" ? "新牌山" : "原牌山"}）`);
  } catch (e) {
    console.error(e);
    showToast("雀魂接管失败：" + (e.message || e));
  }
}

function reloadMajsoulPlayTurn(wallMode) {
  if (!msPlayContext) return;
  loadMajsoulPlayTurn(msPlayContext.job_id, msPlayContext.item_index || 0, wallMode);
}

async function startMajsoulMistakeJob(job) {
  msJob = job;
  msJobIdx = 0;
  msPrewarmed = null;
  activeTab = "puzzle";
  _applyDockModeUi("puzzle");
  renderPuzzleStats();
  requestAnimationFrame(rescaleAllTableStages);
  await loadMajsoulMistakeItem(0);
}

async function initMajsoulImportFromUrl() {
  const params = new URLSearchParams(window.location.search);
  const jobId = params.get("import_job");
  if (!jobId) return false;
  try {
    window.history.replaceState({}, "", window.location.pathname);
    const res = await fetch(`/api/majsoul_import_job/${encodeURIComponent(jobId)}`);
    if (!res.ok) throw new Error(await res.text());
    const job = await res.json();
    if (job.mode === "play") {
      await loadMajsoulPlayTurn(job.job_id, 0, job.wall_mode || "original");
      return true;
    }
    await startMajsoulMistakeJob(job);
    return true;
  } catch (e) {
    console.error(e);
    showToast("雀魂导入任务已过期或无效：" + (e.message || e));
    return false;
  }
}

document.addEventListener("click", (e) => {
  for (const item of DOCK_POPOVERS) {
    const pop = document.getElementById(item.pop);
    const btn = document.getElementById(item.btn);
    if (pop && pop.classList.contains("show") && !pop.contains(e.target) && (!btn || !btn.contains(e.target))) {
      pop.classList.remove("show");
    }
  }
});

mountTableStage("playTableWrap", "");
mountTableStage("pzTableWrap", "pz");
initTableStageScaler();
initTileBack();
initSelectors();
updatePlayCfgSummary();
initHandHoverHighlight("humanHand", "playTableWrap");
initHandHoverHighlight("pzHumanHand", "pzTableWrap");
(async () => {
  const handled = await initMajsoulImportFromUrl();
  if (!handled) {
    fetchState();
    switchTab("puzzle");
  }
})();
