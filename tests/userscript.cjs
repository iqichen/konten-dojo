const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const script = fs.readFileSync(require.resolve("../integrations/konten-dojo.user.js"), "utf8");
const noop = () => {};
const rep = {uuid:"demo", head:{accountId:9, players:[{accountId:9,seat:2}],roomName:"玉之间·半庄"}};
const seat = {seat:2, name:"玩家<2>", rank:1, overall_play:85, overall_luck:60, bad_moves:1, match_rate:91,
  rounds:[{idx:1,label:"东一局",bad_moves:[{turn:3,ev_idx:12,actual_idx:126,actual_id:524,best_idx:135,best_id:265,relative_pt:-.085,q_loss:0.57}]}]};
const review = {model_tag:"satori-3.0", seats:[seat,...[0,1,3].map((seat,i)=>({seat,rank:i+2,name:`玩家${seat}`,bad_moves:0}))],
  paipu_id:"cached", archived_id:"存档 /+?"};
const job = {url:"http://127.0.0.1:8765/?import_job=demo"};

function browser({download,statuses=[],blocked=false,fetchOnly=false,reply=review,size,jobReply=job,
  health={model_tag:"satori-3.0",userscript_version:"5.1"},healthStatuses=[]}={}) {
  const probes = [];
  const storage = new Map([["kd_panel_size",JSON.stringify(size)]]);
  const listeners = {};
  const requests = [], opened = [], menu = new Map(), nodes = {};
  const node = () => ({style:{setProperty(k,v){this[k]=v}},classList:{add:noop,remove:noop}});
  const handle = {dataset:{dir:"se"},setPointerCapture:noop,hasPointerCapture:()=>true};
  nodes.section = {...node(),querySelectorAll:()=>[handle]};
  const root = {querySelector:key=>nodes[key] ||= node()};
  const host = {...node(), dataset:{},offsetWidth:436,offsetHeight:320,attachShadow:()=>root};
  const document = {createElement:()=>host,body:{appendChild:noop},contains:()=>true};
  function respond(url,data,method,timeout) {
    const probing = url.endsWith("/api/health");
    if (probing) probes.push({url,method,data,timeout});
    else requests.push([new URL(url).pathname,JSON.parse(data)]);
    const status = (probing ? healthStatuses : statuses).shift() ?? 200;
    const responseText = JSON.stringify(status >= 400 ? {detail:"服务错误"} : probing ? health :
      url.endsWith("/review_all_seats") ? reply : jobReply);
    return {status,responseText,ok:status===200,text:async()=>responseText};
  }
  const window = {XMLHttpRequest:class {}, WebSocket:class {},addEventListener:(name,fn)=>listeners[name]=fn,innerWidth:1200,innerHeight:800,
    open(url){ opened.push(url); return blocked ? null : {}; },
    async fetch(url,opts) {return respond(url,opts.body,opts.method)}};
  const context = vm.createContext({
    localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
    window,document,console:{error:noop,warn:noop,log:noop}, TextEncoder,btoa,clearTimeout:noop,setTimeout:noop,setInterval:noop,
    GM_registerMenuCommand:(name,cb)=>menu.set(name,cb),
    GM_xmlhttpRequest:fetchOnly ? undefined : ({url,data,method,timeout,onload,onerror})=>{
      if (download && method === "GET" && !url.endsWith("/api/health")) return download({onload,onerror});
      const response = respond(url,data,method,timeout);
      if (response.status === 0) onerror(); else onload(response);
    }
  });
  vm.runInContext(script.replace("  ensureMounted();",`  globalThis.api = {state,VERSION,MAX_CACHED_REPLAYS,
    requestDojoAllSeats,playScoreColor,renderLuck,renderActionPill,sendToDojo,openReview,showToast,cacheReplay,replayOptionLabel,
    handleSingleRecordResponse,handleBinaryFrame,drainRawQueue,pendingBySocket,renderUi,ensureMounted};
    showToast("before mount",true);
    ensureMounted();`),context);
  return {...context.api,requests,probes,opened,nodes,menu,root,host,window,toast:nodes["#toast"],
    listeners,handle,storage,click:(dataset,button={})=>nodes.section.onclick({target:{closest:()=>({dataset,setAttribute:noop,...button})}})};
}

test("operation scores use four color bands", () => {
  const {playScoreColor} = browser();
  assert.deepEqual([85,84,75,74,62,61].map(playScoreColor),
    ["#f5b95b","#5eead4","#5eead4","#e4f2ec","#e4f2ec","#f87171"]);
});

const settle = () => new Promise(resolve => setImmediate(resolve));

