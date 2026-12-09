const Z_CN = { E:"东", S:"南", W:"西", N:"北", P:"白", F:"发", C:"中" };
const DIFF_OPTS = [
  ["konten", "魂天"],
  ["saint",  "雀圣"],
  ["master", "雀豪"],
  ["expert", "雀杰"],
];

let gState = null;
let hoveredPlayPai = null;
const playPanels = { ukeire: true, eval: true, hint: false };
let modelTagStr = "Mortal-S42";
let busy = false;
let botTimer = null;

function clearBotTimer() {
  if (botTimer !== null) {
    clearTimeout(botTimer);
    botTimer = null;
  }
}

function tileSvgName(pai) {
  const zMap = { E: "Ton", S: "Nan", W: "Shaa", N: "Pei", P: "Haku", F: "Hatsu", C: "Chun" };
  if (zMap[pai]) return zMap[pai] + ".svg";
  const isRed = pai.endsWith("r");
  const d = deaka(pai);
  const suitMap = { m: "Man", p: "Pin", s: "Sou" };
  return isRed ? `${suitMap[d[1]]}${d[0]}-Dora.svg` : `${suitMap[d[1]]}${d[0]}.svg`;
}

function initSelectors() {
  for (const id of ["diff1", "diff2", "diff3"]) {
    const sel = document.getElementById(id);
    sel.innerHTML = DIFF_OPTS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
    sel.addEventListener("change", () => {
      updateDifficultiesLive();
      if (typeof updatePlayCfgSummary === "function") updatePlayCfgSummary();
    });
  }
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toastMsg");
  el.textContent = msg;
  el.classList.add("show");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
}

function deaka(p) { return p && p.endsWith("r") ? p.slice(0, -1) : p; }

function tileHtmlForBoard(pai, doraTiles, size="sm", extraCls="", onClickJs="", skipDoraGlow=false) {
  if (!pai) return "";
  const isRed = pai.endsWith("r");
  const d = deaka(pai);
  const isDora = !skipDoraGlow && doraTiles && doraTiles.includes(d);
  let cls = `tile ${size} `;
  if (isRed) cls += "red5 ";
  if (isDora) cls += "dora ";
  cls += extraCls;
  const clickAttr = onClickJs ? `onclick="${onClickJs}"` : "";
  return `<div class="${cls}" data-tile-key="${d}" ${clickAttr} title="${pai}"><img src="/static/tiles/${tileSvgName(pai)}" alt="${pai}" /></div>`;
}

function initHandHoverHighlight(handId, viewId) {
  const handEl = document.getElementById(handId);
  const viewEl = document.getElementById(viewId);
  if (!handEl || !viewEl) return;
  let activeTile = null;
  const clear = () => {
    activeTile = null;
    viewEl.querySelectorAll(".tile.same-hi").forEach(el => el.classList.remove("same-hi"));
  };
  handEl.addEventListener("mouseover", (e) => {
    const tile = e.target.closest(".tile[data-tile-key]");
    if (!tile || !handEl.contains(tile) || tile === activeTile) return;
    clear();
    activeTile = tile;
    const key = tile.dataset.tileKey;
    viewEl.querySelectorAll(
      `.river-box .tile[data-tile-key="${key}"], .melds-wrap .tile[data-tile-key="${key}"], .side-melds .tile[data-tile-key="${key}"], .corner-dora .tile[data-tile-key="${key}"]`
    ).forEach(el => el.classList.add("same-hi"));
  });
  handEl.addEventListener("mouseleave", clear);
}

function actionSealMeta(kind) {
  if (kind === "tsumo" || kind === "ron" || kind === "hora") return { ch: "和", cls: "win" };
  if (kind === "riichi" || kind === "reach") return { ch: "立", cls: "riichi" };
  if (kind === "pon") return { ch: "碰", cls: "call" };
  if (kind === "chi") return { ch: "吃", cls: "call" };
  if (kind === "ankan" || kind === "kakan" || kind === "daiminkan") return { ch: "杠", cls: "call" };
  if (kind === "kyushu" || kind === "ryukyoku") return { ch: "流", cls: "pass" };
  return { ch: "过", cls: "pass" };
}

