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
        if (sel.value === item.value) {
          if (sel.id === "pzChoiceSel" && pzStage === "call" && item.value === "2") setPuzzleChoices(2);
          return;
        }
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
  scheduleBotStep();
  if (libraryOpen) stopRollout();
  if (dockMode !== "puzzle") cancelPuzzleLesson();
  if (dockMode !== "puzzle" || pzData) setPuzzlePrefetch(dockMode === "puzzle" && !document.hidden);
  closePicker();
  document.getElementById("playCfgPop").classList.remove("show");

  const seg = document.getElementById("modeSeg");
  if (seg) {
    const idxMap = { play: "0", puzzle: "1", paipu: "2" };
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
  const shortMap = { konten_max: "魂天·极", konten: "魂天", saint: "雀圣", master: "雀豪", expert: "雀杰" };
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

const prefetchClient = globalThis.crypto?.randomUUID?.() || Date.now() + "-" + Math.random();
let prefetchTimer, prefetchKey;
function puzzlePrefetchTarget() {
  return "&stage=" + encodeURIComponent(pzStage) + "&level=" + encodeURIComponent(pzLevel)
    + "&num_choices=" + pzNumChoices;
}

function warmFirstPuzzle() {
  // One server-side generation only. Do not consume the question or start a heartbeat.
  fetch("/api/puzzle/prefetch?enabled=true&first_only=true" + puzzlePrefetchTarget(),
    {method:"POST"}).catch(() => {});
}

function setPuzzlePrefetch(enabled) {
  if (typeof document.hidden !== "boolean") return;
  enabled = enabled && !document.hidden;
  if (!enabled && prefetchKey === undefined) return;
  const target = puzzlePrefetchTarget();
  const key = enabled ? target : false;
  if (prefetchKey === key) return;
  clearTimeout(prefetchTimer);
  prefetchKey = key;
  if (enabled) prefetchTimer = setTimeout(() => {
    prefetchKey = null;
    setPuzzlePrefetch(activeTab === "puzzle" && !libraryOpen);
  }, 25000);
  fetch("/api/puzzle/prefetch?enabled=" + enabled + "&client_id=" + encodeURIComponent(prefetchClient) + target,
    {method:"POST",keepalive:true}).catch(() => {
      if (prefetchKey === key) prefetchKey = undefined;
    });
}
window.addEventListener("pagehide", () => { stopRollout(); setPuzzlePrefetch(false); });
window.addEventListener("pageshow", event => {
  if (event.persisted) setPuzzlePrefetch(activeTab === "puzzle" && !libraryOpen);
});
document.addEventListener?.("visibilitychange", () =>
  setPuzzlePrefetch(!document.hidden && activeTab === "puzzle" && !libraryOpen));

function switchTab(tab, autoload = true) {
  if (tab !== activeTab) {
    stopRollout();
    clearOpponentCues("pz");
    clearOpponentCues();
  }
  activeTab = tab;
  _applyDockModeUi(tab);
  let loading;
  if (tab === "puzzle") {
    renderPuzzleStats();
    if (autoload && !pzData && !pzLoading) loading = loadPuzzle();
    else if (autoload && !pzLoading && pzRevealed) renderPuzzleAnswer();
  } else if (tab === "play") {
    if (!gState && !busy) ensurePlayState();
    updatePlayCfgSummary();
  }
  requestAnimationFrame(rescaleAllTableStages);
  return loading;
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
      wait_options: meta.wait_options || [],
      no_yaku_waits: meta.no_yaku_waits || [],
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
    for (const o of pzData.options || []) letterByAction[actionKey(o)] = o.letter;
    const pickedBestObj = getPickedOptionObj();

    payload = _buildUnifiedBaseSnapshot(b, {
      source: "何切",
      exported_at: tsDisplay,
      model: pzData.model_tag,
      turn: pzData.turn,
      shanten: pzData.shanten,
      waits: pzData.waits,
      wait_options: pzData.wait_options,
      no_yaku_waits: pzData.no_yaku_waits,
      at_furiten: pzData.at_furiten,
      hidden_hands: pzData.hidden_hands,
      replay: pzData.replay,
    });
    payload.trigger_cue = pzData.trigger_cue;
    payload.discard_previews = pzData.discard_previews;
    payload.mode = pzData.mode || "single";
    payload.stage = pzData.stage === "all" ? "综合演练" : pzData.stage_cn;
    payload.lesson_topic = pzData.stage === "all" ? "all" : pzData.lesson_topic;
    payload.contrast_action_id = pzData.contrast_action_id;
    payload.stage_key = pzData.stage;
    payload.is_counter_intuitive = !!pzData.is_counter_intuitive;
    payload.n_rollouts = pzData.n_rollouts;
    const exportList = puzzleWeightedOptions(pzData, pickedBestObj);
    if (isFreePuzzle() && pickedBestObj && !letterByAction[actionKey(pickedBestObj)]) {
      letterByAction[actionKey(pickedBestObj)] = String.fromCharCode(64 + exportList.length);
    }
    payload.satori_options = exportList.map(item => {
      const an = pzData.analysis?.[actionKey(item)];
      const o = {
        letter: letterByAction[actionKey(item)] || null,
        action_idx: item.action_idx,
        ...teachingEvidence(item),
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
      ? { action_id: pickedBestObj.action_id, letter: letterByAction[actionKey(pickedBestObj)], label: pickedBestObj.label, is_best: puzzleGrade(pickedBestObj) === "ok" }
      : null;
    filename = `${tsFile}_${payload.stage || "何切"}_${b.round_label}_第${pzData.turn}巡.json`;
  } else {
    if (gState?.model_tag !== SATORI_MODEL_TAG) return null;
    const turnNum = gState.turn ?? 1;
    payload = _buildUnifiedBaseSnapshot(gState, {
      source: "全局",
      exported_at: tsDisplay,
      model: gState.model_tag,
      turn: turnNum,
      shanten: gState.shanten,
      waits: gState.waits,
      wait_options: gState.wait_options,
      no_yaku_waits: gState.no_yaku_waits,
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
  if (await importPlayState("/api/import_game", replayObj)) {
    showToast(toastMsg || `已进入全局：${gState.round_label}`);
  }
}

async function importPlayState(url, payload) {
  if (busy) throw new Error("操作处理中，请稍后重试");
  busy = true;
  try {
    stopRollout();
    clearBotTimer();
    const res = await fetch(url, playPost(payload));
    if (!res.ok) throw new Error(await res.text());
    if (!acceptPlayState(await res.json())) return false;
    msPlayContext = gState.majsoul_meta || null;
    switchTab("play");
    renderMajsoulPlayBar();
    return true;
  } finally {
    busy = false;
    if (gState) await afterStateUpdate();
  }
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
      if (!["puzzle", "play", "majsoul", "mistake_set"].includes(category) || !payload ||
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
  if (data?.kind === "mistake_set") {
    const {starred, tags, ...payload} = data;
    return importPaipuBundle([{category:"mistake_set", payload, starred, tags}]);
  }
  if (data?.format === "konten-dojo-paipu-bundle" && Array.isArray(data.entries)) {
    return importPaipuBundle(data.entries);
  }
  if (!data || typeof data !== "object") throw new Error("无效的牌局 JSON 数据");

  // Replay-backed imports need a server decision prefix for public sampling.
  const model = data.model_tag ?? data.model;
  const legacy = !model || ["Satori 2.0", "satori-2.0"].includes(model);
  const rawOpts = (data.schema === "konten-dojo-v3" || (legacy && data.schema === "konten-dojo-v2"))
      && (legacy || model === SATORI_MODEL_TAG)
      && Array.isArray(data.satori_options) ? data.satori_options : [];
  // Only use the archived Q ordering when the file lacks native placement values.
  const scoreKey = !legacy && rawOpts.every(o => Number.isFinite(o?.relative_pt)) ? "relative_pt" : "q";
  const saved = rawOpts.length > 0 && rawOpts.every(o => Number.isFinite(o?.[scoreKey])
    && (legacy || (Number.isInteger(o.action_id) && o.action_id >= 0 && o.action_id <= 681))
    && o[scoreKey] <= rawOpts[0][scoreKey] && Number.isInteger(o.action_idx)
    && ((o.action_idx >= 0 && o.action_idx <= 45 && (legacy || o.action_idx !== 37)) || (o.action_idx >= 100 && o.action_idx <= 136)))
    && new Set(rawOpts.map(o => legacy ? o.action_idx : actionKey(o))).size === rawOpts.length;
  const hasSteps = Array.isArray(data.replay?.steps) || (legacy && data.replay && !Object.hasOwn(data.replay, "steps"));
  const replay = data.replay?.seed == null || !hasSteps ? null : Object.fromEntries(
    ["seed", "game_mode", "difficulties", "auto_riichi_tsumogiri", "pov_seat", "init_state", "steps",
      "actual_idx", "actual_id", "actual_label"].filter(k => Object.hasOwn(data.replay, k)).map(k => [k, data.replay[k]]));
  if (replay) replay.steps ??= [];
  if (!saved && !replay) throw new Error(`这份存档缺少有效的 ${SATORI_DISPLAY_NAME} 评分和回放数据，无法重新评估。`);
  const resolvedTab = targetTab || (
    activeTab === "play"
      ? "play"
      : (activeTab === "puzzle" || saved ? "puzzle" : "play")
  );

  if (resolvedTab === "play") {
    if (replay) {
      await loadReplayIntoPlay(replay);
      if (legacy) showToast(`已还原旧版回放，使用 ${SATORI_DISPLAY_NAME} 评分`);
      return;
    }
    showToast("缺少回放种子，请在何切中导入");
    return;
  }

  // Target tab is "puzzle" (何切)
  stopRollout();
  if (msJob) exitMajsoulQueue(true);
  if (activeTab !== "puzzle") switchTab("puzzle", false);
  syncCurrentPuzzleHistory();
  if (saved && !replay) {
    const board = _boardFromImportedJson(data);
    const letters = ["A", "B", "C", "D", "E", "F"];
    const analysis = {};
    const ranked = [...rawOpts].sort((a,b) => b[scoreKey] - a[scoreKey]).map((o, idx) => {
      const actionIdx = o.action_idx;
      const key = legacy ? actionIdx : actionKey(o);
      const stored = data.analysis?.data ?? data.analysis;
      const intent = [o.intent, o.analysis, stored?.[key], data.intent?.[key]].find(a =>
        a && (a.model_tag ?? (a === stored?.[key] ? data.analysis?.model_tag : undefined)) === SATORI_MODEL_TAG
        && (a.action_idx == null || a.action_idx === actionIdx)
        && (a.action_id == null || a.action_id === o.action_id));
      if (intent) analysis[key] = {...intent, model_tag:SATORI_MODEL_TAG};
      return {
        action_idx: actionIdx,
        ...(legacy ? {} : teachingEvidence(o)),
        is_contrast: !legacy && Number.isInteger(data.contrast_action_id) && o.action_id === data.contrast_action_id,
        p_deal_in_now: o.p_deal_in_now,
        p_win: o.p_win,
        p_deal_in_round: o.p_deal_in_round,
        ev_rank: o.ev_rank,
        letter: o.letter || letters[idx] || String(idx + 1),
        label: o.label || "",
        pai: o.pai || null,
        tsumogiri: o.tsumogiri,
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
    markDiscardOrigins(ranked);
    const options = ranked.slice().sort((a, b) => String(a.letter).localeCompare(String(b.letter)));
    const stageKey = normalizePuzzleStage(data.stage_key || (String(data.stage || "").includes("序") || String(data.stage || "").includes("前") ? "early" : (String(data.stage || "").includes("终") || String(data.stage || "").includes("后") ? "late" : "mid")));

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
      stage_cn: PZ_TOPICS[stageKey],
      is_counter_intuitive: data.is_counter_intuitive === true,
      lesson_topic: stageKey,
      contrast_action_id: ranked.find(o => o.is_contrast)?.action_id,
      turn: (data.round && data.round.turn) || 0,
      num_choices: options.length,
      shanten: (data.self && data.self.shanten !== undefined) ? data.self.shanten : 0,
      waits: data.self?.waits || [],
      wait_options: data.self?.wait_options || [],
      no_yaku_waits: data.self?.no_yaku_waits || [],
      at_furiten: !!(data.self && data.self.at_furiten),
      board,
      trigger_cue: data.trigger_cue,
      discard_previews: data.discard_previews,
      hidden_hands: data.hidden_hands || null,
      replay,
      options,
      ranked,
      model_tag: model || "satori-2.0",
      analysis: Object.keys(analysis).length ? analysis : null,
      n_rollouts: data.n_rollouts ?? data.analysis?.n ?? analysis[actionKey(ranked[0])]?.n_rollouts,
    };
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();

    showToast(legacy ? "旧版评分 · 只读查看" : `已导入何切：${board.round_label} 第 ${pzData.turn} 巡`);
    return;
  }

  const before = pzData;
  showToast(legacy ? `正在还原旧版回放，由 ${SATORI_DISPLAY_NAME} 重新评分…` : `正在还原牌局，由 ${SATORI_DISPLAY_NAME} 重新评分…`);
  const res = await fetch("/api/import_as_puzzle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...replay, max_choices: pzNumChoices }),
  });
  if (!res.ok) throw new Error(await res.text());
  const next = checkedSatori(await res.json());
  if (pzData !== before) return;
  if (data.stage_key === "all") {
    next.stage = next.lesson_topic = "all";
    next.stage_cn = "综合演练";
    next.contrast_action_id = next.ranked[1]?.action_id;
    next.ranked.forEach((o, i) => { o.is_contrast = i === 1; });
  }
  pzData = next;
  resetPuzzlePicks();
  pushPuzzleToHistory();
  renderPuzzle();

  showToast(`${SATORI_DISPLAY_NAME} 已重评 ${pzData.board.round_label} 第 ${pzData.turn} 巡`);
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
let msJobIdx = -1;
let msPendingIdx = null;
let msPlayContext = null;
let msPrewarmed = null; // { jobId, idx, numChoices, promise }

function prewarmNextMajsoulMistake(jobId, nextIdx, numChoices) {
  if (activeTab !== "puzzle" || libraryOpen || document.hidden) return;
  if (!msJob || msJob.job_id !== jobId || nextIdx >= msJob.items.length) return;
  if (msPrewarmed && msPrewarmed.jobId === jobId && msPrewarmed.idx === nextIdx && msPrewarmed.numChoices === numChoices) return;
  const pending = msPrewarmed = {jobId, idx:nextIdx, numChoices};
  pending.promise = fetch("/api/majsoul_load_turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      job_id: jobId,
      item_index: nextIdx,
      target_mode: "puzzle",
      wall_mode: msJob.wall_mode || "original",
      num_choices: numChoices,
    }),
  })
    .then(r => (r.ok ? r.json() : null))
    .catch(() => null);
}

function hasMistakeSet() {
  return msJob?.items?.length > 1;
}

function renderMajsoulQueueBar() {
  const save = document.getElementById("pzSaveBtn");
  if (save) {
    save.textContent = hasMistakeSet() ? "保存错题集" : "保存牌谱";
    save.title = hasMistakeSet() ? "保存整套错题到本地牌谱" : "保存本题到本地牌谱";
  }
  const bar = document.getElementById("msQueueBar");
  if (!bar) return;
  if (!msJob || !msJob.items || !msJob.items.length) {
    bar.style.display = "none";
    bar.innerHTML = "";
    return;
  }
  const it = msJob.items[msJobIdx] || {};
  const total = msJob.items.length;
  const source = msJob.source === "tenhou" ? "天凤" : msJob.source === "dojo" ? "全局" : "雀魂";
  const mode = total > 1 ? `错题 ${msJobIdx + 1}/${total}` : "复刻";
  const tag = evidenceText(`${source}${mode} · ${it.label || ""} 第${it.turn || "?"}巡`);
  bar.style.display = "flex";
  bar.innerHTML = `
    <span class="ms-queue-title" title="${tag}">${tag}</span>
    <span class="ms-queue-btns">
      ${total > 1 ? `<button class="ms-q-btn" onclick="saveCurrentToLibrary(true)" ${pzLoading || msJobIdx < 0 ? "disabled" : ""}>存本题</button>` : ""}
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx - 1})" ${msJobIdx <= 0 || pzLoading ? "disabled" : ""}>◀</button>` : ""}
      ${total > 1 ? `<button class="ms-q-btn" onclick="loadMajsoulMistakeItem(${msJobIdx + 1})" ${msJobIdx >= total - 1 || pzLoading ? "disabled" : ""}>▶</button>` : ""}
      <button class="ms-q-btn" onclick="exitMajsoulQueue()">退出</button>
    </span>`;
}

function exitMajsoulQueue(silent = false) {
  if (msJob) cancelPuzzleRequest();
  msPendingIdx = null;
  msPrewarmed = null;
  msJob = null;
  msJobIdx = -1;
  renderMajsoulQueueBar();
  if (!silent) {
    showToast("已退出错题集，返回何切");
    loadPuzzle(true);
  }
}

function wallLabel(meta) {
  if (meta?.wall_mode === "random") return "随机新牌山";
  return meta?.wall_provenance === "original" ? "原牌山" : "重构牌山";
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
  const modeTag = wallLabel(m);
  const source = {tenhou:"天凤", dojo:"道场", majsoul:"雀魂"}[m.source] || "牌谱";
  bar.style.display = "inline-flex";
  bar.innerHTML = `
    <span>${source} · ${m.label || ""} 第${m.turn || "?"}巡（${modeTag}）</span>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('original')">${wallLabel({...m, wall_mode:"original"})}</button>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('random')" title="洗混剩余未知牌山从本巡重打">新牌山</button>
  `;
}

function clearMajsoulPlayBar() {
  msPlayContext = null;
  renderMajsoulPlayBar();
}

async function loadMajsoulMistakeItem(idx) {
  if (!msJob || !msJob.items || idx < 0 || idx >= msJob.items.length || pzLoading) return;
  const token = beginPuzzleRequest();
  const before = pzData;
  stopRollout();
  msPendingIdx = idx;
  renderMajsoulQueueBar();
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) { btn.textContent = "还原中…"; btn.disabled = true; }
  try {
    if (
      msPrewarmed &&
      msPrewarmed.jobId === msJob.job_id &&
      msPrewarmed.idx === idx &&
      msPrewarmed.numChoices === pzNumChoices
    ) {
      const data = await msPrewarmed.promise;
      if (token !== puzzleRequest || pzData !== before) return;
      msPrewarmed = null;
      if (data) pzData = checkedSatori(data);
    }
    if (pzData === before) {
      const res = await fetch("/api/majsoul_load_turn", {
        method: "POST",
        signal: puzzleAbortController?.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: msJob.job_id,
          item_index: idx,
          target_mode: "puzzle",
          wall_mode: msJob.wall_mode || "original",
          num_choices: pzNumChoices,
        }),
      });
      if (!res.ok) throw new Error(await res.text());
      const next = checkedSatori(await res.json());
      if (token !== puzzleRequest || pzData !== before) return;
      pzData = next;
    }
    msJobIdx = idx;
    resetPuzzlePicks();
    pushPuzzleToHistory();
    renderPuzzle();

    prewarmNextMajsoulMistake(msJob.job_id, idx + 1, pzNumChoices);
  } catch (e) {
    if (token !== puzzleRequest) return;
    console.error(e);
    showToast("局面还原失败：" + (e.message || e));
  } finally {
    if (token !== puzzleRequest) return;
    puzzleAbortController = null;
    msPendingIdx = null;
    pzLoading = false;
    const prev = document.getElementById('prevPzBtn');
    if (prev) prev.disabled = pzHistIdx <= 0;
    if (btn) {
      btn.textContent = (msJob && msJobIdx + 1 < msJob.items.length) ? "下一错题 →" : "下一题 →";
      btn.disabled = false;
    }
    renderMajsoulQueueBar();
  }
}

async function loadMajsoulPlayTurn(jobId, itemIndex, wallMode = "original") {
  try {
    const difficulties = [1, 2, 3].map(i => document.getElementById("diff" + i).value || "saint");
    if (await importPlayState("/api/majsoul_load_turn", {
      job_id: jobId, item_index: itemIndex, target_mode: "play", wall_mode: wallMode, difficulties,
    })) {
      showToast(`已转入全局：${msPlayContext?.label || ""}（${wallLabel(msPlayContext)}）`);
    }
  } catch (e) {
    console.error(e);
    showToast("转全局失败：" + (e.message || e));
  }
}

function reloadMajsoulPlayTurn(wallMode) {
  if (!msPlayContext) return;
  loadMajsoulPlayTurn(msPlayContext.job_id, msPlayContext.item_index || 0, wallMode);
}

async function startMajsoulMistakeJob(job, itemIndex = 0) {
  cancelPuzzleRequest();
  msPrewarmed = null;
  msJobIdx = -1;
  msJob = job;
  activeTab = "puzzle";
  _applyDockModeUi("puzzle");
  renderPuzzleStats();
  requestAnimationFrame(rescaleAllTableStages);
  await loadMajsoulMistakeItem(itemIndex);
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

function initUpdatePanel() {
  const element = id => document.getElementById(id);
  const badge = element("brandVer");
  const panel = element("updatePanel");
  const check = element("checkUpdate");
  let status = {};
  let model = SATORI_DISPLAY_NAME;
  let manual = false;
  const version = () => badge.textContent + " · " + model;

  function renderStatus(data) {
    status = data || {};
    const label = ({
      up_to_date:"已是最新", updated:"已更新", update_available:"有可用更新",
      error:"更新失败", offline:"离线", skipped:"已跳过检查",
    })[status.state] || "尚未检查";
    badge.dataset.state = status.state || "";
    badge.title = "版本与更新 · " + label;
    element("updateVersion").textContent = version();
    element("updateState").textContent = label;
    element("updateMessage").textContent = status.message || "";
  }

  function toggle(open) {
    panel.hidden = !open;
    badge.setAttribute("aria-expanded", String(open));
    if (open) {
      const rect = badge.getBoundingClientRect();
      panel.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - panel.offsetWidth - 8)) + "px";
      panel.style.top = Math.max(8, Math.min(rect.bottom + 8, window.innerHeight - panel.offsetHeight - 8)) + "px";
      element("updateVersion").textContent = version();
      check.focus();
    }
  }
  badge.onclick = () => toggle(panel.hidden);
  badge.onkeydown = e => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      badge.click();
    }
  };
  document.addEventListener("click", e => {
    if (!panel.hidden && !e.target.closest("#brandVer, #updatePanel")) toggle(false);
  });
  document.addEventListener("keydown", e => {
    if (!panel.hidden && e.key === "Escape") {
      toggle(false);
      badge.focus();
    }
  });
  window.addEventListener("resize", () => toggle(false));

  check.onclick = async () => {
    manual = true;
    check.disabled = true;
    check.textContent = "检查中…";
    try {
      const response = await fetch("/api/check_update", {method:"POST"});
      if (!response.ok) throw new Error("HTTP " + response.status);
      renderStatus(await response.json());
    } catch (err) {
      renderStatus({state:"error", message:"无法检查更新，请确认道场正在运行", detail:String(err)});
    } finally {
      check.disabled = false;
      check.textContent = "检查更新";
    }
  };
  element("copyDiagnostics").onclick = async () => {
    const info = [version(), status.state || "尚未检查", status.message, status.detail,
      status.remote_version, status.source, status.checked_at].filter(Boolean).join("\n");
    try {
      await navigator.clipboard.writeText(info);
      showToast("诊断信息已复制");
    } catch {
      showToast("复制失败，请允许浏览器访问剪贴板");
    }
  };
  renderStatus({});
  return fetch("/api/health").then(response => {
    if (!response.ok) throw new Error("HTTP " + response.status);
    return response.json();
  }).then(health => {
    model = health.model_display_name || model;
    if (health.version) setBrandVersion(health.version);
    renderStatus(manual ? status : health.update_status);
  }).catch(err => {
    if (!manual) renderStatus({state:"error", message:"无法读取更新状态", detail:String(err)});
  });
}

mountTableStage("playTableWrap", "");
initUpdatePanel();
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
    const params = new URLSearchParams(window.location.search);
    initPuzzleRoom(params.get("level"), params.get("stage"), params.get("num_choices"));
    if (params.has("review")) {
      return openPaipuReview(params.get("review"), params.get("seat"));
    }
    if (["level", "stage", "num_choices"].some(key => params.has(key))) {
      return switchTab("puzzle");
    }
    switchTab("play");
    warmFirstPuzzle();
  }
})();