test("mount probes health once before replay capture and announces updates and model mismatch",async()=>{
  for (const fetchOnly of [false,true]) {
    const health = {userscript_version:"5.2",model_tag:"satori-2.0<old>"};
    const api = browser({health,fetchOnly});
    api.ensureMounted();
    api.listeners.load();
    await settle();
    assert.deepEqual(api.probes,[{url:"http://127.0.0.1:8765/api/health",method:"GET",
      data:undefined,timeout:fetchOnly ? undefined : 3000}]);
    assert.equal(api.requests.length,0);
    assert.equal(api.state.dojoOnline,true);
    assert.equal(api.state.serverScriptVersion,"5.2");
    assert.equal(api.state.serverModelTag,health.model_tag);
    assert.equal(api.nodes.section.hidden,false);
    assert.equal(api.nodes["#upd"].hidden,false);
    assert.match(api.nodes["#upd"].innerHTML,/发现新版 v5\.2[^]*本地一键更新/);
    assert.match(api.nodes.main.innerHTML,/模型不匹配[^]*satori-2\.0&lt;old&gt;[^]*Satori 3\.0/);
  }
});

test("offline health waits for manual refresh and stops probing once online",async()=>{
  const api = browser({healthStatuses:[0,200]});
  api.state.pbRoot = {};
  await settle();
  assert.equal(api.state.dojoOnline,false);
  assert.equal(api.probes.length,1);
  api.click({act:"refresh"});
  await settle();
  assert.equal(api.state.dojoOnline,true);
  assert.equal(api.nodes["#upd"].hidden,true);
  api.click({act:"refresh"});
  await settle();
  assert.equal(api.probes.length,2);
});

test("archive failure or absent id offers JSON backup and retries with the original replay",async()=>{
  for (const failure of [{archive_ok:false,archive_error:"<磁盘已满>"},{archived_id:"  "},{archived_id:null}]) {
    const reply = {...review,...failure};
    const api = browser({reply});
    api.cacheReplay(rep);
    await api.requestDojoAllSeats(rep);
    api.renderUi();
    assert.match(api.nodes.main.innerHTML,/评分已完成，但牌谱归档失败[^]*「导出 JSON」[^]*重新归档/);
    if (failure.archive_error) assert.match(api.nodes.main.innerHTML,/&lt;磁盘已满&gt;/);
    assert.match(api.nodes.footer.innerHTML,/data-act="open"[^>]*disabled/);
    Object.assign(reply,{archive_ok:true,archived_id:"saved"});
    await api.click({act:"archive"});
    assert.deepEqual(api.requests[1],api.requests[0]);
    api.renderUi();
    assert.doesNotMatch(api.nodes.main.innerHTML,/重新归档/);
    api.click({act:"open"});
    assert.match(api.opened[0],/review=saved/);
  }
});

test("failed refresh keeps the same visible review and reports the error",async()=>{
  const api = browser({statuses:[200,500]});
  api.state.pbRoot = {};
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  api.click({seat:"2"});
  const previous = api.state.aiScores.get(rep.uuid).data;
  const pending = api.click({act:"refresh"});
  const rec = api.state.aiScores.get(rep.uuid);
  assert.equal(rec.loading,true);
  assert.equal(rec.data,previous);
  assert.equal(api.nodes["#status"].textContent,"重评中…");
  assert.match(api.nodes.main.innerHTML,/东一局/);
  await pending;
  api.renderUi();
  assert.equal(rec.loading,false);
  assert.equal(rec.data,previous);
  assert.match(api.nodes.main.innerHTML,/东一局/);
  assert.equal(api.toast.className,"show err");
  assert.match(api.toast.textContent,/服务错误/);
});

test("pre-protobuf queue keeps the latest 400 frames and warns until capture succeeds",()=>{
  const api = browser();
  const socket = {};
  for (let i=0;i<400;i++) api.handleBinaryFrame(socket,"in",Uint8Array.of(i));
  assert.equal(api.state.droppedFrames,0);
  for (let i=0;i<3;i++) api.handleBinaryFrame(socket,"in",Uint8Array.of(99));
  assert.equal(api.state.rawQueue.length,400);
  assert.equal(api.state.rawQueue[0].bytes[0],3);
  assert.equal(api.state.rawQueue.at(-1).bytes[0],99);
  assert.equal(api.state.droppedFrames,3);
  api.renderUi();
  assert.match(api.nodes.main.innerHTML,/抓谱缓冲溢出，请重新打开回放/);
  api.cacheReplay(rep);
  api.renderUi();
  assert.doesNotMatch(api.nodes.main.innerHTML,/抓谱缓冲溢出/);
});

