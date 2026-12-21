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
  if (botTimer && gState && gState.waiting_for_bots && !gState.pending_round_summary && !gState.game_over) {
    clearBotTimer();
    botTimer = setTimeout(stepBotOnce, botSpeedMs);
  }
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
    const res = await fetch("/api/review_current_play", { method: "POST" });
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

function togglePlayStatsPop() {
  toggleDockPopover("playStatsPop");
}

function renderLiveEvalPanel() {
  const el = document.getElementById("liveEvalPanel");
  const rkEl = document.getElementById("liveRankBadge");
  const le = gState && gState.live_eval;
  const recent10 = (le && le.recent_10) ? le.recent_10 : [];

  renderRecentPipsPill("playStatsPill", recent10, (ok, len) => {
    const rkTxt = le && le.current_rank ? `第 ${le.current_rank} 位 · ` : "";
    return `${rkTxt}近10手妙手 ${ok}/${len} · 点击查看实时段位详情`;
  });

  if (!le) {
    if (rkEl) rkEl.textContent = "";
    if (el) el.innerHTML = `<span style="color:#89aba0;">出牌后，Satori 会实时显示操作分与妙手率。</span>`;
    return;
  }
  if (rkEl) rkEl.textContent = `当前第 ${le.current_rank} 位`;

  const mDec = le.match_decisions || 0;
  const st = le.human_stats || {};
  const rps = le.round_play_score !== null && le.round_play_score !== undefined ? le.round_play_score : "—";

  if (el) {
    el.innerHTML = renderRankCardHtml({
      heroTitle: "实战段位",
      count: mDec,
      minUnlock: RANK_MIN_PUZZLES,
      unit: "手",
      score: le.match_play_score,
      metaLeftUnlocked: `本场 ${mDec} 手`,
      metaLeftLocked: "满 10 手解锁",
      showReset: false,
      hitCount: le.match_hits || 0,
      hitTotal: mDec,
      badCount: le.match_bad || 0,
      badTotal: mDec,
      rightRowsHtml: `
        <div class="stage-line"><span>本局</span><span><b>${rps}</b></span></div>
        <div class="stage-line"><span>和·铳</span><span><b>${st.wins || 0}</b><small>/${st.deal_ins || 0}</small></span></div>
        <div class="stage-line"><span>立·副</span><span><b>${st.riichis || 0}</b><small>/${st.calls || 0}</small></span></div>`,
      recent10,
      formLbl: "近10手",
      hideForm: true,
    });
  }
}

function togglePlayPanel(key) {
  playPanels[key] = !playPanels[key];
  const cardMap = { ukeire: "cardUkeire", hint: "cardHint" };
  const chevMap = { ukeire: "chevUkeire", hint: "chevHint" };
  const isOpen = playPanels[key];
  const card = document.getElementById(cardMap[key]);
  if (card) card.classList.toggle("collapsed", !isOpen);
  const chev = document.getElementById(chevMap[key]);
  if (chev) chev.textContent = isOpen ? "▾" : "▴";

  if (key === "ukeire") {
    if (isOpen) renderUkeirePanel();
  } else if (key === "hint") {
    if (isOpen) {
      if (
        gState &&
        !gState.pending_round_summary &&
        !gState.game_over &&
        gState.legal_actions &&
        gState.legal_actions.length > 0 &&
        (!gState.hint || !gState.hint.available)
      ) {
        askHint();
      } else {
        render();
      }
    } else {
      render();
    }
  }
}

function previewUkeire(pai) {
  if (!playPanels.ukeire) return;
  hoveredPlayPai = pai;
  renderUkeirePanel();
}

