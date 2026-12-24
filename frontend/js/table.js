const Z_CN = { E:"东", S:"南", W:"西", N:"北", P:"白", F:"发", C:"中" };
const DIFF_OPTS = [
  ["konten_max", "魂天·极"],
  ["konten", "魂天"],
  ["saint",  "雀圣"],
  ["master", "雀豪"],
  ["expert", "雀杰"],
];

let gState = null;
const SATORI_MODEL_VERSION = "3.0";
const SATORI_MODEL_TAG = `satori-${SATORI_MODEL_VERSION}`;
const SATORI_DISPLAY_NAME = `Satori ${SATORI_MODEL_VERSION}`;
function formatModelName(tag) {
  if (!tag || tag === SATORI_MODEL_TAG || tag === SATORI_DISPLAY_NAME) return SATORI_DISPLAY_NAME;
  const m = String(tag).match(/^satori[-\s]?(\d+(?:\.\d+)*)$/i);
  return m ? `Satori ${m[1]}` : String(tag);
}
function checkedSatori(data) {
  if (data?.model_tag !== SATORI_MODEL_TAG) throw new Error("模型版本不匹配，请刷新后重试。");
  return data;
}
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
    sel.value = "saint";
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

function tileHtmlForBoard(pai, doraTiles, size="sm", extraCls="", onClickJs="", skipDoraGlow=false, detail="") {
  if (!pai) return "";
  const isRed = pai.endsWith("r");
  const d = deaka(pai);
  const isDora = !skipDoraGlow && doraTiles && doraTiles.includes(d);
  let cls = `tile ${size} `;
  if (isRed) cls += "red5 ";
  if (isDora) cls += "dora ";
  cls += extraCls;
  const clickAttr = onClickJs ? `onclick="${onClickJs}"` : "";
  const previewAttr = extraCls.includes("play-discard") ? `data-pai="${pai}" tabindex="0"` : "";
  const tileName = previewTileName(pai) || pai;
  return `<div class="${cls}" data-tile-key="${d}" ${clickAttr} ${previewAttr} title="${tileName}${detail ? " · " + detail : ""}"><img src="/static/tiles/${tileSvgName(pai)}" alt="${tileName}" /></div>`;
}

const dangerSeats = {shimocha:"下家", toimen:"对家", kamicha:"上家"};
const dangerPct = p => (p * 100).toFixed(1) + "%";

function seatThreatParts(threat, seat) {
  if (!threat) return {cls:"", title:"", loss:""};
  const level = ["hi", "mid"].includes(threat.level) ? threat.level : "low";
  const name = ["", "下家", "对家", "上家"][seat];
  const top = (threat.top3 || []).map(t => `${previewTileName(t.pai)} ${dangerPct(t.p)}`).join(" / ");
  const lossVal = Number(threat.mean_loss);
  const details = [name, ...(threat.reasons || []), `放铳均损 ${lossVal} 点`,
    `满贯+ ${Math.round(threat.mangan_prob * 100)}%`];
  if (top) details.push(`高危牌：${top}`);
  const loss = level === "low" ? "" : `<span class="seat-threat-loss ${level}${threat.mangan_threat ? " mangan" : ""}">${(lossVal / 1000).toFixed(1)}k</span>`;
  const width = Math.max(6, threat.meter) + "%";
  return {cls:` has-threat threat-${level}`, title:details.join(" · "), loss, level, width};
}

function updateSeatChip(el, cls, tip, labels, {level, width}) {
  const chip = el.firstElementChild;
  const fill = chip?.querySelector(".seat-threat-fill");
  if (!chip || Boolean(fill) !== Boolean(level)) {
    const bar = level ? `<span class="seat-threat-track"><i class="seat-threat-fill ${level}" style="width:${width}"></i></span>` : "";
    const title = tip.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;");
    el.innerHTML = `<div class="${cls}" title="${title}"><span class="seat-labels">${labels}</span>${bar}</div>`;
    return;
  }
  chip.className = cls;
  chip.title = tip;
  chip.firstElementChild.innerHTML = labels;
  if (fill) {
    fill.className = "seat-threat-fill " + level;
    fill.style.width = width;
  }
}