function tileHtml(pai, size="sm", extraCls="", onClickJs="", skipDoraGlow=false) {
  const dt = gState ? gState.dora_tiles : null;
  return tileHtmlForBoard(pai, dt, size, extraCls, onClickJs, skipDoraGlow);
}

const TILE_BACK_KEY = "konten_dojo_tile_back_v1";
function setTileBack(color) {
  const valid = ["red", "green", "amber", "blue", "black"];
  const c = valid.includes(color) ? color : "red";
  document.body.dataset.tileBack = c;
  try { localStorage.setItem(TILE_BACK_KEY, c); } catch (_) {}
  document.querySelectorAll(".back-dot").forEach(btn => {
    btn.classList.toggle("active", btn.dataset.back === c);
  });
}
function initTileBack() {
  const dots = [
    ["red", "朱红"], ["green", "翡翠绿"], ["amber", "琥珀黄"], ["blue", "宝蓝"], ["black", "黑金"],
  ].map(([c, t]) => `<button class="back-dot c-${c}" data-back="${c}" onclick="setTileBack('${c}')" title="${t}"></button>`).join("");
  document.querySelectorAll(".corner-back").forEach(el => {
    el.innerHTML = `<span class="back-picker-lbl">牌背</span>${dots}`;
  });
  let saved = "red";
  try { saved = localStorage.getItem(TILE_BACK_KEY) || "red"; } catch (_) {}
  setTileBack(saved);
}

