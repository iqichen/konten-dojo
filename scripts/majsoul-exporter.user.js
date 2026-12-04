// ==UserScript==
// @name         魂天道场 · 雀魂牌谱 AI 伴侣 (Konten-Dojo Companion)
// @namespace    https://github.com/iqichen/konten-dojo
// @version      2.1.0
// @description  纯被动捕获已结束雀魂牌谱，直连本地「魂天道场 (127.0.0.1:8765)」自动展示四家 Mortal-S42 操作分与过程运气分并下载高清复盘长图；支持导出雀魂完整牌谱 JSON。仅限历史牌谱复盘，绝不介入实时对局。
// @author       iqichen / konten-dojo
// @match        https://game.maj-soul.com/*
// @match        https://game.maj-soul.net/*
// @match        https://game.mahjongsoul.com/*
// @match        https://mahjongsoul.game.yo-star.com/*
// @require      https://cdn.jsdelivr.net/npm/protobufjs@7.4.0/dist/protobuf.min.js
// @grant        unsafeWindow
// @grant        GM_xmlhttpRequest
// @connect      *
// @run-at       document-start
// ==/UserScript==

(function () {
  'use strict';

  const PAGE_WIN = typeof unsafeWindow !== 'undefined' ? unsafeWindow : window;
  const VERSION = '2.1.0';
  const DOJO_URL = 'http://127.0.0.1:8765';
  const MAX_RAW_QUEUE = 120;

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
    expandedUuids: new Set(), // expanded replay card uuids (latest 2 auto-expanded)
    dojoOffline: false,       // stop auto-retrying when local server is offline
    uiMounted: false,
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

  function toUint8Array(data) {
    if (!data) return null;
    if (data instanceof Uint8Array) return data;
    if (data instanceof ArrayBuffer) return new Uint8Array(data);
    if (ArrayBuffer.isView(data)) {
      return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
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
      1: '铜之间·东风', 2: '铜之间·半庄',
      4: '银之间·东风', 5: '银之间·半庄',
      7: '金之间·东风', 8: '金之间·半庄',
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
  function loadLiqiJson(jsonObj, sourceLabel) {
    if (!jsonObj || typeof jsonObj !== 'object' || !jsonObj.nested) return false;
    try {
      const root = protobuf.Root.fromJSON(jsonObj);
      // Sanity check that core wrapper exists
      root.lookupType('lq.Wrapper');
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
    if (rawData instanceof Blob) {
      rawData.arrayBuffer().then((buf) => handleBinaryFrame(direction, new Uint8Array(buf))).catch(() => {});
      return;
    }
    const bytes = toUint8Array(rawData);
    if (bytes && bytes.length >= 3) {
      // Copy so reused buffers cannot mutate queued frames
      handleBinaryFrame(direction, bytes.slice());
    }
  }

  function handleBinaryFrame(direction, bytes) {
    if (!state.pbRoot) {
      // Buffer frames until liqi.json arrives
      if (state.rawQueue.length < MAX_RAW_QUEUE) {
        state.rawQueue.push({ direction, bytes });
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
    const clean = methodPath.replace(/^\./, '');
    const parts = clean.split('.');
    if (parts.length < 2) return null;
    const methodName = parts.pop();
    const servicePath = parts.join('.');
    try {
      const svc = state.pbRoot.lookupService(servicePath);
      const method = svc.methods[methodName];
      if (!method) return null;
      method.resolve();
      return method.resolvedResponseType || null;
    } catch {
      return null;
    }
  }

  function decodeWrapper(bytes) {
    const Wrapper = state.pbRoot.lookupType('lq.Wrapper');
    return Wrapper.decode(bytes);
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
        if (!/^fetchGameRecord$/i.test(shortName)) return;

        const wrapper = decodeWrapper(bytes.subarray(3));
        const resType = resolveRpcResponseType(methodName);
        if (!resType) {
          diag('warn', `未找到响应类型: ${methodName}`);
          return;
        }
        const decodedMsg = resType.decode(wrapper.data);
        handleSingleRecordResponse(resType, decodedMsg);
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
      const uuid = (head && head.uuid) || `unknown_${Date.now()}`;

      let detailBytes = toUint8Array(rawObj.data);
      const dataUrl = pick(rawObj, 'dataUrl', 'data_url');

      if ((!detailBytes || detailBytes.length === 0) && dataUrl) {
        diag('info', `牌谱 ${uuid} 通过 data_url 下载中...`);
        const buf = await gmFetchArrayBuffer(dataUrl);
        detailBytes = new Uint8Array(buf);
      }

      if (!detailBytes || detailBytes.length === 0) {
        diag('warn', `牌谱 ${uuid} 未包含有效 data 或 data_url`);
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
      // Auto-expand latest 2 replays by default
      const recent2 = Array.from(state.replays.keys()).slice(-2);
      state.expandedUuids = new Set(recent2);
      diag('info', `成功解码牌谱 ${uuid}：共 ${rounds.length} 局 / ${actions.length} 条事件`);
      if (!state.dojoOffline) {
        requestDojoAllSeats(replay, true);
      }
    } catch (e) {
      diag('error', '解码完整牌谱失败', String(e));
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

  function gmPostJson(url, payload, timeoutMs = 60000) {
    return new Promise((resolve, reject) => {
      if (typeof GM_xmlhttpRequest !== 'function') {
        const err = new Error('当前环境不支持 GM_xmlhttpRequest');
        err.isOffline = true;
        return reject(err);
      }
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
        onerror: () => {
          const err = new Error('未检测到本地魂天道场，请先打开 start_mortal.bat');
          err.isOffline = true;
          reject(err);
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
      });
      state.dojoOffline = false;
      state.aiScores.set(uuid, { loading: false, error: null, data });
      if (!silent && uiRefs) uiRefs.showToast('四家 Mortal-S42 评分完成');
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

  async function requestDojoReviewPng(rep, seat = null) {
    if (uiRefs) uiRefs.showToast('正在生成高清复盘长图...');
    try {
      const fname = replayFileName(rep);
      const out = await gmPostJson(`${DOJO_URL}/api/review_paipu`, {
        content_b64: utf8ToBase64(JSON.stringify(rep)),
        filename: fname,
        seat,
      });
      state.dojoOffline = false;
      const bin = atob(out.image_b64);
      const arr = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
      const blob = new Blob([arr], { type: 'image/png' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = out.download_name || `复盘_${fname.replace(/\.json$/, '.png')}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 15000);
      if (uiRefs) uiRefs.showToast(`已保存：${a.download}`);
    } catch (e) {
      if (e && e.isOffline) {
        state.dojoOffline = true;
        scheduleUiUpdate();
      }
      if (uiRefs) uiRefs.showToast(e.message || String(e), true);
    }
  }

  function escHtml(s) {
    return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }

  function fmtPts(n) {
    const v = Number(n);
    return Number.isFinite(v) ? v.toLocaleString('en-US') : '--';
  }

  // =========================================================================
  // 5. Floating Panel UI (In-place collapsible, resizable, 2-game height)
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
    if (state.uiMounted || !document.body) return;
    state.uiMounted = true;

    const host = document.createElement('div');
    host.id = 'qh-exporter-host';
    host.style.cssText = 'position:fixed;top:14px;right:14px;z-index:2147483647;font-family:"Microsoft YaHei","PingFang SC","Segoe UI",system-ui,sans-serif;';
    document.body.appendChild(host);

    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
      <style>
        * { box-sizing: border-box; margin: 0; padding: 0; }
        .shell {
          display: flex; flex-direction: column;
          background: linear-gradient(160deg, rgba(10, 28, 22, 0.96), rgba(8, 17, 24, 0.97));
          color: #eef5f2;
          border: 1px solid rgba(245, 197, 66, 0.38);
          border-radius: 12px; box-shadow: 0 12px 36px rgba(0,0,0,0.58);
          backdrop-filter: blur(12px); font-size: 13px;
          overflow: hidden;
        }
        .shell.collapsed {
          width: auto; height: auto !important; min-width: 0; min-height: 0;
          resize: none; border-radius: 999px;
        }
        .shell.expanded {
          width: 504px; height: min(760px, 86vh);
          min-width: 440px; min-height: 280px; max-width: 92vw; max-height: 92vh;
          resize: both;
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
        .hdr-title { font-weight: 800; font-size: 13.5px; color: #fde68a; letter-spacing: 0.4px; white-space: nowrap; }
        .hdr-cnt { font-size: 11.5px; color: #8fb8aa; font-weight: 600; white-space: nowrap; }
        .hdr-spacer { flex: 1; min-width: 8px; }
        .hdr-btn {
          border: 1px solid rgba(148,163,184,0.28); background: rgba(30, 52, 44, 0.75);
          color: #cbd5e1; border-radius: 6px; padding: 3px 9px; font-size: 11.5px; font-weight: 600;
          cursor: pointer; transition: all 0.12s; white-space: nowrap;
        }
        .hdr-btn:hover { color: #fff; border-color: #60a5fa; background: rgba(42, 74, 62, 0.95); }
        .hdr-btn.clear { display: none; }
        .shell.expanded .hdr-btn.clear { display: inline-flex; }
        .hdr-btn.toggle {
          border-color: rgba(245, 197, 66, 0.42); color: #fde68a;
          background: rgba(245, 197, 66, 0.12); padding: 3px 10px;
        }
        .hdr-btn.toggle:hover { background: rgba(245, 197, 66, 0.24); border-color: #fde047; }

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

        .toast {
          font-size: 12px; font-weight: 600; color: #86efac;
          padding: 0 12px; max-height: 0; overflow: hidden; transition: all 0.15s; flex-shrink: 0;
        }
        .shell.expanded .toast.show { padding: 6px 12px 2px; max-height: 36px; }

        .body {
          display: none; padding: 10px 12px 14px; overflow-y: auto; flex: 1;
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
        .card-body { padding: 9px 12px; }

        .ai-msg { font-size: 12.5px; color: #9ec4b6; padding: 6px 2px; }
        .ai-msg.err { color: #fca5a5; }

        .ai-tbl { width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }
        .ai-tbl th {
          font-size: 11.5px; font-weight: 600; color: #8fb8aa; text-align: left;
          padding: 0 6px 6px; border-bottom: 1px solid rgba(255,255,255,0.12);
        }
        .ai-tbl th.num, .ai-tbl td.num { text-align: center; }
        .ai-tbl td {
          padding: 6px 6px; border-bottom: 1px solid rgba(255,255,255,0.07);
          vertical-align: middle;
        }
        .ai-tbl tr:last-child td { border-bottom: none; }
        .ai-tbl tr.r1 td:first-child { border-left: 3px solid #facc15; padding-left: 7px; }
        .ai-tbl tr.r4 td:first-child { border-left: 3px solid #f87171; padding-left: 7px; }
        .ai-tbl tr:hover { background: rgba(56, 189, 248, 0.08); }

        .p-name { font-size: 13px; font-weight: 700; color: #f8fafc; display: flex; align-items: center; gap: 5px; }
        .rk-pill {
          display: inline-flex; align-items: center; justify-content: center;
          width: 19px; height: 19px; border-radius: 5px; font-size: 11px; font-weight: 800;
          background: rgba(148,163,184,0.2); color: #cbd5e1; flex-shrink: 0;
        }
        .rk-pill.r1 { background: rgba(250, 204, 21, 0.22); color: #fde047; }
        .rk-pill.r4 { background: rgba(248, 113, 113, 0.22); color: #fca5a5; }
        .p-pts { font-size: 11.5px; color: #94a3b8; margin-top: 2px; padding-left: 24px; }

        .big-num { font-size: 15px; font-weight: 800; line-height: 1.15; }
        .sub-meta { font-size: 11px; color: #94a3b8; margin-top: 2px; white-space: nowrap; }
        .mb-tag {
          display: inline-block; font-size: 10.5px; font-weight: 700;
          padding: 1px 5px; border-radius: 4px; margin-top: 2px; white-space: nowrap;
        }
        .mb-tag.pos { background: rgba(22, 101, 52, 0.65); color: #86efac; }
        .mb-tag.neg { background: rgba(153, 27, 27, 0.65); color: #fecaca; }

        .wl-win { color: #4ade80; font-weight: 700; font-size: 12.5px; }
        .wl-lose { color: #fca5a5; font-weight: 700; font-size: 12.5px; }

        .png-btn {
          background: rgba(146, 64, 14, 0.55); border: 1px solid rgba(245, 197, 66, 0.55);
          color: #fde68a; border-radius: 6px; padding: 4px 7px; font-size: 12px;
          cursor: pointer; transition: all 0.12s; white-space: nowrap;
        }
        .png-btn:hover { background: rgba(180, 83, 9, 0.85); border-color: #fde047; transform: translateY(-1px); }

        .card-actions {
          display: flex; gap: 8px; margin-top: 8px; padding-top: 8px;
          border-top: 1px solid rgba(255,255,255,0.08);
        }
        .btn {
          flex: 1; display: inline-flex; align-items: center; justify-content: center; gap: 5px;
          border: 1px solid rgba(148,163,184,0.3); background: rgba(30, 52, 44, 0.85);
          color: #eef5f2; border-radius: 7px; padding: 6px 12px; font-size: 12.5px; font-weight: 700;
          cursor: pointer; transition: all 0.12s; white-space: nowrap;
        }
        .btn:hover { background: rgba(42, 74, 62, 0.95); border-color: #60a5fa; }
        .btn.dojo { background: #135c3e; border-color: #34d399; color: #ecfdf5; }
        .btn.dojo:hover { background: #197851; border-color: #6ee7b7; }
        .btn:disabled { opacity: 0.45; cursor: not-allowed; }
      </style>

      <div class="shell collapsed" id="qh-shell">
        <div class="hdr" id="qh-drag" title="可拖拽移动 · 快捷键 Alt+M 展开/收起">
          <span class="dot" id="qh-dot"></span>
          <span class="hdr-title">🀄 魂天道场</span>
          <span class="hdr-cnt" id="qh-cnt"></span>
          <span class="hdr-spacer"></span>
          <button class="hdr-btn clear" id="qh-clear" title="清空已捕获牌谱">清空</button>
          <button class="hdr-btn toggle" id="qh-toggle" title="展开/收起 (Alt+M)">展开 ▾</button>
        </div>
        <div class="offline-bar" id="qh-offline-bar">
          <span>⚠ 请先打开本地「魂天道场」(start_mortal.bat)</span>
          <button class="refresh-btn" id="qh-refresh-btn">🔄 刷新</button>
        </div>
        <div class="toast" id="qh-toast"></div>
        <div class="body" id="qh-replay-list"></div>
      </div>
    `;

    const $ = (id) => shadow.getElementById(id);
    uiRefs = {
      host,
      shell: $('qh-shell'),
      dot: $('qh-dot'),
      cnt: $('qh-cnt'),
      drag: $('qh-drag'),
      clear: $('qh-clear'),
      toggle: $('qh-toggle'),
      offlineBar: $('qh-offline-bar'),
      refreshBtn: $('qh-refresh-btn'),
      toast: $('qh-toast'),
      replayList: $('qh-replay-list'),
    };

    const showToast = (msg, isErr = false) => {
      uiRefs.toast.style.color = isErr ? '#fca5a5' : '#86efac';
      uiRefs.toast.textContent = msg;
      uiRefs.toast.classList.add('show');
      setTimeout(() => {
        if (uiRefs && uiRefs.toast.textContent === msg) {
          uiRefs.toast.classList.remove('show');
          uiRefs.toast.textContent = '';
        }
      }, 3200);
    };

    const toggleExpand = () => {
      state.uiExpanded = !state.uiExpanded;
      renderUi();
    };

    uiRefs.toggle.addEventListener('click', toggleExpand);
    uiRefs.refreshBtn.addEventListener('click', () => retryOfflineReplays());
    uiRefs.clear.addEventListener('click', () => {
      state.replays.clear();
      state.aiScores.clear();
      state.expandedUuids.clear();
      renderUi();
      showToast('已清空缓存');
    });

    // Alt+M shortcut to toggle panel cleanly
    window.addEventListener('keydown', (e) => {
      if (e.altKey && (e.key === 'm' || e.key === 'M')) {
        e.preventDefault();
        toggleExpand();
      }
    });

    // Drag header to reposition (keeps top-right anchor intact unless dragged)
    let dragging = false, moved = false, startX = 0, startY = 0, origRight = 14, origTop = 14;
    uiRefs.drag.addEventListener('mousedown', (e) => {
      if (e.target.closest('button')) return;
      dragging = true;
      moved = false;
      const rect = host.getBoundingClientRect();
      startX = e.clientX; startY = e.clientY;
      origRight = window.innerWidth - rect.right;
      origTop = rect.top;
    });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const dx = e.clientX - startX;
      const dy = e.clientY - startY;
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) moved = true;
      if (!moved) return;
      const nr = Math.max(4, Math.min(window.innerWidth - 120, origRight - dx));
      const nt = Math.max(4, Math.min(window.innerHeight - 40, origTop + dy));
      host.style.left = 'auto';
      host.style.right = `${nr}px`;
      host.style.top = `${nt}px`;
    });
    window.addEventListener('mouseup', () => { dragging = false; });

    // Clicking anywhere on collapsed pill header opens it immediately
    uiRefs.drag.addEventListener('click', (e) => {
      if (moved || e.target.closest('button')) return;
      if (!state.uiExpanded) toggleExpand();
    });

    uiRefs.showToast = showToast;
    renderUi();
  }

  function renderScoreTable(rep, scoreRec) {
    if (scoreRec && scoreRec.loading) {
      return `<div class="ai-msg">⏳ 正在调用本地魂天道场 Mortal-S42 计算四家操作分与运气分...</div>`;
    }
    if (scoreRec && scoreRec.data && Array.isArray(scoreRec.data.seats)) {
      const rows = scoreRec.data.seats.map((s) => {
        const pCol = s.overall_play >= 85 ? '#4ade80' : (s.overall_play >= 70 ? '#38bdf8' : '#fda4af');
        const lCol = s.overall_luck >= 90 ? '#fde047' : (s.overall_luck >= 75 ? '#f5c542' : (s.overall_luck >= 60 ? '#cbd5e1' : (s.overall_luck >= 45 ? '#c084fc' : '#f87171')));
        const rCls = s.rank === 1 ? 'r1' : (s.rank === 4 ? 'r4' : '');
        const mbHtml = s.macro_bonus
          ? `<div class="mb-tag ${s.macro_bonus > 0 ? 'pos' : 'neg'}">${escHtml(s.macro_tag)}${s.macro_bonus > 0 ? '+' : ''}${s.macro_bonus}</div>`
          : '';
        return `<tr class="${rCls}">
          <td>
            <div class="p-name"><span class="rk-pill ${rCls}">${s.rank}</span><span>${escHtml(String(s.name || `席${s.seat}`).slice(0, 10))}</span></div>
            <div class="p-pts">${fmtPts(s.score)} 点</div>
          </td>
          <td class="num">
            <div class="big-num" style="color:${pCol};">${s.overall_play}</div>
            ${mbHtml}
          </td>
          <td class="num">
            <div class="big-num" style="color:${lCol};">${s.overall_luck}</div>
            <div class="sub-meta" style="color:${lCol};">${escHtml(s.overall_luck_tag)}</div>
          </td>
          <td class="num">
            <div><span class="wl-win">${s.wins}和</span> <span class="wl-lose">${s.deal_ins}铳</span></div>
          </td>
          <td class="num">
            <div style="font-size:12.5px;font-weight:700;color:#e2e8f0;">${s.match_rate}%</div>
            <div class="sub-meta">${s.bad_moves}恶手</div>
          </td>
          <td class="num">
            <button class="png-btn" data-png-seat="${s.seat}" title="下载 ${escHtml(s.name)} 的高清复盘长图">🖼️ 长图</button>
          </td>
        </tr>`;
      }).join('');
      return `<table class="ai-tbl">
        <thead>
          <tr>
            <th>玩家 / 点数</th>
            <th class="num">操作分</th>
            <th class="num">运气分</th>
            <th class="num">和 / 铳</th>
            <th class="num">一致 · 恶手</th>
            <th class="num">复盘</th>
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
      ? `<div class="ai-msg err">⚠ ${escHtml(scoreRec.error)}</div>`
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

  function renderUi() {
    if (!uiRefs) return;
    const protoOk = Boolean(state.pbRoot);
    uiRefs.dot.className = protoOk ? 'dot ok' : 'dot';
    uiRefs.cnt.textContent = state.replays.size > 0 ? `(${state.replays.size}谱)` : '';
    uiRefs.shell.className = state.uiExpanded ? 'shell expanded' : 'shell collapsed';
    uiRefs.toggle.textContent = state.uiExpanded ? '收起 ▴' : '展开 ▾';
    uiRefs.offlineBar.className = state.dojoOffline ? 'offline-bar show' : 'offline-bar';

    const container = uiRefs.replayList;
    container.innerHTML = '';
    const replays = Array.from(state.replays.values()).reverse();
    if (replays.length === 0) {
      container.innerHTML = `<div class="empty">暂无已捕获牌谱<small>在雀魂内打开任意已结束牌谱回放即可自动算分</small></div>`;
      return;
    }

    for (const rep of replays) {
      const h = rep.head || {};
      const isOpen = state.expandedUuids.has(rep.uuid);
      const scoreRec = state.aiScores.get(rep.uuid);
      const isLoading = Boolean(scoreRec && scoreRec.loading);

      const card = document.createElement('div');
      card.className = 'card';
      card.innerHTML = `
        <div class="card-head">
          <span class="card-room">${isOpen ? '▾' : '▸'} ${escHtml(h.roomName || '雀魂牌谱')} · ${rep.roundCount}局</span>
          <span class="card-time">${escHtml(h.startTimeText || '')}</span>
        </div>
        ${isOpen ? `
          <div class="card-body">
            ${renderScoreTable(rep, scoreRec)}
            <div class="card-actions">
              <button class="btn dojo" data-act="ai" ${isLoading ? 'disabled' : ''}>${scoreRec && scoreRec.data ? '🔄 重新评分' : '📊 四家 AI 评分'}</button>
              <button class="btn" data-act="json">📥 导出雀魂牌谱</button>
            </div>
          </div>
        ` : ''}
      `;

      card.querySelector('.card-head').addEventListener('click', () => {
        if (isOpen) state.expandedUuids.delete(rep.uuid);
        else state.expandedUuids.add(rep.uuid);
        renderUi();
      });

      if (isOpen) {
        card.querySelector('[data-act="ai"]').addEventListener('click', () => {
          state.dojoOffline = false;
          requestDojoAllSeats(rep, false);
        });
        card.querySelector('[data-act="json"]').addEventListener('click', () => {
          const fname = replayFileName(rep);
          downloadBlob(fname, JSON.stringify(rep, null, 2));
          uiRefs.showToast(`已导出 ${fname}`);
        });
        card.querySelectorAll('[data-png-seat]').forEach((btn) => {
          btn.addEventListener('click', () => requestDojoReviewPng(rep, Number(btn.dataset.pngSeat)));
        });
      }

      container.appendChild(card);
    }
  }

  // =========================================================================
  // 6. Bootstrap
  // =========================================================================
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => mountUi(), { once: true });
  } else {
    mountUi();
  }

  setTimeout(() => {
    if (!state.pbRoot) {
      discoverAndLoadProto(false);
    }
  }, 6000);
})();