function handTileHtml(pai, board, extra, clickJs, tagHtml="") {
  const tiles = board.table_danger?.tiles;
  const risk = tiles?.[pai] || tiles?.[deakaPai(pai)];
  let title = "", bar = "";
  if (risk && ["mid", "hi", "max"].includes(risk.tier)) {
    const details = (risk.opponents || []).map(o =>
      `${dangerSeats[o.relative]} ${dangerPct(o.p)} · 均损 ${Number(o.loss)} 点`).join(" / ");
    title = `总即铳 ${dangerPct(risk.p)}` + (details ? `（${details}）` : "");
    bar = `<i class="tile-danger-bar ${risk.tier}" title="${title}"></i>`;
  }
  const tile = tileHtmlForBoard(pai, board.dora_tiles, "lg", extra, clickJs, false, title);
  return `<div class="hand-slot">${tagHtml}${tile}<span class="tile-danger-slot">${bar}</span></div>`;
}

const handHighlights = new WeakMap();

function initHandHoverHighlight(handId, viewId) {
  const handEl = document.getElementById(handId);
  const viewEl = document.getElementById(viewId);
  if (!handEl || !viewEl) return;
  let activeTile = null;
  const clear = () => {
    activeTile = null;
    viewEl.querySelectorAll(".tile.same-hi").forEach(el => el.classList.remove("same-hi"));
  };
  const highlight = tile => {
    if (!tile || !handEl.contains(tile) || tile === activeTile) return;
    clear();
    activeTile = tile;
    const key = tile.dataset.tileKey;
    viewEl.querySelectorAll(
      `.river-box .tile[data-tile-key="${key}"], .melds-wrap .tile[data-tile-key="${key}"], .side-melds .tile[data-tile-key="${key}"], .corner-dora .tile[data-tile-key="${key}"]`
    ).forEach(el => el.classList.add("same-hi"));
  };
  handEl.addEventListener("mouseover", e => highlight(e.target.closest(".tile[data-tile-key]")));
  handHighlights.set(handEl, () => {
    if (!activeTile) return;
    clear();
    // The caller replaces the hand immediately after rendering the shared table.
    requestAnimationFrame(() => highlight(handEl.querySelector(".tile[data-tile-key]:hover")));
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

function previewTileName(pai) {
  const suit = {m:"万", p:"筒", s:"索"}[pai[1]];
  return Z_CN[pai] || (pai.endsWith("r") ? "赤" : "") + "〇一二三四五六七八九"[pai[0]] + suit;
}

function isWaitTile(p) {
  return typeof p === "string" && /^([1-9][mps]r?|[ESWNPFC])$/.test(p);
}

function waitBadge(waits, missing, {select = false, remaining} = {}) {
  if (!Array.isArray(waits) || !waits.every(isWaitTile)) return "";
  const preview = Number.isInteger(remaining);
  const blocked = new Set(Array.isArray(missing) ? missing : []);
  const all = waits.every(p => blocked.has(p));
  const tiles = waits.map(p => {
    const name = preview ? previewTileName(p) : Z_CN[p] || p;
    return name + (!all && blocked.has(p) ? "(无役)" : "");
  });
  const notes = [];
  if (preview) notes.push("余 " + remaining + " 枚");
  if (all) notes.push("无役");
  if (select) notes.push("选切");
  const suffix = notes.length ? "（" + notes.join(preview ? " · " : "·") + "）" : "";
  const cls = (preview ? " preview" : "") + (all ? " no-yaku" : "");
  return `<span class="tenpai-pill${cls}">${select ? "可听" : "听"} ${tiles.join(" ")}${suffix}</span>`;
}

function renderDiscardPreview(info) {
  let html = "";
  if (info) {
    if (!Number.isInteger(info.shanten)) return "";
    if (info.shanten === 0 && Array.isArray(info.waits) && info.waits.length &&
        info.waits.every(isWaitTile) && Number.isInteger(info.remaining)) {
      html = waitBadge(info.waits, info.no_yaku_waits, info);
      if (info.furiten) html += '<span class="furiten-pill">振听</span>';
    } else {
      const uke = Number.isInteger(info.ukeire) && info.ukeire >= 0
        ? ` <span class="uke-dot">·</span> 进张 <span class="uke-num">${info.ukeire}</span> 枚` : "";
      html = `<span class="status-preview">${info.shanten} 向听${uke}</span>`;
      if (info.backtrack) html += '<span class="backtrack-pill">退向</span>';
    }
  }
  return html;
}

function bindDiscardPreview(hand, {statusId, previews, enabled = () => true}) {
  const status = document.getElementById(statusId);
  const previewDiscard = pai => {
    const info = pai && enabled() && (previews?.[pai] || previews?.[deaka(pai)]);
    updateTableSection(status, renderDiscardPreview(info));
  };
  previewDiscard();
  const show = e => {
    if (e.target === hand || e.target.classList?.contains("hand-slot")) return;
    const tile = e.target.closest("[data-pai]");
    if (tile) previewDiscard(tile.dataset.pai);
    else previewDiscard();
  };
  hand.onmouseover = hand.onfocusin = show;
  hand.onmouseleave = () => previewDiscard();
  hand.onfocusout = e => { if (!e?.relatedTarget || !hand.contains(e.relatedTarget)) previewDiscard(); };
  hand.onkeydown = e => {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches("[data-pai]")) {
      e.preventDefault();
      e.stopPropagation();
      if (!e.repeat) e.target.click();
    }
  };
}

function ronDangerTiles(data, shown) {
  return new Set(shown && Array.isArray(data.ron_tiles) ? data.ron_tiles.map(deaka) : []);
}

function actionButton(kind, label, click, letter = "") {
  const {cls, ch} = actionSealMeta(kind);
  const suffix = letter ? `<span class="pz-btn-let">${letter}</span>` : "";
  return `<button class="act-btn ${cls}" onclick="${click}"><span class="act-seal ${cls}">${ch}</span><span>${label}</span>${suffix}</button>`;
}

function physicalDiscard(actions, pai, drawn, fallback) {
  return actions.find(a => (a.tile ?? a.pai) === pai &&
    ["discard", "dahai"].includes(a.kind ?? a.mjai_type) &&
    (a.native_mjai?.tsumogiri ?? a.tsumogiri) === !!drawn) ??
    ((fallback?.native_mjai?.tsumogiri ?? fallback?.tsumogiri) == null ? fallback : undefined);
}

function tableActions(actions) {
  const priority = {tsumo:0, ron:0, hora:0, riichi:1, reach:1, pon:2, daiminkan:3,
    ankan:3, kakan:3, chi:4, kyushu:5, ryukyoku:5, pass:99, none:99};
  const kind = a => a.kind ?? a.mjai_type;
  const discards = Object.create(null), buttons = [];
  for (const a of actions) {
    if (["discard","dahai"].includes(kind(a))) discards[a.tile ?? a.pai] ??= a;
    else buttons.push(a);
  }
  buttons.sort((a,b) => (priority[kind(a)] ?? 50) - (priority[kind(b)] ?? 50));
  return {discards, buttons};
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

// If a river or meld changes mid-animation, resume the pulse at its elapsed time.
const tablePulses = new Map();

function clearOpponentCues(prefix = "play") {
  for (const {element} of tablePulses.get(prefix) || []) {
    if (element) endOpponentPulse(element);
  }
  tablePulses.delete(prefix);
  document.querySelectorAll?.(`#${prefix}TableWrap .opponent-seal`).forEach(el => el.remove());
}

function endOpponentPulse(el) {
  el.classList.remove("opponent-pulse");
  el.style.animationDelay = "";
  el.onanimationend = null;
}

function refreshOpponentPulses(prefix = "play") {
  const now = performance.now();
  const active = (tablePulses.get(prefix) || []).filter(p => {
    if (p.finished) return false;
    if (now - p.start < 1000) return true;
    if (p.element) endOpponentPulse(p.element);
    return false;
  });
  tablePulses.set(prefix, active);
  for (const pulse of active) {
    const {selector, start} = pulse;
    const el = document.querySelector(selector);
    if (!el || el.classList.contains("opponent-pulse")) continue;
    pulse.element = el;
    el.style.animationDelay = (start - now) + "ms";
    el.classList.add("opponent-pulse");
    el.onanimationend = event => {
      if (event.target !== el || !["opponent-glow","discard-edge"].includes(event.animationName)) return;
      pulse.finished = true;
      endOpponentPulse(el);
    };
  }
}

function stampSeal(seat, variant, label, prefix = "play") {
  const core = document.querySelector?.(`#${prefix}TableWrap .square-core`);
  if (!core) return;

  const seal = document.createElement("span");
  seal.className = `opponent-seal seat-${seat} ${variant}`;
  seal.textContent = label;
  seal.onanimationend = e => { if (!e.pseudoElement) seal.remove(); };
  core.append(seal);
}

function showOpponentCue({seat, kind, index}, visible = true, pendingDiscard = false) {
  if (!visible) return;
  const riichi = kind === "riichi";
  stampSeal(seat, riichi ? "riichi" : "call", riichi ? "立直" : actionSealMeta(kind).ch);
  const selector = riichi ? `#river${seat} .riichi-tile` : `#melds${seat} > :nth-child(${index + 1})`;
  if (!pendingDiscard) pulseTableTile(selector);
}

function pulseTableTile(selector, prefix = "play") {
  if (!document.querySelector) return;
  const pulses = tablePulses.get(prefix) || [];
  pulses.push({selector, start:performance.now()});
  tablePulses.set(prefix, pulses);
  refreshOpponentPulses(prefix);
}

// Element identity separates both tables and invalidates the cache on remount.
const tableContent = new WeakMap();

function updateTableSection(el, html) {
  if (tableContent.get(el) === html) return;
  el.innerHTML = html;
  tableContent.set(el, html);
}

/** Shared Tenhou-style wide table renderer used by BOTH 全局 (prefix="") and 何切 (prefix="pz"). */
function renderSharedTable(prefix, board, shanten, waits, atFuriten, canWin = false, revealHands = null, tsumo = null) {
  const id = (base) => prefix ? prefix + base[0].toUpperCase() + base.slice(1) : base;
  const dt = board.dora_tiles || [];
  handHighlights.get(document.getElementById(id("humanHand")))?.();

  document.getElementById(id("roundTitle")).textContent = board.round_label;
  document.getElementById(id("liveLeft")).textContent = board.live_left;
  document.getElementById(id("kyotaku")).textContent = board.kyotaku;
  const honbaEl = document.getElementById(id("honbaVal"));
  if (honbaEl) honbaEl.textContent = board.honba;

  // Compact top-left Dora Indicator strip (standard 5 slots: 1 initial + up to 4 Kan)
  const markers = (board.dora_markers || board.dora_indicators || []).slice(0, 5);
  let doraHtml = markers.map(m => tileHtmlForBoard(m, dt, "dora-sm", "", "", true)).join("");
  for (let i = markers.length; i < 5; i++) {
    doraHtml += `<div class="tile dora-sm back"></div>`;
  }
  updateTableSection(document.getElementById(id("doraBox")), doraHtml);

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
          const addHtml = tileHtmlForBoard(addedTile, dt, "meld-v called-upright kan-added");
          // Protrude added tile toward the table center (left for seat 1 right-side, right for seat 3 left-side)
          return `<div class="kakan-stack-v">${seat === 1 ? addHtml + baseHtml : baseHtml + addHtml}</div>`;
        }
        const cls = isCalled ? "meld-v called-upright" : (seat === 3 ? "meld-v left-rot" : "meld-v");
        return tileHtmlForBoard(t, dt, cls);
      }
      if (addedTile) {
        const sizeCls = seat === 0 ? "sm" : "meld-h";
        const baseHtml = tileHtmlForBoard(t, dt, sizeCls, "called-side");
        const addHtml = tileHtmlForBoard(addedTile, dt, sizeCls, "called-side kan-added");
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
    if (rBar) rBar.classList.toggle("show", board.riichi_accepted?.[s] ?? isRiichi);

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
      const threat = seatThreatParts(board.table_danger?.seats?.[s], s);
      const chipCls = "seat-chip" + (isRiichi ? " riichi-on" : "") + (board.last_actor === s ? " active-turn" : "") + threat.cls;
      const rTxt = isRiichi ? ` <span class="riichi-tag">立直</span>` : "";
      const tip = `${board.names[s]} · ${board.scores[s]}点` + (threat.title ? `｜${threat.title}` : "");
      const labels = `<span>${seatRanks[s]}位</span> <span style="color:${diffCol};font-weight:700;">${diffTxt}</span>${rTxt}${threat.loss}`;
      updateSeatChip(document.getElementById(id("seatInfo") + s), chipCls, tip, labels, threat);
    }

    // Melds
    updateTableSection(document.getElementById(id("melds") + s), (board.melds[s] || []).map(m => renderMeld(m, s)).join(""));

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
    updateTableSection(document.getElementById(id("river") + s), rows.map(r => `<div class="river-row">${r.join("")}</div>`).join(""));
  }

  // Opponent hands (backs by default, or face-up real hands when revealHands is enabled)
  if (revealHands && revealHands["对家"] && revealHands["上家"] && revealHands["下家"]) {
    updateTableSection(document.getElementById(id("oppBacks") + "2"), revealHands["对家"].map(p => tileHtmlForBoard(p, dt, "opp-face-h")).join(""));
    updateTableSection(document.getElementById(id("oppBacks") + "3"), revealHands["上家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v", "left-rot")).join(""));
    updateTableSection(document.getElementById(id("oppBacks") + "1"), revealHands["下家"].map(p => tileHtmlForBoard(p, dt, "opp-face-v")).join(""));
  } else {
    for (let seat = 1; seat <= 3; seat++) {
      const el = document.getElementById(id("oppBacks") + seat);
      const count = board.opp_hand_counts[seat];
      if (tsumo?.actor === seat && tsumo.win_tile && count) {
        const size = seat === 2 ? "opp-face-h" : "opp-face-v";
        const backs = `<div class="tile back opp-back-${seat === 2 ? "h" : "v"}"></div>`;
        updateTableSection(el, backs.repeat(count - 1) + tileHtmlForBoard(tsumo.win_tile, dt, size,
          (seat === 3 ? "left-rot " : "") + "tsumo-glow win-flip"));
        continue;
      }
      if (tableContent.get(el) === count) continue;
      const orientation = seat === 2 ? "h" : "v";
      el.innerHTML = `<div class="tile back opp-back-${orientation}"></div>`.repeat(count);
      tableContent.set(el, count);
    }
  }

  const shEl = document.getElementById(id("shantenBadge"));
  let statusHtml;
  if (shanten < 0 && canWin) {
    statusHtml = `<span class="tenpai-pill" style="background:rgba(34,197,94,0.22);border-color:rgba(74,222,128,0.65);color:#86efac;">可和牌</span>`;
  } else if (shanten < 0) {
    statusHtml = '<span class="tenpai-pill no-yaku">和牌形（无役）</span>';
  } else if (shanten === 0 && waits && waits.length > 0) {
    statusHtml = waitBadge(waits, board.no_yaku_waits);
  } else if (shanten === 0) {
    const options = board.wait_options || [];
    statusHtml = options.length && (options.length <= 6 || board.no_yaku_waits?.length)
      ? waitBadge(options, board.no_yaku_waits, {select:true})
      : '<span class="tenpai-pill">选切看听口</span>';
  } else {
    statusHtml = `<span style="color:#9ec4b6;">${shanten} 向听</span>`;
  }
  updateTableSection(shEl, statusHtml);
  updateTableSection(document.getElementById(id("furitenBadge")), atFuriten ? `<span class="furiten-pill">振听</span>` : "");
}

