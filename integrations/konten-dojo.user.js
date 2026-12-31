// ==UserScript==
// @name         魂天道场 · 雀魂复盘
// @namespace    https://github.com/iqichen/konten-dojo
// @version      5.2.1
// @updateURL    https://iqichen.github.io/konten-dojo/konten-dojo.user.js
// @downloadURL  https://iqichen.github.io/konten-dojo/konten-dojo.user.js
// @icon         data:image/svg+xml;utf8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2026%2030%22%20fill%3D%22none%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22b%22%20x1%3D%2213%22%20y1%3D%221%22%20x2%3D%2213%22%20y2%3D%2227%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%231c5240%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%230b241c%22%2F%3E%3C%2FlinearGradient%3E%3ClinearGradient%20id%3D%22g%22%20x1%3D%2213%22%20y1%3D%223%22%20x2%3D%2213%22%20y2%3D%2225%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%23fff3be%22%2F%3E%3Cstop%20offset%3D%2255%25%22%20stop-color%3D%22%23f5c542%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%23c98b18%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Crect%20x%3D%221.5%22%20y%3D%223.5%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22%239e6d12%22%2F%3E%3Crect%20x%3D%221.5%22%20y%3D%221%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22url(%23b)%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%221.3%22%2F%3E%3Crect%20x%3D%224%22%20y%3D%223.5%22%20width%3D%2218%22%20height%3D%2220.5%22%20rx%3D%223%22%20stroke%3D%22%23f5c542%22%20stroke-opacity%3D%220.28%22%20stroke-width%3D%220.8%22%2F%3E%3Cpath%20d%3D%22M7.5%208.2H18.5M8.7%2013.8H17.3M6.8%2019.6H19.2M13%208.2V19.6%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%222.1%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E
// @description  雀魂历史牌谱复盘。连接本地魂天道场 5.4.4，使用 Satori 3.1 评估四家操作，查看逐局失误与运气分，支持导出牌谱 JSON。仅限赛后使用。
// @author       iqichen / konten-dojo
// @match        https://game.maj-soul.com/*
// @match        https://game.maj-soul.net/*
// @match        https://game.mahjongsoul.com/*
// @match        https://mahjongsoul.game.yo-star.com/*
// @require      https://cdn.jsdelivr.net/npm/protobufjs@7.4.0/dist/protobuf.min.js
// @grant        unsafeWindow
// @grant        GM_xmlhttpRequest
// @connect      127.0.0.1
// @connect      localhost
// @connect      *
// @run-at       document-start
// ==/UserScript==

