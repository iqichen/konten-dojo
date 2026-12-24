/* ===== Unified Right-Dock Paipu Manager ===== */
let paipuLibFilter = "all";
let paipuLibEntries = [];
let paipuRefreshVersion = 0;
let paipuLibSelectedId = null;
let paipuLibExpandedId = null;
let paipuLibTagEditId = null;
let plTagManage = false;
let plTagAction = null;
let plTagBusy = false;
let paipuLibSeatByEntry = {};

const plViews = {all:"全部牌谱", starred:"★ 我的收藏", majsoul:"雀魂", tenhou:"天凤",
  puzzle:"何切", play:"全局", mistake_set:"错题集", bad:"高恶手", fourth:"四位对局", pending:"待补算"};
const plSources = ["majsoul","tenhou","play","puzzle","mistake_set"];
const plDefaults = {sort:"", source:"", format:"", rank:"", status:""};
let plConditions = {...plDefaults};
let plQuery = "";
let plMenuScope = false;

function paipuLinkSource(value) {
  const raw = value.trim();
  if (/^\d{10}gm-[a-f\d]{4}-[a-f\d]{4,}-[a-f\d]{8}$/i.test(raw)) return "tenhou";
  if (!raw.includes("?")) return "";
  let url;
  try {
    url = new URL(/^https?:\/\//i.test(raw) ? raw : "https://" + raw);
  } catch { return ""; }
  if (/(^|\.)tenhou\.net$/.test(url.hostname) && url.searchParams.get("log")?.trim()) return "tenhou";
  if (/(^|\.)(maj-soul\.(com|net)|mahjongsoul\.com|mahjongsoul\.game\.yo-star\.com)$/.test(url.hostname)
      && url.searchParams.get("paipu")?.trim()) return "majsoul";
  return "";
}

function isPaipuUrl(value) {
  return !!paipuLinkSource(value);
}

function searchPaipu(value) {
  const input = document.getElementById("plUrlInput");
  if (input && input.value !== value) input.value = value;
  const clear = document.getElementById("plClear");
  if (clear) clear.hidden = !value;
  const ready = isPaipuUrl(value);
  document.getElementById("plUrlBtn")?.classList.toggle("is-ready", ready);
  plQuery = ready ? "" : value.trim().toLowerCase();
  renderPaipuLibrary();
}

function paipuSearchKey(event) {
  if (!event.isComposing && event.key === "Enter" && isPaipuUrl(event.target.value)) return reviewPaipuUrl();
}

function reviewPaipuUrl() {
  return importPaipuFromUrl();
}

function paipuSource(e) {
  return _isDojoReviewEntry(e) ? "play" : _isTenhouEntry(e) ? "tenhou" : e.category;
}

function matchesPaipuView(e, key) {
  switch (key) {
    case "all": return true;
    case "starred": return !!e.starred;
    case "bad": return e.bad_count >= 10;
    case "fourth": return e.rank === 4;
    case "pending": return e.category === "majsoul" && (needsPaipuReview(e) || paipuRate(e) === null);
    default: return key.startsWith("#") ? e.tags?.includes(key.slice(1)) : paipuSource(e) === key;
  }
}

function hasPaipuLedger(e) {
  return e.category === "majsoul" || e.category === "mistake_set";
}

function matchesPaipuFormat(e, format) {
  if (!format) return true;
  if (!hasPaipuLedger(e)) return false;
  const half = format === "hanchan";
  return e.is_hanchan === half || String(e.room || "").includes(half ? "半庄" : "东风");
}

function puzzleSourceSelected() {
  return plConditions.source === "puzzle";
}

function setPaipuCondition(field, value) {
  plConditions[field] = value;
  if (puzzleSourceSelected()) {
    plConditions.format = plConditions.rank = "";
  }
  renderPaipuLibrary();
}

function paipuResults() {
  const {source, rank, format, status, sort} = plConditions;
  const rows = paipuLibEntries.filter(e => {
    if (!matchesPaipuView(e, paipuLibFilter) || (source && paipuSource(e) !== source) ||
        (rank && e.rank !== Number(rank)) ||
        !matchesPaipuFormat(e, format) || (status === "bad" && !(e.bad_count > 0)) ||
        (status === "pending" && !matchesPaipuView(e, status))) return false;
    if (!plQuery) return true;
    return [e.time_str, plViews[paipuSource(e)], e.room, e.pov_name, ...(e.seats || []).map(s => s.name),
      e.rank ? e.rank + "位" : "", e.title, e.subtitle, ...(e.tags || []).map(t => "#" + t), e.ms_uuid]
      .some(v => v && String(v).toLowerCase().includes(plQuery));
  });
  // The index already stores newest first. Stable ties retain that order.
  const read = {bad:e => e.bad_count, play:e => e.overall_play, rate:paipuRate, score:e => e.score}[sort];
  if (!read) return rows;
  const direction = sort === "bad" || sort === "score" ? -1 : 1;
  function value(e) {
    const n = read(e);
    return Number.isFinite(n) ? direction * n : Infinity;
  }
  return rows.sort((a,b) => value(a) - value(b));
}

function paipuFiltered() {
  return !!(plQuery || Object.values(plConditions).some(Boolean) ||
    (paipuLibFilter !== "all" && (plMenuScope || !plSources.includes(paipuLibFilter))));
}

function choosePaipuView(key) {
  togglePaipuMenu();
  setPaipuLibFilter(key, true);
}

function clearPaipuFilters() {
  plConditions = {...plDefaults};
  paipuLibFilter = "all";
  plMenuScope = false;
  const sel = document.getElementById("plFilterSel");
  if (sel) sel.value = "all";
  togglePaipuMenu();
  searchPaipu("");
}

function onPaipuViewBtnClick() {
  if (paipuLibFilter.startsWith("#")) return choosePaipuView("all");
  togglePaipuMenu("plViews");
}

function togglePaipuMenu(id) {
  const rerender = plTagManage || (id && paipuLibTagEditId !== null);
  if (id) paipuLibTagEditId = null;
  plTagManage = false;
  plTagAction = null;
  for (const key of ["plViews", "plSortPop"]) {
    const menu = document.getElementById(key);
    if (menu) menu.hidden = key !== id || !menu.hidden;
  }
  if (rerender) renderPaipuLibrary();
}

function paipuEscape(event) {
  if (event.key !== "Escape" || event.isComposing) return;
  if (plTagAction) return setPaipuTagAction(event);
  togglePaipuMenu();
  if (paipuLibTagEditId !== null) {
    paipuLibTagEditId = null;
    renderPaipuLibrary();
  }
}

if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("click", event => {
    // Option clicks can rebuild the popup before this listener runs.
    if (!event.composedPath().some(node => node.matches?.(".pl-popup,#plViewBtn,#plSortBtn"))) togglePaipuMenu();
  });
  document.addEventListener("keydown", paipuEscape);
}