function renderUkeirePanel() {
  const el = document.getElementById("ukeirePanel");
  if (!gState || !playPanels.ukeire) return;
  let html = "";
  const umap = gState.ukeire_map || {};
  const keys = Object.keys(umap);
  const waits = gState.wait_counts || [];

  if (keys.length > 0) {
    let targetPai = (hoveredPlayPai && umap[hoveredPlayPai]) ? hoveredPlayPai : null;
    if (!targetPai) {
      // Default to the best-shanten, highest-ukeire discard
      targetPai = keys.slice().sort((a, b) => (umap[a].shanten - umap[b].shanten) || (umap[b].ukeire - umap[a].ukeire))[0];
    }
    const info = umap[targetPai];
    const shTxt = info.shanten === 0 ? "听牌" : `${info.shanten} 向听`;
    const isHover = hoveredPlayPai === targetPai;
    html += `<div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
      <span style="display:inline-flex;align-items:center;gap:5px;color:#eef5f2;font-weight:700;">
        ${isHover ? "悬停切" : "最大牌效切"} ${tileHtml(targetPai, "xs")}
      </span>
      <span class="uke-tag">${shTxt} · 进张 ${info.ukeire} 枚</span>
    </div>`;
    if (info.tiles && info.tiles.length > 0) {
      const showTiles = info.tiles.slice(0, 14);
      html += `<div class="mini-tiles-grid">` + showTiles.map(t =>
        `<div class="mini-tile-item">${tileHtml(t.pai, "xs")}<span class="mini-tile-cnt">×${t.rem}</span></div>`
      ).join("") + (info.tiles.length > 14 ? `<span style="font-size:10px;color:#8fb8aa;">+${info.tiles.length - 14}种</span>` : "") + `</div>`;
    } else {
      html += `<div style="color:#8fb8aa;margin-top:4px;">无有效进张。</div>`;
    }
  } else if (waits.length > 0) {
    const totalRem = waits.reduce((s, w) => s + w.rem, 0);
    html += `<div style="display:flex;justify-content:space-between;align-items:center;">
      <b style="color:#f5c542;">听牌中</b>
      <span class="uke-tag">剩余 ${totalRem} 枚</span>
    </div>`;
    html += `<div class="mini-tiles-grid">` + waits.map(w =>
      `<div class="mini-tile-item">${tileHtml(w.pai, "xs")}<span class="mini-tile-cnt ${w.rem === 0 ? 'zero' : ''}">剩${w.rem}</span></div>`
    ).join("") + `</div>`;
  } else {
    const shDesc = gState.shanten < 0 ? "可和牌" : (gState.shanten === 0 ? "0 向听 (可听牌)" : `当前 ${gState.shanten} 向听`);
    html += `<div style="color:#89aba0;">${shDesc}（轮到你切牌时悬停手牌看进张）。</div>`;
  }

  // Always show Riichi Genbutsu (现物) defense quick-check when any opponent is in Riichi!
  const rs = gState.riichi_safe || [];
  if (rs.length > 0) {
    html += `<div class="safe-banner">`;
    for (const r of rs) {
      html += `<div class="safe-head">对 ${r.label}(${r.wind}) 立直现物：</div>`;
      if (r.safe_tiles && r.safe_tiles.length > 0) {
        html += `<div class="mini-tiles-grid" style="margin-top:2px;margin-bottom:5px;">` +
          r.safe_tiles.map(p => tileHtml(p, "xs")).join("") + `</div>`;
      } else {
        html += `<div style="font-size:11px;color:#fca5a5;margin-bottom:4px;">手牌中无现物安牌！</div>`;
      }
    }
    html += `</div>`;
  }

  el.innerHTML = html;
}

function renderHintPanel() {
  const el = document.getElementById("hintPanel");
  const h = gState && gState.hint;
  if (!h || !h.available || !h.top || h.top.length === 0) {
    el.innerHTML = `<span style="color:#89aba0;">轮到你时显示 Satori 最推荐的五手及评分。</span>`;
    return;
  }
  el.innerHTML = h.top.map((item, i) => `
    <div class="hint-item">
      <div style="flex:1;">
        <div style="display:flex;justify-content:space-between;">
          <b>${i === 0 ? "★ " : ""}${item.label}</b>
          <span style="color:#7dd3fc;">${item.prob}% <small style="color:#94a3b8;">(Q=${puzzleQText(item.q)})</small></span>
        </div>
        <div class="hint-bar-bg"><div class="hint-bar-fill" style="width:${Math.min(100, item.prob)}%"></div></div>
      </div>
    </div>
  `).join("");
}