/** Shared Tenhou-style wide table renderer used by BOTH 实战练习 (prefix="") and 一念之间 (prefix="pz"). */
function renderSharedTable(prefix, board, shanten, waits, atFuriten, canWin = false, revealHands = null) {
  const id = (base) => prefix ? prefix + base[0].toUpperCase() + base.slice(1) : base;
  const dt = board.dora_tiles || [];

  document.getElementById(id("roundTitle")).textContent = board.round_label;
  document.getElementById(id("liveLeft")).textContent = board.live_left;
  document.getElementById(id("kyotaku")).textContent = board.kyotaku;
  const honbaEl = document.getElementById(id("honbaVal"));
  if (honbaEl) honbaEl.textContent = board.honba;

  // Compact top-left Dora Indicator strip (standard 5 slots: 1 initial + up to 4 Kan)
  const markers = (board.dora_markers || []).slice(0, 5);
  let doraHtml = markers.map(m => tileHtmlForBoard(m, dt, "dora-sm", "", "", true)).join("");
  for (let i = markers.length; i < 5; i++) {
    doraHtml += `<div class="tile dora-sm back"></div>`;
  }
  document.getElementById(id("doraBox")).innerHTML = doraHtml;

  // Helper: render meld with authentic called-tile position (上家/对家/下家), kakan stacked pair & ankan hidden ends
  const renderMeld = (m, seat) => {
    const isSide = (seat === 1 || seat === 3);
    const isAnkan = m.type === "ankan";
    const isKakan = m.type === "kakan";
    const rawTiles = m.tiles || [];
    let cIdx = (typeof m.called_idx === "number") ? m.called_idx : -1;
    if (!isAnkan && cIdx < 0 && m.called) {
      cIdx = m.type === "chi" ? 0 : rawTiles.indexOf(m.called);
    }
    if (isKakan && cIdx < 0) cIdx = 0;

    let items;
    if (isKakan && rawTiles.length === 4) {
      const addIdx = (typeof m.added_idx === "number" && m.added_idx >= 0 && m.added_idx < 4 && m.added_idx !== cIdx)
        ? m.added_idx
        : (cIdx + 1 < 4 ? cIdx + 1 : 0);
      const addedTile = rawTiles[addIdx];
      items = [];
      for (let idx = 0; idx < rawTiles.length; idx++) {
        if (idx === addIdx) continue;
        items.push({
          t: rawTiles[idx],
          isCalled: idx === cIdx,
          addedTile: idx === cIdx ? addedTile : null,
          isEnd: false,
        });
      }
    } else {
      items = rawTiles.map((t, idx) => ({
        t,
        isCalled: !isAnkan && idx === cIdx,
        addedTile: null,
        isEnd: idx === 0 || idx === rawTiles.length - 1,
      }));
    }

    // For seat 1 (下家, right) and seat 2 (对家, top), reverse display order so the called tile sits on the side facing its source player
    if (seat === 1 || seat === 2) items.reverse();
    const tilesHtml = items.map(({ t, isCalled, addedTile, isEnd }) => {
      if (isAnkan && isEnd) {
        return `<div class="tile ${isSide ? 'meld-v' : 'meld-h'} back"></div>`;
      }
      if (isSide) {
        if (addedTile) {
          const baseHtml = tileHtmlForBoard(t, dt, "meld-v called-upright");
          const addHtml = tileHtmlForBoard(addedTile, dt, "meld-v called-upright");
          // Protrude added tile toward the table center (left for seat 1 right-side, right for seat 3 left-side)
          return `<div class="kakan-stack-v">${seat === 1 ? addHtml + baseHtml : baseHtml + addHtml}</div>`;
        }
        const cls = isCalled ? "meld-v called-upright" : (seat === 3 ? "meld-v left-rot" : "meld-v");
        return tileHtmlForBoard(t, dt, cls);
      }
      if (addedTile) {
        const sizeCls = seat === 0 ? "sm" : "meld-h";
        const baseHtml = tileHtmlForBoard(t, dt, sizeCls, "called-side");
        const addHtml = tileHtmlForBoard(addedTile, dt, sizeCls, "called-side");
        // Stack added tile above for bottom seat 0, below (toward center) for top seat 2
        return `<div class="kakan-stack-h">${seat === 0 ? addHtml + baseHtml : baseHtml + addHtml}</div>`;
      }
      return tileHtmlForBoard(t, dt, seat === 0 ? "sm" : "meld-h", isCalled ? "called-side" : "");
    }).join("");
    return isSide ? `<div class="meld-col">${tilesHtml}</div>` : `<div class="meld-group">${tilesHtml}</div>`;
  };

  // Compute live 1..4 ranks (higher score first; ties broken by seat wind order 东<南<西<北)
  const windOrd = { "东": 0, "南": 1, "西": 2, "北": 3 };
  const rankOrder = [0, 1, 2, 3].sort((a, b) => {
    const ds = (board.scores[b] || 0) - (board.scores[a] || 0);
    if (ds !== 0) return ds;
    return (windOrd[board.seat_winds[a]] ?? a) - (windOrd[board.seat_winds[b]] ?? b);
  });
  const seatRanks = [1, 1, 1, 1];
  rankOrder.forEach((seatIdx, rIdx) => { seatRanks[seatIdx] = rIdx + 1; });
  const selfScore = Number(board.scores[0] || 0);

  for (let s = 0; s < 4; s++) {
    const isOya = s === board.oya;
    const isRiichi = !!board.riichi_declared[s];
    // Center Box embedded wind + score + 1000-pt Riichi bar
    const edgeEl = document.getElementById(id("seatEdge") + s);
    if (edgeEl) {
      edgeEl.innerHTML = `<span class="wind-badge ${isOya ? 'oya' : ''}">${board.seat_winds[s]}</span><span class="score-val">${board.scores[s]}</span>`;
    }
    const rBar = document.getElementById(id("riichiBar") + s);
    if (rBar) rBar.classList.toggle("show", isRiichi);

    // Seat info chip
    if (s === 0) {
      const rTag = isRiichi ? `<span class="riichi-tag">立直</span>` : "";
      document.getElementById(id("seatInfo") + "0").innerHTML = `<div class="seat-bar">
        <span class="wind-badge ${isOya ? 'oya' : ''}">${board.seat_winds[0]}</span>
        <span>${seatRanks[0]}位</span>
        <span class="score-val">${board.scores[0]}</span>
        ${rTag}
      </div>`;
    } else {
      const diff = selfScore - Number(board.scores[s] || 0);
      const diffTxt = diff > 0 ? `+${diff.toLocaleString("en-US")}` : (diff < 0 ? diff.toLocaleString("en-US") : "±0");
      const diffCol = diff > 0 ? "#86efac" : (diff < 0 ? "#fca5a5" : "#9ec4b6");
      const chipCls = "seat-chip" + (isRiichi ? " riichi-on" : "") + (board.last_actor === s ? " active-turn" : "");
      const rTxt = isRiichi ? ` <span style="color:#fde68a;font-weight:700;">· 立直</span>` : "";
      document.getElementById(id("seatInfo") + s).innerHTML = `<div class="${chipCls}" title="${board.names[s]} · ${board.scores[s]}点"><span>${seatRanks[s]}位</span> <span style="color:${diffCol};font-weight:700;">${diffTxt}</span>${rTxt}</div>`;
    }

    // Melds
    document.getElementById(id("melds") + s).innerHTML = (board.melds[s] || []).map(m => renderMeld(m, s)).join("");

    // Rivers: strictly 6 tiles/row (rows 0, 1, and row 2 holds 12..end)
    const discs = board.discards[s] || [];
    const rSize = (s === 0 || s === 2) ? "river-tb" : "river-lr";
    const rows = [];
    for (let i = 0; i < discs.length; i++) {
      const rIdx = Math.min(2, Math.floor(i / 6));
      if (!rows[rIdx]) rows[rIdx] = [];
      const d = discs[i];
      let ex = "";
      if (d.tsumogiri) ex += "tsumogiri ";
      if (d.riichi) ex += "riichi-tile ";
      if (d.called) ex += "called-away ";
      rows[rIdx].push(tileHtmlForBoard(d.pai, dt, rSize, ex));
    }
    document.getElementById(id("river") + s).innerHTML = rows.map(r => `<div class="river-row">${r.join("")}</div>`).join("");
  }

  // Opponent hands (backs by default, or face-up real hands when revealHands is enabled)
  if (revealHands && revealHands["对家"] && revealHands["上家"] && revealHands["下家"]) {
    document.getElementById(id("oppBacks") + "2").innerHTML = revealHands["对家"].map(p => tileHtmlForBoard(p, dt, "opp-face-h")).join("");
    document.getElementById(id("oppBacks") + "3").innerHTML = revealHands["上家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v", "left-rot")).join("");
    document.getElementById(id("oppBacks") + "1").innerHTML = revealHands["下家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v")).join("");
  } else {
    document.getElementById(id("oppBacks") + "2").innerHTML = Array(board.opp_hand_counts[2]).fill(`<div class="tile back opp-back-h"></div>`).join("");
    document.getElementById(id("oppBacks") + "3").innerHTML = Array(board.opp_hand_counts[3]).fill(`<div class="tile back opp-back-v"></div>`).join("");
    document.getElementById(id("oppBacks") + "1").innerHTML = Array(board.opp_hand_counts[1]).fill(`<div class="tile back opp-back-v"></div>`).join("");
  }

  const shEl = document.getElementById(id("shantenBadge"));
  if (shanten < 0 && canWin) {
    shEl.innerHTML = `<span class="tenpai-pill" style="background:rgba(34,197,94,0.22);border-color:rgba(74,222,128,0.65);color:#86efac;">可和牌</span>`;
  } else if (shanten < 0) {
    shEl.innerHTML = `<span class="tenpai-pill" style="background:rgba(148,163,184,0.18);border-color:rgba(148,163,184,0.5);color:#cbd5e1;">无役 (和牌形)</span>`;
  } else if (shanten === 0 && waits && waits.length > 0) {
    shEl.innerHTML = `<span class="tenpai-pill">听牌：${waits.map(w => Z_CN[w] || w).join(" ")}</span>`;
  } else if (shanten === 0) {
    shEl.innerHTML = `<span class="tenpai-pill">0 向听 (可听牌)</span>`;
  } else {
    shEl.innerHTML = `<span style="color:#9ec4b6;">当前 ${shanten} 向听</span>`;
  }
  document.getElementById(id("furitenBadge")).innerHTML = atFuriten ? `<span class="furiten-pill">振听</span>` : "";
}