(function () {
  'use strict';

  const PAGE_WIN = typeof unsafeWindow !== 'undefined' ? unsafeWindow : window;
  const VERSION = '5.2.1';
  const SATORI_MODEL_TAG = 'satori-3.1';
  const SATORI_DISPLAY_NAME = SATORI_MODEL_TAG.replace(/^satori-/i, 'Satori ');
  const DOJO_URL = 'http://127.0.0.1:8765';
  const MAX_RAW_QUEUE = 400;
  const MAX_CACHED_REPLAYS = 20;
  const pendingBySocket = new WeakMap();
  let captureRevision = 0;

  const STORAGE_ACC_KEY = 'kd_self_account_id';
  const STORAGE_NICK_KEY = 'kd_self_nickname';
  const STORAGE_OPACITY_KEY = 'kd_panel_opacity';
  const STORAGE_POS_KEY = 'kd_panel_pos';
  const STORAGE_SIZE_KEY = 'kd_panel_size';

  function loadPanelOpacity() {
    try {
      const value = Number(localStorage.getItem(STORAGE_OPACITY_KEY));
      return [95, 85, 70].includes(value) ? value : 95;
    } catch { return 95; }
  }
  function savePanelOpacity(pct) {
    try { localStorage.setItem(STORAGE_OPACITY_KEY, String(pct)); } catch {}
  }
  function loadPanelSize() {
    try {
      const obj = JSON.parse(localStorage.getItem(STORAGE_SIZE_KEY) || 'null');
      if (!obj || typeof obj !== 'object') return { width: null, overviewHeight: null, detailHeight: null };
      const clampW = v => Number.isFinite(Number(v)) && Number(v) >= 360 && Number(v) <= 900 ? Math.round(Number(v)) : null;
      const clampH = v => Number.isFinite(Number(v)) && Number(v) >= 260 && Number(v) <= 1400 ? Math.round(Number(v)) : null;
      return {
        width: clampW(obj.width),
        overviewHeight: clampH(obj.overviewHeight),
        detailHeight: clampH(obj.detailHeight),
      };
    } catch { return { width: null, overviewHeight: null, detailHeight: null }; }
  }
  function savePanelSize(sz) {
    try { localStorage.setItem(STORAGE_SIZE_KEY, JSON.stringify(sz)); } catch {}
  }
  function clearPanelSize() {
    try { localStorage.removeItem(STORAGE_SIZE_KEY); } catch {}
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
    protoLoading: false,
    liqiUrlHint: '',
    rawQueue: [],             // frames buffered before pbRoot is ready
    droppedFrames: 0,
    replays: new Map(),       // uuid -> decoded full paipu object
    aiScores: new Map(),      // uuid -> { loading, error, data }
    myAccountId: _storedSelf.accountId,
    myNickname: _storedSelf.nickname,
    activeReplayUuid: null,   // uuid currently selected in main panel
    activeReviewSeat: null,
    expandedRounds: new Set(),
    excludedRounds: new Set(),
    dojoOnline: null,
    serverModelTag: null,
    serverScriptVersion: null,
    updateDismissed: false,
    captureError: '',
    uiExpanded: false,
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
    if (cat === 2) return `段位场（ID：${modeId || '?'}）·${mStr}`;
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

  async function gmFetchArrayBuffer(url) {
    const timeout = 60000;
    const timedOut = () => new Error('牌谱下载超时，请重新打开回放');
    if (typeof GM_xmlhttpRequest === 'function') {
      return new Promise((resolve, reject) => {
        GM_xmlhttpRequest({
          method: 'GET',
          url,
          responseType: 'arraybuffer',
          timeout,
          onload: (res) => {
            if (res.status >= 200 && res.status < 300 && res.response) {
              resolve(res.response);
            } else {
              reject(new Error(`GM_xmlhttpRequest HTTP ${res.status}`));
            }
          },
          onerror: () => reject(new Error('牌谱下载失败，请检查网络后重新打开回放')),
          ontimeout: () => reject(timedOut()),
          onabort: () => reject(new Error('牌谱下载已取消')),
        });
      });
    }
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl && setTimeout(() => ctrl.abort(), timeout);
    try {
      const res = await origFetch(url, { signal: ctrl?.signal });
      if (!res.ok) throw new Error(`fetch HTTP ${res.status}`);
      return await res.arrayBuffer();
    } catch (e) {
      if (e?.name === 'AbortError') throw timedOut();
      throw e;
    } finally {
      if (timer) clearTimeout(timer);
    }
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
      diag('info', `Protobuf 协议加载成功（${sourceLabel}）`);
      drainRawQueue();
      return true;
    } catch (e) {
      diag('error', `解析 liqi.json 失败（${sourceLabel}）`, String(e));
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

  async function discoverAndLoadProto() {
    if (state.pbRoot) return true;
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
      return loadLiqiJson(liqiJson, `主动发现（${ver}）`);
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
    if (url && /liqi\.json|resversion/i.test(url)) {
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
    if (url && /liqi\.json|resversion/i.test(url)) {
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

  function onWsFrame(socket, direction, rawData) {
    if (isBlobLike(rawData)) {
      rawData.arrayBuffer().then((buf) => handleBinaryFrame(socket, direction, new Uint8Array(buf), true)).catch(() => {});
      return;
    }
    const bytes = toUint8Array(rawData);
    if (bytes && bytes.length >= 3) {
      handleBinaryFrame(socket, direction, bytes, false);
    }
  }

  function handleBinaryFrame(socket, direction, bytes, alreadyOwned = false) {
    if (!state.pbRoot) {
      // Only copy when buffering frames until liqi.json arrives
      if (state.rawQueue.length >= MAX_RAW_QUEUE) {
        state.rawQueue.shift();
        if (++state.droppedFrames === 1) {
          state.uiExpanded = true;
          scheduleUiUpdate();
        }
      }
      state.rawQueue.push({ socket, direction, bytes: alreadyOwned ? bytes : bytes.slice() });
      return;
    }
    processBinaryFrame(socket, direction, bytes);
  }

  function drainRawQueue() {
    if (!state.pbRoot || state.rawQueue.length === 0) return;
    const queued = state.rawQueue.splice(0, state.rawQueue.length);
    for (const item of queued) {
      processBinaryFrame(item.socket, item.direction, item.bytes);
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

  function processBinaryFrame(socket, direction, bytes) {
    try {
      if (bytes.length < 3) return;
      const outgoing = bytes[0] === 2 && direction === 'out';
      if (!outgoing && !(bytes[0] === 3 && direction === 'in')) return;
      let requests = pendingBySocket.get(socket);
      if (!requests) {
        if (!outgoing) return;
        requests = new Map();
        pendingBySocket.set(socket, requests);
      }
      const now = Date.now();
      for (const [id, req] of requests) {
        if (now - req.ts > 60000) requests.delete(id);
      }
      const reqId = bytes[1] | (bytes[2] << 8);
      if (outgoing) {
        requests.delete(reqId);
        const wrapper = decodeWrapper(bytes.subarray(3));
        if (wrapper?.name) {
          const request = { methodName: wrapper.name, ts: now };
          // Order captures by user requests, not by the arrival of RPC responses.
          if (/(^|\.)fetchGameRecord$/i.test(wrapper.name)) request.revision = ++captureRevision;
          requests.set(reqId, request);
        }
      } else {
        const pending = requests.get(reqId);
        if (!pending) return;
        requests.delete(reqId);
        if (pending.revision !== undefined && pending.revision !== captureRevision) return;
        const methodName = pending.methodName;
        const shortName = methodName.split('.').pop() || '';
        const isRecord = /^fetchGameRecord$/i.test(shortName);
        const isRecordList = /^fetchGameRecordList$/i.test(shortName);
        const isLoginLike = /^(oauth2Login|login|emailLogin|fetchAccountInfo|fetchSelfInfo)$/i.test(shortName);
        if (!isRecord && !isRecordList && !isLoginLike) return;

        const wrapper = decodeWrapper(bytes.subarray(3));
        const resType = resolveRpcResponseType(methodName);
        if (!resType) {
          if (isRecord) diag('warn', `未找到响应类型：${methodName}`);
          return;
        }
        const decodedMsg = resType.decode(wrapper.data);
        if (isRecord) {
          handleSingleRecordResponse(resType, decodedMsg, pending.revision);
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
      onWsFrame(this, 'out', data);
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
        onWsFrame(ws, 'in', ev.data);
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
        diag('info', `已识别当前账号：${nick || id}（${id}）`);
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
        diag('info', `已从牌谱列表识别当前账号：${nicks.get(bestId) || bestId}（${bestId}）`);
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

  async function handleSingleRecordResponse(resType, decodedMsg, revision = ++captureRevision) {
    state.uiExpanded = true;
    state.activeReviewSeat = null;
    state.excludedRounds.clear();
    state.captureError = '';
    scheduleUiUpdate();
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
        diag('info', `牌谱 ${uuid} 通过 data_url 下载中…`);
        showToast('正在下载并解析牌谱…');
        const buf = await gmFetchArrayBuffer(dataUrl);
        if (revision !== captureRevision) return;
        detailBytes = new Uint8Array(buf);
      }

      if (!detailBytes || detailBytes.length === 0) {
        throw new Error('未包含有效牌谱数据');
      }

      const actions = decodeGameDetailRecords(detailBytes);
      const rounds = groupIntoRounds(actions);
      const games = rounds.filter(r => r.index > 0);
      if (!actions.length || !games.length || games.some(r => !r.result || r.events.length < 2)) {
        throw new Error('牌谱不完整，缺少有效事件或完整对局');
      }
      if (games.some(r => r.initialHands.length !== 4 || r.initialHands.some(h => h.length < 13 || h.length > 14))) {
        throw new Error('需要完整的四麻起手牌');
      }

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

      cacheReplay(replay);
      diag('info', `成功解码牌谱 ${uuid}：共 ${rounds.length} 局 / ${actions.length} 条事件`);
      await requestDojoAllSeats(replay, true);
    } catch (e) {
      if (revision !== captureRevision) return;
      state.captureError = '获取牌谱失败：' + (e?.message || e || '请求失败');
      diag('error', state.captureError);
      showToast(state.captureError, true);
    }
  }

  function trimCache(cache) {
    while (cache.size > MAX_CACHED_REPLAYS) {
      const oldest = Array.from(cache.keys()).find(id => id !== state.activeReplayUuid);
      cache.delete(oldest);
      if (cache === state.replays) state.aiScores.delete(oldest);
    }
  }

  function cacheReplay(rep) {
    state.droppedFrames = 0;
    state.excludedRounds.clear();
    state.activeReplayUuid = rep.uuid;
    state.activeReviewSeat = null;
    state.captureError = '';
    state.replays.set(rep.uuid, rep);
    trimCache(state.replays);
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
      if (!buf?.length) throw new Error('牌谱事件为空');
      const w = decodeWrapper(buf);
      if (!w?.name) throw new Error('未知牌谱事件');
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
        throw new Error(`事件 ${stepIdx} (${shortType}) 解码失败：${e.message || e}`);
      }
    };

    if (gdr.actions && gdr.actions.length > 0) {
      gdr.actions.forEach((act, idx) => {
        if (act && act.type === 1) {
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

  function groupIntoRounds(actions) {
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

  async function fetchJson(url, method, payload, timeoutMs) {
    const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : null;
    try {
      const res = await origFetch(url, {
        method,
        headers: method === 'POST' ? { 'Content-Type': 'application/json' } : {},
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
      throw Object.assign(new Error(detail), { status: res.status });
    } catch (e) {
      if (e && e.name === 'AbortError') {
        throw new Error('本地算分超时，请稍后重试');
      }
      // Page fetch can reject with a TypeError from a different JS realm.
      if (e?.name === 'TypeError') {
        const err = new Error('未检测到本地魂天道场，请先双击「启动魂天道场.bat」');
        err.isOffline = true;
        throw err;
      }
      throw e;
    } finally {
      if (timer) clearTimeout(timer);
    }
  }

  function gmJson(url, method, payload, timeoutMs = 60000) {
    if (typeof GM_xmlhttpRequest !== 'function') {
      return fetchJson(url, method, payload, timeoutMs);
    }
    return new Promise((resolve, reject) => {
      GM_xmlhttpRequest({
        method,
        url,
        headers: method === 'POST' ? { 'Content-Type': 'application/json' } : {},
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
            reject(Object.assign(new Error(detail), { status: res.status }));
          }
        },
        onerror: () => reject(Object.assign(new Error('未检测到本地魂天道场，请启动后刷新'), { isOffline: true })),
        ontimeout: () => reject(new Error('本地算分超时，请稍后重试')),
        onabort: () => reject(new Error('本地请求已取消，请稍后重试')),
      });
    });
  }

  function replayFileName(rep) {
    const h = rep.head || {};
    return `雀魂_${formatFileDate(h.startTime)}_${rep.uuid.slice(0, 12)}.json`;
  }

  function validSeatReport(player) {
    const validMoves = moves => !Array.isArray(moves) || moves.every(m => m && typeof m === 'object');
    return Number.isInteger(player?.seat) && player.seat >= 0 && player.seat < 4 &&
      validMoves(player.bad_moves) && (player.rounds == null ||
        (Array.isArray(player.rounds) && player.rounds.every(r => r && validMoves(r.bad_moves))));
  }

  async function requestDojoAllSeats(rep, silent = false) {
    const uuid = rep.uuid;
    const revision = captureRevision;
    const isCurrent = () => revision === captureRevision && uuid === state.activeReplayUuid && state.aiScores.get(uuid) === rec;
    const prev = state.aiScores.get(uuid);
    if (prev && prev.loading) return;
    // Mutate only this record so late responses cannot resurrect evicted entries.
    const rec = { loading: true, error: null, data: prev?.data ?? null };
    state.aiScores.set(uuid, rec);
    trimCache(state.aiScores);
    scheduleUiUpdate();
    try {
      const data = await dojoPost('/api/review_all_seats', {
        content_b64: utf8ToBase64(JSON.stringify(rep)),
      }, 300000);
      if (data?.model_tag !== SATORI_MODEL_TAG) throw new Error(`请启动支持 ${SATORI_DISPLAY_NAME} 的魂天道场后重新复盘`);
      if (!Array.isArray(data.seats) || !data.seats.length || !data.seats.every(validSeatReport)) {
        throw new Error('评分结果缺少有效玩家数据');
      }
      rec.data = data;
      if (!isCurrent()) return;
      const rounds = getPovSeatData(rep, data)?.rounds;
      if (Array.isArray(rounds)) {
        const valid = new Set(rounds.map(r => Number(r.idx)));
        for (const idx of state.excludedRounds) {
          if (!valid.has(idx)) state.excludedRounds.delete(idx);
        }
      }
      if (!silent) showToast(`四家 ${SATORI_DISPLAY_NAME} 评分完成`);
    } catch (e) {
      rec.error = e.message || String(e);
      if (!silent && isCurrent()) showToast(rec.error, true);
    } finally {
      rec.loading = false;
      scheduleUiUpdate();
    }
  }

  function isNewerVersion(remote, local) {
    if (typeof remote !== 'string' || typeof local !== 'string') return false;
    const a = remote.trim().split('.').map(Number);
    const b = local.trim().split('.').map(Number);
    if (!a.length || !b.length || a.some(Number.isNaN) || b.some(Number.isNaN)) return false;
    for (let i = 0; i < Math.max(a.length, b.length); i++) {
      const diff = (a[i] || 0) - (b[i] || 0);
      if (diff !== 0) return diff > 0;
    }
    return false;
  }

  // A slow startup probe must not undo a newer review or import response.
  let connectionRevision = 0;
  async function probeDojoHealth() {
    const revision = ++connectionRevision;
    try {
      const health = await gmJson(DOJO_URL + '/api/health', 'GET', undefined, 3000);
      if (revision !== connectionRevision) return;
      state.serverScriptVersion = health.userscript_version ?? null;
      state.serverModelTag = health.model_tag ?? null;
      state.dojoOnline = true;
      if (isNewerVersion(state.serverScriptVersion, VERSION) ||
          (state.serverModelTag && state.serverModelTag !== SATORI_MODEL_TAG)) state.uiExpanded = true;
    } catch {
      if (revision !== connectionRevision) return;
      state.dojoOnline = false;
    }
    renderUi();
  }

  async function dojoPost(path, payload, timeout) {
    const revision = ++connectionRevision;
    try {
      const result = await gmJson(DOJO_URL + path, 'POST', payload, timeout);
      if (revision !== connectionRevision) return result;
      state.dojoOnline = true;
      if (result?.model_tag) state.serverModelTag = result.model_tag;
      if (result && typeof result.userscript_version === 'string') {
        state.serverScriptVersion = result.userscript_version;
      }
      return result;
    } catch (err) {
      if (revision === connectionRevision) {
        state.dojoOnline = err.status ? true : err.isOffline || err.status === 0 ? false : null;
      }
      throw err;
    } finally {
      if (revision === connectionRevision) scheduleUiUpdate();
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

  function resolveSelfSeat(rep) {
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

  let toastTimer;
  function showToast(msg, isErr = false) {
    const toast = uiRefs?.toast;
    if (!toast) return;
    toast.textContent = msg;
    toast.className = isErr ? 'show err' : 'show';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove('show'), 3200);
  }

  async function sendToDojo(rep, scoreData, seatData, mode, items) {
    if (!rep || !seatData || !items || !items.length) return;
    showToast(mode === 'play' ? '正在导入全局…' : '正在发送至魂天道场…');
    const payload = {
      model_tag: scoreData?.model_tag,
      paipu_id: (scoreData && scoreData.paipu_id) || null,
      content_b64: (scoreData && scoreData.paipu_id) ? null : utf8ToBase64(JSON.stringify(rep)),
      mode,
      pov_seat: seatData.seat,
      player_name: seatData.name || '',
      items,
    };
    try {
      let res;
      try {
        res = await dojoPost('/api/majsoul_import_job', payload);
      } catch (err) {
        // If cached paipu_id expired after server restart, retry once with full content_b64
        if (payload.paipu_id && err.status === 404) {
          const expired = payload.paipu_id;
          payload.paipu_id = null;
          payload.content_b64 = utf8ToBase64(JSON.stringify(rep));
          res = await dojoPost('/api/majsoul_import_job', payload);
          // A full import creates a job only. Keep sending the replay until the next review.
          if (res?.url && state.aiScores.get(rep.uuid)?.data === scoreData && scoreData.paipu_id === expired) {
            scoreData.paipu_id = null;
          }
        } else {
          throw err;
        }
      }
      if (!res?.url) throw new Error('道场未返回导入链接');
      if (openTab(res.url)) {
        showToast(mode === 'mistakes' ? `已导入 ${items.length} 道错题至魂天道场` : '已在魂天道场打开该局面');
      }
    } catch (e) {
      console.error('[konten-dojo] sendToDojo failed:', e);
      showToast(`导入失败：${e.message || e}`, true);
    }
  }


  function openTab(url) {
    if (window.open(url, '_blank')) return true;
    showToast('浏览器拦截了新标签页，请允许弹出窗口', true);
    return false;
  }

  function archivedEntryId(review) {
    return review?.archive_ok !== false && typeof review?.archived_id === "string" && review.archived_id.trim();
  }

  function openReview(review, seat) {
    const entryId = archivedEntryId(review);
    if (entryId) openTab(`${DOJO_URL}/?review=${encodeURIComponent(entryId)}&seat=${seat}`);
  }

  function replayActionLabel(move, side) {
    const label = move[side + "_label"] || move[side] || "";
    const a = move.actual_id ?? move.action_id, b = move.best_id;
    // Older 3.0 reports have native IDs but no origin suffix. Bit 1 is the draw flag.
    if (!Number.isInteger(a) || !Number.isInteger(b) || a < 0 || b < 0 || a >= 680 || b >= 680 ||
        a % 20 >= 8 || b % 20 >= 8 || (a ^ 2) !== b || /（[手摸]切）$/.test(label)) return label;
    return label + ((side === "actual" ? a : b) & 2 ? "（摸切）" : "（手切）");
  }

  function movesFor(player) {
    const rounds = Array.isArray(player?.rounds) && player.rounds.length
      ? player.rounds : [{ bad_moves: player?.bad_moves }];
    return rounds.flatMap(r => (Array.isArray(r.bad_moves) ? r.bad_moves : []).map(b => ({
      round_idx: b.round_idx ?? r.idx,
      ev_idx: b.ev_idx,
      label: r.label ?? b.label,
      turn: b.turn,
      actual_idx: b.actual_idx ?? null,
      actual_id: b.actual_id ?? b.action_id ?? null,
      best_id: b.best_id ?? null,
      actual: replayActionLabel(b, "actual"),
      best: replayActionLabel(b, "best"),
      best_idx: b.best_idx,
      relative_pt: b.relative_pt,
      q_loss: b.q_loss,
    })));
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
    const origin = String(label || '').match(/（[手摸]切）$/)?.[0] || '';
    const tip = label ? ` title="${escHtml(label)}"` : '';
    const chip = (kind, text) => `<span class="tile ${kind}"${tip}>${escHtml(text)}</span>`;
    if (idx == null) return chip('unknown', label || '—');
    if (idx >= 0 && idx <= 36) {
      const suit = idx < 9 ? 'm' : idx < 18 ? 'p' : idx < 27 ? 's' : idx < 34 ? 'z' : 'aka';
      return chip(suit, TILE_LABELS_37[idx] + origin);
    }
    // Replay exports encode the declaration discard as 100 + the 37-tile index.
    if (idx >= 100 && idx <= 136) return chip('reach', '立直切' + TILE_LABELS_37[idx - 100] + origin);
    if (idx === 37) return chip('reach', '立直');
    if (idx >= 38 && idx <= 42) return chip('call', formatCallPillText(idx <= 40 ? '吃' : idx === 41 ? '碰' : '杠', label));
    if (idx === 43) return chip('win', '和');
    if (idx === 44) return chip('draw', '九种');
    return chip('pass', '过');
  }

  function escHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  let uiRefs = null;
  let uiUpdateTimer = null;

  function scheduleUiUpdate() {
    if (!uiRefs || uiUpdateTimer) return;
    uiUpdateTimer = setTimeout(() => {
      uiUpdateTimer = null;
      renderUi();
    }, 100);
  }

  function getPovSeatData(rep, data) {
    if (!data || !Array.isArray(data.seats) || data.seats.length === 0) return null;
    let targetSeat = (typeof state.activeReviewSeat === 'number')
      ? state.activeReviewSeat
      : resolveSelfSeat(rep);
    if (targetSeat < 0) targetSeat = (typeof data.pov_seat === 'number') ? data.pov_seat : 0;
    const found = data.seats.find((s) => s.seat === targetSeat);
    if (found) return found;
    return data.seats[0];
  }


  const rankColors = ['#f5b95b', '#5eead4', '#9eb3aa', '#f87171'];
  function renderLuck(obj, overall, detail = false) {
    const raw = overall ? obj.overall_luck : obj.luck_score;
    const score = Number(raw);
    if (raw == null || raw === '' || !Number.isFinite(score) || (!obj.luck_version && score === 50)) return '—';
    const color = score >= 80 ? '#fde047' : score >= 62 ? '#4ade80' :
      score >= 39 ? '#cbd5e1' : score >= 21 ? '#fb923c' : '#f87171';
    const tag = escHtml(overall ? obj.overall_luck_tag : obj.luck_tag);
    const summary = escHtml([].concat(obj.luck_summary || []).join(' · '));
    if (detail) return `<div class="det-luck"><span class="luck-pill" style="color:${color};border-color:${color}44;background:${color}18">运气 ${score} ${tag}</span><span>${summary}</span></div>`;
    return `<span class="${overall ? 'ov-luck' : 'rd-luck'}" style="color:${color}" title="${summary}">${score}<small>${tag}</small></span>`;
  }

  const BRAND_LOGO_DATA_URI = 'data:image/svg+xml;utf8,%3Csvg%20xmlns%3D%22http%3A%2F%2Fwww.w3.org%2F2000%2Fsvg%22%20viewBox%3D%220%200%2026%2030%22%20fill%3D%22none%22%3E%3Cdefs%3E%3ClinearGradient%20id%3D%22b%22%20x1%3D%2213%22%20y1%3D%221%22%20x2%3D%2213%22%20y2%3D%2227%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%231c5240%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%230b241c%22%2F%3E%3C%2FlinearGradient%3E%3ClinearGradient%20id%3D%22g%22%20x1%3D%2213%22%20y1%3D%223%22%20x2%3D%2213%22%20y2%3D%2225%22%20gradientUnits%3D%22userSpaceOnUse%22%3E%3Cstop%20offset%3D%220%25%22%20stop-color%3D%22%23fff3be%22%2F%3E%3Cstop%20offset%3D%2255%25%22%20stop-color%3D%22%23f5c542%22%2F%3E%3Cstop%20offset%3D%22100%25%22%20stop-color%3D%22%23c98b18%22%2F%3E%3C%2FlinearGradient%3E%3C%2Fdefs%3E%3Crect%20x%3D%221.5%22%20y%3D%223.5%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22%239e6d12%22%2F%3E%3Crect%20x%3D%221.5%22%20y%3D%221%22%20width%3D%2223%22%20height%3D%2225.5%22%20rx%3D%225%22%20fill%3D%22url(%23b)%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%221.3%22%2F%3E%3Crect%20x%3D%224%22%20y%3D%223.5%22%20width%3D%2218%22%20height%3D%2220.5%22%20rx%3D%223%22%20stroke%3D%22%23f5c542%22%20stroke-opacity%3D%220.28%22%20stroke-width%3D%220.8%22%2F%3E%3Cpath%20d%3D%22M7.5%208.2H18.5M8.7%2013.8H17.3M6.8%2019.6H19.2M13%208.2V19.6%22%20stroke%3D%22url(%23g)%22%20stroke-width%3D%222.1%22%20stroke-linecap%3D%22round%22%20stroke-linejoin%3D%22round%22%2F%3E%3C%2Fsvg%3E';
  const BRAND_LOGO = `<img class="logo" src="${BRAND_LOGO_DATA_URI}" width="21" height="24" alt="" />`;
  function playScoreColor(v) {
    const n = Number(v);
    if (!Number.isFinite(n)) return '#e4f2ec';
    return n >= 85 ? '#f5b95b' : n >= 75 ? '#5eead4' : n >= 62 ? '#e4f2ec' : '#f87171';
  }
  function renderScoreTable(rep, rec) {
    const self = resolveSelfSeat(rep);
    return `<div class="grid labels"><span>玩家（点选看恶手）</span><span>操作分</span><span>运气分</span><span>妙手率</span><span>恶手</span></div>` +
      rec.data.seats.map(s => {
        const pt = Number.isFinite(Number(s.final_score ?? s.score)) ? ` · ${Number(s.final_score ?? s.score).toLocaleString('en-US')}` : '';
        const badCls = badCount(s) > 0 ? 'bad' : 'zero';
        return `<button class="grid player ${self === s.seat ? 'self' : ''}" data-seat="${Number(s.seat)}"
          style="--rank:${rankColors[s.rank - 1] || '#9eb3aa'}">
          <span class="name-col"><span class="name"><span class="clip">${escHtml(s.name)}</span>${self === s.seat ? '<em>本家</em>' : ''}</span><span class="rank-pt"><b>${escHtml(s.rank)}位</b>${pt}</span></span>
          <strong style="color:${playScoreColor(s.overall_play)}">${escHtml(s.overall_play)}</strong>${renderLuck(s, true)}
          <span class="rate">${escHtml(s.match_rate)}%</span><span class="${badCls}">${badCount(s)}</span></button>`;
      }).join('');
  }

  function badCount(s) {
    return Array.isArray(s.bad_moves) ? s.bad_moves.length : Number(s.bad_moves ?? movesFor(s).length);
  }

  function importableMove(move) {
    return Number.isInteger(move?.round_idx) && move.round_idx >= 0 &&
      Number.isInteger(move.ev_idx) && move.ev_idx > 0;
  }

  function renderMove(m, i, flat = false) {
    return `<div class="move">
      <span>${flat ? escHtml(m.label) : ''}<small>${escHtml(m.turn)}巡</small></span>
      <span class="actions">${renderActionPill(m.actual_idx, m.actual)} → ${renderActionPill(m.best_idx, m.best)}</span>
      <span class="loss">${Number.isFinite(m.relative_pt) ? m.relative_pt.toFixed(3)+" pt" : "请用 Satori 3.1 重评"}</span>
      <span>${importableMove(m) ? `<button data-mode="puzzle" data-index="${i}">何切</button><button data-mode="play" data-index="${i}">转全局</button>` : '—'}</span>
    </div>`;
  }

  function mistakeItems(moves) {
    return moves.filter(m => importableMove(m) && !state.excludedRounds.has(m.round_idx));
  }

  function renderRounds(rounds, moves) {
    // Advance through the flat import list even for collapsed rounds.
    let offset = 0;
    return `<div class="rd labels"><span>局</span><span>收支</span><span>操作</span><span>运气</span><span>恶手</span></div>` +
      rounds.map(r => {
        const bads = Array.isArray(r.bad_moves) ? r.bad_moves : [];
        const expanded = state.expandedRounds.has(r.idx);
        const delta = r.delta == null ? NaN : Number(r.delta);
        const points = Number.isFinite(delta) ? delta.toLocaleString('en-US', { signDisplay: 'exceptZero' }) : '—';
        const attrs = bads.length ? `data-round="${Number(r.idx)}" aria-expanded="${expanded}"` : 'disabled';
        const row = `<button class="rd rd-row" ${attrs}>
          <span class="clip" title="${escHtml(r.label)}"><span class="caret" aria-hidden="true">${bads.length ? '▸' : ''}</span>${escHtml(r.label)}</span>
          <span class="${delta > 0 ? 'delta-pos' : delta < 0 ? 'delta-neg' : 'muted'}">${points}</span>
          <strong style="color:${playScoreColor(r.play_score)}">${escHtml(r.play_score ?? '—')}</strong>
          ${renderLuck(r, false)}
          <span class="${bads.length ? 'bad' : 'muted'}">${bads.length ? `${bads.length}恶手` : '—'}</span>
        </button>`;
        if (!bads.length) return row;
        const details = bads.map((_, i) => renderMove(moves[offset + i], offset + i)).join('');
        const check = bads.some((_, i) => importableMove(moves[offset + i]))
          ? `<input type="checkbox" data-pick="${Number(r.idx)}" aria-label="选择${escHtml(r.label)}错题" title="勾选以包含在错题集导入中"${!state.excludedRounds.has(r.idx) ? ' checked' : ''}>` : '';
        offset += bads.length;
        return `<div class="round">${check}${row}<div class="rd-bads"${expanded ? '' : ' hidden'}>${details}</div></div>`;
      }).join('');
  }

  function renderDetail(review, player, moves) {
    const tabs = review.seats.map(s => `<button data-seat="${Number(s.seat)}" aria-pressed="${s.seat === player.seat}"
      style="--rank:${rankColors[s.rank - 1] || '#9eb3aa'}" title="${escHtml(s.name)} (${badCount(s)}恶手)">
      <span class="clip">${escHtml(s.rank)}位 ${escHtml(s.name)}</span></button>`).join('');
    const score = player.final_score ?? player.score;
    const subParts = [];
    if (score != null) subParts.push(`终局 ${Number(score).toLocaleString('en-US')}`);
    if (player.match_rate != null) subParts.push(`妙手率 ${escHtml(player.match_rate)}%`);
    const stats = [];
    if (player.decisions != null) stats.push(`决策数 ${escHtml(player.decisions)}`);
    const skipped = player.unscored_decisions ?? player.unscored?.length;
    if (skipped > 0) stats.push(`未计入步数 ${escHtml(skipped)}`);
    const bonus = player.macro_bonus;
    if (player.macro_tag || bonus != null) {
      const value = Number.isFinite(bonus) ? `${bonus > 0 ? '+' : ''}${bonus}` : '';
      stats.push(`宏观评价 ${escHtml(player.macro_tag || '')} ${value}`);
    }
    const luck = renderLuck(player, true, true);
    const badCnt = badCount(player);
    const rColor = rankColors[player.rank - 1] || '#9eb3aa';
    const breakdown = Array.isArray(player.rounds) && player.rounds.length
      ? renderRounds(player.rounds, moves)
      : moves.length ? `<div class="move labels"><span>局巡</span><span>实打 → 首选</span><span>顺位分差</span><span>练习</span></div>` +
        moves.map((m, i) => renderMove(m, i, true)).join('')
      : `<p>${badCnt ? '暂无恶手明细' : '本场没有恶手'}</p>`;
    return `<div class="det-nav"><button class="det-back" data-act="back">← 四家</button><div class="tabs">${tabs}</div></div>
      <div class="det-hero" style="--rank:${rColor}">
        <div class="det-hero-top">
          <div class="det-who">
            <span class="det-rk">${escHtml(player.rank)}</span>
            <div class="det-meta"><strong class="clip" title="${escHtml(player.name)}">${escHtml(player.name)}</strong>
              ${subParts.length ? `<span class="det-sub">${subParts.join(' · ')}</span>` : ''}</div>
          </div>
          <div class="det-kpis">
            <div class="det-kpi"><span class="k">操作分</span><b style="color:${playScoreColor(player.overall_play)}">${escHtml(player.overall_play ?? '—')}</b></div>
            <div class="det-kpi"><span class="k">恶手</span><b class="${badCnt > 0 ? 'bad' : 'zero'}">${badCnt}</b></div>
          </div>
        </div>
        ${stats.length ? `<div class="det-sub">${stats.join(' · ')}</div>` : ''}
        ${luck === '—' ? '' : luck}
      </div>${breakdown}`;
  }

  function statusText(rep, rec) {
    if (!rep) return '等待打开牌谱';
    if (rec?.loading) return rec.data ? '重评中…' : '评分中…';
    if (state.dojoOnline === false) return '已读取牌谱 · 道场离线';
    return state.dojoOnline ? '本地在线' : '已读取牌谱';
  }

  function replayOptionLabel(r) {
    const review = state.aiScores.get(r?.uuid)?.data;
    const selfSeat = resolveSelfSeat(r);
    const revSeat = review?.seats?.find(s => s.seat === selfSeat) || review?.seats?.[0];
    const headRes = (r?.head?.finalResults || []).find(p => p.seat === selfSeat) || r?.head?.finalResults?.[0];
    const rank = revSeat?.rank ?? headRes?.rank;
    const score = revSeat?.final_score ?? revSeat?.score ?? headRes?.partPoint1;
    const room = (String(r?.head?.roomName ?? '').trim() || String(review?.room ?? '').trim())
      .replace(/之间·半庄$/, '半').replace(/之间·东风$/, '东').replace(/·半庄$/, '半').replace(/·东风$/, '东');
    const time = String(r?.head?.startTimeText || '').replace(/^\d{4}-/, '');
    const parts = [];
    const points = score != null && String(score).trim() && Number.isFinite(Number(score))
      ? Number(score).toLocaleString('en-US') : '';
    if (rank || points) parts.push([rank ? `${rank}位` : '', points].filter(Boolean).join(' '));
    if (revSeat?.overall_play != null) parts.push(`${revSeat.overall_play}分`);
    if (room) parts.push(room);
    if (time) parts.push(time);
    return parts.join(' · ') || r?.uuid || '';
  }

  function renderUi() {
    if (!uiRefs) return;
    const { host, pill, panel, status, upd, meta, main } = uiRefs;
    const rep = state.replays.get(state.activeReplayUuid);
    const rec = state.aiScores.get(rep?.uuid);
    const review = rec?.data;
    const player = getPovSeatData(rep, review);
    const moves = movesFor(player);
    const label = statusText(rep, rec);
    const inDetail = Boolean(player && state.activeReviewSeat !== null);
    host.style.setProperty('--dot', rec?.loading ? '#f5b95b' : state.dojoOnline === false ? '#f87171' : state.dojoOnline ? '#5eead4' : '#9eb3aa');
    host.dataset.loading = String(!!rec?.loading);
    pill.hidden = state.uiExpanded;
    panel.hidden = !state.uiExpanded;
    pill.title = `展开魂天道场·雀魂助手 · ${label}${player ? `（操作分 ${player.overall_play}）` : ''}`;
    status.textContent = label;
    const hasUpdate = Boolean(state.dojoOnline && !state.updateDismissed && isNewerVersion(state.serverScriptVersion, VERSION));
    upd.hidden = !hasUpdate;
    if (hasUpdate) {
      upd.innerHTML = `<span class="upd-txt">发现新版 v${escHtml(state.serverScriptVersion)}</span>` +
        `<button data-act="update" class="upd-btn">本地一键更新</button>` +
        `<button data-act="dismiss-update" class="ic-btn upd-x" title="暂不提示" aria-label="暂不提示">×</button>`;
    }
    const multi = state.replays.size > 1;
    meta.hidden = inDetail && !multi;
    const menu = multi ? `<select aria-label="切换牌谱">${Array.from(state.replays.values()).reverse().map(r =>
      `<option value="${escHtml(r.uuid)}" ${r === rep ? 'selected' : ''}>${escHtml(replayOptionLabel(r))}</option>`).join('')}</select>` : '';
    meta.innerHTML = `${multi ? menu : `<span class="clip">${escHtml(rep?.head?.roomName || review?.room || (state.pbRoot ? '牌谱监听就绪' : '正在连接雀魂…'))}</span>`}<span class="end">${SATORI_DISPLAY_NAME}</span>`;
    const message = rec?.loading ? '正在计算四家评分…' : rec?.error || '请打开已结束的雀魂四麻回放';
    const notices = [];
    if (state.serverModelTag && state.serverModelTag !== SATORI_MODEL_TAG) {
      notices.push(`模型不匹配：道场使用 ${escHtml(state.serverModelTag)}，请启动支持 ${SATORI_DISPLAY_NAME} 的魂天道场`);
    }
    if (state.droppedFrames) notices.push('抓谱缓冲溢出，请重新打开回放');
    if (state.captureError) notices.push(escHtml(state.captureError));
    if (review && !archivedEntryId(review)) {
      notices.push(`评分已完成，但牌谱归档失败${review.archive_error ? '：' + escHtml(review.archive_error) : ''}
        <br>可用「导出 JSON」在本地备份 <button data-act="archive" ${rec.loading ? 'disabled' : ''}>重新归档</button>`);
    }
    main.innerHTML = notices.map(msg => `<div class="notice" role="alert">${msg}</div>`).join('') +
      (!player ? `<p>${escHtml(message)}</p>` : state.activeReviewSeat === null ? renderScoreTable(rep, rec) : renderDetail(review, player, moves));
    renderSettings();
    renderFooter(rep, review, player, moves);
    applyPanelSize(panel);
    placePanel();
  }

  function renderFooter(rep, review, player, moves) {
    const { footer } = uiRefs;
    const count = mistakeItems(moves).length;
    footer.innerHTML = `<button data-act="mistakes" class="amber" ${count ? '' : 'disabled'}>错题集（${count}）</button>
      <button data-act="export" ${rep ? '' : 'disabled'}>导出 JSON</button>
      <button data-act="menu" class="end tri-btn" aria-expanded="${settingsOpen}" title="面板设置" aria-label="面板设置">${settingsOpen ? '▴' : '▾'}</button>
      <button data-act="open" class="primary" ${player && archivedEntryId(review) ? '' : 'disabled'}>在道场打开</button>`;
  }

  function renderSettings() {
    uiRefs.menu.hidden = !settingsOpen;
    if (settingsOpen) {
      uiRefs.menu.innerHTML = `<span class="m-lbl">不透明度</span>` +
        [95, 85, 70].map(pct => `<button data-opacity="${pct}" aria-pressed="${panelOpacity === pct}">${pct}%</button>`).join('') +
        `<button data-act="reset" class="end">重置位置与尺寸</button>`;
    }
  }

  let position = loadPanelPos() || { right: 18, top: 80 };
  let panelSize = loadPanelSize();
  let panelOpacity = loadPanelOpacity();
  let settingsOpen = false;
  function activeHeightKey() {
    return state.activeReviewSeat === null ? 'overviewHeight' : 'detailHeight';
  }
  const maxPanelWidth = () => Math.max(0, Math.min(900, window.innerWidth - 12));
  const maxPanelHeight = () => Math.min(1400, Math.floor(window.innerHeight * 0.92));
  function applyPanelSize(panel) {
    const h = panelSize[activeHeightKey()];
    panel.style.width = panelSize.width ? `${Math.min(panelSize.width, maxPanelWidth())}px` : '';
    panel.style.height = h ? `${Math.min(h, maxPanelHeight())}px` : '';
  }
  function placePanel() {
    const { host } = uiRefs;
    host.style.right = `${Math.max(0, Math.min(position.right, window.innerWidth - host.offsetWidth))}px`;
    host.style.top = `${Math.max(0, Math.min(position.top, window.innerHeight - host.offsetHeight))}px`;
  }

  // Only one pointer may move or resize the panel at a time.
  let gesture = null;
  function capturePointer(el, id, finish) {
    el.setPointerCapture(id);
    gesture = { el, id, finish };
  }
  function endGesture(e) {
    if (!gesture || (e && (gesture.id !== e.pointerId || gesture.el !== this))) return;
    const { el, id, finish } = gesture;
    gesture = null;
    if (el.hasPointerCapture(id)) el.releasePointerCapture?.(id);
    finish();
  }
  window.addEventListener('blur', () => endGesture());

  function bindResizeHandles(panel) {
    let start = null;
    for (const handle of panel.querySelectorAll('.rsz')) {
      handle.onpointerdown = e => {
        if (gesture || e.button !== 0) return;
        e.stopPropagation();
        const rect = uiRefs.host.getBoundingClientRect();
        capturePointer(handle, e.pointerId, () => {
          start = null;
          savePanelSize(panelSize);
          savePanelPos(position.right, position.top);
        });
        start = {
          pointerId: e.pointerId, x: e.clientX, y: e.clientY,
          w: rect.width, h: rect.height,
          right: window.innerWidth - rect.right, top: rect.top, dir: handle.dataset.dir,
        };
      };
      handle.onpointermove = e => {
        if (!start || start.pointerId !== e.pointerId || !handle.hasPointerCapture(e.pointerId)) return;
        const dx = e.clientX - start.x, dy = e.clientY - start.y, d = start.dir;
        const maxW = maxPanelWidth();
        const maxH = maxPanelHeight();
        if (d.includes('e')) {
          const w = Math.round(Math.max(360, Math.min(maxW, start.w + dx)));
          panelSize.width = w;
          position.right = Math.max(0, start.right - (w - start.w));
        } else if (d.includes('w')) {
          panelSize.width = Math.round(Math.max(360, Math.min(maxW, start.w - dx)));
        }
        const hKey = activeHeightKey();
        if (d.includes('s')) {
          panelSize[hKey] = Math.round(Math.max(260, Math.min(maxH, start.h + dy)));
        } else if (d.includes('n')) {
          const h = Math.round(Math.max(260, Math.min(maxH, start.h - dy)));
          panelSize[hKey] = h;
          position.top = Math.max(0, start.top - (h - start.h));
        }
        applyPanelSize(panel);
        placePanel();
      };
      handle.onpointerup = handle.onpointercancel = handle.onlostpointercapture = endGesture;
    }
  }

  function bindDrag(el, pill = false) {
    let start, moved;
    el.onpointerdown = e => {
      if (gesture || e.button !== 0 || (!pill && e.target.closest('button'))) return;
      const rect = uiRefs.host.getBoundingClientRect();
      start = { pointerId: e.pointerId, x: e.clientX, y: e.clientY, right: window.innerWidth - rect.right, top: rect.top };
      moved = false;
      capturePointer(el, e.pointerId, finishDrag);
    };
    el.onpointermove = e => {
      if (!start || start.pointerId !== e.pointerId || !el.hasPointerCapture(e.pointerId)) return;
      const dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!moved && Math.hypot(dx, dy) < 4) return;
      moved = true;
      position = { right: start.right - dx, top: start.top + dy };
      placePanel();
    };
    el.onpointerup = el.onpointercancel = el.onlostpointercapture = endGesture;
    function finishDrag() {
      start = null;
      if (moved) {
        const { style } = uiRefs.host;
        position = { right: parseFloat(style.right), top: parseFloat(style.top) };
        savePanelPos(position.right, position.top);
      }
    }
    if (pill) el.onclick = e => {
      if (moved && e.detail) return;
      state.uiExpanded = true;
      renderUi();
    };
  }

  function handleClick(e) {
    const button = e.target.closest('button');
    if (!button || button.disabled) return;
    const { act, seat, mode, index, round, opacity } = button.dataset;
    const rep = state.replays.get(state.activeReplayUuid);
    const review = state.aiScores.get(rep?.uuid)?.data;
    const player = getPovSeatData(rep, review);
    if (opacity !== undefined) {
      panelOpacity = Number(opacity);
      savePanelOpacity(panelOpacity);
      uiRefs.host.style.setProperty('--bg-alpha', String(panelOpacity / 100));
      renderSettings();
      return;
    }
    if (act === 'menu') {
      settingsOpen = !settingsOpen;
      renderSettings();
      button.setAttribute('aria-expanded', String(settingsOpen));
      button.textContent = settingsOpen ? '▴' : '▾';
      placePanel();
      return;
    }
    if (act === 'reset') {
      clearPanelPos();
      clearPanelSize();
      position = { right: 18, top: 80 };
      panelSize = { width: null, overviewHeight: null, detailHeight: null };
      applyPanelSize(uiRefs.panel);
      settingsOpen = false;
      renderUi();
      showToast('浮窗位置与尺寸已重置');
      return;
    }
    if (round !== undefined) {
      const idx = Number(round);
      const expand = !state.expandedRounds.has(idx);
      if (expand) state.expandedRounds.add(idx);
      else state.expandedRounds.delete(idx);
      // Keep the focused button in place so its caret can animate.
      button.setAttribute('aria-expanded', String(expand));
      button.nextElementSibling.hidden = !expand;
      placePanel();
      return;
    }
    if (seat !== undefined) {
      if (state.activeReviewSeat === Number(seat)) return;
      state.activeReviewSeat = Number(seat);
      state.excludedRounds.clear();
      state.expandedRounds.clear();
      const rounds = getPovSeatData(rep, review)?.rounds;
      const first = Array.isArray(rounds) && rounds.find(r => r.bad_moves?.length);
      if (first) state.expandedRounds.add(first.idx);
      uiRefs.main.scrollTop = 0;
    } else if (act === 'back') {
      state.activeReviewSeat = null;
      state.excludedRounds.clear();
    } else if (act === 'collapse') state.uiExpanded = false;
    else if (act === 'update') return openTab(`${DOJO_URL}/konten-dojo.user.js`);
    else if (act === 'dismiss-update') state.updateDismissed = true;
    else if (act === 'archive') {
      if (rep && review && !archivedEntryId(review)) return requestDojoAllSeats(rep);
      return;
    } else if (act === 'refresh') {
      state.captureError = '';
      if (state.dojoOnline === false) probeDojoHealth();
      if (!state.pbRoot) discoverAndLoadProto();
      if (rep) {
        const pending = requestDojoAllSeats(rep);
        renderUi();
        return pending;
      }
    } else if (act === 'export') {
      if (!rep) return;
      return downloadBlob(replayFileName(rep), JSON.stringify(rep, null, 2));
    } else if (act === 'open') {
      if (!rep || !review || !player) return;
      return openReview(review, player.seat);
    } else if (mode || act === 'mistakes') {
      if (!rep || !review || !player) return;
      const moves = movesFor(player);
      const items = mode ? [moves[index]].filter(importableMove) : mistakeItems(moves);
      return sendToDojo(rep, review, player, mode || 'mistakes', items);
    }
    renderUi();
  }

  function mountUi() {
    const host = document.createElement('div');
    host.style.cssText = 'all:initial;position:fixed;z-index:2147483647;width:max-content';
    host.style.setProperty('--bg-alpha', String(panelOpacity / 100));
    const root = host.attachShadow({ mode: 'closed' });
    root.innerHTML = `<style>
      * { box-sizing:border-box }
      [hidden] { display:none !important }
      section,#pill,#toast { background:rgba(14, 28, 23, var(--bg-alpha, 0.98));
        border:1px solid rgba(94, 234, 212, 0.24); border-radius:12px;
        box-shadow:0 18px 46px rgba(0, 0, 0, 0.72), inset 0 1px 0 rgba(94, 234, 212, 0.16);
        color:#f2faf6; font:14px/1.55 "Microsoft YaHei","Segoe UI",sans-serif; font-variant-numeric:tabular-nums;
        -webkit-font-smoothing:auto; text-rendering:optimizeLegibility }
      section { position:relative; width:min(432px,96vw); max-height:92vh; display:flex; flex-direction:column; overflow:hidden }
      .rsz { position:absolute; z-index:4; touch-action:none }
      .rsz-n,.rsz-s { left:10px; right:10px; height:7px; cursor:ns-resize }
      .rsz-n { top:0 } .rsz-s { bottom:0 }
      .rsz-e,.rsz-w { top:10px; bottom:10px; width:7px; cursor:ew-resize }
      .rsz-e { right:0 } .rsz-w { left:0 }
      .rsz-ne,.rsz-nw,.rsz-se,.rsz-sw { width:11px; height:11px }
      .rsz-ne { top:0; right:0; cursor:nesw-resize } .rsz-nw { top:0; left:0; cursor:nwse-resize }
      .rsz-se { bottom:0; right:0; cursor:nwse-resize } .rsz-sw { bottom:0; left:0; cursor:nesw-resize }
      button,.move,select { transition:background-color 0.15s ease, color 0.15s ease, border-color 0.15s ease,
        transform 0.15s ease, box-shadow 0.15s ease, opacity 0.16s ease }
      :focus-visible { outline:2px solid #5eead4; outline-offset:-2px }
      ::-webkit-scrollbar { width:5px; height:5px }
      ::-webkit-scrollbar-thumb { background:rgba(94,234,212,.24); border-radius:9px }
      ::-webkit-scrollbar-thumb:hover { background:rgba(94,234,212,.42) }
      header,#pill { cursor:grab; touch-action:none; user-select:none }
      header:active,#pill:active { cursor:grabbing }
      header,footer,.line,#pill,.name { display:flex; align-items:center; gap:6px; white-space:nowrap }
      header,footer,.line { padding:9px 12px }
      header,footer { flex-wrap:wrap }
      header { border-bottom:1px solid #ffffff12 }
      footer { border-top:1px solid #ffffff12 }
      .end { margin-left:auto }
      .clip { min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }
      #pill { border-radius:11px; padding:7px 8px; gap:0; justify-content:center }
      #pill:hover { transform:translateY(-1px); box-shadow:0 10px 28px rgba(0,0,0,0.65), 0 0 0 1px rgba(245,197,66,0.5) }
      .logo { display:block; flex:none; pointer-events:none }
      .brand-title { color:#f6d983; font-size:15px; font-weight:700; letter-spacing:.2px }
      .brand-ver { color:#a8c2b7; font-size:12px; font-weight:500 }
      em,button:hover:enabled,button[aria-pressed=true] { color:#5eead4 }
      i { width:7px; height:7px; border-radius:50%; background:var(--dot); box-shadow:0 0 7px var(--dot); flex:none }
      :host([data-loading="true"]) i { animation:kdPulse 1.35s ease-in-out infinite }
      @keyframes kdPulse { 50% { opacity:.52; transform:scale(.8) } }
      #status,#meta,small,p { color:#b2cbc0; font-size:12.5px }
      #meta { gap:10px; padding:8px 14px; background:rgba(255,255,255,.025); border-bottom:1px solid rgba(255,255,255,.07) }
      #meta .end { color:#e6f4ee; font-weight:600 }
      select,button { border:0; background:transparent; color:#d2e6dd; font:inherit; cursor:pointer; border-radius:6px; padding:4px 7px }
      select { min-width:0; flex:1; max-width:340px; background:#142821; border:1px solid rgba(255,255,255,.14); color:#eff8f4; padding:4px 8px; font-size:13px }
      select option { background:#11221c; color:#eff8f4 }
      button:enabled:hover,.move:hover { background-color:rgba(94,234,212,0.10) }
      footer button:not(.primary):enabled:hover { background:transparent; transform:translateY(-1px) }
      footer .amber:enabled:hover { color:#ffd38c }
      button:disabled { opacity:.45; cursor:default }
      .amber { color:#f6c465 }
      button.primary { background:linear-gradient(135deg,#5eead4,#34d399); color:#051e16; padding:7px 15px; font-weight:700; font-size:14px; border-radius:7px }
      button.primary:hover:enabled { color:#051e16; transform:translateY(-1px); box-shadow:0 4px 14px rgba(52,211,153,0.35) }
      main { flex:1 1 auto; min-height:0; overflow:auto; max-height:none; margin-right:11px; padding:0 1px 10px 12px; overscroll-behavior:contain }
      p { padding:18px; text-align:center }
      .grid,.move,.rd { display:grid; align-items:center; text-align:center; width:100%; min-width:368px; padding:8px 0; font-size:13.5px }
      .grid { grid-template-columns: 1fr 56px 56px 56px 48px }
      .grid>:first-child { text-align:left; padding-left:12px }
      .player,.move,.rd-row { border-top:1px solid rgba(255,255,255,.07); color:#f2faf6 }
      .player { position:relative; min-height:54px; font-size:14.5px }
      .player strong { font-size:16px }
      .player::before { content:""; position:absolute; inset:9px auto 9px 0; width:3px; background:var(--rank); border-radius:2px }
      .name-col { display:flex; flex-direction:column; gap:2px; min-width:0 }
      .rank-pt { font-size:12.5px; color:#b2cbc0 }
      .rank-pt b { color:var(--rank); font-weight:700 }
      .player.self { background-image:linear-gradient(90deg, rgba(94,234,212,0.11), rgba(94,234,212,0.03)) }
      .player:enabled:hover,.rd-row:enabled:hover { color:#ffffff }
      .muted { color:#89a59a }
      .delta-pos { color:#86efac; font-weight:600 }
      .delta-neg { color:#fca5a5; font-weight:600 }
      em { font:700 11px "Microsoft YaHei",sans-serif; color:#5eead4; background:rgba(94,234,212,.16); padding:2px 6px; border-radius:10px; flex:none }
      .bad { color:#ff8080; font-weight:700 }
      .zero { color:#4ade80; font-weight:700 }
      .rate { color:#e8f5ef; font-weight:600 }
      small { display:block; font-size:11.5px; color:inherit; opacity:.9 }
      .rd-luck { white-space:nowrap; font-weight:600; font-size:13.5px }
      .rd-luck small { display:inline; margin-left:4px; font-size:12px; font-weight:500; opacity:.88 }
      .det-nav { display:flex; align-items:center; gap:5px; padding:8px 0 7px; border-bottom:1px solid rgba(255,255,255,.07) }
      .det-back { background:rgba(94,234,212,.11); color:#5eead4; font-size:12.5px; font-weight:600; padding:4px 8px; border-radius:6px; flex:none }
      .det-back:hover:enabled { background:rgba(94,234,212,.2) }
      .tabs { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:3px; flex:1; min-width:0 }
      .tabs button { display:flex; align-items:center; justify-content:center; padding:4px 4px;
        font-size:12px; color:#a4beb3; border-radius:5px }
      .tabs button[aria-pressed=true] { background:color-mix(in srgb, var(--rank) 18%, transparent); color:var(--rank); font-weight:700 }
      .det-hero { margin:9px 0 6px; padding:10px 12px; border-radius:9px;
        background:linear-gradient(135deg, color-mix(in srgb, var(--rank) 11%, transparent), rgba(94,234,212,.03));
        border:1px solid color-mix(in srgb, var(--rank) 28%, transparent) }
      .det-hero-top { display:flex; align-items:center; justify-content:space-between; gap:10px }
      .det-who { display:flex; align-items:center; gap:9px; min-width:0 }
      .det-rk { width:30px; height:30px; border-radius:7px; flex:none; display:grid; place-items:center;
        font-size:15px; font-weight:800; color:var(--rank);
        background:color-mix(in srgb, var(--rank) 18%, transparent); border:1px solid color-mix(in srgb, var(--rank) 45%, transparent) }
      .det-meta { display:flex; flex-direction:column; min-width:0 }
      .det-meta strong { font-size:14.5px; font-weight:700; color:#fff; line-height:1.25 }
      .det-sub { font-size:12px; color:#b6cfc4 }
      .notice { margin:6px 0; padding:6px 9px; background:#f5b95b12; color:#ffd28c; font-size:12px; border-radius:6px; overflow-wrap:anywhere }
      .notice button { color:#5eead4; padding:2px 6px }
      .round { position:relative }
      .round input {
        appearance:none; -webkit-appearance:none;
        position:absolute; left:5px; top:14px; z-index:2; width:14px; height:14px; margin:0;
        border-radius:4px; border:1.3px solid rgba(154,206,184,.36);
        background:rgba(6,20,16,.72); cursor:pointer;
        transition:border-color .14s, background-color .14s;
      }
      .round input:hover { border-color:rgba(94,234,212,.7) }
      .round input:checked {
        border-color:#5eead4; background:#5eead4;
        background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 12 12' fill='none'%3E%3Cpath d='M2.5 6.3 5 8.8 9.6 3.5' stroke='%23062019' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E");
        background-repeat:no-repeat; background-position:center; background-size:10px;
      }
      .round:has(input:not(:checked)) .rd-row { opacity:.62 }
      .round .rd-row>:first-child { padding-left:23px }
      .det-kpis { display:flex; gap:12px; flex:none; text-align:right }
      .det-kpi { display:flex; flex-direction:column }
      .det-kpi .k { font-size:10.5px; color:#9bb6ab }
      .det-kpi b { font-size:16px; font-weight:800; line-height:1.2 }
      .det-luck { margin-top:8px; padding-top:7px; border-top:1px solid rgba(255,255,255,.08);
        font-size:12px; color:#bed6cc; display:flex; align-items:center; gap:6px; flex-wrap:wrap }
      .luck-pill { font-size:11.5px; font-weight:700; padding:1px 7px; border-radius:5px; border:1px solid; flex:none }
      .labels { font-size:12.5px; color:#b2cbc0; font-weight:500 }
      .rd { grid-template-columns:1fr 68px 46px 76px 52px }
      .rd>:first-child { text-align:left; padding-left:6px }
      .rd.labels>:first-child { padding-left:22px }
      .rd-row { min-height:42px; padding-block:6px }
      .rd-row strong { font-size:14.5px }
      :where(.round):nth-child(even) .rd-row { background-color:rgba(255,255,255,.028) }
      .rd-row:disabled { opacity:1 }
      .rd-row[aria-expanded=true] { background-color:rgba(94,234,212,.12); border-radius:6px 6px 0 0 }
      .caret { display:inline-block; width:18px; text-align:center; color:#5eead4; transition:transform .16s ease }
      [aria-expanded=true] .caret { transform:rotate(90deg) }
      .rd-bads { background:#091310; border-left:2px solid rgba(94,234,212,.65); border-bottom:1px solid rgba(94,234,212,.20);
        border-radius:0 0 6px 6px; margin-bottom:5px; padding:3px 6px }
      .move { grid-template-columns:62px minmax(0,1fr) 78px 104px; font-size:13px }
      .rd-bads .move { grid-template-columns:44px minmax(0,1fr) 78px 104px }
      .move small { font-size:13px; color:#cfe3da }
      .actions { color:#a8c2b7; font-size:13.5px }
      .tile { display:inline-block; padding:2px 6px; border-radius:5px; font-weight:700; font-size:13.5px; max-width:100%;
        overflow-wrap:anywhere; background:#ffffff14; color:#f2faf6 }
      .tile.m { color:#fcd34d; background:rgba(251,191,36,0.16) }
      .tile.p { color:#7dd3fc; background:rgba(96,165,250,0.16) }
      .tile.s { color:#6ee7b7; background:rgba(74,222,128,0.16) }
      .tile.z { color:#d8b4fe; background:rgba(192,132,252,0.16) }
      .tile.aka { color:#fca5a5; background:rgba(248,113,113,0.22) }
      .tile.reach,.tile.win { color:#fde047; background:#f5b92f28; box-shadow:inset 0 0 0 1px #f5c54248 }
      .tile.call { color:#5eead4; background:#14b8a628 }
      .tile.pass { color:#bfd4cb }
      .move button { padding:4px 7px; font-size:13px; font-weight:600; border:1px solid; border-radius:5px }
      .move button[data-mode=puzzle] { color:#f5b95b; border-color:#f5b95b55 }
      .move button[data-mode=puzzle]:hover { background-color:#f5b95b18 }
      .move button[data-mode=play] { color:#5eead4; border-color:#5eead455; margin-left:4px }
      .move button:enabled:hover { border-color:currentColor; transform:translateY(-1px) }
      .loss { font-variant-numeric:tabular-nums; font-size:12px; color:#f87171; font-weight:600 }
      .ic-btn { font-size:16px; line-height:1; padding:3px 6px; color:#b2cbc0 }
      .tri-btn { font-size:13px; padding:5px 7px; color:#9eb8ad }
      .tri-btn[aria-expanded=true] { color:#5eead4; background:rgba(94,234,212,.12) }
      #upd { display:flex; align-items:center; gap:8px; padding:6px 12px; font-size:12.5px;
        background:rgba(245,185,91,.10); border-bottom:1px solid rgba(245,185,91,.22); color:#f8d99a }
      #upd .upd-txt { font-weight:600 }
      #upd .upd-btn { margin-left:auto; padding:3px 9px; font-size:12px; font-weight:700; border-radius:5px;
        color:#062019; background:#5eead4; border:0 }
      #upd .upd-btn:hover { background:#7ef3e0 }
      #upd .upd-x { font-size:15px; padding:1px 4px; color:#d4b986 }
      #menu { display:flex; align-items:center; gap:5px; padding:7px 12px; border-top:1px solid rgba(255,255,255,.07);
        background:rgba(6,14,11,.78); font-size:12.5px }
      #menu .m-lbl { color:#94b0a4; margin-right:2px }
      #menu button { padding:3px 7px; font-size:12px }
      #toast { position:absolute; right:0; bottom:0; padding:9px 14px; max-width:90vw; width:max-content;
        pointer-events:none; border-color:#34d39980; color:#86efac; opacity:0; transform:translateY(6px);
        transition:opacity .16s ease, transform .18s ease; overflow-wrap:anywhere }
      #toast.err { border-color:#f8717180; color:#fca5a5 }
      #toast.show { opacity:1; transform:translateY(0) }
      @media (prefers-reduced-motion:reduce) { * { transition:none !important; animation:none !important } }
    </style>
    <button id="pill" aria-label="展开魂天道场"></button>
    <section hidden>
      <header>${BRAND_LOGO}<strong class="brand-title">魂天道场·雀魂助手</strong><span class="brand-ver">${VERSION}</span><i class="end"></i><span id="status"></span>
        <button class="ic-btn" data-act="refresh" title="刷新评分" aria-label="刷新评分">↻</button><button class="ic-btn" data-act="collapse" title="收起浮窗" aria-label="收起浮窗">−</button></header>
      <div id="upd" hidden></div><div class="line" id="meta"></div><main></main><div id="menu" hidden></div><footer></footer>
      ${['n','s','e','w','ne','nw','se','sw'].map(d => `<b class="rsz rsz-${d}" data-dir="${d}"></b>`).join('')}
    </section><div id="toast" role="status"></div>`;
    const find = selector => root.querySelector(selector);
    const panel = find('section'), pill = find('#pill');
    pill.innerHTML = BRAND_LOGO;
    uiRefs = { host, panel, pill, toast: find('#toast'), main: find('main'),
      menu: find('#menu'), footer: find('footer'), status: find('#status'), upd: find('#upd'), meta: find('#meta') };
    bindDrag(find('header'));
    bindDrag(pill, true);
    bindResizeHandles(panel);
    panel.onclick = handleClick;
    panel.onchange = e => {
      const { pick } = e.target.dataset || {};
      if (pick !== undefined) {
        if (e.target.checked) state.excludedRounds.delete(Number(pick));
        else state.excludedRounds.add(Number(pick));
        const rep = state.replays.get(state.activeReplayUuid);
        const review = state.aiScores.get(rep?.uuid)?.data;
        const player = getPovSeatData(rep, review);
        renderFooter(rep, review, player, movesFor(player));
        return;
      }
      state.excludedRounds.clear();
      ++captureRevision;
      state.activeReplayUuid = e.target.value;
      state.activeReviewSeat = null;
      state.captureError = '';
      renderUi();
    };
    window.addEventListener('resize', () => {
      applyPanelSize(panel);
      placePanel();
    });
    (document.body || document.documentElement).appendChild(host);
    renderUi();
    probeDojoHealth();
  }

  function ensureMounted() {
    const parent = document.body || document.documentElement;
    if (!parent) return false;
    if (!uiRefs) {
      mountUi();
    } else if (!document.contains(uiRefs.host)) {
      parent.appendChild(uiRefs.host);
    }
    return document.contains(uiRefs.host);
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
      discoverAndLoadProto();
    }
  }, 6000);
})();