// Review the completed move, even while the table advances. The current hand
// and future dora must never replace the tiles from the decision being shown.
function renderPlayCoach(d) {
  const box = document.getElementById("playCoach");
  const key = d ? JSON.stringify(d) : "";
  if (box._lastDecision === key) return;
  box._lastDecision = key;
  box.hidden = !d;
  box.replaceChildren();
  if (!d) return;
  const verdict = d.grade === "ok" ? (d.agreed ? "妙手 · 选对了" : "妙手 · 两手都好")
    : d.grade === "mid" ? "本手 · 看取舍" : "恶手 · 建议调整";
  const option = (move, label) => {
    const score = Math.max(0, Math.min(100, move.score));
    const value = score < 1 ? "&lt;1" : Math.round(score);
    const tile = move.pai ? tileHtmlForBoard(move.pai, d.dora || [], "xs") : "";
    return `<div class="coach-option">
      <div><small>${label}</small><strong>${value}<small> 分</small></strong></div>
      <div class="coach-face">${tile}<b>${evidenceText(move.label)}</b></div>
      <div class="coach-track"><i style="width:${score}%"></i></div>
    </div>`;
  };
  box.className = "coach-" + d.grade;
  box.innerHTML = `<div class="coach-heading">
      <b>上手复盘 <span>第 ${d.turn} 巡</span></b><strong>${verdict}</strong>
    </div>
    <div class="coach-options" title="Satori 相对评分，首选为 100 分，不能换算成和牌率">
      ${option(d.pick, d.agreed ? "同选" : "你选")}
      ${option(d.other, d.agreed ? "另一手" : "Satori 首选")}
    </div>
    <div class="coach-reason"><b>${evidenceText(d.topic)}</b>${d.defensive_ok ? "<small>防守合理</small> · " : ""}${evidenceText(d.text)}</div>
    ${d.plan ? `<p>${evidenceText(d.plan)}</p>` : ""}
    ${puzzleDiagram(d.diagram, d.dora || [], [], false)}`;
  const side = document.getElementById("playSideBody");
  if (side.scrollTop > box.offsetHeight / 2) side.scrollTop = 0;
}

function lastMoveVerdict(d) {
  if (!d) return "";
  const grade = {ok:"妙手", mid:"本手", bad:"恶手"}[d.grade];
  const compare = d.agreed ? "与 Satori 同选" : d.grade === "ok" ? "两手都好"
    : (d.grade === "bad" ? "建议" : "也可") + evidenceText(d.other.label);
  return `<span class="coach-inline coach-${d.grade}"><b>${grade}</b> 上手${evidenceText(d.pick.label)} · ${compare}${d.defensive_ok ? " · 防守合理" : ""}</span>`;
}

