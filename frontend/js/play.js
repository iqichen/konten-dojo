let playShowHiddenHands = false;
const BOT_SPEED_KEY = "kd_bot_speed_ms";
const BOT_SPEED_MIN = 200;
const BOT_SPEED_MAX = 3000;
const BOT_SPEED_STEP = 200;

function _clampBotSpeed(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n)) return 1000;
  const snapped = Math.round(n / BOT_SPEED_STEP) * BOT_SPEED_STEP;
  return Math.max(BOT_SPEED_MIN, Math.min(BOT_SPEED_MAX, snapped));
}

let botSpeedMs = (() => {
  try {
    const raw = localStorage.getItem(BOT_SPEED_KEY);
    return raw !== null ? _clampBotSpeed(parseInt(raw, 10)) : 1000;
  } catch { return 1000; }
})();

function _renderBotSpeedVal() {
  const el = document.getElementById("playSpeedVal");
  if (el) el.textContent = (botSpeedMs / 1000).toFixed(1) + "s";
}

function setBotSpeed(ms) {
  botSpeedMs = _clampBotSpeed(ms);
  try { localStorage.setItem(BOT_SPEED_KEY, String(botSpeedMs)); } catch {}
  _renderBotSpeedVal();
  if (botTimer) scheduleBotStep();
}

function stepBotSpeed(deltaMs) {
  setBotSpeed(botSpeedMs + deltaMs);
}

document.addEventListener("DOMContentLoaded", _renderBotSpeedVal);
let playFullReviewUid = null;
let playFullReviewData = null;
let playFullReviewLoading = false;
let playFullReviewError = null;

function _resetPlayFullReview() {
  playFullReviewUid = null;
  playFullReviewData = null;
  playFullReviewLoading = false;
  playFullReviewError = null;
}

async function fetchPlayFullReview(matchUid) {
  playFullReviewUid = matchUid;
  playFullReviewData = null;
  playFullReviewError = null;
  playFullReviewLoading = true;
  try {
    const res = await fetch("/api/review_current_play", playPost());
    const d = await res.json().catch(() => ({}));
    if (playFullReviewUid !== matchUid) return;
    if (!res.ok) {
      playFullReviewError = d.detail || `复盘失败 (HTTP ${res.status})`;
    } else {
      playFullReviewData = checkedSatori(d);
      if (typeof refreshPaipuLibrary === "function") {
        refreshPaipuLibrary();
      }
    }
  } catch (e) {
    if (playFullReviewUid !== matchUid) return;
    playFullReviewError = e.message || "网络异常";
  } finally {
    if (playFullReviewUid === matchUid) {
      playFullReviewLoading = false;
      render();
    }
  }
}

function openPlayReviewMistakes(entryId, povSeat) {
  const modalBg = document.getElementById("summaryModal");
  if (modalBg) modalBg.classList.remove("show");
  if (typeof openSavedMajsoulEntry === "function") {
    openSavedMajsoulEntry(entryId, "mistakes", povSeat);
  }
}

function openPlayReviewInPaipu(entryId) {
  const modalBg = document.getElementById("summaryModal");
  if (modalBg) modalBg.classList.remove("show");
  if (typeof switchTab === "function") switchTab("paipu");
  if (typeof paipuLibExpandedId !== "undefined") paipuLibExpandedId = entryId;
  if (typeof setPaipuLibFilter === "function") {
    setPaipuLibFilter("play");
  } else if (typeof renderPaipuLibrary === "function") {
    renderPaipuLibrary();
  }
}

function togglePlayHiddenHands() {
  if (!gState || !gState.hidden_hands) return;
  playShowHiddenHands = !playShowHiddenHands;
  render();
}

function renderLiveEvalPanel() {
  renderRecentPipsPill("playStatsPill", gState?.live_eval?.recent_10);
}


// Review the completed move, even while the table advances. The current hand
// and future dora must never replace the tiles from the decision being shown.
let liveCard = null;
const LIVE_FOLD_KEY = "konten_dojo_live_coach_folded";
const LIVE_DETAIL_FOLD_KEY = "konten_dojo_live_detail_folded";
let liveFolded = false;
let liveDetailFolded = false;
try { liveFolded = localStorage.getItem(LIVE_FOLD_KEY) === "1"; } catch {}
try { liveDetailFolded = localStorage.getItem(LIVE_DETAIL_FOLD_KEY) === "1"; } catch {}

function toggleLiveCoach() {
  liveFolded = !liveFolded;
  try { localStorage.setItem(LIVE_FOLD_KEY, liveFolded ? "1" : "0"); } catch {}
  drawLiveCard();
  document.querySelector("#playCoach .pz-score-head .live-fold")?.focus({preventScroll:true});
}

function toggleLiveDetail() {
  liveDetailFolded = !liveDetailFolded;
  try { localStorage.setItem(LIVE_DETAIL_FOLD_KEY, liveDetailFolded ? "1" : "0"); } catch {}
  drawLiveCard();
  document.querySelector("#playCoach .live-detail-fold")?.focus({preventScroll:true});
}

