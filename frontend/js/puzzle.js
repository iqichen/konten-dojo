let pzStage = "all";
let pzLevel = "gold";
const PZ_TOPICS = {
  all:"综合演练", efficiency:"牌理手筋", speed_value:"速攻打点", call:"副露抉择",
  riichi:"立直决断", push_fold:"押引攻防", defense:"弃和避铳", placement:"终局顺位",
};
const PZ_ALIASES = {
  basic_eff:"efficiency", shape_value:"speed_value", safe_fold:"defense", all_last:"placement",
  counter_intuitive:"all", counterintuitive:"all", genbutsu:"defense", no_genbutsu:"defense",
  calls:"call", oras:"placement", early:"efficiency", mid:"all", late:"defense",
};
const PZ_FILTER_KEY = "konten_dojo_pz_filters_v1";
let pzPreferredChoices = 4;
let pzNumChoices = 4;

function normalizePuzzleStage(stage) {
  if (Object.hasOwn(PZ_ALIASES, stage)) return PZ_ALIASES[stage];
  return Object.hasOwn(PZ_TOPICS, stage) ? stage : "all";
}

function syncPuzzleRoom(level, stage, preferred = pzPreferredChoices) {
  pzLevel = ["silver","gold","jade","throne"].includes(level) ? level : "gold";
  pzStage = normalizePuzzleStage(stage);
  pzPreferredChoices = [0,2,4].includes(preferred) ? preferred : 4;
  pzNumChoices = pzStage === "call" && pzPreferredChoices === 4 ? 2 : pzPreferredChoices;
  document.getElementById("pzLevelSel").value = pzLevel;
  const sel = document.getElementById("pzStageSel");
  sel.replaceChildren(...Object.entries(PZ_TOPICS).map(([key, text]) => new Option(text, key)));
  sel.value = pzStage;
  document.getElementById("pzChoiceSel").value = String(pzNumChoices);
  try {
    localStorage.setItem(PZ_FILTER_KEY, JSON.stringify({
      level:pzLevel, num_choices:pzPreferredChoices,
    }));
  } catch {}
}

function initPuzzleRoom(level, stage, count) {
  let saved = {};
  try {
    saved = JSON.parse(localStorage.getItem(PZ_FILTER_KEY)) || {};
    level ||= saved.level || localStorage.getItem("level");
    count ??= saved.num_choices ?? saved.count ?? localStorage.getItem("num_choices");
  } catch {}
  const aliases = {guided:"silver", standard:"gold", challenge:"jade"};
  if (Object.hasOwn(aliases, level)) level = aliases[level];
  syncPuzzleRoom(level, stage || "all", Number(count ?? 4));
}
let pzData = null;
let pzBestPick = null;      // letter ("A"~"D") in choice mode, or action_id (number) in free mode
let pzRevealed = false;
let pzShowHiddenHands = false;
let pzLoading = false;
let puzzleRequest = 0;
let puzzleAbortController = null;

function beginPuzzleRequest() {
  pzLoading = true;
  puzzleAbortController = globalThis.AbortController && new AbortController();
  return ++puzzleRequest;
}

function cancelPuzzleRequest() {
  ++puzzleRequest;
  puzzleAbortController?.abort();
  puzzleAbortController = null;
  if (!pzLoading) return;
  pzLoading = false;
  const prev = document.getElementById("prevPzBtn");
  if (prev) prev.disabled = pzHistIdx <= 0;
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) {
    btn.disabled = false;
    btn.textContent = "下一题 →";
  }
}
const PZ_HISTORY_MAX = 20;
let pzHistory = [];
let pzHistIdx = -1;
const PZ_STATS_KEY = `konten_dojo_pz_stats_${SATORI_MODEL_TAG}_v1`;
const recentGrades = loadRecentGrades();

function loadRecentGrades() {
  try {
    const saved = JSON.parse(localStorage.getItem(PZ_STATS_KEY));
    if (saved?.model_tag === SATORI_MODEL_TAG && Array.isArray(saved.history)) {
      return saved.history.filter(r => r?.model_tag === SATORI_MODEL_TAG &&
        ["ok", "mid", "bad"].includes(r.grade)).slice(-10).map(r => r.grade);
    }
  } catch (e) {
    console.warn("loadRecentGrades failed:", e);
  }
  return [];
}

