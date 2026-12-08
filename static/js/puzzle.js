let pzStage = "all";
let pzNumChoices = 4;
let pzData = null;
let pzBestPick = null;      // letter ("A"~"D") in choice mode, or action_idx (number) in free mode
let pzWorstPick = null;
let pzRevealed = false;
let pzShowHiddenHands = false;
let pzLoading = false;
const PZ_HISTORY_MAX = 20;
let pzHistory = [];
let pzHistIdx = -1;
const PZ_STATS_KEY = "konten_dojo_pz_stats_v1";
const RANK_MIN_PUZZLES = 10;
const RANK_WINDOW_SIZE = 50;
const PZ_SCENARIO_KEYS = ["efficiency", "call", "riichi", "defense", "all_last"];

function createEmptyPzStats() {
  const byStage = {};
  for (const k of PZ_SCENARIO_KEYS) byStage[k] = { t: 0, c: 0 };
  return {
    total: 0, correct: 0,
    byStage,
    history: [], // { stage, modeN, qLoss }
  };
}

let pzStats = createEmptyPzStats();

function savePuzzleStats() {
  try {
    const trimmed = {
      ...pzStats,
      history: pzStats.history.slice(-300),
    };
    localStorage.setItem(PZ_STATS_KEY, JSON.stringify(trimmed));
  } catch (e) {
    console.warn("savePuzzleStats failed:", e);
  }
}

function loadPuzzleStats() {
  try {
    const raw = localStorage.getItem(PZ_STATS_KEY);
    if (!raw) return;
    const d = JSON.parse(raw);
    if (!d || typeof d !== "object") return;
    const base = createEmptyPzStats();
    base.total = Number(d.total) || 0;
    base.correct = Number(d.correct) || 0;
    if (d.byStage && typeof d.byStage === "object") {
      for (const k of PZ_SCENARIO_KEYS) {
        if (d.byStage[k]) {
          base.byStage[k] = {
            t: Number(d.byStage[k].t) || 0,
            c: Number(d.byStage[k].c) || 0,
          };
        }
      }
    }
    if (Array.isArray(d.history)) {
      base.history = d.history.slice(-300);
    }
    pzStats = base;
  } catch (e) {
    console.warn("loadPuzzleStats failed:", e);
  }
}

function resetPuzzleStats() {
  if (pzStats.total === 0 && pzStats.history.length === 0) {
    showToast("当前暂无战绩记录");
    return;
  }
  if (!confirm("确定清空所有本地战绩与段位进度，重新开始计数吗？")) return;
  pzStats = createEmptyPzStats();
  try { localStorage.removeItem(PZ_STATS_KEY); } catch (e) {}
  renderPuzzleStats();
  showToast("已重置战绩与段位记录");
}

loadPuzzleStats();

/**
 * Predict Mahjong Soul rank from continuous Mortal-S42 Q-loss (4选1 / 6选2 only; 2选1 excluded).
 *   score = clamp(0, 100, round(108 - avg(min(qLoss, 2.2)) * 120))
 *   Thresholds (calibrated on 100 real Jade/Throne games + 17.5% quiz boost):
 *     <60 雀杰以下 | 60 雀杰 | 68 雀豪 | 74 雀圣 | 80 魂天 | >=95 魂天·极
 */
function getRankEligibleHistory() {
  return pzStats.history.filter(r => (r.modeN === 0 || r.modeN >= 4) && typeof r.qLoss === "number");
}

function computePredictedRank() {
  const eligible = getRankEligibleHistory();
  if (eligible.length < RANK_MIN_PUZZLES) return null;

  const win = eligible.slice(-RANK_WINDOW_SIZE);
  let lossSum = 0;
  for (const r of win) lossSum += r.qLoss;
  const avgLoss = lossSum / win.length;
  const displayScore = Math.max(0, Math.min(100, Math.round(108 - avgLoss * 120)));
  return { ...scoreToRankMeta(displayScore), winSize: win.length, totalEligible: eligible.length };
}

function isFreePuzzle() {
  return !!(pzData && pzData.mode === "free");
}

function isBestWorstPuzzle() {
  return false;
}

function resetPuzzlePicks() {
  pzBestPick = null;
  pzWorstPick = null;
  pzRevealed = false;
  pzShowHiddenHands = false;
}

function togglePuzzleHiddenHands() {
  if (!pzData || !pzData.hidden_hands) return;
  pzShowHiddenHands = !pzShowHiddenHands;
  renderPuzzle();
}

function setPuzzleStage(st) {
  pzStage = st;
  const sel = document.getElementById("pzScenarioSel");
  if (sel && sel.value !== st) sel.value = st;
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
}

