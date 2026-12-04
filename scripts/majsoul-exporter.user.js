// ==UserScript==
// @name         雀魂战绩与牌谱导出 · 魂天道场 AI 伴侣 (Konten-Dojo Companion)
// @namespace    https://github.com/iqichen/konten-dojo
// @version      2.0.0
// @description  纯被动捕获已结束牌谱与战绩，直连本地「魂天道场 (127.0.0.1:8765)」一键计算四家 Mortal-S42 操作分与过程运气分并生成高清复盘长图；支持导出雀魂/天凤 JSON、复盘 MD 与战绩 CSV。仅限历史牌谱复盘，绝不介入实时对局。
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
  const VERSION = '2.0.0';
  const DOJO_URL = 'http://127.0.0.1:8765';
  const AUTO_SCORE_KEY = 'konten_dojo_auto_score_v2';
  const MAX_RAW_QUEUE = 120;
  const MAX_DIAG_LOGS = 80;

  // =========================================================================
  // Global State
  // =========================================================================
  const state = {
    pbRoot: null,
    protoSource: '',
    protoLoading: false,
    versionHint: '',
    liqiUrlHint: '',
    pendingReqs: new Map(), // reqId -> { methodName, ts }
    rawQueue: [],           // frames buffered before pbRoot is ready
    summaries: new Map(),   // uuid -> normalized summary + raw RecordGame
    replays: new Map(),     // uuid -> decoded full paipu object
    aiScores: new Map(),    // uuid -> { loading, error, data }
    autoScore: (() => { try { return localStorage.getItem(AUTO_SCORE_KEY) !== '0'; } catch { return true; } })(),
    diagLogs: [],           // non-sensitive diagnostic trail
    seenMethods: new Set(), // observed RPC method names
    uiMounted: false,
    uiExpanded: false,
  };

  function diag(level, msg, extra) {
    const entry = {
      t: new Date().toISOString(),
      level,
      msg,
      ...(extra !== undefined ? { extra } : {}),
    };
    state.diagLogs.push(entry);
    if (state.diagLogs.length > MAX_DIAG_LOGS) {
      state.diagLogs.shift();
    }
    const prefix = '[雀魂导出]';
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
          state.seenMethods.add(wrapper.name);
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
        const isRecordList = /GameRecordList|GameRecords/i.test(shortName);
        const isSingleRecord = /^fetchGameRecord$/i.test(shortName);

        if (!isRecordList && !isSingleRecord) return;

        const wrapper = decodeWrapper(bytes.subarray(3));
        const resType = resolveRpcResponseType(methodName);
        if (!resType) {
          diag('warn', `未找到响应类型: ${methodName}`);
          return;
        }
        const decodedMsg = resType.decode(wrapper.data);

        if (isRecordList) {
          const obj = resType.toObject(decodedMsg, {
            longs: Number,
            enums: Number,
            bytes: String,
            defaults: false,
          });
          handleRecordListResponse(shortName, obj);
        } else if (isSingleRecord) {
          handleSingleRecordResponse(resType, decodedMsg);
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

  function handleRecordListResponse(methodName, resObj) {
    const list = pick(resObj, 'recordList', 'record_list') || [];
    if (!Array.isArray(list) || list.length === 0) return;
    let added = 0;
    for (const item of list) {
      if (!item || !item.uuid) continue;
      const norm = normalizeHead(item);
      if (!state.summaries.has(item.uuid)) added++;
      state.summaries.set(item.uuid, norm);
    }
    diag('info', `从 ${methodName} 捕获 ${list.length} 条战绩（新增 ${added} 条，共 ${state.summaries.size} 条）`);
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
      if (head) state.summaries.set(uuid, head);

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
      diag('info', `成功解码牌谱 ${uuid}：共 ${rounds.length} 局 / ${actions.length} 条事件`);
      if (state.autoScore) {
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
  // 4. Exporters: Markdown / CSV / Tenhou (tenhou.net/6)
  // =========================================================================
  function seatName(head, seat) {
    if (head && head.players) {
      const p = head.players.find((x) => x.seat === seat);
      if (p) return `${p.nickname}(席${seat})`;
    }
    return `席${seat}`;
  }

  function exportReplayToMarkdown(replay) {
    const h = replay.head || {};
    const lines = [];
    lines.push(`# 雀魂牌谱复盘记录`);
    lines.push('');
    lines.push(`- **UUID**: \`${replay.uuid}\``);
    lines.push(`- **场次**: ${h.roomName || '未知'}`);
    lines.push(`- **时间**: ${h.startTimeText || ''} ~ ${h.endTimeText || ''}`);
    lines.push('');

    if (h.finalResults && h.finalResults.length) {
      lines.push(`## 终局顺位`);
      lines.push(`| 顺位 | 座位 | 昵称 | 终局点数 | 马点/精算 |`);
      lines.push(`| --- | --- | --- | ---: | ---: |`);
      for (const r of h.finalResults) {
        lines.push(`| ${r.rank}位 | 席${r.seat} | ${r.nickname} | ${r.partPoint1} | ${r.totalPoint} |`);
      }
      lines.push('');
    }

    for (const rd of replay.rounds) {
      lines.push(`## 第 ${rd.index} 局：${rd.label}（供托 ${rd.liqibang || 0}）`);
      lines.push(`- **起始点数**: ${(rd.scoresStart || []).map((s, i) => `${seatName(h, i)}=${s}`).join(' / ')}`);
      lines.push(`- **初始宝牌指示牌**: ${(rd.dorasStart || []).join(', ') || '无'}`);
      if (rd.initialHands && rd.initialHands.length) {
        lines.push(`- **配牌**:`);
        rd.initialHands.forEach((tiles, i) => {
          lines.push(`  - ${seatName(h, i)}: \`${tiles.join(' ')}\``);
        });
      }
      lines.push('');
      lines.push(`### 巡目流水`);

      let turnLines = [];
      for (const ev of rd.events) {
        const d = ev.data || {};
        if (ev.type === 'RecordDealTile') {
          const extraDora = d.doras && d.doras.length ? ` [新宝牌:${d.doras.join(',')}]` : '';
          turnLines.push(`席${d.seat} 摸 \`${d.tile}\`${extraDora}`);
        } else if (ev.type === 'RecordDiscardTile') {
          const flags = [];
          if (pick(d, 'isWliqi', 'is_wliqi')) flags.push('W立直');
          else if (pick(d, 'isLiqi', 'is_liqi')) flags.push('立直');
          if (d.moqie) flags.push('摸切');
          else flags.push('手切');
          turnLines.push(`席${d.seat} 打 \`${d.tile}\`(${flags.join('/')})`);
        } else if (ev.type === 'RecordChiPengGang') {
          const op = d.type === 0 ? '吃' : d.type === 1 ? '碰' : '大明杠';
          turnLines.push(`**席${d.seat} ${op}** \`${(d.tiles || []).join(' ')}\``);
        } else if (ev.type === 'RecordAnGangAddGang') {
          const op = d.type === 2 ? '加杠' : '暗杠';
          turnLines.push(`**席${d.seat} ${op}** \`${d.tiles || ''}\``);
        } else if (ev.type === 'RecordBaBei') {
          turnLines.push(`**席${d.seat} 拔北**${d.moqie ? '(摸切)' : ''}`);
        } else if (ev.type === 'RecordHule') {
          const hules = d.hules || [];
          for (const hu of hules) {
            const fans = (hu.fans || []).map((f) => `${f.name || `役#${f.id}`}(${f.val}番)`).join(' + ');
            const way = hu.zimo ? '自摸' : '荣和';
            const liDoras = pick(hu, 'liDoras', 'li_doras');
            turnLines.push(
              `**和了**：${seatName(h, hu.seat)} ${way} \`${pick(hu, 'huTile', 'hu_tile') || ''}\` | ` +
                `${hu.count || 0}番${hu.fu || 0}符 | ${fans || '无役名'}` +
                `${liDoras && liDoras.length ? ` | 里宝指示:${liDoras.join(',')}` : ''}`
            );
          }
          if (d.deltaScores || d.delta_scores) {
            const ds = pick(d, 'deltaScores', 'delta_scores');
            turnLines.push(`点数变动: [${ds.join(', ')}]`);
          }
        } else if (ev.type === 'RecordNoTile') {
          const liujumanguan = d.liujumanguan ? '（流局满贯）' : '';
          const scores = (d.scores || []).map((s) => (s.deltaScores || s.delta_scores || []).join(',')).join(' ; ');
          turnLines.push(`**荒牌流局${liujumanguan}** 点数变动: ${scores || '无'}`);
        } else if (ev.type === 'RecordLiuJu') {
          const reasonMap = { 1: '九种九牌', 2: '四风连打', 3: '四杠散了', 4: '四家立直', 5: '三家和了' };
          turnLines.push(`**中途流局**：${reasonMap[d.type] || `类型${d.type}`}`);
        }
      }

      for (const tl of turnLines) {
        lines.push(`- ${tl}`);
      }
      lines.push('');
    }

    return lines.join('\n');
  }

  function exportSummariesToCsv() {
    const rows = [
      ['UUID', '开始时间', '结束时间', '场次', '人数', '1位', '1位点数', '2位', '2位点数', '3位', '3位点数', '4位', '4位点数'],
    ];
    const items = Array.from(state.summaries.values()).sort((a, b) => (b.startTime || 0) - (a.startTime || 0));
    const esc = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;

    for (const s of items) {
      const fr = s.finalResults || [];
      const row = [
        s.uuid,
        s.startTimeText,
        s.endTimeText,
        s.roomName,
        s.playerCount,
      ];
      for (let i = 0; i < 4; i++) {
        const p = fr[i];
        row.push(p ? p.nickname : '');
        row.push(p ? p.partPoint1 : '');
      }
      rows.push(row);
    }
    // UTF-8 BOM for Excel
    return '\uFEFF' + rows.map((r) => r.map(esc).join(',')).join('\n');
  }

  // Best-effort 4-player Tenhou (tenhou.net/6) converter
  function tileToTenhou(t) {
    if (!t || typeof t !== 'string' || t.length < 2) return 0;
    const num = parseInt(t[0], 10);
    const suit = t[1];
    if (num === 0) {
      if (suit === 'm') return 51;
      if (suit === 'p') return 52;
      if (suit === 's') return 53;
    }
    if (suit === 'm') return 10 + num;
    if (suit === 'p') return 20 + num;
    if (suit === 's') return 30 + num;
    if (suit === 'z') return 40 + num;
    return 0;
  }

  function convertReplayToTenhou(replay) {
    const h = replay.head || {};
    if ((h.playerCount || 4) !== 4) {
      throw new Error('天凤 tenhou.net/6 标准格式仅支持四麻，三麻请导出完整 JSON 或 Markdown');
    }
    const names = [0, 1, 2, 3].map((s) => {
      const p = (h.players || []).find((x) => x.seat === s);
      return p ? p.nickname : `Player${s}`;
    });

    const logs = [];
    for (const rd of replay.rounds) {
      if (rd.index === 0) continue;
      const kyoku = (rd.chang || 0) * 4 + (rd.ju || 0);
      const header = [kyoku, rd.ben || 0, rd.liqibang || 0];
      const scores = (rd.scoresStart || [25000, 25000, 25000, 25000]).slice(0, 4);
      const doras = (rd.dorasStart || []).map(tileToTenhou);
      let uradoras = [];
      const haipai = [0, 1, 2, 3].map((i) => ((rd.initialHands && rd.initialHands[i]) || []).map(tileToTenhou));
      const draws = [[], [], [], []];
      const discards = [[], [], [], []];
      let lastDiscardSeat = -1;
      let resultArr = ['流局'];

      for (const ev of rd.events) {
        const d = ev.data || {};
        if (ev.type === 'RecordDealTile') {
          draws[d.seat].push(tileToTenhou(d.tile));
          if (d.doras && d.doras.length > doras.length) {
            for (let i = doras.length; i < d.doras.length; i++) {
              doras.push(tileToTenhou(d.doras[i]));
            }
          }
        } else if (ev.type === 'RecordDiscardTile') {
          const tid = d.moqie ? 60 : tileToTenhou(d.tile);
          const isRiichi = pick(d, 'isLiqi', 'is_liqi') || pick(d, 'isWliqi', 'is_wliqi');
          discards[d.seat].push(isRiichi ? `r${tid}` : tid);
          lastDiscardSeat = d.seat;
          if (d.doras && d.doras.length > doras.length) {
            for (let i = doras.length; i < d.doras.length; i++) {
              doras.push(tileToTenhou(d.doras[i]));
            }
          }
        } else if (ev.type === 'RecordChiPengGang') {
          const tiles = (d.tiles || []).map(tileToTenhou);
          const froms = d.froms || [];
          const calledIdx = froms.findIndex((f) => f !== d.seat);
          const fromSeat = calledIdx >= 0 ? froms[calledIdx] : lastDiscardSeat;
          const rel = (fromSeat - d.seat + 4) % 4; // 1=下家, 2=对家, 3=上家
          const calledTile = tiles[calledIdx >= 0 ? calledIdx : tiles.length - 1];
          const others = tiles.filter((_, i) => i !== (calledIdx >= 0 ? calledIdx : tiles.length - 1));
          let meldStr = '';
          if (d.type === 0) {
            meldStr = `c${calledTile}${others.join('')}`;
          } else if (d.type === 1) {
            if (rel === 3) meldStr = `p${calledTile}${others.join('')}`;
            else if (rel === 2) meldStr = `${others[0]}p${calledTile}${others[1] || ''}`;
            else meldStr = `${others.join('')}p${calledTile}`;
          } else {
            if (rel === 3) meldStr = `m${calledTile}${others.join('')}`;
            else if (rel === 2) meldStr = `${others[0]}m${calledTile}${others.slice(1).join('')}`;
            else meldStr = `${others.join('')}m${calledTile}`;
            discards[d.seat].push(0);
          }
          draws[d.seat].push(meldStr);
        } else if (ev.type === 'RecordAnGangAddGang') {
          const tid = tileToTenhou(d.tiles);
          const base = tid >= 51 ? (tid - 50) * 10 + 5 : tid;
          if (d.type === 2) {
            discards[d.seat].push(`k${tid}${base}${base}${base}`);
          } else {
            discards[d.seat].push(`${base}${base}${base}a${tid}`);
          }
        } else if (ev.type === 'RecordHule') {
          const hules = d.hules || [];
          const deltas = pick(d, 'deltaScores', 'delta_scores') || [0, 0, 0, 0];
          resultArr = ['和了'];
          for (const hu of hules) {
            const li = pick(hu, 'liDoras', 'li_doras');
            if (li && li.length && uradoras.length === 0) {
              uradoras = li.map(tileToTenhou);
            }
            const winner = hu.seat || 0;
            const loser = hu.zimo ? winner : lastDiscardSeat >= 0 ? lastDiscardSeat : winner;
            const fans = (hu.fans || []).map((f) => `${f.name || `役${f.id}`}(${f.val}飜)`);
            const pts = hu.zimo
              ? hu.qinjia
                ? `${pick(hu, 'pointZimoXian', 'point_zimo_xian') || 0}点∀`
                : `${pick(hu, 'pointZimoXian', 'point_zimo_xian') || 0}-${pick(hu, 'pointZimoQin', 'point_zimo_qin') || 0}点`
              : `${pick(hu, 'pointRong', 'point_rong') || 0}点`;
            resultArr.push(deltas);
            resultArr.push([winner, loser, winner, `${hu.fu || 0}符${hu.count || 0}飜${pts}`, ...fans]);
          }
        } else if (ev.type === 'RecordNoTile') {
          const scoreEntry = (d.scores || [])[0] || {};
          const deltas = pick(scoreEntry, 'deltaScores', 'delta_scores') || [0, 0, 0, 0];
          resultArr = [d.liujumanguan ? '流し満貫' : '流局', deltas];
        } else if (ev.type === 'RecordLiuJu') {
          const map = { 1: '九種九牌', 2: '四風連打', 3: '四槓散了', 4: '四家立直', 5: '三家和了' };
          resultArr = [map[d.type] || '途中流局'];
        }
      }

      logs.push([
        header,
        scores,
        doras,
        uradoras,
        haipai[0], draws[0], discards[0],
        haipai[1], draws[1], discards[1],
        haipai[2], draws[2], discards[2],
        haipai[3], draws[3], discards[3],
        resultArr,
      ]);
    }

    return {
      title: [h.roomName || '雀魂', h.startTimeText || ''],
      name: names,
      rule: { disp: h.roomName || '雀魂四麻', aka: 1 },
      log: logs,
    };
  }

  // =========================================================================
  // 5. Floating Panel UI (Shadow DOM isolated, draggable, unobtrusive)
  // =========================================================================
  let uiRefs = null;
  let uiUpdateTimer = null;

  function scheduleUiUpdate() {
    if (!state.uiMounted) return;
    if (uiUpdateTimer) return;
    uiUpdateTimer = setTimeout(() => {
      uiUpdateTimer = null;
      renderUi();
    }, 120);
  }

  function mountUi() {
    if (state.uiMounted || !document.body) return;
    state.uiMounted = true;

    const host = document.createElement('div');
    host.id = 'qh-exporter-host';
    host.style.cssText = 'position:fixed;top:14px;right:14px;z-index:2147483647;font-family:system-ui,-apple-system,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;';
    document.body.appendChild(host);

    const shadow = host.attachShadow({ mode: 'open' });
    shadow.innerHTML = `
      <style>
        * { box-sizing: border-box; }
        .pill {
          display: inline-flex; align-items: center; gap: 6px;
          padding: 7px 12px; border-radius: 999px;
          background: rgba(18, 22, 33, 0.88); color: #f3f6ff;
          border: 1px solid rgba(148, 163, 184, 0.35);
          box-shadow: 0 6px 20px rgba(0,0,0,0.35);
          cursor: pointer; font-size: 12px; font-weight: 600;
          user-select: none; backdrop-filter: blur(8px);
          transition: transform 0.12s ease, border-color 0.15s ease;
        }
        .pill:hover { border-color: #60a5fa; transform: translateY(-1px); }
        .dot { width: 8px; height: 8px; border-radius: 50%; background: #f59e0b; }
        .dot.ok { background: #22c55e; }
        .panel {
          width: 430px; max-height: 84vh; overflow: hidden;
          display: none; flex-direction: column;
          background: rgba(15, 20, 30, 0.95); color: #e2e8f0;
          border: 1px solid rgba(148, 163, 184, 0.3);
          border-radius: 12px; box-shadow: 0 12px 36px rgba(0,0,0,0.55);
          backdrop-filter: blur(10px); font-size: 12px;
        }
        .panel.open { display: flex; }
        .hdr {
          display: flex; align-items: center; justify-content: space-between;
          padding: 10px 12px; border-bottom: 1px solid rgba(148,163,184,0.18);
          cursor: move; user-select: none;
        }
        .hdr-title { font-weight: 700; font-size: 13px; color: #f8fafc; }
        .hdr-close {
          background: transparent; border: none; color: #94a3b8;
          cursor: pointer; font-size: 16px; line-height: 1; padding: 2px 6px;
        }
        .hdr-close:hover { color: #fff; }
        .status-bar {
          display: flex; gap: 8px; flex-wrap: wrap;
          padding: 8px 12px; background: rgba(30, 41, 59, 0.55);
          border-bottom: 1px solid rgba(148,163,184,0.14);
        }
        .badge {
          padding: 2px 8px; border-radius: 999px; font-size: 11px;
          background: rgba(51, 65, 85, 0.9); color: #cbd5e1;
        }
        .badge.ok { background: rgba(22, 101, 52, 0.7); color: #bbf7d0; }
        .badge.warn { background: rgba(146, 64, 14, 0.7); color: #fde68a; }
        .body { padding: 10px 12px; overflow-y: auto; flex: 1; }
        .tip {
          font-size: 11px; color: #94a3b8; line-height: 1.5;
          padding: 7px 9px; border-radius: 8px;
          background: rgba(30, 41, 59, 0.5); margin-bottom: 10px;
        }
        .sec-title {
          font-size: 11px; font-weight: 700; color: #93c5fd;
          text-transform: uppercase; letter-spacing: 0.4px;
          margin: 8px 0 6px;
        }
        .card {
          background: rgba(30, 41, 59, 0.65);
          border: 1px solid rgba(148,163,184,0.18);
          border-radius: 8px; padding: 8px 9px; margin-bottom: 8px;
        }
        .card-top { display: flex; justify-content: space-between; gap: 6px; margin-bottom: 4px; }
        .card-room { font-weight: 600; color: #f1f5f9; }
        .card-time { color: #94a3b8; font-size: 11px; }
        .card-players { color: #cbd5e1; font-size: 11px; line-height: 1.45; margin-bottom: 6px; }
        .btn-row { display: flex; gap: 6px; flex-wrap: wrap; }
        .btn {
          border: 1px solid rgba(148,163,184,0.28);
          background: rgba(51, 65, 85, 0.8); color: #f8fafc;
          border-radius: 6px; padding: 4px 9px; font-size: 11px;
          cursor: pointer; transition: background 0.12s ease, border-color 0.12s ease;
        }
        .btn:hover { background: rgba(71, 85, 105, 0.95); border-color: #60a5fa; }
        .btn.primary { background: #2563eb; border-color: #3b82f6; }
        .btn.primary:hover { background: #1d4ed8; }
        .btn.dojo { background: #0f5132; border-color: #34d399; color: #ecfdf5; font-weight: 600; }
        .btn.dojo:hover { background: #157347; border-color: #6ee7b7; }
        .btn.gold { background: rgba(146, 64, 14, 0.72); border-color: #f59e0b; color: #fef3c7; }
        .btn.gold:hover { background: rgba(180, 83, 9, 0.88); }
        .btn:disabled { opacity: 0.45; cursor: not-allowed; }
        .auto-chk {
          margin-left: auto; display: inline-flex; align-items: center; gap: 4px;
          font-size: 11px; color: #cbd5e1; cursor: pointer; user-select: none;
        }
        .ai-box {
          margin: 6px 0 7px; padding: 6px 7px; border-radius: 7px;
          background: rgba(6, 22, 17, 0.85); border: 1px solid rgba(52, 211, 153, 0.25);
        }
        .ai-msg { font-size: 11px; color: #94a3b8; }
        .ai-msg.err { color: #fca5a5; }
        .ai-tbl { width: 100%; border-collapse: collapse; font-size: 11px; font-variant-numeric: tabular-nums; }
        .ai-tbl th { color: #8fb8aa; font-weight: 600; text-align: left; padding: 2px 4px 4px; border-bottom: 1px solid rgba(148,163,184,0.16); }
        .ai-tbl td { padding: 3px 4px; border-bottom: 1px solid rgba(148,163,184,0.08); white-space: nowrap; }
        .ai-tbl tr:last-child td { border-bottom: none; }
        .ai-tbl tr.seat-row { cursor: pointer; transition: background 0.1s; }
        .ai-tbl tr.seat-row:hover { background: rgba(56, 189, 248, 0.12); }
        .ai-mb { font-size: 9.5px; padding: 0 4px; border-radius: 4px; margin-left: 3px; font-weight: 700; }
        .ai-mb.pos { background: rgba(22, 101, 52, 0.65); color: #86efac; }
        .ai-mb.neg { background: rgba(153, 27, 27, 0.65); color: #fecaca; }
        .ai-hint { font-size: 10px; color: #64748b; margin-top: 4px; text-align: right; }
        .empty { color: #64748b; font-size: 11px; text-align: center; padding: 12px 0; }
        .ftr {
          display: flex; gap: 6px; flex-wrap: wrap; justify-content: space-between;
          padding: 8px 12px; border-top: 1px solid rgba(148,163,184,0.16);
          background: rgba(15, 23, 42, 0.7);
        }
        .toast {
          font-size: 11px; color: #86efac; padding: 4px 12px 0; min-height: 16px;
        }
      </style>

      <div class="pill" id="qh-pill" title="点击展开雀魂牌谱导出面板">
        <span class="dot" id="qh-dot"></span>
        <span id="qh-pill-text">雀魂导出</span>
      </div>

      <div class="panel" id="qh-panel">
        <div class="hdr" id="qh-drag">
          <span class="hdr-title">🀄 魂天道场 · 雀魂牌谱 AI 伴侣 v${VERSION}</span>
          <button class="hdr-close" id="qh-close" title="收起">×</button>
        </div>
        <div class="status-bar">
          <span class="badge warn" id="qh-proto-badge">协议: 等待加载</span>
          <span class="badge" id="qh-sum-badge">战绩: 0</span>
          <span class="badge" id="qh-rep-badge">牌谱: 0</span>
          <label class="auto-chk" title="捕获到已结束牌谱后自动调用本地魂天道场算分">
            <input type="checkbox" id="qh-auto-score" />自动算分
          </label>
        </div>
        <div class="toast" id="qh-toast"></div>
        <div class="body">
          <div class="tip">
            <strong>仅限已结束牌谱复盘：</strong>打开牌谱回放即可捕获完整数据，直连本地 <code>127.0.0.1:8765</code> 一键算出四家 Mortal-S42 操作分与过程运气分。
          </div>

          <div class="sec-title">已捕获的完整牌谱（可逐巡复盘）</div>
          <div id="qh-replay-list"></div>

          <div class="sec-title">已捕获的战绩列表（宏观统计）</div>
          <div class="btn-row">
            <button class="btn primary" id="qh-export-csv">导出战绩 CSV</button>
            <button class="btn" id="qh-export-sum-json">导出战绩 JSON</button>
          </div>
        </div>
        <div class="ftr">
          <div class="btn-row">
            <button class="btn" id="qh-reload-proto">重载协议</button>
            <button class="btn" id="qh-export-diag">导出诊断日志</button>
          </div>
          <button class="btn" id="qh-clear">清空</button>
        </div>
      </div>
    `;

    const $ = (id) => shadow.getElementById(id);
    uiRefs = {
      host,
      pill: $('qh-pill'),
      dot: $('qh-dot'),
      pillText: $('qh-pill-text'),
      panel: $('qh-panel'),
      drag: $('qh-drag'),
      close: $('qh-close'),
      protoBadge: $('qh-proto-badge'),
      sumBadge: $('qh-sum-badge'),
      repBadge: $('qh-rep-badge'),
      autoScoreChk: $('qh-auto-score'),
      toast: $('qh-toast'),
      replayList: $('qh-replay-list'),
      exportCsv: $('qh-export-csv'),
      exportSumJson: $('qh-export-sum-json'),
      reloadProto: $('qh-reload-proto'),
      exportDiag: $('qh-export-diag'),
      clear: $('qh-clear'),
    };

    const showToast = (msg, isErr = false) => {
      uiRefs.toast.style.color = isErr ? '#fca5a5' : '#86efac';
      uiRefs.toast.textContent = msg;
      setTimeout(() => {
        if (uiRefs && uiRefs.toast.textContent === msg) uiRefs.toast.textContent = '';
      }, 3500);
    };

    // Toggle panel
    uiRefs.pill.addEventListener('click', () => {
      state.uiExpanded = true;
      renderUi();
    });
    uiRefs.close.addEventListener('click', () => {
      state.uiExpanded = false;
      renderUi();
    });

    // Drag support for panel header
    let dragging = false;
    let startX = 0, startY = 0, origLeft = 0, origTop = 0;
    uiRefs.drag.addEventListener('mousedown', (e) => {
      if (e.target === uiRefs.close) return;
      dragging = true;
      const rect = host.getBoundingClientRect();
      startX = e.clientX;
      startY = e.clientY;
      origLeft = rect.left;
      origTop = rect.top;
      host.style.right = 'auto';
      host.style.left = `${origLeft}px`;
      host.style.top = `${origTop}px`;
    });
    window.addEventListener('mousemove', (e) => {
      if (!dragging) return;
      const nx = Math.max(0, Math.min(window.innerWidth - 60, origLeft + (e.clientX - startX)));
      const ny = Math.max(0, Math.min(window.innerHeight - 40, origTop + (e.clientY - startY)));
      host.style.left = `${nx}px`;
      host.style.top = `${ny}px`;
    });
    window.addEventListener('mouseup', () => {
      dragging = false;
    });

    // Actions
    uiRefs.exportCsv.addEventListener('click', () => {
      if (state.summaries.size === 0) return showToast('请先在游戏内打开「牌谱」列表', true);
      downloadBlob(`majsoul_records_${formatFileDate()}.csv`, exportSummariesToCsv(), 'text/csv;charset=utf-8');
      showToast(`已导出 ${state.summaries.size} 条战绩 CSV`);
    });

    uiRefs.exportSumJson.addEventListener('click', () => {
      if (state.summaries.size === 0) return showToast('请先在游戏内打开「牌谱」列表', true);
      const list = Array.from(state.summaries.values()).sort((a, b) => (b.startTime || 0) - (a.startTime || 0));
      downloadBlob(`majsoul_records_${formatFileDate()}.json`, JSON.stringify(list, null, 2));
      showToast(`已导出 ${list.length} 条战绩 JSON`);
    });

    uiRefs.reloadProto.addEventListener('click', async () => {
      showToast('正在重新加载协议...');
      const ok = await discoverAndLoadProto(true);
      showToast(ok ? '协议加载成功！' : '加载失败，请导出诊断日志查看', !ok);
    });

    uiRefs.exportDiag.addEventListener('click', () => {
      const payload = {
        exporterVersion: VERSION,
        origin: PAGE_WIN.location.origin,
        protoLoaded: Boolean(state.pbRoot),
        protoSource: state.protoSource,
        versionHint: state.versionHint,
        liqiUrlHint: state.liqiUrlHint,
        rawQueueLen: state.rawQueue.length,
        summaryCount: state.summaries.size,
        replayCount: state.replays.size,
        seenMethods: Array.from(state.seenMethods),
        logs: state.diagLogs,
      };
      downloadBlob(`majsoul_diag_${formatFileDate()}.json`, JSON.stringify(payload, null, 2));
      showToast('已导出诊断日志（不含任何账号密码）');
    });

    uiRefs.autoScoreChk.checked = state.autoScore;
    uiRefs.autoScoreChk.addEventListener('change', () => {
      state.autoScore = uiRefs.autoScoreChk.checked;
      try { localStorage.setItem(AUTO_SCORE_KEY, state.autoScore ? '1' : '0'); } catch {}
      showToast(state.autoScore ? '已开启捕获牌谱自动 AI 算分' : '已关闭自动算分（可手动点击按钮）');
    });

    uiRefs.clear.addEventListener('click', () => {
      state.summaries.clear();
      state.replays.clear();
      state.aiScores.clear();
      renderUi();
      showToast('已清空本地缓存');
    });

    uiRefs.showToast = showToast;
    renderUi();
  }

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
        return reject(new Error('当前环境不支持 GM_xmlhttpRequest'));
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
            } catch (e) {
              reject(new Error('解析本地服务响应失败'));
            }
          } else {
            let detail = `HTTP ${res.status}`;
            try { detail = JSON.parse(res.responseText).detail || detail; } catch {}
            reject(new Error(detail));
          }
        },
        onerror: () => reject(new Error('无法连接本地魂天道场 (请先启动 start_mortal.bat)')),
        ontimeout: () => reject(new Error('本地算分超时，请稍后重试')),
      });
    });
  }

  async function requestDojoAllSeats(rep, silent = false) {
    const uuid = rep.uuid;
    const prev = state.aiScores.get(uuid);
    if (prev && prev.loading) return;
    state.aiScores.set(uuid, { loading: true, error: null, data: prev ? prev.data : null });
    scheduleUiUpdate();
    try {
      const h = rep.head || {};
      const fname = `雀魂_${formatFileDate(h.startTime)}_${uuid.slice(0, 12)}.json`;
      const data = await gmPostJson(`${DOJO_URL}/api/review_all_seats`, {
        content_b64: utf8ToBase64(JSON.stringify(rep)),
        filename: fname,
      });
      state.aiScores.set(uuid, { loading: false, error: null, data });
      if (!silent && uiRefs) uiRefs.showToast('四家 Mortal-S42 评分完成！');
    } catch (e) {
      state.aiScores.set(uuid, { loading: false, error: e.message || String(e), data: null });
      if (!silent && uiRefs) uiRefs.showToast(e.message || String(e), true);
    }
    scheduleUiUpdate();
  }

  async function requestDojoReviewPng(rep, seat = null) {
    if (uiRefs) uiRefs.showToast('正在生成高清复盘长图...');
    try {
      const h = rep.head || {};
      const fname = `雀魂_${formatFileDate(h.startTime)}_${rep.uuid.slice(0, 12)}.json`;
      const out = await gmPostJson(`${DOJO_URL}/api/review_paipu`, {
        content_b64: utf8ToBase64(JSON.stringify(rep)),
        filename: fname,
        seat,
      });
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
      if (uiRefs) uiRefs.showToast(`已保存高清复盘图：${a.download}`);
    } catch (e) {
      if (uiRefs) uiRefs.showToast(e.message || String(e), true);
    }
  }

  function renderAiScoreHtml(scoreRec) {
    if (!scoreRec) return '';
    if (scoreRec.loading) {
      return `<div class="ai-box"><div class="ai-msg">⏳ 正在调用本地魂天道场 Mortal-S42 计算四家操作分与运气分...</div></div>`;
    }
    if (scoreRec.error) {
      return `<div class="ai-box"><div class="ai-msg err">⚠ ${scoreRec.error}</div></div>`;
    }
    if (!scoreRec.data || !scoreRec.data.seats) return '';
    const rows = scoreRec.data.seats.map((s) => {
      const pCol = s.overall_play >= 85 ? '#4ade80' : (s.overall_play >= 70 ? '#38bdf8' : '#fda4af');
      const lCol = s.overall_luck >= 90 ? '#fde047' : (s.overall_luck >= 75 ? '#f5c542' : (s.overall_luck >= 60 ? '#cbd5e1' : (s.overall_luck >= 45 ? '#c084fc' : '#f87171')));
      const mbHtml = s.macro_bonus
        ? `<span class="ai-mb ${s.macro_bonus > 0 ? 'pos' : 'neg'}" title="${s.macro_tag}">${s.macro_tag}${s.macro_bonus > 0 ? '+' : ''}${s.macro_bonus}</span>`
        : '';
      const shortName = String(s.name || `席${s.seat}`).slice(0, 8);
      return `<tr class="seat-row" data-seat="${s.seat}" title="点击下载 ${s.name} 的高清复盘长图">
        <td><b>${s.rank}位</b></td>
        <td>${shortName}</td>
        <td><b style="color:${pCol};">${s.overall_play}</b>${mbHtml}</td>
        <td><b style="color:${lCol};">${s.overall_luck}</b> <span style="color:${lCol};font-size:10px;">${s.overall_luck_tag}</span></td>
        <td style="color:#94a3b8;">${s.match_rate}% · ${s.bad_moves}恶</td>
      </tr>`;
    }).join('');
    return `<div class="ai-box">
      <table class="ai-tbl">
        <thead><tr><th>顺位</th><th>玩家</th><th>操作分</th><th>运气分</th><th>一致·恶手</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>
      <div class="ai-hint">点击任意玩家行可直接下载该视角高清复盘长图</div>
    </div>`;
  }

  function renderUi() {
    if (!uiRefs) return;
    const protoOk = Boolean(state.pbRoot);
    uiRefs.dot.className = protoOk ? 'dot ok' : 'dot';
    uiRefs.pillText.textContent =
      state.replays.size > 0
        ? `雀魂导出 (${state.replays.size}谱)`
        : state.summaries.size > 0
          ? `雀魂导出 (${state.summaries.size}战绩)`
          : '雀魂导出';

    uiRefs.pill.style.display = state.uiExpanded ? 'none' : 'inline-flex';
    uiRefs.panel.className = state.uiExpanded ? 'panel open' : 'panel';

    uiRefs.protoBadge.className = protoOk ? 'badge ok' : 'badge warn';
    uiRefs.protoBadge.textContent = protoOk
      ? '协议: 已就绪'
      : state.protoLoading
        ? '协议: 加载中...'
        : '协议: 等待中';
    uiRefs.sumBadge.textContent = `战绩: ${state.summaries.size}`;
    uiRefs.repBadge.textContent = `牌谱: ${state.replays.size}`;

    uiRefs.exportCsv.disabled = state.summaries.size === 0;
    uiRefs.exportSumJson.disabled = state.summaries.size === 0;

    // Render replay cards
    const container = uiRefs.replayList;
    container.innerHTML = '';
    const replays = Array.from(state.replays.values()).reverse();
    if (replays.length === 0) {
      const div = document.createElement('div');
      div.className = 'empty';
      div.textContent = '暂无已捕获牌谱 —— 在游戏内点开任意牌谱播放即可捕获';
      container.appendChild(div);
      return;
    }

    for (const rep of replays) {
      const h = rep.head || {};
      const card = document.createElement('div');
      card.className = 'card';

      const playersText = (h.finalResults && h.finalResults.length
        ? h.finalResults.map((p) => `${p.rank}位:${p.nickname}(${p.partPoint1})`)
        : (h.players || []).map((p) => `席${p.seat}:${p.nickname}`)
      ).join(' · ');

      const scoreRec = state.aiScores.get(rep.uuid);
      const isLoading = Boolean(scoreRec && scoreRec.loading);

      card.innerHTML = `
        <div class="card-top">
          <span class="card-room">${h.roomName || '牌谱'} (${rep.roundCount}局)</span>
          <span class="card-time">${h.startTimeText || ''}</span>
        </div>
        <div class="card-players"></div>
        ${renderAiScoreHtml(scoreRec)}
        <div class="btn-row">
          <button class="btn dojo" data-act="ai" ${isLoading ? 'disabled' : ''}>${scoreRec && scoreRec.data ? '🔄 重算四家评分' : '📊 四家AI评分'}</button>
          <button class="btn gold" data-act="png">🖼️ 复盘长图</button>
          <button class="btn primary" data-act="json">完整 JSON</button>
          <button class="btn" data-act="md">复盘 MD</button>
          <button class="btn" data-act="tenhou">天凤格式</button>
        </div>
      `;
      card.querySelector('.card-players').textContent = playersText || rep.uuid;

      const fnameBase = `雀魂_${formatFileDate(h.startTime)}_${rep.uuid.slice(0, 12)}`;
      card.querySelector('[data-act="ai"]').addEventListener('click', () => {
        requestDojoAllSeats(rep, false);
      });
      card.querySelector('[data-act="png"]').addEventListener('click', () => {
        requestDojoReviewPng(rep, null);
      });
      card.querySelectorAll('tr.seat-row').forEach((tr) => {
        tr.addEventListener('click', () => {
          requestDojoReviewPng(rep, Number(tr.dataset.seat));
        });
      });
      card.querySelector('[data-act="json"]').addEventListener('click', () => {
        downloadBlob(`${fnameBase}.json`, JSON.stringify(rep, null, 2));
        uiRefs.showToast(`已导出 ${fnameBase}.json`);
      });
      card.querySelector('[data-act="md"]').addEventListener('click', () => {
        downloadBlob(`${fnameBase}.md`, exportReplayToMarkdown(rep), 'text/markdown;charset=utf-8');
        uiRefs.showToast(`已导出 ${fnameBase}.md`);
      });
      card.querySelector('[data-act="tenhou"]').addEventListener('click', () => {
        try {
          const th = convertReplayToTenhou(rep);
          const thName = `天凤_${formatFileDate(h.startTime)}_${rep.uuid.slice(0, 12)}.json`;
          downloadBlob(thName, JSON.stringify(th));
          uiRefs.showToast(`已导出 ${thName}`);
        } catch (e) {
          uiRefs.showToast(e.message || String(e), true);
        }
      });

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

  // Fallback: if passive interception didn't see liqi.json within 6s (e.g. cached), actively fetch it
  setTimeout(() => {
    if (!state.pbRoot) {
      discoverAndLoadProto(false);
    }
  }, 6000);
})();