function scoreToRankMeta(displayScore) {
  let title = "雀杰以下", color = "#94a3b8", barBg = "#94a3b8";
  let nextTitle = "雀杰", baseCut = 0, nextCut = 48, isMax = false;
  if (displayScore >= 94) {
    title = "魂天·极"; color = "#fde047"; barBg = "linear-gradient(90deg,#eab308,#fde047)"; isMax = true;
  } else if (displayScore >= 82) {
    title = "魂天"; color = "#fde047"; barBg = "linear-gradient(90deg,#eab308,#fde047)"; nextTitle = "魂天·极"; baseCut = 82; nextCut = 94;
  } else if (displayScore >= 70) {
    title = "雀圣"; color = "#f472b6"; barBg = "linear-gradient(90deg,#ec4899,#f472b6)"; nextTitle = "魂天"; baseCut = 70; nextCut = 82;
  } else if (displayScore >= 60) {
    title = "雀豪"; color = "#fb923c"; barBg = "linear-gradient(90deg,#ea580c,#fb923c)"; nextTitle = "雀圣"; baseCut = 60; nextCut = 70;
  } else if (displayScore >= 48) {
    title = "雀杰"; color = "#38bdf8"; barBg = "linear-gradient(90deg,#0284c7,#38bdf8)"; nextTitle = "雀豪"; baseCut = 48; nextCut = 60;
  }
  const pctInTier = isMax ? 100 : Math.max(4, Math.min(100, Math.round(((displayScore - baseCut) / (nextCut - baseCut)) * 100)));
  const nextGap = isMax ? 0 : Math.max(1, nextCut - displayScore);
  return { title, color, barBg, score: displayScore, nextTitle, nextGap, pctInTier, isMax };
}

