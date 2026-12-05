/* ===== Unified Right-Sidebar Paipu Library (Scheme 1) ===== */
let paipuLibOpen = false;
let paipuLibFilter = "all";
let paipuLibEntries = [];
let paipuLibExpandedId = null;
let paipuLibSeatByEntry = {};

function _getActiveMainView() {
  return document.getElementById(activeTab === "play" ? "playView" : "puzzleView");
}

function _getOrCreatePaipuSidebar() {
  let el = document.getElementById("paipuLibSidebar");
  if (!el) {
    el = document.createElement("div");
    el.id = "paipuLibSidebar";
    el.className = "sidebar paipu-lib-sidebar";
  }
  return el;
}

function closePaipuLibrary() {
  if (!paipuLibOpen) return;
  paipuLibOpen = false;
  const btn = document.getElementById("paipuLibBtn");
  if (btn) btn.classList.remove("active");
  const libEl = document.getElementById("paipuLibSidebar");
  if (libEl && libEl.parentNode) libEl.parentNode.removeChild(libEl);
  for (const vid of ["playView", "puzzleView"]) {
    const v = document.getElementById(vid);
    const orig = v && v.querySelector(".sidebar:not(#paipuLibSidebar)");
    if (orig) orig.style.display = "";
  }
}

async function openPaipuLibrary() {
  const view = _getActiveMainView();
  if (!view) return;
  paipuLibOpen = true;
  const btn = document.getElementById("paipuLibBtn");
  if (btn) btn.classList.add("active");
  const orig = view.querySelector(".sidebar:not(#paipuLibSidebar)");
  if (orig) orig.style.display = "none";
  const libEl = _getOrCreatePaipuSidebar();
  view.appendChild(libEl);
  renderPaipuLibrary();
  await refreshPaipuLibrary();
}

function togglePaipuLibrary() {
  if (paipuLibOpen) closePaipuLibrary();
  else openPaipuLibrary();
}

async function refreshPaipuLibrary() {
  try {
    const res = await fetch("/api/paipu/list?category=all");
    if (!res.ok) return;
    const d = await res.json();
    paipuLibEntries = Array.isArray(d.entries) ? d.entries : [];
    if (paipuLibOpen) renderPaipuLibrary();
  } catch (e) {
    console.error("refreshPaipuLibrary failed:", e);
  }
}

function setPaipuLibFilter(cat) {
  paipuLibFilter = cat;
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
    showToast("当前局面尚未就绪，稍后再收藏");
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
    showToast(`⭐ 已收藏到牌谱库：${d.entry.title}`);
    await refreshPaipuLibrary();
  } catch (e) {
    console.error(e);
    showToast("❌ 收藏失败：" + (e.message || e));
  }
}