const deakaPai = deaka;

function syncRevealHandsBtn(btnId, hasHidden, isShown) {
  const btn = document.getElementById(btnId);
  if (!btn) return;
  btn.disabled = !hasHidden;
  btn.classList.toggle("active", hasHidden && isShown);
  btn.setAttribute("aria-pressed", String(!!(hasHidden && isShown)));
}

function renderRecentPipsPill(pillId, grades) {
  const pill = document.getElementById(pillId);
  if (!pill) return;
  const recent = Array.isArray(grades) ? grades.slice(-10) : [];
  const dots = Array.from({length: 10}, (_, i) => {
    const grade = recent[i];
    const color = ["ok", "mid", "bad"].includes(grade) ? " " + grade : "";
    return `<i class="pz-pip${color}"></i>`;
  });
  pill.innerHTML = `<span class="pz-pips">${dots.join("")}</span>`;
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
  const actionCls = "action-bar";
  const bottomCls = isPz ? "bottom-zone pz-bottom" : "bottom-zone";

  wrap.innerHTML = `
    <div class="table-stage">
      <div class="corner-dora" id="${id("doraBox")}" title="宝牌指示牌（共5枚槽位）"></div>
      <div class="corner-back" title="切换牌背颜色（红 / 绿 / 黄 / 蓝 / 黑）"></div>
      <div class="corner-danger-legend" title="手牌底部危条：按三家合计即铳率分级（低于 3% 不显示）">
        <span class="danger-legend-lbl">即铳</span>
        <span class="danger-legend-item"><i class="tile-danger-bar mid"></i>3%</span>
        <span class="danger-legend-item"><i class="tile-danger-bar hi"></i>8%</span>
        <span class="danger-legend-item"><i class="tile-danger-bar max"></i>15%</span>
      </div>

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
          <div class="status-right">
            <div class="hand-status" id="${isPz ? "pz" : "play"}HandStatus"></div>
            <div id="${id("shantenBadge")}"></div>
            <div id="${id("furitenBadge")}"></div>
          </div>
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