function isFreePuzzle() {
  return !!(pzData && pzData.mode === "free");
}

function resetPuzzlePicks() {
  cancelPuzzleLesson();
  pzBestPick = null;
  pzRevealed = false;
  pzShowHiddenHands = false;
}

function togglePuzzleHiddenHands() {
  if (!pzData || !pzData.hidden_hands) return;
  pzShowHiddenHands = !pzShowHiddenHands;
  renderPuzzle();
}

function setPuzzleLevel(level) {
  syncPuzzleRoom(level, pzStage);
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
}

function setPuzzleStage(st) {
  syncPuzzleRoom(pzLevel, st);
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
}

function setPuzzleChoices(n) {
  const previous = pzNumChoices;
  syncPuzzleRoom(pzLevel, pzStage, n);
  if (previous === pzNumChoices && !msJob) return;
  if (msJob) {
    const idx = msPendingIdx ?? msJobIdx;
    if (pzLoading) cancelPuzzleRequest();
    loadMajsoulMistakeItem(idx);
    return;
  }
  loadPuzzle(true);
}

// Only completed pairs live in history. Switching back can restart a stale request.
let lessonRequest = null;
function cancelPuzzleLesson() {
  lessonRequest?.controller?.abort();
  lessonRequest = null;
}

async function loadPuzzleLessonEvidence(target, pick) {
  if (target._missingTable || !pick) return;
  const ai = target.ranked[0];
  const other = comparisonMove(target, pick);
  const key = lessonKey(target, pick);
  if (lessonRequest?.target === target && lessonRequest.key === key) return;
  cancelPuzzleLesson();
  if (!other || target._evidence?.[key]) return;
  const pair = [ai, other];
  const call = pair.some(o => ["chi", "pon", "daiminkan"].includes(o.mjai_type))
    && pair.every(o => ["chi", "pon", "daiminkan", "none", "pass"].includes(o.mjai_type));
  if (!call && !pair.every(o => o.pai && ["dahai", "reach"].includes(o.mjai_type))) return;
  target._evidence ??= {};
  if (!call && ai.pai === other.pai && ai.mjai_type === other.mjai_type) {
    target._evidence[key] = {explanation:{summary:"手切与摸切留下的牌形相同，但会给对手不同的读牌线索。"}};
    return;
  }
  const token = lessonRequest = {target, key, controller:globalThis.AbortController && new AbortController()};
  const {human_hand, discards, melds, dora_markers, riichi_declared, round_label, seat_winds} = target.board;
  const board = {
    human_hand, discards, melds, dora_markers, riichi_declared, round_label,
    seat_winds: target._missingWinds ? undefined : seat_winds, oya: target.board.oya,
    scores: target._missingScores ? undefined : target.board.scores, live_left: target.board.live_left,
    kyotaku: target._missingSticks ? undefined : target.board.kyotaku,
    honba: target._missingHonba ? undefined : target.board.honba, reach_offsets: target.board.reach_offsets,
  };
  const action = ({action_id, mjai_type, pai, consumed}) => ({action_id, mjai_type, pai, consumed});
  const evidence = target.model_tag === SATORI_MODEL_TAG && pair.every(o => o.radar_v === 3)
    ? pair.map(teachingEvidence) : undefined;
  const request = call ? {
    board: {...board, last_tile:target.board.last_tile, last_actor:target.board.last_actor},
    first: action(ai), other: action(other),
    model_tag: target.model_tag,
    evidence: evidence?.map((row, i) => ({...row, ...action(pair[i])})),
    picked_action_id: pick.action_id,
    selection: actionKey(pick) === actionKey(ai) ? "first" : actionKey(pick) === actionKey(other) ? "other" : "outside",
  } : {
    board, draws: [], ai_pai: ai.pai, user_pai: other.pai,
    model_tag: target.model_tag,
    evidence,
    ai_reach: ai.mjai_type === "reach", user_reach: other.mjai_type === "reach",
  };
  let result;
  try {
    const res = await fetch(call ? "/api/puzzle_explain_call" : "/api/puzzle_explain_diff", {
      signal: token.controller?.signal,
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(request),
    });
    if (!res.ok) throw new Error(String(res.status));
    result = await res.json();
  } catch {
    result = {error:true};
  }
  if (lessonRequest !== token) return;
  lessonRequest = null;
  if (pzData !== target || !pzRevealed || lessonKey(target, getPickedOptionObj()) !== key) return;
  target._evidence[key] = result;
  renderPuzzleAnswer();
}