function setPuzzleChoices(n) {
  pzNumChoices = n;
  const sel = document.getElementById("pzChoiceSel");
  if (sel && parseInt(sel.value, 10) !== n) sel.value = String(n);
  renderPuzzleStats();
  if (msJob) {
    loadMajsoulMistakeItem(msJobIdx);
    return;
  }
  loadPuzzle(true);
}

let pzPollTimer = null;

let pzDeepJobId = null;
let pzDeepTargetN = 0;
let pzDeepPollTimer = null;

function getDeepRolloutTarget() {
  return (pzData && pzData.deep_rollouts) || window.SERVER_DEEP_ROLLOUTS || 500;
}

function stopPuzzlePoll() {
  if (pzPollTimer !== null) {
    clearTimeout(pzPollTimer);
    pzPollTimer = null;
  }
}

function stopDeepRolloutPoll(cancelServer = false) {
  if (pzDeepPollTimer !== null) {
    clearTimeout(pzDeepPollTimer);
    pzDeepPollTimer = null;
  }
  const hadJob = pzDeepJobId !== null;
  pzDeepJobId = null;
  pzDeepTargetN = 0;
  if (pzData && (pzData.deep_status === "computing" || pzData.deep_status === "partial")) {
    pzData.deep_status = null;
    pzData.deep_progress = null;
  }
  if (cancelServer && hadJob) {
    fetch("/api/puzzle_cancel_analysis", { method: "POST" }).catch(() => {});
  }
}

function pollDeepAnalysis(analysisId, targetPz, attempt = 0) {
  if (pzDeepPollTimer !== null) {
    clearTimeout(pzDeepPollTimer);
    pzDeepPollTimer = null;
  }
  if (!analysisId || pzDeepJobId !== analysisId || pzData !== targetPz || attempt > 1200) {
    return;
  }
  pzDeepPollTimer = setTimeout(async () => {
    pzDeepPollTimer = null;
    if (pzDeepJobId !== analysisId || pzData !== targetPz) return;
    try {
      const res = await fetch(`/api/puzzle_analysis/${encodeURIComponent(analysisId)}`);
      if (!res.ok) return;
      const d = await res.json();
      if (pzDeepJobId !== analysisId || pzData !== targetPz) return;
      if (d.status === "ready" && d.data) {
        targetPz.analysis = d.data;
        targetPz.analysis_status = "ready";
        targetPz.analysis_progress = null;
        targetPz.n_rollouts = pzDeepTargetN || targetPz.n_rollouts;
        targetPz.deep_status = "ready";
        targetPz.deep_progress = null;
        pzDeepJobId = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
      if (d.status === "partial" && d.data) {
        targetPz.analysis = d.data;
        targetPz.deep_status = "partial";
        targetPz.deep_progress = d.progress || null;
        if (pzRevealed) renderPuzzle();
      } else if (d.status === "computing" && d.progress) {
        targetPz.deep_progress = d.progress;
        if (pzRevealed) renderPuzzle();
      }
      if (d.status === "error" || d.status === "not_found") {
        targetPz.deep_status = null;
        targetPz.deep_progress = null;
        pzDeepJobId = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
    } catch (e) {
      console.error(e);
    }
    pollDeepAnalysis(analysisId, targetPz, attempt + 1);
  }, 450);
}

async function triggerDeepRollout() {
  if (!pzData || !pzRevealed) return;
  if (pzDeepJobId !== null) {
    stopDeepRolloutPoll(true);
    renderPuzzle();
    return;
  }
  const canDeep = !!(pzData.puzzle_id || (pzData.replay && pzData.replay.seed !== undefined));
  if (!canDeep) {
    if (typeof showToast === "function") showToast("当前题目缺少读档信息，无法运行深度精算");
    return;
  }
  stopPuzzlePoll();
  const targetPz = pzData;
  const targetN = getDeepRolloutTarget();
  targetPz.deep_status = "computing";
  targetPz.deep_progress = [0, targetN];
  renderPuzzle();
  try {
    const res = await fetch("/api/puzzle_deep_analysis", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        puzzle_id: targetPz.puzzle_id || null,
        replay: targetPz.replay || null,
        ranked: targetPz.ranked || null,
        n_rollouts: targetN,
      }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "启动深度精算失败");
    }
    const d = await res.json();
    if (pzData !== targetPz) {
      fetch("/api/puzzle_cancel_analysis", { method: "POST" }).catch(() => {});
      return;
    }
    pzDeepJobId = d.analysis_id;
    pzDeepTargetN = d.n_rollouts || targetN;
    targetPz.deep_progress = [0, pzDeepTargetN];
    renderPuzzle();
    pollDeepAnalysis(pzDeepJobId, targetPz);
  } catch (e) {
    console.error(e);
    targetPz.deep_status = null;
    targetPz.deep_progress = null;
    pzDeepJobId = null;
    if (typeof showToast === "function") showToast(e.message || "深度精算启动失败");
    if (pzData === targetPz) renderPuzzle();
  }
}

