// ==UserScript==
// @name         魂天道场 · 雀魂复盘
// @namespace    https://github.com/iqichen/konten-dojo
// @version      3.3
// @icon         data:image/svg+xml;utf8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2026%2030%22%20fill%3D%22none%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22b%22%20x1%3D%2213%22%20y1%3D%221%22%20x2%3D%2213%22%20y2%3D%2227%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%231c5240%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%230b241c%22%2F%3E%3C%2FlinearGradient%3E%3ClinearGradient%20id%3D%22g%22%20x1%3D%2213%22%20y1%3D%223%22%20x2%3D%2213%22%20y2%3D%2225%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%23fff3be%22%2F%3E%3Cstop%20offset%3D%2255%25%22%20stop-color%3D%22%23f5c542%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%23c98b18%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Crect%20x%3D%221.5%22%20y%3D%223.5%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22%239e6d12%22%2F%3E%3Crect%20x%3D%221.5%22%20y%3D%221%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22url(%23b)%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%221.3%22%2F%3E%3Crect%20x%3D%224%22%20y%3D%223.5%22%20width%3D%2218%22%20height%3D%2220.5%22%20rx%3D%223%22%20stroke%3D%22%23f5c542%22%20stroke-opacity%3D%220.28%22%20stroke-width%3D%220.8%22%2F%3E%3Cpath%20d%3D%22M7.5%208.2H18.5M8.7%2013.8H17.3M6.8%2019.6H19.2M13%208.2V19.6%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%222.1%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E
// @description  雀魂历史牌谱复盘。连接本地魂天道场 4.1，使用 Satori 2.0 评估四家操作，查看逐局失误与运气分，支持导出牌谱 JSON。仅限赛后使用。
// @author       iqichen / konten-dojo
// @match        https://game.maj-soul.com/*
// @match        https://game.maj-soul.net/*
// @match        https://game.mahjongsoul.com/*
// @match        https://mahjongsoul.game.yo-star.com/*
// @require      https://cdn.jsdelivr.net/npm/protobufjs@7.4.0/dist/protobuf.min.js
// @grant        unsafeWindow
// @grant        GM_xmlhttpRequest
// @grant        GM_registerMenuCommand
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @run-at       document-start
// ==/UserScript==