test("detail metrics and native losses follow the requested job",async()=>{
  const player = {...seat,decisions:90,unscored_decisions:2,macro_tag:"<稳健>",macro_bonus:3};
  const api = browser({reply:{...review,seats:[player]},jobReply:job});
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  api.click({seat:"2"});
  assert.match(api.nodes.main.innerHTML,/妙手率 91%[^]*决策数 90[^]*未计入步数 2[^]*宏观评价 &lt;稳健&gt; \+3/);
  assert.doesNotMatch(api.nodes.main.innerHTML,/牌山模式/);
  await api.click({mode:"play",index:"0"});
  const payload = api.requests.at(-1)[1];
  assert.equal(payload.wall_mode,undefined);
  assert.equal(payload.items[0].q_loss,0.57);
  assert.equal(payload.items[0].relative_pt,-0.085);
  const current = api.state.aiScores.get(rep.uuid).data.seats[0];
  current.unscored_decisions = 0;
  api.renderUi();
  assert.doesNotMatch(api.nodes.main.innerHTML,/未计入步数/);
  delete current.unscored_decisions;
  current.unscored = [{}];
  api.renderUi();
  assert.match(api.nodes.main.innerHTML,/未计入步数 1/);
  await api.click({act:"mistakes"});
  assert.equal(api.requests.at(-1)[1].wall_mode,undefined);
});