function render() {
  if (!gState) return;
  document.getElementById("modeSel").value = gState.game_mode;
  document.getElementById("diff1").value = gState.difficulties[0];
  document.getElementById("diff2").value = gState.difficulties[1];
  document.getElementById("diff3").value = gState.difficulties[2];
  if (typeof updatePlayCfgSummary === "function") updatePlayCfgSummary();

  const legal = gState.legal_actions || [];
  const canWin = legal.some(a => a.kind === "tsumo" || a.kind === "ron");
  const revealHands = (playShowHiddenHands && gState.hidden_hands) ? gState.hidden_hands : null;
  renderSharedTable("", gState, gState.shanten, gState.waits, gState.at_furiten, canWin, revealHands);
  syncRevealHandsBtn("playRevealBtn", !!gState.hidden_hands, playShowHiddenHands);

  // Map legal discard actions by tile string (and keep exact idx)
  const discardMap = {};
  const nonDiscard = [];
  for (const a of legal) {
    if (a.kind === "discard") {
      if (!(a.tile in discardMap)) discardMap[a.tile] = a.idx;
    } else {
      nonDiscard.push(a);
    }
  }

  // Highlight the first discard only while the suggestion panel is expanded.
  let hintPai = null;
  if (playPanels.hint && gState.hint && gState.hint.available && gState.hint.top && gState.hint.top[0]) {
    const m = gState.hint.top[0].mjai;
    if (m && m.type === "dahai") hintPai = m.pai;
  }

  // Render human hand
  const hand = gState.human_hand || [];
  const ronSet = (playShowHiddenHands && Array.isArray(gState.ron_tiles))
    ? new Set(gState.ron_tiles)
    : null;
  hoveredPlayPai = null;
  document.getElementById("humanHand").innerHTML = hand.map((pai, i) => {
    const isLastDrawn = gState.has_drawn_gap && i === hand.length - 1;
    const actIdx = discardMap[pai];
    const canPlay = actIdx !== undefined && !busy;
    let extra = isLastDrawn ? "drawn-gap " : "";
    extra += canPlay ? "playable " : "disabled ";
    if (hintPai && pai === hintPai && canPlay) extra += "hint-pick ";
    if (ronSet && ronSet.has(deakaPai(pai))) extra += "ron-danger ";
    const htmlTile = tileHtml(pai, "lg", extra, canPlay ? `doAction(${actIdx})` : "");
    return canPlay ? htmlTile.replace("<div ", `<div onmouseenter="previewUkeire('${pai}')" `) : htmlTile;
  }).join("");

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
    const kindOrder = {
      tsumo: 0, ron: 0, riichi: 1, pon: 2, daiminkan: 3, ankan: 3, kakan: 3, chi: 4, kyushu: 5, pass: 99,
    };
    nonDiscard.sort((a, b) => (kindOrder[a.kind] ?? 50) - (kindOrder[b.kind] ?? 50));
    const ponCount = nonDiscard.filter(a => a.kind === "pon").length;
    const fmtCallTile = (p) => p && p.endsWith("r")
      ? `<span style="color:#fde68a;">赤${p.slice(0, -1)}</span>`
      : (Z_CN[p] || p || "");
    const fmtConsume = (arr) => (arr || []).map(fmtCallTile).join("+");

    bar.classList.add("has-actions");
    bar.innerHTML = nonDiscard.map(a => {
      const sm = actionSealMeta(a.kind);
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
      else if (a.kind === "pass") label = "跳过 (Esc)";
      return `<button class="act-btn ${sm.cls}" onclick="doAction(${a.idx})"><span class="act-seal ${sm.cls}">${sm.ch}</span><span>${label}</span></button>`;
    }).join("");
  }

  // Render right sidebar panels
  const undoBtn = document.getElementById("undoPlayBtn");
  if (undoBtn) undoBtn.disabled = busy || !gState.can_undo;
  if (undoBtn) undoBtn.classList.toggle("coach-retry", gState.last_decision?.grade === "bad");
  renderPlayCoach(gState.last_decision);
  if (playPanels.hint) renderHintPanel();
  renderLiveEvalPanel();
  renderUkeirePanel();

  // Modals
  const modalBg = document.getElementById("summaryModal");
  const modalEl = document.getElementById("modalContent");
  if (gState.pending_round_summary) {
    const r = gState.pending_round_summary;
    let body = `<h2>${r.round_label} — ${r.is_ryukyoku ? "流局" : "和了结算"}</h2>`;
    if (!r.is_ryukyoku) {
      const sumDora = [...(r.dora_tiles || []), ...(r.ura_tiles || [])];
      for (const w of r.winners) {
        const who = w.is_tsumo ? `${w.actor_name} 自摸` : `${w.actor_name} 荣和 ${w.target_name}`;
        const hHtml = w.hand.map(t => tileHtmlForBoard(t, sumDora, "win-md")).join("");
        const mHtml = w.melds.map(m => `<div class="meld-group">${m.tiles.map(t => tileHtmlForBoard(t, sumDora, "sm")).join("")}</div>`).join("");
        body += `<div class="win-box">
          <div style="margin-bottom:8px;font-size:15px;"><b>${who}</b> <span class="delta-pos">+${w.delta}</span></div>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <div style="display:flex;gap:2px;flex-wrap:wrap;">${hHtml}</div>
            ${w.win_tile ? `<span style="color:#f5c542;font-size:12px;">和牌:</span>${tileHtmlForBoard(w.win_tile, sumDora, "win-md", "latest")}` : ""}
            <div class="melds-wrap">${mHtml}</div>
          </div>
        </div>`;
      }
      if (r.dora_markers && r.dora_markers.length > 0) {
        body += `<div style="margin-bottom:6px;font-size:12px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span class="dora-lbl">宝指</span>${r.dora_markers.map(t => tileHtmlForBoard(t, sumDora, "sm", "", "", true)).join("")}
          <span class="dora-lbl gold" style="margin-left:6px;">宝牌</span>${(r.dora_tiles || []).map(t => tileHtmlForBoard(t, sumDora, "sm", "dora", "", true)).join("")}
        </div>`;
      }
      if (r.ura_markers && r.ura_markers.length > 0) {
        body += `<div style="margin-bottom:10px;font-size:12px;display:flex;align-items:center;gap:6px;">
          <span class="dora-lbl">里指</span>${r.ura_markers.map(t => tileHtmlForBoard(t, sumDora, "sm", "", "", true)).join("")}
          <span class="dora-lbl gold" style="margin-left:6px;">里宝</span>${(r.ura_tiles || []).map(t => tileHtmlForBoard(t, sumDora, "sm", "dora", "", true)).join("")}
        </div>`;
      }
    }
    const rt = r.ratings;
    body += `<table class="score-table"><tr><th>玩家</th><th>本局变动</th><th>最新点数</th><th>操作分 (Satori)</th><th>运气分</th></tr>`;
    for (let s = 0; s < 4; s++) {
      const d = r.deltas[s];
      const dCls = d > 0 ? "delta-pos" : (d < 0 ? "delta-neg" : "");
      const hl = s === 0 ? "background:rgba(245,197,66,0.09);" : "";
      let playCell = "—", luckCell = "—";
      if (rt) {
        const ps = rt.play_scores[s];
        const mr = rt.match_rates[s];
        const pColor = ps >= 85 ? "#4ade80" : (ps >= 68 ? "#f5c542" : "#f87171");
        playCell = `<b style="color:${pColor};">${ps}</b>` + (mr !== null && mr !== undefined ? ` <small style="color:#94a3b8;">(${mr}%)</small>` : "");
        const ls = rt.luck_scores[s];
        const lt = rt.luck_tags[s] || "";
        const lColor = ls >= 90 ? "#fde047" : (ls >= 75 ? "#f5c542" : (ls >= 60 ? "#cbd5e1" : (ls >= 45 ? "#c084fc" : "#f87171")));
        luckCell = `<b style="color:${lColor};">${ls}</b> <small style="color:#94a3b8;">${lt}</small>`;
      }
      body += `<tr style="${hl}"><td>${gState.names[s]}</td><td class="${dCls}">${d > 0 ? "+" + d : d}</td><td><b>${r.scores[s]}</b></td><td>${playCell}</td><td>${luckCell}</td></tr>`;
    }
    body += `</table>`;
    if (r.final_decision) {
      const d = r.final_decision;
      body += `<div class="round-lesson"><b>${lastMoveVerdict(d)}</b>
        <span>${evidenceText(d.text)}${evidenceText(d.plan)}</span></div>`;
    } else if (rt?.lesson) {
      const { turn, tile, source, action, text } = rt.lesson;
      // Only the tile in question. Settlement dora can include later kan and ura.
      const face = tileHtmlForBoard(tile, [], "xs");
      const moment = source
        ? `${evidenceText(source)}打 ${face} ${evidenceText(action)}`
        : `第 ${evidenceText(turn)} 巡 · 你打 ${face}`;
      body += `<div class="round-lesson"><b>${moment}</b><span>${evidenceText(text)}</span></div>`;
    }
    body += `<div class="modal-footer round-footer">
      ${gState.can_undo ? `<button class="dock-ghost-btn" style="padding:8px 16px;font-size:13px;" onclick="undoPlayMove()">悔棋重打</button>` : ""}
      <button class="primary" style="padding:8px 20px;font-size:14px;" onclick="nextRound()">${r.game_over ? "查看终局排名" : "继续下一局 →"}</button>
    </div>`;
    modalEl.innerHTML = body;
    modalBg.classList.add("show");
  } else if (gState.game_over) {
    const go = gState.game_over;
    const st = go.human_stats;
    const mUid = go.match_uid || "cur";
    if (playFullReviewUid !== mUid) {
      fetchPlayFullReview(mUid);
    }
    const rev = (playFullReviewUid === mUid && playFullReviewData) ? playFullReviewData : null;
    const povSeat = rev ? (rev.pov_seat ?? 0) : 0;
    const revSeats = rev && Array.isArray(rev.seats) ? [...rev.seats].sort((a, b) => a.rank - b.rank) : null;
    const povRec = revSeats ? (revSeats.find(s => s.seat === povSeat) || revSeats[0]) : null;
    const archivedId = rev ? rev.archived_id : null;

    let body = `<h2>终局结算（${gState.game_mode === "4p-red-half" ? "南风场" : "东风场"}）</h2>`;
    if (revSeats) {
      body += `<table class="score-table"><tr><th>顺位</th><th>玩家</th><th>终局点数</th><th>操作分</th><th>运气分</th><th>恶手</th></tr>`;
      for (const s of revSeats) {
        const hl = s.seat === povSeat ? "background:rgba(245,197,66,0.12);font-weight:700;" : "";
        const pColor = s.overall_play >= 85 ? "#4ade80" : (s.overall_play >= 72 ? "#fde68a" : "#fca5a5");
        const lColor = s.overall_luck >= 90 ? "#fde047" : (s.overall_luck >= 75 ? "#f5c542" : (s.overall_luck >= 60 ? "#cbd5e1" : (s.overall_luck >= 45 ? "#c084fc" : "#f87171")));
        const mTag = s.macro_tag ? ` <small style="color:#7dd3fc;">${s.macro_tag}</small>` : "";
        const lTag = s.overall_luck_tag ? ` <small style="color:#94a3b8;">${s.overall_luck_tag}</small>` : "";
        body += `<tr style="${hl}"><td>第 ${s.rank} 位</td><td>${s.name}</td><td><b>${s.score}</b></td><td><b style="color:${pColor};">${s.overall_play}</b>${mTag}</td><td><b style="color:${lColor};">${s.overall_luck}</b>${lTag}</td><td>${s.bad_moves ?? 0}</td></tr>`;
      }
      body += `</table>`;
    } else {
      body += `<table class="score-table"><tr><th>顺位</th><th>玩家</th><th>终局点数</th><th>场均操作分</th><th>场均运气分</th></tr>`;
      for (const row of go.standings) {
        const hl = row.seat === 0 ? "background:rgba(245,197,66,0.12);font-weight:700;" : "";
        body += `<tr style="${hl}"><td>第 ${row.rank} 位</td><td>${row.name}</td><td>${row.score}</td><td><b>${row.avg_play ?? "—"}</b></td><td><b>${row.avg_luck ?? "—"}</b></td></tr>`;
      }
      body += `</table>`;
    }

    body += `<div class="win-box" style="font-size:13px;">
      你的本场战绩：共 <b>${st.rounds}</b> 局 ｜ 和了 <b>${st.wins}</b> (自摸 ${st.tsumos}) ｜ 放铳 <b>${st.deal_ins}</b> ｜ 立直 <b>${st.riichis}</b> ｜ 副露 <b>${st.calls}</b>
    </div>`;

    if (playFullReviewLoading) {
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(56,189,248,0.35);color:#93c5fd;">
        正在自动生成四家深度复盘与错题本并归档至牌谱库…
      </div>`;
    } else if (playFullReviewError) {
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(248,113,113,0.35);color:#fca5a5;">
        四家复盘未完成：${playFullReviewError}
      </div>`;
    } else if (rev && povRec) {
      const badN = povRec.bad_moves ?? 0;
      body += `<div class="win-box" style="font-size:12px;border-color:rgba(74,222,128,0.35);">
        <b style="color:#4ade80;">四家深度复盘已归档至牌谱库：</b>
        本场共 <b>${povRec.decisions ?? 0}</b> 手有效决策，一致率 <b>${povRec.match_rate ?? 0}%</b>，恶手 <b style="color:${badN > 0 ? "#fca5a5" : "#4ade80"};">${badN}</b> 手。
      </div>`;
    }

    let footerBtns = "";
    if (archivedId && povRec && (povRec.bad_moves ?? 0) > 0) {
      footerBtns += `<button class="pl-mini-btn gold" style="padding:8px 16px;font-size:13px;" onclick="openPlayReviewMistakes('${archivedId}', ${povSeat})">错题本 (${povRec.bad_moves})</button>`;
    }
    if (archivedId) {
      footerBtns += `<button class="dock-ghost-btn" style="padding:8px 16px;font-size:13px;" onclick="openPlayReviewInPaipu('${archivedId}')">在牌谱中查看详情</button>`;
    }
    footerBtns += `<button class="primary" style="padding:8px 20px;font-size:14px;" onclick="startNewGame()">再来一盘</button>`;
    body += `<div class="modal-footer">${footerBtns}</div>`;
    modalEl.innerHTML = body;
    modalBg.classList.add("show");
  } else {
    modalBg.classList.remove("show");
  }
}

