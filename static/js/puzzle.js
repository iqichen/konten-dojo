let pzStage = "all";
let pzNumChoices = 4;
let pzData = null;
let pzBestPick = null;      // letter ("A"~"D") in choice mode, or action_idx (number) in free mode
let pzWorstPick = null;
let pzRevealed = false;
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
}

function _applyDockModeUi(dockMode) {
  const pop = document.getElementById("playCfgPop");
  if (pop) pop.classList.remove("show");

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
  document.getElementById("subPuzzle").style.display = isPz ? "grid" : "none";
  document.getElementById("subPlay").style.display = isPl ? "grid" : "none";
  document.getElementById("subPaipu").style.display = isPp ? "grid" : "none";

  document.getElementById("puzzleSideBody").style.display = isPz ? "flex" : "none";
  document.getElementById("playSideBody").style.display = isPl ? "flex" : "none";
  document.getElementById("paipuSideBody").style.display = isPp ? "flex" : "none";

  document.getElementById("footPuzzle").style.display = isPz ? "flex" : "none";
  document.getElementById("footPlay").style.display = isPl ? "flex" : "none";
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
  const pop = document.getElementById("playCfgPop");
  if (pop) pop.classList.toggle("show");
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

function stopPuzzlePoll() {
  if (pzPollTimer !== null) {
    clearTimeout(pzPollTimer);
    pzPollTimer = null;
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
  pzHistIdx = idx;
  const entry = pzHistory[idx];
  pzData = entry.data;
  pzBestPick = entry.bestPick;
  pzWorstPick = entry.worstPick;
  pzRevealed = entry.revealed;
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
    showToast("🎉 本场雀魂错题已全部刷完！已切回常规「一念之间」");
    exitMajsoulQueue(true);
  }
  syncCurrentPuzzleHistory();
  if (!forceNew && pzHistIdx >= 0 && pzHistIdx < pzHistory.length - 1) {
    restorePuzzleFromHistory(pzHistIdx + 1);
    return;
  }
  stopPuzzlePoll();
  pzLoading = true;
  resetPuzzlePicks();
  const btn = document.getElementById("genPuzzleBtn");
  btn.textContent = "⏳ 生成中...";
  btn.disabled = true;
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = true;
  const pill = document.getElementById("pzStepPill");
  if (pill) pill.className = "pz-step-pill";
  const optsEl = document.getElementById("pzOptions");
  optsEl.className = "pz-options";
  optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:13px;">⏳ 正在从满血 Mortal-S42 实战中抽取高质量抉择局面...</span>`;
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

function renderPuzzleStats() {
  const hist = (pzStats.history || []).filter(r => typeof r.qLoss === "number");
  const badCnt = hist.reduce((s, r) => s + (verdictFromQLoss(r.qLoss) === "bad" ? 1 : 0), 0);
  const rankCnt = getRankEligibleHistory().length;
  const rank = computePredictedRank();
  const isWarmup = pzNumChoices === 2;

  const stageLine = (k, shortName) => {
    const o = pzStats.byStage[k] || { t: 0, c: 0 };
    const p = o.t ? Math.round(100 * o.c / o.t) + "%" : "—";
    return `<div class="stage-line"><span>${shortName}</span><span><b>${p}</b><small>${o.c}/${o.t}</small></span></div>`;
  };

  document.getElementById("pzStageStats").innerHTML = renderRankCardHtml({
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
      + stageLine("defense", "攻防")
      + stageLine("all_last", "南四"),
    recent10: hist.slice(-10).map(r => verdictFromQLoss(r.qLoss)),
    formLbl: "近10题",
  });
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
  renderSharedTable("pz", b, pzData.shanten, pzData.waits, pzData.at_furiten, pzCanWin);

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
  document.getElementById("pzHumanHand").innerHTML = hand.map((pai, i) => {
    const isLast = b.has_drawn_gap && i === hand.length - 1;
    let extra = isLast ? "drawn-gap " : "";
    let tagHtml = "";
    let clickJs = "";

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
      ? `🎯 Mortal-S42 答案解析${scLabel}`
      : (freeMode ? `🀄 自由切实战${scLabel}` : `🎯 请选择最优打法${scLabel}`);
  }
  optsEl.className = "pz-options" + ((pzRevealed || freeMode) ? " hidden-opts" : "");
  optsEl.innerHTML = (pzRevealed || freeMode) ? "" : pzData.options.map((opt, idx) => {
    const isDiscard = opt.mjai_type === "dahai";
    const sm = isDiscard ? null : actionSealMeta(opt.mjai_type);
    const cls = "pz-card" + (sm ? ` act-${sm.cls}` : "");
    const visual = isDiscard
      ? (opt.pai ? tileHtmlForBoard(opt.pai, dt, "sm") : "")
      : `<span class="act-seal lg ${sm.cls}">${sm.ch}</span>`;
    const shortTitle = isDiscard ? opt.label.replace(/\s*\([^)]*\)$/, "") : opt.label;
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
  const verdictEl = document.getElementById("pzVerdictPill");
  const expectedRollouts = pzData.n_rollouts || (pzData.num_choices === 2 ? 50 : 40);
  if (!pzRevealed) {
    if (hintLbl) hintLbl.textContent = "";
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
    if (hintLbl) {
      const sampleN = analysisMap ? (Object.values(analysisMap)[0]?.n_rollouts || expectedRollouts) : expectedRollouts;
      hintLbl.textContent = analysisMap ? `Mortal ${sampleN}盘推演` : (pzData.analysis_status === "computing" ? `${expectedRollouts}盘推演中...` : "");
    }
    let html = "";
    if (pzData._imported && pzData.imported_prev_choice) {
      const pc = pzData.imported_prev_choice;
      const prevTxt = pc.best
        ? `最优 ${pc.best.letter}(${pc.best.label})`
        : `${pc.letter} · ${pc.label}`;
      html += `<div style="font-size:11px;color:#c4b5fd;margin:0 0 8px;">📂 复刻题（存档记录曾选：${prevTxt}）</div>`;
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
            const evBand = nRoll >= 70 ? 350 : 500;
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
          chips += `<span class="yaku-chip fold">🛡️ 弃和 / 兜牌</span>`;
        } else {
          if (an.top_yaku && an.top_yaku.length > 0) {
            chips += an.top_yaku.map(y => `<span class="yaku-chip">${y.name} ${y.pct}%</span>`).join("");
          } else if (an.win_rate === 0) {
            chips += `<span class="yaku-chip fold">🛡️ 兜牌 / 过渡</span>`;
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
            <span class="hint-title-left"><span>${lTag}${item.label}</span>${aiTag}${pickTag}</span>
            <span style="color:#7dd3fc;white-space:nowrap;font-weight:700;" title="${qHover}">${item.rel_prob}%</span>
          </div>
          <div class="hint-bar-bg"><div class="hint-bar-fill" style="width:${Math.min(100, item.rel_prob)}%;${barColor}"></div></div>
          ${intentHtml}
        </div>
      </div>`;
    }).join("");

    if (!analysisMap && pzData.analysis_status === "computing") {
      html += `<div class="intent-loading">⏳ Mortal 正在推演各选项预期役种与攻守数据，稍候自动显示...</div>`;
    } else if (pzData.analysis_status === "partial") {
      const pr = pzData.analysis_progress;
      const prTxt = (Array.isArray(pr) && pr.length === 2) ? `${pr[0]}/${pr[1]} 盘` : "初步结果";
      html += `<div class="intent-loading">⚡ 已展示初步推演（${prTxt}），后台正在精算补全...</div>`;
    }
    if (pzData.majsoul_meta && pzData.majsoul_meta.actual) {
      const m = pzData.majsoul_meta;
      const qTxt = (typeof m.q_loss === "number") ? `（Q 损失 ${m.q_loss.toFixed(2)}）` : "";
      const note = `<div class="ms-origin-note">📌 雀魂原局（${m.label || ""} 第${m.turn || "?"}巡）你当时选了：<b>${m.actual}</b>${qTxt}</div>`;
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
  showToast(`📥 已导出牌局：${filename}`);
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
    melds: ps.map(p => (p.melds || []).map(m => ({ type: m.type, tiles: m.tiles || [], called: m.called || null }))),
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
  showToast(toastMsg || `🀄 已进入实战：${gState.round_label}（可亲手继续打完）`);
}

async function takeOverPuzzleInPlay() {
  if (!pzData || !pzData.replay) {
    alert("当前题目缺少回放种子，无法接管实战。");
    return;
  }
  try {
    await loadReplayIntoPlay(pzData.replay, `🀄 已接管本局实战：${pzData.board.round_label} 第 ${pzData.turn} 巡`);
  } catch (e) {
    console.error(e);
    alert("切入实战失败：" + (e.message || e));
  }
}

async function importJsonFile(file) {
  if (!file) return;
  try {
    const text = await file.text();
    let data = null;
    try { data = JSON.parse(text); } catch (_) {}
    if (!data) throw new Error("文件不是有效的 JSON 格式");

    // Import target follows the currently active tab so BOTH tabs interoperate seamlessly!
    if (activeTab === "play") {
      if (data.replay && data.replay.seed !== undefined) {
        await loadReplayIntoPlay(data.replay);
        return;
      }
      alert("该牌局文件缺少读档种子，无法在「实战练习」中接管打牌（可切到「一念之间」导入复刻）。");
      return;
    }

    // Active tab is "puzzle" (一念之间)
    syncCurrentPuzzleHistory();
    stopPuzzlePoll();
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
      showToast(`📂 已导入考题：${board.round_label} 第 ${pzData.turn} 巡`);
      return;
    }

    // No mortal_options yet (e.g. exported from 实战练习) -> convert via /api/import_as_puzzle + rollout!
    if (data.replay && data.replay.seed !== undefined) {
      showToast("⏳ 正在将实战局面转为一念之间考题并启动推演...");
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
      showToast(`⚡ 已转为考题：${pzData.board.round_label} 第 ${pzData.turn} 巡`);
      return;
    }

    alert("无法识别的文件格式，请选择本网页导出的牌局文件。");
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
    const map = { "1": "A", "2": "B", "3": "C", "4": "D", "A": "A", "B": "B", "C": "C", "D": "D" };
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
    ? `🀄 雀魂错题 ${msJobIdx + 1}/${total} · ${it.label || ""} 第${it.turn || "?"}巡`
    : `🀄 雀魂复刻 · ${it.label || ""} 第${it.turn || "?"}巡`;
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
    <span>🀄 雀魂·${m.label || ""} 第${m.turn || "?"}巡（${modeTag}）</span>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('original')" title="用雀魂原牌山重新从这一巡开打">♻️ 原牌山</button>
    <button class="ms-q-btn" onclick="reloadMajsoulPlayTurn('random')" title="保留已出现牌，洗混剩余未知牌山重打本巡">🔀 新牌山</button>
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
  pzLoading = true;
  resetPuzzlePicks();
  renderMajsoulQueueBar();
  const btn = document.getElementById("genPuzzleBtn");
  if (btn) { btn.textContent = "⏳ 还原中..."; btn.disabled = true; }
  const optsEl = document.getElementById("pzOptions");
  if (optsEl) {
    optsEl.className = "pz-options";
    optsEl.innerHTML = `<span style="grid-column:1/-1;color:#fde68a;font-size:13px;">⏳ 正在还原雀魂原局盘面并启动 Mortal-S42 推演...</span>`;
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
    showToast("❌ 雀魂局面还原失败：" + (e.message || e));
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
  showToast(wallMode === "random" ? "🔀 正在洗混剩余牌山并还原雀魂局面..." : "🀄 正在以原牌山还原雀魂局面...");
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
    showToast(`🀄 已接管雀魂 ${msPlayContext.label || ""} 第${msPlayContext.turn || "?"}巡（${wallMode === "random" ? "随机新牌山" : "原牌山"}）`);
  } catch (e) {
    console.error(e);
    showToast("❌ 雀魂接管失败：" + (e.message || e));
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
    showToast("❌ 雀魂导入任务已过期或无效：" + (e.message || e));
    return false;
  }
}

document.addEventListener("click", (e) => {
  const pop = document.getElementById("playCfgPop");
  const btn = document.getElementById("playCfgBtn");
  if (pop && pop.classList.contains("show") && !pop.contains(e.target) && (!btn || !btn.contains(e.target))) {
    pop.classList.remove("show");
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