function pollPuzzleAnalysis(puzzleId, attempt = 0) {
  stopPuzzlePoll();
  if (!puzzleId || !pzData || pzData.puzzle_id !== puzzleId || attempt > 90) return;
  pzPollTimer = setTimeout(async () => {
    pzPollTimer = null;
    if (!pzData || pzData.puzzle_id !== puzzleId) return;
    try {
      const res = await fetch(`/api/puzzle_analysis/${encodeURIComponent(puzzleId)}`);
      if (!res.ok) return;
      const d = await res.json();
      if (!pzData || pzData.puzzle_id !== puzzleId) return;
      if (d.status === "ready" && d.data) {
        pzData.analysis = d.data;
        pzData.analysis_status = "ready";
        pzData.analysis_progress = null;
        if (pzRevealed) renderPuzzle();
        return;
      }
      if (d.status === "partial" && d.data) {
        pzData.analysis = d.data;
        pzData.analysis_status = "partial";
        pzData.analysis_progress = d.progress || null;
        if (pzRevealed) renderPuzzle();
      }
      if (d.status === "error" || d.status === "not_found") {
        pzData.analysis_status = d.status;
        if (pzRevealed) renderPuzzle();
        return;
      }
    } catch (e) {
      console.error(e);
    }
    pollPuzzleAnalysis(puzzleId, attempt + 1);
  }, 450);
}

function syncCurrentPuzzleHistory() {
  if (pzHistIdx >= 0 && pzHistIdx < pzHistory.length && pzData) {
    pzHistory[pzHistIdx] = {
      data: pzData,
      bestPick: pzBestPick,
      worstPick: pzWorstPick,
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
    bestPick: pzBestPick,
    worstPick: pzWorstPick,
    revealed: pzRevealed,
  });
  if (pzHistory.length > PZ_HISTORY_MAX) {
    pzHistory.shift();
  }
  pzHistIdx = pzHistory.length - 1;
}

function restorePuzzleFromHistory(idx) {
  if (idx < 0 || idx >= pzHistory.length) return;
  stopPuzzlePoll();
  stopDeepRolloutPoll(true);
  pzHistIdx = idx;
  const entry = pzHistory[idx];
  pzData = entry.data;
  pzBestPick = entry.bestPick;
  pzWorstPick = entry.worstPick;
  pzRevealed = entry.revealed;
  pzShowHiddenHands = false;
  renderPuzzle();
  if (pzData && pzData.puzzle_id && pzData.analysis_status === "computing") {
    pollPuzzleAnalysis(pzData.puzzle_id);
  }
}

function prevPuzzle() {
  if (pzLoading || pzHistIdx <= 0) return;
  syncCurrentPuzzleHistory();
  restorePuzzleFromHistory(pzHistIdx - 1);
}

async function loadPuzzle(forceNew = false) {
  if (pzLoading) return;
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
  stopPuzzlePoll();
  stopDeepRolloutPoll(true);
  pzLoading = true;
  resetPuzzlePicks();
  const btn = document.getElementById("genPuzzleBtn");
  btn.textContent = "生成中…";
  btn.disabled = true;
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = true;
  const pill = document.getElementById("pzStepPill");
  if (pill) pill.className = "pz-step-pill";
  const optsEl = document.getElementById("pzOptions");
  optsEl.className = "pz-options";
  optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:12.5px;">正在抽取高质量何切局面…</span>`;
  try {
    const res = await fetch("/api/puzzle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage: pzStage, num_choices: pzNumChoices }),
    });
    if (!res.ok) throw new Error(await res.text());
    pzData = await res.json();
    pushPuzzleToHistory();
    renderPuzzle();
    if (pzData.puzzle_id && pzData.analysis_status === "computing") {
      pollPuzzleAnalysis(pzData.puzzle_id);
    }
  } catch (e) {
    console.error(e);
    document.getElementById("pzOptions").innerHTML = `<span style="color:#f87171;">生成失败，请点「下一题」重试</span>`;
  } finally {
    pzLoading = false;
    btn.textContent = "下一题 →";
    btn.disabled = false;
    if (prevBtn) prevBtn.disabled = pzHistIdx <= 0;
  }
}

function computePuzzleQLoss(bestOpt, worstOpt) {
  const bestQ = pzData.ranked[0].q;
  if (isBestWorstPuzzle()) {
    const worstQ = pzData.ranked[pzData.ranked.length - 1].q;
    return Math.min(2.2, 0.5 * (Math.max(0, bestQ - bestOpt.q) + Math.max(0, worstOpt.q - worstQ)));
  }
  return Math.min(2.2, Math.max(0, bestQ - bestOpt.q));
}

