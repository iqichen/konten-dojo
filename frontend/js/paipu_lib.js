/* ===== Unified Right-Dock Paipu Manager ===== */
let paipuLibFilter = "all";
let paipuLibEntries = [];
let paipuLibSelectedId = null;
let paipuLibExpandedId = null;
let paipuLibSeatByEntry = {};

async function importPaipuFromUrl() {
  const input = document.getElementById("plUrlInput");
  const btn = document.getElementById("plUrlBtn");
  const raw = (input ? input.value : "").trim();
  if (!raw) {
    showToast("请先粘贴天凤或雀魂牌谱链接");
    return;
  }

  // 1) Majsoul replay URL -> open in new tab so Tampermonkey passively captures & archives it
  if (/maj-soul|mahjongsoul/i.test(raw) && /paipu=/i.test(raw)) {
    const targetUrl = /^https?:\/\//i.test(raw) ? raw : ("https://" + raw);
    window.addEventListener("focus", refreshPaipuLibrary, {once: true});
    window.open(targetUrl, "_blank", "noopener");
    if (input) input.value = "";
    showToast("已打开雀魂回放，请登录并启用「魂天道场·雀魂助手」");
    return;
  }

  // 2) Tenhou replay URL or raw log ID -> fetch & review directly on backend
  const isTenhou = /tenhou\.net/i.test(raw) || /\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4,}-[0-9a-f]{8}/i.test(raw);
  if (!isTenhou) {
    showToast("请粘贴天凤（tenhou.net）或雀魂牌谱链接");
    return;
  }

  if (btn) { btn.disabled = true; btn.textContent = "解析中..."; }
  try {
    const res = await fetch("/api/paipu/import_url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: raw }),
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.detail || `HTTP ${res.status}`);
    if (input) input.value = "";
    await refreshPaipuLibrary();
    if (d.entry && d.entry.id) {
      paipuLibExpandedId = d.entry.id;
      renderPaipuLibrary();
    }
    showToast(`Satori 已复盘天凤牌谱 · 操作分 ${d.entry?.overall_play ?? "-"} · 恶手 ${d.entry?.bad_count ?? 0}`);
  } catch (e) {
    console.error("importPaipuFromUrl failed:", e);
    showToast(e.message || "拉取天凤牌谱失败");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "复盘"; }
  }
}

async function openPaipuReview(entryId, seat) {
  _applyDockModeUi("paipu");
  if (!await refreshPaipuLibrary()) return showToast("牌谱读取失败");
  const entry = paipuLibEntries.find(e => e.id === entryId && e.category === "majsoul");
  if (!entry) return showToast("未找到对应牌谱");
  if (seat !== null && entry.seats?.some(s => s.seat === Number(seat))) {
    paipuLibSeatByEntry[entryId] = Number(seat);
  }
  paipuLibExpandedId = entryId;
  renderPaipuLibrary();
  document.querySelector(".pl-item[data-expanded]")?.scrollIntoView({block:"start"});
}

async function refreshPaipuLibrary() {
  try {
    const res = await fetch("/api/paipu/list?category=all");
    if (!res.ok) return;
    const d = await res.json();
    paipuLibEntries = Array.isArray(d.entries) ? d.entries : [];
    renderPaipuLibrary();
    return true;
  } catch (e) {
    console.error("refreshPaipuLibrary failed:", e);
  }
}

function togglePaipuSelection(event, id) {
  if (event.target.closest("button")) return;
  paipuLibSelectedId = paipuLibSelectedId === id ? null : id;
  renderPaipuLibrary();
}

function setPaipuLibFilter(cat) {
  paipuLibFilter = cat;
  const sel = document.getElementById("plFilterSel");
  if (sel && sel.value !== cat) sel.value = cat;
  renderPaipuLibrary();
}

function togglePaipuExpand(entryId) {
  paipuLibExpandedId = (paipuLibExpandedId === entryId) ? null : entryId;
  renderPaipuLibrary();
}

