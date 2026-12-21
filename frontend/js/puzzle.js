let pzStage = "all";
let pzLevel = "standard";
let pzNumChoices = 4;
let pzData = null;
let pzBestPick = null;      // letter ("A"~"D") in choice mode, or action_idx (number) in free mode
let pzRevealed = false;
let pzShowHiddenHands = false;
let pzLoading = false;
const PZ_HISTORY_MAX = 20;
let pzHistory = [];
let pzHistIdx = -1;
const PZ_STATS_KEY = `konten_dojo_pz_stats_${SATORI_MODEL_TAG}_v1`;
const RANK_MIN_PUZZLES = 10;
const RANK_WINDOW_SIZE = 50;
const PZ_SCENARIO_KEYS = ["efficiency", "call", "riichi", "defense", "all_last"];

function createEmptyPzStats() {
  const byStage = {};
  for (const k of PZ_SCENARIO_KEYS) byStage[k] = { t: 0, c: 0 };
  return {
    model_tag: SATORI_MODEL_TAG, total: 0, correct: 0,
    byStage,
    history: [], // { stage, modeN, qLoss, grade, model_tag }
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
    if (d?.model_tag !== SATORI_MODEL_TAG) return;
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
      base.history = d.history.filter(r => r?.model_tag === SATORI_MODEL_TAG
        && Number.isFinite(r.qLoss) && ["ok", "mid", "bad"].includes(r.grade)).slice(-300);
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
 * Predict Mahjong Soul rank from the puzzle scorer's Q-loss (2选1 excluded).
 *   score = clamp(0, 100, round(108 - avg(min(qLoss, 2.2)) * 120))
 *   Rank thresholds live in table.js (scoreToRankMeta).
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

function resetPuzzlePicks() {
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
  if (pzLoading) {
    document.getElementById("pzLevelSel").value = pzLevel;
    return;
  }
  pzLevel = level;
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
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

// One teaching pair per answer. History retains the result on its own puzzle.
async function loadPuzzleLessonEvidence(target, pick) {
  if (target._evidence !== undefined || target._missingTable) return;
  const [ai, second] = target.ranked;
  const other = ai.action_idx === pick.action_idx ? second : pick;
  if (!other) return;
  const pair = [ai, other];
  const call = pair.some(o => ["chi", "pon", "daiminkan"].includes(o.mjai_type))
    && pair.every(o => ["chi", "pon", "daiminkan", "none", "pass"].includes(o.mjai_type));
  if (!call && !pair.every(o => o.pai && ["dahai", "reach"].includes(o.mjai_type))) return;
  target._evidence = null;
  const {human_hand, discards, melds, dora_markers, riichi_declared, round_label, seat_winds} = target.board;
  const board = {
    human_hand, discards, melds, dora_markers, riichi_declared, round_label,
    seat_winds: target._missingWinds ? undefined : seat_winds, oya: target.board.oya,
    scores: target._missingScores ? undefined : target.board.scores, live_left: target.board.live_left,
    kyotaku: target._missingSticks ? undefined : target.board.kyotaku,
    honba: target._missingHonba ? undefined : target.board.honba, reach_offsets: target.board.reach_offsets,
  };
  const action = ({mjai_type, pai, consumed}) => ({mjai_type, pai, consumed});
  const request = call ? {
    board: {...board, last_tile:target.board.last_tile, last_actor:target.board.last_actor},
    first: action(ai), other: action(other),
  } : {
    board, draws: [], ai_pai: ai.pai, user_pai: other.pai,
    evidence: target.model_tag === SATORI_MODEL_TAG && pair.every(o =>
      o.mjai_type === "dahai" && o.attribution_available !== false)
      ? pair.map(({components, p_deal_in_now}) => ({components, p_deal_in_now})) : undefined,
    ai_reach: ai.mjai_type === "reach", user_reach: other.mjai_type === "reach",
  };
  try {
    const res = await fetch(call ? "/api/puzzle_explain_call" : "/api/puzzle_explain_diff", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(request),
    });
    if (!res.ok) throw new Error(String(res.status));
    target._evidence = await res.json();
  } catch {
    target._evidence = {error:true};
  }
  if (pzData === target && pzRevealed && getPickedOptionObj()?.action_idx === pick.action_idx) renderPuzzleAnswer();
}

let rollout = null;

async function rolloutPost(path, body) {
  const res = await fetch("/api/puzzle_" + path, {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
    keepalive: path === "cancel_analysis",
  });
  const data = await res.json();
  if (!res.ok || !data.job_id) throw new Error(data.detail || "无法启动推演");
  return data.job_id;
}

function stopRollout() {
  const job = rollout;
  if (!job) return;
  rollout = null;
  // The start may still be in flight. Cancel its own ID even after navigation.
  job.id.then(job_id => rolloutPost("cancel_analysis", {job_id})).catch(() => {});
  job.target.analysis_status = job.target.analysis ? "ready" : "cancelled";
}

function pickedAlternative() {
  const pick = getPickedOptionObj();
  return puzzleGrade(pick) === "ok" ? undefined : pick?.action_idx;
}

function startRollout(n = 100) {
  if (!pzData || activeTab !== "puzzle" || !pzData.puzzle_id) return;
  const other_idx = pzRevealed ? pickedAlternative() : undefined;
  if (n === 100 && (rollout || (pzRevealed && pzData.analysis?.[other_idx ?? pzData.ranked[0].action_idx]))) return;
  stopRollout();
  const id = rolloutPost("public_rollout", {puzzle_id: pzData.puzzle_id, n, other_idx: n === 500 ? other_idx : undefined});
  rollout = {target: pzData, id, n, other_idx};
  watchRollout(rollout);
}

function submitRolloutPick() {
  const idx = pickedAlternative();
  if (!rollout) return startRollout();
  if (idx === undefined) return;
  rollout.other_idx = idx;
  watchRollout(rollout);
}

async function watchRollout(job) {
  const {target, other_idx} = job;
  const current = () => rollout === job && target === pzData && job.other_idx === other_idx;
  target.analysis_status = "computing";
  target.analysis_total = job.n;
  target.analysis_completed = 0;
  try {
    const job_id = await job.id;
    if (!current()) return;
    if (other_idx !== undefined && job.n === 100) {
      const id = await rolloutPost("select_action", {job_id, other_idx});
      if (id !== job_id) throw new Error("推演任务不匹配");
    }
    while (current()) {
      const res = await fetch("/api/puzzle_analysis/" + encodeURIComponent(job_id));
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || data.job_id !== job_id) throw new Error("推演任务不匹配");
      if (data.status === "computing") {
        target.analysis_completed = data.completed ?? 0;
        if (pzRevealed) {
          const status = document.querySelector(".pz-public-box [role=status]");
          if (status) status.textContent = rolloutStatus(target);
        }
        await new Promise(resolve => setTimeout(resolve, 500));
        continue;
      }
      if (data.status !== "ready") throw new Error(data.detail || "推演已失效");
      target.analysis = data.data;
      target.n_rollouts = data.n;
      target.analysis_status = "ready";
      if (pzRevealed) renderPuzzleAnswer();
      return;
    }
  } catch (err) {
    if (!current()) return;
    stopRollout();
    target.analysis_status = "error";
    if (pzRevealed) renderPuzzleAnswer();
    showToast(err.message);
  }
}

function triggerDeepRollout() {
  if (!pzRevealed || pzLoading) return;
  if (rollout?.n === 500 && pzData.analysis_status === "computing") {
    stopRollout();
    startRollout();
  } else startRollout(500);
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
    filters: {stage:pzStage, level:pzLevel, count:pzNumChoices},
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
  pzHistIdx = idx;
  const entry = pzHistory[idx];
  pzData = entry.data;
  pzLevel = entry.filters.level;
  pzStage = entry.filters.stage;
  pzNumChoices = entry.filters.count;
  document.getElementById("pzLevelSel").value = pzLevel;
  document.getElementById("pzScenarioSel").value = pzStage;
  document.getElementById("pzChoiceSel").value = String(pzNumChoices);
  renderPuzzleStats();
  pzBestPick = entry.bestPick;
  pzRevealed = entry.revealed;
  pzShowHiddenHands = false;
  renderPuzzle();
  startRollout();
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
  stopRollout();
  pzLoading = true;
  const prior = pzHistory[pzHistIdx];
  const before = pzData;
  resetPuzzlePicks();
  bindPuzzleHandFocus.cleanup?.();
  const filters = document.querySelectorAll("#subPuzzle select");
  filters.forEach(el => { el.disabled = true; });
  const btn = document.getElementById("genPuzzleBtn");
  btn.textContent = "生成中…";
  btn.disabled = true;
  const prevBtn = document.getElementById("prevPzBtn");
  if (prevBtn) prevBtn.disabled = true;
  const optsEl = document.getElementById("pzOptions");
  optsEl.className = "pz-options";
  optsEl.innerHTML = "";
  document.getElementById("pzAnswerPanel").textContent = {
    guided:"正在挑选适合看图练习的题目…", challenge:"正在挑选需要权衡的局面…", standard:"正在出题…",
  }[pzLevel];
  const title = document.getElementById("pzCardTitle");
  delete title.dataset.grade;
  document.getElementById("pzDefense").hidden = true;
  title.textContent = "准备下一题";
  document.getElementById("pzVerdictPill").className = "verdict-pill";
  document.getElementById("pzVerdictPill").textContent = "";
  document.getElementById("pzIntentHint").textContent = "";
  document.getElementById("pzDeepBtn").style.display = "none";
  try {
    const res = await fetch("/api/puzzle", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ stage: pzStage, num_choices: pzNumChoices, level: pzLevel }),
    });
    if (!res.ok) throw new Error(await res.text());
    const next = checkedSatori(await res.json());
    if (pzData !== before) return;
    pzData = next;
    pushPuzzleToHistory();
    renderPuzzle();
    startRollout();
  } catch (e) {
    if (pzData !== before) return;
    console.error(e);
    if (prior) {
      restorePuzzleFromHistory(pzHistIdx);
      showToast("暂时没能生成新题，已回到上一题。");
    } else {
      document.getElementById("pzAnswerPanel").textContent = "出题失败，请点「下一题」重试。";
    }
  } finally {
    pzLoading = false;
    filters.forEach(el => { el.disabled = false; });
    btn.textContent = "下一题 →";
    btn.disabled = false;
    if (prevBtn) prevBtn.disabled = pzHistIdx <= 0;
  }
}