const Q_BEST_MAX = 0.10;
const Q_BAD_MIN = 1.00;

function verdictFromQLoss(qLoss) {
  if (qLoss <= Q_BEST_MAX) return "ok";
  return qLoss >= Q_BAD_MIN ? "bad" : "mid";
}

function deakaPai(pai) {
  return (pai === "5mr" || pai === "5pr" || pai === "5sr") ? pai.slice(0, 2) : pai;
}

function syncRevealHandsBtn(btnId, hasHidden, isShown) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  if (hasHidden) {
    btn.style.display = "inline-flex";
    btn.className = "fab-reveal" + (isShown ? " active" : "");
    btn.textContent = isShown ? "隐暗牌" : "看暗牌";
  } else {
    btn.style.display = "none";
  }
}

function renderRecentPipsPill(pillId, recent10, buildTitle) {
  const pillEl = document.getElementById(pillId);
  if (!pillEl) return;
  const list = Array.isArray(recent10) ? recent10 : [];
  let pipsHtml = "";
  let okCnt = 0;
  for (let i = 0; i < 10; i++) {
    if (i < list.length) {
      const v = list[i];
      if (v === "ok") okCnt++;
      pipsHtml += `<i class="pz-pip ${v}"></i>`;
    } else {
      pipsHtml += `<i class="pz-pip"></i>`;
    }
  }
  if (typeof buildTitle === "function") {
    pillEl.title = buildTitle(okCnt, list.length);
  }
  pillEl.innerHTML = `<span class="pz-pips">${pipsHtml}</span><span class="pz-sb-chev">▾</span>`;
}