let rollout = null;

async function rolloutPost(path, body) {
  const res = await fetch("/api/puzzle_" + path, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
    keepalive: path === "cancel_analysis",
  });
  const data = await res.json();
  if (!res.ok || !data.job_id) throw new Error(data.detail || "无法启动模拟");
  return data.job_id;
}

function stopRollout(failed = false) {
  const job = rollout;
  if (!job) return;
  rollout = null;
  job.controller?.abort();
  clearTimeout(job.timer);
  job.wake?.();
  // The start may still be in flight. Cancel its own ID even after navigation.
  const cancel = job_id => rolloutPost("cancel_analysis", {job_id});
  (job.job_id ? cancel(job.job_id) : job.id.then(cancel)).catch(() => {});
  job.target.analysis_status = failed ? "error" : job.target.analysis ? "ready" : "cancelled";
  if (job.target.live) drawLiveCard();
}

function pickedAlternative() {
  return actionKey(comparisonMove(pzData, getPickedOptionObj()));
}

function launchRollout(target, other) {
  if (other == null || rollout || !target.puzzle_id) return;
  const move = (target.all_legal || target.ranked).find(o => actionKey(o) === other);
  if (!move || rolloutResult(target, [target.ranked[0], move])?.n === 500) return;
  const id = rolloutPost("public_rollout", {puzzle_id:target.puzzle_id, n:500,
    ...(move.action_id != null ? {other_id:move.action_id} : {other_idx:other})});
  target.simulatedPair = [target.ranked[0], move].map(puzzleActionName).join(" vs ");
  rollout = {target, other, id, controller:globalThis.AbortController && new AbortController()};
  watchRollout(rollout);
}

function saveRolloutResult(target, other, data) {
  // Keep each paired baseline and its uncertainty together. The flat
  // action map remains available to option rendering and JSON export.
  const first = target.ranked[0];
  const rows = [data.data?.[actionKey(first)], data.data?.[other]];
  if (!target.rolloutPairs) {
    const pairs = {};
    // Snapshot any results loaded from a legacy flat analysis before
    // replacing the baseline with the new pair's sample.
    if (target.analysis) {
      for (const move of target.all_legal || target.ranked) {
        if (actionKey(move) === actionKey(first)) continue;
        const old = rolloutResult(target, [first, move]);
        if (old) pairs[actionKey(move)] = old;
      }
    }
    target.rolloutPairs = pairs;
  }
  const result = {rows, n:data.n, rollout_report:data.report,
    rollout_status:data.truncated ? "truncated" : data.insufficient_samples ? "insufficient_samples"
      : data.uncertain ? "uncertain" : data.uncertainty ?? data.comparison};
  if (rows.every(Boolean)) target.rolloutPairs[other] = result;
  target.analysis = {...target.analysis, ...data.data};
  target.rollout_report = result.rollout_report;
  target.rollout_status = result.rollout_status;
  target.n_rollouts = result.n;
  target.analysis_status = "ready";
}