function setPaipuSeat(entryId, seat) {
  paipuLibSeatByEntry[entryId] = seat;
  renderPaipuLibrary();
}

async function saveCurrentToLibrary() {
  const built = (typeof buildCurrentExportPayload === "function") ? buildCurrentExportPayload() : null;
  if (!built || !built.payload) {
    showToast("当前局面尚未就绪");
    return;
  }
  const cat = activeTab === "puzzle" ? "puzzle" : "play";
  try {
    const res = await fetch("/api/paipu/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ category: cat, payload: built.payload }),
    });
    if (!res.ok) throw new Error(await res.text());
    const d = await res.json();
    showToast(`已保存牌谱：${d.entry.title}`);
    await refreshPaipuLibrary();
  } catch (e) {
    console.error(e);
    showToast("保存牌谱失败：" + (e.message || e));
  }
}

async function exportPaipuLibrary() {
  const id = paipuLibSelectedId;
  const rows = id ? paipuLibEntries.filter(e => e.id === id) : paipuLibEntries;
  if (!rows.length) return;
  try {
    const entries = [];
    for (const row of rows) {
      const res = await fetch("/api/paipu/file/" + encodeURIComponent(row.id));
      if (!res.ok) throw new Error(await res.text());
      const { meta, payload } = await res.json();
      if (id) {
        const name = meta?.filename || row.filename || id;
        downloadJson(payload, name.replace(/\.json$/i, "") + ".json");
        return;
      }
      entries.push({ category: row.category, source: row.source, pov_seat: row.pov_seat, payload });
    }
    const now = new Date();
    const date = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, "0")).join("");
    downloadJson({ format: "konten-dojo-paipu-bundle", version: 1, entries },
      "konten-dojo-paipu-all-" + date + ".json");
  } catch (e) {
    showToast("导出失败：" + e.message);
  }
}

async function deletePaipuLibrary() {
  const id = paipuLibSelectedId;
  const rows = id ? paipuLibEntries.filter(e => e.id === id) : paipuLibEntries;
  if (!rows.length) return;
  if (!id && !window.confirm("确认删除全部 " + rows.length + " 份牌谱吗？删除后无法恢复。")) return;
  const deleted = new Set();
  for (const row of rows) {
    try {
      const res = await fetch("/api/paipu/" + encodeURIComponent(row.id), { method: "DELETE" });
      if (!res.ok) throw new Error(await res.text());
      deleted.add(row.id);
      delete paipuLibSeatByEntry[row.id];
    } catch (e) {
      console.error("Delete failed", row.id, e);
    }
  }
  paipuLibEntries = paipuLibEntries.filter(e => !deleted.has(e.id));
  if (!id || deleted.has(paipuLibExpandedId)) paipuLibExpandedId = null;
  if (!id || deleted.has(paipuLibSelectedId)) paipuLibSelectedId = null;
  if (!await refreshPaipuLibrary()) renderPaipuLibrary();
  const failed = rows.length - deleted.size;
  showToast("已删除 " + deleted.size + " 份牌谱" + (failed ? "，失败 " + failed + " 份" : ""));
}

async function openSavedDojoEntry(entryId, targetTab) {
  try {
    const res = await fetch(`/api/paipu/file/${encodeURIComponent(entryId)}`);
    if (!res.ok) throw new Error(await res.text());
    const { payload } = await res.json();
    const tgt = targetTab === "play" ? "play" : "puzzle";
    if (tgt === "puzzle") switchTab(tgt, false);
    await applyImportedJson(payload, tgt);
  } catch (e) {
    console.error(e);
    showToast("打开牌谱失败：" + (e.message || e));
  }
}