test("round picks default to all checked and filter actionable mistakes only, independently of single-move imports",async()=>{
  const move = seat.rounds[0].bad_moves[0];
  const rounds = [[12,13],[14,null],[15],[]].map((events,idx)=>({idx,label:String(idx),
    bad_moves:events.map(ev_idx=>({...move,ev_idx}))}));
  const api = browser({reply:{...review,seats:[{...seat,rounds},...review.seats.slice(1)]}});
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  api.click({seat:"2"});
  assert.equal(api.nodes.main.innerHTML.match(/data-pick=/g).length,3);
  assert.equal(api.nodes.main.innerHTML.match(/data-pick="[^"]+"[^>]+checked>/g).length,3);
  const pick = (idx,checked=true)=>api.nodes.section.onchange({target:{dataset:{pick:String(idx)},checked}});
  async function check(events) {
    assert.ok(api.nodes.footer.innerHTML.includes("错题集（"+events.length+"）"));
    if (!events.length) return;
    await api.click({act:"mistakes"});
    assert.deepEqual(api.requests.at(-1)[1].items.map(m=>m.ev_idx),events);
  }
  await check([12,13,14,15]);
  pick(1,false);
  await check([12,13,15]);
  await api.click({mode:"puzzle",index:"2"});
  assert.equal(api.requests.at(-1)[1].items[0].ev_idx,14);
  pick(2,false);
  await check([12,13]);
  pick(0,false);
  await check([]);
  pick(2,true);
  await check([15]);
  api.click({seat:"0"});
  api.click({seat:"2"});
  await check([12,13,14,15]);
  pick(2,false);
  api.click({act:"back"});
  await check([12,13,14,15]);
});

test("resize ends on cancel or lost capture and ignores unrelated pointers",()=>{
  const {host,handle,storage} = browser();
  host.getBoundingClientRect = () => ({width:432,height:320,right:1100,top:80});
  const down = {button:0,pointerId:1,clientX:0,clientY:0,stopPropagation:noop};
  handle.onpointerdown(down);
  handle.onpointercancel({pointerId:2});
  handle.onpointermove({...down,clientX:50,clientY:60});
  handle.onpointercancel(down);
  const saved = () => JSON.parse(storage.get("kd_panel_size"));
  assert.deepEqual(saved(),{width:482,overviewHeight:380,detailHeight:null});
  handle.onpointerdown({...down,pointerId:2});
  handle.onlostpointercapture(down);
  handle.onpointermove({...down,pointerId:2,clientX:80,clientY:30});
  handle.onlostpointercapture({pointerId:2});
  assert.deepEqual(saved(),{width:512,overviewHeight:350,detailHeight:null});
});

test("shared width and per-view heights survive viewport changes and settings preserve main scroll",()=>{
  const {nodes,click,cacheReplay,state,window,listeners} = browser({
    size:{width:620,overviewHeight:380,detailHeight:690}
  });
  cacheReplay(rep);
  state.aiScores.set(rep.uuid,{data:review});
  nodes["#pill"].onclick({});
  const {style} = nodes.section;
  const dimensions = () => [style.width,style.height];
  assert.deepEqual(dimensions(),["620px","380px"]);
  click({seat:"2"});
  assert.deepEqual(dimensions(),["620px","690px"]);
  Object.assign(window,{innerWidth:320,innerHeight:250});
  listeners.resize();
  assert.deepEqual(dimensions(),["308px","230px"]);
  Object.assign(window,{innerWidth:1200,innerHeight:800});
  listeners.resize();
  assert.deepEqual(dimensions(),["620px","690px"]);
  nodes.main.scrollTop = 123;
  Object.defineProperty(nodes.main,"innerHTML",{writable:false});
  click({act:"menu"});
  click({opacity:"85"});
  assert.match(nodes["#menu"].innerHTML,/data-opacity="85" aria-pressed="true"/);
  click({act:"menu"});
  assert.equal(nodes.main.scrollTop,123);
  Object.defineProperty(nodes.main,"innerHTML",{writable:true});
  click({act:"back"});
  assert.deepEqual(dimensions(),["620px","380px"]);
});

test("stale actions are harmless and replay labels preserve zero points",()=>{
  const api = browser();
  for (const action of [{act:"open"},{act:"export"},{act:"mistakes"},{mode:"puzzle",index:"0"}]) api.click(action);
  assert.equal(api.requests.length,0);
  assert.equal(api.opened.length,0);
  assert.equal(api.replayOptionLabel({uuid:"unknown"}),"unknown");
  const label = partPoint1 => api.replayOptionLabel({head:{roomName:"  ",finalResults:[{rank:4,partPoint1}]}});
  assert.equal(label(0),"4位 0");
  assert.equal(label(null),"4位");
});

test("5.1 mounts a compact panel with Pages update URL, inline settings tray and local update banner",async()=>{
  const api = browser();
  assert.equal(api.VERSION,"5.1");
  assert.match(script,/@name\s+魂天道场 · 雀魂复盘\s*$/m);
  assert.match(script,/@version\s+5\.1\s*$/m);
  assert.match(script,/@updateURL\s+https:\/\/iqichen\.github\.io\/konten-dojo\/konten-dojo\.user\.js\s*$/m);
  assert.match(script,/@downloadURL\s+https:\/\/iqichen\.github\.io\/konten-dojo\/konten-dojo\.user\.js\s*$/m);
  assert.equal(fs.readFileSync(require.resolve("../scripts/konten-dojo.user.js"),"utf8"),script);
  assert.equal(fs.readFileSync(require.resolve("../docs/konten-dojo.user.js"),"utf8"),script);
  assert.match(script,/<strong class="brand-title">魂天道场·雀魂助手<\/strong>/);
  assert.match(script,/data-act="refresh"[^>]*>↻</);
  assert.match(script,/data-act="collapse"[^>]*>−</);
  assert.doesNotMatch(script,/GM_registerMenuCommand|uiRefs\.showToast|qh-url-input|tenhou|天凤|attachEdgeResizer|type="range"|接管|一致率/i);
  assert.equal(api.menu.size,0);
  assert.equal(api.nodes["#menu"].hidden,true);
  api.click({act:"menu"});
  assert.equal(api.nodes["#menu"].hidden,false);
  assert.match(api.nodes["#menu"].innerHTML,/不透明度[^]*95%[^]*85%[^]*70%[^]*重置位置与尺寸/);
  api.click({opacity:"70"});
  assert.equal(api.host.style["--bg-alpha"],"0.7");
  api.click({act:"reset"});
  assert.equal(api.nodes["#menu"].hidden,true);
  assert.equal(api.nodes.section.style.width,"");
  assert.equal(api.nodes.section.style.height,"");
  assert.equal(api.nodes["#status"].textContent,"等待打开牌谱");
  api.state.pbRoot = {};
  api.renderUi();
  assert.match(api.nodes["#meta"].innerHTML,/牌谱监听就绪/);
  assert.equal(api.nodes["#status"].textContent,"等待打开牌谱");
  assert.match(api.renderActionPill(45,"跳过"),/>过</);
  assert.match(api.renderActionPill(13,"切五筒（手切）"),/>5筒（手切）</);
  assert.match(api.renderActionPill(113,"立直·切五筒（摸切）"),/>立直切5筒（摸切）</);
  // Local update banner appears only when backend advertises a newer version (semver-aware).
  assert.equal(api.nodes["#upd"].hidden,true);
  const updApi = browser({reply:{...review,userscript_version:"5.10"}});
  updApi.cacheReplay(rep);
  await updApi.requestDojoAllSeats(rep);
  updApi.renderUi();
  assert.equal(updApi.nodes["#upd"].hidden,false);
  assert.match(updApi.nodes["#upd"].innerHTML,/发现新版 v5\.10[^]*本地一键更新/);
  updApi.click({act:"update"});
  assert.equal(updApi.opened.pop(),"http://127.0.0.1:8765/konten-dojo.user.js");
  updApi.click({act:"dismiss-update"});
  assert.equal(updApi.nodes["#upd"].hidden,true);
});

test("overview, seat switch, detail actions, selected review URL and collapse",async()=>{
  const api = browser(), {nodes,click} = api;
  api.cacheReplay({...rep,uuid:"older"});
  api.cacheReplay(rep);
  const pending = api.requestDojoAllSeats(rep);
  api.renderUi();
  assert.equal(nodes["#status"].textContent,"评分中…");
  assert.equal(api.host.dataset.loading,"true");
  await pending;
  nodes["#pill"].onclick({});
  assert.equal(nodes["#status"].textContent,"本地在线");
  assert.equal(api.host.dataset.loading,"false");
  assert.match(nodes["#meta"].innerHTML,/select[^]*1位 · 85分 · 玉半[^]*Satori 3\.0/);
  assert.match(nodes.main.innerHTML,/操作分[^]*运气分[^]*妙手率[^]*恶手[^]*玩家&lt;2&gt;[^]*本家[^]*91%/);
  assert.equal(nodes.main.innerHTML.match(/data-seat=/g).length,4);
  assert.match(nodes.footer.innerHTML,/错题集（1）[^]*导出 JSON[^]*在道场打开/);
  click({act:"mistakes"});
  assert.equal(api.requests.at(-1)[1].mode,"mistakes");
  assert.equal(api.requests.at(-1)[1].pov_seat,2);
  click({seat:"2"});
  assert.match(nodes.main.innerHTML,/← 四家[^]*det-rk">1<[^]*操作分[^]*85[^]*恶手[^]*1[^]*东一局[^]*立直切9索[^]*立直切赤5筒[^]*-0\.085 pt[^]*何切[^]*转全局/);
  click({mode:"play",index:"0"});
  const [path,payload] = api.requests.at(-1);
  assert.equal(path,"/api/majsoul_import_job");
  assert.equal(payload.mode,"play");
  assert.equal(payload.items[0].ev_idx,12);
  assert.equal(payload.items[0].actual_id,524);
  assert.equal(payload.items[0].best_id,265);
  click({seat:"0"});
  assert.match(nodes.main.innerHTML,/本场没有恶手/);
  click({act:"open"});
  assert.equal(api.opened.pop(),`http://127.0.0.1:8765/?review=${encodeURIComponent(review.archived_id)}&seat=0`);
  api.openReview({paipu_id:"a&b"},2);
  api.openReview({...review,archive_ok:false},2);
  assert.equal(api.opened.length,0);
  click({act:"back"});
  click({act:"collapse"});
  assert.equal(nodes.section.hidden,true);
  assert.match(nodes["#pill"].innerHTML,/^<img class="logo"[^>]+>$/);
  assert.match(nodes["#pill"].title,/操作分 85/);
  nodes.section.onchange({target:{value:"older"}});
  assert.equal(api.state.activeReplayUuid,"older");
  assert.equal(api.state.activeReviewSeat,null);
});

test("both logo images use the exact isolated @icon resource",()=>{
  const {root,nodes} = browser();
  const icon = script.match(/@icon\s+(data:image\/svg\+xml;utf8,\S+)/)[1];
  const logo = `<img class="logo" src="${icon}" width="21" height="24" alt="" />`;
  assert.ok(root.innerHTML.includes("<header>"+logo));
  assert.ok(nodes["#pill"].innerHTML.startsWith(logo));
  assert.doesNotMatch(script,/<(?:svg|linearGradient)\b|url\(#kd[bg]\)/i);
});

test("action chips preserve tile, declaration, call and pass labels",()=>{
  const {renderActionPill,root} = browser();
  for (const [idx,kind,text,label] of [
    [8,"m","9万"],[9,"p","1筒"],[26,"s","9索"],[27,"z","东"],
    [34,"aka","赤5万"],[35,"aka","赤5筒"],[36,"aka","赤5索"],
    [37,"reach","立直"],[100,"reach","立直切1万"],[135,"reach","立直切赤5筒"],
    [38,"call","吃3万","吃三万 (123m)"],[41,"call","碰东","碰东"],[42,"call","杠"],
    [45,"pass","过","跳过"],[null,"unknown","&lt;牌&gt;","<牌>"]
  ]) {
    const html = renderActionPill(idx,label);
    assert.ok(html.includes(`class="tile ${kind}"`) && html.endsWith(`>${text}</span>`),html);
  }
  for (const [kind,color] of Object.entries({m:"#fcd34d",p:"#7dd3fc",s:"#6ee7b7",z:"#d8b4fe",aka:"#fca5a5"}))
    assert.ok(root.innerHTML.includes(`.tile.${kind} { color:${color}`));
});

test("rounds toggle independently and practice imports use flat indices across hidden moves",async()=>{
  const move = seat.rounds[0].bad_moves[0];
  const player = {...seat,score:36700,bad_moves:3,luck_version:2,luck_summary:["里宝×2"],rounds:[
    {idx:1,label:"东1局",delta:0,play_score:90,bad_moves:[]},
    {idx:2,label:"东2局",delta:8000,play_score:78,luck_score:80,luck_version:2,luck_tag:"好运",luck_summary:["一发"],
      bad_moves:[move,{...move,ev_idx:19}]},
    {idx:4,label:"东3局",delta:-2000,play_score:52,bad_moves:[{...move,ev_idx:28}]}
  ]};
  const api = browser({reply:{...review,seats:[player,...review.seats.slice(1)]}});
  const {click,nodes,state} = api;
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  nodes["#pill"].onclick({});
  click({seat:"2"});
  const html = nodes.main.innerHTML;
  assert.match(html,/1位 玩家&lt;2&gt;[^]*终局 36,700 · 妙手率 91%[^]*恶手<\/span><b class="bad">3<[^]*里宝×2/);
  assert.match(html,/收支[^]*东1局[^]*class="muted">0<[^]*东2局[^]*\+8,000[^]*title="一发">80<small>好运[^]*东3局[^]*-2,000/);
  assert.doesNotMatch(html,/data-round="1"/);
  assert.match(html,/data-round="2" aria-expanded="true"[^]*data-round="4" aria-expanded="false"[^]*class="rd-bads" hidden/);
  function toggle(round,open) {
    const body = {hidden:open};
    const attrs = {};
    click({round},{nextElementSibling:body,setAttribute:(k,v)=>attrs[k]=v});
    assert.equal(attrs["aria-expanded"],String(open));
    assert.equal(body.hidden,!open);
    assert.equal(state.expandedRounds.has(Number(round)),open);
  }
  toggle("4",true);
  toggle("2",false);
  api.renderUi();
  assert.match(nodes.main.innerHTML,/data-round="2" aria-expanded="false"[^]*data-round="4" aria-expanded="true"/);
  const last = nodes.main.innerHTML.split('data-round="4"')[1];
  for (const mode of ["puzzle","play"]) {
    const index = last.match(new RegExp(`data-mode="${mode}" data-index="(\\d+)"`))[1];
    assert.equal(index,"2");
    await click({mode,index});
    const payload = api.requests.at(-1)[1];
    assert.equal(payload.mode,mode);
    assert.equal(payload.pov_seat,2);
    assert.deepEqual(payload.items.map(m=>[m.round_idx,m.ev_idx]),[[4,28]]);
  }
  click({seat:"0"});
  assert.equal(state.expandedRounds.size,0);
  click({seat:"2"});
  assert.deepEqual([...state.expandedRounds],[2]);
});

test("flat bad moves remain actionable without round reports",async()=>{
  for (const rounds of [undefined,[]]) {
    const player = {...seat,rounds,bad_moves:[{...seat.rounds[0].bad_moves[0],round_idx:7,label:"南2局"}]};
    const api = browser({reply:{...review,seats:[player]}});
    api.cacheReplay(rep);
    await api.requestDojoAllSeats(rep);
    api.click({seat:"2"});
    assert.match(api.nodes.main.innerHTML,/南2局[^]*3巡[^]*data-mode="puzzle" data-index="0"/);
    await api.click({mode:"puzzle",index:"0"});
    assert.equal(api.requests.at(-1)[1].items[0].round_idx,7);
  }
});

test("Luck v2 filters legacy neutral values and escapes tier summaries",()=>{
  const {renderLuck} = browser();
  for (const overall of [true,false]) {
    for (const score of [null,50,"50"]) assert.equal(renderLuck({overall_luck:score,luck_score:score},overall),"—");
    for (const [score,color] of [[80,"#fde047"],[79,"#4ade80"],[62,"#4ade80"],[61,"#cbd5e1"],[50,"#cbd5e1"],
      [39,"#cbd5e1"],[38,"#fb923c"],[21,"#fb923c"],[20,"#f87171"]]) {
      const row = {luck_version:2,overall_luck:score,luck_score:score,luck_summary:["里宝×2","<一发>"],overall_luck_tag:"平常",luck_tag:"平常"};
      for (const detail of [true,false]) {
        const html = renderLuck(row,overall,detail);
        for (const part of [score,color,"平常","里宝×2","&lt;一发&gt;"]) assert.ok(html.includes(part),html);
      }
    }
  }
});

test("only expired cached imports retry once with the original UTF-8 replay",async()=>{
  for (const fetchOnly of [true,false]) for (const status of [404,410,500,403]) {
    for (const mode of ["puzzle","play","mistakes"]) {
      const api = browser({statuses:[status],fetchOnly});
      await api.sendToDojo(rep,review,seat,mode,[{round_idx:1,ev_idx:12}]);
      const retry = status===404;
      assert.equal(api.requests.length,retry ? 2 : 1);
      assert.equal(api.requests[0][1].paipu_id,"cached");
      assert.equal(api.requests[0][1].content_b64,null);
      assert.deepEqual(api.opened,retry ? [job.url] : []);
      if (!retry) continue;
      const [path,full] = api.requests[1];
      assert.equal(path,"/api/majsoul_import_job");
      assert.equal(full.mode,mode);
      assert.equal(full.pov_seat,2);
      assert.equal(full.paipu_id,null);
      assert.equal(full.model_tag,"satori-3.0");
      assert.deepEqual(JSON.parse(Buffer.from(full.content_b64,"base64")),rep);
    }
  }
  const api = browser({statuses:[404]});
  await api.sendToDojo(rep,{...review,paipu_id:null},seat,"play",[{}]);
  assert.equal(api.requests.length,1);
  const expired = browser({statuses:[404,404]});
  await expired.sendToDojo(rep,review,seat,"play",[{}]);
  assert.equal(expired.requests.length,2);
  assert.equal(expired.opened.length,0);
});

test("no network retry, honest offline state, blocked popups and model mismatch",async()=>{
  const api = browser({statuses:[0,0]});
  api.cacheReplay(rep);
  await api.sendToDojo(rep,review,seat,"play",[{}]);
  assert.equal(api.requests.length,1);
  await api.requestDojoAllSeats(rep);
  api.renderUi();
  assert.equal(api.nodes["#status"].textContent,"已读取牌谱 · 道场离线");
  const blocked = browser({blocked:true});
  await blocked.sendToDojo(rep,review,seat,"play",[{}]);
  assert.equal(blocked.toast.textContent,"浏览器拦截了新标签页，请允许弹出窗口");
  assert.equal(blocked.toast.className,"show err");
  blocked.showToast("就绪");
  assert.equal(blocked.toast.className,"show");
  const stale = browser({reply:{...review,model_tag:"Satori 1.0"}});
  await stale.requestDojoAllSeats(rep);
  assert.match(stale.state.aiScores.get(rep.uuid).error,/Satori 3\.0/);
});

test("queued WebSocket frames retain socket identity, consume once and expire",()=>{
  const api = browser(), a = {}, b = {};
  const send = (socket,id,method)=>api.handleBinaryFrame(socket,"out",Uint8Array.of(2,id,0,method));
  send(a,7,1);
  send(b,7,2);
  api.state.pbRoot = {lookupType:()=>({decode:bytes=>({name:`method${bytes[0]}`})})};
  api.drainRawQueue();
  const first = api.pendingBySocket.get(a), second = api.pendingBySocket.get(b);
  assert.equal(first.get(7).methodName,"method1");
  assert.equal(second.get(7).methodName,"method2");
  api.handleBinaryFrame(a,"in",Uint8Array.of(3,7,0));
  assert.equal(first.size,0);
  assert.equal(second.size,1);
  second.get(7).ts -= 61000;
  send(b,8,3);
  assert.deepEqual([...second.keys()],[8]);
});

test("incomplete protobuf events never reach Satori and complete records retain the wire format",async()=>{
  const pending = [];
  const api = browser({download:req=>pending.push(req)});
  const response = {toObject:()=>({head:{uuid:"game"},data:Uint8Array.of(9)})};
  let records = [];
  const types = ["RecordNewRound","RecordDiscardTile","RecordNoTile"];
  const hand = Array(13).fill("1p");
  const start = {paishan:"wall",tiles0:[...hand,"2s"],tiles1:hand,tiles2:hand,tiles3:hand};
  api.state.pbRoot = {lookupType(name) {
    if (name === "lq.GameDetailRecords") return {decode:()=>({records})};
    if (name === "lq.Wrapper") return {decode:([id])=>({name:".lq."+types[id],data:id})};
    return {decode:id=>id,toObject:id=>id===0 ? start : {seat:0,tile:"2s"}};
  }};
  for (const ids of [[],[1],[0,1],[0,2,0]]) {
    records = ids.map(i=>Uint8Array.of(i));
    await api.handleSingleRecordResponse(response,{});
    assert.match(api.toast.textContent,/牌谱不完整/);
    assert.equal(api.requests.length,0);
    assert.equal(api.state.replays.size,0);
  }
  records = types.map((_,i)=>Uint8Array.of(i));
  const slow = {toObject:()=>({head:{uuid:"old"},dataUrl:"https://example.org/record"})};
  const lateSuccess = api.handleSingleRecordResponse(slow,{});
  const lateFailure = api.handleSingleRecordResponse(slow,{});
  await api.handleSingleRecordResponse(response,{});
  assert.equal(api.requests.length,1);
  const [url,payload] = api.requests[0];
  assert.equal(url,"/api/review_all_seats");
  const game = JSON.parse(Buffer.from(payload.content_b64,"base64"));
  assert.equal(game.uuid,"game");
  assert.equal(game.exporterVersion,"5.1");
  assert.deepEqual(game.actions.map(a=>a.type),types);
  assert.equal(game.actions[0].data.paishan,"wall");
  assert.equal(game.rounds[0].index,1);
  assert.equal(game.rounds[0].initialHands.length,4);
  assert.deepEqual(game.rounds[0].events,game.actions);
  api.state.activeReviewSeat = 2;
  api.state.excludedRounds.add(1);
  pending[0].onload({status:200,response:Uint8Array.of(9).buffer});
  pending[1].onerror(new Error("stale"));
  await Promise.all([lateSuccess,lateFailure]);
  assert.equal(api.state.activeReplayUuid,"game");
  assert.equal(api.state.activeReviewSeat,2);
  assert.deepEqual([...api.state.excludedRounds],[1]);
  assert.equal(api.state.captureError,"");
  assert.equal(api.requests.length,1);
});

test("both FIFO caches protect the active entry even with late review responses",async()=>{
  const api = browser(), pending = [];
  assert.equal(api.MAX_CACHED_REPLAYS,20);
  for (let i=0;i<20;i++) {
    const replay = {uuid:String(i)};
    api.cacheReplay(replay);
    pending.push(api.requestDojoAllSeats(replay));
  }
  api.cacheReplay({uuid:"20"});
  pending.push(api.requestDojoAllSeats({uuid:"20"}));
  await Promise.all(pending);
  for (const cache of [api.state.replays,api.state.aiScores]) {
    assert.equal(cache.size,20);
    assert.ok(!cache.has("0") && cache.has("20"));
  }
  // Re-select the oldest entry while another replay arrives in the background.
  api.state.replays.set("21",{uuid:"21"});
  api.cacheReplay({uuid:"1"});
  await api.requestDojoAllSeats({uuid:"21"});
  for (const cache of [api.state.replays,api.state.aiScores]) {
    assert.equal(cache.size,20);
    assert.ok(cache.has("1") && cache.has("21") && !cache.has("2"));
  }
  await api.requestDojoAllSeats({uuid:"22"});
  assert.equal(api.state.aiScores.size,20);
  assert.ok(api.state.aiScores.has("1") && !api.state.aiScores.has("3"));
});

test("published copies match and missing pt explicitly requests a rescore", async () => {
  for (const dir of ["docs","scripts"]) {
    assert.equal(fs.readFileSync(__dirname+"/../"+dir+"/konten-dojo.user.js","utf8"),script);
  }
  const reply = structuredClone(review);
  delete reply.seats[0].rounds[0].bad_moves[0].relative_pt;
  const api = browser({reply});
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  api.nodes["#pill"].onclick({});
  api.click({seat:"2"});
  assert.match(api.nodes.main.innerHTML,/请用 Satori 3.0 重评/);
  assert.doesNotMatch(api.nodes.main.innerHTML,/ΔQ|-0\.57/);
});

test("refresh keeps exclusions for surviving rounds and checkboxes remain above faded rows",async()=>{
  const api = browser();
  api.cacheReplay(rep);
  await api.requestDojoAllSeats(rep);
  api.state.activeReviewSeat = 2;
  api.nodes.section.onchange({target:{dataset:{pick:"1"},checked:false}});
  api.state.excludedRounds.add(99);
  await api.requestDojoAllSeats(rep);
  assert.deepEqual([...api.state.excludedRounds],[1]);
  api.nodes.section.onchange({target:{dataset:{pick:"1"},checked:true}});
  assert.equal(api.state.excludedRounds.size,0);
  assert.match(script,/\.round input \{[^}]*z-index:\s*2/);
  assert.match(script,/section \{[^}]*overflow:hidden/);
  assert.match(script,/main \{[^}]*overflow:auto[^}]*margin-right:11px/);
});

test("drag and resize share one pointer and release on pointerup or blur",()=>{
  const {host,nodes,handle,listeners} = browser();
  host.getBoundingClientRect = ()=>({width:432,height:320,right:1100,top:80});
  const captures = [];
  const header = nodes.header;
  for (const el of [header,handle]) {
    el.setPointerCapture = id=>captures.push(id);
    el.hasPointerCapture = ()=>true;
  }
  const a = {button:0,pointerId:1,clientX:10,clientY:10,target:{closest:()=>null},stopPropagation:noop};
  const b = {...a,pointerId:2};
  header.onpointerdown(a);
  header.onpointerdown(b);
  header.onpointerup(b);
  handle.onpointerdown(b);
  listeners.blur();
  handle.onpointerdown(b);
  handle.onpointerup(b);
  handle.onpointerdown(a);
  listeners.blur();
  header.onpointerdown(b);
  header.onpointercancel(b);
  assert.deepEqual(captures,[1,2,1,2]);
});