function renderRankCardHtml({
  heroTitle,
  count, minUnlock, unit, score, metaLeftUnlocked, metaLeftLocked, showReset,
  hitCount, hitTotal,
  badCount, badTotal,
  rightRowsHtml,
  recent10, formLbl, hideForm = false,
}) {
  const unlocked = count >= minUnlock && score !== null && score !== undefined;
  const resetBtn = showReset
    ? `<button class="pz-reset-btn" onclick="resetPuzzleStats()" title="清空本地保存的战绩与段位记录">重置</button>`
    : "";
  let heroHtml = "";
  if (unlocked) {
    const rk = scoreToRankMeta(score);
    const heroCls = rk.title.startsWith("魂天") ? "rank-hero konten" : "rank-hero";
    const metaRight = rk.isMax ? "已达巅峰" : `距${rk.nextTitle} +${rk.nextGap}`;
    heroHtml = `<div class="${heroCls}">
      <div class="rank-hero-top"><span>${heroTitle}</span><span class="rank-score-pill">评分 ${rk.score}</span></div>
      <div class="rank-hero-mid">
        <div class="rank-title-lg" style="color:${rk.color};">${rk.title}</div>
        ${resetBtn}
      </div>
      <div class="rank-prog-wrap">
        <div class="rank-prog-bg"><div class="rank-prog-fill" style="width:${rk.pctInTier}%;background:${rk.barBg};"></div></div>
        <div class="rank-prog-meta"><span>${metaLeftUnlocked}</span><span>${metaRight}</span></div>
      </div>
    </div>`;
  } else {
    const pctLock = Math.round((count / minUnlock) * 100);
    heroHtml = `<div class="rank-hero locked">
      <div class="rank-hero-top"><span>${heroTitle}</span><span>待解锁</span></div>
      <div class="rank-hero-mid">
        <div class="rank-title-lg" style="color:#cbd5e1;">${count} / ${minUnlock} <span style="font-size:11.5px;font-weight:600;color:#8fb8aa;">${unit}</span></div>
        ${resetBtn}
      </div>
      <div class="rank-prog-wrap">
        <div class="rank-prog-bg"><div class="rank-prog-fill" style="width:${pctLock}%;background:#38bdf8;"></div></div>
        <div class="rank-prog-meta"><span>${metaLeftLocked}</span><span>还差 ${minUnlock - count} ${unit}</span></div>
      </div>
    </div>`;
  }

  const hitPct = hitTotal ? Math.round(100 * hitCount / hitTotal) + "%" : "—";
  const badPctNum = badTotal ? Math.round(100 * badCount / badTotal) : null;
  const badPct = badPctNum !== null ? badPctNum + "%" : "—";
  const badColor = badPctNum === null ? "#94a3b8" : (badPctNum <= 10 ? "#4ade80" : (badPctNum <= 20 ? "#fbbf24" : "#f87171"));

  let segsHtml = "", r10Ok = 0;
  for (let i = 0; i < 10; i++) {
    if (i < recent10.length) {
      const v = recent10[i];
      if (v === "ok") r10Ok++;
      const tip = v === "ok" ? "妙手" : (v === "mid" ? "本手" : "恶手");
      segsHtml += `<i class="f-seg ${v}" title="${formLbl}第 ${i + 1} ${unit}：${tip}"></i>`;
    } else {
      segsHtml += `<i class="f-seg"></i>`;
    }
  }
  const r10Stat = recent10.length ? `${r10Ok}/${recent10.length}` : "—";

  return `
    <div class="rank-hero-row">
      ${heroHtml}
      <div class="rank-side-col">
        <div class="mini-kpi">
          <span class="mini-kpi-lbl">妙手率</span>
          <span class="mini-kpi-val"><b style="color:#38bdf8;">${hitPct}</b><small>${hitCount}/${hitTotal}</small></span>
        </div>
        <div class="mini-kpi">
          <span class="mini-kpi-lbl">恶手率</span>
          <span class="mini-kpi-val"><b style="color:${badColor};">${badPct}</b><small>${badCount}/${badTotal}</small></span>
        </div>
      </div>
      <div class="stage-col">${rightRowsHtml}</div>
    </div>
    ${hideForm ? "" : `<div class="form-strip">
      <span class="form-lbl">${formLbl}</span>
      <span class="form-bars">${segsHtml}</span>
      <span class="form-stat">${r10Stat}</span>
    </div>`}`;
}


/* ===== Shared 1180x840 Fixed-Canvas Table Stage Builder & Uniform Scaler ===== */
const TABLE_STAGE_W = 1180;
const TABLE_STAGE_H = 880;