const pendingReviews = new Set();
async function reviewSavedPaipu(entryId) {
  if (pendingReviews.has(entryId)) return;
  pendingReviews.add(entryId);
  renderPaipuLibrary();
  try {
    const res = await fetch(`/api/paipu/review/${encodeURIComponent(entryId)}`, {method:"POST"});
    const data = await res.json();
    if (!res.ok || !data.ok) throw new Error(data.detail || "未能重评这份牌谱");
    const entry = checkedSatori(data.entry);
    paipuLibEntries = paipuLibEntries.map(e => e.id === entryId ? entry : e);
    paipuLibExpandedId = entry.id;
    showToast(`Satori 重评完成 · 操作分 ${entry.overall_play} · 恶手 ${entry.bad_count}`);
    await refreshPaipuLibrary();
  } catch (e) {
    showToast(e.message || "重评失败，请稍后重试。");
  } finally {
    pendingReviews.delete(entryId);
    renderPaipuLibrary();
  }
}

async function openSavedMajsoulEntry(entryId, mode, povSeat = null, itemIndex = null) {
  try {
    const res = await fetch("/api/paipu/open_majsoul", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        entry_id: entryId,
        mode,
        pov_seat: povSeat,
        item_index: itemIndex,
        wall_mode: "original",
      }),
    });
    const job = await res.json();
    if (!res.ok) throw new Error(job.detail || "无法创建复盘任务");
    if (mode === "play") {
      await loadMajsoulPlayTurn(job.job_id, 0, "original");
      return;
    }
    await startMajsoulMistakeJob(job);
  } catch (e) {
    console.error(e);
    showToast("打开雀魂牌谱失败：" + (e.message || e));
  }
}

function _isTenhouEntry(e) {
  return e.category === "majsoul" && (e.source === "tenhou" || String(e.room || "").startsWith("天凤"));
}

function _isDojoReviewEntry(e) {
  return e.category === "majsoul" && (e.source === "dojo" || String(e.room || "").startsWith("道场"));
}

function _shortDate(timeStr) {
  const s = String(timeStr || "").trim();
  const m = s.match(/\b(\d{2}-\d{2})(?!\d)/);
  return m ? m[1] : s;
}

function _shortKyokuTitle(title) {
  return String(title || "")
    .replace(/局/g, "")
    .replace(/\s*[·•]\s*第/g, " ")
    .replace(/第(\d+巡)/g, "$1")
    .trim();
}

function paipuLuckTone(tag, score) {
  if (["天选", "好调", "天和", "好运"].includes(tag)) return "luck-good";
  if (["天谴", "小背", "大背"].includes(tag)) return "luck-poor";
  if (!tag && Number.isFinite(score)) return score >= 62 ? "luck-good" : score < 39 ? "luck-poor" : "luck-mid";
  return "luck-mid";
}

function paipuRate(s) {
  return s.decisions === 0 || !Number.isFinite(s.match_rate) ? null : s.match_rate;
}

function paipuPlayTone(score, good = 80, poor = 65) {
  if (!Number.isFinite(score)) return "mid";
  return score >= good ? "good" : score < poor ? "poor" : "mid";
}

function paipuRateTone(rate) {
  return "play-" + paipuPlayTone(rate, 85, 75);
}

function paipuAverages(shown) {
  const games = shown.filter(e => e.category === "majsoul");
  if (!games.length) return "";
  function mean(read) {
    const values = games.map(read).filter(Number.isFinite);
    return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;
  }
  function metric(label, value, tone, percent = false) {
    const width = Math.min(100, Math.max(0, value ?? 0));
    const text = value === null ? "—" : percent ? value.toFixed(1) + "%" : value.toFixed(0);
    return `<div class="pl-average ${tone}">
      <span>${label}</span><b>${text}</b>
      <div class="pl-track"><i style="width:${width}%"></i></div>
    </div>`;
  }
  const rank = mean(e => e.rank);
  const rate = mean(paipuRate);
  const play = mean(e => e.overall_play);
  const luck = mean(e => e.overall_luck);
  return `<div class="pl-averages">
    <div class="pl-average-rank"><b>${rank === null ? "—" : rank.toFixed(2)}</b><span>均顺 · ${games.length}场</span></div>
    <div class="pl-average-grid">
      ${metric("均妙手", rate, paipuRateTone(rate), true)}
      ${metric("均操作", play, "play-" + paipuPlayTone(play))}
      ${metric("均运气", luck, paipuLuckTone("", luck))}
    </div>
  </div>`;
}