async function afterStateUpdate() {
  render();
  clearBotTimer();
  if (gState && gState.waiting_for_bots && !gState.pending_round_summary && !gState.game_over) {
    botTimer = setTimeout(stepBotOnce, botSpeedMs);
    return;
  }
  if (
    gState &&
    playPanels.hint &&
    !gState.pending_round_summary &&
    !gState.game_over &&
    gState.legal_actions &&
    gState.legal_actions.length > 0
  ) {
    await askHint();
  }
}

async function stepBotOnce() {
  botTimer = null;
  if (busy || !gState || !gState.waiting_for_bots || gState.pending_round_summary || gState.game_over) return;
  busy = true;
  try {
    const res = await fetch("/api/step_bot", { method: "POST" });
    if (!res.ok) throw new Error(String(res.status));
    gState = checkedSatori(await res.json());
  } catch (err) {
    console.error(err);
    try {
      const state = await fetch("/api/state");
      if (!state.ok) throw new Error(String(state.status));
      gState = checkedSatori(await state.json());
    } catch (syncError) {
      console.error(syncError);
      botTimer = setTimeout(stepBotOnce, Math.max(800, botSpeedMs));
      return;
    }
  } finally {
    busy = false;
  }
  await afterStateUpdate();
}

async function fetchState() {
  clearBotTimer();
  const res = await fetch("/api/state");
  if (!res.ok) throw new Error(String(res.status));
  gState = checkedSatori(await res.json());
  if (gState && gState.app_version) {
    const vStr = "v" + gState.app_version;
    const bv = document.getElementById("brandVer");
    if (bv) bv.textContent = vStr;
    document.title = `魂天道场 ${vStr} · ${SATORI_MODEL_TAG} 日麻训练台`;
  }
  await afterStateUpdate();
}