async function watchRollout(job) {
  const {target} = job;
  const current = () => rollout === job && target === (target.live ? liveCard : pzData);
  const refresh = () => {
    if (target.live) drawLiveCard();
    else if (pzRevealed) renderPuzzleAnswer();
  };
  target.analysis_status = "computing";
  target.analysis_completed = 0;
  try {
    const job_id = await job.id;
    if (!current()) return;
    job.job_id = job_id;
    while (current()) {
      const res = await fetch("/api/puzzle_analysis/" + encodeURIComponent(job_id),
        job.controller && {signal:job.controller.signal});
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || data.job_id !== job_id) throw new Error("模拟任务不匹配");
      if (data.status === "computing") {
        target.analysis_completed = rolloutProgress(data.completed);
        if (target.live || pzRevealed) {
          const panel = target.live ? "#playCoach" : "#pzAnswerPanel";
          const card = document.querySelector(panel + " .pz-validation");
          const status = card?.querySelector("[role=status]");
          const fill = card?.querySelector(".pz-sim-progress-fill");
          if (status) status.textContent = target.analysis_completed + " / 500";
          if (fill) fill.style.width = target.analysis_completed / 5 + "%";
        }
        await new Promise(resolve => {
          job.wake = resolve;
          job.timer = setTimeout(resolve, 500);
        });
        job.wake = null;
        continue;
      }
      if (data.status !== "ready") throw new Error(data.detail || "模拟已失效");
      saveRolloutResult(target, job.other, data);
      refresh();
      rollout = null;
      return;
    }
  } catch (err) {
    if (!current()) return;
    console.error(err);
    if (target.analysis_status === "ready") {
      rollout = null;
      showToast("推演结果显示失败：" + err.message);
      return;
    }
    showToast(err.message);
    stopRollout(true);
    if (!target.live) refresh();
  }
}

function triggerDeepRollout(live = false) {
  if (live) {
    if (libraryOpen || activeTab !== "play" || !liveCard?.puzzle_id) return;
    if (rollout?.target === liveCard) return stopRollout();
    if (busy && !gState?.waiting_for_bots) return;
    launchRollout(liveCard, actionKey(liveCard.ranked[1]));
    drawLiveCard();
    return;
  }
  if (!pzRevealed || pzLoading || libraryOpen || activeTab !== "puzzle" || !pzData) return;
  if (rollout?.target === pzData) stopRollout();
  else launchRollout(pzData, pickedAlternative());
  renderPuzzleAnswer();
}

function syncCurrentPuzzleHistory() {
  if (pzHistIdx >= 0 && pzHistIdx < pzHistory.length && pzData) {
    pzHistory[pzHistIdx] = {
      data: pzData,
      filters: pzHistory[pzHistIdx].filters,
      bestPick: pzBestPick,
      revealed: pzRevealed,
    };
  }
}

function pushPuzzleToHistory() {
  if (!pzData) return;
  if (pzHistIdx < pzHistory.length - 1) {
    pzHistory = pzHistory.slice(0, pzHistIdx + 1);
  }
  pzHistory.push({
    data: pzData,
    filters: {stage:pzStage, level:pzLevel, count:pzPreferredChoices},
    bestPick: pzBestPick,
    revealed: pzRevealed,
  });
  if (pzHistory.length > PZ_HISTORY_MAX) {
    pzHistory.shift();
  }
  pzHistIdx = pzHistory.length - 1;
}

function restorePuzzleFromHistory(idx) {
  if (idx < 0 || idx >= pzHistory.length) return;
  stopRollout();
  cancelPuzzleLesson();
  pzHistIdx = idx;
  const entry = pzHistory[idx];
  clearOpponentCues("pz");
  lastRenderedPuzzle = pzData = entry.data;
  if (msJob) {
    const meta = pzData.majsoul_meta;
    if (meta?.job_id === msJob.job_id) msJobIdx = meta.item_index;
    else exitMajsoulQueue(true);
  }
  syncPuzzleRoom(entry.filters.level, entry.filters.stage, entry.filters.count);
  setPuzzlePrefetch(activeTab === "puzzle" && !libraryOpen);
  renderPuzzleStats();
  pzBestPick = entry.bestPick;
  pzRevealed = entry.revealed;
  pzShowHiddenHands = false;

  renderPuzzle();
}

function prevPuzzle() {
  if (pzLoading || pzHistIdx <= 0) return;
  syncCurrentPuzzleHistory();
  restorePuzzleFromHistory(pzHistIdx - 1);
}