function paipuMetrics(s, entry = null) {
  const rate = paipuRate(s);
  const tone = paipuRateTone(rate);
  const count = Number.isFinite(s.best_count) && s.decisions > 0 ? `${s.best_count}/${s.decisions}手` : "";
  const record = [Number.isFinite(s.wins) ? "和" + s.wins : "",
    Number.isFinite(s.deal_ins) ? "铳" + s.deal_ins : ""].filter(Boolean).join(" ");
  const tag = s.overall_luck_tag || "";
  const summary = s.luck_summary?.[0];
  const tip = [count, tag, summary, record].filter(Boolean).join(" · ");
  const parts = [
    `妙手 <span class="${tone}">${rate === null ? "—" : rate.toFixed(1) + "%"}</span>${!entry && count ? " (" + count + ")" : ""}`,
    `操作 <span class="play-${paipuPlayTone(s.overall_play)}">${Number.isFinite(s.overall_play) ? s.overall_play : "—"}</span>`,
    `运气 <span class="${paipuLuckTone(tag, s.overall_luck)}">${Number.isFinite(s.overall_luck) ? s.overall_luck : "—"}${entry ? "" : " " + evidenceText(tag)}</span>`,
  ];
  if (!entry && record) parts.push(record);
  const pending = entry && pendingReviews.has(entry.id);
  const recalc = entry && s.match_rate == null && s.decisions !== 0
    ? `<button class="pl-mini-btn" onclick="reviewSavedPaipu('${entry.id}')" ${pending ? "disabled" : ""}>${pending ? "补算中…" : "补算"}</button>` : "";
  return `<div class="pl-metrics ${entry ? "pl-row-sub" : ""}" title="${evidenceText(tip)}">
    ${parts.map(part => `<span>${part}</span>`).join("")}${recalc}
    ${!entry && summary ? `<div>${evidenceText(summary)}</div>` : ""}
  </div>`;
}