function paipuTagCounts() {
  const counts = new Map();
  for (const row of paipuLibEntries) {
    for (const tag of row.tags || []) counts.set(tag, (counts.get(tag) || 0) + 1);
  }
  return [...counts].sort((a,b) => b[1] - a[1]);
}

function togglePaipuTagManage(event) {
  event.stopPropagation();
  plTagManage = !plTagManage;
  plTagAction = null;
  renderPaipuMenus(paipuTagCounts());
}

function setPaipuTagAction(event, mode, tag) {
  event.stopPropagation();
  plTagAction = mode ? {mode, tag} : null;
  renderPaipuMenus(paipuTagCounts());
  if (mode === "rename") document.getElementById("plRenameInput")?.select();
}

async function managePaipuTag(event, value) {
  event.stopPropagation();
  if (!plTagAction || plTagBusy || plSaving.size) return;
  const {tag, mode} = plTagAction;
  const next = mode === "delete" ? null : cleanPaipuTag(value || "");
  if (next === "") return showToast("请输入新标签名");
  if (next === tag) return setPaipuTagAction(event);
  plTagAction.draft = value;
  plTagBusy = true;
  renderPaipuLibrary();
  try {
    const res = await fetch("/api/paipu/tags/manage", {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({old_tag:tag, new_tag:next})
    });
    if (res.status === 400) return showToast((await res.json()).detail);
    if (!res.ok) throw new Error("保存失败");
    const {updated, new_tag} = await res.json();
    if (!Number.isInteger(updated) || new_tag !== next) throw new Error("标签更新响应无效");
    ++paipuRefreshVersion;
    for (const row of paipuLibEntries) {
      if (!row.tags?.includes(tag)) continue;
      row.tags = [...new Set(row.tags.map(t => t === tag ? new_tag : t).filter(Boolean))];
    }
    if (paipuLibFilter === "#" + tag) paipuLibFilter = new_tag ? "#" + new_tag : "all";
    if (!paipuLibEntries.some(row => row.tags?.length)) plTagManage = false;
    plTagAction = null;
    showToast(new_tag ? `已将 #${tag} 改为 #${new_tag} · ${updated} 场` : `已从 ${updated} 场移除 #${tag}，牌谱已保留`);
  } catch {
    showToast("标签更新失败，请重试");
  } finally {
    plTagBusy = false;
    renderPaipuLibrary();
  }
}