function puzzleGradeLabel(verdict) {
  return {ok: "妙手", mid: "本手", bad: "恶手"}[verdict] || "—";
}

function togglePuzzleStatsPop() {
  toggleDockPopover("pzStatsPop");
}

function renderPuzzleStats() {
  const hist = (pzStats.history || []).filter(r => typeof r.qLoss === "number");
  const badCnt = hist.reduce((s, r) => s + (r.grade === "bad" ? 1 : 0), 0);
  const rankCnt = getRankEligibleHistory().length;
  const rank = computePredictedRank();
  const isWarmup = pzNumChoices === 2;
  const recent10 = hist.slice(-10).map(r => r.grade);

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
  const count = pzData._imported && [2, 4].includes(pzData.num_choices) ? pzData.num_choices : pzNumChoices;
  document.getElementById("pzChoiceSel").value = String(count);
  const b = pzData.board;
  const dt = b.dora_tiles;
  const freeMode = isFreePuzzle();

  const allPool = freeMode ? (pzData.all_legal || pzData.options || []) : (pzData.options || []);
  const pzCanWin = allPool.some(o => o.mjai_type === "hora");
  const revealHands = (pzShowHiddenHands && pzData.hidden_hands) ? pzData.hidden_hands : null;
  renderSharedTable("pz", b, pzData.shanten, pzData.waits, pzData.at_furiten, pzCanWin, revealHands);

  const pickedObj = pzRevealed ? getPickedOptionObj() : null;

  // Map discard option pai -> option object
  const discardOptByPai = {};
  const sourceOpts = freeMode ? (pzData.all_legal || []) : (pzData.options || []);
  for (const opt of sourceOpts) {
    if (opt.mjai_type === "dahai" && opt.pai && !discardOptByPai[opt.pai]) {
      discardOptByPai[opt.pai] = opt;
    }
  }
  const first = pzData.ranked[0];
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
        const isUserPick = pickedObj && pickedObj.mjai_type === "dahai" && pickedObj.pai === pai;
        if (isUserPick) {
          taggedPais.add(pai);
          const grade = puzzleGrade(pickedObj);
          if (grade === "ok") extra += "hint-pick ";
          tagHtml = `<span class="tile-opt-tag mine ${grade}">我选</span>`;
        } else if (first?.mjai_type === "dahai" && first.pai === pai) {
          taggedPais.add(pai);
          extra += "hint-pick ";
          tagHtml = `<span class="tile-opt-tag best" title="Satori 首选">首选</span>`;
        }
      }
    } else {
      const opt = (!taggedPais.has(pai) && discardOptByPai[pai]) ? discardOptByPai[pai] : null;
      if (opt) {
        taggedPais.add(pai);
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
        const actionText = evidenceText(puzzleActionName(opt));
        if (freeMode) {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerFreeAction(${opt.action_idx})"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${actionText}</span></button>`);
        } else {
          parts.push(`<button class="act-btn ${sm.cls}" onclick="answerPuzzle('${opt.letter}')"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${actionText}</span><span class="pz-btn-let">${opt.letter}</span></button>`);
        }
      }
    }
    pzActBar.className = "pz-action-bar" + (parts.length ? " show" : "");
    pzActBar.innerHTML = parts.join("");
  }

  // Render Option Cards inside right sidebar (hidden in free mode & once revealed)
  const optsEl = document.getElementById("pzOptions");
  const cardTitleEl = document.getElementById("pzCardTitle");
  if (!pzRevealed) {
    const scLabel = pzData.stage_cn ? ` · ${pzData.stage_cn}` : "";
    cardTitleEl.textContent = freeMode ? `自由切${scLabel}` : `你会怎么打？${scLabel}`;
  }
  optsEl.className = "pz-options" + ((pzRevealed || freeMode) ? " hidden-opts" : "");
  optsEl.innerHTML = (pzRevealed || freeMode) ? "" : pzData.options.map(opt => {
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
    return `<div class="${cls}" onclick="answerPuzzle('${opt.letter}')">
      <span class="pz-letter">${opt.letter}</span>
      ${visual}
      <div class="pz-card-body">
        <div class="pz-card-title">${evidenceText(shortTitle)}</div>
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
  const hintLbl = document.getElementById("pzIntentHint");
  const deepBtn = document.getElementById("pzDeepBtn");
  const verdictEl = document.getElementById("pzVerdictPill");
  const title = document.getElementById("pzCardTitle");
  syncRevealHandsBtn("pzRevealBtn", !!pzData.hidden_hands, pzShowHiddenHands);
  if (!pzRevealed) {
    delete title.dataset.grade;
    document.getElementById("pzDefense").hidden = true;
    ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
    if (hintLbl) hintLbl.textContent = "";
    if (deepBtn) deepBtn.style.display = "none";
    if (verdictEl) { verdictEl.className = "verdict-pill"; verdictEl.textContent = ""; }
    if (freeMode) {
      ansEl.innerHTML = `<div style="color:#9cc2b4;line-height:1.65;padding:6px 2px;">
        点击手牌或上方的动作作答。
      </div>`;
    } else {
      const letterRange = pzData.options.map(o => o.letter).join("/");
      const maxNum = pzData.options.length;
      ansEl.innerHTML = `<div style="color:#89aba0;line-height:1.55;">
        点选项或手牌作答，也可按 ${letterRange} 或 1–${maxNum}。
      </div>`;
    }
    if (pzData.practice_goal) {
      const topic = pzData.level === "guided" ? "想一想" : "本题取舍";
      const term = pzData.level === "guided" && puzzleTerms(pzData.practice_goal)[0];
      ansEl.insertAdjacentHTML("afterbegin", `<div class="pz-lesson-goal"><b>${topic}</b>${evidenceText(pzData.practice_goal)}
        ${term ? `<div class="pz-meaning">${term.term} · ${evidenceText(term.meaning)}</div>` : ""}</div>`);
    }
  } else {
    const {grade, q_loss, defensive_ok} = assessPuzzleChoice(pzData, pickedObj);
    const first = pzData.ranked[0];
    title.dataset.grade = grade;
    title.textContent = first.action_idx === pickedObj.action_idx ? "与首选一致"
      : `首选 ${puzzleActionName(first)}`;
    document.getElementById("pzDefense").hidden = !defensive_ok;
    verdictEl.className = "verdict-pill " + ({ok:"ok", mid:"partial", bad:"no"}[grade] || "");
    verdictEl.textContent = puzzleGradeLabel(grade);
    hintLbl.textContent = "ΔQ " + puzzleQText(q_loss);
    const running = rollout?.n === 500 && pzData.analysis_status === "computing";
    const available = pzData.puzzle_id;
    deepBtn.style.display = "inline-flex";
    deepBtn.disabled = !available || pzData.n_rollouts >= 500;
    deepBtn.classList.toggle("running", running);
    deepBtn.textContent = running ? "取消推演" : "500 推演";
    deepBtn.title = !available ? "此存档缺少推演所需的局面" : running ? "取消本次推演"
      : deepBtn.disabled ? "已完成 500 盘" : "按公开信息重新推演 500 盘";
    if (!ansEl.querySelector(".pz-diff-card")) ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
    const focus = document.activeElement?.closest("[data-compare], [data-term]");
    ansEl.innerHTML = puzzleDiffCard(pzData, pickedObj, dt, pzData._evidence);
    bindPuzzleEvidence(ansEl, focus);
  }
  bindPuzzleHandFocus(ansEl, pzData, oldFocus);
}

function recordPuzzleAnswer(option) {
  if (pzData._imported || pzData.model_tag !== SATORI_MODEL_TAG) return;
  const {grade, q_loss} = gradeQ(pzData.ranked[0]?.q, option?.q);
  if (!grade) return;
  const isOk = grade === "ok";
  pzStats.total += 1;
  const stBucket = pzStats.byStage[pzData.stage];
  if (stBucket) stBucket.t += 1;
  if (isOk) {
    pzStats.correct += 1;
    if (stBucket) stBucket.c += 1;
  }
  pzStats.history.push({
    stage: pzData.stage,
    model_tag: pzData.model_tag,
    modeN: isFreePuzzle() ? 0 : pzData.options.length,
    qLoss: Math.min(2.2, q_loss),
    grade,
  });
  savePuzzleStats();
  renderPuzzleStats();
}

function revealPuzzleAnswer(opt) {
  pzRevealed = true;
  submitRolloutPick();
  loadPuzzleLessonEvidence(pzData, opt);
  recordPuzzleAnswer(opt);
  renderPuzzle();
}

function answerFreeAction(actionIdx) {
  if (!pzData || pzLoading || pzRevealed || !isFreePuzzle()) return;
  const pool = pzData.all_legal || pzData.ranked || [];
  const opt = pool.find(o => o.action_idx === actionIdx);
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