function renderPaipuLibrary() {
  const listEl = document.getElementById("paipuLibList");
  if (!listEl) return;

  const cntAll = paipuLibEntries.length;
  const cntMs = paipuLibEntries.filter(e => e.category === "majsoul" && !_isTenhouEntry(e) && !_isDojoReviewEntry(e)).length;
  const cntTh = paipuLibEntries.filter(e => _isTenhouEntry(e)).length;
  const cntPz = paipuLibEntries.filter(e => e.category === "puzzle").length;
  const cntPl = paipuLibEntries.filter(e => e.category === "play" || _isDojoReviewEntry(e)).length;

  const sel = document.getElementById("plFilterSel");
  if (sel && sel.options.length === 5) {
    sel.options[0].text = `全部 (${cntAll})`;
    sel.options[1].text = `雀魂 (${cntMs})`;
    sel.options[2].text = `天凤 (${cntTh})`;
    sel.options[3].text = `何切 (${cntPz})`;
    sel.options[4].text = `全局 (${cntPl})`;
  }

  const shown = paipuLibFilter === "all"
    ? paipuLibEntries
    : paipuLibFilter === "tenhou"
      ? paipuLibEntries.filter(e => _isTenhouEntry(e))
      : paipuLibFilter === "majsoul"
        ? paipuLibEntries.filter(e => e.category === "majsoul" && !_isTenhouEntry(e) && !_isDojoReviewEntry(e))
        : paipuLibFilter === "play"
          ? paipuLibEntries.filter(e => e.category === "play" || _isDojoReviewEntry(e))
          : paipuLibEntries.filter(e => e.category === paipuLibFilter);

  if (!shown.some(e => e.id === paipuLibSelectedId)) paipuLibSelectedId = null;
  for (const [buttonId, action] of [["plDeleteBtn", "删除"], ["plExportBtn", "导出"]]) {
    const button = document.getElementById(buttonId);
    if (!button) continue;
    button.textContent = action + (paipuLibSelectedId ? "牌谱" : "全部牌谱");
    button.disabled = !cntAll;
  }
  const summary = document.getElementById("plFabSummary");
  if (summary) {
    summary.textContent = paipuLibSelectedId ? "已选 1 份" : !cntAll ? "暂无牌谱"
      : cntPz && cntPz < cntAll ? `${cntAll - cntPz} 局 · ${cntPz} 题`
      : `共 ${cntAll} 份`;
  }

  if (!shown.length) {
    listEl.innerHTML = `<div class="pl-empty">
      暂无此类牌谱。<br>
      · 点击右下角 <b>保存牌谱</b> 可保存当前何切或全局进度<br>
      · 雀魂 / 天凤复盘牌谱时会自动归档至此<br>
      · 支持直接拖入 JSON 文件导入
    </div>`;
    return;
  }

  const header = `<div class="pl-ledger-head">
    <span>日期</span><span>来源</span><span>顺位</span>
    <span class="pl-score">终局点</span><span class="pl-item-btns">操作</span>
  </div>`;
  listEl.innerHTML = paipuAverages(shown) + header + shown.map(e => {
    const date = `<span class="pl-row-date">${evidenceText(_shortDate(e.time_str))}</span>`;
    const kind = e.category === "majsoul"
      ? `data-rank="${evidenceText(e.rank)}"`
      : `data-kind="${evidenceText(e.category)}"`;
    const card = `<div class="pl-row-card" ${kind} data-selected="${paipuLibSelectedId === e.id}"
      data-id="${evidenceText(e.id)}" onclick="togglePaipuSelection(event, this.dataset.id)">`;

    if (e.category === "majsoul") {
      const isTenhou = _isTenhouEntry(e);
      const isDojo = _isDojoReviewEntry(e);
      const badgeCls = isDojo ? "pl" : (isTenhou ? "th" : "ms");
      const badgeTxt = isDojo ? "全局" : (isTenhou ? "天凤" : "雀魂");
      const rank = evidenceText(e.rank);
      const score = Number(e.score).toLocaleString("en-US");
      const columns = `${date}
        <span class="pl-badge ${badgeCls}">${badgeTxt}</span>
        <b class="pl-rank">${rank}位</b>
        <span class="pl-score">${score}</span>`;
      if (e.model_tag !== SATORI_MODEL_TAG) {
        const pending = pendingReviews.has(e.id);
        return `<div class="pl-item pl-item-row">
          ${card}
            <div class="pl-row-main">
              ${columns}
              <span class="pl-item-btns">
                <button class="pl-mini-btn main-action" title="Satori 重评" onclick="reviewSavedPaipu('${e.id}')" ${pending ? "disabled" : ""}>
                  ${pending ? "复盘中…" : "重评"}</button>
              </span>
            </div>
          </div>
        </div>`;
      }
      const isOpen = paipuLibExpandedId === e.id;
      const seats = e.seats || [];
      const pov = seats.find(s => s.seat === e.pov_seat);
      const activeSeat = (paipuLibSeatByEntry[e.id] !== undefined)
        ? paipuLibSeatByEntry[e.id]
        : (e.pov_seat || 0);
      const sObj = seats.find(s => s.seat === activeSeat) || seats[0] || { seat: 0, bads: [], bad_count: 0 };
      const bads = sObj.bads || [];
      let badsHtml = "";
      if (isOpen) {
        const seatPills = seats.map(s =>
          `<button class="pl-seat-pill ${s.seat === sObj.seat ? "active" : ""}" title="${s.rank}位 ${evidenceText(s.name || ("席" + s.seat))}(${s.bad_count})" onclick="setPaipuSeat('${e.id}', ${s.seat})">${s.rank}位 ${evidenceText((s.name || ("席" + s.seat)).slice(0, 5))}(${s.bad_count})<small class="${paipuRateTone(paipuRate(s))}">${paipuRate(s) === null ? "—" : s.match_rate.toFixed(1) + "%"}</small></button>`
        ).join("");
        const rows = bads.length
          ? bads.map((b, bi) => `
              <div class="pl-bad-row">
                <b class="pl-bad-txt" title="${evidenceText(b.label)} ${b.turn}巡">${evidenceText(b.label)} ${b.turn}巡</b>
                <span class="pl-bad-txt" title="实打 ${evidenceText(b.actual)} → Satori ${evidenceText(b.best)}">${evidenceText(b.actual)}→${evidenceText(b.best)}</span>
                <span class="pl-loss" title="-ΔQ">-${Number(b.q_loss).toFixed(1)}</span>
                <button class="pl-mini-btn main-action" onclick="openSavedMajsoulEntry('${e.id}','puzzle',${sObj.seat},${bi})">何切</button>
                <button class="pl-mini-btn" onclick="openSavedMajsoulEntry('${e.id}','play',${sObj.seat},${bi})">转全局</button>
              </div>`).join("")
          : `<div style="font-size:11px;color:#7fa699;padding:4px 2px;">该视角本场无恶手</div>`;
        badsHtml = `<div class="pl-bads-box"><div class="pl-seat-pills">${seatPills}</div>${paipuMetrics(sObj)}${rows}</div>`;
      }
      const fullTip = `${e.room || badgeTxt} · ${e.rank}位 ${e.score} · Satori 操作分 ${e.overall_play} · 恶手 ${e.bad_count} · ${e.time_str || ""}`;
      return `<div class="pl-item pl-item-row" ${isOpen ? "data-expanded" : ""}>
        ${card}
          <div class="pl-row-main" title="${evidenceText(fullTip)}">
            ${columns}
            <span class="pl-item-btns">
              ${sObj.bad_count > 0
                ? `<button class="pl-mini-btn main-action" onclick="openSavedMajsoulEntry('${e.id}','mistakes',${sObj.seat})">错题(${sObj.bad_count})</button>`
                : `<b class="play-${paipuPlayTone(e.overall_play)}">${Number.isFinite(e.overall_play) ? e.overall_play + "分" : "—"}</b>`}
              <button class="pl-mini-btn" onclick="togglePaipuExpand('${e.id}')">${isOpen ? "收起▴" : "详情▾"}</button>
            </span>
          </div>
          ${paipuMetrics({...e, luck_summary:pov?.luck_summary}, e)}
        </div>
        ${badsHtml}
      </div>`;
    }

    const isPz = e.category === "puzzle";
    const shortT = _shortKyokuTitle(e.title || e.filename);
    const subTxt = String(e.subtitle || "").trim();
    const fullTip = `${e.title || e.filename}${subTxt ? " · " + subTxt : ""} · ${e.time_str || ""}`;
    return `<div class="pl-item pl-item-row">
      ${card}
        <div class="pl-row-main">
          ${date}
          <span class="pl-badge ${isPz ? "pz" : "pl"}">${isPz ? "何切" : "全局"}</span>
          <b class="pl-row-info" title="${evidenceText(fullTip)}">${evidenceText(shortT)}</b>
          <span class="pl-item-btns">
            ${isPz
              ? `<button class="pl-mini-btn main-action" onclick="openSavedDojoEntry('${e.id}','puzzle')">重做</button>
                 <button class="pl-mini-btn" onclick="openSavedDojoEntry('${e.id}','play')">转全局</button>`
              : `<button class="pl-mini-btn" onclick="openSavedDojoEntry('${e.id}','play')">续局</button>
                 <button class="pl-mini-btn main-action" onclick="openSavedDojoEntry('${e.id}','puzzle')">何切</button>`}
          </span>
        </div>
      </div>
    </div>`;
  }).join("");
}
