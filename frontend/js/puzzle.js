let pzStage = "all";
let pzLevel = "gold";
const PZ_TOPICS = {
  silver: {basic_eff:"基础牌效", safe_fold:"现物避铳"},
  gold: {shape_value:"好形打点", call:"鸣牌判断", riichi:"立直抉择"},
  jade: {push_fold:"攻守押引", defense:"无现避铳"},
  throne: {counter_intuitive:"逆直觉切", all_last:"南四决胜"},
};

function syncPuzzleRoom(level, stage) {
  pzLevel = Object.hasOwn(PZ_TOPICS, level) ? level : "gold";
  const topics = {all:"本场综合", ...PZ_TOPICS[pzLevel]};
  pzStage = Object.hasOwn(topics, stage) ? stage : "all";
  document.getElementById("pzLevelSel").value = pzLevel;
  const sel = document.getElementById("pzStageSel");
  sel.replaceChildren(...Object.entries(topics).map(([key, text]) => new Option(text, key)));
  sel.value = pzStage;
}

function initPuzzleRoom(level, stage) {
  const aliases = {guided:"silver", standard:"gold", challenge:"jade"};
  if (Object.hasOwn(aliases, level)) level = aliases[level];
  if (stage === "early" || stage === "efficiency") stage = level === "gold" ? "shape_value" : "basic_eff";
  if (stage === "mid") stage = "all";
  if (stage === "late") stage = "defense";
  // A topic-only link can identify its room. Explicit room selections take priority.
  if (!level) level = Object.keys(PZ_TOPICS).find(key => Object.hasOwn(PZ_TOPICS[key], stage));
  syncPuzzleRoom(level, stage);
}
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
  syncPuzzleRoom(level, pzStage);
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
}

function setPuzzleStage(st) {
  pzStage = st;
  const sel = document.getElementById("pzStageSel");
  if (sel && sel.value !== st) sel.value = st;
  if (msJob) exitMajsoulQueue(true);
  loadPuzzle(true);
}

function setPuzzleChoices(n) {
  pzNumChoices = n;
  const sel = document.getElementById("pzChoiceSel");
  if (sel && parseInt(sel.value, 10) !== n) sel.value = String(n);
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
  if (!res.ok || !data.job_id) throw new Error(data.detail || "无法启动模拟");
  return data.job_id;
}

function stopRollout(preserveBase = false) {
  const job = rollout;
  if (!job) return;
  rollout = null;
  // The start may still be in flight. Cancel its own ID even after navigation.
  const cancel = job_id => rolloutPost("cancel_analysis", {job_id});
  const keepBase = preserveBase && job.done && job.n === 80 && job.job_id && job.job_id === job.target._base80JobId;
  if (!keepBase) {
    (job.job_id ? cancel(job.job_id) : job.id.then(cancel)).catch(() => {});
  }
  job.target.analysis_status = job.target.analysis ? "ready" : "cancelled";
  if (job.target.live) {
    job.target.analysis_total = null;
    drawLiveCard();
  }
}

function pickedAlternative() {
  const pick = getPickedOptionObj();
  const first = pzData?.ranked?.[0];
  if (!pick || pick.action_idx === first?.action_idx) return pzData?.ranked?.[1]?.action_idx;
  return pick.action_idx;
}

function startRollout(n = 80) {
  if (libraryOpen || !pzData || activeTab !== "puzzle" || !pzData.puzzle_id) return;
  const other_idx = pzRevealed ? pickedAlternative() : undefined;
  if (n === 80 && (rollout || (pzRevealed && pzData.analysis?.[other_idx ?? pzData.ranked[0].action_idx]))) return;
  stopRollout(n === 500);
  launchRollout(pzData, n, other_idx);
}

function launchRollout(target, n, other_idx) {
  const id = rolloutPost("public_rollout", {
    puzzle_id: target.puzzle_id, n, other_idx: n === 500 ? other_idx : undefined,
    base_job_id: n === 500 ? target._base80JobId : undefined,
  });
  rollout = {target, id, n, other_idx};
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
  const current = () => rollout === job && target === (target.live ? liveCard : pzData) && job.other_idx === other_idx;
  const refresh = () => {
    if (target.live) drawLiveCard();
    else if (pzRevealed) renderPuzzleAnswer();
  };
  job.done = false;
  target.analysis_status = "computing";
  target.analysis_total = job.n;
  target.analysis_completed = job.n === 500 && target.n_rollouts === 80 && target._base80JobId ? 80 : 0;
  try {
    const job_id = await job.id;
    if (!current()) return;
    job.job_id = job_id;
    if (other_idx !== undefined && job.n === 80) {
      const id = await rolloutPost("select_action", {job_id, other_idx});
      if (id !== job_id) throw new Error("模拟任务不匹配");
    }
    while (current()) {
      const res = await fetch("/api/puzzle_analysis/" + encodeURIComponent(job_id));
      const data = await res.json();
      if (!current()) return;
      if (!res.ok || data.job_id !== job_id) throw new Error("模拟任务不匹配");
      if (data.status === "computing") {
        target.analysis_completed = data.completed ?? 0;
        if (target.live || pzRevealed) {
          const panel = target.live ? "#playCoach" : "#pzAnswerPanel";
          const status = document.querySelector(panel + " .pz-public-head [role=status]");
          if (status) status.textContent = rolloutStatus(target);
        }
        await new Promise(resolve => setTimeout(resolve, 500));
        continue;
      }
      if (data.status !== "ready") throw new Error(data.detail || "模拟已失效");
      job.done = true;
      if (data.n === 80) target._base80JobId = job_id;
      target.analysis = data.data;
      target.n_rollouts = data.n;
      target.analysis_status = "ready";
      if (target.live) rollout = null;
      refresh();
      return;
    }
  } catch (err) {
    if (!current()) return;
    stopRollout();
    target.analysis_status = "error";
    refresh();
    showToast(err.message);
  }
}