async function doAction(idx) {
  if (busy) return;
  clearBotTimer();
  playShowHiddenHands = false;
  busy = true;
  try {
    const res = await fetch("/api/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action_idx: idx }),
    });
    if (!res.ok) {
      const err = await res.text();
      console.error("Action failed:", err);
      alert("操作失败，正在同步最新牌面...");
      busy = false;
      await fetchState();
      return;
    }
    gState = checkedSatori(await res.json());
    busy = false;
    await afterStateUpdate();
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
  const waiting = gState?.waiting_for_bots;
  clearBotTimer();
  busy = true;
  let updated = false;
  try {
    const options = { method: "POST" };
    if (body) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const res = await fetch(url, options);
    if (!res.ok) throw new Error(String(res.status));
    gState = checkedSatori(await res.json());
    updated = true;
  } catch (err) {
    console.error(err);
    showToast(failure);
  } finally {
    busy = false;
  }
  if (updated) onSuccess?.();
  if (updated || waiting) await afterStateUpdate();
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

let playHintGen = 0;
async function askHint() {
  if (!gState) return;
  const state = gState;
  const gen = ++playHintGen;
  const key = () => JSON.stringify([gState?.round_label, gState?.replay?.steps?.length]);
  const reqKey = key();
  try {
    const res = await fetch("/api/hint", { method: "POST" });
    if (!res.ok) throw new Error(String(res.status));
    const hint = await res.json();
    if (gen !== playHintGen || state !== gState || key() !== reqKey) return;
    gState.hint = hint.available ? checkedSatori(hint) : hint;
    if (playPanels.hint) render();
  } catch (err) {
    console.error(err);
  }
}

/* ==================== 一念之间 (Puzzle Mode) ==================== */
let activeTab = "play";
