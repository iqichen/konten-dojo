let openPicker = null;

function closePicker() {
  if (openPicker) {
    openPicker.menu.hidden = true;
    openPicker.button.setAttribute("aria-expanded", "false");
    openPicker = null;
  }
}

function initPickers() {
  const native = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  let sequence = 0;
  function attach(sel) {
    if (sel.parentElement?.classList.contains("tb-picker")) return;
    const label = sel.previousElementSibling;
    const wrap = document.createElement("div");
    wrap.className = "tb-picker";
    sel.before(wrap);
    wrap.innerHTML = '<button type="button" class="dock-select tb-sel" aria-expanded="false"></button><div class="tb-menu" hidden></div>';
    const [button, menu] = wrap.children;
    sel.hidden = true;
    wrap.append(sel);
    button.title = sel.title || (label?.matches("label") ? label.textContent : "");
    menu.id = (sel.id || "picker" + ++sequence) + "Menu";
    button.setAttribute("aria-controls", menu.id);
    function makeItem(option) {
      const item = document.createElement("button");
      item.type = "button";
      item.value = option.value;
      item.disabled = option.disabled;
      item.textContent = option.textContent || option.label;
      item.onclick = () => {
        closePicker();
        button.focus();
        if (sel.value === item.value) return;
        sel.value = item.value;
        sel.dispatchEvent(new Event("change", {bubbles: true}));
      };
      return item;
    }
    function sync() {
      const opt = sel.selectedOptions[0];
      button.textContent = opt?.dataset?.short || opt?.label || "";
      if (opt?.dataset?.short) button.setAttribute("aria-label", opt.label);
      else button.removeAttribute("aria-label");
      for (const item of menu.children) item.setAttribute("aria-pressed", String(item.value === sel.value));
    }
    // Direct value assignments during history navigation do not emit change.
    Object.defineProperty(sel, "value", {...native, set(value) { native.set.call(sel, value); sync(); }});
    sel.addEventListener("change", sync);
    function rebuild() {
      button.disabled = sel.disabled;
      menu.replaceChildren(...Array.from(sel.options, makeItem));
      sync();
    }
    rebuild();
    new MutationObserver(rebuild).observe(sel, {
      childList:true, subtree:true, characterData:true,
      attributeFilter:["disabled", "selected", "value", "label", "data-short"],
    });
    button.onclick = () => {
      const opening = menu.hidden;
      closePicker();
      if (!opening) return;
      openPicker = {button, menu};
      menu.hidden = false;
      button.setAttribute("aria-expanded", "true");
    };
  }
  document.querySelectorAll("select").forEach(attach);
  new MutationObserver(records => {
    for (const record of records) for (const node of record.addedNodes) {
      if (node.nodeType !== 1 || !node.isConnected) continue;
      if (node.matches("select")) attach(node);
      else if (node.childElementCount) node.querySelectorAll("select").forEach(attach);
    }
  }).observe(document.body, {childList:true, subtree:true});
}

let libraryOpen = false;
function _applyDockModeUi(dockMode) {
  libraryOpen = dockMode === "paipu";
  if (libraryOpen) stopRollout();
  closePicker();
  document.getElementById("playCfgPop").classList.remove("show");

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

  document.getElementById("summaryModal").hidden = !isPl;
  if (!isPl) interruptPlayEffects();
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
}

function onMainModeChange(val) {
  if (val === "paipu") {
    clearOpponentCues("pz");
    _applyDockModeUi("paipu");
    if (typeof refreshPaipuLibrary === "function") refreshPaipuLibrary();
    return;
  }
  switchTab(val === "play" ? "play" : "puzzle");
}

function togglePlayCfgPop() {
  document.getElementById("playCfgPop").classList.toggle("show");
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
    showToast("当前局面尚未就绪");
    return;
  }
  const built = buildCurrentExportPayload();
  if (!built || !built.payload) return;
  switchTab("puzzle", false);
  await applyImportedJson(built.payload);
}

window.addEventListener("pagehide", stopRollout);
window.addEventListener("pageshow", event => {
  if (event.persisted) startRollout();
});