function triggerDeepRollout(live = false, n = 500) {
  if (live) {
    if (libraryOpen || activeTab !== "play" || !liveCard?.puzzle_id || liveCard.n_rollouts === 500) return;
    if (rollout?.target === liveCard) return stopRollout();
    if (busy && !gState?.waiting_for_bots) return;
    launchRollout(liveCard, n, liveCard.ranked[1].action_idx);
    drawLiveCard();
    return;
  }
  if (!pzRevealed || pzLoading) return;
  if (rollout?.target === pzData && pzData.analysis_status === "computing") {
    const resume = rollout.n === 500;
    stopRollout();
    if (resume) startRollout();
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
  clearOpponentCues("pz");
  lastRenderedPuzzle = pzData = entry.data;
  syncPuzzleRoom(entry.filters.level, entry.filters.stage);
  pzNumChoices = entry.filters.count;
  document.getElementById("pzChoiceSel").value = String(pzNumChoices);
  renderPuzzleStats();
  pzBestPick = entry.bestPick;
  pzRevealed = entry.revealed;
  pzShowHiddenHands = false;
  startRollout();
  renderPuzzle();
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
  clearOpponentCues("pz");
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
    silver:"正在挑选思路清晰的局面…",
    gold:"正在挑选实战局面…",
    jade:"正在挑选需要权衡攻守的局面…",
    throne:"正在挑选需要细看取舍的局面…",
  }[pzLevel];
  document.getElementById("pzCardTitle").textContent = "准备下一题";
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

function renderPuzzleStats() {
  renderRecentPipsPill("pzStatsPill", recentGrades);
}

function getPickedOptionObj() {
  if (!pzData || pzBestPick === null) return null;
  if (isFreePuzzle()) {
    const pool = pzData.all_legal || pzData.ranked || [];
    return pool.find(o => o.action_idx === pzBestPick) || null;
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

  if (lastRenderedPuzzle !== pzData) {
    clearOpponentCues("pz");
    lastRenderedPuzzle = pzData;
    if (!pzRevealed) pulsePuzzleTrigger(pzData.trigger_cue, b);
  }
  const {discards:discardOptByPai, buttons} = tableActions(allPool);
  const first = pzData.ranked[0];
  const taggedPais = new Set();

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
    if (clickJs || (discardOptByPai[pai] && (previews?.[pai] || previews?.[deaka(pai)]))) extra += "play-discard ";
    return `<div class="hand-slot">${tagHtml}${tileHtmlForBoard(pai, dt, "lg", extra, clickJs)}</div>`;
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
        const click = freeMode ? `answerFreeAction(${opt.action_idx})` : `answerPuzzle('${opt.letter}')`;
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
    const topic = PZ_TOPICS[pzData.level]?.[pzData.stage] || pzData.stage_cn;
    const scLabel = topic ? ` · ${topic}` : "";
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
  syncRevealHandsBtn("pzRevealBtn", !!pzData.hidden_hands, pzShowHiddenHands);
  if (!pzRevealed) {
    ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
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
      const topic = pzData.level === "silver" ? "想一想" : "本题取舍";
      const term = pzData.level === "silver" && puzzleTerms(pzData.practice_goal)[0];
      ansEl.insertAdjacentHTML("afterbegin", `<div class="pz-lesson-goal"><b>${topic}</b>${evidenceText(pzData.practice_goal)}
        ${term ? `<div class="pz-meaning">${term.term} · ${evidenceText(term.meaning)}</div>` : ""}</div>`);
    }
  } else {
    if (!ansEl.querySelector(".pz-diff-card")) ansEl.closest(".pz-scroll-wrap").scrollTop = 0;
    const focus = document.activeElement?.closest("[data-compare], [data-term]");
    ansEl.innerHTML = puzzleDiffCard(pzData, pickedObj, dt, pzData._evidence);
    bindPuzzleEvidence(ansEl, focus);
  }
  bindPuzzleHandFocus(ansEl, pzData, oldFocus);
}

function recordPuzzleAnswer(option) {
  if (pzData._imported || pzData.model_tag !== SATORI_MODEL_TAG) return;
  const {grade} = gradeQ(pzData.ranked[0]?.q, option?.q);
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
  submitRolloutPick();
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