function mountTableStage(wrapId, prefix = "") {
  const wrap = document.getElementById(wrapId);
  if (!wrap) return;
  const id = (name) => prefix ? prefix + name[0].toUpperCase() + name.slice(1) : name;
  const isPz = prefix === "pz";
  const roundInit = isPz ? "加载中..." : "东1局";
  const liveInit = isPz ? "--" : "70";
  const actionCls = isPz ? "pz-action-bar" : "action-bar";
  const bottomCls = isPz ? "bottom-zone pz-bottom" : "bottom-zone";

  wrap.innerHTML = `
    <div class="table-stage">
      <div class="corner-dora" id="${id("doraBox")}" title="宝牌指示牌（共5枚槽位）"></div>
      <div class="corner-back" title="切换牌背颜色（红 / 绿 / 黄 / 蓝 / 黑）"></div>

      <div class="opp-top-wrap">
        <div class="opp-top-center">
          <div id="${id("oppBacks2")}" class="opp-top-hand"></div>
          <div id="${id("seatInfo2")}"></div>
        </div>
        <div id="${id("melds2")}" class="melds-wrap"></div>
      </div>
      <div class="opp-left-wrap">
        <div class="opp-side-center">
          <div id="${id("seatInfo3")}"></div>
          <div id="${id("oppBacks3")}" class="opp-side-hand"></div>
        </div>
        <div id="${id("melds3")}" class="side-melds"></div>
      </div>
      <div class="opp-right-wrap">
        <div id="${id("melds1")}" class="side-melds"></div>
        <div class="opp-side-center">
          <div id="${id("oppBacks1")}" class="opp-side-hand"></div>
          <div id="${id("seatInfo1")}"></div>
        </div>
      </div>

      <div class="arena">
        <div class="square-core">
          <div class="center-box">
            <div class="center-info">
              <div class="round-title" id="${id("roundTitle")}">${roundInit}</div>
              <div class="round-meta">余 <b id="${id("liveLeft")}">${liveInit}</b> 枚</div>
              <div class="sticks-row">
                <span title="立直供托棒"><i class="stick-1000"></i><b id="${id("kyotaku")}">0</b></span>
                <span title="本场棒"><i class="stick-100"></i><b id="${id("honbaVal")}">0</b></span>
              </div>
            </div>
            <div class="seat-edge bottom" id="${id("seatEdge0")}"></div>
            <div class="seat-edge right" id="${id("seatEdge1")}"></div>
            <div class="seat-edge top" id="${id("seatEdge2")}"></div>
            <div class="seat-edge left" id="${id("seatEdge3")}"></div>
            <div class="riichi-bar on-bottom" id="${id("riichiBar0")}"></div>
            <div class="riichi-bar on-right" id="${id("riichiBar1")}"></div>
            <div class="riichi-bar on-top" id="${id("riichiBar2")}"></div>
            <div class="riichi-bar on-left" id="${id("riichiBar3")}"></div>
          </div>
          <div class="river-box river-bottom" id="${id("river0")}"></div>
          <div class="river-box river-right" id="${id("river1")}"></div>
          <div class="river-box river-top" id="${id("river2")}"></div>
          <div class="river-box river-left" id="${id("river3")}"></div>
        </div>
      </div>

      <div class="${bottomCls}">
        <div class="${actionCls}" id="${id("actionBar")}"></div>
        <div class="hand-wrap">
          <div class="hand-tiles" id="${id("humanHand")}"></div>
          <div id="${id("melds0")}" class="melds-wrap"></div>
        </div>
        <div class="status-strip">
          <div id="${id("seatInfo0")}"></div>
          <div id="${id("shantenBadge")}"></div>
          <div id="${id("furitenBadge")}"></div>
        </div>
      </div>
    </div>`;
}

function rescaleTableStage(wrap) {
  if (!wrap) return;
  const stage = wrap.querySelector(".table-stage");
  if (!stage) return;
  const rect = wrap.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return;
  const scale = Math.min(rect.width / TABLE_STAGE_W, rect.height / TABLE_STAGE_H);
  // Expand stage along the non-limiting axis so outer hands & corner widgets always hug the felt edges
  stage.style.width = `${Math.max(TABLE_STAGE_W, rect.width / scale).toFixed(1)}px`;
  stage.style.height = `${Math.max(TABLE_STAGE_H, rect.height / scale).toFixed(1)}px`;
  stage.style.transform = `scale(${scale.toFixed(4)})`;
}

function rescaleAllTableStages() {
  document.querySelectorAll(".table-wrap").forEach(rescaleTableStage);
}

let _tableStageRO = null;
function initTableStageScaler() {
  if (_tableStageRO) _tableStageRO.disconnect();
  if (typeof ResizeObserver !== "undefined") {
    _tableStageRO = new ResizeObserver((entries) => {
      for (const entry of entries) {
        rescaleTableStage(entry.target);
      }
    });
    document.querySelectorAll(".table-wrap").forEach(w => _tableStageRO.observe(w));
  }
  window.addEventListener("resize", rescaleAllTableStages);
  rescaleAllTableStages();
}