function drawLiveCard() {
  if (!liveCard) return;
  const d = liveCard;
  const lesson = d.text || d.points?.length || d.diagram ? {
    topic:d.topic, theme:d.theme, points:d.points, tip:{lead:d.text, follow:d.plan}, diagram:d.diagram,
  } : null;
  document.getElementById("playCoach").innerHTML =
    puzzleDiffCard(d, d.pick, d.dora || [], {explanation:lesson});
}

function renderPlayCoach(d) {
  const box = document.getElementById("playCoach");
  // Keep an ongoing comparison when settlement adds the turn label.
  const key = d ? JSON.stringify({...d, summary_label:undefined}) : "";
  if (box._lastDecision === key) {
    if (liveCard && liveCard.summary_label !== d?.summary_label) {
      liveCard.summary_label = d?.summary_label;
      drawLiveCard();
    }
    return;
  }
  if (rollout?.target.live) stopRollout();
  box._lastDecision = key;
  box.hidden = !d;
  box.replaceChildren();
  liveCard = null;
  if (!d) return;
  const hasOther = d.other && actionKey(d.other) !== actionKey(d.pick);
  const ranked = !hasOther ? [d.pick] : d.agreed ? [d.pick, d.other] : [d.other, d.pick];
  liveCard = {...d, live:true, mode:"free", model_tag:d.model_tag ?? SATORI_MODEL_TAG,
    board:{human_hand:[]}, ranked};
  drawLiveCard();
  const side = document.getElementById("playSideBody");
  if (side.scrollTop > box.offsetHeight / 2) side.scrollTop = 0;
}

function lastMoveVerdict(d) {
  if (!d) return "";
  const grade = {ok:"妙手", mid:"本手", bad:"恶手"}[d.grade];
  const compare = d.agreed ? `与 ${SATORI_DISPLAY_NAME} 同选` : d.grade === "ok" ? "两手都好"
    : (d.grade === "bad" ? "建议" : "也可") + evidenceText(d.other.label);
  return `<span class="coach-inline coach-${d.grade}"><b>${grade}</b> 上手${evidenceText(d.pick.label)} · ${compare}${d.defensive_ok ? " · 防守合理" : ""}</span>`;
}

function playScoreColor(score) {
  if (!Number.isFinite(score)) return "#d5e6de";
  return score >= 85 ? "#f5c542" : score >= 75 ? "#5eead4" : score >= 62 ? "#d5e6de" : "#f87171";
}

function luckCellHtml(score, tag, summary) {
  if (!Number.isFinite(score)) return "—";
  const color = score >= 80 ? "#fde047" : score >= 62 ? "#4ade80" :
    score >= 39 ? "#cbd5e1" : score >= 21 ? "#fb923c" : "#f87171";
  const reasons = Array.isArray(summary) ? summary : [];
  const note = reasons.length ? `<br><small>${evidenceText(reasons[0])}</small>` : "";
  return `<span title="${evidenceText(reasons.join(" · "))}"><b style="color:${color}">${score}</b> <small>${evidenceText(tag || "")}</small>${note}</span>`;
}

function previewDiscard() {
  updateTableSection(document.getElementById("playHandStatus"), "");
}

function winRank(w, animate) {
  const limit = w.limit_name
    ? `<span class="mangan-stamp${animate ? " land" : ""}">${evidenceText(w.limit_name)}</span>` : "";
  const score = !w.yakuman && w.han > 0 ? `${w.han}番${w.fu > 0 ? ` ${w.fu}符` : ""}` : "";
  return limit || score ? `<span class="win-rank">${limit}${score}</span>` : "";
}

function winIndicators(label, markers, tiles, flip) {
  if (!markers?.length) return "";
  const row = (list, cls) => (list || []).map(t =>
    tileHtmlForBoard(t, [], "sm", cls + (flip ? " ura-flip" : ""), "", true)).join("");
  const to = tiles?.length ? ` → ${label === "宝指" ? "宝牌" : "里宝"} ${row(tiles, "dora")}` : "";
  return `<span class="win-indicators">${label} ${row(markers, "")}${to}</span>`;
}

function winBreakdown(r, w) {
  const {tsumo_ko:ko, tsumo_oya:oya, is_dealer:dealer} = w;
  let base = w.base_points;
  let label = `基本 ${base}`;
  if (w.is_tsumo) {
    if (!ko || (!dealer && !oya)) return "";
    base = dealer ? ko * 3 : ko * 2 + oya;
    label = dealer ? `${ko} ALL` : `${ko}/${oya}`;
  }
  if (!(base > 0)) return "";
  const extra = w.delta - base;
  const repeat = (r.honba || 0) * 300;
  const pot = (r.kyotaku || 0) * 1000;
  if (extra === repeat || extra === repeat + pot) {
    if (repeat) label += ` · 本场 +${repeat}`;
    if (extra > repeat) label += ` · 供托 +${pot}`;
  }
  return `<small>${label}</small>`;
}