async function loadPuzzle(forceNew = false) {
  if (pzLoading) {
    if (!forceNew) return;
    cancelPuzzleRequest();
  }
  if (msJob && !forceNew) {
    if (msJobIdx + 1 < msJob.items.length) {
      await loadMajsoulMistakeItem(msJobIdx + 1);
      return;
    }
    showToast("本场雀魂错题已全部完成，已切回常规何切");
    exitMajsoulQueue(true);
  }
  syncCurrentPuzzleHistory();
  if (!forceNew && pzHistIdx >= 0 && pzHistIdx < pzHistory.length - 1) {
    restorePuzzleFromHistory(pzHistIdx + 1);
    return;
  }
  stopRollout();
  clearOpponentCues("pz");
  const token = beginPuzzleRequest();
  const prior = pzHistory[pzHistIdx];
  const before = pzData;
  // Keep the last answer intact if another filter change syncs history again.
  cancelPuzzleLesson();
  bindPuzzleHandFocus.cleanup?.();
  const btn = document.getElementById("genPuzzleBtn");
  btn.textContent = "生成中…";
  btn.disabled = true;
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = true;
  const optsEl = document.getElementById("pzOptions");
  optsEl.className = "pz-options";
  optsEl.innerHTML = "";
  document.getElementById("pzAnswerPanel").textContent = {
    silver:"正在挑选思路清晰的局面…",
    gold:"正在挑选实战局面…",
    jade:"正在挑选需要权衡攻守的局面…",
    throne:"正在挑选需要细看取舍的局面…",
  }[pzLevel];
  document.getElementById("pzCardTitle").textContent = "准备下一题";
  try {
    const res = await fetch("/api/puzzle", {
      method: "POST",
      signal: puzzleAbortController?.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage: pzStage, num_choices: pzNumChoices, level: pzLevel }),
    });
    if (!res.ok) throw new Error(await res.text());
    const next = checkedSatori(await res.json());
    if (token !== puzzleRequest || pzData !== before) return;
    resetPuzzlePicks();
    pzData = next;
    setPuzzlePrefetch(activeTab === 'puzzle' && !libraryOpen && !document.hidden);
    pushPuzzleToHistory();
    renderPuzzle();

  } catch (e) {
    if (e?.name === "AbortError" || token !== puzzleRequest || pzData !== before) return;
    console.error(e);
    if (prior) {
      restorePuzzleFromHistory(pzHistIdx);
      showToast("暂时没能生成新题，已回到上一题。");
    } else {
      document.getElementById("pzAnswerPanel").textContent = "出题失败，请点「下一题」重试。";
    }
  } finally {
    if (token !== puzzleRequest) return;
    puzzleAbortController = null;
    pzLoading = false;
    btn.textContent = "下一题 →";
    btn.disabled = false;
    if (prevBtn) prevBtn.disabled = pzHistIdx <= 0;
  }
}

function puzzleGradeLabel(verdict) {
  return {ok: "妙手", mid: "本手", bad: "恶手"}[verdict] || "—";
}

function renderPuzzleStats() {
  renderRecentPipsPill("pzStatsPill", recentGrades);
}

function getPickedOptionObj() {
  if (!pzData || pzBestPick === null) return null;
  if (isFreePuzzle()) {
    const pool = pzData.all_legal || pzData.ranked || [];
    return pool.find(o => actionKey(o) === pzBestPick) || null;
  }
  return (pzData.options || []).find(o => o.letter === pzBestPick) || null;
}

let lastRenderedPuzzle = null;

function pulsePuzzleTrigger(cue, board) {
  if (!cue || ![1,2,3].includes(cue.seat) || !Number.isInteger(cue.index) || cue.index < 0) return;
  const {kind, seat, index, added_idx} = cue;
  if (kind === "chankan") {
    const meld = board.melds[seat][index];
    if (meld?.type === "kakan" && Number.isInteger(added_idx) && meld.added_idx === added_idx)
      pulseTableTile(`#pzMelds${seat} > :nth-child(${index + 1}) .kan-added`, "pz");
  } else if (["call","ron","riichi"].includes(kind) && board.discards[seat][index]) {
    const row = Math.min(2, Math.floor(index / 6));
    pulseTableTile(`#pzRiver${seat} > :nth-child(${row + 1}) > :nth-child(${index - row * 6 + 1})`, "pz");
  }
}

function orderedPuzzleOptions(target) {
  return [...(target.options || [])].sort((a, b) => String(a.letter).localeCompare(String(b.letter)));
}

