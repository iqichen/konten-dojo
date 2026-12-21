/* ===== Unified Right-Dock Paipu Manager ===== */
let paipuLibFilter = "all";
let paipuLibEntries = [];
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
    showToast("已打开雀魂回放，请登录并启用道场脚本");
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

let paipuCleanMode = false;

function setPaipuCleanMode(flag) {
  const next = !!flag;
  if (paipuCleanMode === next) return;
  paipuCleanMode = next;
  renderPaipuLibrary();
}

function togglePaipuCleanMode() {
  paipuCleanMode = !paipuCleanMode;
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
  const m = s.match(/(\d{2}-\d{2})/);
  return m ? m[1] : s;
}

function _shortKyokuTitle(title) {
  return String(title || "")
    .replace(/局/g, "")
    .replace(/\s*[·•]\s*第/g, " ")
    .replace(/第(\d+巡)/g, "$1")
    .trim();
}

function renderPaipuLibrary() {
  const listEl = document.getElementById("paipuLibList");
  if (!listEl) return;

  const cleanBtn = document.getElementById("plCleanBtn");
  if (cleanBtn) {
    cleanBtn.classList.toggle("active", paipuCleanMode);
    cleanBtn.setAttribute("aria-pressed", String(paipuCleanMode));
    cleanBtn.title = paipuCleanMode ? "退出清理模式" : "进入清理模式删除不需要的牌谱";
  }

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

  if (!shown.length) {
    listEl.innerHTML = `<div class="pl-empty">
      暂无此类牌谱。<br>
      · 点击右下角 <b>保存牌谱</b> 可保存当前何切或全局进度<br>
      · 雀魂 / 天凤复盘牌谱时会自动归档至此<br>
      · 支持直接拖入 JSON 文件导入
    </div>`;
    return;
  }

  listEl.innerHTML = shown.map(e => {
    const dtStr = _shortDate(e.time_str);
    const delBtn = paipuCleanMode
      ? `<button class="pl-del-x" onclick="deletePaipuEntry('${e.id}')" title="删除该牌谱">×</button>`
      : "";

    if (e.category === "majsoul") {
      const isTenhou = _isTenhouEntry(e);
      const isDojo = _isDojoReviewEntry(e);
      const badgeCls = isDojo ? "pl" : (isTenhou ? "th" : "ms");
      const badgeTxt = isDojo ? "全局" : (isTenhou ? "天凤" : "雀魂");
      if (e.model_tag !== SATORI_MODEL_TAG) {
        const pending = pendingReviews.has(e.id);
        return `<div class="pl-item pl-item-row${paipuCleanMode ? " clean-mode" : ""}">
          <div class="pl-row-main">
            <span class="pl-badge ${badgeCls}">${badgeTxt}</span>
            <span class="pl-row-info"><span class="pl-row-date">${evidenceText(dtStr)}</span>
              <b>${evidenceText(e.rank)}位 ${evidenceText(e.score)}</b></span>
            <span class="pl-item-btns">
              <button class="pl-mini-btn gold" onclick="reviewSavedPaipu('${e.id}')" ${pending ? "disabled" : ""}>
                ${pending ? "复盘中…" : "Satori 重评"}</button>${delBtn}
            </span>
          </div>
        </div>`;
      }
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
          `<button class="pl-seat-pill ${s.seat === sObj.seat ? "active" : ""}" onclick="setPaipuSeat('${e.id}', ${s.seat})">${s.rank}位 ${evidenceText((s.name || ("席" + s.seat)).slice(0, 5))}(${s.bad_count})</button>`
        ).join("");
        const rows = bads.length
          ? bads.map((b, bi) => `
              <div class="pl-bad-row">
                <span class="pl-bad-txt" title="${b.label} ${b.turn}巡 · 实打 ${b.actual} → Satori ${b.best}">
                  <b>${b.label} ${b.turn}巡</b> ${b.actual}→${b.best} <span style="color:#f87171;">-${Number(b.q_loss).toFixed(1)}</span>
                </span>
                <button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','puzzle',${sObj.seat},${bi})">何切</button>
                <button class="pl-mini-btn green" onclick="openSavedMajsoulEntry('${e.id}','play',${sObj.seat},${bi})">接管</button>
              </div>`).join("")
          : `<div style="font-size:11px;color:#7fa699;padding:4px 2px;">该视角本场无恶手</div>`;
        const luck = Number.isFinite(sObj.overall_luck) && (sObj.luck_version || sObj.overall_luck !== 50)
          ? `<div style="font-size:12px;color:#cbd5e1;padding:4px 2px;">运气分 ${sObj.overall_luck} ${evidenceText(sObj.overall_luck_tag || (sObj.luck_version ? "" : "旧版"))}${sObj.luck_summary?.[0] ? " · " + evidenceText(sObj.luck_summary[0]) : ""}</div>`
          : "";
        badsHtml = `<div class="pl-bads-box"><div class="pl-seat-pills">${seatPills}</div>${luck}${rows}</div>`;
      }
      const fullTip = `${e.room || badgeTxt} · ${e.rank}位 ${e.score} · Satori 操作分 ${e.overall_play} · 恶手 ${e.bad_count} · ${e.time_str || ""}`;
      return `<div class="pl-item pl-item-row${paipuCleanMode ? " clean-mode" : ""}" ${isOpen ? "data-expanded" : ""}>
        <div class="pl-row-main">
          <span class="pl-badge ${badgeCls}">${badgeTxt}</span>
          <span class="pl-row-info" title="${fullTip}">
            ${dtStr ? `<span class="pl-row-date">${dtStr}</span><span class="pl-row-dot">·</span>` : ""}<b>${e.rank}位 ${e.score}</b><span class="pl-row-dot">·</span><b style="color:#fde68a;">${e.overall_play}分</b>
          </span>
          <span class="pl-item-btns">
            ${sObj.bad_count > 0 ? `<button class="pl-mini-btn gold" onclick="openSavedMajsoulEntry('${e.id}','mistakes',${sObj.seat})">错题(${sObj.bad_count})</button>` : ""}
            <button class="pl-mini-btn" onclick="togglePaipuExpand('${e.id}')">${isOpen ? "收起▴" : "详情▾"}</button>
            ${delBtn}
          </span>
        </div>
        ${badsHtml}
      </div>`;
    }

    const isPz = e.category === "puzzle";
    const shortT = _shortKyokuTitle(e.title || e.filename);
    const subTxt = String(e.subtitle || "").trim();
    const fullTip = `${e.title || e.filename}${subTxt ? " · " + subTxt : ""} · ${e.time_str || ""}`;
    return `<div class="pl-item pl-item-row${paipuCleanMode ? " clean-mode" : ""}">
      <div class="pl-row-main">
        <span class="pl-badge ${isPz ? "pz" : "pl"}">${isPz ? "何切" : "全局"}</span>
        <span class="pl-row-info" title="${fullTip}">
          ${dtStr ? `<span class="pl-row-date">${dtStr}</span><span class="pl-row-dot">·</span>` : ""}<b>${shortT}</b>${subTxt ? `<span class="pl-row-dot">·</span><span class="pl-row-sub">${subTxt}</span>` : ""}
        </span>
        <span class="pl-item-btns">
          ${isPz
            ? `<button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">重做</button>
               <button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">接管</button>`
            : `<button class="pl-mini-btn green" onclick="openSavedDojoEntry('${e.id}','play')">续局</button>
               <button class="pl-mini-btn gold" onclick="openSavedDojoEntry('${e.id}','puzzle')">何切</button>`}
          ${delBtn}
        </span>
      </div>
    </div>`;
  }).join("");
}