function winBox(r, w, animate) {
  const ura = w.ura_markers ?? r.ura_markers;
  const uraTiles = w.ura_tiles ?? r.ura_tiles;
  const bonus = [...(r.dora_tiles || []), ...(ura?.length ? uraTiles || [] : [])];
  const tiles = (list, size) => (list || []).map(t => tileHtmlForBoard(t, bonus, size)).join("");
  const melds = (w.melds || []).map(m => `<div class="meld-group">${tiles(m.tiles, "sm")}</div>`).join("");
  const chips = (w.yaku || []).map(y => {
    const value = y.is_yakuman ? (y.yakuman_mult === 2 ? "双倍役满" : "役满") : `${y.han}番`;
    return `<span class="yaku-chip${y.is_dora || y.is_yakuman ? " gold" : ""}">${evidenceText(y.name)} <b>${value}</b></span>`;
  }).join("");
  const who = evidenceText(w.actor_name || "") + (w.is_tsumo ? " 自摸" : " 荣和 " + evidenceText(w.target_name || ""));
  return `<div class="win-box">
    <div class="win-line"><b>${who}</b>
      ${r.winners.length > 1 ? winRank(w, animate) : ""}
      ${winIndicators("宝指", r.dora_markers, r.dora_tiles, false)}
      ${winIndicators("里指", ura, uraTiles, animate)}
    </div>
    <div class="win-hand">${tiles(w.hand, "win-md")}${melds}
      ${w.win_tile ? `<span>和牌</span>${tileHtmlForBoard(w.win_tile, bonus, "win-md", "latest")}` : ""}
    </div>
    <div class="win-line">
      ${chips ? `<div class="yaku-chips">${chips}</div>` : ""}
      ${Number.isFinite(w.delta) ? `<div class="win-points delta-pos">+${w.delta}${winBreakdown(r, w)}</div>` : ""}
    </div>
  </div>`;
}

function settlementHeader(r, animate) {
  const title = evidenceText(r.round_label || "");
  if (r.is_ryukyoku) return `<h2>${title} — ${evidenceText(r.draw_label || "流局")}</h2>`;
  const winners = r.winners || [];
  const rank = winners.length === 1 ? winRank(winners[0], animate) : "";
  return `<h2 class="win-line">${title} — 和了结算${rank}</h2>` +
    winners.map(w => winBox(r, w, animate)).join("");
}