function renderPuzzle() {
  if (!pzData) return;
  const count = pzData._imported && [2, 4].includes(pzData.num_choices) ? pzData.num_choices : pzNumChoices;
  document.getElementById("pzChoiceSel").value = String(count);
  const b = {...pzData.board, table_danger:pzData.table_danger,
    wait_options:pzData.wait_options, no_yaku_waits:pzData.no_yaku_waits};
  const dt = b.dora_tiles;
  const freeMode = isFreePuzzle();

  // API order is the answer key. Present buttons in hand/letter order.
  const offered = orderedPuzzleOptions(pzData);
  const allPool = freeMode ? (pzData.all_legal || offered) : offered;
  const pzCanWin = allPool.some(o => o.mjai_type === "hora");
  const revealHands = (pzShowHiddenHands && pzData.hidden_hands) ? pzData.hidden_hands : null;
  renderSharedTable("pz", b, pzData.shanten, pzData.waits, pzData.at_furiten, pzCanWin, revealHands);

  const pickedObj = pzRevealed ? getPickedOptionObj() : null;

  if (lastRenderedPuzzle !== pzData) {
    clearOpponentCues("pz");
    lastRenderedPuzzle = pzData;
    if (!pzRevealed) pulsePuzzleTrigger(pzData.trigger_cue, b);
  }
  const {discards:discardOptByPai, buttons} = tableActions(allPool);
  if (freeMode) buttons.sort((a,b) => puzzleActionName(a).localeCompare(puzzleActionName(b), "zh"));
  const first = pzData.ranked[0];
  const taggedActions = new Set();

  // Render hand tiles
  const hand = b.human_hand || [];
  const ronSet = ronDangerTiles(pzData, pzShowHiddenHands);
  const handEl = document.getElementById("pzHumanHand");
  const previews = pzData.discard_previews;
  bindDiscardPreview(handEl, {statusId:"pzHandStatus", previews});
  handEl.innerHTML = hand.map((pai, i) => {
    const isLast = b.has_drawn_gap && i === hand.length - 1;
    let extra = isLast ? "drawn-gap " : "";
    let tagHtml = "";
    let clickJs = "";
    if (ronSet.has(deakaPai(pai))) {
      extra += "ron-danger ";
    }

    const legalOpt = physicalDiscard(allPool, pai, isLast, discardOptByPai[pai]);
    const key = actionKey(legalOpt);
    if (freeMode) {
      if (!pzRevealed) {
        if (legalOpt) {
          extra += "playable ";
          clickJs = `answerFreeAction(${actionKey(legalOpt)})`;
        }
      } else if (legalOpt && !taggedActions.has(key)) {
        const isUserPick = pickedObj && pickedObj.mjai_type === "dahai" && actionKey(pickedObj) === key;
        if (isUserPick) {
          taggedActions.add(key);
          const grade = puzzleGrade(pickedObj);
          if (grade === "ok") extra += "hint-pick ";
          tagHtml = `<span class="tile-opt-tag mine ${grade}">我选</span>`;
        } else if (first?.mjai_type === "dahai" && actionKey(first) === key) {
          taggedActions.add(key);
          extra += "hint-pick ";
          tagHtml = `<span class="tile-opt-tag best" title="${SATORI_DISPLAY_NAME} 首选">首选</span>`;
        }
      }
    } else {
      const opt = taggedActions.has(key) ? null : legalOpt;
      if (opt) {
        taggedActions.add(key);
        let tagCls = "tile-opt-tag";
        let tagLabel = opt.letter;
        if (pzRevealed) {
          const grade = puzzleGrade(opt);
          if (grade === "ok") { extra += "hint-pick "; tagCls += " best"; tagLabel = `★ ${opt.letter}`; }
          if (opt.letter === pzBestPick) { tagCls += " mine " + grade; tagLabel = "我选 " + opt.letter; }
        } else {
          extra += "playable ";
          clickJs = `answerPuzzle('${opt.letter}')`;
        }
        tagHtml = `<span class="${tagCls}">${tagLabel}</span>`;
      }
    }
    if (clickJs || (discardOptByPai[pai] && (previews?.[pai] || previews?.[deaka(pai)]))) extra += "play-discard ";
    return handTileHtml(pai, b, extra, clickJs, tagHtml);
  }).join("");

  // Hand-area action bar for non-discard options (立直/碰/吃/杠/跳过) & declared-riichi banner
  const pzActBar = document.getElementById("pzActionBar");
  if (pzActBar) {
    const parts = [];
    if (b.riichi_declared && b.riichi_declared[0]) {
      parts.push(`<span class="pz-riichi-banner"><span class="act-seal riichi">立</span>已立直，请选择切牌</span>`);
    }
    if (!pzRevealed) {
      for (const opt of buttons) {
        const click = freeMode ? `answerFreeAction(${actionKey(opt)})` : `answerPuzzle('${opt.letter}')`;
        parts.push(actionButton(opt.mjai_type, evidenceText(puzzleActionName(opt)), click, freeMode ? "" : opt.letter));
      }
    }
    pzActBar.className = "action-bar" + (parts.length ? " has-actions" : "");
    pzActBar.innerHTML = parts.join("");
  }

  // Render Option Cards inside right sidebar (hidden in free mode & once revealed)
  const optsEl = document.getElementById("pzOptions");
  const cardTitleEl = document.getElementById("pzCardTitle");
  if (!pzRevealed) {
    cardTitleEl.textContent = PZ_TOPICS[pzData.stage] || pzData.stage_cn || "综合演练";
  }
  optsEl.className = "pz-options" + ((pzRevealed || freeMode) ? " hidden-opts" : "");
  optsEl.innerHTML = (pzRevealed || freeMode) ? "" : offered.map(opt => {
    const isDiscard = opt.mjai_type === "dahai";
    const sm = isDiscard ? null : actionSealMeta(opt.mjai_type);
    const cls = "pz-card" + (sm ? ` act-${sm.cls}` : "");
    const group = puzzleCallGroup(opt);
    if (group.length) {
      const tiles = group.map(t => tileHtmlForBoard(t, dt, "xs")).join("");
      return `<button type="button" class="${cls} pz-call-option" aria-label="${evidenceText(opt.letter + " " + puzzleActionName(opt))}"
          onclick="answerPuzzle('${opt.letter}')"><span class="pz-letter">${evidenceText(opt.letter)}</span>
          <span>${sm.ch}</span><span class="pz-call-tiles">${tiles}</span></button>`;
    }
    const visual = isDiscard
      ? (opt.pai ? tileHtmlForBoard(opt.pai, dt, "sm") : "")
      : (opt.pai && ["reach", "pon", "chi", "ankan", "kakan", "daiminkan"].includes(opt.mjai_type)
          ? `<span class="act-seal ${sm.cls}">${sm.ch}</span>${tileHtmlForBoard(opt.pai, dt, "sm")}`
          : `<span class="act-seal lg ${sm.cls}">${sm.ch}</span>`);
    const shortTitle = (isDiscard || opt.mjai_type === "reach" || opt.mjai_type === "pon" || opt.mjai_type === "ankan" || opt.mjai_type === "kakan" || opt.mjai_type === "daiminkan")
      ? opt.label.replace(/\s*\([^)]*\)$/, "")
      : opt.label;
    const origin = shortTitle.match(/（[手摸]切）$/)?.[0];
    return `<div class="${cls}" onclick="answerPuzzle('${opt.letter}')">
      <span class="pz-letter">${opt.letter}</span>
      ${visual}
      <div class="pz-card-body">
        <div class="pz-card-title">${evidenceText(origin ? shortTitle.slice(0, -origin.length) : shortTitle)}</div>
        ${origin ? `<small>${origin}</small>` : ""}
      </div>
    </div>`;
  }).join("");

  renderPuzzleAnswer();
  renderMajsoulQueueBar();
  const takeOverBtn = document.getElementById("takeOverPzBtn");
  if (takeOverBtn) takeOverBtn.disabled = !(pzData && pzData.replay);
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = pzLoading || pzHistIdx <= 0;
  syncCurrentPuzzleHistory();
}