async function deletePaipuEntry(entryId) {
  try {
    const res = await fetch(`/api/paipu/${encodeURIComponent(entryId)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(await res.text());
    paipuLibEntries = paipuLibEntries.filter(e => e.id !== entryId);
    if (paipuLibExpandedId === entryId) paipuLibExpandedId = null;
    renderPaipuLibrary();
    showToast("🗑️ 已删除该牌谱");
  } catch (e) {
    showToast("❌ 删除失败：" + (e.message || e));
  }
}

async function openSavedDojoEntry(entryId, targetTab) {
  try {
    const res = await fetch(`/api/paipu/file/${encodeURIComponent(entryId)}`);
    if (!res.ok) throw new Error(await res.text());
    const { payload } = await res.json();
    closePaipuLibrary();
    if (targetTab === "play") {
      switchTab("play");
    } else {
      switchTab("puzzle");
    }
    await applyImportedJson(payload);
  } catch (e) {
    console.error(e);
    showToast("❌ 打开牌谱失败：" + (e.message || e));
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
    if (!res.ok) throw new Error(await res.text());
    const job = await res.json();
    closePaipuLibrary();
    if (mode === "play") {
      await loadMajsoulPlayTurn(job.job_id, 0, "original");
      return;
    }
    await startMajsoulMistakeJob(job);
  } catch (e) {
    console.error(e);
    showToast("❌ 打开雀魂牌谱失败：" + (e.message || e));
  }
}

function renderPaipuLibrary() {
  const el = document.getElementById("paipuLibSidebar");
  if (!el || !paipuLibOpen) return;

  const cntAll = paipuLibEntries.length;
  const cntMs = paipuLibEntries.filter(e => e.category === "majsoul").length;
  const cntPz = paipuLibEntries.filter(e => e.category === "puzzle").length;
  const cntPl = paipuLibEntries.filter(e => e.category === "play").length;

  const shown = paipuLibFilter === "all"
    ? paipuLibEntries
    : paipuLibEntries.filter(e => e.category === paipuLibFilter);

  const listHtml = !shown.length
    ? `<div class="pl-empty">
        暂无此类牌谱记录。<br>
        · 点顶栏 <b>⭐ 收藏</b> 可保存当前考题或实战局面<br>
        · 在雀魂点开历史牌谱复盘会自动归档至此<br>
        · 也支持直接把 JSON 文件拖进本页面
      </div>`
    : shown.map(e => {
        if (e.category === "majsoul") {
          const isOpen = paipuLibExpandedId === e.id;
          const seats = e.seats || [];
          const activeSeat = (paipuLibSeatByEntry[e.id] !== undefined)
            ? paipuLibSeatByEntry[e.id]
            : (e.pov_seat || 0);
          const sObj = seats.find(s => s.seat === activeSeat) || seats[0] || { seat: 0, bads: [], bad_count: 0 };
          const bads = sObj.bads || [];
          let badsHtml = "";
          if (isOpen) {
            const seatPills = seats.map(s =>
              `<button class="pl-seat-pill ${s.seat === sObj.seat ? "active" : ""}" onclick="setPaipuSeat('${e.id}', ${s.seat})">${s.rank}位 ${(s.name || ("席" + s.seat)).slice(0, 5)}(${s.bad_count})</button>`
            ).join("");
            const rows = bads.length
              ? bads.map((b, bi) => `
                  <div class="pl-bad-row">
                    <span class="pl-bad-txt" title="${b.label} ${b.turn}巡：实打 ${b.actual} → AI ${b.best}">
                      <b>${b.label} ${b.turn}巡</b> ${b.actual}→${b.best} <span style="color:#f87171;">-${Number(b.q_loss).toFixed(1)}</span>
                    </span>
                    <button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','puzzle',${sObj.seat},${bi})">🎯</button>
                    <button class="pl-mini-btn green" onclick="openSavedMajsoulEntry('${e.id}','play',${sObj.seat},${bi})">🀄</button>
                  </div>`).join("")
              : `<div style="font-size:11px;color:#7fa699;padding:4px 2px;">该视角本场无恶手 🎉</div>`;
            badsHtml = `<div class="pl-bads-box"><div class="pl-seat-pills">${seatPills}</div>${rows}</div>`;
          }
          return `<div class="pl-item">
            <div class="pl-item-top">
              <span class="pl-badge ms">雀魂</span>
              <span class="pl-item-title">${e.room || "雀魂"} · ${e.rank}位 ${e.score}</span>
              <span class="pl-item-time">${e.time_str || ""}</span>
            </div>
            <div class="pl-item-sub">
              <span>操作 <b style="color:#fde68a;">${e.overall_play}</b> · 恶手 ${e.bad_count}</span>
              <span class="pl-item-btns">
                ${sObj.bad_count > 0 ? `<button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','mistakes',${sObj.seat})">⚡ 错题(${sObj.bad_count})</button>` : ""}
                <button class="pl-mini-btn" onclick="togglePaipuExpand('${e.id}')">${isOpen ? "收起 ▴" : "恶手 ▾"}</button>
                <button class="pl-mini-btn danger" onclick="deletePaipuEntry('${e.id}')" title="删除">🗑️</button>
              </span>
            </div>
            ${badsHtml}
          </div>`;
        }

        const isPz = e.category === "puzzle";
        return `<div class="pl-item">
          <div class="pl-item-top">
            <span class="pl-badge ${isPz ? "pz" : "pl"}">${isPz ? "考题" : "实战"}</span>
            <span class="pl-item-title">${e.title || e.filename}</span>
            <span class="pl-item-time">${e.time_str || ""}</span>
          </div>
          <div class="pl-item-sub">
            <span>${e.subtitle || ""}</span>
            <span class="pl-item-btns">
              ${isPz
                ? `<button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">🎯 重练</button>
                   <button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">🀄 亲手打</button>`
                : `<button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">⚔️ 续打</button>
                   <button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">🎯 转考题</button>`}
              <button class="pl-mini-btn danger" onclick="deletePaipuEntry('${e.id}')" title="删除">🗑️</button>
            </span>
          </div>
        </div>`;
      }).join("");

  el.innerHTML = `
    <div class="side-card pl-card">
      <div class="pl-hdr">
        <span class="pl-hdr-title">📂 牌谱库</span>
        <span class="pl-hdr-actions">
          <button class="pl-mini-btn" onclick="exportCurrentJson()" title="将当前局面导出为 JSON 文件分享">📥 导出</button>
          <button class="pl-mini-btn" onclick="triggerImportJson()" title="从电脑导入本地 JSON 牌谱">📂 导入</button>
          <button class="pl-mini-btn" onclick="closePaipuLibrary()" title="关闭牌谱库">✕</button>
        </span>
      </div>
      <div class="pl-tabs">
        <button class="pl-tab ${paipuLibFilter === "all" ? "active" : ""}" onclick="setPaipuLibFilter('all')">全部 ${cntAll}</button>
        <button class="pl-tab ${paipuLibFilter === "majsoul" ? "active" : ""}" onclick="setPaipuLibFilter('majsoul')">雀魂 ${cntMs}</button>
        <button class="pl-tab ${paipuLibFilter === "puzzle" ? "active" : ""}" onclick="setPaipuLibFilter('puzzle')">考题 ${cntPz}</button>
        <button class="pl-tab ${paipuLibFilter === "play" ? "active" : ""}" onclick="setPaipuLibFilter('play')">实战 ${cntPl}</button>
      </div>
      <div class="pl-list">${listHtml}</div>
    </div>`;
}