function paipuTagMenuRow(tag, n, view) {
  const label = evidenceText(tag);
  const normal = view("#" + tag, n);
  if (!plTagManage) return normal;
  const disabled = plTagBusy || plSaving.size ? "disabled" : "";
  const cancel = '<button onclick="setPaipuTagAction(event)">取消</button>';
  if (plTagAction?.tag !== tag) {
    return `<div class="pl-tag-line" data-tag="${label}">${normal}
      <button ${disabled} onclick="setPaipuTagAction(event,'rename',this.parentElement.dataset.tag)">改名</button>
      <button ${disabled} onclick="setPaipuTagAction(event,'delete',this.parentElement.dataset.tag)">删除</button></div>`;
  }
  if (plTagAction.mode === "delete") {
    return `<div class="pl-tag-line"><span>#${label} · 从 ${n} 场移除？<small>仅移除标签，保留牌谱</small></span>
      <button ${disabled} onclick="managePaipuTag(event)">确认</button>${cancel}</div>`;
  }
  return `<div class="pl-tag-line">
    <input id="plRenameInput" value="${evidenceText(plTagAction.draft ?? tag)}" aria-label="新标签名" ${disabled}
      onkeydown="if(!event.isComposing && event.key==='Enter') managePaipuTag(event,this.value)">
    <button ${disabled} onclick="managePaipuTag(event,this.previousElementSibling.value)">保存</button>${cancel}</div>`;
}

function renderPaipuMenus(tags) {
  const trigger = document.getElementById("plViewBtn");
  if (!trigger) return;
  const isTag = paipuLibFilter.startsWith("#");
  trigger.textContent = isTag ? `${paipuLibFilter} ×` : (plViews[paipuLibFilter] || paipuLibFilter) + " ▾";
  trigger.setAttribute?.("aria-pressed", String(isTag));
  trigger.title = isTag ? "点击取消标签筛选" : "牌谱分类与标签";
  const active = paipuFiltered();
  document.getElementById("plSortBtn").setAttribute("aria-pressed", active);
  function view(key, count) {
    return `<button aria-pressed="${key === paipuLibFilter}" data-key="${evidenceText(key)}"
      onclick="choosePaipuView(this.dataset.key)">${evidenceText(plViews[key] || key)}<small>${count}</small></button>`;
  }
  const groups = [["all","starred"]]
    .map(keys => keys.map(key => view(key, paipuLibEntries.filter(e => matchesPaipuView(e,key)).length)).join(""));
  if (tags.length) groups.push(`<div class="pl-tag-line"><span>标签</span>
    <button class="pl-tag-mgr-btn" onclick="togglePaipuTagManage(event)">${plTagManage ? "完成" : "管理"}</button></div>`
    + tags.map(([tag,n]) => paipuTagMenuRow(tag,n,view)).join(""));
  document.getElementById("plViews").innerHTML = groups.join("<hr>");
  function line(field, label, options, tail = "") {
    const disabled = puzzleSourceSelected() && (field === "format" || field === "rank");
    return `<div><b>${label}</b>${options.map(([key,text]) =>
      `<button aria-pressed="${key === plConditions[field]}" data-key="${key}" ${disabled ? "disabled" : ""}
        onclick="setPaipuCondition('${field}',this.dataset.key)">${text}</button>`
    ).join("")}${tail}</div>`;
  }
  const any = ["","不限"];
  document.getElementById("plSortPop").innerHTML =
    line("sort","排序",[["","最新"],["bad","恶手最多"],["play","操作最低"],["rate","妙手最低"],["score","终局点最高"]]) +
    line("source","来源",[any,...plSources.map(key => [key,plViews[key]])]) +
    line("format","局制",[any,["hanchan","半庄"],["east","东风"]]) +
    line("rank","顺位",[any,...["1","2","3","4"].map(r => [r,r+"位"])]) +
    line("status","状态",[any,["bad","有恶手"],["pending","待补算"]],
      `<button class="pl-reset" onclick="clearPaipuFilters()" ${active ? "" : "disabled"}>重置</button>`);
}

const plSaving = new Set();
async function patchPaipu(id, changes) {
  const row = paipuLibEntries.find(e => e.id === id);
  if (!row || plSaving.has(id) || plTagBusy) return;
  plSaving.add(id);
  const before = {starred:!!row.starred, tags:row.tags || []};
  Object.assign(row, changes);
  renderPaipuLibrary();
  try {
    const res = await fetch("/api/paipu/" + encodeURIComponent(id) + "/meta", {
      method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify(changes)
    });
    if (!res.ok) throw new Error("保存失败");
    ++paipuRefreshVersion;
    const current = paipuLibEntries.find(e => e.id === id);
    if (current) Object.assign(current, changes);
    return true;
  } catch {
    const current = paipuLibEntries.find(e => e.id === id);
    if (current) Object.assign(current, before);
    showToast("星标或标签保存失败，已撤销");
    return false;
  } finally {
    plSaving.delete(id);
    renderPaipuLibrary();
  }
}

function togglePaipuStar(event,id) {
  event.stopPropagation();
  return patchPaipu(id, {starred:!paipuLibEntries.find(e => e.id === id)?.starred});
}