function render(suppressModal = false) {
  if (!gState) return;
  document.getElementById("modeSel").value = gState.game_mode;
  document.getElementById("diff1").value = gState.difficulties[0];
  document.getElementById("diff2").value = gState.difficulties[1];
  document.getElementById("diff3").value = gState.difficulties[2];
  if (typeof updatePlayCfgSummary === "function") updatePlayCfgSummary();

  const legal = roundIntro ? [] : gState.legal_actions || [];
  const canWin = legal.some(a => a.kind === "tsumo" || a.kind === "ron");
  const revealHands = (!roundIntro && playShowHiddenHands && gState.hidden_hands) ? gState.hidden_hands : null;
  renderSharedTable("", gState, gState.shanten, gState.waits, gState.at_furiten, canWin, revealHands, roundIntro?.tsumo);
  refreshOpponentPulses();
  syncRevealHandsBtn("playRevealBtn", !!gState.hidden_hands, playShowHiddenHands);

  const {discards:discardMap, buttons:nonDiscard} = tableActions(legal);

  // Render human hand
  const hand = gState.human_hand || [];
  const ronSet = ronDangerTiles(gState, playShowHiddenHands);
  const handEl = document.getElementById("humanHand");
  bindDiscardPreview(handEl, {statusId:"playHandStatus", previews:gState.discard_previews, enabled:() => !busy});
  updateTableSection(handEl, hand.map((pai, i) => {
    const isLastDrawn = gState.has_drawn_gap && i === hand.length - 1;
    const actIdx = physicalDiscard(legal, pai, isLastDrawn, discardMap[pai])?.idx;
    const canPlay = actIdx !== undefined && !busy;
    let extra = isLastDrawn ? "drawn-gap " : "";
    if (roundIntro?.tsumo?.actor === 0 && i === hand.length - 1) extra += "tsumo-glow ";
    extra += canPlay ? "playable play-discard " : "disabled ";
    if (ronSet.has(deakaPai(pai))) extra += "ron-danger ";
    return handTileHtml(pai, gState, extra, canPlay ? `doAction(${actIdx})` : "");
  }).join(""));

  // Render action buttons (win / riichi / call / pass), ordered so 跳过 is always last
  const bar = document.getElementById("actionBar");
  if (gState.waiting_for_bots && !gState.pending_round_summary && !gState.game_over) {
    bar.classList.remove("has-actions");
    bar.innerHTML = lastMoveVerdict(gState.last_decision) || `<span style="font-size:12px;color:#7dd3fc;">他家思考中…</span>`;
  } else if (nonDiscard.length === 0) {
    bar.classList.remove("has-actions");
    bar.innerHTML = Object.keys(discardMap).length > 0
      ? `<span style="font-size:12px;color:#99c7b7;">轮到你切牌 —— 点击下方手牌</span>`
      : "";
  } else {
    const ponCount = nonDiscard.filter(a => a.kind === "pon").length;
    const fmtCallTile = (p) => p && p.endsWith("r")
      ? `<span style="color:#fde68a;">赤${p.slice(0, -1)}</span>`
      : (Z_CN[p] || p || "");
    const fmtConsume = (arr) => (arr || []).map(fmtCallTile).join("+");

    bar.classList.add("has-actions");
    bar.innerHTML = nonDiscard.map(a => {
      let label = a.kind;
      if (a.kind === "tsumo") label = "自摸";
      else if (a.kind === "ron") label = "荣和";
      else if (a.kind === "riichi") label = "立直";
      else if (a.kind === "pon") label = ponCount > 1 ? `碰 (${fmtConsume(a.consume)})` : `碰 ${fmtCallTile(a.tile)}`;
      else if (a.kind === "chi") label = `吃 (${fmtConsume(a.consume)})`;
      else if (a.kind === "ankan") label = `暗杠 ${fmtCallTile(a.consume && a.consume[0])}`;
      else if (a.kind === "kakan") label = `加杠 ${fmtCallTile(a.tile)}`;
      else if (a.kind === "daiminkan") label = `大明杠 ${fmtCallTile(a.tile)}`;
      else if (a.kind === "kyushu") label = "九种九牌";
      else if (a.kind === "pass") label = "跳过（Esc）";
      return actionButton(a.kind, label, `doAction(${a.idx})`);
    }).join("");
  }

  // Render right sidebar panels
  const undoBtn = document.getElementById("undoPlayBtn");
  if (undoBtn) undoBtn.disabled = busy || !gState.can_undo;
  const lesson = gState.pending_round_summary?.ratings?.lesson;
  const final = lesson || gState.pending_round_summary?.final_decision;
  const label = document.getElementById("playCoachLabel");
  label.hidden = !final;
  label.textContent = final?.summary_label || (lesson ? "本局一课" : "本局末次决策");
  const comparison = lesson?.agreed ? lesson.other : lesson?.best;
  renderPlayCoach(lesson && !lesson.pick && lesson.actual && comparison
    ? {...lesson, pick:lesson.actual, other:comparison, summary_label:label.textContent}
    : final || gState.last_decision);
  renderLiveEvalPanel();

  // Modals
  const modalBg = document.getElementById("summaryModal");
  const modalEl = document.getElementById("modalContent");
  if (roundIntro || suppressModal) {
    modalBg.classList.remove("show");
    return;
  }
  if (gState.pending_round_summary) {
    const animate = animateSettlement;
    animateSettlement = false;
    const r = gState.pending_round_summary;
    let body = settlementHeader(r, animate);
    const rt = r.ratings;
    body += `<table class="score-table"><tr><th>玩家</th><th>本局变动</th><th>最新点数</th><th title="${SATORI_DISPLAY_NAME} 操作分">操作分</th><th>运气分</th></tr>`;
    for (let s = 0; s < 4; s++) {
      const d = r.deltas[s];
      const dCls = d > 0 ? "delta-pos" : (d < 0 ? "delta-neg" : "");
      const hl = s === 0 ? "background:rgba(245,197,66,0.09);" : "";
      let playCell = "—", luckCell = "—";
      if (rt) {
        const ps = rt.play_scores[s];
        const mr = rt.match_rates[s];
        const pColor = playScoreColor(ps);
        if (ps != null) playCell = `<b style="color:${pColor};">${ps}</b>` + (mr !== null && mr !== undefined ? ` <small style="color:#94a3b8;" title="本局妙手率">(${mr}%)</small>` : "");
        luckCell = luckCellHtml(rt.luck_scores?.[s], rt.luck_tags?.[s], rt.luck_summary?.[s]);
      }
      body += `<tr style="${hl}"><td>${gState.names[s]}</td><td class="${dCls}">${d > 0 ? "+" + d : d}</td><td><b>${r.scores[s]}</b></td><td>${playCell}</td><td>${luckCell}</td></tr>`;
    }
    body += `</table>`;
    if (final) body += roundLessonCard(final);
    const canRedo = gState.can_undo && lessonStep(gState) != null;
    body += `<div class="modal-footer round-footer">
      ${canRedo ? `<button class="dock-ghost-btn" onclick="redoRoundLesson()">重做这一手</button>`
        : gState.can_undo ? `<button class="dock-ghost-btn" style="padding:8px 16px;font-size:13px;" onclick="undoPlayMove()">悔棋重打</button>` : ""}
      <button class="primary" style="padding:8px 20px;font-size:14px;" onclick="nextRound()">${r.game_over ? "查看终局排名" : "继续下一局 →"}</button>
    </div>`;
    modalEl.innerHTML = body;
    modalBg.classList.add("show");
  } else if (gState.game_over) {
    const go = gState.game_over;
    const lightFirst = animateSettlement;
    animateSettlement = false;
    const st = go.human_stats;
    const mUid = go.match_uid || "cur";
    if (playFullReviewUid !== mUid) {
      fetchPlayFullReview(mUid);
    }
    const rev = (playFullReviewUid === mUid && playFullReviewData) ? playFullReviewData : null;
    const povSeat = rev ? (rev.pov_seat ?? 0) : 0;
    const revSeats = rev && Array.isArray(rev.seats) ? [...rev.seats].sort((a, b) => a.rank - b.rank) : null;
    const povRec = revSeats ? (revSeats.find(s => s.seat === povSeat) || revSeats[0]) : null;
    const archivedId = rev?.archive_ok === false ? null : rev?.archived_id;

    let body = `<h2>终局结算（${gState.game_mode === "4p-red-half" ? "南风场" : "东风场"}）</h2>`;
    if (revSeats) {
      body += `<table class="score-table"><tr><th>顺位</th><th>玩家</th><th>终局点数</th><th>操作分</th><th>运气分</th><th>恶手</th></tr>`;
      for (const s of revSeats) {
        const hl = s.seat === povSeat ? "background:rgba(245,197,66,0.12);font-weight:700;" : "";
        const pColor = playScoreColor(s.overall_play);
        const mTag = s.macro_tag ? ` <small style="color:#7dd3fc;">${s.macro_tag}</small>` : "";
        body += `<tr class="${lightFirst && s.rank === 1 ? "first-light" : ""}" style="${hl}"><td>第 ${s.rank} 位</td><td>${s.name}</td><td><b>${s.score}</b></td><td><b style="color:${pColor};">${s.overall_play ?? "—"}</b>${mTag}</td><td>${luckCellHtml(s.overall_luck, s.overall_luck_tag, s.luck_summary)}</td><td>${s.bad_moves ?? 0}</td></tr>`;
      }
      body += `</table>`;
    } else {
      body += `<table class="score-table"><tr><th>顺位</th><th>玩家</th><th>终局点数</th><th>操作分</th><th>运气分</th></tr>`;
      for (const row of go.standings) {
        const hl = row.seat === 0 ? "background:rgba(245,197,66,0.12);font-weight:700;" : "";
        body += `<tr class="${lightFirst && row.rank === 1 ? "first-light" : ""}" style="${hl}"><td>第 ${row.rank} 位</td><td>${row.name}</td><td>${row.score}</td><td><b>${row.avg_play ?? "—"}</b></td><td>${luckCellHtml(row.avg_luck, row.overall_luck_tag, row.luck_summary)}</td></tr>`;
      }
      body += `</table>`;
    }

    body += `<div class="win-box" style="font-size:13px;">
      你的本场战绩：共 <b>${st.rounds}</b> 局 ｜ 和了 <b>${st.wins}</b> (自摸 ${st.tsumos}) ｜ 放铳 <b>${st.deal_ins}</b> ｜ 立直 <b>${st.riichis}</b> ｜ 副露 <b>${st.calls}</b>
    </div>`;

    if (playFullReviewLoading) {
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(56,189,248,0.35);color:#93c5fd;">
        正在生成四家复盘与错题集…
      </div>`;
    } else if (playFullReviewError) {
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(248,113,113,0.35);color:#fca5a5;">
        四家复盘未完成：${playFullReviewError}
      </div>`;
    } else if (rev && !archivedId) {
      body += '<div class="win-box" style="color:#fca5a5;">四家复盘已完成，牌谱保存失败。</div>';
    } else if (rev && povRec) {
      const badN = povRec.bad_moves ?? 0;
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(74,222,128,0.35);">
        <b style="color:#4ade80;">四家复盘已保存至牌谱：</b>
        本场共 <b>${povRec.decisions ?? 0}</b> 手有效决策，妙手率 <b>${povRec.match_rate ?? 0}%</b>，恶手 <b style="color:${badN > 0 ? "#fca5a5" : "#4ade80"};">${badN}</b> 手。
      </div>`;
    }

    let footerBtns = "";
    if (archivedId && povRec && (povRec.bad_moves ?? 0) > 0) {
      footerBtns += `<button class="pl-mini-btn gold" style="padding:8px 16px;font-size:13px;" onclick="openPlayReviewMistakes('${archivedId}', ${povSeat})">错题(${povRec.bad_moves})</button>`;
    }
    if (archivedId) {
      footerBtns += `<button class="dock-ghost-btn" style="padding:8px 16px;font-size:13px;" onclick="openPlayReviewInPaipu('${archivedId}')">在牌谱中查看详情</button>`;
    }
    footerBtns += `<button class="primary" style="padding:8px 20px;font-size:14px;" onclick="startNewGame()">再战一场</button>`;
    body += `<div class="modal-footer">${footerBtns}</div>`;
    modalEl.innerHTML = body;
    modalBg.classList.add("show");
  } else {
    modalBg.classList.remove("show");
  }
}

function samePlayRound(before, now) {
  return !!before && !!now && !before.pending_round_summary && !before.game_over &&
    before.round_label === now.round_label && before.honba === now.honba &&
    before.oya === now.oya && !(now.turn < before.turn || now.live_left > before.live_left);
}

function opponentActions(before, now, firstSeat = 1) {
  if (!samePlayRound(before, now)) return [];
  const actions = [];
  for (let seat = firstSeat; seat <= 3; seat++) {
    if (!before.riichi_declared[seat] && now.riichi_declared[seat]) {
      actions.push({seat, kind:"riichi"});
    }
    const old = before.melds[seat] || [];
    (now.melds[seat] || []).forEach(({type}, index) => {
      // Added kan upgrades a pon in place, even if later melds already exist.
      if ((!old[index] || (old[index].type === "pon" && type === "kakan")) &&
          actionSealMeta(type).cls === "call") actions.push({seat, kind:type, index});
    });
  }
  return actions;
}

const seenSummaries = new WeakSet();
let roundIntro = null;
let animateSettlement = false;
const transientCues = new Map();

function cue(selector, name) {
  const el = document.querySelector(selector);
  if (!el || transientCues.has(el)) return;
  el.classList.add(name);
  const clear = event => {
    if (event && (event.target !== el || event.pseudoElement)) return;
    el.classList.remove(name);
    el.removeEventListener("animationend", clear);
    el.removeEventListener("animationcancel", clear);
    transientCues.delete(el);
  };
  transientCues.set(el, clear);
  el.addEventListener("animationend", clear);
  el.addEventListener("animationcancel", clear);
}

function interruptPlayEffects(redraw = true) {
  const intro = roundIntro;
  roundIntro = null;
  if (intro) clearTimeout(intro.timer);
  for (const clear of transientCues.values()) clear();
  clearOpponentCues();
  if (intro && redraw) render();
  if (redraw) {
    document.getElementById("modalContent")?.querySelectorAll(".land,.ura-flip,.first-light")
      .forEach(el => el.classList.remove("land", "ura-flip", "first-light"));
  }
  return !!intro;
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) interruptPlayEffects();
  scheduleBotStep();
});

function canStepBot() {
  return activeTab === "play" && !libraryOpen && !document.hidden &&
    gState?.waiting_for_bots && !gState.pending_round_summary && !gState.game_over;
}

function scheduleBotStep(delay = botSpeedMs) {
  clearBotTimer();
  if (canStepBot()) botTimer = setTimeout(stepBotOnce, Math.max(0, delay));
}

const lastDiscard = seat => `#river${seat} .river-row:last-child > :last-child`;
const inTenpai = state => state.shanten === 0 && !state.preview_waits && !!state.waits?.length;

function playTableChanges(before, now) {
  const indicators = state => state.dora_markers || state.dora_indicators || [];
  const count = indicators(now).length;
  if (count > indicators(before).length) cue(`#doraBox > :nth-child(${count})`, "kan-flip");
  for (let seat = 0; seat < 4; seat++) {
    const accepted = state => (state.riichi_accepted || state.riichi_declared)[seat];
    if (!accepted(before) && accepted(now)) cue(`#riichiBar${seat}`, "stick-slide");
    const river = state => state.discards?.[seat] || [];
    if (river(now).length <= river(before).length ||
        now.pending_round_summary?.winners?.some(w => !w.is_tsumo && w.target === seat)) continue;
    if (river(now).at(-1).riichi) {
      // A player can spend longer than the seal duration choosing the declaration discard.
      if (before.riichi_declared[seat]) pulseTableTile(`#river${seat} .riichi-tile`);
    } else {
      cue(lastDiscard(seat), "discard-settle");
    }
  }
  if (!inTenpai(before) && inTenpai(now)) cue("#shantenBadge .tenpai-pill", "tenpai-once");
  if (!before.at_furiten && now.at_furiten) cue("#furitenBadge .furiten-pill", "furiten-once");
}

function playRoundIntro(intro) {
  const {is_ryukyoku, draw_label, winners = []} = intro.summary;
  if (is_ryukyoku) stampSeal("center", "draw", draw_label || "流局");
  for (const w of winners) {
    stampSeal(w.actor, w.is_tsumo ? "tsumo" : "ron", w.is_tsumo ? "自摸" : "荣和");
    if (w.is_tsumo) continue;
    const i = w.is_chankan ? gState.melds[w.target].findIndex(m =>
      m.type === "kakan" && m.tiles?.[m.added_idx] === w.win_tile) : -1;
    cue(i < 0 ? lastDiscard(w.target) : `#melds${w.target} > :nth-child(${i+1}) .kan-added`, "ron-glow");
  }
  intro.timer = setTimeout(() => {
    if (roundIntro !== intro || gState?.pending_round_summary !== intro.summary) return;
    interruptPlayEffects(false);
    animateSettlement = true;
    render();
  }, is_ryukyoku ? 550 : 800);
}

// Only successful action/step responses supply a previous frame. Loads, undo,
// round changes, takeovers and recovery syncs start from a clean table.
async function afterStateUpdate(before = null, reqStart = null) {
  const visible = activeTab === "play" && !libraryOpen && !document.hidden;
  const forward = samePlayRound(before, gState);
  const actions = opponentActions(before, gState, visible ? 0 : 1);
  const summary = gState?.pending_round_summary;
  if (roundIntro && roundIntro.summary === summary && before) return;
  if (!forward || summary) interruptPlayEffects(false);
  if (visible && before && !before.pending_round_summary && !before.game_over && summary && !seenSummaries.has(summary)) {
    // The engine can already have reset its turn counter for the next hand.
    roundIntro = {summary, tsumo:summary.winners?.find(w => w.is_tsumo)};
  }
  render();
  for (const action of actions) {
    const pendingDiscard = action.kind === "riichi" && !gState.discards?.[action.seat]?.at(-1)?.riichi;
    showOpponentCue(action, visible, pendingDiscard);
  }
  if (visible && forward) playTableChanges(before, gState);
  if (summary) seenSummaries.add(summary);
  if (roundIntro) playRoundIntro(roundIntro);
  const targetDelay = botSpeedMs + (actions.some(a => a.seat !== 0) ? 500 : 0);
  const elapsed = reqStart == null ? 0 : performance.now() - reqStart;
  scheduleBotStep(targetDelay - elapsed);
}

function playPost(body = {}) {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({...body, session_id:gState?.session_id, rev:gState?.rev}),
  };
}

function acceptPlayState(data) {
  const state = checkedSatori(data);
  if (state.stale || state.session_id !== gState?.session_id) {
    clearMajsoulPlayBar();
    playShowHiddenHands = false;
    _resetPlayFullReview();
  }
  gState = state;
  if (state.stale) showToast("对局已更新，已同步最新牌面");
  return !state.stale;
}

async function stepBotOnce() {
  botTimer = null;
  if (busy || !canStepBot()) return;
  let before = gState;
  busy = true;
  const reqStart = performance.now();
  try {
    const res = await fetch("/api/step_bot", playPost());
    if (!res.ok) throw new Error(String(res.status));
    if (!acceptPlayState(await res.json())) before = null;
  } catch (err) {
    before = null;
    console.error(err);
    try {
      const state = await fetch("/api/state");
      if (!state.ok) throw new Error(String(state.status));
      acceptPlayState(await state.json());
    } catch (syncError) {
      console.error(syncError);
      scheduleBotStep(Math.max(800, botSpeedMs));
      return;
    }
  } finally {
    busy = false;
  }
  await afterStateUpdate(before, reqStart);
}

function setBrandVersion(version) {
  const badge = document.getElementById("brandVer");
  const text = "v" + version;
  if (badge && badge.textContent !== text) badge.textContent = text;
  document.title = `魂天道场 ${text} · ${SATORI_DISPLAY_NAME} 日麻训练台`;
}

let initialPlayRequest;
function ensurePlayState() {
  initialPlayRequest ??= fetchState().catch(console.error).finally(() => {
    initialPlayRequest = null;
  });
  return initialPlayRequest;
}

async function fetchState() {
  clearBotTimer();
  const before = gState;
  const res = await fetch("/api/state");
  if (!res.ok) throw new Error(String(res.status));
  const data = await res.json();
  if (before !== gState || busy) return;
  acceptPlayState(data);
  if (gState && gState.app_version) setBrandVersion(gState.app_version);
  await afterStateUpdate();
}

function roundLessonCard(d) {
  const title = evidenceText(d.summary_label || ("本局一课 · 第"+d.turn+"巡"));
  const text = evidenceText(d.text) + evidenceText(d.plan);
  const comparison = d.agreed ? d.other : d.best;
  if (!d.actual) {
    return `<div class="round-lesson"><b>${title} · ${lastMoveVerdict(d)}</b><span>${text}</span></div>`;
  }
  const row = (label,move) => `<tr><th>${label}</th><td>${evidenceText(puzzleActionName(move))}</td>
    <td>${nativePt(move.relative_pt)}</td><td>${rateText(move.attack?.total_win_prob) || "—"}</td>
    <td>${pointsText(move.attack?.expected_win_points) || "—"}</td>
    <td>${rateText(move.p_deal_in_now) || "—"}</td></tr>`;
  const verdict = puzzleGradeLabel(d.grade || puzzleGrade(d.actual));
  const comparisonKey = comparison && actionKey(comparison);
  const second = comparison && (comparisonKey == null || comparisonKey !== actionKey(d.actual))
    ? row(d.agreed ? "对照" : "建议", comparison) : "";
  return `<div class="round-lesson"><b>${title} · ${verdict}${d.topic ? " · "+evidenceText(d.topic) : ""}</b>
    <table class="score-table"><tr><th></th><th>动作</th><th>顺位分差</th><th>和牌率</th><th>和牌均点</th><th>即铳率</th></tr>
      ${row("实打",d.actual)}${second}</table><span>${text}</span></div>`;
}

// The lesson may precede the last undo snapshot. Match the native action
// and turn to the replay prefix captured before its submission.
const LESSON_STEPS_KEY = "kd_round_choices";
let roundChoices = [];
try {
  const saved = JSON.parse(sessionStorage.getItem(LESSON_STEPS_KEY));
  if (Array.isArray(saved)) roundChoices = saved.filter(c => Array.isArray(c?.ids));
} catch {}

function roundChoiceKey(state) {
  return JSON.stringify([state.replay.seed,state.replay.pov_seat,state.round_label,state.honba]);
}
function rememberChoice(state, idx) {
  const action = state.legal_actions?.find(a => a.idx === idx);
  if (!action || !state.replay?.steps) return;
  const step = state.replay.steps.length;
  const key = roundChoiceKey(state);
  roundChoices = roundChoices.filter(c => c.key === key && c.step < step);
  roundChoices.push({key, step, idx, turn:state.turn, ids:action.action_ids || [action.action_id], kind:action.kind});
  try { sessionStorage.setItem(LESSON_STEPS_KEY,JSON.stringify(roundChoices)); } catch {}
}

function lessonStep(state) {
  const lesson = state.pending_round_summary?.ratings?.lesson;
  const id = lesson?.actual?.action_id;
  if (!Number.isInteger(id) || !state.replay?.steps) return null;
  const key = roundChoiceKey(state);
  const matches = roundChoices.filter(c => c.key === key && c.turn === lesson.turn &&
    state.replay.steps[c.step]?.[state.replay.pov_seat ?? 0] === c.idx && c.ids.includes(id));
  if (lesson.actual.mjai_type === "reach") return matches.find(c => c.kind === "riichi")?.step ?? null;
  return matches.length === 1 ? matches[0].step : null;
}

async function redoRoundLesson() {
  const step = lessonStep(gState);
  if (busy || step == null || !gState.can_undo) return;
  if (rollout?.target.live) stopRollout();
  busy = true;
  try {
    const res = await fetch("/api/undo", playPost({target_step: step}));
    if (!res.ok) throw new Error(String(res.status));
    if (acceptPlayState(await res.json()) && gState.replay.steps.length !== step)
      throw new Error("Unexpected replay position");
    playShowHiddenHands = false;
  } catch (err) {
    console.error(err);
    showToast("未能回到该手，已停在最近恢复的牌面");
  } finally {
    busy = false;
    await afterStateUpdate();
  }
}

async function doAction(idx) {
  previewDiscard();
  if (busy || roundIntro || gState?.pending_round_summary) return;
  const before = gState;
  if (rollout?.target.live) stopRollout();
  clearBotTimer();
  playShowHiddenHands = false;
  busy = true;
  try {
    const reqStart = performance.now();
    const res = await fetch("/api/action", playPost({
      action_idx: idx, action_id: before?.legal_actions?.find(a => a.idx === idx)?.action_id,
    }));
    if (!res.ok) {
      const err = await res.text();
      console.error("Action failed:", err);
      showToast("操作失败，正在同步最新牌面...");
      busy = false;
      await fetchState();
      return;
    }
    const applied = acceptPlayState(await res.json());
    if (applied) rememberChoice(before, idx);
    busy = false;
    await afterStateUpdate(applied ? before : null, reqStart);
  } catch (e) {
    console.error(e);
    busy = false;
    render();
  }
}

async function requestPlayUpdate(url, body, failure, onSuccess) {
  if (busy) {
    showToast("操作处理中，请稍后重试");
    return;
  }
  if (rollout?.target.live) stopRollout();
  const interrupted = interruptPlayEffects(false);
  if (interrupted) render(true);
  const waiting = gState?.waiting_for_bots;
  clearBotTimer();
  busy = true;
  let updated = false;
  try {
    const res = await fetch(url, playPost(body));
    if (!res.ok) throw new Error(String(res.status));
    updated = acceptPlayState(await res.json());
  } catch (err) {
    console.error(err);
    showToast(failure);
  } finally {
    busy = false;
  }
  if (updated) onSuccess?.();
  if (updated && url === "/api/next_round" && gState.game_over && activeTab === "play" && !libraryOpen && !document.hidden) animateSettlement = true;
  if (updated || gState?.stale || waiting || interrupted) await afterStateUpdate();
}

async function nextRound() {
  await requestPlayUpdate("/api/next_round", null, "进入下一局失败", () => {
    playShowHiddenHands = false;
  });
}

async function undoPlayMove() {
  if (!gState?.can_undo) return;
  await requestPlayUpdate("/api/undo", null, "悔棋失败", () => {
    playShowHiddenHands = false;
    showToast("已悔棋");
  });
}

async function startNewGame() {
  const mode = document.getElementById("modeSel").value;
  const diffs = [
    document.getElementById("diff1").value,
    document.getElementById("diff2").value,
    document.getElementById("diff3").value,
  ];
  await requestPlayUpdate("/api/new_game", {
    game_mode: mode, difficulties: diffs, auto_riichi_tsumogiri: true,
  }, "新对局启动失败", () => {
    playShowHiddenHands = false;
    _resetPlayFullReview();
    if (typeof clearMajsoulPlayBar === "function") clearMajsoulPlayBar();
  });
}

async function updateDifficultiesLive() {
  const diffs = [
    document.getElementById("diff1").value,
    document.getElementById("diff2").value,
    document.getElementById("diff3").value,
  ];
  await requestPlayUpdate("/api/set_difficulty", { difficulties: diffs }, "难度更新失败");
}

let activeTab = "play";