function togglePuzzleStatsPop() {
  toggleDockPopover("pzStatsPop");
}

function renderPuzzleStats() {
  const hist = (pzStats.history || []).filter(r => typeof r.qLoss === "number");
  const badCnt = hist.reduce((s, r) => s + (verdictFromQLoss(r.qLoss) === "bad" ? 1 : 0), 0);
  const rankCnt = getRankEligibleHistory().length;
  const rank = computePredictedRank();
  const isWarmup = pzNumChoices === 2;
  const recent10 = hist.slice(-10).map(r => verdictFromQLoss(r.qLoss));

  renderRecentPipsPill("pzStatsPill", recent10, (ok, len) =>
    rank
      ? `${rank.title} (${rank.score}分) · 近10题妙手 ${ok}/${len} · 点击查看详情`
      : `近10题妙手 ${ok}/${len} · 点击查看战绩详情`
  );

  const stageLine = (k, shortName) => {
    const o = pzStats.byStage[k] || { t: 0, c: 0 };
    const p = o.t ? Math.round(100 * o.c / o.t) + "%" : "—";
    return `<div class="stage-line"><span>${shortName}</span><span><b>${p}</b><small>${o.c}/${o.t}</small></span></div>`;
  };

  const statsEl = document.getElementById("pzStageStats");
  if (statsEl) {
    statsEl.innerHTML = renderRankCardHtml({
      heroTitle: "段位评定",
      count: rankCnt,
      minUnlock: RANK_MIN_PUZZLES,
      unit: "题",
      score: rank ? rank.score : null,
      metaLeftUnlocked: isWarmup ? "2选1不计入段位" : (rank && rank.winSize >= RANK_WINDOW_SIZE ? `近 ${rank.winSize} 题` : `近 ${rank ? rank.winSize : 0} 题`),
      metaLeftLocked: isWarmup ? "2选1不计入段位" : "4选1 / 自由切 计入",
      showReset: true,
      hitCount: pzStats.correct,
      hitTotal: pzStats.total,
      badCount: badCnt,
      badTotal: hist.length,
      rightRowsHtml:
        stageLine("efficiency", "牌效")
        + stageLine("call", "鸣牌")
        + stageLine("riichi", "立直")
        + stageLine("defense", "避铳")
        + stageLine("all_last", "南四"),
      recent10,
      formLbl: "近10题",
      hideForm: true,
    });
  }
}

function getPickedOptionObj() {
  if (!pzData || pzBestPick === null) return null;
  if (isFreePuzzle()) {
    const pool = pzData.all_legal || pzData.ranked || [];
    return pool.find(o => o.action_idx === pzBestPick) || null;
  }
  return (pzData.options || []).find(o => o.letter === pzBestPick) || null;
}

