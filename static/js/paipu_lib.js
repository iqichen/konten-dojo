/* ===== Unified Right-Dock Paipu Manager ===== */
let paipuLibFilter = "all";
let paipuLibEntries = [];
let paipuLibExpandedId = null;
let paipuLibSeatByEntry = {};

async function refreshPaipuLibrary() {
  try {
    const res = await fetch("/api/paipu/list?category=all");
    if (!res.ok) return;
    const d = await res.json();
    paipuLibEntries = Array.isArray(d.entries) ? d.entries : [];
    renderPaipuLibrary();
  } catch (e) {
    console.error("refreshPaipuLibrary failed:", e);
  }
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
    showToast("当前局面尚未就绪，稍后再存局");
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
    showToast(`已存局：${d.entry.title}`);
    await refreshPaipuLibrary();
  } catch (e) {
    console.error(e);
    showToast("存局失败：" + (e.message || e));
  }
}

async function deletePaipuEntry(entryId) {
  try {
    const res = await fetch(`/api/paipu/${encodeURIComponent(entryId)}`, { method: "DELETE" });
    if (!res.ok) throw new Error(await res.text());
    paipuLibEntries = paipuLibEntries.filter(e => e.id !== entryId);
    if (paipuLibExpandedId === entryId) paipuLibExpandedId = null;
    renderPaipuLibrary();
    showToast("已删除该牌谱");
  } catch (e) {
    showToast("删除失败：" + (e.message || e));
  }
}

async function openSavedDojoEntry(entryId, targetTab) {
  try {
    const res = await fetch(`/api/paipu/file/${encodeURIComponent(entryId)}`);
    if (!res.ok) throw new Error(await res.text());
    const { payload } = await res.json();
    const tgt = targetTab === "play" ? "play" : "puzzle";
    switchTab(tgt);
    await applyImportedJson(payload, tgt);
  } catch (e) {
    console.error(e);
    showToast("打开牌谱失败：" + (e.message || e));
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

function renderPaipuLibrary() {
  const listEl = document.getElementById("paipuLibList");
  if (!listEl) return;

  const cntAll = paipuLibEntries.length;
  const cntMs = paipuLibEntries.filter(e => e.category === "majsoul").length;
  const cntPz = paipuLibEntries.filter(e => e.category === "puzzle").length;
  const cntPl = paipuLibEntries.filter(e => e.category === "play").length;

  const sel = document.getElementById("plFilterSel");
  if (sel && sel.options.length === 4) {
    sel.options[0].text = `全部 (${cntAll})`;
    sel.options[1].text = `雀魂 (${cntMs})`;
    sel.options[2].text = `何切 (${cntPz})`;
    sel.options[3].text = `全局 (${cntPl})`;
  }

  const shown = paipuLibFilter === "all"
    ? paipuLibEntries
    : paipuLibEntries.filter(e => e.category === paipuLibFilter);

  if (!shown.length) {
    listEl.innerHTML = `<div class="pl-empty">
      暂无此类牌谱。<br>
      · 点击底部 <b>存局</b> 可保存当前何切或全局进度<br>
      · 雀魂复盘历史牌谱时会自动归档至此<br>
      · 支持直接拖入 JSON 文件导入
    </div>`;
    return;
  }

  listEl.innerHTML = shown.map(e => {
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
                <button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','puzzle',${sObj.seat},${bi})">何切</button>
                <button class="pl-mini-btn green" onclick="openSavedMajsoulEntry('${e.id}','play',${sObj.seat},${bi})">接管</button>
              </div>`).join("")
          : `<div style="font-size:11px;color:#7fa699;padding:4px 2px;">该视角本场无恶手</div>`;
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
            ${sObj.bad_count > 0 ? `<button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','mistakes',${sObj.seat})">错题(${sObj.bad_count})</button>` : ""}
            <button class="pl-mini-btn" onclick="togglePaipuExpand('${e.id}')">${isOpen ? "收起 ▴" : "详情 ▾"}</button>
            <button class="pl-mini-btn danger" onclick="deletePaipuEntry('${e.id}')" title="删除">删</button>
          </span>
        </div>
        ${badsHtml}
      </div>`;
    }

    const isPz = e.category === "puzzle";
    return `<div class="pl-item">
      <div class="pl-item-top">
        <span class="pl-badge ${isPz ? "pz" : "pl"}">${isPz ? "何切" : "全局"}</span>
        <span class="pl-item-title">${e.title || e.filename}</span>
        <span class="pl-item-time">${e.time_str || ""}</span>
      </div>
      <div class="pl-item-sub">
        <span>${e.subtitle || ""}</span>
        <span class="pl-item-btns">
          ${isPz
            ? `<button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">重做</button>
               <button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">接管</button>`
            : `<button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">续局</button>
               <button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">何切</button>`}
          <button class="pl-mini-btn danger" onclick="deletePaipuEntry('${e.id}')" title="删除">删</button>
        </span>
      </div>
    </div>`;
  }).join("");
}