function cleanPaipuTag(raw) {
  return [...raw.replace(/^[#\s]+/, "")].slice(0,5).join("").trimEnd();
}

function editPaipuTag(id, raw, remove = false) {
  const tag = cleanPaipuTag(raw);
  const tags = paipuLibEntries.find(e => e.id === id)?.tags || [];
  if (!tag || tags.includes(tag) !== remove) return;
  if (!remove && tag !== "错题集" && tags.filter(t => t !== "错题集").length >= 2)
    return showToast("每份牌谱最多 2 个标签");
  return patchPaipu(id, {tags:remove ? tags.filter(t => t !== tag) : [...tags, tag]});
}

function togglePaipuTagEditor(event, id) {
  event.stopPropagation();
  togglePaipuMenu();
  paipuLibTagEditId = paipuLibTagEditId === id ? null : id;
  renderPaipuLibrary();
}

async function submitPaipuTag(input) {
  const id = input.closest(".pl-editor").dataset.id;
  const draft = input.value;
  const pending = editPaipuTag(id, draft);
  if (!pending) return;
  input.value = "";
  const saved = await pending;
  const current = document.getElementById("plTagInput");
  if (current && paipuLibTagEditId === id) {
    if (!saved) current.value = draft;
    if (!document.activeElement || document.activeElement === document.body) current.focus({preventScroll:true});
  }
}

function paipuChips(e) {
  const tags = e.tags || [];
  const chips = tags.slice(0,tags.includes("错题集") ? 3 : 2).map(t =>
    `<button class="pl-chip" title="#${evidenceText(t)}" data-tag="${evidenceText(t)}"
      onclick="event.stopPropagation();choosePaipuView('#'+this.dataset.tag)">#${evidenceText(t)}</button>`).join("");
  const text = tags.length ? "+" : "+标签";
  const title = tags.map(t => "#" + t).join(" · ") || "添加标签";
  return chips + `<button class="pl-chip pl-editor-toggle" title="${evidenceText(title)}" aria-label="编辑标签"
    data-id="${evidenceText(e.id)}" aria-expanded="${paipuLibTagEditId === e.id}"
    onclick="togglePaipuTagEditor(event, this.dataset.id)">${text}</button>`;
}

function paipuEditor(e, counts) {
  const tags = e.tags || [];
  const common = [...new Set([...counts.map(([t]) => t), "押引","立直","鸣牌","好局"])];
  const disabled = plSaving.has(e.id) || plTagBusy ? "disabled" : "";
  const chip = (t, remove) => `<button class="pl-chip" ${disabled} data-tag="${evidenceText(t)}"
    onclick="editPaipuTag(this.closest('.pl-editor').dataset.id,this.dataset.tag,${remove})">${remove ? "#" : ""}${evidenceText(t)}${remove ? " ×" : ""}</button>`;
  return `<div class="pl-editor" data-id="${evidenceText(e.id)}">
    <div>${tags.map(t => chip(t,true)).join("")}
      <button class="pl-mini-btn" onclick="togglePaipuTagEditor(event,this.closest('.pl-editor').dataset.id)">完成</button></div>
    <div><input id="plTagInput" placeholder="输入自定义标签…" aria-label="添加标签" ${disabled}
      onkeydown="if(!event.isComposing && event.key==='Enter') submitPaipuTag(this)">
      <button class="pl-mini-btn main-action" ${disabled} onclick="submitPaipuTag(this.previousElementSibling)">添加</button></div>
    <div>${common.filter(t => !tags.includes(t)).slice(0,4).map(t => chip(t,false)).join("")}</div>
  </div>`;
}

async function importPaipuFromUrl() {
  const input = document.getElementById("plUrlInput");
  const btn = document.getElementById("plUrlBtn");
  const raw = (input ? input.value : "").trim();
  if (!raw) {
    showToast("请先粘贴天凤或雀魂牌谱链接");
    return;
  }

  // 1) Majsoul replay URL -> open in new tab so Tampermonkey passively captures & archives it
  const source = paipuLinkSource(raw);
  if (source === "majsoul") {
    const targetUrl = /^https?:\/\//i.test(raw) ? raw : ("https://" + raw);
    window.addEventListener("focus", refreshPaipuLibrary, {once: true});
    window.open(targetUrl, "_blank", "noopener");
    clearPaipuFilters();
    showToast("已打开雀魂回放，请登录并启用「魂天道场·雀魂助手」");
    return;
  }

  // 2) Tenhou replay URL or raw log ID -> fetch & review directly on backend
  if (source !== "tenhou") {
    showToast("请粘贴天凤（tenhou.net）或雀魂牌谱链接");
    return;
  }

  if (btn) { btn.disabled = true; btn.textContent = "解析中…"; }
  try {
    const res = await fetch("/api/paipu/import_url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: raw }),
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(d.detail || `HTTP ${res.status}`);
    if (!d.entry?.id || d.archive_ok === false || d.review?.archive_ok === false) {
      showToast("复盘已完成，牌谱保存失败");
      return;
    }
    clearPaipuFilters();
    await refreshPaipuLibrary();
    paipuLibExpandedId = d.entry.id;
    renderPaipuLibrary();
    showToast(`${SATORI_DISPLAY_NAME} 已复盘天凤牌谱 · 操作分 ${d.entry?.overall_play ?? "-"} · 恶手 ${d.entry?.bad_count ?? 0}`);
  } catch (e) {
    console.error("importPaipuFromUrl failed:", e);
    showToast(e.message || "拉取天凤牌谱失败");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "复盘"; }
  }
}

async function openPaipuReview(entryId, seat) {
  _applyDockModeUi("paipu");
  const refreshed = await refreshPaipuLibrary();
  if (refreshed === false) return;
  if (!refreshed) return showToast("牌谱读取失败");
  const entry = paipuLibEntries.find(e => e.id === entryId && e.category === "majsoul");
  if (!entry) return showToast("未找到对应牌谱");
  if (seat !== null && entry.seats?.some(s => s.seat === Number(seat))) {
    paipuLibSeatByEntry[entryId] = Number(seat);
  }
  clearPaipuFilters();
  paipuLibExpandedId = entryId;
  renderPaipuLibrary();
  document.querySelector(".pl-item[data-expanded]")?.scrollIntoView({block:"start"});
}

async function refreshPaipuLibrary() {
  const version = ++paipuRefreshVersion;
  try {
    const res = await fetch("/api/paipu/list?category=all");
    if (version !== paipuRefreshVersion) return false;
    if (!res.ok) return;
    const d = await res.json();
    if (version !== paipuRefreshVersion) return false;
    paipuLibEntries = Array.isArray(d.entries) ? d.entries : [];
    renderPaipuLibrary();
    return true;
  } catch (e) {
    if (version !== paipuRefreshVersion) return false;
    console.error("refreshPaipuLibrary failed:", e);
  }
}

function togglePaipuSelection(event, id) {
  if (event.target.closest("button")) return;
  paipuLibSelectedId = paipuLibSelectedId === id ? null : id;
  renderPaipuLibrary();
}

// Legacy source tabs only changed the list. Menu actions also scope bundle exports.
function setPaipuLibFilter(cat, scoped = false) {
  paipuLibTagEditId = null;
  plMenuScope = scoped;
  paipuLibFilter = cat;
  const sel = document.getElementById("plFilterSel");
  if (sel && sel.value !== cat) sel.value = cat;
  renderPaipuLibrary();
}

async function togglePaipuExpand(entryId) {
  paipuLibExpandedId = (paipuLibExpandedId === entryId) ? null : entryId;
  renderPaipuLibrary();
  // Pre-ledger sets stored the ordered questions only in their JSON file.
  const row = paipuLibEntries.find(e => e.id === paipuLibExpandedId);
  if (row?.category !== "mistake_set" || row.seats?.length) return;
  try {
    const res = await fetch("/api/paipu/file/" + encodeURIComponent(entryId));
    if (!res.ok) throw new Error(await res.text());
    const {payload} = await res.json();
    if (payload.kind !== "mistake_set" || !Array.isArray(payload.items)) return;
    row.pov_seat = payload.pov_seat;
    row.is_hanchan = payload.is_hanchan;
    row.seats = [{seat:payload.pov_seat,name:payload.player_name,bads:payload.items,bad_count:payload.items.length}];
    if (paipuLibExpandedId === entryId) renderPaipuLibrary();
  } catch (err) {
    if (paipuLibExpandedId === entryId) showToast("读取错题明细失败：" + err.message);
  }
}

function setPaipuSeat(entryId, seat) {
  paipuLibSeatByEntry[entryId] = seat;
  renderPaipuLibrary();
}

async function saveCurrentToLibrary(single = false) {
  const saveSet = !single && activeTab === "puzzle" && hasMistakeSet();
  let url = "/api/paipu/save";
  const request = {method:"POST"};
  if (saveSet) {
    url = "/api/paipu/save_mistake_set/" + encodeURIComponent(msJob.job_id);
  } else {
    const built = buildCurrentExportPayload();
    if (!built?.payload) return showToast("当前局面尚未就绪");
    request.headers = {"Content-Type":"application/json"};
    request.body = JSON.stringify({category:activeTab === "puzzle" ? "puzzle" : "play", payload:built.payload});
  }
  try {
    const res = await fetch(url, request);
    const d = await res.json();
    if (!res.ok) throw new Error(d.detail || "无法写入牌谱库");
    if (saveSet && d.deduplicated) showToast("该局已在牌谱库，已收藏并标记 #错题集");
    else showToast(saveSet ? `已保存错题集（${d.entry.mistake_count}题）` : `已保存牌谱：${d.entry.title}`);
    await refreshPaipuLibrary();
  } catch (e) {
    console.error(e);
    showToast((saveSet ? "保存错题集失败：" : "保存牌谱失败：") + (e.message || e));
  }
}

async function exportPaipuLibrary(id = paipuLibSelectedId) {
  const filtered = paipuFiltered();
  const rows = id ? paipuLibEntries.filter(e => e.id === id) : filtered ? paipuResults() : paipuLibEntries;
  if (!rows.length) return;
  try {
    const entries = [];
    for (const row of rows) {
      const res = await fetch("/api/paipu/file/" + encodeURIComponent(row.id));
      if (!res.ok) throw new Error(await res.text());
      const { meta, payload } = await res.json();
      const starred = meta?.starred ?? row.starred, tags = meta?.tags ?? row.tags;
      if (id) {
        const name = meta?.filename || row.filename || id;
        const data = row.category === "mistake_set" ? {...payload, starred, tags} : payload;
        downloadJson(data, name.replace(/\.json$/i, "") + ".json");
        return;
      }
      entries.push({ category: row.category, source: row.source, pov_seat: row.pov_seat, starred, tags, payload });
    }
    const now = new Date();
    const date = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, "0")).join("");
    downloadJson({ format: "konten-dojo-paipu-bundle", version: 1, entries },
      "konten-dojo-paipu-" + (filtered ? "filtered-" : "all-") + date + ".json");
  } catch (e) {
    showToast("导出失败：" + e.message);
  }
}

async function deletePaipuLibrary(id = paipuLibSelectedId) {
  const rows = id ? paipuLibEntries.filter(e => e.id === id) : paipuResults();
  if (!rows.length) return;
  const scope = paipuFiltered() || paipuLibFilter !== "all" ? "筛选命中的" : "全部";
  if (!id && !window.confirm(`确认删除${scope} ${rows.length} 份牌谱吗？删除后无法恢复。`)) return;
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

async function openSavedMistakeSet(entryId, itemIndex = 0, mode = "puzzle") {
  try {
    const res = await fetch("/api/paipu/open_mistake_set/" + encodeURIComponent(entryId), {method:"POST"});
    const job = await res.json();
    if (!res.ok) throw new Error(job.detail || "无法还原错题集");
    if (!job.items?.[itemIndex]) throw new Error("未找到这道错题");
    if (mode === "play") return await loadMajsoulPlayTurn(job.job_id, itemIndex, job.wall_mode);
    await startMajsoulMistakeJob(job, itemIndex);
  } catch (e) {
    showToast("打开错题集失败：" + e.message);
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
    showToast(`${SATORI_DISPLAY_NAME} 重评完成 · 操作分 ${entry.overall_play} · 恶手 ${entry.bad_count}`);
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
      showToast(`正在还原局面（${wallLabel(job)}）`);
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

function replayActionLabel(move, side) {
  const label = move[side + "_label"] || move[side] || "";
  const a = move.actual_id ?? move.action_id, b = move.best_id;
  // Older 3.0 reports have native IDs but no origin suffix. Bit 1 is the draw flag.
  if (!Number.isInteger(a) || !Number.isInteger(b) || a < 0 || b < 0 || a >= 680 || b >= 680 ||
      a % 20 >= 8 || b % 20 >= 8 || (a ^ 2) !== b || /（[手摸]切）$/.test(label)) return label;
  return label + ((side === "actual" ? a : b) & 2 ? "（摸切）" : "（手切）");
}

function needsPaipuReview(entry) {
  return entry.model_tag !== SATORI_MODEL_TAG ||
    entry.seats?.some(seat => seat.bads?.some(move => !Number.isFinite(move.relative_pt)));
}

function paipuRate(s) {
  return s.decisions === 0 || !Number.isFinite(s.match_rate) ? null : s.match_rate;
}

function paipuPlayTone(score) {
  if (!Number.isFinite(score)) return "mid";
  return score >= 85 ? "top" : score >= 75 ? "good" : score >= 62 ? "mid" : "poor";
}

function paipuRateTone(rate) {
  if (!Number.isFinite(rate)) return "play-mid";
  return rate >= 85 ? "play-good" : rate >= 75 ? "play-mid" : "play-poor";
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
      ${metric("平均妙手", rate, paipuRateTone(rate), true)}
      ${metric("平均操作", play, "play-" + paipuPlayTone(play))}
      ${metric("平均运气", luck, paipuLuckTone("", luck))}
    </div>
  </div>`;
}

function paipuRank(s) {
  return Number.isInteger(s.rank) ? s.rank + "位" : "—";
}

function paipuScore(s) {
  return Number.isFinite(s.score) ? s.score.toLocaleString("en-US") : "—";
}

function paipuSeatPill(id, s, activeSeat) {
  const label = `${paipuRank(s)} ${s.name || "席" + s.seat}(${s.bad_count ?? "—"})`;
  const rate = paipuRate(s);
  return `<button class="pl-seat-pill ${s.seat === activeSeat ? "active" : ""}"
    title="${evidenceText(label)} · ${paipuScore(s)}" onclick="setPaipuSeat('${id}', ${s.seat})">${evidenceText(label)}
    <small class="${paipuRateTone(rate)}">${paipuScore(s)} · ${rate === null ? "—" : rate.toFixed(1) + "%"}</small></button>`;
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
  if (entry?.room) parts.push(evidenceText(entry.room));
  const recalc = entry?.category === "majsoul" && s.match_rate == null && s.decisions !== 0
    ? `<button class="pl-mini-btn" onclick="reviewSavedPaipu('${entry.id}')" ${pending ? "disabled" : ""}>${pending ? "补算中…" : "补算"}</button>` : "";
  return `<div class="pl-metrics ${entry ? "pl-row-sub" : ""}" title="${evidenceText(tip)}">
    ${parts.map(part => `<span>${part}</span>`).join("")}${recalc}${entry ? paipuChips(entry) : ""}
    ${!entry && summary ? `<div>${evidenceText(summary)}</div>` : ""}
  </div>`;
}

function renderPaipuLibrary() {
  const listEl = document.getElementById("paipuLibList");
  if (!listEl) return;

  const cntAll = paipuLibEntries.length;
  const totals = {all:cntAll, ...Object.fromEntries(plSources.map(key => [key,0]))};
  for (const entry of paipuLibEntries) totals[paipuSource(entry)]++;
  const cntPz = totals.puzzle;
  const sel = document.getElementById("plFilterSel");
  for (const option of sel?.options || []) {
    const key = option.value;
    const label = `${key === "all" ? "全部" : plViews[key]} (${totals[key]})`;
    if (option.text !== label) option.text = label;
  }

  const counts = paipuTagCounts();
  renderPaipuMenus(counts);
  const shown = paipuResults();
  if (!shown.some(e => e.id === paipuLibTagEditId)) paipuLibTagEditId = null;
  const filtered = paipuFiltered();

  if (!shown.some(e => e.id === paipuLibSelectedId)) paipuLibSelectedId = null;
  for (const [buttonId, action] of [["plDeleteBtn", "删除"], ["plExportBtn", "导出"]]) {
    const button = document.getElementById(buttonId);
    if (!button) continue;
    button.textContent = action + (paipuLibSelectedId ? "牌谱" : filtered ? `筛选${action === "导出" ? "结果" : ""}(${shown.length})` : "全部牌谱");
    button.disabled = !shown.length || plSaving.size > 0 || plTagBusy;
  }
  const summary = document.getElementById("plFabSummary");
  if (summary) {
    summary.hidden = !cntAll && !filtered;
    summary.textContent = paipuLibSelectedId ? "已选 1 份" : filtered ? `命中 ${shown.length} / ${cntAll} ${totals.mistake_set ? "份" : "场"}` : !cntAll ? "暂无牌谱"
      : totals.mistake_set ? `${cntAll} 份 · ${totals.mistake_set} 套错题`
      : cntPz && cntPz < cntAll ? `${cntAll - cntPz} 局 · ${cntPz} 题`
      : `共 ${cntAll} 份`;
  }

  if (!shown.length) {
    listEl.innerHTML = filtered ? `<div class="pl-empty">没有匹配的牌谱<br><button class="pl-mini-btn" onclick="clearPaipuFilters()">清除筛选</button></div>` : `<div class="pl-empty">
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
    const editor = paipuLibTagEditId === e.id ? paipuEditor(e, counts) : "";
    const star = `<button class="pl-star" aria-label="收藏" aria-pressed="${!!e.starred}" ${plSaving.has(e.id) || plTagBusy ? "disabled" : ""}
      onclick="togglePaipuStar(event,this.closest('[data-id]').dataset.id)">${e.starred ? "★" : "☆"}</button>`;
    const date = `<span class="pl-row-date">${evidenceText(_shortDate(e.time_str))}</span>`;
    const kind = hasPaipuLedger(e)
      ? `data-rank="${evidenceText(e.rank)}"`
      : `data-kind="${evidenceText(e.category)}"`;
    const card = `<div class="pl-row-card" ${kind} data-selected="${paipuLibSelectedId === e.id}"
      data-id="${evidenceText(e.id)}" onclick="togglePaipuSelection(event, this.dataset.id)">`;

    if (hasPaipuLedger(e)) {
      const isSet = e.category === "mistake_set";
      const source = paipuSource(e);
      const badgeCls = source === "play" ? "pl" : source === "tenhou" ? "th" : "ms";
      const badgeTxt = plViews[source];
      const rank = paipuRank(e);
      const score = paipuScore(e);
      const columns = `${date}
        <span class="pl-badge ${badgeCls}">${badgeTxt}</span>
        <b class="pl-rank">${rank}</b>
        <span class="pl-score">${score}</span>`;
      if (!isSet && needsPaipuReview(e)) {
        const pending = pendingReviews.has(e.id);
        return `<div class="pl-item pl-item-row">
          ${card}
            <div class="pl-row-main">
              ${columns}
              <span class="pl-item-btns">${star}
                <button class="pl-mini-btn main-action" title="用 ${SATORI_DISPLAY_NAME} 重新复盘" onclick="reviewSavedPaipu('${e.id}')" ${pending ? "disabled" : ""}>
                  ${pending ? "复盘中…" : "重评"}</button>
              </span>
            </div>
            <div class="pl-review-note">旧版模型记录 · 请点击「重评」使用 ${SATORI_DISPLAY_NAME} 更新</div>
            ${paipuChips(e)}
          </div>
          ${editor}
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
      const count = isSet ? e.mistake_count ?? e.bad_count ?? pov?.bads?.length : sObj.bad_count;
      const open = (mode, index) => isSet
        ? `openSavedMistakeSet('${e.id}',${index ?? 0},'${mode}')`
        : `openSavedMajsoulEntry('${e.id}','${mode}',${sObj.seat}${index == null ? "" : "," + index})`;
      let badsHtml = editor;
      if (isOpen) {
        const seatPills = seats.map(s => paipuSeatPill(e.id, s, sObj.seat)).join("");
        const rows = bads.length
          ? bads.map((b, bi) => `
              <div class="pl-bad-row">
                <b class="pl-bad-txt" title="${evidenceText(b.label)} ${evidenceText(b.turn ?? "—")}巡">${evidenceText(b.label)} ${evidenceText(b.turn ?? "—")}巡</b>
                <span class="pl-bad-txt" title="实打 ${evidenceText(replayActionLabel(b,"actual"))} → ${SATORI_DISPLAY_NAME} ${evidenceText(replayActionLabel(b,"best"))}">${evidenceText(replayActionLabel(b,"actual"))}→${evidenceText(replayActionLabel(b,"best"))}</span>
                <span class="pl-loss" title="相对首选的顺位分差">${Number.isFinite(b.relative_pt) ? b.relative_pt.toFixed(3) + " pt" : "—"}</span>
                <button class="pl-mini-btn main-action" onclick="${open("puzzle",bi)}">何切</button>
                <button class="pl-mini-btn" onclick="${open("play",bi)}">转全局</button>
              </div>`).join("")
          : `<div class="pl-no-moves">${!isSet ? "该视角本场无恶手" : seats.length ? "错题集仅收录原视角的错题" : "正在读取错题明细…"}</div>`;
        badsHtml = `<div class="pl-bads-box">${editor}<div class="pl-seat-pills">${seatPills}</div>${paipuMetrics(sObj)}${rows}
          <div class="pl-item-btns"><button class="pl-mini-btn" onclick="exportPaipuLibrary('${e.id}')">导出</button>
          <button class="pl-mini-btn" onclick="if(confirm('确认删除该条牌谱？')) deletePaipuLibrary('${e.id}')">删除</button></div></div>`;
      }
      const fullTip = `${e.room || badgeTxt} · ${rank} ${score} · ${SATORI_DISPLAY_NAME} 操作分 ${e.overall_play ?? "—"} · 恶手 ${e.bad_count ?? count ?? "—"} · ${e.time_str || ""}`;
      return `<div class="pl-item pl-item-row" ${isOpen ? "data-expanded" : ""}>
        ${card}
          <div class="pl-row-main" title="${evidenceText(fullTip)}">
            ${columns}
            <span class="pl-item-btns">${star}
              ${isSet || count > 0
                ? `<button class="pl-mini-btn main-action" onclick="${open(isSet ? "puzzle" : "mistakes")}">错题(${count ?? "—"})</button>`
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
    const fullTip = `${e.read_only ? "旧存档 · 有回放时重新评分 · " : ""}${e.title || e.filename}${subTxt ? " · " + subTxt : ""} · ${e.time_str || ""}`;
    return `<div class="pl-item pl-item-row">
      ${card}
        <div class="pl-row-main">
          ${date}
          <span class="pl-badge ${isPz ? "pz" : "pl"}">${plViews[e.category]}</span>
          <b class="pl-row-info" title="${evidenceText(fullTip)}">${evidenceText(shortT)}</b>
          <span class="pl-item-btns">${star}
            ${isPz
              ? `<button class="pl-mini-btn main-action" onclick="openSavedDojoEntry('${e.id}','puzzle')">${e.read_only ? "查看" : "重做"}</button>
                 <button class="pl-mini-btn" onclick="openSavedDojoEntry('${e.id}','play')">转全局</button>`
              : `<button class="pl-mini-btn" onclick="openSavedDojoEntry('${e.id}','play')">续局</button>
                 <button class="pl-mini-btn main-action" onclick="openSavedDojoEntry('${e.id}','puzzle')">何切</button>`}
          </span>
        </div>
        <div class="pl-metrics pl-row-sub">
          <span class="pl-snapshot-subtitle">${evidenceText(subTxt)}</span>
          <div class="pl-snapshot-tags">${paipuChips(e)}</div>
        </div>
      </div>
      ${editor}
    </div>`;
  }).join("");
}