(function () {
  'use strict';

  const PAGE_WIN = typeof unsafeWindow !== 'undefined' ? unsafeWindow : window;
  const VERSION = '3.3';
  const SATORI_MODEL_TAG = 'Satori 2.0';
  const DOJO_URL = 'http://127.0.0.1:8765';
  const MAX_RAW_QUEUE = 120;

  const STORAGE_ACC_KEY = 'kd_self_account_id';
  const STORAGE_NICK_KEY = 'kd_self_nickname';
  const STORAGE_OPACITY_KEY = 'kd_panel_opacity';
  const STORAGE_POS_KEY = 'kd_panel_pos';

  function loadPanelOpacity() {
    try {
      const raw = localStorage.getItem(STORAGE_OPACITY_KEY);
      if (raw === null) return 90;
      const v = parseInt(raw, 10);
      return Number.isFinite(v) ? Math.max(25, Math.min(100, v)) : 90;
    } catch { return 90; }
  }
  function savePanelOpacity(pct) {
    try { localStorage.setItem(STORAGE_OPACITY_KEY, String(pct)); } catch {}
  }
  function loadPanelPos() {
    try {
      const raw = localStorage.getItem(STORAGE_POS_KEY);
      if (!raw) return null;
      const obj = JSON.parse(raw);
      if (obj && Number.isFinite(obj.right) && Number.isFinite(obj.top)) return obj;
    } catch {}
    return null;
  }
  function savePanelPos(right, top) {
    try { localStorage.setItem(STORAGE_POS_KEY, JSON.stringify({ right: Math.round(right), top: Math.round(top) })); } catch {}
  }
  function clearPanelPos() {
    try { localStorage.removeItem(STORAGE_POS_KEY); } catch {}
  }

  function loadStoredSelf() {
    try {
      const id = Number(localStorage.getItem(STORAGE_ACC_KEY) || 0);
      const nick = String(localStorage.getItem(STORAGE_NICK_KEY) || '');
      return { accountId: id > 0 ? id : null, nickname: nick };
    } catch {
      return { accountId: null, nickname: '' };
    }
  }

  function saveSelfIdentity(accountId, nickname = '') {
    const id = Number(accountId || 0);
    if (id > 0) {
      state.myAccountId = id;
      try { localStorage.setItem(STORAGE_ACC_KEY, String(id)); } catch {}
    }
    if (nickname) {
      state.myNickname = String(nickname);
      try { localStorage.setItem(STORAGE_NICK_KEY, state.myNickname); } catch {}
    }
    scheduleUiUpdate();
  }

  const _storedSelf = loadStoredSelf();

  // =========================================================================
  // Global State
  // =========================================================================
  const state = {
    pbRoot: null,
    protoSource: '',
    protoLoading: false,
    versionHint: '',
    liqiUrlHint: '',
    pendingReqs: new Map(),   // reqId -> { methodName, ts }
    rawQueue: [],             // frames buffered before pbRoot is ready
    replays: new Map(),       // uuid -> decoded full paipu object
    aiScores: new Map(),      // uuid -> { loading, error, data }
    myAccountId: _storedSelf.accountId,
    myNickname: _storedSelf.nickname,
    activeReplayUuid: null,   // uuid currently selected in main panel
    activeReviewUuid: null,   // uuid currently open in left detail review drawer
    activeReviewSeat: null,   // null = auto-detect self; 0-3 = manually selected player seat
    expandedDetailRounds: new Set(), // expanded round indices in left detail review drawer
    dojoOffline: false,       // stop auto-retrying when local server is offline
    uiMounted: false,
    uiExpanded: false,
    uiHidden: false,
  };

  function diag(level, msg, extra) {
    const prefix = '[魂天道场]';
    if (level === 'error') console.error(prefix, msg, extra || '');
    else if (level === 'warn') console.warn(prefix, msg, extra || '');
    else console.log(prefix, msg, extra || '');
    scheduleUiUpdate();
  }

  // =========================================================================
  // Helpers (camelCase / snake_case safe access)
  // =========================================================================
  function pick(obj, ...keys) {
    if (!obj || typeof obj !== 'object') return undefined;
    for (const k of keys) {
      if (obj[k] !== undefined && obj[k] !== null) return obj[k];
    }
    return undefined;
  }

  function isBlobLike(data) {
    if (!data || typeof data !== 'object') return false;
    if (data instanceof Blob) return true;
    if (PAGE_WIN.Blob && data instanceof PAGE_WIN.Blob) return true;
    return Object.prototype.toString.call(data) === '[object Blob]' && typeof data.arrayBuffer === 'function';
  }

  function toUint8Array(data) {
    if (!data) return null;
    if (data instanceof Uint8Array) return data;
    if (ArrayBuffer.isView(data)) {
      return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
    }
    if (
      data instanceof ArrayBuffer ||
      (PAGE_WIN.ArrayBuffer && data instanceof PAGE_WIN.ArrayBuffer) ||
      Object.prototype.toString.call(data) === '[object ArrayBuffer]'
    ) {
      return new Uint8Array(data);
    }
    return null;
  }

  function formatTimestamp(sec) {
    if (!sec) return '';
    const d = new Date(sec * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function formatFileDate(sec) {
    const d = sec ? new Date(sec * 1000) : new Date();
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}`;
  }

  function getRoomName(config) {
    if (!config) return '未知场次';
    const meta = config.meta || {};
    const modeId = pick(meta, 'modeId', 'mode_id');
    const modeMap = {
      2: '铜之间·东风', 3: '铜之间·半庄',
      5: '银之间·东风', 6: '银之间·半庄',
      8: '金之间·东风', 9: '金之间·半庄',
      11: '玉之间·东风', 12: '玉之间·半庄',
      15: '王座之间·东风', 16: '王座之间·半庄',
      17: '铜之间·三麻东', 18: '铜之间·三麻南',
      19: '银之间·三麻东', 20: '银之间·三麻南',
      21: '金之间·三麻东', 22: '金之间·三麻南',
      23: '玉之间·三麻东', 24: '玉之间·三麻南',
      25: '王座之间·三麻东', 26: '王座之间·三麻南',
    };
    if (modeId && modeMap[modeId]) return modeMap[modeId];
    const cat = config.category;
    const mode = config.mode || {};
    const m = mode.mode;
    const mStr = m === 1 ? '四麻东风' : m === 2 ? '四麻半庄' : m === 11 ? '三麻东风' : m === 12 ? '三麻半庄' : `模式${m || '?'}`;
    if (cat === 1) return `友人场·${mStr}`;
    if (cat === 2) return `段位场(id:${modeId || '?'})·${mStr}`;
    if (cat === 4) return `比赛场·${mStr}`;
    return `场次(${cat || '?'})·${mStr}`;
  }

  function windRoundLabel(chang, ju, ben) {
    const winds = ['东', '南', '西', '北'];
    const w = winds[chang] || `风${chang}`;
    return `${w}${ju + 1}局${ben ? ` ${ben}本场` : ''}`;
  }

  function downloadBlob(filename, content, mime = 'application/json;charset=utf-8') {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    }, 1000);
  }

  function gmFetchArrayBuffer(url) {
    return new Promise((resolve, reject) => {
      if (typeof GM_xmlhttpRequest === 'function') {
        GM_xmlhttpRequest({
          method: 'GET',
          url,
          responseType: 'arraybuffer',
          onload: (res) => {
            if (res.status >= 200 && res.status < 300 && res.response) {
              resolve(res.response);
            } else {
              reject(new Error(`GM_xmlhttpRequest HTTP ${res.status}`));
            }
          },
          onerror: (err) => reject(err),
        });
      } else {
        origFetch(url)
          .then((r) => {
            if (!r.ok) throw new Error(`fetch HTTP ${r.status}`);
            return r.arrayBuffer();
          })
          .then(resolve)
          .catch(reject);
      }
    });
  }

  // =========================================================================
  // 1. Dynamic liqi.json Loader (Passive Intercept + Active Discovery)
  // =========================================================================
  let cachedWrapperType = null;
  const rpcResTypeCache = new Map();

  function loadLiqiJson(jsonObj, sourceLabel) {
    if (!jsonObj || typeof jsonObj !== 'object' || !jsonObj.nested) return false;
    try {
      const root = protobuf.Root.fromJSON(jsonObj);
      // Sanity check that core wrapper exists
      cachedWrapperType = root.lookupType('lq.Wrapper');
      rpcResTypeCache.clear();
      state.pbRoot = root;
      state.protoSource = sourceLabel;
      diag('info', `Protobuf 协议加载成功 (${sourceLabel})`);
      drainRawQueue();
      return true;
    } catch (e) {
      diag('error', `解析 liqi.json 失败 (${sourceLabel})`, String(e));
      return false;
    }
  }

  function tryInspectHttpPayload(url, raw) {
    if (!url || typeof url !== 'string') return;
    try {
      const lower = url.toLowerCase();
      if (lower.includes('liqi.json')) {
        state.liqiUrlHint = url;
        let obj = null;
        if (typeof raw === 'string') obj = JSON.parse(raw);
        else if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
          const text = new TextDecoder('utf-8').decode(toUint8Array(raw));
          obj = JSON.parse(text);
        } else if (raw && typeof raw === 'object') {
          obj = raw;
        }
        if (obj) loadLiqiJson(obj, '被动拦截 liqi.json');
      } else if (lower.includes('version.json') && !lower.includes('resversion')) {
        let obj = typeof raw === 'string' ? JSON.parse(raw) : raw;
        if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
          obj = JSON.parse(new TextDecoder('utf-8').decode(toUint8Array(raw)));
        }
        if (obj && obj.version) {
          state.versionHint = obj.version;
        }
      } else if (lower.includes('resversion') && lower.includes('.json')) {
        let obj = typeof raw === 'string' ? JSON.parse(raw) : raw;
        if (raw instanceof ArrayBuffer || ArrayBuffer.isView(raw)) {
          obj = JSON.parse(new TextDecoder('utf-8').decode(toUint8Array(raw)));
        }
        const entry = obj && obj.res && obj.res['res/proto/liqi.json'];
        if (entry && entry.prefix) {
          const base = url.replace(/\/[^/]*$/, '');
          state.liqiUrlHint = `${base}/${entry.prefix}/res/proto/liqi.json`;
        }
      }
    } catch {
      // Passive inspection must never throw into page
    }
  }

  async function discoverAndLoadProto(manual = false) {
    if (state.pbRoot && !manual) return true;
    if (state.protoLoading) return false;
    state.protoLoading = true;
    scheduleUiUpdate();
    try {
      // 1) If we already saw a liqi.json URL hint, try it directly
      if (state.liqiUrlHint) {
        const res = await origFetch(state.liqiUrlHint);
        if (res.ok) {
          const json = await res.json();
          if (loadLiqiJson(json, '主动拉取 liqi.json')) return true;
        }
      }

      // 2) Derive base path (e.g. https://game.maj-soul.com/1 or https://game.mahjongsoul.com)
      const loc = PAGE_WIN.location;
      const pathDir = loc.pathname.endsWith('/')
        ? loc.pathname.slice(0, -1)
        : loc.pathname.replace(/\/[^/]*$/, '');
      const base = `${loc.origin}${pathDir}`;
      const rand = Math.floor(Math.random() * 1e9);

      const verRes = await origFetch(`${base}/version.json?randv=${rand}`);
      if (!verRes.ok) throw new Error(`version.json HTTP ${verRes.status}`);
      const verJson = await verRes.json();
      const ver = verJson.version;
      if (!ver) throw new Error('version.json 缺少 version 字段');
      state.versionHint = ver;

      const resVerRes = await origFetch(`${base}/resversion${ver}.json`);
      if (!resVerRes.ok) throw new Error(`resversion${ver}.json HTTP ${resVerRes.status}`);
      const resVerJson = await resVerRes.json();
      const liqiMeta = resVerJson && resVerJson.res && resVerJson.res['res/proto/liqi.json'];
      if (!liqiMeta || !liqiMeta.prefix) throw new Error('resversion 未找到 res/proto/liqi.json');

      const liqiUrl = `${base}/${liqiMeta.prefix}/res/proto/liqi.json`;
      state.liqiUrlHint = liqiUrl;
      const liqiRes = await origFetch(liqiUrl);
      if (!liqiRes.ok) throw new Error(`liqi.json HTTP ${liqiRes.status}`);
      const liqiJson = await liqiRes.json();
      return loadLiqiJson(liqiJson, `主动发现 (${ver})`);
    } catch (e) {
      diag('warn', '主动加载协议失败（若页面仍在加载属正常）', String(e));
      return false;
    } finally {
      state.protoLoading = false;
      scheduleUiUpdate();
    }
  }

  // Hook fetch (read-only)
  const origFetch = PAGE_WIN.fetch.bind(PAGE_WIN);
  PAGE_WIN.fetch = function (input, init) {
    const url = typeof input === 'string' ? input : (input && input.url) || '';
    const promise = origFetch(input, init);
    if (url && /liqi\.json|version\.json|resversion/i.test(url)) {
      promise
        .then((res) => {
          if (res && res.ok) {
            res.clone().text().then((t) => tryInspectHttpPayload(url, t)).catch(() => {});
          }
        })
        .catch(() => {});
    }
    return promise;
  };

  // Hook XMLHttpRequest (read-only)
  const OrigXHR = PAGE_WIN.XMLHttpRequest;
  const origXhrOpen = OrigXHR.prototype.open;
  const origXhrSend = OrigXHR.prototype.send;
  OrigXHR.prototype.open = function (method, url) {
    this.__qhUrl = typeof url === 'string' ? url : String(url || '');
    return origXhrOpen.apply(this, arguments);
  };
  OrigXHR.prototype.send = function () {
    const url = this.__qhUrl || '';
    if (url && /liqi\.json|version\.json|resversion/i.test(url)) {
      this.addEventListener('load', function () {
        try {
          if (this.status >= 200 && this.status < 300) {
            const payload =
              this.responseType === '' || this.responseType === 'text'
                ? this.responseText
                : this.response;
            tryInspectHttpPayload(url, payload);
          }
        } catch {
          // ignore
        }
      });
    }
    return origXhrSend.apply(this, arguments);
  };

  // =========================================================================
  // 2. Passive WebSocket Tap (Read-only, zero interference)
  // =========================================================================
  const OrigWebSocket = PAGE_WIN.WebSocket;
  const origWsSend = OrigWebSocket.prototype.send;

  function onWsFrame(direction, rawData) {
    if (isBlobLike(rawData)) {
      rawData.arrayBuffer().then((buf) => handleBinaryFrame(direction, new Uint8Array(buf), true)).catch(() => {});
      return;
    }
    const bytes = toUint8Array(rawData);
    if (bytes && bytes.length >= 3) {
      handleBinaryFrame(direction, bytes, false);
    }
  }

  function handleBinaryFrame(direction, bytes, alreadyOwned = false) {
    if (!state.pbRoot) {
      // Only copy when buffering frames until liqi.json arrives
      if (state.rawQueue.length < MAX_RAW_QUEUE) {
        state.rawQueue.push({ direction, bytes: alreadyOwned ? bytes : bytes.slice() });
      }
      return;
    }
    processBinaryFrame(direction, bytes);
  }

  function drainRawQueue() {
    if (!state.pbRoot || state.rawQueue.length === 0) return;
    const queued = state.rawQueue.splice(0, state.rawQueue.length);
    for (const item of queued) {
      processBinaryFrame(item.direction, item.bytes);
    }
  }

  function resolveRpcResponseType(methodPath) {
    if (!state.pbRoot || !methodPath) return null;
    if (rpcResTypeCache.has(methodPath)) return rpcResTypeCache.get(methodPath);
    const clean = methodPath.replace(/^\./, '');
    const parts = clean.split('.');
    if (parts.length < 2) return null;
    const methodName = parts.pop();
    const servicePath = parts.join('.');
    try {
      const svc = state.pbRoot.lookupService(servicePath);
      const method = svc.methods[methodName];
      if (!method) {
        rpcResTypeCache.set(methodPath, null);
        return null;
      }
      method.resolve();
      const resType = method.resolvedResponseType || null;
      rpcResTypeCache.set(methodPath, resType);
      return resType;
    } catch {
      rpcResTypeCache.set(methodPath, null);
      return null;
    }
  }

  function decodeWrapper(bytes) {
    if (!cachedWrapperType) cachedWrapperType = state.pbRoot.lookupType('lq.Wrapper');
    return cachedWrapperType.decode(bytes);
  }

  function processBinaryFrame(direction, bytes) {
    try {
      const msgType = bytes[0]; // 1=NOTIFY, 2=REQ, 3=RES
      if (msgType === 2 && direction === 'out') {
        const reqId = bytes[1] | (bytes[2] << 8);
        const wrapper = decodeWrapper(bytes.subarray(3));
        if (wrapper && wrapper.name) {
          state.pendingReqs.set(reqId, { methodName: wrapper.name, ts: Date.now() });
          // Cleanup stale pending reqs (> 60s)
          if (state.pendingReqs.size > 100) {
            const now = Date.now();
            for (const [k, v] of state.pendingReqs) {
              if (now - v.ts > 60000) state.pendingReqs.delete(k);
            }
          }
        }
      } else if (msgType === 3 && direction === 'in') {
        const reqId = bytes[1] | (bytes[2] << 8);
        const pending = state.pendingReqs.get(reqId);
        if (!pending) return;
        state.pendingReqs.delete(reqId);

        const methodName = pending.methodName;
        const shortName = methodName.split('.').pop() || '';
        const isRecord = /^fetchGameRecord$/i.test(shortName);
        const isRecordList = /^fetchGameRecordList$/i.test(shortName);
        const isLoginLike = /^(oauth2Login|login|emailLogin|fetchAccountInfo|fetchSelfInfo)$/i.test(shortName);
        if (!isRecord && !isRecordList && !isLoginLike) return;

        const wrapper = decodeWrapper(bytes.subarray(3));
        const resType = resolveRpcResponseType(methodName);
        if (!resType) {
          if (isRecord) diag('warn', `未找到响应类型: ${methodName}`);
          return;
        }
        const decodedMsg = resType.decode(wrapper.data);
        if (isRecord) {
          handleSingleRecordResponse(resType, decodedMsg);
        } else if (isLoginLike) {
          handleLoginIdentityResponse(resType, decodedMsg);
        } else if (isRecordList) {
          handleRecordListIdentityResponse(resType, decodedMsg);
        }
      }
    } catch (e) {
      diag('warn', '解码 WebSocket 帧时出错', String(e));
    }
  }

  OrigWebSocket.prototype.send = function (data) {
    try {
      onWsFrame('out', data);
    } catch {
      // never disrupt send
    }
    return origWsSend.apply(this, arguments);
  };

  function HookedWebSocket(url, protocols) {
    const ws =
      protocols !== undefined
        ? new OrigWebSocket(url, protocols)
        : new OrigWebSocket(url);
    ws.addEventListener('message', (ev) => {
      try {
        onWsFrame('in', ev.data);
      } catch {
        // never disrupt message
      }
    });
    return ws;
  }
  HookedWebSocket.prototype = OrigWebSocket.prototype;
  HookedWebSocket.CONNECTING = OrigWebSocket.CONNECTING;
  HookedWebSocket.OPEN = OrigWebSocket.OPEN;
  HookedWebSocket.CLOSING = OrigWebSocket.CLOSING;
  HookedWebSocket.CLOSED = OrigWebSocket.CLOSED;
  PAGE_WIN.WebSocket = HookedWebSocket;

  // =========================================================================
  // 3. Record List & Full Replay Decoding
  // =========================================================================
  function handleLoginIdentityResponse(resType, decodedMsg) {
    try {
      const obj = resType.toObject(decodedMsg, { longs: Number, enums: Number, bytes: String, defaults: false });
      const acc = obj.account || {};
      const id = pick(obj, 'accountId', 'account_id') || pick(acc, 'accountId', 'account_id');
      const nick = acc.nickname || obj.nickname || '';
      if (id) {
        saveSelfIdentity(id, nick);
        diag('info', `已识别当前账号: ${nick || id} (${id})`);
      }
    } catch {
      // ignore
    }
  }

  function handleRecordListIdentityResponse(resType, decodedMsg) {
    try {
      const obj = resType.toObject(decodedMsg, { longs: Number, enums: Number, bytes: String, defaults: false });
      const list = pick(obj, 'recordList', 'record_list') || [];
      if (!Array.isArray(list) || list.length < 2) return;
      const freq = new Map();
      const nicks = new Map();
      for (const rec of list) {
        const seenInGame = new Set();
        for (const acc of (rec && rec.accounts) || []) {
          const id = Number(pick(acc, 'accountId', 'account_id') || 0);
          if (!id || seenInGame.has(id)) continue;
          seenInGame.add(id);
          freq.set(id, (freq.get(id) || 0) + 1);
          if (acc.nickname) nicks.set(id, String(acc.nickname));
        }
      }
      let bestId = 0, bestCnt = 0;
      for (const [id, cnt] of freq.entries()) {
        if (cnt > bestCnt) { bestId = id; bestCnt = cnt; }
      }
      if (bestId && bestCnt >= Math.max(2, Math.ceil(list.length * 0.6))) {
        saveSelfIdentity(bestId, nicks.get(bestId) || '');
        diag('info', `已从牌谱列表识别当前账号: ${nicks.get(bestId) || bestId} (${bestId})`);
      }
    } catch {
      // ignore
    }
  }

  function normalizeHead(head) {
    if (!head) return null;
    const uuid = head.uuid || '';
    const startTime = pick(head, 'startTime', 'start_time') || 0;
    const endTime = pick(head, 'endTime', 'end_time') || 0;
    const accounts = head.accounts || [];
    const resultPlayers = (head.result && head.result.players) || [];

    const seatMap = new Map();
    for (const acc of accounts) {
      const seat = acc.seat || 0;
      seatMap.set(seat, {
        seat,
        accountId: pick(acc, 'accountId', 'account_id'),
        nickname: acc.nickname || `玩家${seat}`,
        level: acc.level || null,
        character: acc.character ? acc.character.charid : null,
      });
    }

    const finalResults = resultPlayers.map((p, idx) => {
      const seat = p.seat || 0;
      const info = seatMap.get(seat) || { seat, nickname: `玩家${seat}` };
      return {
        rank: idx + 1,
        seat,
        nickname: info.nickname,
        accountId: info.accountId,
        partPoint1: pick(p, 'partPoint1', 'part_point_1') ?? 0,
        partPoint2: pick(p, 'partPoint2', 'part_point_2') ?? 0,
        totalPoint: pick(p, 'totalPoint', 'total_point') ?? 0,
        gradingScore: pick(p, 'gradingScore', 'grading_score') ?? 0,
      };
    });

    const seatsSorted = Array.from(seatMap.values()).sort((a, b) => a.seat - b.seat);

    return {
      uuid,
      startTime,
      endTime,
      startTimeText: formatTimestamp(startTime),
      endTimeText: formatTimestamp(endTime),
      roomName: getRoomName(head.config),
      playerCount: seatsSorted.length || finalResults.length || 4,
      config: head.config || {},
      players: seatsSorted,
      finalResults,
      rawHead: head,
    };
  }

  async function handleSingleRecordResponse(resType, decodedMsg) {
    // Auto-expand panel as soon as a replay fetch starts (unless explicitly hidden via GM menu)
    if (!state.uiHidden) {
      state.uiExpanded = true;
      state.activeReviewUuid = null;
      state.activeReviewSeat = null;
      state.expandedDetailRounds.clear();
      scheduleUiUpdate();
    }
    try {
      // Keep bytes intact for `data`
      const rawObj = resType.toObject(decodedMsg, {
        longs: Number,
        enums: Number,
        bytes: Uint8Array,
        defaults: false,
      });
      const headClean = resType.toObject(decodedMsg, {
        longs: Number,
        enums: Number,
        bytes: String,
        defaults: false,
      }).head;

      const head = normalizeHead(headClean);
      const selfInfo = detectSelfIdentity();
      if (head && selfInfo.accountId && !head.accountId) {
        head.accountId = selfInfo.accountId;
      }
      const uuid = (head && head.uuid) || `unknown_${Date.now()}`;

      let detailBytes = toUint8Array(rawObj.data);
      const dataUrl = pick(rawObj, 'dataUrl', 'data_url');

      if ((!detailBytes || detailBytes.length === 0) && dataUrl) {
        diag('info', `牌谱 ${uuid} 通过 data_url 下载中...`);
        if (uiRefs) uiRefs.showToast('正在下载并解析牌谱...');
        const buf = await gmFetchArrayBuffer(dataUrl);
        detailBytes = new Uint8Array(buf);
      }

      if (!detailBytes || detailBytes.length === 0) {
        diag('warn', `牌谱 ${uuid} 未包含有效 data 或 data_url`);
        if (uiRefs) uiRefs.showToast('获取牌谱失败：未包含有效牌谱数据', true);
        return;
      }

      const actions = decodeGameDetailRecords(detailBytes);
      const rounds = groupIntoRounds(actions, head);

      const replay = {
        exporterVersion: VERSION,
        exportedAt: new Date().toISOString(),
        uuid,
        head,
        roundCount: rounds.length,
        actionCount: actions.length,
        rounds,
        actions,
      };

      state.replays.set(uuid, replay);
      // Auto-expand latest 1 replay by default
      state.activeReplayUuid = uuid;
      diag('info', `成功解码牌谱 ${uuid}：共 ${rounds.length} 局 / ${actions.length} 条事件`);
      if (!state.dojoOffline) {
        requestDojoAllSeats(replay, true);
      }
    } catch (e) {
      diag('error', '解码完整牌谱失败', String(e));
      if (uiRefs) uiRefs.showToast(`获取牌谱失败：${e.message || e}`, true);
    }
  }

  function decodeGameDetailRecords(rawBytes) {
    const GDR = state.pbRoot.lookupType('lq.GameDetailRecords');
    let gdrBytes = rawBytes;

    // Usually wrapped in .lq.Wrapper { name: ".lq.GameDetailRecords", data: ... }
    try {
      const outer = decodeWrapper(rawBytes);
      if (outer && outer.name && outer.name.includes('GameDetailRecords') && outer.data && outer.data.length > 0) {
        gdrBytes = outer.data;
      }
    } catch {
      // Fallback: treat rawBytes directly as GameDetailRecords
    }

    const gdr = GDR.decode(gdrBytes);
    const decodedEvents = [];

    const unwrapAndPush = (buf, stepIdx) => {
      if (!buf || buf.length === 0) return;
      const w = decodeWrapper(buf);
      if (!w || !w.name) return;
      const typeName = w.name.replace(/^\./, '');
      const shortType = typeName.split('.').pop();
      try {
        const T = state.pbRoot.lookupType(typeName);
        const msg = T.decode(w.data);
        const obj = T.toObject(msg, {
          longs: Number,
          enums: Number,
          bytes: String,
          defaults: false,
        });
        decodedEvents.push({ step: stepIdx, type: shortType, fullType: typeName, data: obj });
      } catch (e) {
        decodedEvents.push({ step: stepIdx, type: shortType, fullType: typeName, decodeError: String(e) });
      }
    };

    if (gdr.actions && gdr.actions.length > 0) {
      gdr.actions.forEach((act, idx) => {
        if (act && act.type === 1 && act.result && act.result.length > 0) {
          unwrapAndPush(act.result, idx);
        }
      });
    } else if (gdr.records && gdr.records.length > 0) {
      gdr.records.forEach((rec, idx) => {
        unwrapAndPush(rec, idx);
      });
    }

    return decodedEvents;
  }

  function groupIntoRounds(actions, head) {
    const rounds = [];
    let current = null;

    for (const ev of actions) {
      if (ev.type === 'RecordNewRound') {
        const d = ev.data || {};
        current = {
          index: rounds.length + 1,
          chang: d.chang || 0,
          ju: d.ju || 0,
          ben: d.ben || 0,
          label: windRoundLabel(d.chang || 0, d.ju || 0, d.ben || 0),
          liqibang: d.liqibang || 0,
          scoresStart: d.scores || [],
          dorasStart: d.doras && d.doras.length ? d.doras : d.dora ? [d.dora] : [],
          initialHands: [d.tiles0, d.tiles1, d.tiles2, d.tiles3].filter((t) => Array.isArray(t) && t.length > 0),
          leftTileCountStart: pick(d, 'leftTileCount', 'left_tile_count'),
          events: [ev],
          result: null,
        };
        rounds.push(current);
      } else {
        if (!current) {
          current = { index: 0, label: '开局前', events: [], result: null };
          rounds.push(current);
        }
        current.events.push(ev);
        if (ev.type === 'RecordHule' || ev.type === 'RecordNoTile' || ev.type === 'RecordLiuJu') {
          current.result = { type: ev.type, data: ev.data };
        }
      }
    }

    return rounds;
  }

  // =========================================================================
  // 4. Local Konten-Dojo AI Connector (http://127.0.0.1:8765)
  // =========================================================================
  function utf8ToBase64(str) {
    const bytes = new TextEncoder().encode(str);
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    }
    return btoa(bin);
  }

  async function fetchPostJson(url, payload, timeoutMs = 60000) {
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const res = await origFetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
        signal: ctrl ? ctrl.signal : undefined,
      });
      const text = await res.text();
      if (res.ok) {
        try {
          return JSON.parse(text);
        } catch {
          throw new Error('解析本地服务响应失败');
        }
      }
      let detail = `HTTP ${res.status}`;
      try { detail = JSON.parse(text).detail || detail; } catch {}
      throw new Error(detail);
    } catch (e) {
      if (e && e.name === 'AbortError') {
        throw new Error('本地算分超时，请稍后重试');
      }
      if (e instanceof TypeError) {
        const err = new Error('未检测到本地魂天道场，请先双击「启动魂天道场.bat」');
        err.isOffline = true;
        throw err;
      }
      throw e;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function gmPostJson(url, payload, timeoutMs = 60000) {
    if (typeof GM_xmlhttpRequest !== 'function') {
      return fetchPostJson(url, payload, timeoutMs);
    }
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method: 'POST',
        url,
        headers: { 'Content-Type': 'application/json' },
        data: JSON.stringify(payload),
        timeout: timeoutMs,
        onload: (res) => {
          if (res.status >= 200 && res.status < 300) {
            try {
              resolve(JSON.parse(res.responseText));
            } catch {
              reject(new Error('解析本地服务响应失败'));
            }
          } else {
            let detail = `HTTP ${res.status}`;
            try { detail = JSON.parse(res.responseText).detail || detail; } catch {}
            reject(new Error(detail));
          }
        },
        onerror: (gmErr) => {
          diag('warn', 'GM_xmlhttpRequest 连接失败，自动回退页面直连 fetch', gmErr || '');
          fetchPostJson(url, payload, timeoutMs).then(resolve, reject);
        },
        ontimeout: () => reject(new Error('本地算分超时，请稍后重试')),
      });
    });
  }

  function replayFileName(rep) {
    const h = rep.head || {};
    return `雀魂_${formatFileDate(h.startTime)}_${rep.uuid.slice(0, 12)}.json`;
  }

  async function requestDojoAllSeats(rep, silent = false) {
    const uuid = rep.uuid;
    const prev = state.aiScores.get(uuid);
    if (prev && prev.loading) return;
    state.aiScores.set(uuid, { loading: true, error: null, data: prev ? prev.data : null });
    scheduleUiUpdate();
    try {
      const data = await gmPostJson(`${DOJO_URL}/api/review_all_seats`, {
        content_b64: utf8ToBase64(JSON.stringify(rep)),
        filename: replayFileName(rep),
      }, 300000);
      if (data?.model_tag !== SATORI_MODEL_TAG) throw new Error(`请启动支持 ${SATORI_MODEL_TAG} 的魂天道场后重新复盘`);
      state.dojoOffline = false;
      state.aiScores.set(uuid, { loading: false, error: null, data });
      if (!silent && uiRefs) uiRefs.showToast(`四家 ${SATORI_MODEL_TAG} 评分完成`);
    } catch (e) {
      if (e && e.isOffline) state.dojoOffline = true;
      state.aiScores.set(uuid, { loading: false, error: e.message || String(e), data: null });
      if (!silent && uiRefs) uiRefs.showToast(e.message || String(e), true);
    }
    scheduleUiUpdate();
  }

  async function retryOfflineReplays() {
    state.dojoOffline = false;
    scheduleUiUpdate();
    const replays = Array.from(state.replays.values()).reverse();
    const targets = replays.filter((rep) => {
      const rec = state.aiScores.get(rep.uuid);
      return !rec || (!rec.loading && !rec.data);
    });
    if (targets.length === 0) {
      if (uiRefs) uiRefs.showToast('当前已全部评分');
      return;
    }
    for (const rep of targets) {
      await requestDojoAllSeats(rep, false);
      if (state.dojoOffline) break;
    }
  }

  function detectSelfIdentity() {
    let accountId = state.myAccountId || null;
    let nickname = state.myNickname || '';
    let replaySeat = null;
    try {
      const gm = PAGE_WIN.GameMgr && PAGE_WIN.GameMgr.Inst;
      if (gm) {
        if (!accountId && gm.account_id) accountId = Number(gm.account_id);
        if (gm.account_data) {
          if (!accountId && gm.account_data.account_id) accountId = Number(gm.account_data.account_id);
          if (!nickname && gm.account_data.nickname) nickname = String(gm.account_data.nickname);
        }
      }
      const dm = PAGE_WIN.view && PAGE_WIN.view.DesktopMgr && PAGE_WIN.view.DesktopMgr.Inst;
      if (dm && typeof dm.seat === 'number' && dm.seat >= 0 && dm.seat <= 3) {
        replaySeat = dm.seat;
      }
    } catch {
      // ignore if Majsoul globals are not ready
    }
    return { accountId, nickname, replaySeat };
  }

  function resolveSelfSeat(rep, data) {
    const self = detectSelfIdentity();
    const players = (rep && rep.head && Array.isArray(rep.head.players)) ? rep.head.players : [];
    const targetAccId = self.accountId || (rep && rep.head && rep.head.accountId) || null;
    if (targetAccId) {
      const hit = players.find((p) => Number(p.accountId) === Number(targetAccId));
      if (hit && typeof hit.seat === 'number') return hit.seat;
    }
    if (self.nickname) {
      const hit = players.find((p) => p.nickname === self.nickname);
      if (hit && typeof hit.seat === 'number') return hit.seat;
    }
    if (typeof self.replaySeat === 'number') return self.replaySeat;
    return -1;
  }

  function showToast(msg, isErr = false) {
    if (!uiRefs || !uiRefs.toast) return;
    uiRefs.toast.style.color = isErr ? '#fca5a5' : '#86efac';
    uiRefs.toast.textContent = msg;
    uiRefs.toast.classList.add('show');
    setTimeout(() => {
      if (uiRefs && uiRefs.toast.textContent === msg) {
        uiRefs.toast.classList.remove('show');
        uiRefs.toast.textContent = '';
      }
    }, 3200);
  }

  async function sendToDojo(rep, scoreData, seatData, mode, items, wallMode = 'original') {
    if (!rep || !seatData || !items || !items.length) return;
    showToast(mode === 'play' ? '正在发送至道场准备接管…' : '正在发送至魂天道场…');
    const payload = {
      model_tag: scoreData?.model_tag,
      paipu_id: (scoreData && scoreData.paipu_id) || null,
      content_b64: (scoreData && scoreData.paipu_id) ? null : utf8ToBase64(JSON.stringify(rep)),
      mode,
      pov_seat: seatData.seat,
      player_name: seatData.name || '',
      wall_mode: wallMode,
      items,
    };
    try {
      let res;
      try {
        res = await gmPostJson(`${DOJO_URL}/api/majsoul_import_job`, payload);
      } catch (err) {
        // If cached paipu_id expired after server restart, retry once with full content_b64
        if (payload.paipu_id) {
          payload.paipu_id = null;
          payload.content_b64 = utf8ToBase64(JSON.stringify(rep));
          res = await gmPostJson(`${DOJO_URL}/api/majsoul_import_job`, payload);
        } else {
          throw err;
        }
      }
      if (res && res.url) {
        window.open(res.url, '_blank');
        showToast(mode === 'mistakes' ? `已导入 ${items.length} 道错题至魂天道场` : '已在魂天道场打开该局面');
      }
    } catch (e) {
      console.error('[konten-dojo] sendToDojo failed:', e);
      showToast('导入失败，请确认本地魂天道场已启动', true);
    }
  }

  function sendAllMistakesToDojo(rep, scoreData) {
    if (!rep || !scoreData) return;
    const seatData = getPovSeatData(rep, scoreData);
    const rounds = (seatData && Array.isArray(seatData.rounds)) ? seatData.rounds : [];
    const items = [];
    for (const r of rounds) {
      for (const b of (r.bad_moves || [])) {
        if (typeof b.ev_idx === 'number') {
          items.push({
            round_idx: typeof b.round_idx === 'number' ? b.round_idx : r.idx,
            ev_idx: b.ev_idx,
            label: r.label,
            turn: b.turn,
            actual_idx: typeof b.actual_idx === 'number' ? b.actual_idx : null,
            actual: b.actual_label || b.actual || '',
            best: b.best_label || b.best || '',
            q_loss: b.q_loss,
          });
        }
      }
    }
    if (!items.length) {
      showToast('本场没有可导入的恶手记录（若刚更新请刷新或重开本地道场）', true);
      return;
    }
    sendToDojo(rep, scoreData, seatData, 'mistakes', items, 'original');
  }

  function toggleDetailReview(uuid, seat = null) {
    if (seat !== null) {
      if (state.activeReviewUuid === uuid && state.activeReviewSeat === seat) {
        state.activeReviewUuid = null;
        state.activeReviewSeat = null;
      } else {
        state.activeReviewUuid = uuid;
        state.activeReviewSeat = seat;
        state.expandedDetailRounds.clear();
      }
      renderUi();
      return;
    }
    if (state.activeReviewUuid === uuid) {
      state.activeReviewUuid = null;
      state.activeReviewSeat = null;
    } else {
      state.activeReviewUuid = uuid;
      state.activeReviewSeat = null;
      state.expandedDetailRounds.clear();
    }
    renderUi();
  }

  const TILE_LABELS_37 = [
    '1万', '2万', '3万', '4万', '5万', '6万', '7万', '8万', '9万',
    '1筒', '2筒', '3筒', '4筒', '5筒', '6筒', '7筒', '8筒', '9筒',
    '1索', '2索', '3索', '4索', '5索', '6索', '7索', '8索', '9索',
    '东', '南', '西', '北', '白', '发', '中',
    '赤5万', '赤5筒', '赤5索',
  ];

  const CN_NUM_MAP = { '一': '1', '二': '2', '三': '3', '四': '4', '五': '5', '六': '6', '七': '7', '八': '8', '九': '9' };

  function formatCallPillText(fallback, label) {
    const raw = String(label || '').trim();
    if (!raw) return fallback;
    const head = raw.replace(/\s*\([^)]*\)\s*$/, '').trim();
    if (!head || head === fallback) return fallback;
    return head.replace(/[一二三四五六七八九](?=[万筒索])/g, (ch) => CN_NUM_MAP[ch] || ch);
  }

  function renderActionPill(idx, label) {
    if (idx >= 0 && idx <= 36) {
      const txt = TILE_LABELS_37[idx] || '?';
      let cls = 'tile-z';
      if (idx >= 34) cls = 'tile-aka';
      else if (idx <= 8) cls = 'tile-m';
      else if (idx <= 17) cls = 'tile-p';
      else if (idx <= 26) cls = 'tile-s';
      return `<span class="act-pill ${cls}">${txt}</span>`;
    }
    const tip = label ? ` title="${escHtml(label)}"` : '';
    // Replay exports encode the declaration discard as 100 + the 37-tile index.
    if (idx >= 100 && idx <= 136) {
      return `<span class="act-pill act-riichi"${tip}>立直切${TILE_LABELS_37[idx - 100]}</span>`;
    }
    if (idx === 37) return `<span class="act-pill act-riichi"${tip}>立直</span>`;
    if (idx >= 38 && idx <= 40) return `<span class="act-pill act-call"${tip}>${escHtml(formatCallPillText('吃', label))}</span>`;
    if (idx === 41) return `<span class="act-pill act-call"${tip}>${escHtml(formatCallPillText('碰', label))}</span>`;
    if (idx === 42) return `<span class="act-pill act-call"${tip}>${escHtml(formatCallPillText('杠', label))}</span>`;
    if (idx === 43) return `<span class="act-pill act-win"${tip}>和</span>`;
    if (idx === 44) return `<span class="act-pill act-pass"${tip}>九种</span>`;
    return `<span class="act-pill act-pass"${tip}>过</span>`;
  }

  function escHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtPts(n) {
    const v = Number(n);
    return Number.isFinite(v) ? v.toLocaleString('en-US') : '--';
  }

  // =========================================================================
  // 5. Floating Panel UI (In-place collapsible, resizable, docked review viewer)
  // =========================================================================
  let uiRefs = null;
  let uiUpdateTimer = null;

  function scheduleUiUpdate() {
    if (!state.uiMounted) return;
    if (uiUpdateTimer) return;
    uiUpdateTimer = setTimeout(() => {
      uiUpdateTimer = null;
      renderUi();
    }, 100);
  }

  function mountUi() {
    const parent = document.body || document.documentElement;
    if (state.uiMounted || !parent) return;
    state.uiMounted = true;

    const host = document.createElement('div');
    host.id = 'qh-exporter-host';
    host.style.cssText = 'position:fixed;top:14px;right:14px;z-index:2147483647;font-family:"Microsoft YaHei","PingFang SC","Segoe UI",system-ui,sans-serif;';
    parent.appendChild(host);

    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
      <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        .dock {
          display: flex; align-items: flex-start; gap: 10px;
        }
        .dock.hidden { display: none; }
        .hide-hint {
          position: fixed; top: 14px; right: 14px;
          padding: 7px 14px; border-radius: 999px;
          background: rgba(10, 28, 22, 0.94); color: #fde68a;
          border: 1px solid rgba(245, 197, 66, 0.45);
          box-shadow: 0 8px 24px rgba(0,0,0,0.45);
          font-size: 12px; font-weight: 700;
          opacity: 0; pointer-events: none; transition: opacity 0.2s;
        }
        .hide-hint.show { opacity: 1; }
        .shell {
          position: relative;
          display: flex; flex-direction: column;
          background: linear-gradient(160deg, rgba(10, 28, 22, 0.96), rgba(8, 17, 24, 0.97));
          color: #eef5f2;
          border: 1px solid rgba(245, 197, 66, 0.38);
          border-radius: 12px; box-shadow: 0 12px 36px rgba(0,0,0,0.58);
          backdrop-filter: blur(12px); font-size: 13px;
          overflow: hidden;
          transition: opacity 0.16s ease;
        }
        .shell.collapsed {
          width: 38px !important; height: 38px !important; min-width: 0; min-height: 0;
          border-radius: 10px; overflow: visible;
          opacity: 0.8; transition: opacity 0.15s, transform 0.15s, box-shadow 0.15s;
        }
        .shell.collapsed:hover {
          opacity: 1; transform: scale(1.04);
          box-shadow: 0 8px 24px rgba(0,0,0,0.65), 0 0 0 1px rgba(245, 197, 66, 0.55);
        }
        .shell.expanded {
          width: 432px; height: auto;
          min-width: 380px; min-height: 200px; max-width: 92vw; max-height: 84vh;
          opacity: var(--kd-opacity, 1);
        }
        .shell.expanded.in-review {
          height: auto;
          max-height: 100vh;
        }
        .shell.collapsed .rz,
        .shell.collapsed .drawer,
        .shell.collapsed .shell-footer { display: none !important; }
        .shell.in-review .url-bar,
        .shell.in-review .body,
        .shell.in-review .shell-footer { display: none !important; }
        .shell-footer {
          display: none; align-items: center; gap: 6px;
          padding: 7px 10px; flex-shrink: 0;
          background: rgba(6, 18, 14, 0.84);
          border-top: 1px solid rgba(255,255,255,0.09);
        }
        .shell-footer.show { display: flex; }
        .footer-spacer { flex: 1; min-width: 8px; }
        .op-ctrl {
          position: relative;
          width: 164px; height: 12px;
          flex: 0 1 164px; min-width: 72px;
          border-radius: 999px;
          background: rgba(6, 20, 15, 0.82);
          border: 1px solid rgba(148, 163, 184, 0.26);
          box-shadow: inset 0 1px 2px rgba(0, 0, 0, 0.45);
          overflow: hidden;
          cursor: ew-resize;
          transition: border-color 0.14s ease;
        }
        .op-ctrl:hover { border-color: rgba(245, 197, 66, 0.52); }
        .op-fill {
          height: 100%; width: 90%;
          border-radius: 999px;
          background: linear-gradient(90deg, rgba(52, 211, 153, 0.55), rgba(245, 197, 66, 0.78));
          pointer-events: none;
        }
        .hdr-btn.back-btn {
          background: rgba(20, 44, 36, 0.82);
          border-color: rgba(148, 163, 184, 0.26);
          color: #cfe3dc;
          padding: 2px 8px;
        }
        .hdr-btn.back-btn:hover {
          background: rgba(34, 66, 54, 0.95);
          border-color: rgba(245, 197, 66, 0.55);
          color: #fde68a;
        }
        .shell.collapsed .hdr {
          width: 100%; height: 100%; padding: 0; gap: 0;
          justify-content: center; border-radius: 10px;
          cursor: pointer; background: transparent;
        }
        .shell.collapsed .brand-emblem { width: 21px; height: 24px; }
        .shell.collapsed .hdr-title-text,
        .shell.collapsed .hdr-ver,
        .shell.collapsed .hdr-cnt,
        .shell.collapsed .hdr-spacer,
        .shell.collapsed .op-ctrl,
        .shell.collapsed .hdr-btn { display: none !important; }
        .shell.collapsed .dot {
          position: absolute; bottom: 3px; right: 3px;
          width: 7px; height: 7px; border: 1.5px solid #0a1c16;
        }
        .mini-badge {
          display: none; position: absolute; top: -5px; right: -5px;
          min-width: 16px; height: 16px; padding: 0 4px;
          border-radius: 999px; background: #d97706; color: #fffbeb;
          border: 1.5px solid #0a1c16; font-size: 10px; font-weight: 800;
          line-height: 13px; text-align: center; pointer-events: none;
        }
        .shell.collapsed .mini-badge.show { display: inline-block; }

        .drawer {
          display: none;
          flex: 1 1 auto;
          min-height: 0;
          flex-direction: column;
          overflow: hidden;
        }
        .drawer.open { display: flex; }

        /* 8-direction border & corner resize handles */
        .rz { position: absolute; z-index: 25; }
        .rz-n { top: 0; left: 10px; right: 10px; height: 6px; cursor: ns-resize; }
        .rz-s { bottom: 0; left: 10px; right: 10px; height: 6px; cursor: ns-resize; }
        .rz-w { left: 0; top: 10px; bottom: 10px; width: 6px; cursor: ew-resize; }
        .rz-e { right: 0; top: 10px; bottom: 10px; width: 6px; cursor: ew-resize; }
        .rz-nw { top: 0; left: 0; width: 12px; height: 12px; cursor: nwse-resize; z-index: 30; }
        .rz-ne { top: 0; right: 0; width: 12px; height: 12px; cursor: nesw-resize; z-index: 30; }
        .rz-sw { bottom: 0; left: 0; width: 12px; height: 12px; cursor: nesw-resize; z-index: 30; }
        .rz-se { bottom: 0; right: 0; width: 12px; height: 12px; cursor: nwse-resize; z-index: 30; }
        .drawer-hdr {
          display: flex; align-items: center; gap: 8px;
          padding: 8px 12px;
          background: rgba(6, 18, 14, 0.78);
          border-bottom: 1px solid rgba(255,255,255,0.1);
          user-select: none; flex-shrink: 0;
        }
        .drawer-title {
          font-weight: 800; font-size: 13px; color: #fde68a;
          white-space: nowrap;
        }
        .drawer-sub {
          font-size: 12px; color: #8fb8aa; font-weight: 600; white-space: nowrap;
          overflow: hidden; text-overflow: ellipsis;
        }
        .drawer-tabs {
          display: none; align-items: center; gap: 5px;
          padding: 6px 10px;
          background: rgba(6, 18, 14, 0.52);
          border-bottom: 1px solid rgba(255,255,255,0.08);
          flex-shrink: 0;
        }
        .drawer-tabs.show { display: flex; }
        .d-tab {
          flex: 1; min-width: 0;
          display: inline-flex; align-items: center; justify-content: center; gap: 3px;
          padding: 3px 6px; border-radius: 6px;
          border: 1px solid rgba(148,163,184,0.2);
          background: rgba(15, 34, 28, 0.65);
          color: #94a3b8; font-size: 11px; font-weight: 600;
          cursor: pointer; transition: all 0.12s;
          white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
        }
        .d-tab:hover { color: #f1f5f9; border-color: rgba(148,163,184,0.45); background: rgba(30, 52, 44, 0.85); }
        .d-tab.active {
          color: #fef08a; border-color: rgba(245, 197, 66, 0.58);
          background: rgba(245, 197, 66, 0.16); font-weight: 700;
        }
        .d-tab-rk { font-size: 10px; opacity: 0.72; flex-shrink: 0; }
        .d-tab-nm { overflow: hidden; text-overflow: ellipsis; }
        .drawer-body {
          flex: 1 1 auto; min-height: 0; overflow-y: auto; overflow-x: hidden;
          padding: 8px 10px 10px; background: rgba(5, 14, 11, 0.42);
        }
        .drawer-state {
          color: #9ec4b6; font-size: 13px; text-align: center;
          padding: 36px 16px; line-height: 1.7;
        }

        /* Accordion round list */
        .rd-head {
          display: grid; grid-template-columns: 1.12fr 0.95fr 0.80fr 1.05fr 0.65fr;
          align-items: center; gap: 4px;
          padding: 0 8px 6px; margin-bottom: 3px;
          font-size: 11.5px; font-weight: 600; color: #8fb8aa;
          border-bottom: 1px solid rgba(255,255,255,0.12);
        }
        .rd-head .c { text-align: center; }
        .rd-head .r { text-align: right; }

        .rd-item {
          border-bottom: 1px solid rgba(255,255,255,0.05);
        }
        .rd-item:last-child { border-bottom: none; }
        .rd-row {
          display: grid; grid-template-columns: 1.12fr 0.95fr 0.80fr 1.05fr 0.65fr;
          align-items: center; gap: 4px;
          padding: 6px 8px; border-radius: 6px;
          border-left: 3px solid transparent;
          font-variant-numeric: tabular-nums;
          transition: background 0.12s;
        }
        .rd-row.focus {
          border-left-color: #f87171;
          background: rgba(248, 113, 113, 0.06);
        }
        .rd-row.clickable { cursor: pointer; }
        .rd-row.clickable:hover { background: rgba(56, 189, 248, 0.1); }
        .rd-row.open { background: rgba(245, 197, 66, 0.09); }
        .rd-lbl {
          font-size: 12.5px; font-weight: 700; color: #f1f5f9;
          display: flex; align-items: center; gap: 5px; white-space: nowrap;
        }
        .rd-caret {
          display: inline-block; width: 10px; font-size: 10px; color: #8fb8aa; text-align: center;
        }
        .rd-delta { text-align: center; font-size: 12px; font-weight: 600; color: #94a3b8; white-space: nowrap; }
        .rd-delta.pos { color: #4ade80; font-weight: 700; }
        .rd-delta.neg { color: #f87171; font-weight: 700; }
        .rd-delta.zero { color: #64748b; }
        .rd-play { text-align: center; font-size: 14px; font-weight: 800; color: #e2e8f0; }
        .rd-play.hi { color: #4ade80; }
        .rd-play.lo { color: #fda4af; }
        .rd-luck { text-align: center; font-size: 11.5px; font-weight: 600; color: #94a3b8; white-space: nowrap; }
        .luck-note { display: block; font-size: 10.5px; color: #94a3b8; white-space: normal; overflow-wrap: anywhere; font-weight: 400; }
        .rd-luck small { font-size: 10.5px; margin-left: 2px; opacity: 0.85; }
        .rd-bad-col { text-align: right; font-size: 12px; font-weight: 700; color: #cbd5e1; padding-right: 2px; }
        .rd-bad-col.focus { color: #fda4af; }
        .rd-bad-col.none { color: #475569; font-weight: 500; }

        .rd-bads {
          margin: 2px 6px 7px 14px; padding: 6px 8px;
          background: rgba(8, 22, 18, 0.72);
          border-left: 2px solid rgba(245, 197, 66, 0.38);
          border-radius: 0 7px 7px 0;
          display: flex; flex-direction: column; gap: 4px;
        }
        .bm-row {
          display: flex; align-items: center; gap: 6px;
          font-size: 12px; color: #cbd5e1; font-variant-numeric: tabular-nums;
          padding: 3px 5px; border-radius: 5px;
          background: rgba(255,255,255,0.025);
        }
        .bm-btns { display: inline-flex; align-items: center; gap: 3px; flex-shrink: 0; }
        .bm-btn {
          border: 1px solid rgba(255,255,255,0.16); border-radius: 4px;
          padding: 1px 5px; font-size: 10.5px; font-weight: 600; cursor: pointer;
          background: rgba(15, 36, 30, 0.9); color: #e2e8f0; line-height: 1.4;
          transition: background 0.12s, border-color 0.12s;
        }
        .bm-btn.pz { border-color: rgba(245,197,66,0.42); color: #fde68a; }
        .bm-btn.pz:hover { background: rgba(180,83,9,0.55); }
        .bm-btn.play { border-color: rgba(52,211,153,0.42); color: #a7f3d0; }
        .bm-btn.play:hover { background: rgba(22,101,52,0.55); }
        .hdr-btn.mistake {
          border-color: rgba(245, 197, 66, 0.52); color: #fde68a;
          background: rgba(245, 197, 66, 0.13);
        }
        .hdr-btn.mistake:hover { background: rgba(245, 197, 66, 0.25); border-color: #fde047; }
        .bm-turn { color: #8fb8aa; font-weight: 700; width: 38px; flex-shrink: 0; }
        .bm-act { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 5px; flex: 1; min-width: 0; }
        .bm-arrow { color: #64748b; font-weight: 700; }
        .bm-q { font-size: 11.5px; font-weight: 700; color: #fda4af; margin-left: auto; white-space: nowrap; }

        .act-pill {
          display: inline-block; padding: 1px 6px; border-radius: 4px;
          font-size: 11.5px; font-weight: 800; line-height: 1.3; white-space: nowrap;
          background: rgba(30, 41, 59, 0.9); border: 1px solid rgba(148,163,184,0.32);
        }
        .act-pill.tile-m { color: #fda4af; border-color: rgba(251, 113, 133, 0.45); background: rgba(76, 5, 25, 0.55); }
        .act-pill.tile-p { color: #7dd3fc; border-color: rgba(56, 189, 248, 0.45); background: rgba(8, 47, 73, 0.55); }
        .act-pill.tile-s { color: #6ee7b7; border-color: rgba(52, 211, 153, 0.45); background: rgba(6, 78, 59, 0.55); }
        .act-pill.tile-z { color: #fde68a; border-color: rgba(250, 204, 21, 0.45); background: rgba(66, 32, 6, 0.55); }
        .act-pill.tile-aka { color: #fff; border-color: #f87171; background: rgba(185, 28, 28, 0.8); }
        .act-pill.act-riichi { color: #fef08a; border-color: rgba(250, 204, 21, 0.55); background: rgba(113, 63, 18, 0.65); }
        .act-pill.act-call { color: #93c5fd; border-color: rgba(96, 165, 250, 0.45); background: rgba(30, 58, 138, 0.55); }
        .act-pill.act-win { color: #bbf7d0; border-color: rgba(74, 222, 128, 0.55); background: rgba(20, 83, 45, 0.65); }
        .act-pill.act-pass { color: #cbd5e1; }

        /* Unified dark slim scrollbar */
        .body, .drawer-body {
          scrollbar-width: thin;
          scrollbar-color: rgba(148, 163, 184, 0.28) transparent;
        }
        .body::-webkit-scrollbar, .drawer-body::-webkit-scrollbar {
          width: 6px; height: 6px;
        }
        .body::-webkit-scrollbar-track, .drawer-body::-webkit-scrollbar-track {
          background: transparent;
        }
        .body::-webkit-scrollbar-thumb, .drawer-body::-webkit-scrollbar-thumb {
          background: rgba(148, 163, 184, 0.26);
          border-radius: 999px;
        }
        .body::-webkit-scrollbar-thumb:hover, .drawer-body::-webkit-scrollbar-thumb:hover {
          background: rgba(245, 197, 66, 0.48);
        }
        .body::-webkit-scrollbar-corner, .drawer-body::-webkit-scrollbar-corner {
          background: transparent;
        }

        .hdr {
          display: flex; align-items: center; gap: 8px;
          padding: 8px 12px;
          background: rgba(6, 18, 14, 0.78);
          cursor: move; user-select: none; flex-shrink: 0;
        }
        .shell.expanded .hdr { border-bottom: 1px solid rgba(255,255,255,0.1); }
        .dot { width: 8px; height: 8px; border-radius: 50%; background: #f59e0b; flex-shrink: 0; }
        .dot.ok { background: #22c55e; box-shadow: 0 0 6px rgba(34,197,94,0.7); }
        .hdr-title { display: inline-flex; align-items: center; gap: 6px; font-weight: 800; font-size: 13.5px; color: #fde68a; letter-spacing: 0.4px; white-space: nowrap; }
        .brand-emblem { width: 17px; height: 20px; flex-shrink: 0; filter: drop-shadow(0 1px 4px rgba(245, 197, 66, 0.35)); }
        .hdr-ver { font-size: 10.5px; color: #8fb8aa; opacity: 0.78; font-weight: 600; white-space: nowrap; }
        .hdr-cnt { font-size: 11.5px; color: #8fb8aa; font-weight: 600; white-space: nowrap; }
        .hdr-spacer { flex: 1; min-width: 8px; }
        .hdr-btn {
          border: 1px solid rgba(148,163,184,0.28); background: rgba(30, 52, 44, 0.75);
          color: #cbd5e1; border-radius: 6px; padding: 3px 9px; font-size: 11.5px; font-weight: 600;
          cursor: pointer; transition: all 0.12s; white-space: nowrap;
        }
        .hdr-btn:hover { color: #fff; border-color: #60a5fa; background: rgba(42, 74, 62, 0.95); }
        .hdr-btn.ghost {
          background: rgba(20, 44, 36, 0.72); border-color: rgba(148,163,184,0.24); color: #9ec0b3;
        }
        .hdr-btn.ghost:hover { color: #eef5f2; border-color: rgba(245, 197, 66, 0.45); background: rgba(34, 66, 54, 0.9); }
        .hdr-btn.collapse-icon {
          width: 28px; height: 28px; padding: 0;
          display: inline-flex; align-items: center; justify-content: center;
          background: transparent; border-color: transparent;
          color: #9ec0b3; border-radius: 7px; flex-shrink: 0;
        }
        .hdr-btn.collapse-icon svg {
          width: 17px; height: 17px; display: block;
          transition: transform 0.16s ease;
        }
        .hdr-btn.collapse-icon:hover {
          background: rgba(255, 255, 255, 0.08);
          border-color: transparent; color: #fde68a;
        }

        .offline-bar {
          display: none; align-items: center; justify-content: space-between; gap: 10px;
          padding: 8px 12px; background: rgba(127, 29, 29, 0.45);
          border-bottom: 1px solid rgba(248, 113, 113, 0.45); font-size: 12px; color: #fecaca;
          flex-shrink: 0;
        }
        .shell.expanded .offline-bar.show { display: flex; }
        .refresh-btn {
          border: 1px solid rgba(252, 165, 165, 0.65); background: rgba(185, 28, 28, 0.75);
          color: #fff; border-radius: 6px; padding: 3px 10px; font-size: 11.5px; font-weight: 700;
          cursor: pointer; white-space: nowrap; flex-shrink: 0;
        }
        .refresh-btn:hover { background: #dc2626; }

        .url-bar {
          display: none; align-items: center; gap: 6px;
          padding: 7px 10px;
          background: rgba(7, 22, 17, 0.92);
          border-bottom: 1px solid rgba(245, 197, 66, 0.14);
          flex-shrink: 0;
        }
        .shell.expanded .url-bar { display: flex; }
        .url-input {
          flex: 1; min-width: 0; height: 27px; padding: 0 8px;
          border-radius: 6px; border: 1px solid #275748;
          background: #061510; color: #eef5f2; font-size: 11.5px; outline: none;
        }
        .url-input::placeholder { color: #5f877a; }
        .url-input:focus { border-color: #f5c542; }
        .url-btn {
          height: 27px; padding: 0 10px; border-radius: 6px;
          border: 1px solid rgba(245, 197, 66, 0.52);
          background: rgba(245, 197, 66, 0.15);
          color: #fde68a; font-size: 11.5px; font-weight: 700;
          cursor: pointer; white-space: nowrap; flex-shrink: 0;
        }
        .url-btn:hover:not(:disabled) { background: rgba(245, 197, 66, 0.28); }
        .url-btn:disabled { opacity: 0.55; cursor: wait; }

        .toast {
          font-size: 12px; font-weight: 600; color: #86efac;
          padding: 0 12px; max-height: 0; overflow: hidden; transition: all 0.15s; flex-shrink: 0;
        }
        .shell.expanded .toast.show { padding: 6px 12px 2px; max-height: 36px; }

        .body {
          display: none; padding: 8px 10px 10px; overflow-y: auto; flex: 1 1 auto; min-height: 0;
          flex-direction: column; gap: 10px;
        }
        .shell.expanded .body { display: flex; }

        .empty {
          color: #8fb8aa; font-size: 13px; text-align: center; padding: 32px 12px; line-height: 1.7;
        }
        .empty small { display: block; color: #64748b; font-size: 11.5px; margin-top: 4px; }

        .card {
          background: rgba(15, 34, 28, 0.74);
          border: 1px solid rgba(148,163,184,0.2);
          border-radius: 10px; overflow: hidden; flex-shrink: 0;
        }
        .card-head {
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
          padding: 8px 12px; background: rgba(6, 20, 16, 0.58);
          border-bottom: 1px solid rgba(255,255,255,0.08);
          cursor: pointer; user-select: none;
        }
        .card-head:hover { background: rgba(16, 46, 36, 0.65); }
        .card-room { font-weight: 700; font-size: 13px; color: #f8fafc; }
        .card-time { font-size: 11.5px; color: #8fb8aa; font-variant-numeric: tabular-nums; }
        .card-body { padding: 8px 10px; }

        .ai-msg { font-size: 12.5px; color: #9ec4b6; padding: 6px 2px; }
        .ai-msg.err { color: #fca5a5; }

        .ai-tbl { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
        .ai-tbl th {
          font-size: 11px; font-weight: 600; color: #8fb8aa; text-align: left;
          padding: 0 4px 6px; border-bottom: 1px solid rgba(255,255,255,0.12);
          white-space: nowrap;
        }
        .ai-tbl th.num, .ai-tbl td.num { text-align: center; }
        .ai-tbl td {
          padding: 6px 4px; border-bottom: 1px solid rgba(255,255,255,0.07);
          vertical-align: middle;
        }
        .ai-tbl tr:last-child td { border-bottom: none; }
        .ai-tbl tr.r1 td:first-child { border-left: 3px solid #facc15; padding-left: 6px; }
        .ai-tbl tr.r4 td:first-child { border-left: 3px solid #f87171; padding-left: 6px; }
        .ai-tbl tr.clickable { cursor: pointer; transition: background 0.12s; }
        .ai-tbl tr.clickable:hover { background: rgba(56, 189, 248, 0.09); }
        .ai-tbl tr.viewing { background: rgba(245, 197, 66, 0.12); box-shadow: inset -2px 0 0 rgba(245, 197, 66, 0.72); }
        .ai-tbl tr.viewing:hover { background: rgba(245, 197, 66, 0.16); }

        .p-name { font-size: 12.5px; font-weight: 700; color: #f8fafc; display: flex; align-items: center; gap: 4px; white-space: nowrap; }
        .p-name-txt { max-width: 96px; overflow: hidden; text-overflow: ellipsis; }
        .me-tag {
          font-size: 10px; font-weight: 800; padding: 0 4px; line-height: 15px;
          border-radius: 4px; background: rgba(245, 197, 66, 0.2);
          color: #fde047; border: 1px solid rgba(245, 197, 66, 0.45); flex-shrink: 0;
        }
        .row-cue {
          display: inline-block; margin-left: 3px; font-size: 12px; font-weight: 800;
          color: #fde68a; opacity: 0; transition: opacity 0.12s;
        }
        .ai-tbl tr.clickable:hover .row-cue, .ai-tbl tr.viewing .row-cue { opacity: 0.85; }
        .rk-pill {
          display: inline-flex; align-items: center; justify-content: center;
          width: 19px; height: 19px; border-radius: 5px; font-size: 11px; font-weight: 800;
          background: rgba(148,163,184,0.2); color: #cbd5e1; flex-shrink: 0;
        }
        .rk-pill.r1 { background: rgba(250, 204, 21, 0.22); color: #fde047; }
        .rk-pill.r4 { background: rgba(248, 113, 113, 0.22); color: #fca5a5; }
        .p-pts { font-size: 11.5px; color: #94a3b8; margin-top: 2px; padding-left: 23px; white-space: nowrap; }

        .big-num { font-size: 15px; font-weight: 800; line-height: 1.15; }
        .sub-meta { font-size: 11px; color: #94a3b8; margin-top: 2px; white-space: nowrap; }
        .mb-tag {
          display: inline-block; font-size: 10.5px; font-weight: 700;
          padding: 1px 5px; border-radius: 4px; margin-top: 2px; white-space: nowrap;
        }
        .mb-tag.pos { background: rgba(22, 101, 52, 0.65); color: #86efac; }
        .mb-tag.neu { background: rgba(51, 65, 85, 0.72); color: #cbd5e1; }
        .mb-tag.neg { background: rgba(153, 27, 27, 0.65); color: #fecaca; }

        .wl-win { color: #4ade80; font-weight: 700; font-size: 12.5px; white-space: nowrap; }
        .wl-lose { color: #fca5a5; font-weight: 700; font-size: 12.5px; white-space: nowrap; }
        .ai-tbl td.num { white-space: nowrap; }

        .rep-select {
          width: 100%; height: 28px; padding: 0 8px;
          border-radius: 6px; border: 1px solid rgba(245, 197, 66, 0.3);
          background: #081c16; color: #f8fafc; font-size: 12px; font-weight: 700;
          cursor: pointer; outline: none; font-variant-numeric: tabular-nums;
        }
        .rep-select:hover, .rep-select:focus { border-color: #f5c542; }
        .rep-select option { background: #0b241c; color: #eef5f2; }
        .btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 4px;
          border: 1px solid rgba(148,163,184,0.26); background: rgba(24, 46, 38, 0.85);
          color: #dcebe5; border-radius: 7px; padding: 5px 11px; font-size: 12px; font-weight: 700;
          cursor: pointer; transition: all 0.12s; white-space: nowrap; flex-shrink: 0;
        }
        .btn:hover:not(:disabled) { background: rgba(36, 68, 56, 0.95); border-color: rgba(245, 197, 66, 0.45); color: #fff; }
        .btn.link {
          border-color: transparent; background: transparent;
          color: #7ea396; padding: 5px 8px; font-weight: 600;
        }
        .btn.link:hover:not(:disabled) {
          background: rgba(255, 255, 255, 0.06); border-color: transparent; color: #dcebe5;
        }
        .btn.link.danger-hover:hover:not(:disabled) {
          background: rgba(185, 28, 28, 0.22); color: #fca5a5;
        }
        .btn.gold {
          background: rgba(245, 197, 66, 0.13); border-color: rgba(245, 197, 66, 0.52); color: #fde68a;
        }
        .btn.gold:hover:not(:disabled) { background: rgba(245, 197, 66, 0.25); border-color: #fde047; color: #fef9c3; }
        .btn.primary {
          background: linear-gradient(135deg, rgba(22, 130, 88, 0.92), rgba(15, 95, 65, 0.96));
          border-color: rgba(52, 211, 153, 0.56); color: #ecfdf5; padding: 5px 13px;
        }
        .btn.primary:hover:not(:disabled) {
          background: linear-gradient(135deg, rgba(26, 150, 102, 0.98), rgba(18, 112, 76, 0.98));
          border-color: #6ee7b7; color: #fff;
        }
        .btn:disabled { opacity: 0.45; cursor: not-allowed; }
      </style>

      <div class="hide-hint" id="qh-hide-hint">已隐藏魂天道场 · 点击油猴菜单恢复显示</div>
      <div class="dock" id="qh-dock">
        <div class="shell collapsed" id="qh-shell">
          <div class="rz rz-n" data-dir="n"></div><div class="rz rz-s" data-dir="s"></div>
          <div class="rz rz-w" data-dir="w"></div><div class="rz rz-e" data-dir="e"></div>
          <div class="rz rz-nw" data-dir="nw"></div><div class="rz rz-ne" data-dir="ne"></div>
          <div class="rz rz-sw" data-dir="sw"></div><div class="rz rz-se" data-dir="se"></div>
          <div class="hdr" id="qh-drag" title="可拖拽移动 · 双击复位至右上角 · 边缘可缩放">
            <span class="dot" id="qh-dot"></span>
            <span class="hdr-title">
              <svg class="brand-emblem" viewBox="0 0 26 30" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
                <defs>
                  <linearGradient id="kdTileBg" x1="13" y1="1" x2="13" y2="27" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stop-color="#1c5240"/>
                    <stop offset="100%" stop-color="#0b241c"/>
                  </linearGradient>
                  <linearGradient id="kdGold" x1="13" y1="3" x2="13" y2="25" gradientUnits="userSpaceOnUse">
                    <stop offset="0%" stop-color="#fff3be"/>
                    <stop offset="55%" stop-color="#f5c542"/>
                    <stop offset="100%" stop-color="#c98b18"/>
                  </linearGradient>
                </defs>
                <rect x="1.5" y="3.5" width="23" height="25.5" rx="5" fill="#9e6d12"/>
                <rect x="1.5" y="1" width="23" height="25.5" rx="5" fill="url(#kdTileBg)" stroke="url(#kdGold)" stroke-width="1.3"/>
                <rect x="4" y="3.5" width="18" height="20.5" rx="3" stroke="#f5c542" stroke-opacity="0.28" stroke-width="0.8"/>
                <path d="M7.5 8.2H18.5M8.7 13.8H17.3M6.8 19.6H19.2M13 8.2V19.6" stroke="url(#kdGold)" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/>
              </svg>
              <span class="hdr-title-text">魂天道场</span>
            </span>
            <span class="hdr-ver">v${VERSION}</span>
            <span class="hdr-cnt" id="qh-cnt"></span>
            <span class="hdr-spacer"></span>
            <div class="op-ctrl" id="qh-op-ctrl" title="拖动或滚轮调节面板透明度 (25%–100%)">
              <div class="op-fill" id="qh-op-fill"></div>
            </div>
            <button class="hdr-btn collapse-icon" id="qh-toggle" title="收起为迷你图标">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <polyline points="18 15 12 9 6 15"></polyline>
              </svg>
            </button>
          </div>
          <span class="mini-badge" id="qh-mini-badge"></span>
          <div class="offline-bar" id="qh-offline-bar">
            <span>请先启动本地「启动魂天道场.bat」</span>
            <button class="refresh-btn" id="qh-refresh-btn">刷新</button>
          </div>
          <div class="url-bar" id="qh-url-bar">
            <input class="url-input" id="qh-url-input" type="text" placeholder="粘贴天凤 / 雀魂链接（雀魂需在浏览器登录一次，关闭无痕模式）" />
            <button class="url-btn" id="qh-url-btn">复盘</button>
          </div>
          <div class="toast" id="qh-toast"></div>
          <div class="body" id="qh-replay-list"></div>
          <div class="shell-footer" id="qh-footer"></div>
          <div class="drawer" id="qh-drawer">
            <div class="drawer-hdr">
              <button class="hdr-btn back-btn" id="qh-drawer-close" title="返回四家总览">← 总览</button>
              <span class="drawer-sub" id="qh-drawer-sub"></span>
              <span class="hdr-spacer"></span>
              <button class="hdr-btn mistake" id="qh-drawer-mistakes" style="display:none;" title="将本场该玩家所有恶手导入魂天道场何切错题集">错题集</button>
              <button class="hdr-btn ghost" id="qh-drawer-expand-all" title="展开/收起全部有恶手的局">全展开</button>
            </div>
            <div class="drawer-tabs" id="qh-drawer-tabs"></div>
            <div class="drawer-body" id="qh-drawer-body"></div>
          </div>
        </div>
      </div>
    `;

    const $ = (id) => shadow.getElementById(id);
    uiRefs = {
      host,
      dock: $('qh-dock'),
      hideHint: $('qh-hide-hint'),
      drawer: $('qh-drawer'),
      drawerSub: $('qh-drawer-sub'),
      drawerTabs: $('qh-drawer-tabs'),
      drawerMistakes: $('qh-drawer-mistakes'),
      drawerExpandAll: $('qh-drawer-expand-all'),
      drawerClose: $('qh-drawer-close'),
      drawerBody: $('qh-drawer-body'),
      shell: $('qh-shell'),
      dot: $('qh-dot'),
      cnt: $('qh-cnt'),
      drag: $('qh-drag'),
      opCtrl: $('qh-op-ctrl'),
      opFill: $('qh-op-fill'),
      toggle: $('qh-toggle'),
      miniBadge: $('qh-mini-badge'),
      offlineBar: $('qh-offline-bar'),
      refreshBtn: $('qh-refresh-btn'),
      urlInput: $('qh-url-input'),
      urlBtn: $('qh-url-btn'),
      toast: $('qh-toast'),
      replayList: $('qh-replay-list'),
      footer: $('qh-footer'),
    };

    const toggleExpand = () => {
      if (state.uiHidden) {
        state.uiHidden = false;
        state.uiExpanded = true;
      } else {
        state.uiExpanded = !state.uiExpanded;
      }
      renderUi();
    };

    const setHidden = (hide) => {
      state.uiHidden = Boolean(hide);
      renderUi();
      if (state.uiHidden) {
        uiRefs.hideHint.classList.add('show');
        setTimeout(() => {
          if (uiRefs) uiRefs.hideHint.classList.remove('show');
        }, 2800);
      }
    };

    if (typeof GM_registerMenuCommand === 'function') {
      try {
        GM_registerMenuCommand('显示 / 隐藏 魂天道场', () => {
          setHidden(!state.uiHidden);
        });
      } catch {}
    }

    bindPanelEvents(host, toggleExpand);
    renderUi();
  }

  function attachEdgeResizer(host, el, opts) {
    let resizing = false, dir = '', sx = 0, sy = 0, sw = 0, sh = 0, origRight = 14, origTop = 14;
    el.querySelectorAll('.rz').forEach((handle) => {
      handle.addEventListener('mousedown', (e) => {
        e.preventDefault();
        e.stopPropagation();
        resizing = true;
        dir = handle.getAttribute('data-dir') || '';
        const rect = el.getBoundingClientRect();
        const hRect = host.getBoundingClientRect();
        sx = e.clientX; sy = e.clientY;
        sw = rect.width; sh = rect.height;
        origRight = window.innerWidth - hRect.right;
        origTop = hRect.top;
        document.body.style.userSelect = 'none';
      });
    });
    window.addEventListener('mousemove', (e) => {
      if (!resizing) return;
      const dx = e.clientX - sx;
      const dy = e.clientY - sy;
      const maxW = Math.max(opts.minW, window.innerWidth - 24);
      const maxH = Math.max(opts.minH, window.innerHeight - 24);

      if (dir.includes('w')) {
        const nw = Math.max(opts.minW, Math.min(maxW, sw - dx));
        el.style.width = `${Math.round(nw)}px`;
      }
      if (dir.includes('e')) {
        const nw = Math.max(opts.minW, Math.min(maxW, sw + dx));
        el.style.width = `${Math.round(nw)}px`;
        if (opts.adjustRightOnEast) {
          const nr = Math.max(4, Math.min(window.innerWidth - 120, origRight - (nw - sw)));
          host.style.left = 'auto';
          host.style.right = `${Math.round(nr)}px`;
        }
      }
      if (dir.includes('s')) {
        const nh = Math.max(opts.minH, Math.min(maxH, sh + dy));
        el.style.height = `${Math.round(nh)}px`;
        el.style.maxHeight = '92vh';
      }
      if (dir.includes('n')) {
        const nh = Math.max(opts.minH, Math.min(maxH, sh - dy));
        const nt = Math.max(4, Math.min(window.innerHeight - 60, origTop - (nh - sh)));
        el.style.height = `${Math.round(nh)}px`;
        el.style.maxHeight = '92vh';
        host.style.top = `${Math.round(nt)}px`;
      }
    });
    window.addEventListener('mouseup', () => {
      if (!resizing) return;
      resizing = false;
      document.body.style.userSelect = '';
    });
  }

  function bindPanelEvents(host, toggleExpand) {
    state.panelOpacity = loadPanelOpacity();
    const applyOpacity = (pct) => {
      const clamped = Math.round(Math.max(25, Math.min(100, Number(pct) || 100)));
      state.panelOpacity = clamped;
      uiRefs.shell.style.setProperty('--kd-opacity', String(clamped / 100));
      if (uiRefs.opFill) uiRefs.opFill.style.width = `${clamped}%`;
      if (uiRefs.opCtrl) uiRefs.opCtrl.title = `透明度 ${clamped}%（拖动或滚轮调节）`;
    };
    applyOpacity(state.panelOpacity);

    const pos = loadPanelPos();
    if (pos) {
      host.style.left = 'auto';
      host.style.right = `${Math.max(4, Math.min(window.innerWidth - 120, pos.right))}px`;
      host.style.top = `${Math.max(4, Math.min(window.innerHeight - 40, pos.top))}px`;
    }

    if (uiRefs.opCtrl) {
      let opDragging = false;
      const updateFromClientX = (clientX) => {
        const rect = uiRefs.opCtrl.getBoundingClientRect();
        if (!rect.width) return;
        const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
        applyOpacity(25 + ratio * 75);
        savePanelOpacity(state.panelOpacity);
      };
      uiRefs.opCtrl.addEventListener('mousedown', (e) => {
        e.preventDefault();
        e.stopPropagation();
        opDragging = true;
        updateFromClientX(e.clientX);
      });
      window.addEventListener('mousemove', (e) => {
        if (opDragging) updateFromClientX(e.clientX);
      });
      window.addEventListener('mouseup', () => { opDragging = false; });
      uiRefs.opCtrl.addEventListener('wheel', (e) => {
        e.preventDefault();
        applyOpacity(state.panelOpacity + (e.deltaY < 0 ? 5 : -5));
        savePanelOpacity(state.panelOpacity);
      }, { passive: false });
    }

    uiRefs.toggle.addEventListener('click', toggleExpand);
    uiRefs.refreshBtn.addEventListener('click', () => retryOfflineReplays());

    const importUrlFromPanel = async () => {
      const inp = uiRefs.urlInput;
      const btn = uiRefs.urlBtn;
      const raw = (inp ? inp.value : '').trim();
      if (!raw) {
        showToast('请先粘贴天凤或雀魂牌谱链接', true);
        return;
      }
      if (/maj-soul|mahjongsoul/i.test(raw) && /paipu=/i.test(raw)) {
        const targetUrl = /^https?:\/\//i.test(raw) ? raw : ('https://' + raw);
        window.open(targetUrl, '_blank');
        if (inp) inp.value = '';
        showToast('已在新标签页打开雀魂回放，加载后将自动算分');
        return;
      }
      const isTenhou = /tenhou\.net/i.test(raw) || /\d{10}gm-[0-9a-f]{4}-[0-9a-f]{4,}-[0-9a-f]{8}/i.test(raw);
      if (!isTenhou) {
        showToast('请粘贴天凤（tenhou.net）或雀魂牌谱链接', true);
        return;
      }
      if (btn) { btn.disabled = true; btn.textContent = '解析中...'; }
      showToast('正在拉取天凤牌谱并调用本地 Satori 算分…');
      try {
        const res = await gmPostJson(`${DOJO_URL}/api/paipu/import_url`, { url: raw }, 300000);
        if (!res || !res.review) throw new Error('本地服务未返回复盘结果');
        const rv = res.review;
        if (rv.model_tag !== SATORI_MODEL_TAG) throw new Error(`请启动支持 ${SATORI_MODEL_TAG} 的魂天道场后重新复盘`);
        const ent = res.entry || {};
        const repId = ent.ms_uuid || ent.id || `tenhou_${Date.now()}`;
        const seats = Array.isArray(rv.seats) ? rv.seats : [];
        const synRep = {
          uuid: repId,
          isExternal: true,
          source: 'tenhou',
          roomName: rv.room || '天凤',
          head: {
            startTime: Math.floor(Date.now() / 1000),
            players: seats.map((s) => ({
              seat: s.seat,
              nickname: s.name || `席位${s.seat + 1}`,
              accountId: 0,
            })),
            result: seats.map((s) => ({ seat: s.seat, partPoint1: s.score })),
          },
          rounds: Array.from({ length: Number(rv.num_rounds ?? rv.total_rounds ?? seats[0]?.rounds?.length ?? 0) }),
        };
        state.dojoOffline = false;
        state.replays.set(repId, synRep);
        state.aiScores.set(repId, { loading: false, error: null, data: rv });
        state.activeReplayUuid = repId;
        if (inp) inp.value = '';
        renderUi();
        showToast(`天凤牌谱四家 ${SATORI_MODEL_TAG} 评分完成`);
      } catch (e) {
        if (e && e.isOffline) state.dojoOffline = true;
        renderUi();
        showToast((e && e.message) || '天凤牌谱复盘失败', true);
      } finally {
        if (btn) { btn.disabled = false; btn.textContent = '复盘'; }
      }
    };
    uiRefs.urlBtn.addEventListener('click', importUrlFromPanel);
    uiRefs.urlInput.addEventListener('keydown', (e) => {
      e.stopPropagation();
      if (e.key === 'Enter') importUrlFromPanel();
    });
    uiRefs.drawerClose.addEventListener('click', () => {
      state.activeReviewUuid = null;
      state.activeReviewSeat = null;
      renderUi();
    });
    uiRefs.drawerMistakes.addEventListener('click', () => {
      const uuid = state.activeReviewUuid;
      const rep = uuid ? state.replays.get(uuid) : null;
      const scoreRec = uuid ? state.aiScores.get(uuid) : null;
      sendAllMistakesToDojo(rep, scoreRec && scoreRec.data);
    });
    uiRefs.drawerExpandAll.addEventListener('click', () => {
      const uuid = state.activeReviewUuid;
      const rep = uuid ? state.replays.get(uuid) : null;
      const scoreRec = uuid ? state.aiScores.get(uuid) : null;
      const seatData = getPovSeatData(rep, scoreRec && scoreRec.data);
      const rounds = (seatData && Array.isArray(seatData.rounds)) ? seatData.rounds : [];
      const badRoundIdxs = rounds.filter((r) => r.bad_moves && r.bad_moves.length > 0).map((r) => r.idx);
      const allOpen = badRoundIdxs.length > 0 && badRoundIdxs.every((i) => state.expandedDetailRounds.has(i));
      state.expandedDetailRounds.clear();
      if (!allOpen) badRoundIdxs.forEach((i) => state.expandedDetailRounds.add(i));
      renderReviewDrawer();
    });

    // Delegated listeners for dynamic lists (zero per-render listener churn)
    uiRefs.drawerTabs.addEventListener('click', (e) => {
      const btn = e.target.closest('.d-tab');
      if (!btn) return;
      const seat = Number(btn.getAttribute('data-tab-seat'));
      const uuid = state.activeReviewUuid;
      const rep = uuid ? state.replays.get(uuid) : null;
      const scoreRec = uuid ? state.aiScores.get(uuid) : null;
      const curSeatData = getPovSeatData(rep, scoreRec && scoreRec.data);
      if (Number.isFinite(seat) && (!curSeatData || seat !== curSeatData.seat)) {
        state.activeReviewSeat = seat;
        state.expandedDetailRounds.clear();
        renderUi();
      }
    });

    uiRefs.drawerBody.addEventListener('click', (e) => {
      const btn = e.target.closest('.bm-btn');
      if (btn) {
        e.stopPropagation();
        const uuid = state.activeReviewUuid;
        const rep = uuid ? state.replays.get(uuid) : null;
        const scoreRec = uuid ? state.aiScores.get(uuid) : null;
        const seatData = getPovSeatData(rep, scoreRec && scoreRec.data);
        const rounds = (seatData && Array.isArray(seatData.rounds)) ? seatData.rounds : [];
        const mode = btn.getAttribute('data-bm-act') === 'play' ? 'play' : 'puzzle';
        const rdIdx = Number(btn.getAttribute('data-rd'));
        const bi = Number(btn.getAttribute('data-bi'));
        const rd = rounds.find((x) => x.idx === rdIdx);
        const b = rd && rd.bad_moves ? rd.bad_moves[bi] : null;
        if (!b || typeof b.ev_idx !== 'number') return;
        sendToDojo(rep, scoreRec && scoreRec.data, seatData, mode, [{
          round_idx: typeof b.round_idx === 'number' ? b.round_idx : rd.idx,
          ev_idx: b.ev_idx,
          label: rd.label,
          turn: b.turn,
          actual_idx: typeof b.actual_idx === 'number' ? b.actual_idx : null,
          actual: b.actual_label || b.actual || '',
          best: b.best_label || b.best || '',
          q_loss: b.q_loss,
        }], 'original');
        return;
      }
      const row = e.target.closest('.rd-row.clickable');
      if (row) {
        const idx = Number(row.getAttribute('data-rd'));
        if (state.expandedDetailRounds.has(idx)) state.expandedDetailRounds.delete(idx);
        else state.expandedDetailRounds.add(idx);
        renderReviewDrawer();
      }
    });

    uiRefs.replayList.addEventListener('change', (e) => {
      const selEl = e.target.closest('[data-act="switch-rep"]');
      if (!selEl) return;
      state.activeReplayUuid = selEl.value;
      if (state.activeReviewUuid) {
        state.activeReviewUuid = selEl.value;
        state.activeReviewSeat = null;
        state.expandedDetailRounds.clear();
      }
      renderUi();
    });

    uiRefs.replayList.addEventListener('click', (e) => {
      const tr = e.target.closest('tr[data-seat]');
      if (!tr || !state.activeReplayUuid) return;
      const seat = Number(tr.getAttribute('data-seat'));
      if (Number.isFinite(seat)) toggleDetailReview(state.activeReplayUuid, seat);
    });

    uiRefs.footer.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-act]');
      if (!btn || btn.disabled) return;
      const act = btn.getAttribute('data-act');
      const rep = state.activeReplayUuid ? state.replays.get(state.activeReplayUuid) : null;
      const scoreRec = rep ? state.aiScores.get(rep.uuid) : null;
      if (act === 'json' && rep) {
        const fname = replayFileName(rep);
        downloadBlob(fname, JSON.stringify(rep, null, 2));
        showToast(`已导出 ${fname}`);
      } else if (act === 'clear') {
        state.replays.clear();
        state.aiScores.clear();
        state.activeReplayUuid = null;
        state.activeReviewUuid = null;
        state.activeReviewSeat = null;
        state.expandedDetailRounds.clear();
        renderUi();
        showToast('已清空缓存');
      } else if (act === 'mistakes' && rep) {
        sendAllMistakesToDojo(rep, scoreRec && scoreRec.data);
      } else if (act === 'detail' && rep) {
        toggleDetailReview(rep.uuid);
      }
    });

    // Drag header to reposition (persisted in localStorage; double-click header to reset)
    let dragging = false, moved = false, startX = 0, startY = 0, origRight = 14, origTop = 14, lastRight = 14, lastTop = 14;
    uiRefs.drag.addEventListener('mousedown', (e) => {
      if (e.target.closest('button, input, .op-ctrl')) return;
      dragging = true;
      moved = false;
      const rect = host.getBoundingClientRect();
      startX = e.clientX; startY = e.clientY;
      origRight = window.innerWidth - rect.right;
      origTop = rect.top;
      lastRight = origRight; lastTop = origTop;
    });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
      if (!moved) return;
      lastRight = Math.max(4, Math.min(window.innerWidth - 120, origRight - dx));
      lastTop = Math.max(4, Math.min(window.innerHeight - 40, origTop + dy));
      host.style.left = 'auto';
      host.style.right = `${lastRight}px`;
      host.style.top = `${lastTop}px`;
    });
    window.addEventListener('mouseup', () => {
      if (dragging && moved) savePanelPos(lastRight, lastTop);
      dragging = false;
    });
    uiRefs.drag.addEventListener('dblclick', (e) => {
      if (e.target.closest('button, input, .op-ctrl')) return;
      host.style.left = 'auto';
      host.style.right = '14px';
      host.style.top = '14px';
      clearPanelPos();
      showToast('面板已复位至右上角');
    });
    uiRefs.drag.addEventListener('click', (e) => {
      if (moved || e.target.closest('button')) return;
      if (!state.uiExpanded) toggleExpand();
    });

    attachEdgeResizer(host, uiRefs.shell, { minW: 372, minH: 220, adjustRightOnEast: true });
  }

  function renderLuck(row, overall) {
    const score = overall ? row.overall_luck : row.luck_score;
    if (!Number.isFinite(score)) return '—';
    const color = score >= 80 ? '#fde047' : score >= 62 ? '#4ade80' :
      score >= 39 ? '#cbd5e1' : score >= 21 ? '#fb923c' : '#f87171';
    const tag = escHtml(overall ? row.overall_luck_tag : row.luck_tag);
    const reasons = Array.isArray(row.luck_summary) ? row.luck_summary : [];
    const note = reasons.length ? `<span class="luck-note">${escHtml(reasons[0])}</span>` : '';
    const value = overall
      ? `<div class="big-num">${score}</div><div class="sub-meta" style="color:inherit">${tag}</div>`
      : `${score}<small>${tag}</small>`;
    return `<div style="color:${color}" title="${escHtml(reasons.join(' · '))}">${value}${note}</div>`;
  }

  function renderScoreTable(rep, scoreRec) {
    if (scoreRec && scoreRec.loading) {
      return `<div class="ai-msg">正在调用本地 Satori 计算四家操作分与运气分…</div>`;
    }
    if (scoreRec && scoreRec.data && Array.isArray(scoreRec.data.seats)) {
      const selfSeat = resolveSelfSeat(rep, scoreRec.data);
      const isThisOpen = state.uiExpanded && state.activeReviewUuid === rep.uuid;
      const viewingSeat = isThisOpen
        ? (typeof state.activeReviewSeat === 'number' ? state.activeReviewSeat : selfSeat)
        : -1;
      const rows = scoreRec.data.seats.map((s) => {
        const pCol = s.overall_play >= 85 ? '#4ade80' : (s.overall_play >= 70 ? '#38bdf8' : '#fda4af');
        const rCls = s.rank === 1 ? 'r1' : (s.rank === 4 ? 'r4' : '');
        const vCls = s.seat === viewingSeat ? 'viewing' : '';
        const meHtml = s.seat === selfSeat ? `<span class="me-tag">我</span>` : '';
        const POS_TAGS = new Set(['逆天改命', '绝境连对', '艰难避四', '稳扎稳打', '势如破竹', '顺风夺魁']);
        const NEG_TAGS = new Set(['遗憾吃四', '得势未收']);
        const mbCls = s.macro_bonus > 0 || POS_TAGS.has(s.macro_tag)
          ? 'pos'
          : (s.macro_bonus < 0 || NEG_TAGS.has(s.macro_tag) ? 'neg' : 'neu');
        const mbNum = s.macro_bonus ? `${s.macro_bonus > 0 ? '+' : ''}${s.macro_bonus}` : '';
        const mbHtml = s.macro_tag
          ? `<div class="mb-tag ${mbCls}">${escHtml(s.macro_tag)}${mbNum}</div>`
          : '';
        return `<tr class="${rCls} clickable ${vCls}" data-seat="${s.seat}" title="点击查看 ${escHtml(String(s.name || `席${s.seat}`))} 的详细复盘">
          <td>
            <div class="p-name"><span class="rk-pill ${rCls}">${s.rank}</span><span class="p-name-txt">${escHtml(String(s.name || `席${s.seat}`))}</span>${meHtml}</div>
            <div class="p-pts">${fmtPts(s.score)} 点</div>
          </td>
          <td class="num">
            <div class="big-num" style="color:${pCol};">${s.overall_play}</div>
            ${mbHtml}
          </td>
          <td class="num">
            ${renderLuck(s, true)}
          </td>
          <td class="num">
            <div><span class="wl-win">${s.wins}和</span> <span class="wl-lose">${s.deal_ins}铳</span></div>
          </td>
          <td class="num">
            <div style="font-size:12.5px;font-weight:700;color:#e2e8f0;">${s.match_rate}%<span class="row-cue">›</span></div>
            <div class="sub-meta">${s.bad_moves}恶手</div>
          </td>
        </tr>`;
      }).join('');
      return `<table class="ai-tbl">
        <thead>
          <tr>
            <th>玩家 / 点数</th>
            <th class="num" title="${SATORI_MODEL_TAG}">操作分</th>
            <th class="num">运气分</th>
            <th class="num">和 / 铳</th>
            <th class="num">一致 · 恶手</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
    }

    // Fallback before scoring or when offline: compact 4-player final standings
    const h = rep.head || {};
    const list = (h.finalResults && h.finalResults.length)
      ? h.finalResults.map((p) => ({ rank: p.rank, name: p.nickname, score: p.partPoint1 }))
      : (h.players || []).map((p, i) => ({ rank: i + 1, name: p.nickname, score: null }));
    const errHtml = (scoreRec && scoreRec.error && !state.dojoOffline)
      ? `<div class="ai-msg err">${escHtml(scoreRec.error)}</div>`
      : '';
    if (!list.length) return errHtml || `<div class="ai-msg">已捕获牌谱，等待评分</div>`;
    const rows = list.map((p) => {
      const rCls = p.rank === 1 ? 'r1' : (p.rank === 4 ? 'r4' : '');
      return `<tr class="${rCls}">
        <td><div class="p-name"><span class="rk-pill ${rCls}">${p.rank}</span><span>${escHtml(p.name)}</span></div></td>
        <td class="num" style="color:#cbd5e1;font-weight:700;">${p.score !== null ? fmtPts(p.score) + ' 点' : '--'}</td>
        <td class="num" style="color:#64748b;">待评分</td>
      </tr>`;
    }).join('');
    return `${errHtml}<table class="ai-tbl"><tbody>${rows}</tbody></table>`;
  }

  function getPovSeatData(rep, data) {
    if (!data || !Array.isArray(data.seats) || data.seats.length === 0) return null;
    let targetSeat = (typeof state.activeReviewSeat === 'number')
      ? state.activeReviewSeat
      : resolveSelfSeat(rep, data);
    if (targetSeat < 0) targetSeat = (typeof data.pov_seat === 'number') ? data.pov_seat : 0;
    const found = data.seats.find((s) => s.seat === targetSeat);
    if (found) return found;
    return data.seats[0];
  }

  function renderReviewDrawer() {
    if (!uiRefs) return;
    const uuid = state.uiExpanded ? state.activeReviewUuid : null;
    if (!uuid) {
      uiRefs.drawer.className = 'drawer';
      return;
    }
    const rep = state.replays.get(uuid);
    const scoreRec = state.aiScores.get(uuid);
    uiRefs.drawer.className = 'drawer open';

    if (!scoreRec || scoreRec.loading) {
      uiRefs.drawerSub.textContent = '';
      uiRefs.drawerTabs.className = 'drawer-tabs';
      uiRefs.drawerTabs.innerHTML = '';
      uiRefs.drawerMistakes.style.display = 'none';
      uiRefs.drawerExpandAll.style.display = 'none';
      uiRefs.drawerBody.innerHTML = `<div class="drawer-state">正在等待 Satori 评分完成…</div>`;
      return;
    }
    const seatData = getPovSeatData(rep, scoreRec.data);
    const rounds = (seatData && Array.isArray(seatData.rounds)) ? seatData.rounds : null;
    if (!seatData || !rounds) {
      uiRefs.drawerSub.textContent = '';
      uiRefs.drawerTabs.className = 'drawer-tabs';
      uiRefs.drawerTabs.innerHTML = '';
      uiRefs.drawerMistakes.style.display = 'none';
      uiRefs.drawerExpandAll.style.display = 'none';
      uiRefs.drawerBody.innerHTML = `<div class="drawer-state">暂无逐局复盘数据，请重启本地魂天道场后重试</div>`;
      return;
    }

    const selfSeat = resolveSelfSeat(rep, scoreRec.data);
    uiRefs.drawerSub.textContent = `· ${seatData.name}${seatData.seat === selfSeat ? ' (我)' : ''}`;

    // Render 4-player quick switcher tabs (click handled via delegation in bindPanelEvents)
    uiRefs.drawerTabs.className = 'drawer-tabs show';
    uiRefs.drawerTabs.innerHTML = scoreRec.data.seats.map((s) => {
      const active = s.seat === seatData.seat ? 'active' : '';
      const label = escHtml(String(s.name || `席${s.seat}`).slice(0, 6));
      const meMark = s.seat === selfSeat ? '·我' : '';
      return `<button class="d-tab ${active}" data-tab-seat="${s.seat}" title="切换到 ${escHtml(String(s.name || `席${s.seat}`))} 的详细复盘"><span class="d-tab-rk">${s.rank}位</span><span class="d-tab-nm">${label}${meMark}</span></button>`;
    }).join('');
    const badRoundIdxs = rounds.filter((r) => r.bad_moves && r.bad_moves.length > 0).map((r) => r.idx);
    const totalImportableBads = rounds.reduce((acc, r) => acc + (r.bad_moves || []).filter((b) => typeof b.ev_idx === 'number').length, 0);
    const allOpen = badRoundIdxs.length > 0 && badRoundIdxs.every((i) => state.expandedDetailRounds.has(i));
    uiRefs.drawerMistakes.style.display = totalImportableBads > 0 ? 'inline-flex' : 'none';
    uiRefs.drawerMistakes.textContent = `错题(${totalImportableBads})`;
    uiRefs.drawerExpandAll.style.display = badRoundIdxs.length > 0 ? 'inline-flex' : 'none';
    uiRefs.drawerExpandAll.textContent = allOpen ? '全收起' : '全展开';

    // Highlight Top 3 worst rounds (lowest play score, tie-break by total q_loss)
    const focusIdxs = new Set(
      rounds
        .filter((r) => Array.isArray(r.bad_moves) && r.bad_moves.length > 0)
        .map((r) => ({
          idx: r.idx,
          play: Number(r.play_score) || 0,
          qSum: r.bad_moves.reduce((acc, b) => acc + (Number(b.q_loss) || 0), 0),
        }))
        .sort((a, b) => (a.play - b.play) || (b.qSum - a.qSum))
        .slice(0, 3)
        .map((x) => x.idx)
    );

    const itemsHtml = rounds.map((r) => {
      const bads = Array.isArray(r.bad_moves) ? r.bad_moves : [];
      const hasBads = bads.length > 0;
      const isOpen = hasBads && state.expandedDetailRounds.has(r.idx);
      const isFocus = focusIdxs.has(r.idx);

      const dt = Number(r.delta) || 0;
      const dtCls = dt >= 3000 ? 'pos' : (dt <= -3000 ? 'neg' : (dt === 0 ? 'zero' : ''));
      const dtStr = dt > 0 ? `+${fmtPts(dt)}` : (dt < 0 ? fmtPts(dt) : '±0');
      const pCls = r.play_score >= 80 ? 'hi' : (r.play_score < 60 ? 'lo' : '');

      let badsHtml = '';
      if (isOpen) {
        const bmRows = bads.map((b, bi) => {
          const canImport = typeof b.ev_idx === 'number';
          const btnsHtml = canImport
            ? `<span class="bm-btns">
                <button class="bm-btn pz" data-bm-act="puzzle" data-rd="${r.idx}" data-bi="${bi}" title="导入到魂天道场何切重做此巡">何切</button>
                <button class="bm-btn play" data-bm-act="play" data-rd="${r.idx}" data-bi="${bi}" title="导入到魂天道场全局原牌山接管此巡">接管</button>
              </span>`
            : '';
          return `<div class="bm-row">
            <span class="bm-turn">${b.turn}巡</span>
            <span class="bm-act">
              <span>实打</span>${renderActionPill(b.actual_idx, b.actual_label)}
              <span class="bm-arrow">→</span>
              <span>AI</span>${renderActionPill(b.best_idx, b.best_label)}
            </span>
            <span class="bm-q">ΔQ ${Number(b.q_loss).toFixed(2)}</span>
            ${btnsHtml}
          </div>`;
        }).join('');
        badsHtml = `<div class="rd-bads">${bmRows}</div>`;
      }

      return `<div class="rd-item">
        <div class="rd-row ${isFocus ? 'focus' : ''} ${hasBads ? 'clickable' : ''} ${isOpen ? 'open' : ''}" data-rd="${r.idx}" data-has-bads="${hasBads ? '1' : '0'}">
          <div class="rd-lbl"><span class="rd-caret">${hasBads ? (isOpen ? '▾' : '▸') : '·'}</span><span>${escHtml(r.label)}</span></div>
          <div class="rd-delta ${dtCls}">${dtStr}</div>
          <div class="rd-play ${pCls}">${r.play_score}</div>
          <div class="rd-luck">${renderLuck(r, false)}</div>
          <div class="rd-bad-col ${!hasBads ? 'none' : (isFocus ? 'focus' : '')}">${hasBads ? `${bads.length}手 ${isOpen ? '▴' : '▾'}` : '—'}</div>
        </div>
        ${badsHtml}
      </div>`;
    }).join('');

    uiRefs.drawerBody.innerHTML = `
      <div class="rd-head">
        <span>局数</span>
        <span class="c">得失点</span>
        <span class="c">操作分</span>
        <span class="c">运气分</span>
        <span class="r">恶手</span>
      </div>
      ${itemsHtml}
    `;
  }

  function renderUi() {
    if (!uiRefs) return;
    uiRefs.dock.className = state.uiHidden ? 'dock hidden' : 'dock';
    const protoOk = Boolean(state.pbRoot);
    uiRefs.dot.className = protoOk ? 'dot ok' : 'dot';
    uiRefs.cnt.textContent = state.replays.size > 0 ? `(${state.replays.size}谱)` : '';
    uiRefs.miniBadge.textContent = state.replays.size > 0 ? String(state.replays.size) : '';
    uiRefs.miniBadge.className = state.replays.size > 0 ? 'mini-badge show' : 'mini-badge';
    const inReview = Boolean(state.uiExpanded && state.activeReviewUuid && state.replays.has(state.activeReviewUuid));
    uiRefs.shell.className = [
      'shell',
      state.uiExpanded ? 'expanded' : 'collapsed',
      inReview ? 'in-review' : '',
    ].filter(Boolean).join(' ');
    uiRefs.drag.title = state.uiExpanded
      ? '拖拽移动位置 · 双击复位至右上角 · 边缘可缩放'
      : '点击展开「魂天道场」· 可拖拽移动';
    uiRefs.toggle.title = state.uiExpanded ? '收起为迷你图标' : '展开面板';
    uiRefs.offlineBar.className = state.dojoOffline ? 'offline-bar show' : 'offline-bar';
    renderReviewDrawer();

    const container = uiRefs.replayList;
    const footerEl = uiRefs.footer;
    container.innerHTML = '';
    if (footerEl) {
      footerEl.innerHTML = '';
      footerEl.className = 'shell-footer';
    }
    const replays = Array.from(state.replays.values()).reverse();
    if (replays.length === 0) {
      state.activeReplayUuid = null;
      container.innerHTML = `<div class="empty">暂无已捕获牌谱<small>在雀魂内打开任意已结束牌谱回放即可自动算分</small></div>`;
      return;
    }

    if (!state.activeReplayUuid || !state.replays.has(state.activeReplayUuid)) {
      state.activeReplayUuid = replays[0].uuid;
    }
    const rep = state.replays.get(state.activeReplayUuid) || replays[0];
    const h = rep.head || {};
    const scoreRec = state.aiScores.get(rep.uuid);
    const isLoading = Boolean(scoreRec && scoreRec.loading);
    const isReviewOpen = state.activeReviewUuid === rep.uuid;
    const povSeatData = (scoreRec && scoreRec.data) ? getPovSeatData(rep, scoreRec.data) : null;
    const povBadCnt = povSeatData
      ? (povSeatData.rounds || []).reduce((acc, r) => acc + (r.bad_moves || []).filter((b) => typeof b.ev_idx === 'number').length, 0)
      : 0;

    const headHtml = replays.length > 1
      ? `<div class="card-head" style="cursor:default;padding:6px 10px;">
          <select class="rep-select" data-act="switch-rep" title="切换已捕获的牌谱">
            ${replays.map((r, idx) => {
              const rh = r.head || {};
              const lbl = `${rh.startTimeText || ''} · ${rh.roomName || '雀魂牌谱'} · ${r.roundCount}局 (${idx + 1}/${replays.length})`;
              return `<option value="${escHtml(r.uuid)}" ${r.uuid === rep.uuid ? 'selected' : ''}>${escHtml(lbl)}</option>`;
            }).join('')}
          </select>
        </div>`
      : `<div class="card-head" style="cursor:default;">
          <span class="card-room">${escHtml(h.roomName || '雀魂牌谱')} · ${rep.roundCount}局</span>
          <span class="card-time">${escHtml(h.startTimeText || '')}</span>
        </div>`;

    const card = document.createElement('div');
    card.className = 'card';
    card.innerHTML = `
      ${headHtml}
      <div class="card-body">
        ${renderScoreTable(rep, scoreRec)}
      </div>
    `;

    if (footerEl) {
      footerEl.className = 'shell-footer show';
      footerEl.innerHTML = `
        <button class="btn link" data-act="json" title="导出当前牌谱 JSON">导出</button>
        <button class="btn link danger-hover" data-act="clear" title="清空所有已捕获牌谱缓存">清空</button>
        <span class="footer-spacer"></span>
        ${povBadCnt > 0 ? `<button class="btn gold" data-act="mistakes" title="一键将本场恶手导入魂天道场何切连刷">错题(${povBadCnt})</button>` : ''}
        <button class="btn primary" data-act="detail" ${isLoading || !(scoreRec && scoreRec.data) ? 'disabled' : ''}>${isReviewOpen ? '收起复盘' : '详细复盘'}</button>
      `;
    }

    container.appendChild(card);
  }

  // =========================================================================
  // 6. Bootstrap (Mount mini icon immediately upon entering Majsoul)
  // =========================================================================
  function ensureMounted() {
    const parent = document.body || document.documentElement;
    if (!parent) return false;
    if (!state.uiMounted) {
      mountUi();
    } else if (uiRefs && uiRefs.host && !document.contains(uiRefs.host)) {
      parent.appendChild(uiRefs.host);
    }
    return Boolean(state.uiMounted && uiRefs && document.contains(uiRefs.host));
  }

  ensureMounted();
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => ensureMounted(), { once: true });
  }
  window.addEventListener('load', () => ensureMounted(), { once: true });

  // Guard against Majsoul's canvas boot replacing/reordering body nodes
  let mountChecks = 0;
  const mountGuard = setInterval(() => {
    ensureMounted();
    if (++mountChecks >= 20) clearInterval(mountGuard);
  }, 500);

  setTimeout(() => {
    if (!state.pbRoot) {
      discoverAndLoadProto(false);
    }
  }, 6000);
})();