function renderPuzzleAnswer() {
  if (!pzData) return;
  const freeMode = isFreePuzzle();
  const pickedObj = pzRevealed ? getPickedOptionObj() : null;
  const dt = pzData.board.dora_tiles;
  const ansEl = document.getElementById("pzAnswerPanel");
  const oldFocus = document.activeElement?.closest("#pzAnswerPanel [data-hand-tiles]");
  syncRevealHandsBtn("pzRevealBtn", !!pzData.hidden_hands, pzShowHiddenHands);
  if (!pzRevealed) {
    ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
    if (freeMode) {
      ansEl.innerHTML = `<div style="color:#9cc2b4;line-height:1.65;padding:6px 2px;">
        点击手牌或上方的动作作答。
      </div>`;
    } else {
      const offered = orderedPuzzleOptions(pzData);
      const letterRange = offered.map(o => o.letter).join("/");
      ansEl.innerHTML = `<div style="color:#89aba0;line-height:1.55;">
        点选项或手牌作答，也可按 ${letterRange} 或 1–${offered.length}。
      </div>`;
    }
    if (!freeMode && pzData.practice_goal) {
      const topic = pzData.level === "silver" ? "想一想" : "本题取舍";
      const term = pzData.level === "silver" && puzzleTerms(pzData.practice_goal)[0];
      ansEl.insertAdjacentHTML("afterbegin", `<div class="pz-lesson-goal"><b>${topic}</b>${evidenceText(pzData.practice_goal)}
        ${term ? `<div class="pz-meaning">${term.term} · ${evidenceText(term.meaning)}</div>` : ""}</div>`);
    }
  } else {
    if (!ansEl.querySelector(".pz-diff-card")) ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
    const focus = document.activeElement?.closest("[data-compare], [data-term]");
    loadPuzzleLessonEvidence(pzData, pickedObj);
    const key = lessonKey(pzData, pickedObj);
    const loading = lessonRequest?.target === pzData && lessonRequest.key === key;
    const badge = pzData.is_counter_intuitive ? '<span class="pz-counter-badge">反直觉</span>' : "";
    ansEl.innerHTML = badge + puzzleDiffCard(pzData, pickedObj, dt, loading ? null : pzData._evidence?.[key]);
    bindPuzzleEvidence(ansEl, focus);
  }
  bindPuzzleHandFocus(ansEl, pzData, oldFocus);
}