function renderPuzzle() {
  if (!pzData) return;
  const b = pzData.board;
  const dt = b.dora_tiles;
  const freeMode = isFreePuzzle();

  const allPool = freeMode ? (pzData.all_legal || pzData.options || []) : (pzData.options || []);
  const pzCanWin = allPool.some(o => o.mjai_type === "hora");
  const revealHands = (pzShowHiddenHands && pzData.hidden_hands) ? pzData.hidden_hands : null;
  renderSharedTable("pz", b, pzData.shanten, pzData.waits, pzData.at_furiten, pzCanWin, revealHands);

  const pill = document.getElementById("pzStepPill");
  if (pill) {
    pill.className = "pz-step-pill";
    pill.innerHTML = "";
  }

  const pickedObj = pzRevealed ? getPickedOptionObj() : null;

  // Map discard option pai -> option object
  const discardOptByPai = {};
  const sourceOpts = freeMode ? (pzData.all_legal || []) : (pzData.options || []);
  for (const opt of sourceOpts) {
    if (opt.mjai_type === "dahai" && opt.pai && !discardOptByPai[opt.pai]) {
      discardOptByPai[opt.pai] = opt;
    }
  }
  const topByPai = {};
  for (const opt of (pzData.options || [])) {
    if (opt.mjai_type === "dahai" && opt.pai && !topByPai[opt.pai]) {
      topByPai[opt.pai] = opt;
    }
  }
  const taggedPais = new Set();

  // Render hand tiles
  const hand = b.human_hand || [];
  const ronSet = (pzShowHiddenHands && Array.isArray(pzData.ron_tiles))
    ? new Set(pzData.ron_tiles)
    : null;
  document.getElementById("pzHumanHand").innerHTML = hand.map((pai, i) => {
    const isLast = b.has_drawn_gap && i === hand.length - 1;
    let extra = isLast ? "drawn-gap " : "";
    let tagHtml = "";
    let clickJs = "";
    if (ronSet && ronSet.has(deakaPai(pai))) {
      extra += "ron-danger ";
    }

    if (freeMode) {
      const legalOpt = discardOptByPai[pai] || null;
      if (!pzRevealed) {
        if (legalOpt) {
          extra += "playable ";
          clickJs = `answerFreeAction(${legalOpt.action_idx})`;
        }
      } else if (!taggedPais.has(pai)) {
        const topOpt = topByPai[pai] || null;
        const isUserPick = pickedObj && pickedObj.mjai_type === "dahai" && pickedObj.pai === pai;
        if (topOpt && topOpt.is_best) {
          taggedPais.add(pai);
          extra += "hint-pick ";
          tagHtml = `<span class="tile-opt-tag best">★ AI</span>`;
        } else if (isUserPick) {
          taggedPais.add(pai);
          tagHtml = `<span class="tile-opt-tag wrong">我</span>`;
        }
      }
    } else {
      const opt = (!taggedPais.has(pai) && discardOptByPai[pai]) ? discardOptByPai[pai] : null;
      if (opt) {
        taggedPais.add(pai);
        let tagCls = "tile-opt-tag";
        let tagLabel = opt.letter;
        if (pzRevealed) {
          if (opt.is_best) { extra += "hint-pick "; tagCls += " best"; tagLabel = `★ ${opt.letter}`; }
          else if (opt.letter === pzBestPick) { tagCls += " wrong"; }
        } else {
          extra += "playable ";
          clickJs = `answerPuzzle('${opt.letter}')`;
        }
        tagHtml = `<span class="${tagCls}">${tagLabel}</span>`;
      }
    }
    return `<div class="hand-slot">${tagHtml}${tileHtmlForBoard(pai, dt, "lg", extra, clickJs)}</div>`;
  }).join("");

  // Hand-area action bar for non-discard options (立直/碰/吃/杠/跳过) & declared-riichi banner
  const pzActBar = document.getElementById("pzActionBar");
  if (pzActBar) {
    const parts = [];
    if (b.riichi_declared && b.riichi_declared[0]) {
      parts.push(`<span class="pz-riichi-banner"><span class="act-seal riichi">立</span>已宣言立直 — 请选择立直宣言切牌</span>`);
    }
    if (!pzRevealed) {
      const actSource = freeMode ? (pzData.all_legal || []) : (pzData.options || []);
      for (const opt of actSource) {
        if (opt.mjai_type === "dahai") continue;
        const sm = actionSealMeta(opt.mjai_type);
        if (freeMode) {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerFreeAction(${opt.action_idx})"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${opt.label}</span></button>`);
        } else {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerPuzzle('${opt.letter}')"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${opt.label}</span><span class="pz-btn-let">${opt.letter}</span></button>`);
        }
      }
    }
    pzActBar.className = "pz-action-bar" + (parts.length ? " show" : "");
    pzActBar.innerHTML = parts.join("");
  }

  // Render Option Cards inside right sidebar (hidden in free mode & once revealed)
  const optsEl = document.getElementById("pzOptions");
  const cardTitleEl = document.getElementById("pzCardTitle");
  if (cardTitleEl) {
    const scLabel = pzData.stage_cn ? ` · ${pzData.stage_cn}` : "";
    cardTitleEl.textContent = pzRevealed
      ? `Mortal 解析${scLabel}`
      : (freeMode ? `自由切${scLabel}` : `请选择最优打法${scLabel}`);
  }
  optsEl.className = "pz-options" + ((pzRevealed || freeMode) ? " hidden-opts" : "");
  optsEl.innerHTML = (pzRevealed || freeMode) ? "" : pzData.options.map((opt, idx) => {
    const isDiscard = opt.mjai_type === "dahai";
    const sm = isDiscard ? null : actionSealMeta(opt.mjai_type);
    const cls = "pz-card" + (sm ? ` act-${sm.cls}` : "");
    const visual = isDiscard
      ? (opt.pai ? tileHtmlForBoard(opt.pai, dt, "sm") : "")
      : (opt.pai && ["reach", "pon", "chi", "ankan", "kakan", "daiminkan"].includes(opt.mjai_type)
          ? `<span class="act-seal ${sm.cls}">${sm.ch}</span>${tileHtmlForBoard(opt.pai, dt, "sm")}`
          : `<span class="act-seal lg ${sm.cls}">${sm.ch}</span>`);
    const shortTitle = (isDiscard || opt.mjai_type === "reach" || opt.mjai_type === "pon" || opt.mjai_type === "ankan" || opt.mjai_type === "kakan" || opt.mjai_type === "daiminkan")
      ? opt.label.replace(/\s*\([^)]*\)$/, "")
      : opt.label;
    const subLine = `<div class="pz-card-sub">快捷键 ${idx + 1} / ${opt.letter}</div>`;
    return `<div class="${cls}" onclick="answerPuzzle('${opt.letter}')">
      <span class="pz-letter">${opt.letter}</span>
      ${visual}
      <div class="pz-card-body">
        <div class="pz-card-title">${shortTitle}</div>
        ${subLine}
      </div>
    </div>`;
  }).join("");

  // Answer panel & bottom-right verdict pill
  const ansEl = document.getElementById("pzAnswerPanel");
  const hintLbl = document.getElementById("pzIntentHint");
  const deepBtn = document.getElementById("pzDeepBtn");
  const verdictEl = document.getElementById("pzVerdictPill");
  const expectedRollouts = pzData.n_rollouts || (pzData.num_choices === 2 ? 50 : 40);
  syncRevealHandsBtn("pzRevealBtn", !!pzData.hidden_hands, pzShowHiddenHands);
  if (!pzRevealed) {
    if (hintLbl) hintLbl.textContent = "";
    if (deepBtn) deepBtn.style.display = "none";
    if (verdictEl) { verdictEl.className = "verdict-pill"; verdictEl.textContent = ""; }
    if (freeMode) {
      ansEl.innerHTML = `<div style="color:#9cc2b4;line-height:1.65;padding:6px 2px;">
        <b style="color:#fde68a;">自由切模式（无选项剧透）</b><br>
        请像真实对局一样，直接点击手牌切牌或点击手牌上方的动作印章（立直 / 吃 / 碰 / 杠 / 跳过）作答。<br>
        <small style="color:#6d9487;">作答后将展示 Mortal-S42 前 4 推荐与 ${expectedRollouts} 盘残局推演；空格/回车下一题</small>
      </div>`;
    } else {
      const letterRange = pzData.options.map(o => o.letter).join("/");
      const maxNum = pzData.options.length;
      ansEl.innerHTML = `<div style="color:#89aba0;line-height:1.55;">
        请从选项卡片（或直接点手牌上方带 <b style="color:#f5c542;">${letterRange}</b> 标牌的牌）选出最优解。<br>
        <small style="color:#6d9487;">快捷键：1~${maxNum} 或 A~${pzData.options[maxNum - 1]?.letter || "D"} 选择，空格/回车进入下一题</small>
      </div>`;
    }
  } else {
    const analysisMap = pzData.analysis || null;

    if (verdictEl && pickedObj) {
      const v = verdictFromQLoss(computePuzzleQLoss(pickedObj, null));
      verdictEl.className = "verdict-pill " + (v === "ok" ? "ok" : (v === "mid" ? "partial" : "no"));
      verdictEl.textContent = v === "ok" ? "妙手" : (v === "mid" ? "本手" : "恶手");
    }
    const sampleN = analysisMap ? (Object.values(analysisMap)[0]?.n_rollouts || expectedRollouts) : expectedRollouts;
    const deepTarget = getDeepRolloutTarget();
    const isDeepRunning = pzData.deep_status === "computing" || pzData.deep_status === "partial";
    const canDeep = !!(pzData.puzzle_id || (pzData.replay && pzData.replay.seed !== undefined));
    if (hintLbl) {
      if (isDeepRunning) {
        const dp = pzData.deep_progress;
        hintLbl.textContent = (Array.isArray(dp) && dp.length === 2) ? `精算 ${dp[0]}/${dp[1]}盘` : `精算中…`;
      } else {
        hintLbl.textContent = analysisMap ? `Mortal ${sampleN}盘推演` : (pzData.analysis_status === "computing" ? `${expectedRollouts}盘推演中...` : "");
      }
    }
    if (deepBtn) {
      if (isDeepRunning) {
        deepBtn.style.display = "inline-flex";
        deepBtn.className = "pz-deep-btn fab-deep running";
        deepBtn.textContent = "取消精算";
        deepBtn.title = "中止当前深度推演";
      } else if (canDeep && sampleN < deepTarget) {
        deepBtn.style.display = "inline-flex";
        deepBtn.className = "pz-deep-btn fab-deep";
        deepBtn.textContent = `${deepTarget}盘精算`;
        deepBtn.title = `运行 ${deepTarget} 盘全选项平行宇宙推演，收窄局收支误差带`;
      } else {
        deepBtn.style.display = "none";
      }
    }
    let html = "";
    if (pzData._imported && pzData.imported_prev_choice) {
      const pc = pzData.imported_prev_choice;
      const prevTxt = pc.best
        ? `最优 ${pc.best.letter}(${pc.best.label})`
        : `${pc.letter} · ${pc.label}`;
      html += `<div style="font-size:11px;color:#c4b5fd;margin:0 0 8px;">存档记录曾选：${prevTxt}</div>`;
    }
    const ai1An = analysisMap && pzData.ranked && pzData.ranked[0]
      ? analysisMap[String(pzData.ranked[0].action_idx)]
      : null;
    const ai1Ev = (ai1An && ai1An.robust_ev !== undefined && ai1An.robust_ev !== null)
      ? ai1An.robust_ev
      : null;

    const displayList = [...(pzData.ranked || [])];
    if (freeMode && pickedObj && !displayList.some(x => x.action_idx === pickedObj.action_idx)) {
      displayList.push({ ...pickedObj, _outsideTop: true });
    }

    html += displayList.map((item, i) => {
      const letterObj = freeMode ? null : pzData.options.find(o => o.action_idx === item.action_idx);
      const letter = letterObj ? letterObj.letter : null;
      const lTag = letter ? `[${letter}] ` : "";
      const qHover = i === 0 ? `Q=${item.q} · AI最佳` : `Q=${item.q} · Q差 ${item.q_diff}`;
      const aiTag = i === 0 ? `<span class="ai-best-badge" title="满血 Mortal Q值最高">AI最佳</span>` : "";
      const isActualOpt = Boolean(item.is_actual || (letterObj && letterObj.is_actual));
      const actualTag = isActualOpt
        ? `<span class="pick-badge" style="background:rgba(245,158,11,0.22);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);" title="原对局中实际打出的这一手">实战</span>`
        : "";

      let itemCls = "hint-item";
      let pickTag = "";
      const isPicked = pickedObj && item.action_idx === pickedObj.action_idx;
      if (isPicked) {
        itemCls += item.is_best ? " picked-ok" : " picked-wrong";
        if (freeMode) pickTag = `<span class="pick-badge ${item.is_best ? "ok" : "no"}">你的选择</span>`;
      }

      const an = analysisMap ? analysisMap[String(item.action_idx)] : null;
      const shVal = an && an.shanten !== undefined ? an.shanten : item.shanten;
      const ukeVal = an && an.ukeire !== undefined ? an.ukeire : item.ukeire;

      let intentHtml = "";
      const ukeTag = (shVal !== undefined && ukeVal !== undefined)
        ? `<span class="uke-tag">${shVal === 0 ? "听牌" : shVal + "向听"} · 进张${ukeVal}枚</span>`
        : "";

      if (an) {
        const dealCls = an.deal_in_rate >= 15 ? "m-deal" : "m-deal low";
        const ptsVal = an.robust_win_pts || 0;
        const ptsCls = ptsVal > 0 ? "m-pts" : "m-deal low";
        const ptsTxt = `<span title="去里宝/一发 + 满贯折算后的净胡牌打点参考">打点 <b class="${ptsCls}">${ptsVal}</b></span>`;
        let evTxt = "";
        if (an.robust_ev !== undefined && an.robust_ev !== null) {
          if (i === 0 || ai1Ev === null) {
            const evSign = an.robust_ev > 0 ? "+" : "";
            const evColor = an.robust_ev > 0 ? "#4ade80" : (an.robust_ev < 0 ? "#f87171" : "#cbd5e1");
            evTxt = `<span title="满贯软封顶折算后的局收支基准">收支 <b style="color:${evColor};">${evSign}${an.robust_ev}</b></span>`;
          } else {
            const diff = an.robust_ev - ai1Ev;
            const nRoll = an.n_rollouts || 40;
            const evBand = nRoll >= 300 ? 200 : (nRoll >= 150 ? 350 : 500);
            if (Math.abs(diff) < evBand) {
              evTxt = `<span title="与 AI 一选的局收支差距在 ±${evBand} 点以内（${nRoll} 盘推演误差带内）">较一选 <b style="color:#cbd5e1;">&lt;±${evBand}</b></span>`;
            } else {
              const dSign = diff > 0 ? "+" : "";
              const dColor = diff > 0 ? "#4ade80" : "#f87171";
              evTxt = `<span title="相对 AI 一选的局收支差（超过 ±${evBand} 点误差带）">较一选 <b style="color:${dColor};">${dSign}${diff}</b></span>`;
            }
          }
        }
        let chips = ukeTag;
        if (an.is_fold) {
          chips += `<span class="yaku-chip fold">弃和 / 兜牌</span>`;
        } else {
          if (an.top_yaku && an.top_yaku.length > 0) {
            chips += an.top_yaku.map(y => `<span class="yaku-chip">${y.name} ${y.pct}%</span>`).join("");
          } else if (an.win_rate === 0) {
            chips += `<span class="yaku-chip fold">兜牌 / 过渡</span>`;
          }
          if (an.call_rate >= 25) {
            chips += `<span class="yaku-chip call">副露 ${Math.round(an.call_rate)}%</span>`;
          }
        }
        intentHtml = `<div class="intent-box">
          <div class="intent-metrics">
            ${evTxt}
            <span>和 <b class="m-win">${an.win_rate}%</b></span>
            <span>铳 <b class="${dealCls}">${an.deal_in_rate}%</b></span>
            ${ptsTxt}
          </div>
          ${chips ? `<div class="yaku-row">${chips}</div>` : ""}
        </div>`;
      } else if (ukeTag) {
        intentHtml = `<div class="intent-box"><div class="yaku-row">${ukeTag}</div></div>`;
      }

      const barColor = i === 0 ? "background:#4ade80;" : "";
      return `<div class="${itemCls}">
        <div style="flex:1;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;flex-wrap:wrap;">
            <span class="hint-title-left"><span>${lTag}${item.label}</span>${aiTag}${actualTag}${pickTag}</span>
            <span style="color:#7dd3fc;white-space:nowrap;font-weight:700;" title="${qHover}">${item.rel_prob}%</span>
          </div>
          <div class="hint-bar-bg"><div class="hint-bar-fill" style="width:${Math.min(100, item.rel_prob)}%;${barColor}"></div></div>
          ${intentHtml}
        </div>
      </div>`;
    }).join("");

    if (isDeepRunning) {
      const dp = pzData.deep_progress;
      const prTxt = (Array.isArray(dp) && dp.length === 2) ? `${dp[0]}/${dp[1]} 盘` : `${deepTarget} 盘`;
      html += `<div class="intent-loading">深度精算中（${prTxt}），可随时切题或取消…</div>`;
    } else if (!analysisMap && pzData.analysis_status === "computing") {
      html += `<div class="intent-loading">Mortal 推演中…</div>`;
    } else if (pzData.analysis_status === "partial") {
      const pr = pzData.analysis_progress;
      const prTxt = (Array.isArray(pr) && pr.length === 2) ? `${pr[0]}/${pr[1]} 盘` : "初步结果";
      html += `<div class="intent-loading">推演中（${prTxt}），精算补全中…</div>`;
    }
    if (pzData.majsoul_meta && pzData.majsoul_meta.actual) {
      const m = pzData.majsoul_meta;
      const qTxt = (typeof m.q_loss === "number") ? `（Q 损失 ${m.q_loss.toFixed(2)}）` : "";
      const note = `<div class="ms-origin-note">雀魂原局（${m.label || ""} 第${m.turn || "?"}巡）实打：<b>${m.actual}</b>${qTxt}</div>`;
      html = note + html;
    }
    ansEl.innerHTML = html;
  }
  renderMajsoulQueueBar();
  const takeOverBtn = document.getElementById("takeOverPzBtn");
  if (takeOverBtn) takeOverBtn.disabled = !(pzData && pzData.replay);
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = pzLoading || pzHistIdx <= 0;
  syncCurrentPuzzleHistory();
}