function switchTab(tab, autoload = true) {
  if (tab !== activeTab) {
    stopRollout();
    clearOpponentCues("pz");
    clearOpponentCues();
  }
  activeTab = tab;
  _applyDockModeUi(tab);
  if (tab === "puzzle") {
    renderPuzzleStats();
    if (autoload && !pzData && !pzLoading) loadPuzzle();
    else if (autoload && !pzLoading) {
      startRollout();
      if (pzRevealed) renderPuzzleAnswer();
    }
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
    if (Number.isInteger(m.called_idx)) o.called_idx = m.called_idx;
    if (Number.isInteger(m.added_idx)) o.added_idx = m.added_idx;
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
    riichi_accepted: board.riichi_accepted?.[s],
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
    schema: "konten-dojo-v3",
    source: meta.source,
    exported_at: meta.exported_at,
    model: meta.model,
    round: {
      label: board.round_label,
      honba: board.honba,
      kyotaku: board.kyotaku,
      turn: meta.turn,
      live_left: board.live_left,
      reach_offsets: board.reach_offsets,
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

const INTENT_EXPORT_FIELDS = [
  "model_tag", "sampling_revision", "n_rollouts", "win_rate", "deal_in_rate",
  "robust_win_pts", "robust_ev", "paired_n", "paired_ev_diff", "paired_ev_ci95",
  "early_stopped", "truncated", "comparison", "riichi_rate", "call_rate", "top_yaku", "wins",
  "deal_ins", "avg_deal_in_pts", "instant_deal_in_rate", "later_deal_in_rate",
  "tsumo_loss_rate", "other_ron_rate", "draw_rate", "tenpai_rate", "draw_tenpai_rate",
  "rank_up_rate", "rank_down_rate", "paired_baseline_better_pct", "paired_tie_pct",
  "paired_selected_better_pct", "route_yaku_n", "route_yaku", "is_fold", "shanten", "ukeire",
];

function buildCurrentExportPayload() {
  const now = new Date();
  const tsDisplay = `${now.getFullYear()}-${_pad2(now.getMonth()+1)}-${_pad2(now.getDate())} ${_pad2(now.getHours())}:${_pad2(now.getMinutes())}:${_pad2(now.getSeconds())}`;
  const tsFile = `${now.getFullYear()}${_pad2(now.getMonth()+1)}${_pad2(now.getDate())}_${_pad2(now.getHours())}${_pad2(now.getMinutes())}${_pad2(now.getSeconds())}`;

  let payload = null;
  let filename = "";

  if (activeTab === "puzzle") {
    if (pzData?.model_tag !== SATORI_MODEL_TAG) return null;
    const b = pzData.board;
    const letterByAction = {};
    for (const o of pzData.options || []) letterByAction[o.action_idx] = o.letter;
    const pickedBestObj = getPickedOptionObj();

    payload = _buildUnifiedBaseSnapshot(b, {
      source: "何切",
      exported_at: tsDisplay,
      model: pzData.model_tag,
      turn: pzData.turn,
      shanten: pzData.shanten,
      waits: pzData.waits,
      at_furiten: pzData.at_furiten,
      hidden_hands: pzData.hidden_hands,
      replay: pzData.replay,
    });
    payload.trigger_cue = pzData.trigger_cue;
    payload.discard_previews = pzData.discard_previews;
    payload.mode = pzData.mode || "single";
    payload.stage = pzData.stage_cn;
    payload.stage_key = pzData.stage;
    payload.n_rollouts = pzData.n_rollouts;
    const exportList = puzzleWeightedOptions(pzData, pickedBestObj);
    if (isFreePuzzle() && pickedBestObj && !letterByAction[pickedBestObj.action_idx]) {
      letterByAction[pickedBestObj.action_idx] = String.fromCharCode(64 + exportList.length);
    }
    payload.satori_options = exportList.map(item => {
      const an = pzData.analysis?.[item.action_idx];
      const o = {
        letter: letterByAction[item.action_idx] || null,
        action_idx: item.action_idx,
        components: item.components,
        attribution_available: item.attribution_available,
        p_deal_in_now: item.p_deal_in_now,
        p_win: item.p_win,
        p_deal_in_round: item.p_deal_in_round,
        ev_rank: item.ev_rank,
        label: item.label,
        pai: item.pai || (item.mjai && item.mjai.pai) || null,
        consumed: item.consumed,
        mjai_type: item.mjai_type || (item.mjai && item.mjai.type) || null,
        rel_prob: item.rel_prob,
        raw_prob: item.raw_prob,
        q: item.q,
        q_diff: item.q_diff,
        is_best: puzzleGrade(item) === "ok",
      };
      if (an?.model_tag === SATORI_MODEL_TAG) {
        o.intent = Object.fromEntries(INTENT_EXPORT_FIELDS.map(key => [key, an[key]]));
      } else if (item.ukeire !== undefined) {
        o.shanten = item.shanten;
        o.ukeire = item.ukeire;
      }
      return o;
    });
    payload.user_choice = pzRevealed && pickedBestObj
      ? { letter: letterByAction[pickedBestObj.action_idx], label: pickedBestObj.label, is_best: puzzleGrade(pickedBestObj) === "ok" }
      : null;
    filename = `${tsFile}_${pzData.stage_cn || "何切"}_${b.round_label}_第${pzData.turn}巡.json`;
  } else {
    if (gState?.model_tag !== SATORI_MODEL_TAG) return null;
    const turnNum = gState.turn || ((gState.discards && gState.discards[0] ? gState.discards[0].length : 0) + 1);
    payload = _buildUnifiedBaseSnapshot(gState, {
      source: "全局",
      exported_at: tsDisplay,
      model: gState.model_tag,
      turn: turnNum,
      shanten: gState.shanten,
      waits: gState.waits,
      at_furiten: gState.at_furiten,
      hidden_hands: gState.hidden_hands,
      replay: gState.replay,
    });
    payload.game_mode = gState.game_mode === "4p-red-half" ? "南风场 (半庄)" : "东风场";
    payload.satori_hint = gState.hint?.available && gState.hint.model_tag === SATORI_MODEL_TAG ? gState.hint.top : null;
    filename = `${tsFile}_${gState.round_label}_第${turnNum}巡_${gState.scores ? gState.scores[0] + "点" : "全局"}.json`;
  }
  return { payload, filename };
}

function exportCurrentJson() {
  const built = buildCurrentExportPayload();
  if (!built) {
    showToast("牌局尚未加载完成，请稍候再导出。");
    return;
  }
  downloadJson(built.payload, built.filename);
}

function downloadJson(payload, filename) {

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
    reach_offsets: r.reach_offsets,
    dora_markers: r.dora_markers || [],
    dora_tiles: r.dora_tiles || [],
    last_actor: lastActor,
    last_tile: r.last_tile || null,
    names: ps.map((p, i) => p.name || (i === 0 ? "你 (自家)" : `对手 ${i}`)),
    seat_winds: ps.map((p, i) => p.wind || ["东","南","西","北"][i]),
    scores: ps.map(p => p.score !== undefined ? p.score : 25000),
    oya: oyaIdx >= 0 ? oyaIdx : 0,
    riichi_declared: ps.map(p => !!p.riichi),
    riichi_accepted: ps.map(p => p.riichi_accepted ?? !!p.riichi),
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
    showToast("缺少回放种子，无法进入全局");
    return;
  }
  stopRollout();
  clearBotTimer();
  const res = await fetch("/api/import_game", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(replayObj),
  });
  if (!res.ok) throw new Error(await res.text());
  gState = checkedSatori(await res.json());
  switchTab("play");
  await afterStateUpdate();
  showToast(toastMsg || `已进入全局：${gState.round_label}`);
}

async function takeOverPuzzleInPlay() {
  if (!pzData || !pzData.replay) {
    showToast("缺少回放种子，无法转全局");
    return;
  }
  try {
    await loadReplayIntoPlay(pzData.replay, `已转全局：${pzData.board.round_label} 第 ${pzData.turn} 巡`);
  } catch (e) {
    console.error(e);
    showToast("进入全局失败：" + (e.message || e));
  }
}

async function importPaipuBundle(entries) {
  let saved = 0;
  // The store prepends new records. Restore oldest first.
  for (let i = entries.length - 1; i >= 0; i--) {
    try {
      const { category, payload, source, pov_seat, starred, tags } = entries[i];
      if (!["puzzle", "play", "majsoul"].includes(category) || !payload ||
          typeof payload !== "object" || Array.isArray(payload)) throw new Error("无效的牌谱条目");
      const res = await fetch("/api/paipu/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category, payload, source, pov_seat, starred, tags }),
      });
      if (!res.ok) throw new Error(await res.text());
      saved++;
    } catch (e) {
      console.error("Paipu import failed", e);
    }
  }
  const refreshed = await refreshPaipuLibrary();
  const failed = entries.length - saved;
  showToast("已导入 " + saved + " 份牌谱" + (failed ? "，失败 " + failed + " 份" : "")
    + (refreshed ? "" : "，列表刷新失败"));
}