function recordPuzzleAnswer(option) {
  if (pzData._imported || pzData.model_tag !== SATORI_MODEL_TAG) return;
  const grade = puzzleGrade(option);
  if (!grade) return;
  recentGrades.push(grade);
  if (recentGrades.length > 10) recentGrades.shift();
  try {
    const model_tag = SATORI_MODEL_TAG;
    const history = recentGrades.map(grade => ({model_tag, grade}));
    localStorage.setItem(PZ_STATS_KEY, JSON.stringify({model_tag, history}));
  } catch (e) {
    console.warn("Saving recent grades failed:", e);
  }
  renderPuzzleStats();
}

function revealPuzzleAnswer(opt) {
  if (pzRevealed) return;
  pzRevealed = true;

  loadPuzzleLessonEvidence(pzData, opt);
  recordPuzzleAnswer(opt);
  renderPuzzle();
  const kind = opt.mjai_type;
  const meta = actionSealMeta(kind);
  if (kind === "dahai") pulseTableTile("#pzHumanHand .mine + .tile", "pz");
  else if (meta.cls === "call") stampSeal(0, "call", meta.ch, "pz");
  else if (meta.cls === "riichi") stampSeal(0, "riichi", "立直", "pz");
  else if (meta.cls === "win") {
    const tsumo = kind === "tsumo" || (kind === "hora" && pzData.board.last_actor === 0);
    stampSeal(0, tsumo ? "tsumo" : "ron", tsumo ? "自摸" : "荣和", "pz");
  }
}

function answerFreeAction(actionIdx) {
  if (!pzData || pzLoading || pzRevealed || !isFreePuzzle()) return;
  const pool = pzData.all_legal || pzData.ranked || [];
  const opt = pool.find(o => actionKey(o) === actionIdx);
  if (!opt) return;
  pzBestPick = actionIdx;
  revealPuzzleAnswer(opt);
}

function answerPuzzle(letter) {
  if (!pzData || pzLoading || pzRevealed || isFreePuzzle()) return;
  const opt = pzData.options.find(o => o.letter === letter);
  if (!opt) return;

  pzBestPick = letter;
  revealPuzzleAnswer(opt);
}