function recordPuzzleAnswer(qLoss) {
  if (pzData._imported) return;
  const clamped = Math.round(Math.min(2.2, Math.max(0, qLoss)) * 1000) / 1000;
  const isOk = clamped <= Q_BEST_MAX;
  pzStats.total += 1;
  const stBucket = pzStats.byStage[pzData.stage];
  if (stBucket) stBucket.t += 1;
  if (isOk) {
    pzStats.correct += 1;
    if (stBucket) stBucket.c += 1;
  }
  pzStats.history.push({
    stage: pzData.stage,
    modeN: isFreePuzzle() ? 0 : pzData.options.length,
    qLoss: clamped,
  });
  savePuzzleStats();
  renderPuzzleStats();
}

function answerFreeAction(actionIdx) {
  if (!pzData || pzRevealed || !isFreePuzzle()) return;
  const pool = pzData.all_legal || pzData.ranked || [];
  const opt = pool.find(o => o.action_idx === actionIdx);
  if (!opt) return;
  pzBestPick = actionIdx;
  pzRevealed = true;
  recordPuzzleAnswer(computePuzzleQLoss(opt, null));
  renderPuzzle();
}

function answerPuzzle(letter) {
  if (!pzData || pzRevealed || isFreePuzzle()) return;
  const opt = pzData.options.find(o => o.letter === letter);
  if (!opt) return;

  pzBestPick = letter;
  pzRevealed = true;
  recordPuzzleAnswer(computePuzzleQLoss(opt, null));
  renderPuzzle();
}