async function applyImportedJson(data, targetTab = null) {
  if (data?.format === "konten-dojo-paipu-bundle" && Array.isArray(data.entries)) {
    return importPaipuBundle(data.entries);
  }
  if (!data || typeof data !== "object") throw new Error("无效的牌局 JSON 数据");

  // Replay-backed imports need a server decision prefix for public sampling.
  const rawOpts = data.schema === "konten-dojo-v3" && data.model === SATORI_MODEL_TAG
      && Array.isArray(data.satori_options) ? data.satori_options : [];
  const saved = rawOpts.length > 0 && rawOpts.every(o => Number.isFinite(o?.q)
    && o.q <= rawOpts[0].q && Number.isInteger(o.action_idx)
    && ((o.action_idx >= 0 && o.action_idx <= 45) || (o.action_idx >= 100 && o.action_idx <= 136)))
    && new Set(rawOpts.map(o => o.action_idx)).size === rawOpts.length;
  const replay = data.replay?.seed == null ? null : Object.fromEntries(
    ["seed", "game_mode", "difficulties", "auto_riichi_tsumogiri", "pov_seat", "init_state", "steps",
      "actual_idx", "actual_label"].filter(k => Object.hasOwn(data.replay, k)).map(k => [k, data.replay[k]]));
  if (!saved && !replay) throw new Error("这份存档缺少有效的 Satori 评分和回放数据，无法重新评估。");
  const resolvedTab = targetTab || (
    activeTab === "play"
      ? "play"
      : (activeTab === "puzzle" || saved ? "puzzle" : "play")
  );

  if (resolvedTab === "play") {
    if (replay) {
      await loadReplayIntoPlay(replay);
      return;
    }
    showToast("缺少回放种子，请在何切中导入");
    return;
  }

  // Target tab is "puzzle" (何切)
  stopRollout();
  if (activeTab !== "puzzle") switchTab("puzzle", false);
  syncCurrentPuzzleHistory();
  if (saved && !replay) {
    const board = _boardFromImportedJson(data);
    const letters = ["A", "B", "C", "D", "E", "F"];
    const ranked = [...rawOpts].sort((a,b) => b.q - a.q).map((o, idx) => {
      const actionIdx = o.action_idx;
      const intent = o.intent?.model_tag === SATORI_MODEL_TAG ? o.intent : null;
      return {
        action_idx: actionIdx,
        components: o.components,
        attribution_available: o.attribution_available,
        p_deal_in_now: o.p_deal_in_now,
        p_win: o.p_win,
        p_deal_in_round: o.p_deal_in_round,
        ev_rank: o.ev_rank,
        letter: o.letter || letters[idx] || String(idx + 1),
        label: o.label || "",
        pai: o.pai || null,
        consumed: o.consumed || [],
        mjai_type: o.mjai_type || (o.pai ? "dahai" : "none"),
        q: o.q,
        rel_prob: o.rel_prob,
        raw_prob: o.raw_prob,
        q_diff: o.q_diff,
        shanten: o.shanten ?? intent?.shanten,
        ukeire: o.ukeire ?? intent?.ukeire,
      };
    });
    const options = ranked.slice().sort((a, b) => String(a.letter).localeCompare(String(b.letter)));
    const stageKey = data.stage_key || (String(data.stage || "").includes("序") || String(data.stage || "").includes("前") ? "early" : (String(data.stage || "").includes("终") || String(data.stage || "").includes("后") ? "late" : "mid"));

    pzData = {
      _imported: true,
      level: pzLevel,
      _missingWinds: !data.round?.label || !data.players?.[0]?.wind,
      _missingScores: !data.players?.every?.(p => Number.isFinite(p.score)),
      _missingHonba: !Number.isInteger(data.round?.honba),
      _missingSticks: !Number.isInteger(data.round?.kyotaku),
      _missingTable: !Array.isArray(data.players) || data.players.length !== 4
        || data.players.some(p => !Array.isArray(p.discards) || !Array.isArray(p.melds))
        || !data.round?.dora_markers?.length,
      mode: "single",
      puzzle_id: null,
      stage: stageKey,
      stage_cn: data.stage || "复刻题",
      turn: (data.round && data.round.turn) || 0,
      num_choices: options.length,
      shanten: (data.self && data.self.shanten !== undefined) ? data.self.shanten : 0,
      waits: (data.self && data.self.waits) || [],
      at_furiten: !!(data.self && data.self.at_furiten),
      board,
      trigger_cue: data.trigger_cue,
      discard_previews: data.discard_previews,
      hidden_hands: data.hidden_hands || null,
      replay,
      options,
      ranked,
      model_tag: data.model,
      analysis: null,
    };
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();
    startRollout();
    showToast(`已导入何切：${board.round_label} 第 ${pzData.turn} 巡`);
    return;
  }

  const before = pzData;
  showToast("正在还原牌局，由 Satori 重新评分…");
  const res = await fetch("/api/import_as_puzzle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...replay, max_choices: pzNumChoices }),
  });
  if (!res.ok) throw new Error(await res.text());
  const next = checkedSatori(await res.json());
  if (pzData !== before) return;
  pzData = next;
  resetPuzzlePicks();
  pushPuzzleToHistory();
  renderPuzzle();
  startRollout();
  showToast(`Satori 已重评 ${pzData.board.round_label} 第 ${pzData.turn} 巡`);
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
    showToast("导入牌局失败：" + (e.message || e));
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
  if (libraryOpen) return;
  if (openPicker && e.key === "Escape") {
    openPicker.button.focus();
    closePicker();
    return;
  }
  if (e.target.closest?.(".tb-picker") && (e.key === " " || e.key === "Enter")) return;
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
  if (activeTab !== "puzzle" || !pzData || pzLoading || e.repeat) return;
  if (e.target.closest?.(".pz-diff-card")) return;
  const k = e.key.toUpperCase();
  if (!pzRevealed) {
    if (isFreePuzzle()) return;
    const map = { "1": "A", "2": "B", "3": "C", "4": "D", "5": "E", "6": "F", "A": "A", "B": "B", "C": "C", "D": "D", "E": "E", "F": "F" };
    if (map[k]) {
      e.preventDefault();
      answerPuzzle(map[k]);
    }
  } else if ((e.key === " " || e.key === "Enter") && !e.target.closest?.("#fabPuzzle button")) {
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
    showToast("已退出错题集，返回何切");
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
  const before = pzData;
  stopRollout();
  pzLoading = true;
  resetPuzzlePicks();
  renderMajsoulQueueBar();
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) { btn.textContent = "还原中…"; btn.disabled = true; }
  const optsEl = document.getElementById("pzOptions");
  if (optsEl) {
    optsEl.className = "pz-options";
    optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:12.5px;">正在还原牌谱并启动模拟…</span>`;
  }
  try {
    if (
      msPrewarmed &&
      msPrewarmed.jobId === msJob.job_id &&
      msPrewarmed.idx === idx &&
      msPrewarmed.numChoices === pzNumChoices
    ) {
      pzData = checkedSatori(msPrewarmed.data);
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
      const next = checkedSatori(await res.json());
      if (pzData !== before) return;
      pzData = next;
    }
    pushPuzzleToHistory();
    renderPuzzle();
    startRollout();
    prewarmNextMajsoulMistake(msJob.job_id, idx + 1, pzNumChoices);
  } catch (e) {
    console.error(e);
    showToast("局面还原失败：" + (e.message || e));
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
  stopRollout();
  clearBotTimer();
  const diffs = [
    document.getElementById("diff1").value || "konten",
    document.getElementById("diff2").value || "konten",
    document.getElementById("diff3").value || "konten",
  ];
  showToast(wallMode === "random" ? "正在以新牌山还原局面…" : "正在以原牌山还原局面…");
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
    gState = checkedSatori(await res.json());
    msPlayContext = gState.majsoul_meta || { job_id: jobId, item_index: itemIndex, wall_mode: wallMode };
    switchTab("play");
    renderMajsoulPlayBar();
    await afterStateUpdate();
    showToast(`已转入全局：${msPlayContext.label || ""} 第${msPlayContext.turn || "?"}巡（${wallMode === "random" ? "新牌山" : "原牌山"}）`);
  } catch (e) {
    console.error(e);
    showToast("转全局失败：" + (e.message || e));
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
  if (!e.target.closest(".tb-picker")) closePicker();
  if (!e.target.closest("#playCfgPop, #playCfgBtn")) document.getElementById("playCfgPop").classList.remove("show");
});

mountTableStage("playTableWrap", "");
mountTableStage("pzTableWrap", "pz");
initTableStageScaler();
initTileBack();
initSelectors();
initPickers();
updatePlayCfgSummary();
initHandHoverHighlight("humanHand", "playTableWrap");
initHandHoverHighlight("pzHumanHand", "pzTableWrap");
(async () => {
  const handled = await initMajsoulImportFromUrl();
  if (!handled) {
    fetchState();
    const params = new URLSearchParams(window.location.search);
    if (params.has("review")) return openPaipuReview(params.get("review"), params.get("seat"));
    initPuzzleRoom(params.get("level"), params.get("stage"));
    switchTab("puzzle");
  }
})();
