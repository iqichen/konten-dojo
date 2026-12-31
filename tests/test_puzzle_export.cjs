// Exercise the product scripts with local JSON and in-memory service replies.
// No server, browser, training or model initialization required.
"use strict";
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");
const MODEL = "satori-3.1";
const scores = require("node:fs").readdirSync(join(__dirname,"fixtures/scores")).filter(f => f.endsWith(".json"));
const copy = data => JSON.parse(JSON.stringify(data));

// Synthetic scores keep UI behavior deterministic across model refreshes.
function fixture(name) {
  const data = copy(require("./fixtures/scores/"+name+".json"));
  data.model = MODEL;
  if (name === "paired-eight") {
    const order = ["8m","S","7p","7s"];
    data.satori_options.sort((a,b)=>order.indexOf(a.pai)-order.indexOf(b.pai));
  }
  data.satori_options.forEach((o,i) => {
    o.q = [3,2.65,.69,.5][i];
    o.q_diff = o.q - 3;
    o.relative_pt = o.q_diff / 17.76328491467708;
    o.is_best = 3 - o.q <= .014 * 17.76328491467708;
    delete o.components;
    o.action_id = o.action_idx * 20;
    o.radar_v = 3;
    o.teaching_axes = {speed:90-i*20,shape:50,win:80-i*12,value:65,safety:90-i,control:55};
    o.opponents = ["shimocha","toimen","kamicha"].map(relative => ({relative,deal_in_prob:.003}));
    o.conditional_loss = 5100;
    o.attack = {riichi:[.01,.02,.03,.04,0,0],dama:[0,0,0,0,.05,0],called:[0,0,0,0,0,.02],route_probs:{riichi:.1,dama:.05,called:.02},total_win_prob:.17};
    o.p_deal_in_now = .01*(i+1);
  });
  return data;
}
const example = fixture("paired-eight");

test("play exports a compact settlement and restores only the replay instructions", async () => {
  const {ui,run,base,summary} = playScene();
  const replay = {seed:182641880,steps:[{"0":0}],phase:"round_end",auto_riichi_tsumogiri:false,game_mode:"4p-red-half"};
  const reach_offsets = [[6,5,5,5],null,null,null];
  const winner = {actor:0,target:1,win_tile:"8m",han:1,fu:40};
  ui.frame = {...base,turn:8,shanten:0,waits:["8m"],replay,reach_offsets,
    pending_round_summary:{...summary,all_hands:[["E"]],ratings:{},winners:[{...winner,hand:["E"]}]}};
  run("gState=frame");
  const {payload,filename} = ui.buildCurrentExportPayload();
  assert.match(filename,/第8巡/);
  assert.deepEqual(copy(payload.round.reach_offsets),reach_offsets);
  assert.deepEqual([payload.round.turn,payload.self.shanten,...payload.self.waits],[8,0,"8m"]);
  assert.deepEqual(copy(payload.round_result),{...summary,winners:[winner]});
  const messages = [];
  ui.showToast = msg => messages.push(msg);
  for (const phase of ["round_end","game_over","live"]) {
    ui.frame.replay = {...replay,phase};
    if (phase !== "round_end") ui.frame.pending_round_summary = null;
    ui.frame.game_over = phase === "game_over" ? {standings:[{seat:0,rank:1,score:38000,avg_play:90}]} : null;
    const data = copy(ui.buildCurrentExportPayload().payload);
    assert.deepEqual(data.replay,ui.frame.replay);
    if (phase === "game_over") assert.deepEqual(data.round_result,
      {game_over:true,standings:[{seat:0,rank:1,score:38000}]});
    if (phase === "live") assert.equal(data.round_result,undefined);
    ui.loadReplayIntoPlay = async value => assert.deepEqual(copy(value),ui.frame.replay);
    await ui.applyImportedJson({...data,round_result:{scores:[0]}}, "play");
    if (phase !== "live") await ui.convertPlayToPuzzle();
  }
  assert.equal(messages.length,2);
  assert.ok(messages.every(m => m.includes("无法转为何切")));
  assert.equal(run("activeTab"),"play");
});

function playScene() {
  const {ui,run} = session();
  const nodes = {}, seals = [], timers = [], hits = [], cards = [];
  function node(id) {
    const classes = new Set();
    return nodes[id] ??= {
      classList:{add:c=>classes.add(c),remove:c=>classes.delete(c),contains:c=>classes.has(c),toggle(){}},
      setAttribute(){}, addEventListener(){}, removeEventListener(){}, style:{},querySelectorAll:()=>[],
    };
  }
  ui.document.getElementById = node;
  ui.document.querySelectorAll = () => seals;
  ui.document.querySelector = selector => selector === "#playTableWrap .square-core"
    ? {append:el=>seals.push(el)} : node(selector);
  ui.document.createElement = () => ({remove(){this.removed=true;}});
  ui.performance = {now:()=>0};
  ui.setTimeout = (fn,ms) => { const t = {fn,ms}; timers.push(t); return t; };
  ui.clearTimeout = t => {t.cancelled=true;};
  ui.renderPlayCoach = d => cards.push(d);
  ui.renderLiveEvalPanel = ui.updatePlayCfgSummary = () => {};
  const cue = ui.cue;
  ui.cue = (selector,name) => { hits.push([selector,name]); cue(selector,name); };
  run("activeTab='play'; botSpeedMs=400");
  const base = {model_tag:MODEL,round_label:"东1局",honba:0,oya:0,turn:3,live_left:58,
    names:["A","B","C","D"],difficulties:[],seat_winds:["东","南","西","北"],
    scores:[25000,25000,25000,25000],discards:[[],[],[],[]],melds:[[],[],[],[]],
    human_hand:["E"],opp_hand_counts:[1,3,3,3],riichi_declared:[false,false,false,false],
    dora_markers:["1s"],shanten:1,waits:[],can_undo:true};
  const summary = {scores:base.scores,deltas:[0,0,0,0],winners:[],round_label:base.round_label};
  async function advance(now, before=base) {
    ui.frame=now;
    run("gState=frame");
    await ui.afterStateUpdate(before);
  }
  return {ui,run,node,seals,timers,hits,cards,base,summary,advance};
}

test("discard hover and focus preview only the hand status without real transition cues", async () => {
  const {node,hits,base,advance,ui} = playScene();
  const now = {...base,human_hand:["5mr","E","N"],
    legal_actions:[{kind:"discard",tile:"5mr",idx:0},{kind:"discard",tile:"E",idx:1}],
    discard_previews:{
      "5mr":{shanten:0,waits:["3m","6m"],remaining:5,furiten:true},
      "5m":{shanten:1,ukeire:18}, E:{shanten:2,ukeire:12,backtrack:true},
    }};
  await advance(now);
  const hand=node("humanHand"), status=node("playHandStatus"), badge=node("shantenBadge");
  const event = pai => ({target:{closest:()=>({dataset:{pai}})}});
  assert.match(hand.innerHTML,/data-pai="5mr" tabindex="0"/);
  assert.doesNotMatch(hand.innerHTML,/data-pai="N"/);
  const original = badge.innerHTML;
  assert.match(original,/>1 向听</);
  hand.onmouseover(event("5mr"));
  assert.match(status.innerHTML,/tenpai-pill preview">听 三万 六万（余 5 枚）.*furiten-pill">振听/);
  hand.onmouseleave();
  assert.equal(status.innerHTML,"");
  assert.equal(badge.innerHTML,original);
  hand.onfocusin(event("E"));
  assert.match(status.innerHTML,/status-preview">2 向听 <span class="uke-dot">·<\/span> 进张 <span class="uke-num">12<\/span> 枚<\/span><span class="backtrack-pill">退向/);
  hand.onfocusout();
  assert.equal(status.innerHTML,"");
  hand.onmouseover(event("5mr"));
  ui.render();
  assert.equal(status.innerHTML,"");
  assert.deepEqual(hits,[]);
});

test("double ron stamps together, locks actions and renders the final card before one 800ms modal", async () => {
  const {ui,node,seals,timers,cards,base,summary,advance} = playScene();
  summary.winners = [0,3].map(actor=>({actor,target:1,hand:[],melds:[],limit_name:"满贯"}));
  summary.final_decision = {summary_label:"本局末次决策",grade:"ok",pick:{label:"切东"}};
  summary.ura_markers=["2s"];
  const now = {...base,pending_round_summary:summary,legal_actions:[{kind:"ron",idx:0}]};
  await advance(now);
  assert.deepEqual(seals.map(s=>s.className),["opponent-seal seat-0 ron","opponent-seal seat-3 ron"]);
  assert.equal(cards[0],summary.final_decision);
  assert.equal(node("actionBar").innerHTML,"");
  ui.render();
  assert.equal(node("summaryModal").classList.contains("show"),false);
  assert.deepEqual(timers.map(t=>t.ms),[800]);
  timers[0].fn();
  assert.ok(node("summaryModal").classList.contains("show"));
  assert.match(node("modalContent").innerHTML,/mangan-stamp land/);
  assert.match(node("modalContent").innerHTML,/ura-flip/);
  await advance(now,null);
  assert.doesNotMatch(node("modalContent").innerHTML,/stamp land|ura-flip/);
  assert.equal(timers.length,1);
});

test("draw uses central silver label and one 550ms delay, chankan targets the added tile", async () => {
  const {node,seals,timers,base,summary,advance,hits} = playScene();
  await advance({...base,pending_round_summary:{...summary,is_ryukyoku:true,draw_label:"九种九牌"}});
  assert.equal(seals[0].textContent,"九种九牌");
  assert.match(seals[0].className,/seat-center draw/);
  assert.equal(timers[0].ms,550);
  timers[0].fn();
  assert.match(node("modalContent").innerHTML,/九种九牌/);
  base.melds[1].push({type:"kakan",tiles:["5m","5mr","5m","5m"],called_idx:0,added_idx:1});
  summary.winners.push({actor:0,target:1,is_chankan:true,win_tile:"5mr"});
  await advance({...base,pending_round_summary:summary});
  assert.deepEqual(hits.at(-1),["#melds1 > :nth-child(1) .kan-added","ron-glow"]);
  assert.match(node("melds1").innerHTML,/kan-added red5/);
});

test("self calls, added dora, deposit, discard and status transitions add no bot delay", async () => {
  const {seals,timers,hits,base,advance} = playScene();
  const now=copy(base);
  now.waiting_for_bots=true;
  now.melds[0].push({type:"pon",tiles:["E","E","E"]});
  now.dora_markers.push("2s");
  now.shanten=0; now.waits=["C"]; now.at_furiten=true;
  now.riichi_declared[2]=true;
  base.riichi_declared[2]=true;
  base.riichi_accepted=[false,false,false,false];
  now.riichi_accepted=[false,false,true,false];
  now.discards[3].push({pai:"1m"});
  await advance(now);
  assert.match(seals[0].className,/seat-0 call/);
  assert.deepEqual(timers.map(t=>t.ms),[400]);
  assert.deepEqual(hits,[["#doraBox > :nth-child(2)","kan-flip"],["#riichiBar2","stick-slide"],
    ["#river3 .river-row:last-child > :last-child","discard-settle"],
    ["#shantenBadge .tenpai-pill","tenpai-once"],["#furitenBadge .furiten-pill","furiten-once"]]);
  await advance(copy(now),now);
  assert.equal(hits.length,5);
  assert.equal(seals.length,1);
});

test("two-step self riichi pulses the selected discard and waits for acceptance to charge", async () => {
  const {node,seals,timers,base,hits,advance} = playScene();
  base.riichi_accepted=[false,false,false,false];
  const declared=copy(base);
  declared.riichi_declared[0]=true;
  await advance(declared);
  assert.match(seals[0].className,/seat-0 riichi/);
  assert.deepEqual(hits,[]);
  const paid=copy(declared);
  paid.riichi_accepted[0]=true;
  paid.discards[0].push({pai:"E",riichi:true});
  await advance(paid,declared);
  assert.ok(node("#river0 .riichi-tile").classList.contains("opponent-pulse"));
  assert.deepEqual(hits,[["#riichiBar0","stick-slide"]]);
  assert.equal(timers.length,0);
  assert.equal(seals.length,1);
});

test("self tsumo lights the drawn tile and first place lights only on entry to standings", async () => {
  const {ui,node,timers,base,summary,advance} = playScene();
  summary.winners=[{actor:0,is_tsumo:true,win_tile:"E",hand:[],melds:[]}];
  await advance({...base,pending_round_summary:summary,has_drawn_gap:true});
  assert.match(node("humanHand").innerHTML,/drawn-gap tsumo-glow/);
  timers[0].fn();
  assert.doesNotMatch(node("humanHand").innerHTML,/tsumo-glow/);
  ui.fetchPlayFullReview=()=>{};
  ui.fetch=async()=>({ok:true,json:async()=>({...base,game_over:{
    human_stats:{},standings:[{rank:1,seat:1},{rank:2,seat:0}]}})});
  await ui.nextRound();
  assert.equal(node("modalContent").innerHTML.match(/first-light/g).length,1);
  ui.render();
  assert.doesNotMatch(node("modalContent").innerHTML,/first-light/);
});

test("undo, new game and tab exit cancel AI tsumo and stale callbacks cannot reopen settlement", async () => {
  for (const action of ["undoPlayMove","startNewGame","tab"]) {
    const {ui,node,timers,base,summary,advance} = playScene();
    summary.winners=[{actor:2,is_tsumo:true,win_tile:"9s",hand:[],melds:[]}];
    await advance({...base,pending_round_summary:summary});
    assert.equal(node("oppBacks2").innerHTML.match(/opp-back-h/g).length,2);
    assert.match(node("oppBacks2").innerHTML,/tsumo-glow.*9s/);
    ui.fetch=async()=>({ok:true,json:async()=>base});
    if (action==="tab") ui._applyDockModeUi("puzzle");
    else await ui[action]();
    assert.ok(timers[0].cancelled);
    assert.doesNotMatch(node("oppBacks2").innerHTML,/tsumo-glow/);
    timers[0].fn();
    assert.ok(node("summaryModal").hidden || !node("summaryModal").classList.contains("show"));
  }
});

function session() {
  const noop = () => {};
  const list = {};
  const context = vm.createContext({
    console, URL, clearTimeout, setTimeout, window: {addEventListener:noop},
    document:{addEventListener:noop, getElementById:id => id==="paipuLibList" ? list : null},
    localStorage:{getItem:() => null,setItem:noop},
    fetch:async (path, opts) => {
      if (path === "/api/puzzle_public_rollout") {
        const {puzzle_id,n} = JSON.parse(opts.body);
        assert.equal(n,500);
        return {ok:true,json:async()=>({job_id:puzzle_id})};
      }
      if (path === "/api/puzzle_cancel_analysis") return {ok:true,json:async()=>JSON.parse(opts.body)};
      if (path.startsWith("/api/puzzle_analysis/")) return {ok:true,json:async()=>({
        job_id:path.split("/").pop(),status:"ready",data:{},n:500,
      })};
      assert.fail("Unexpected service request");
    },
  });
  const run = code => vm.runInContext(code,context);
  for (const file of ["table","play","puzzle_grade","explanation","puzzle","paipu_lib","app"]) {
    const source = readFileSync(join(__dirname,"..","frontend","js",file+".js"),"utf8");
    run(file === "app" ? source.slice(0,source.indexOf('mountTableStage("playTableWrap"')) : source);
  }
  run("const realRenderPuzzle = renderPuzzle; activeTab='puzzle'; renderPuzzle=()=>{}; showToast=()=>{};");
  return {ui:context,run,list};
}

test("live difficulty order and operation score bands", () => {
  const {ui,run} = session();
  assert.deepEqual(JSON.parse(run("JSON.stringify(DIFF_OPTS)")), [
    ["konten_max","魂天·极"],["konten","魂天"],["saint","雀圣"],["master","雀豪"],["expert","雀杰"]
  ]);
  assert.deepEqual([85,84,75,74,62,61].map(ui.playScoreColor),
    ["#f5c542","#5eead4","#5eead4","#d5e6de","#d5e6de","#f87171"]);
});

test("brandVer keeps its version, reflects update checks and copies diagnostics", async () => {
  const {ui} = session();
  const nodes = {};
  ui.document.getElementById = id => nodes[id] ??= {dataset:{}, setAttribute(){}};
  let copied, toast;
  ui.navigator = {clipboard:{writeText:async text => {copied = text;}}};
  ui.showToast = text => {toast = text;};
  let state = "error";
  ui.fetch = async (url, options) => {
    if (url === "/api/health") return {ok:true, json:async () => ({
      version:"5.4.4", model_display_name:"Satori 3.1", update_status:{state:"update_available"},
    })};
    assert.equal(url, "/api/check_update");
    assert.equal(options.method, "POST");
    return {ok:true, json:async () => ({state, message:"检查结果", detail:"Git timeout"})};
  };
  await ui.initUpdatePanel();
  assert.equal(nodes.brandVer.dataset.state, "update_available");
  nodes.brandVer.getBoundingClientRect = () => ({left:400, bottom:30});
  Object.assign(ui.window, {innerWidth:600, innerHeight:500});
  Object.assign(nodes.updatePanel, {hidden:true, style:{}, offsetWidth:260, offsetHeight:140});
  nodes.checkUpdate.focus = () => {};
  nodes.brandVer.onclick();
  assert.equal(nodes.updatePanel.hidden, false);
  assert.equal(nodes.updatePanel.style.left, "332px");
  assert.equal(nodes.updateVersion.textContent, "v5.4.4 · Satori 3.1");
  await nodes.checkUpdate.onclick();
  assert.equal(nodes.brandVer.dataset.state, "error");
  assert.equal(nodes.brandVer.textContent, "v5.4.4");
  await nodes.copyDiagnostics.onclick();
  assert.equal(copied, "v5.4.4 · Satori 3.1\nerror\n检查结果\nGit timeout");
  assert.equal(toast, "诊断信息已复制");
  state = "up_to_date";
  await nodes.checkUpdate.onclick();
  assert.equal(nodes.brandVer.dataset.state, state);
  const css = readFileSync(join(__dirname,"..","frontend","css","panel.css"),"utf8");
  for (const state of ["update_available","error"]) {
    assert.ok(css.includes(`#brandVer[data-state="${state}"]::after`));
  }
});

test("only new opponent calls and declarations in a forward step add one pause", async () => {
  const {ui,run} = session();
  const base = {round_label:"东1局",honba:0,oya:0,turn:3,live_left:58,
    waiting_for_bots:true,riichi_declared:[false,false,false,false],melds:[[],[],[],[]]};
  const cues = [], delays = [];
  ui.setTimeout = (_, delay) => delays.push(delay);
  ui.clearTimeout = () => {};
  ui.render = () => {};
  ui.showOpponentCue = action => cues.push(copy(action));
  ui.document.querySelector = () => null;
  ui.document.querySelectorAll = () => [];
  run("activeTab='play'; botSpeedMs = 400");
  async function advance(before, now, expected) {
    ui.frame = now;
    run("gState = frame");
    await ui.afterStateUpdate(before);
    assert.deepEqual(cues.splice(0), expected);
    assert.deepEqual(delays.splice(0), [expected.some(a => a.seat !== 0) ? 900 : 400]);
  }
  for (const kind of ["chi","pon","ankan","daiminkan"]) {
    const next = copy(base);
    next.melds[3].push({type:kind});
    await advance(base,next,[{seat:3,kind,index:0}]);
    await advance(next,copy(next),[]);
  }
  const prior = copy(base);
  prior.melds[2].push({type:"pon"},{type:"chi"});
  const now = copy(prior);
  now.melds[2][0].type = "kakan";
  now.riichi_declared[1] = true;
  await advance(prior,now,[{seat:1,kind:"riichi"},{seat:2,kind:"kakan",index:0}]);
  await advance(null,now,[]);
  await advance(now,{...now,live_left:57},[]);
  for (const change of [{round_label:"东2局"},{honba:1},{turn:2},{live_left:60}]) {
    await advance(prior,{...now,...change},[]);
  }
  const self = copy(base);
  self.riichi_declared[0] = true;
  self.melds[0].push({type:"ankan"});
  await advance(base,self,[{seat:0,kind:"riichi"},{seat:0,kind:"ankan",index:0}]);
  run("activeTab='puzzle'");
  await ui.afterStateUpdate(base);
  assert.deepEqual(delays, []);
});

test("table redraws only changed rivers, melds and hands, including reveal transitions", () => {
  const {ui} = session();
  const nodes = {}, writes = [];
  ui.document.getElementById = id => nodes[id] ??= {
    classList:{toggle(){}},
    set innerHTML(html) {
      if (/^(river|melds|oppBacks)/.test(id)) writes.push(id);
      this.html = html;
    }
  };
  const board = {scores:[25000,25000,25000,25000], seat_winds:["东","南","西","北"],
    names:["a","b","c","d"], riichi_declared:[], opp_hand_counts:[14,13,13,13],
    melds:[[],[],[],[]], discards:[[],[{pai:"5mr"}],[],[]]};
  const draw = hands => ui.renderSharedTable("", board, 1, [], false, false, hands);
  draw();
  assert.equal(writes.splice(0).length,11);
  draw();
  assert.deepEqual(writes,[]);
  board.discards[1][0].called = true;
  board.melds[2].push({type:"pon",tiles:["5m","5mr","5m"],called_idx:1});
  board.opp_hand_counts[2] = 11;
  draw();
  assert.deepEqual(writes.splice(0),["river1","melds2","oppBacks2"]);
  assert.match(nodes.river1.html,/called-away/);
  board.dora_tiles = ["5m"];
  draw();
  assert.deepEqual(writes.splice(0),["river1","melds2"]);
  draw({"上家":["F"],"下家":["C"],"对家":["E"]});
  assert.match(nodes.oppBacks2.html,/opp-face-h/);
  draw();
  assert.equal(nodes.oppBacks2.html.match(/opp-back-h/g).length,11);

  const events = {}, hand = nodes.humanHand;
  const hovered = {dataset:{tileKey:"5m"}};
  let highlighted = false, frame;
  hand.addEventListener = (name, fn) => {events[name] = fn;};
  hand.contains = tile => tile === hovered;
  hand.querySelector = () => hovered;
  ui.requestAnimationFrame = fn => {frame = fn;};
  ui.document.getElementById("playTableWrap").querySelectorAll = selector => {
    assert.ok(selector === ".tile.same-hi" || selector.includes('data-tile-key="5m"'));
    return [{classList:{add(){highlighted = true;},remove(){highlighted = false;}}}];
  };
  ui.initHandHoverHighlight("humanHand","playTableWrap");
  events.mouseover({target:{closest:()=>hovered}});
  assert.ok(highlighted);
  draw();
  frame();
  assert.ok(highlighted);
  events.mouseleave();
  assert.equal(highlighted,false);
});

test("seals target the correct declaration or meld and pulses expire across redraws", () => {
  const {ui} = session();
  let time = 0;
  const seals = [], hits = [];
  ui.performance = {now:()=>time};
  ui.document.createElement = () => ({remove(){this.removed=true;}});
  ui.document.querySelectorAll = () => seals;
  ui.document.querySelector = selector => {
    if (selector === "#playTableWrap .square-core") return {append:el=>seals.push(el)};
    const style = {};
    return {style,classList:{contains:()=>false,remove(){},add:()=>hits.push([selector,style.animationDelay])}};
  };
  ui.showOpponentCue({seat:1,kind:"riichi"});
  assert.deepEqual(hits.pop(),["#river1 .riichi-tile","0ms"]);
  time = 700;
  ui.refreshOpponentPulses();
  assert.deepEqual(hits.pop(),["#river1 .riichi-tile","-700ms"]);
  time = 1001;
  ui.showOpponentCue({seat:2,kind:"kakan",index:1});
  assert.deepEqual(hits,[["#melds2 > :nth-child(2)","0ms"]]);
  assert.deepEqual(seals.map(s=>s.textContent),["立直","杠"]);
  ui.clearOpponentCues();
  ui.refreshOpponentPulses();
  assert.equal(hits.length,1);
  assert.ok(seals.every(s=>s.removed));
});

test("dojo 5.4.4 and userscript 5.2.1 share the Satori model", () => {
  const {run} = session();
  assert.equal(run("SATORI_MODEL_TAG"), MODEL);
  const frontend = join(__dirname, "..", "frontend");
  const page = readFileSync(join(frontend, "index.html"), "utf8");
  assert.ok(page.includes("魂天道场 v5.4.4 · Satori 3.1"));
  assert.match(page, /id="brandVer"[^>]*>v5\.4\.4<\/span>/);
  for (const folder of ["integrations", "docs", "scripts"]) {
    const plugin = readFileSync(join(__dirname, "..", folder, "konten-dojo.user.js"), "utf8");
    assert.match(plugin, /@description.*魂天道场 5\.4\.4，/);
    assert.match(plugin, /@version\s+5\.2\.1\s*$/m);
    assert.ok(plugin.includes("const VERSION = '5.2.1'"));
    assert.ok(plugin.includes("const SATORI_MODEL_TAG = '" + MODEL + "'"));
  }
  const assets = Array.from(page.matchAll(/(?:href|src)="\/static\/([^"]+)"/g), m => m[1]);
  assert.ok(assets.includes("js/table.js?v=5.4.4"));
  for (const url of assets) {
    const [file, query] = url.split("?");
    assert.equal(query, "v=5.4.4", file);
    assert.ok(readFileSync(join(frontend, file)).length > 0, file);
  }
});

test("historical five-axis snapshots remain read-only", async () => {
  const {ui,run} = session();
  for (const tag of ["Satori 2.0","satori-2.0"]) {
    await ui.applyImportedJson({...require("./fixtures/scores/paired-eight.json"), model:tag},"puzzle");
    const pz = run("pzData");
    assert.equal(pz.model_tag,tag);
    assert.equal(ui.puzzleRadar(pz,pz.ranked,pz.ranked[1]),"");
    assert.equal(ui.buildCurrentExportPayload(),null);
  }
});

test("general puzzles preserve their label and comparison through export", async () => {
  const {ui,run} = session();
  const data = copy(example);
  data.stage_key = "all";
  data.stage = "本场综合 · 旧专题";
  data.lesson_topic = "all";
  data.contrast_action_id = data.satori_options[1].action_id;
  await ui.applyImportedJson(data, "puzzle");
  assert.equal(run("pzData.ranked[1].is_contrast"), true);
  const {payload} = ui.buildCurrentExportPayload();
  assert.equal(payload.stage, "综合演练");
  assert.equal(payload.stage_key, "all");
  assert.equal(payload.lesson_topic, "all");
  assert.equal(payload.contrast_action_id, data.contrast_action_id);
});

test("native IDs, Q and six axes survive export",async () => {
  const {ui,run} = session();
  for (const file of scores) {
    const data = fixture(file.slice(0,-5));
    assert.equal(data.model, MODEL);
    await ui.applyImportedJson(data,"puzzle");
    const pz = run("pzData");
    const html = ui.puzzleScores(pz,pz.ranked,pz.ranked[1],pz.ranked[1],[]);
    assert.match(html,/Satori 3\.1 推荐度/);
    const payload = ui.buildCurrentExportPayload().payload;
    assert.equal(payload.model,MODEL);
    assert.equal(payload.schema,"konten-dojo-v3");
    for (const [i,o] of data.satori_options.entries()) {
      const saved = payload.satori_options[i];
      assert.equal(saved.q,o.q);
      assert.equal(saved.is_best, data.satori_options[0].q - o.q <= .014 * 17.76328491467708);
      assert.equal(saved.action_idx,o.action_idx);
      assert.equal(saved.action_id,o.action_id);
      assert.equal(saved.radar_v,3);
      assert.deepEqual(copy(saved.teaching_axes),o.teaching_axes);
      assert.deepEqual(copy(saved.opponents),o.opponents);
      assert.equal(saved.conditional_loss,o.conditional_loss);
      assert.equal(saved.p_deal_in_now,o.p_deal_in_now);
      assert.ok(o.p_deal_in_now >= 0 && o.p_deal_in_now <= 1);
    }
  }
  assert.equal(run("recentGrades.length"),0);
});

test("a safer discard keeps its bad grade and gets a separate label", async () => {
  const {ui, run} = session();
  await ui.applyImportedJson(copy(example), "puzzle");
  const pz = run("pzData");
  const move = pz.ranked[2];
  pz.board.riichi_declared = [false, true, false, false];
  pz.board.discards = [[], [{pai:move.pai}], [], []];
  const elements = {};
  ui.document.getElementById = id => elements[id] ||= {
    setAttribute(){},dataset:{},style:{},classList:{toggle(){}},closest:()=>({}),querySelector:()=>null,querySelectorAll:()=>[],
  };
  ui.bindPuzzleHandFocus = () => {};
  run("pzRevealed=true; pzBestPick=pzData.ranked[2].letter");
  ui.renderPuzzleAnswer();
  const answer = elements.pzAnswerPanel.innerHTML;
  assert.match(answer,/pz-score-head[^]*?Satori 3\.1 推荐度<\/b>\s*<span class="pz-topic">防守合理<\/span>/);
  assert.match(answer,/pz-score-grade bad">恶手/);
  assert.doesNotMatch(answer,/pzDeepBtn|ΔQ|与首选一致/);
  run("pzBestPick=pzData.ranked[0].letter");
  ui.renderPuzzleAnswer();
  assert.doesNotMatch(elements.pzAnswerPanel.innerHTML,/防守合理|与首选一致|ΔQ/);
  assert.match(elements.pzAnswerPanel.innerHTML,/点击对比/);
  assert.match(ui.lastMoveVerdict({grade:"bad", defensive_ok:true, pick:move, other:pz.ranked[0]}),
               /恶手.*防守合理/);
});

test("four leaders plus only an outside pick, radar defaults and local switching",async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const data = run("pzData");
  const [a,b,c] = data.ranked;
  const extra = {...c,action_id:0,action_idx:0,letter:"E",label:"切一万",pai:"1m",q:1};
  data.ranked.push(extra,{...extra,action_id:2,letter:"F"});
  const render = pick => ui.puzzleDiffCard(data,pick,[]);
  const sample = {...a, shanten:1, ukeire:18, ukeire_kinds:5,
    teaching_axes:{speed:91,win:82,value:73,safety:64,control:55,shape:46},
    attack:{...a.attack,expected_win_points:5200,mangan_plus_prob:.23}};
  const radarHtml = ui.puzzleRadar(data,[sample,b],b);
  assert.deepEqual([...radarHtml.matchAll(/<text [^>]*><title>([^<]+?) \/ 对照 [^<]+<\/title>(.)<\/text>/g)]
    .map(m=>[m[2],m[1]]), [
      ["速","向听与进张｜首选 91 分 · 1向听 · 18枚"],
      ["和","和牌概率｜首选 82 分 · 17.0%"],
      ["番","和牌均点与满贯潜力｜首选 73 分 · 5200点 · 满贯以上 23.0%"],
      ["防","即时放铳安全度｜首选 64 分 · 1.0%"],
      ["避","避大铳与损失控制｜首选 55 分 · 5100点"],
      ["形","有效牌种与听口｜首选 46 分 · 5种"],
    ]);
  for (const pick of [a,b,c,extra]) {
    const html = render(pick);
    assert.equal(html.match(/pz-score-row/g).length,pick === extra ? 5 : 4);
    assert.equal(html.match(/<polygon /g).length,2);
    assert.deepEqual([...html.matchAll(/<text [^>]*><title>[^<]+<\/title>(.)<\/text>/g)].map(m=>m[1]), [..."速和番防避形"]);
    assert.match(html,/下0.3%[^]*对0.3%[^]*上0.3%[^]*放铳均损 5100点[^]*立直和[^]*默听和[^]*副露和/);
    assert.equal(html.match(/<circle /g).length,12);
    assert.equal(html.match(/<path d="M[^"]+Z"/g).length,3);
    assert.match(html,/stroke-dasharray/);
    assert.doesNotMatch(html,/NaN|Infinity/);
    assert.ok(html.includes(`data-compare="${pick === a ? b.action_id : pick.action_id}" aria-pressed="true"`));
  }
  assert.equal(ui.buildCurrentExportPayload().payload.satori_options.length,6);
  data.ranked.length = 4;
  data.mode = "free";
  assert.equal(render(extra).match(/pz-score-row/g).length,5);
  const points = () => [...render(a).matchAll(/polygon points="([^"]+)"/g)].map(m=>m[1]);
  const before = points();
  assert.ok(before.every(p => p.split(" ").length === 6));
  const rings = [...render(a).matchAll(/<path d="M([^"]+)Z"/g)];
  for (const [i,ring] of rings.entries()) {
    const vertices = ring[1].split("L");
    assert.equal(vertices.length,6);
    vertices.forEach((vertex,j) => {
      const [x,y] = vertex.split(",").map(Number);
      const angle = j * 2 * Math.PI / 6;
      const r = 24 * (i+1);
      assert.ok(Math.abs(x-105-r*Math.sin(angle)) < .01);
      assert.ok(Math.abs(y-95+r*Math.cos(angle)) < .01);
    });
  }
  assert.doesNotMatch(render(extra),/pz-cut-risk|即铳 /);
  assert.doesNotMatch(render(a),/pz-cut-risk|即铳 /);
  assert.doesNotMatch(ui.puzzleRadar(data,[a,b],b),/即铳 \d/);
  const row = {dataset:{compare:String(c.action_id)}};
  ui.renderPuzzleAnswer = () => {};
  ui.bindPuzzleEvidence({querySelectorAll:q=>q==="[data-compare]"?[row]:[],querySelector:()=>null});
  row.onclick();
  assert.equal(points()[0],before[0]);
  assert.notEqual(points()[1],before[1]);
  assert.doesNotMatch(render(a),/pz-cut-risk|即铳 /);
  delete c.p_deal_in_now;
  assert.doesNotMatch(render(a),/pz-cut-risk|即铳 /);
  assert.doesNotMatch(ui.puzzleScores(data,[{...a,mjai_type:"pon"}],a,null,[]),/即铳/);
  const close = [.007,.004,.006,.002];
  close.forEach((p,i) => { data.ranked[i].p_deal_in_now = p; });
  assert.doesNotMatch(render(a),/pz-cut-risk|即铳 /);
  assert.doesNotMatch(render(extra),/pz-cut-risk|即铳 /);
  const riskRows = (p, mjai_type = "dahai") => ui.puzzleScores(data,
    [{...a,p_deal_in_now:.01},{...b,mjai_type,p_deal_in_now:p}],a,null,[]);
  assert.doesNotMatch(riskRows(.02999),/pz-cut-risk|即铳 /);
  assert.doesNotMatch(riskRows(.03),/pz-cut-risk|即铳 |pz-model-facts|[下对上]\d+(?:\.\d+)?%|放铳均损/);
  assert.doesNotMatch(riskRows(.9,"pon"),/pz-cut-risk|即铳 /);
  assert.match(render(a),/pz-radar/);
  assert.doesNotMatch(riskRows(.0001,"reach"),/即铳/);
  assert.match(ui.puzzleRadar(data,[a,b],{...b,mjai_type:"reach"}),/<polygon/);
  c.teaching_axes = null;
  assert.doesNotMatch(render(a),/pz-radar/);
  assert.doesNotMatch(render(a),/<polygon/);
  assert.match(ui.puzzleRadar(data,[a,{...b,q:b.q+1}],{...b,q:b.q+1}),/<polygon/);
});

test("only the answer requests teaching, late replies stay on their puzzle", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const data = run("pzData");
  const late = Promise.withResolvers();
  const paths = [];
  ui.fetch = (path,opts) => {
    assert.equal(JSON.parse(opts.body).model_tag,MODEL);
    assert.deepEqual(JSON.parse(opts.body).evidence,copy(data.ranked.slice(0,2).map(ui.teachingEvidence)));
    paths.push([path,JSON.parse(opts.body).user_pai]);
    return late.promise;
  };
  let redraws = 0;
  ui.renderPuzzleAnswer = () => redraws++;
  ui.answerPuzzle("A");
  ui.loadPuzzleLessonEvidence(data,data.ranked[0]);
  for (const pick of data.ranked) ui.puzzleDiffCard(data,pick,[],data._evidence);
  assert.deepEqual(paths,[["/api/puzzle_explain_diff","S"]]);
  await ui.applyImportedJson(copy(example));
  late.resolve(ok({explanation:{topic:"手牌路线"}}));
  await flush();
  assert.equal(redraws,0);
  assert.deepEqual(Object.keys(data._evidence),[]);
  assert.equal(run("pzData._evidence"),undefined);
});

test("quiet hands keep instant rates and routes without negligible losses or seat clutter", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const pz = run("pzData");
  pz.puzzle_id = "quiet";
  pz.board = {...pz.board,riichi_declared:[false,false,false,false],melds:[[],[],[],[]]};
  for (const move of pz.ranked) {
    move.p_deal_in_now = .0009;
    move.conditional_loss = 3717;
    move.opponents.forEach(o=>Object.assign(o,{deal_in_prob:.0003,cond_loss_points:3717}));
  }
  const [a,b] = pz.ranked;
  const html = ui.puzzleDiffCard(pz,a,[],null);
  assert.match(html,/避大铳与损失控制[^<]*3717点/);
  assert.doesNotMatch(html.replace(/<title>[^<]*<\/title>/g,""),/3717|分家危险度|pz-model-facts|AI 预估|80盘/);
  assert.doesNotMatch(html,/pz-cut-risk/);
  assert.equal(html.match(/pz-public-metric/g).length,4);
  assert.equal(html.match(/>开始推演</g).length,1);
  assert.match(html,/和牌路线分布/);
  b.p_deal_in_now = .04;
  b.conditional_loss = 6400;
  Object.assign(b.opponents[2],{deal_in_prob:.039,cond_loss_points:6400});
  const mixed = ui.puzzleDiffCard(pz,a,[],null);
  assert.doesNotMatch(mixed, /<details\b|分家危险度与和牌路线/);
  assert.match(mixed,/上3\.9%[^]*6400/);
  assert.doesNotMatch(mixed.replace(/<title>[^<]*<\/title>/g,""),/3717|下＜|对＜/);
  a.p_deal_in_now = 0;
  assert.match(ui.puzzleRadar(pz,[a,b],b),/避大铳与损失控制[^<]*无即铳风险/);
});

test("saved simulation results are shown only for the selected comparison", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const pz = run("pzData");
  const [a,b,c] = pz.ranked;
  pz.puzzle_id = "test";
  pz._compareIdx = c.action_id;
  for (const [i, move] of [a,b].entries()) {
    move.relative_pt = i ? -.05 : 0;
    move.ledger_vs_best = {attack_eff:-50*i,attack_val:20*i,defense_eff:-50*i,defense_val:0};
    move.attack.expected_win_points = 6300;
    move.attack.mangan_plus_prob = .34;
  }
  const instant = ui.publicEvidence(pz,a);
  assert.equal(instant.match(/pz-public-metric/g).length,4);
  assert.equal(instant.match(/pz-outcomes/g).length,2);
  assert.match(instant.replace(/<[^>]+>/g,""),/攻防净差[^]*\+80点[^]*攻 \+30 · 防 \+50[^]*和牌率[^]*6300[^]*即铳率[^]*向听数[^]*立直·高立直·速默听副露·高副露·速/);
  assert.match(ui.publicEvidence({...pz,live:true,agreed:true},a),/class="positive">\+80点/);
  assert.match(ui.publicEvidence(pz,b).replace(/<[^>]+>/g,""),/-80点\s*攻 -30 · 防 -50/);
  assert.equal(instant.match(/>开始推演</g).length,1);
  assert.doesNotMatch(instant,/80盘|AI 预估/);
  assert.match(instant,/pz-validation[^]*500盘推演[^]* vs [^]* · 对比后续做牌路线、役种与局终结局[^]*开始推演/);
  assert.doesNotMatch(instant.split("pz-validation")[0],/DeepBtn|500盘/);
  delete b.relative_pt;
  pz.n_rollouts = 80;
  pz.analysis = {140:{win_rate:31,deal_in_rate:9,robust_ev:300},560:{win_rate:21,deal_in_rate:13,robust_ev:-80}};
  assert.doesNotMatch(ui.puzzleDiffCard(pz,a,[]),/80盘推演|局均收支/);
  const bestVsSecond = ui.publicEvidence(pz,a);
  assert.match(bestVsSecond,/首选[^]*次选[^]*切南[^]*80盘[^]*局均收支[^]*\+300[^]* vs [^]*-80[^]*31%[^]*21%[^]*9%[^]*13%/);
  assert.equal(bestVsSecond.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  const tiedPick = ui.publicEvidence(pz,{...b,relative_pt:-.002});
  assert.match(tiedPick,/首选[^]*你选[^]*21%/);
  assert.equal(tiedPick.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  const paired = ui.publicEvidence(pz,b);
  assert.match(paired,/首选[^]*你选[^]*切南[^]*80盘[^]*局均收支[^]*\+300[^]* vs [^]*-80[^]*31%[^]*21%[^]*9%[^]*13%/);
  assert.equal(paired.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  const liveOk = ui.publicEvidence({...pz,live:true},a);
  assert.match(liveOk,/首选[^]*次选[^]*31%[^]*21%/);
  assert.equal(liveOk.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  const liveTied = ui.publicEvidence({...pz,live:true},{...b,relative_pt:-.002});
  assert.match(liveTied,/首选[^]*你选[^]*31%[^]*21%/);
  const settled = ui.publicEvidence({...pz,live:true,summary_label:"本局末次决策 · 第6巡"},a);
  assert.match(settled,/首选[^]*次选[^]*31%[^]*21%/);
  assert.equal(settled.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  assert.doesNotMatch(paired,/<table/);
  Object.assign(pz,{analysis_status:"computing",analysis_completed:120});
  assert.match(ui.publicEvidence(pz,b),/500盘推演中[^]*120 \/ 500[^]*pz-sim-progress-fill" style="width:24%[^]*>取消</);
  const page = readFileSync(join(__dirname,"../frontend/index.html"),"utf8");
  assert.doesNotMatch(page,/id="pzDeepBtn"/);
  assert.doesNotMatch(page,/ukeirePanel|hintPanel|play-secondary|card-toggle|pzVerdictPill|pzIntentHint|pzDefense/);
  assert.match(paired,/pz-validation[^]*id="pzDeepBtn"[^]*开始推演[^]*80盘推演/);
  for (const [id, expected] of Object.entries({
    fabPuzzle:["上一题","保存牌谱","转全局","查看暗牌","下一题 →"],
    fabPlay:["开新局","保存牌谱","转何切","查看暗牌","悔棋"],
    fabPaipu:["导入牌谱","删除全部牌谱","导出全部牌谱"],
  })) {
    const bar = page.split('id="' + id + '"')[1].split("</div>")[0];
    assert.deepEqual([...bar.matchAll(/<button [^>]+>([^<]+)</g)].map(m=>m[1]),expected);
  }
});

test("all dock selects share a picker and follow changing options and values", () => {
  const {ui} = session();
  const html = readFileSync(join(__dirname,"..","frontend","index.html"),"utf8");
  const ids = [...html.matchAll(/<select id="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(ids, ["pzLevelSel","pzStageSel","pzChoiceSel","plFilterSel","modeSel","diff1","diff2","diff3"]);
  const observers = new Map();
  ui.MutationObserver = class {
    constructor(fn) { this.fn = fn; }
    observe(el) { observers.set(el,this.fn); }
  };
  const element = () => ({
    children:[], focus(){}, setAttribute(k,v){this[k]=v;}, removeAttribute(k){delete this[k];},
    replaceChildren(...items){this.children=items;},
    append(sel){sel.parentElement=this;},
    classList:{contains:()=>true},
  });
  ui.HTMLSelectElement = class {
    options = [{value:"a",label:"甲"},{value:"b",label:"银之间",textContent:"银之间",dataset:{short:"银"}}];
    get value(){return this.current || "a";}
    set value(v){this.current=v;}
    get selectedOptions(){return this.options.filter(o=>o.value===this.value);}
    before(wrap){this.wrap=wrap;}
    addEventListener(type,fn){this[type]=fn;}
    dispatchEvent(e){this.changed=e.type; this[e.type]();}
  };
  ui.Event = Event;
  const selects = ids.map(id => Object.assign(new ui.HTMLSelectElement(), {id}));
  ui.document.querySelectorAll = selector => selector === "select" ? selects : [];
  ui.document.createElement = tag => tag === "div" ? {...element(),children:[element(),element()]} : element();
  ui.document.body = {};
  ui.initPickers();
  for (const sel of selects) {
    assert.equal(sel.hidden,true);
    const [button,menu] = sel.wrap.children;
    menu.hidden = true;
    button.onclick();
    assert.equal(menu.hidden,false);
    menu.children[1].onclick();
    assert.equal(sel.changed,"change");
    assert.equal(button.textContent,"银");
    assert.equal(button["aria-label"],"银之间");
    assert.equal(menu.children[1].textContent,"银之间");
    assert.equal(menu.hidden,true);
    sel.value = "a";
    assert.equal(button.textContent,"甲");
    sel.options[0].label = "全部 (3)";
    observers.get(sel)();
    assert.equal(button.textContent,"全部 (3)");
  }
  const stage = selects.find(sel => sel.id === "pzStageSel");
  stage.replaceChildren = (...options) => { stage.options = options; };
  ui.document.getElementById = id => selects.find(sel => sel.id === id);
  ui.Option = class { constructor(label,value){Object.assign(this,{label,value});} };
  ui.syncPuzzleRoom("throne","placement");
  observers.get(stage)();
  const [trigger,menu] = stage.wrap.children;
  assert.equal(trigger.textContent, "终局顺位");
  assert.deepEqual(menu.children.map(item=>item.textContent), ["综合演练","牌理手筋","速攻打点","副露抉择","立直决断","押引攻防","弃和避铳","终局顺位"]);
  ui.syncPuzzleRoom("gold","counter_intuitive");
  observers.get(stage)();
  assert.equal(trigger.textContent, "综合演练");
  assert.deepEqual(menu.children.map(item=>item.value), ["all","efficiency","speed_value","call","riichi","push_fold","defense","placement"]);
  assert.equal(menu.children[0]["aria-pressed"], "true");
  const added = Object.assign(new ui.HTMLSelectElement(), {nodeType:1,isConnected:true,matches:s=>s==="select"});
  observers.get(ui.document.body)([{addedNodes:[added]}]);
  assert.equal(added.hidden,true);
});

test("room links and saved filters migrate without locking topics to levels", () => {
  const {ui,run} = session();
  const stage = {replaceChildren(...options){this.options = options;}};
  const room = {}, choice = {};
  ui.Option = class { constructor(text,value){Object.assign(this,{text,value});} };
  ui.document.getElementById = id => ({pzStageSel:stage,pzLevelSel:room,pzChoiceSel:choice})[id];
  for (const [level,topic,expected,selected] of [
    [null,null,"gold","all"], ["guided","early","silver","efficiency"],
    ["standard","efficiency","gold","efficiency"], ["challenge","late","jade","defense"],
    ["throne","mid","throne","all"], ["silver","push_fold","silver","push_fold"],
  ]) {
    ui.initPuzzleRoom(level,topic);
    assert.equal(room.value,expected);
    assert.equal(stage.value,selected);
    assert.equal(stage.options[0].text,"综合演练");
    assert.deepEqual(stage.options.map(o=>o.value),["all","efficiency","speed_value","call","riichi","push_fold","defense","placement"]);
    assert.equal(run("pzStage"),selected);
  }
  const key = run("PZ_FILTER_KEY");
  const store = new Map();
  ui.localStorage = {getItem:k=>store.get(k) ?? null,setItem:(k,v)=>store.set(k,v)};
  store.set("stage","defense");
  for (const [old, current] of Object.entries({basic_eff:"efficiency",shape_value:"speed_value",
      safe_fold:"defense",all_last:"placement",counter_intuitive:"all"})) {
    store.set(key,JSON.stringify({level:"throne",stage:old,num_choices:0}));
    ui.initPuzzleRoom();
    assert.equal(stage.value,"all");
    assert.equal(choice.value,"0");
    assert.equal(room.value,"throne");
    assert.deepEqual(JSON.parse(store.get(key)),{level:"throne",num_choices:0});
    ui.initPuzzleRoom(null,old);
    assert.equal(stage.value,current);
    assert.equal(JSON.parse(store.get(key)).stage,undefined);
  }
  ui.loadPuzzle = () => {};
  ui.setPuzzleStage("call");
  assert.equal(choice.value,"0");
  ui.setPuzzleStage("all");
  ui.setPuzzleChoices(4);
  ui.setPuzzleStage("call");
  assert.equal(choice.value,"2");
  ui.initPuzzleRoom();
  ui.setPuzzleLevel("silver");
  assert.equal(stage.value,"all");
  assert.equal(choice.value,"4");
  ui.setPuzzleStage("placement");
  assert.equal(choice.value,"4");
  ui.setPuzzleStage("call");
  ui.setPuzzleChoices(2);
  ui.setPuzzleStage("all");
  assert.equal(choice.value,"2");
  ui.setPuzzleChoices(4);
  ui.setPuzzleStage("call");
  ui.setPuzzleChoices(0);
  ui.setPuzzleStage("all");
  assert.equal(choice.value,"0");
  ui.document.hidden = false;
  ui.setTimeout = () => {};
  let request;
  ui.fetch = async path => {request = new URL(path, "http://localhost");};
  ui.setPuzzlePrefetch(true);
  assert.equal(request.searchParams.get("stage"),"all");
  assert.equal(request.searchParams.get("level"),"silver");
  assert.equal(request.searchParams.get("num_choices"),"0");
});

test("filters stay usable, abort in-flight puzzles and ignore stale completions", async () => {
  const {ui,run} = session();
  const calls = [], errors = [], nodes = {};
  ui.console = {error:e=>errors.push(e)};
  ui.showToast = msg=>errors.push(msg);
  ui.AbortController = AbortController;
  ui.Option = class {};
  ui.document.getElementById = id => nodes[id] ??= {replaceChildren(){}};
  const selectors = ["pzLevelSel","pzStageSel","pzChoiceSel"].map(ui.document.getElementById);
  ui.document.querySelectorAll = q => q === "#subPuzzle select" ? selectors : [];
  ui.bindPuzzleHandFocus = {};
  run("clearOpponentCues=setPuzzlePrefetch=renderPuzzleStats=()=>{}");
  ui.fetch = (url,opts) => {
    assert.equal(url,"/api/puzzle");
    const pending = Promise.withResolvers();
    calls.push({...pending,signal:opts.signal,body:JSON.parse(opts.body)});
    return pending.promise;
  };
  ui.loadPuzzle();
  for (const [change,level,stage,count] of [
    [()=>ui.setPuzzleLevel("jade"),"jade","all",4],
    [()=>ui.setPuzzleStage("defense"),"jade","defense",4],
    [()=>ui.setPuzzleChoices(2),"jade","defense",2],
  ]) {
    assert.ok(selectors.every(el=>!el.disabled));
    const previous = calls.at(-1);
    change();
    assert.ok(previous.signal.aborted);
    assert.equal(calls.at(-1).signal.aborted,false);
    assert.deepEqual(calls.at(-1).body,{level,stage,num_choices:count});
  }
  assert.equal(calls.length,4);
  calls[0].reject(new DOMException("cancelled","AbortError"));
  calls[1].reject(new Error("stale"));
  calls[2].resolve(ok({model_tag:MODEL,puzzle_id:"old"}));
  await flush();
  assert.equal(run("pzLoading && !pzData"),true);
  assert.equal(nodes.genPuzzleBtn.disabled,true);
  assert.equal(nodes.genPuzzleBtn.textContent,"生成中…");
  calls[3].resolve(ok({model_tag:MODEL,puzzle_id:"new"}));
  await flush();
  assert.equal(run("pzData.puzzle_id"),"new");
  assert.equal(run("pzLoading"),false);
  assert.equal(nodes.genPuzzleBtn.disabled,false);
  assert.deepEqual(errors,[]);
  ui.syncPuzzleRoom("gold","all");
  ui.restorePuzzleFromHistory(0);
  assert.equal(run("pzStage"),"defense");
});

test("puzzle replay imports, generation and filters commit only the newest request", async () => {
  for (const [first, second] of [["generation","import"], ["import","import"], ["import","filter"]]) {
    const {ui,run,node} = playScene();
    ui.AbortController = AbortController;
    ui.bindPuzzleHandFocus = {};
    run("activeTab='puzzle'; clearOpponentCues=setPuzzlePrefetch=()=>{}");
    const calls = [];
    ui.fetch = (url, opts) => {
      const pending = Promise.withResolvers();
      calls.push({...pending,signal:opts.signal});
      return pending.promise;
    };
    const request = (kind, seed) => kind === "import"
      ? ui.applyImportedJson({model:MODEL,replay:{seed,steps:[]}}, "puzzle") : ui.loadPuzzle(true);
    const old = request(first, 1), latest = request(second, 2);
    assert.equal(calls[0].signal.aborted, true);
    // Even a server that completes after abort must not win the race.
    calls[0].resolve(ok({model_tag:MODEL,board:{},puzzle_id:"old"}));
    await old;
    assert.equal(run("pzLoading && !pzData"), true);
    assert.equal(node("genPuzzleBtn").disabled, true);
    calls[1].resolve(ok({model_tag:MODEL,board:{},puzzle_id:"new"}));
    await latest;
    assert.equal(run("pzData.puzzle_id"), "new");
    assert.equal(run("pzHistory.length"), 1);
    assert.equal(node("genPuzzleBtn").disabled, false);
  }
});

test("a slow local puzzle file cannot replace a later drop", async () => {
  const {ui,run} = session();
  const pending = Promise.withResolvers();
  const file = turn => JSON.stringify({...example,round:{...example.round,turn}});
  const first = ui.importJsonFile({text:()=>pending.promise});
  await ui.importJsonFile({text:async()=>file(2)});
  pending.resolve(file(1));
  await first;
  assert.equal(run("pzData.turn"), 2);
  assert.equal(run("pzHistory.length"), 1);
});

test("a saved puzzle unlocks immediately and cancelled import failures stay silent", async () => {
  const {ui,run,node} = playScene();
  ui.AbortController = AbortController;
  run("activeTab='puzzle'; clearOpponentCues=setPuzzlePrefetch=renderPuzzleStats=syncPuzzleRoom=()=>{}");
  const pending = Promise.withResolvers();
  ui.fetch = () => pending.promise;
  const replay = {model:MODEL,replay:{seed:2,steps:[]}};
  const old = ui.applyImportedJson(replay);
  await ui.applyImportedJson(copy(example));
  assert.equal(run("!pzLoading && pzData._imported"), true);
  pending.reject(new Error("stale"));
  await old;
  const saved = run("pzData");
  ui.fetch = async () => ({ok:false,text:async()=>"bad replay"});
  await assert.rejects(ui.applyImportedJson(replay), /bad replay/);
  assert.equal(run("pzData"), saved);
  assert.equal(node("genPuzzleBtn").disabled, false);
  ui.fetch = async () => ok({model_tag:MODEL,board:{},puzzle_id:"retry"});
  await ui.applyImportedJson(replay);
  assert.equal(run("pzData.puzzle_id"), "retry");
  assert.equal(run("pzHistory.length"), 2);
  assert.equal(node("prevPzBtn").disabled, false);
});

test("live single moves preserve full-pool weights and folded lessons skip hidden work", () => {
  const {ui,run} = session();
  const [first, other] = copy(example.satori_options);
  const target = {live:true,mode:"free",ranked:[first],board:{human_hand:[]},agreed:true};
  first.rel_prob = 42.3;
  assert.match(ui.puzzleDiffCard(target,first,[],{}),/<strong>42.3%<\/strong>/);
  delete first.rel_prob;
  assert.doesNotMatch(ui.puzzleDiffCard(target,first,[],{}),/<strong>100%<\/strong>/);
  run("liveFolded=true;liveDetailFolded=true");
  ui.puzzleRadar = ui.tileHtmlForBoard = () => assert.fail("hidden work");
  target.ranked.push(other);
  delete first.attack;
  const html = ui.puzzleDiffCard(target,first,[],{explanation:{summary:"说明"}});
  assert.match(html,/展开推荐选项[^]*live-detail-fold/);
  assert.doesNotMatch(html,/pz-score-row|说明/);
});

test("live review folds options and details independently across turns without folding puzzle explanations", () => {
  const {ui,run} = session();
  const box = {replaceChildren(){this.innerHTML = ""}};
  ui.document.getElementById = id => id === "playCoach" ? box : {};
  ui.document.querySelector = () => null;
  const [other,pick] = example.satori_options;
  const decision = {puzzle_id:"live:fold",grade:"mid",pick,other,text:"选择",defensive_ok:true};
  ui.renderPlayCoach(decision);
  assert.match(box.innerHTML,/防守合理[^]*aria-expanded="true"[^]*▾/);
  assert.match(box.innerHTML,/live-detail-fold[^]*aria-expanded="true"[^]*▾[^]*pz-validation[^]*playDeepBtn/);
  // Fold upper options only: lower details remain visible
  ui.toggleLiveCoach();
  ui.renderPlayCoach({...decision,turn:2});
  assert.match(box.innerHTML,/Satori 3\.1 推荐度[^]*aria-expanded="false"[^]*▸/);
  assert.doesNotMatch(box.innerHTML,/防守合理|pz-score-row/);
  assert.match(box.innerHTML,/AI解析|pz-public-box/);
  // Fold lower details too: both collapsed, comparison header + 500盘 stay visible
  ui.toggleLiveDetail();
  ui.renderPlayCoach({...decision,turn:3});
  assert.match(box.innerHTML,/live-detail-fold[^]*aria-expanded="false"[^]*▸/);
  assert.doesNotMatch(box.innerHTML,/pz-score-row|AI解析|pz-radar|pz-public-box/);
  assert.match(box.innerHTML,/playDeepBtn/);
  // Puzzle explanations stay unaffected by live folds
  const puzzle = {...run("liveCard"),live:false};
  const html = ui.puzzleDiffCard(puzzle,pick,[],{});
  assert.match(html,/pz-score-row/);
  assert.doesNotMatch(html,/live-fold/);
  // Expand both back
  ui.toggleLiveCoach();
  assert.match(box.innerHTML,/pz-score-row/);
  assert.doesNotMatch(box.innerHTML,/AI解析|pz-public-box/);
  ui.toggleLiveDetail();
  assert.match(box.innerHTML,/▾[^]*pz-score-row[^]*AI解析/);
});

test("live decisions share the puzzle card and cancel pending starts and late polls", async () => {
  const {ui,run} = session();
  const box = {replaceChildren(){this.innerHTML = ""}};
  ui.document.getElementById = id => id === "playCoach" ? box : {};
  run("activeTab='play'; busy=false");
  const [other,pick] = example.satori_options;
  const bad = {puzzle_id:"live:one",grade:"mid",pick,other,text:"选择",topic:"牌效",defensive_ok:true};
  bad.theme = "防守避铳";
  bad.points = [{label:"代价",tone:"warn",text:"退到三向听"}];
  const requests = [];
  let resolveStart, resolvePoll;
  const reply = data => ({ok:true,json:async()=>data});
  const flush = () => new Promise(resolve=>setImmediate(resolve));
  ui.fetch = async (path,opts) => {
    const body = opts && JSON.parse(opts.body);
    requests.push([path,body]);
    if (path.endsWith("cancel_analysis")) return reply(body);
    if (!opts) return new Promise(resolve=>resolvePoll=resolve);
    return new Promise(resolve=>resolveStart=resolve);
  };
  ui.renderPlayCoach(bad);
  assert.match(box.innerHTML,/pz-ai-theme">· 防守避铳[^]*pz-ai-tag warn">代价<\/span><span>退到三向听/);
  assert.equal(requests.length,0);
  assert.equal(box.innerHTML.match(/pz-score-row/g).length,2);
  assert.match(box.innerHTML,/防守合理[^]*pz-legend[^]*pz-radar[^]*500盘推演[^]*playDeepBtn[^]*AI解析/);
  assert.doesNotMatch(box.innerHTML,/pz-cut-risk/);
  ui.triggerDeepRollout(true);
  assert.deepEqual(requests[0][1],{puzzle_id:"live:one",n:500,other_id:pick.action_id});
  assert.match(box.innerHTML,/500盘推演中[^]*0 \/ 500[^]*>取消</);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"early"}));
  await flush();
  assert.deepEqual(requests.at(-1),["/api/puzzle_cancel_analysis",{job_id:"early"}]);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"late"}));
  await flush();
  ui.renderPlayCoach({...bad,grade:"ok",pick:{...pick,relative_pt:-.003}});
  resolvePoll(reply({job_id:"late",status:"ready",data:{},n:500}));
  await flush();
  assert.deepEqual(requests.at(-1),["/api/puzzle_cancel_analysis",{job_id:"late"}]);
  assert.match(box.innerHTML,/pz-score-head[^]*Satori 3\.1 推荐度/);
  assert.match(box.innerHTML,/pz-radar[^]*攻防净差[^]*和牌路线分布/);
  assert.match(box.innerHTML,/playDeepBtn/);
  assert.doesNotMatch(box.innerHTML,/ΔQ|与首选一致/);
  assert.equal(box.innerHTML.match(/pz-score-row/g).length,2);
  assert.equal(run("liveCard.analysis"),undefined);
  ui.renderPlayCoach({...bad,puzzle_id:"live:two",pick:{...pick,mjai_type:"reach"}});
  assert.match(box.innerHTML,/pz-radar/);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"done"}));
  await flush();
  const data = {
    [other.action_id]:{win_rate:30,deal_in_rate:8,robust_ev:100},
    [pick.action_id]:{win_rate:25,deal_in_rate:12,robust_ev:-50},
  };
  resolvePoll(reply({job_id:"done",status:"ready",data,n:500}));
  await flush();
  assert.equal(box.innerHTML.split("pz-validation")[1].match(/pz-public-metric/g).length,3);
  assert.match(box.innerHTML,/500盘推演[^]*局均收支[^]*30\.0%[^]*25\.0%[^]*8\.0%[^]*12\.0%/);
  assert.doesNotMatch(box.innerHTML,/playDeepBtn|>500盘</);
});

test("structured lessons keep the recommendation, costs and risks in order", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(fixture("riichi-pressure"));
  const data = run("pzRevealed = true; pzData");
  for (const [theme,lead,facts] of [
    ["防守避铳","现物七索能防对家立直，西尚未确认安全。",[
      ["代价","切七索退到三向听，切西可留两向听"],
      ["风险","预计即铳率：切七索约 0.4%，切西约 3.7%"]]],
    ["迂回兜牌","面对上家副露，切五筒在保一向听的同时更稳。",[
      ["代价","同为一向听，切四万多 4 枚进张"],
      ["风险","预计即铳率：切五筒约 0.5%，切四万约 10.0%"]]],
    ["攻守对攻","切九索维持一向听，切一万退到两向听。",[
      ["风险","一万是对家的现物，切九索尚未确认安全"],
      ["风险","预计即铳率：切九索约 10.7%，切一万约 1.4%"]]],
    ["牌效推进","切六万后，三筒、六筒都能配成雀头。",[["牌效","进听后平均等 6 枚"]]],
  ]) {
    const points = facts.map(([label,text]) => ({label,text,tone:label === "牌效" ? "" : "warn"}));
    const explanation = {theme,points,tip:{lead,follow:"保留门清，争取立直。"},diagram:null};
    const html = ui.puzzleDiffCard(data,data.ranked[1],[],{explanation});
    assert.ok(html.includes(`data-topic="AI解析">AI解析<span class="pz-ai-theme">· ${theme}</span>`));
    assert.ok(html.includes(`class="pz-ai-lead">${lead}</div>`));
    assert.deepEqual([...html.matchAll(/<li class="has-tag"><span class="pz-ai-tag( warn)?">([^<]+)<\/span><span>([^<]+)<\/span><\/li>/g)]
      .map(([,tone,label,text]) => ({tone:(tone || "").trim(),label,text})), points);
    assert.doesNotMatch(html,/保留门清|pz-hand-diagram/);
  }
});

test("legacy pressure renders the expert tip without a diagram or redundant table recap", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(fixture("riichi-pressure"));
  const data = run("pzRevealed = true; pzData");
  const diff = ({
    ai_shanten:2, user_shanten:2, ai_only:[], user_only:[], shared:[],
    explanation:{
      topic:"押退判断", tip:{lead:"两手都保留七对子路线。", follow:"现物三索能防上家的立直。"},
      diagram:null, plan:{table:"重复场面"}, dama:{}, public:{defense:{},dora:{}},
    },
  });
  const html = ui.puzzleDiffCard(data, data.ranked[1], [], diff);
  assert.match(html, /pz-ai-kicker" data-topic="AI解析">AI解析/);
  assert.match(html, /pz-ai-lead">两手都保留七对子路线。/);
  assert.match(html, /pz-ai-list"><li>现物三索能防上家的立直<\/li><\/ul>/);
  diff.explanation.tip.follow = " 甲；；乙。 丙。";
  assert.match(ui.puzzleDiffCard(data,data.ranked[1],[],diff), /<li>甲<\/li><li>乙<\/li><li>丙<\/li>/);
  diff.explanation.tip.follow = "";
  assert.doesNotMatch(ui.puzzleDiffCard(data,data.ranked[1],[],diff), /pz-ai-list/);
  assert.match(html, /data-topic="AI解析"/);
  assert.match(html, /七对子/);
  assert.match(html, /现物/);
  assert.doesNotMatch(html, /pz-hand-diagram|重复场面/);
  diff.explanation.diagram = {kind:"blocks",title:"搭子",rows:[{label:"搭子",groups:[["1m","2m"]]}]};
  assert.match(ui.puzzleDiffCard(data,data.ranked[1],[],diff),/pz-hand-diagram/);
});

test("import rejects mismatched simulation models and action slots",async () => {
  const {ui,run} = session();
  const data = copy(example);
  const [first,second] = data.satori_options;
  first.intent = {model_tag:"other", win_rate:99};
  second.intent = {model_tag:MODEL, win_rate:30, action_idx:99};
  await ui.applyImportedJson(data);
  const restored = run("pzData");
  assert.equal(restored.analysis,null);
  const payload = ui.buildCurrentExportPayload().payload;
  assert.equal(payload.satori_options[1].intent,undefined);
});

test("replay-only imports send game actions without saved grades or choices",async () => {
  const {ui,run} = session();
  const replay = {seed:73, steps:[{"0":13}], pov_seat:0, game_mode:"4p-red-east"};
  const response = {model_tag:MODEL,board:{round_label:"东2局"},turn:3};
  let called = 0;
  ui.fetch = async (path,opts) => {
    called++;
    assert.equal(path,"/api/import_as_puzzle");
    assert.deepEqual(JSON.parse(opts.body),{...replay,max_choices:4});
    return {ok:true,json:async () => response};
  };
  const input = {...example,model:"satori-2.0", replay:{...replay,q:12,grade:"ok"},user_choice:{letter:"A"}};
  await ui.applyImportedJson(input);
  assert.equal(called,1);
  await ui.applyImportedJson({...input, game_mode:"东风场", replay:{...replay, game_mode:undefined}});
  assert.equal(called,2);
  await ui.applyImportedJson({...input,model:"satori-3.0"}, "puzzle");
  assert.equal(called,3);
  assert.equal(run("pzData"),response);
  await assert.rejects(ui.applyImportedJson({...input,model:"other",replay:null}),/无法重新评估/);
  await assert.rejects(ui.applyImportedJson({...input,model:MODEL,schema:"old",replay:null}),/无法重新评估/);
  assert.equal(run("pzData"),response);
  assert.throws(()=>ui.checkedSatori({model_tag:"other"}),/版本不匹配/);
});

test("3.0 snapshots without a replay retain read-only native actions", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson({...copy(example), model:"satori-3.0", replay:null}, "puzzle");
  assert.equal(run("pzData.model_tag"), "satori-3.0");
  assert.equal(run("pzData._imported"), true);
  assert.equal(run("pzData.ranked[0].action_id"), example.satori_options[0].action_id);
});

test("drawn and concealed copies retain separate native IDs", async () => {
  const {ui,run} = session();
  const sample = copy(example);
  const moves = sample.satori_options;
  moves[0].native_mjai = {tsumogiri:false};
  moves[1] = {...moves[0],action_id:142,letter:"B",native_mjai:{tsumogiri:true}};
  await ui.applyImportedJson(sample,"puzzle");
  const pool = run("pzData.ranked");
  assert.match(ui.puzzleActionName(pool[0]),/（手切）$/);
  assert.match(ui.puzzleActionName(pool[1]),/（摸切）$/);
  assert.equal(ui.physicalDiscard(pool,"8m",false).action_id,140);
  assert.equal(ui.physicalDiscard(pool,"8m",true).action_id,142);
  assert.equal(ui.physicalDiscard([pool[0]],"8m",true,pool[0]),undefined);
  assert.deepEqual(copy(ui.buildCurrentExportPayload().payload.satori_options.map(o=>o.action_id)),[140,142,300,480]);
});

test("an invalid or repeated action cannot steal another option's stored score",async () => {
  const {ui} = session();
  for (const value of ["15",example.satori_options[0].action_id,-1,682,null]) {
    const sample = copy(example);
    sample.satori_options[1].action_id = value;
    await assert.rejects(ui.applyImportedJson({...sample,replay:null}),/无法重新评估/);
  }
});

test("play exports use the current model and separate hints",async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(example);
  run("activeTab='play';gState={...pzData.board, game_mode: '4p-red-east', model_tag:SATORI_MODEL_TAG, hint:{available:true, model_tag:SATORI_MODEL_TAG,top:[{idx:7}]}}");
  const payload = ui.buildCurrentExportPayload().payload;
  assert.equal(payload.model,MODEL);
  assert.equal(payload.schema,"konten-dojo-v3");
  assert.equal(payload.game_mode,"4p-red-east");
  assert.deepEqual(copy(payload.satori_hint),[{idx:7}]);
  assert.equal(payload.satori_options,undefined);
  run("gState.hint.model_tag='other'");
  assert.equal(ui.buildCurrentExportPayload().payload.satori_hint,null);
  run("gState.model_tag='other'");
  assert.equal(ui.buildCurrentExportPayload(),null);
});

test("Paipu refresh ignores older responses even during JSON decoding", async () => {
  const {ui,run} = session();
  const older = Promise.withResolvers();
  ui.renderPaipuLibrary = () => {};
  ui.fetch = async () => ({ok:true,json:()=>older.promise});
  const pending = ui.refreshPaipuLibrary();
  await flush();
  ui.fetch = async () => ok({entries:[{id:"new"}]});
  await ui.refreshPaipuLibrary();
  older.resolve({entries:[{id:"old"}]});
  await pending;
  assert.equal(run("paipuLibEntries[0].id"),"new");
});

test("Paipu ledger shows dated rows and a library summary, hiding headers for empty filters", () => {
  const {ui,run,list} = session();
  const summary = {};
  ui.document.getElementById = id => id === "plFabSummary" ? summary : id === "paipuLibList" ? list : null;
  run("paipuLibEntries=[];renderPaipuLibrary()");
  assert.equal(summary.textContent,"暂无牌谱");
  assert.equal(summary.hidden,true);
  ui.rows = [
    {category:"majsoul",source:"tenhou",id:"t",rank:4,score:-1100,time_str:"2026-12-21 10:30"},
    {category:"puzzle",id:"p",title:"南4局 · 第10巡"},
    {category:"play",id:"g",title:"东2局"},
  ];
  run("paipuLibEntries=rows;renderPaipuLibrary()");
  assert.equal(summary.textContent,"2 局 · 1 题");
  assert.equal(summary.hidden,false);
  assert.match(list.innerHTML,/日期[^]*来源[^]*顺位[^]*终局点[^]*操作[^]*12-21[^]*天凤[^]*4位[^]*-1,100/);
  assert.match(list.innerHTML,/何切[^]*南4 10巡[^]*重做[^]*转全局[^]*续局/);
  run("paipuLibFilter='majsoul';renderPaipuLibrary()");
  assert.doesNotMatch(list.innerHTML,/pl-ledger-head/);
  assert.equal(summary.textContent,"2 局 · 1 题");
});

test("older reviews show only final scores until a successful Satori 3.1 rescore",async () => {
  const {ui,run,list} = session();
  const row = {model_tag:"satori-3.0",category:"majsoul",id:"replay1",rank:2,score:30900,overall_play:51,bad_count:77};
  ui.row = row;
  run("paipuLibEntries=[row];renderPaipuLibrary()");
  assert.match(list.innerHTML,/class="pl-row-card"[^>]*data-rank="2"/);
  assert.match(list.innerHTML,/class="pl-rank">2位<\/b>\s*<span class="pl-score">30,900<\/span>/);
  assert.match(list.innerHTML,/title="用 Satori 3.1 重新复盘"[^>]*>\s*重评<\/button>/);
  assert.match(list.innerHTML,/旧版模型记录 · 请点击「重评」使用 Satori 3.1 更新/);
  assert.doesNotMatch(list.innerHTML,/51分|错题\(77\)/);
  const entry = {...row,model_tag:MODEL,bad_count:0,overall_play:80};
  const calls = [];
  ui.fetch = async (path,options) => {
    calls.push([path,options?.method]);
    return {ok:true,json:async ()=>({ok:true,entry,entries:[entry]})};
  };
  await Promise.all([ui.reviewSavedPaipu(row.id),ui.reviewSavedPaipu(row.id)]);
  assert.deepEqual(calls,[["/api/paipu/review/replay1","POST"],["/api/paipu/list?category=all",undefined]]);
  assert.match(list.innerHTML,/80分/);
  assert.doesNotMatch(list.innerHTML,/用 Satori 3.1 重新复盘/);
});

function librarySession() {
  const state = session();
  const {ui,run,list} = state;
  const nodes = {paipuLibList:list,plFabSummary:{},plExportBtn:{},plDeleteBtn:{},plUrlInput:{},
    plUrlBtn:{classList:{toggle(key,on){this[key]=on;}}},
    plClear:{},plViews:{hidden:true},plSortPop:{hidden:true},plViewBtn:{},
    plSortBtn:{setAttribute(k,v){this[k]=v;}}};
  ui.document.getElementById = id => nodes[id];
  const game = {category:"majsoul",model_tag:MODEL};
  ui.rows = [
    {...game,id:"a",rank:1,room:"玉之间",pov_name:"Alice",seats:[{name:"对家"}],score:41000,
      time_str:"12-20 12:34",bad_count:2,overall_play:89,match_rate:72,tags:["押引"],starred:true,ms_uuid:"uuid123"},
    {...game,id:"b",rank:4,room:"特上",source:"tenhou",score:9000,bad_count:12,overall_play:63,match_rate:91},
    {id:"c",category:"puzzle",title:"练习",subtitle:"东一局",tags:["押引"]},
    {...game,id:"d",rank:2,score:31000,model_tag:"old"},
    {...game,id:"e",rank:3,score:19000,overall_play:77,bad_count:0},
  ];
  run("paipuLibEntries=rows;renderPaipuLibrary()");
  return {...state,nodes,ids:()=>run("paipuResults().map(e=>e.id).join('')")};
}

test("Paipu quick tags show overflow, edit one row independently and share the detail editor", () => {
  const {ui,run,list} = librarySession();
  const chips = tags => ui.paipuChips({id:"q",tags});
  assert.match(chips([]),/>\+标签<\/button>$/);
  for (const tags of [["一"],["一","二"],["一","二","三"],["一","二","三","四"]]) {
    assert.match(chips(tags),/>\+<\/button>$/);
  }
  assert.equal((chips(["一","二","三","四"]).match(/data-tag=/g) || []).length,2);
  assert.match(chips(["一","二","三"]),/title="#一 · #二 · #三"/);
  assert.doesNotMatch(chips(['"><img>']),/<img>/);
  let stops = 0;
  const click = id => ui.togglePaipuTagEditor({stopPropagation(){stops++;}},id);
  const count = () => (list.innerHTML.match(/class="pl-editor"/g) || []).length;
  ui.togglePaipuSelection({target:{closest:()=>false}},"c");
  assert.equal(count(),0);
  click("a");
  assert.equal(stops,1);
  assert.equal(count(),1);
  assert.equal(run("paipuLibSelectedId"),"c");
  assert.equal(run("paipuLibExpandedId"),null);
  assert.doesNotMatch(list.innerHTML,/pl-bads-box/);
  ui.togglePaipuExpand("a");
  assert.equal(count(),1);
  assert.match(list.innerHTML,/class="pl-bads-box"><div class="pl-editor" data-id="a"/);
  click("a");
  assert.equal(count(),0);
  assert.equal(run("paipuLibExpandedId"),"a");
  click("d");
  click("c");
  assert.equal(count(),1);
  assert.match(list.innerHTML,/class="pl-editor" data-id="c"/);
  ui.togglePaipuMenu("plViews");
  assert.equal(count(),0);
  click("a");
  ui.paipuEscape({key:"Escape"});
  assert.equal(count(),0);
  assert.equal(run("paipuLibExpandedId"),"a");
});

test("Paipu quick add button and Enter share submission, retain the editor across changes", async () => {
  const {ui,run,list} = librarySession();
  const event = {stopPropagation(){}};
  ui.togglePaipuTagEditor(event,"b");
  assert.match(list.innerHTML,/placeholder="输入自定义标签…"[^]*Enter'\) submitPaipuTag\(this\)[^]*onclick="submitPaipuTag\(this.previousElementSibling\)">添加/);
  assert.match(list.innerHTML,/>完成<\/button>/);
  assert.match(list.innerHTML,/data-tag="押引"[^>]*>押引<\/button>/);
  const sent = [];
  ui.fetch = async (path,opts) => {
    sent.push([path,opts.method,JSON.parse(opts.body).tags]);
    return {ok:true};
  };
  const input = {closest:()=>({dataset:{id:"b"}})};
  for (const word of [" #押引 ","鸣牌"]) {
    input.value = word;
    await ui.submitPaipuTag(input);
    assert.equal(input.value,"");
    assert.equal(run("paipuLibTagEditId"),"b");
  }
  assert.match(list.innerHTML,/#押引 ×/);
  await ui.editPaipuTag("b","押引",true);
  assert.equal(run("paipuLibTagEditId"),"b");
  assert.deepEqual(sent,[
    ["/api/paipu/b/meta","PATCH",["押引"]],
    ["/api/paipu/b/meta","PATCH",["押引","鸣牌"]],
    ["/api/paipu/b/meta","PATCH",["鸣牌"]],
  ]);
});

test("Paipu menu renames and merges tags, follows the active tag and confirms removal inline", async () => {
  const {ui,run,nodes,ids} = librarySession();
  ui.rows[0].tags.push("立直");
  ui.rows[1].tags = ["立直"];
  const event = {stopPropagation(){}};
  const sent = [], toasts = [];
  ui.showToast = message => toasts.push(message);
  ui.fetch = async (path,opts) => {
    const data = JSON.parse(opts.body);
    sent.push([path,opts.method,data]);
    return {ok:true,json:async()=>({...data,updated:data.new_tag ? 2 : 3})};
  };
  ui.choosePaipuView("#押引");
  ui.togglePaipuMenu("plViews");
  const menu = nodes.plViews;
  assert.match(menu.innerHTML,/标签<\/span>[^]*>管理</);
  ui.togglePaipuTagManage(event);
  assert.match(menu.innerHTML,/>完成<[^]*>改名<[^]*>删除</);
  ui.setPaipuTagAction(event,"rename","押引");
  assert.match(menu.innerHTML,/value="押引"[^]*Enter[^]*>保存<[^]*>取消</);
  await ui.managePaipuTag(event," ## ");
  assert.equal(sent.length,0);
  await ui.managePaipuTag(event," #立直 ");
  assert.deepEqual(sent[0],["/api/paipu/tags/manage","POST",{old_tag:"押引",new_tag:"立直"}]);
  assert.equal(menu.hidden,false);
  assert.equal(run("paipuLibFilter"),"#立直");
  assert.equal(ids(),"abc");
  assert.equal(ui.rows[0].tags.join(","),"立直");
  assert.match(menu.innerHTML,/#立直<small>3/);
  ui.setPaipuTagAction(event,"delete","立直");
  assert.match(menu.innerHTML,/从 3 场移除？[^]*仅移除标签，保留牌谱[^]*>确认<[^]*>取消</);
  ui.setPaipuTagAction(event);
  assert.equal(sent.length,1);
  ui.setPaipuTagAction(event,"delete","立直");
  await ui.managePaipuTag(event);
  assert.deepEqual(sent[1],["/api/paipu/tags/manage","POST",{old_tag:"立直",new_tag:null}]);
  assert.equal(run("paipuLibFilter"),"all");
  assert.equal(ids(),"abcde");
  assert.equal(ui.rows[0].starred,true);
  assert.doesNotMatch(menu.innerHTML,/pl-tag-mgr-btn/);
  assert.match(toasts.at(-1),/牌谱已保留/);
});

test("Paipu global tag failure leaves filter, editor and entries intact", async () => {
  const {ui,run,nodes,ids} = librarySession();
  const event = {stopPropagation(){}};
  ui.choosePaipuView("#押引");
  ui.togglePaipuMenu("plViews");
  ui.togglePaipuTagManage(event);
  ui.setPaipuTagAction(event,"rename","押引");
  ui.fetch = async () => ({ok:false});
  let toast;
  ui.showToast = msg => {toast=msg;};
  await ui.managePaipuTag(event,"防守");
  assert.match(toast,/失败/);
  assert.equal(run("paipuLibFilter"),"#押引");
  assert.equal(ids(),"ac");
  assert.match(nodes.plViews.innerHTML,/plRenameInput" value="防守"/);
  ui.paipuEscape({...event,key:"Escape"});
  assert.doesNotMatch(nodes.plViews.innerHTML,/plRenameInput/);
  assert.equal(nodes.plViews.hidden,false);
  assert.equal(run("plTagManage"),true);
});

test("Paipu quick add restores the draft after a rejected PATCH", async () => {
  const {ui,nodes,run} = librarySession();
  ui.togglePaipuTagEditor({stopPropagation(){}},"c");
  nodes.plTagInput = {value:"",focus(){}};
  ui.showToast = () => {};
  ui.fetch = async () => ({ok:false});
  await ui.submitPaipuTag({value:"新标签",closest:()=>({dataset:{id:"c"}})});
  assert.equal(nodes.plTagInput.value,"新标签");
  assert.equal(run("paipuLibTagEditId"),"c");
  assert.equal(ui.rows[2].tags.join(","),"押引");
});

test("Paipu local search updates averages and Enter only reviews links", () => {
  const {ui,ids,list,nodes} = librarySession();
  let reviews = 0;
  ui.reviewPaipuUrl = () => reviews++;
  for (const word of ["alice","对家","玉之间","12-20","uuid123","1位"]) {
    ui.searchPaipu(word);
    assert.equal(nodes.plUrlBtn.classList["is-ready"],false);
    assert.equal(ids(),"a");
    assert.match(list.innerHTML,/均顺 · 1场/);
    ui.paipuSearchKey({key:"Enter",target:{value:word}});
  }
  assert.equal(reviews,0);
  for (const [word,expected] of [["押引","ac"],["#押引","ac"],["雀魂","ade"],["天凤","b"],["练习","c"],["东一局","c"]]) {
    ui.searchPaipu(word);
    assert.equal(ids(),expected);
  }
  assert.doesNotMatch(list.innerHTML,/均顺/);
  for (const value of ["https://tenhou.net/?log=x","mahjongsoul.com/?paipu=x","maj-soul.com/?paipu=x","2025122201gm-0001-0000-12abcdef"]) {
    ui.searchPaipu(value);
    assert.equal(nodes.plUrlBtn.classList["is-ready"],true);
    assert.equal(ids(),"abcde");
    ui.paipuSearchKey({key:"Enter",target:{value}});
  }
  assert.equal(reviews,4);
  assert.equal(nodes.plClear.hidden,false);
  ui.searchPaipu("");
  assert.equal(nodes.plClear.hidden,true);
  assert.equal(nodes.plUrlBtn.classList["is-ready"],false);
  for (const value of ["https://example.org/?paipu=x","https://tenhou.net/?log=","https://game.maj-soul.com/"]) {
    ui.searchPaipu(value);
    assert.equal(nodes.plUrlBtn.classList["is-ready"],false);
  }
  ui.searchPaipu(" https://game.maj-soul.com/1/?paipu=abc ");
  assert.equal(nodes.plUrlBtn.classList["is-ready"],true);
  ui.clearPaipuFilters();
  assert.equal(nodes.plUrlBtn.classList["is-ready"],false);
});

test("Paipu snapshot titles stay separate from subtitles and quick tags", () => {
  const {ui,list} = librarySession();
  for (const [category,subtitle] of [["puzzle","玉之间 · 攻守押引"],["play","31,200点 · 1位"]]) {
    Object.assign(ui.rows[2],{category,title:"东3局 · 第11巡",subtitle,tags:["押引","防守"]});
    ui.setPaipuLibFilter(category);
    assert.match(list.innerHTML,/class="pl-row-info"[^>]*>东3 11巡<\/b>/);
    const [main,sub] = list.innerHTML.split('<div class="pl-metrics pl-row-sub">');
    assert.doesNotMatch(main,/pl-chip|togglePaipuTagEditor/);
    assert.ok(sub.includes(`<span class="pl-snapshot-subtitle">${subtitle}</span>`));
    assert.match(sub,/pl-snapshot-tags[^]*?>#押引<\/button>[^]*?>#防守<\/button>[^]*?>\+<\/button>/);
  }
});

test("Paipu source options combine with views and rank, highlight and reset", () => {
  const {ui,ids,run,nodes} = librarySession();
  const menu = nodes.plViews.innerHTML;
  assert.deepEqual([...menu.matchAll(/data-key="([^"]+)"/g)].map(m=>m[1]),
    ["all","starred","#押引"]);
  assert.match(menu,/pl-tag-mgr-btn/);
  assert.doesNotMatch(menu,/雀魂|天凤|何切|全局|四位对局|高恶手|待补算/);
  ui.togglePaipuMenu("plSortPop");
  assert.equal(nodes.plSortPop.hidden,false);
  assert.match(nodes.plSortPop.innerHTML,/来源[^]*?不限[^]*?雀魂[^]*?天凤[^]*?全局[^]*?何切[^]*?局制[^]*?顺位/);
  ui.rows.push({id:"f",category:"play",title:"全局"},{...ui.rows[0],id:"g",source:"dojo"});
  for (const [source,expected] of [["majsoul","ade"],["tenhou","b"],["puzzle","c"],["play","fg"]]) {
    ui.setPaipuCondition("source",source);
    assert.equal(ids(),expected);
    assert.equal(nodes.plSortBtn["aria-pressed"],true);
    assert.equal(nodes.plExportBtn.textContent,`导出筛选结果(${expected.length})`);
    assert.equal(run("paipuLibFilter"),"all");
  }
  ui.choosePaipuView("#押引");
  assert.equal(nodes.plViewBtn.textContent,"#押引 ×");
  ui.onPaipuViewBtnClick();
  assert.equal(run("paipuLibFilter"),"all");
  assert.equal(nodes.plViewBtn.textContent,"全部牌谱 ▾");
  ui.choosePaipuView("#押引");
  assert.equal(ids(),"g");
  run("plConditions.rank='4'");
  assert.equal(ids(),"");
  ui.clearPaipuFilters();
  assert.equal(ids(),"abcdefg");
  assert.equal(nodes.plSortBtn["aria-pressed"],false);
  assert.equal(run("plConditions.source"),"");
  for (const [source,expected] of [["majsoul","ade"],["tenhou","b"],["puzzle","c"],["play","fg"],["fourth","b"]]) {
    ui.setPaipuLibFilter(source);
    assert.equal(ids(),expected);
  }
});

test("Paipu format only matches full reviews and puzzle clears incompatible filters", () => {
  const {ui,ids,run,nodes} = librarySession();
  const menu = () => nodes.plSortPop.innerHTML;
  const disabled = () => (menu().match(/ disabled/g) || []).length;
  assert.deepEqual([...menu().matchAll(/<div><b>(.*?)<\/b>/g)].map(m=>m[1]),["排序","来源","局制","顺位","状态"]);
  assert.match(menu(),/状态[^]*disabled>重置<\/button><\/div>$/);
  ui.rows[0].is_hanchan = true;
  ui.rows[1].is_hanchan = false;
  ui.rows[1].room = "旧记录·半庄";
  ui.rows[2].room = "半庄";
  ui.rows[3].room = "雀豪·半庄";
  ui.rows.push({id:"f",category:"majsoul",room:"道场·东风"},{id:"g",category:"play",is_hanchan:false});
  ui.setPaipuCondition("format","east");
  assert.equal(ids(),"bf");
  ui.setPaipuCondition("format","hanchan");
  assert.equal(ids(),"ad");
  ui.setPaipuCondition("rank","1");
  assert.equal(ids(),"a");
  ui.setPaipuCondition("source","puzzle");
  assert.equal(ids(),"c");
  assert.equal(run("plConditions.format + plConditions.rank"),"");
  assert.equal(disabled(),8);
  assert.equal(nodes.plSortBtn["aria-pressed"],true);
  ui.setPaipuCondition("source","play");
  assert.equal(disabled(),0);
  ui.clearPaipuFilters();
  assert.equal(nodes.plSortBtn["aria-pressed"],false);
  assert.equal(disabled(),1);
  ui.setPaipuCondition("sort","bad");
  assert.equal(disabled(),0);
  assert.equal(nodes.plSortBtn["aria-pressed"],true);
});

test("mistake sets share the ledger and filters but never duplicate game averages", async () => {
  const {ui,run,ids,list,nodes} = librarySession();
  const avg = ui.paipuAverages(ui.rows);
  const bads = [{label:"东1局",turn:3,actual:"1m",best:"2m",relative_pt:-.2},{label:"南2局",turn:6}];
  const seats = [0,1,2,3].map(seat=>({seat,name:"玩家"+seat,rank:seat+1,score:32000-seat*5000,
    bads:seat===0?bads:[],bad_count:seat===0?2:0}));
  ui.rows.push({category:"mistake_set",source:"tenhou",id:"set",room:"特上·半庄",
    mistake_count:2,rank:1,score:32000,tags:["复习"],pov_seat:0,seats,match_rate:91,overall_play:88,overall_luck:65},
    {category:"mistake_set",id:"old",mistake_count:12},
    {category:"mistake_set",id:"east",is_hanchan:false,rank:2,mistake_count:3});
  assert.equal(ui.paipuAverages(ui.rows),avg);
  ui.setPaipuCondition("rank","1");
  ui.setPaipuCondition("format","hanchan");
  ui.setPaipuCondition("source","mistake_set");
  assert.equal(ids(),"set");
  assert.equal(run("plConditions.format + plConditions.rank"),"hanchan1");
  assert.match(nodes.plSortPop.innerHTML,/来源[^]*雀魂[^]*天凤[^]*全局[^]*何切[^]*错题集[^]*局制/);
  assert.doesNotMatch(nodes.plSortPop.innerHTML,/ disabled/);
  assert.match(list.innerHTML,/pl-badge [^>]+>错题集<[^]*pl-rank">1位[^]*pl-score">32,000[^]*openSavedMistakeSet\('set',0,'puzzle'\)">错题\(2\)[^]*详情▾/);
  assert.match(list.innerHTML,/妙手[^]*91.0%[^]*操作[^]*88[^]*运气[^]*65[^]*特上·半庄[^]*#复习/);
  assert.doesNotMatch(list.innerHTML,/均顺|重评|补算/);
  ui.togglePaipuExpand("set");
  assert.equal((list.innerHTML.match(/class="pl-seat-pill /g)||[]).length,4);
  assert.match(list.innerHTML,/东1局 3巡[^]*-0.200 pt[^]*南2局 6巡[^]*openSavedMistakeSet\('set',1,'puzzle'\)[^]*openSavedMistakeSet\('set',1,'play'\)/);
  assert.match(list.innerHTML,/exportPaipuLibrary\('set'\)[^]*deletePaipuLibrary\('set'\)/);
  ui.setPaipuSeat("set",2);
  assert.match(list.innerHTML,/错题\(2\)[^]*仅收录原视角/);
  ui.setPaipuCondition("rank","");
  ui.setPaipuCondition("format","east");
  assert.equal(ids(),"east");
  ui.setPaipuCondition("format","");
  ui.fetch = async path => {
    assert.equal(path,"/api/paipu/file/old");
    return ok({payload:{kind:"mistake_set",pov_seat:2,player_name:"旧视角",items:bads}});
  };
  await ui.togglePaipuExpand("old");
  assert.match(list.innerHTML,/旧视角[^]*openSavedMistakeSet\('old',1,'puzzle'\)/);
  assert.match(list.innerHTML,/pl-rank">—<[^]*pl-score">—<[^]*错题\(12\)/);
  assert.doesNotMatch(list.innerHTML,/NaN|undefined|重评|补算|均顺/);
  ui.setPaipuCondition("source","tenhou");
  assert.equal(ids(),"b");
});

test("only the last requested saved entry may change the board, even if its response arrives first", async () => {
  for (const kind of ["dojo","mistakes","majsoul"]) {
    const {ui,run} = playScene();
    run("activeTab='puzzle'; switchTab=()=>{}");
    const applied = [];
    ui.applyImportedJson = data => applied.push(data.id);
    ui.startMajsoulMistakeJob = job => applied.push(job.job_id);
    const first = Promise.withResolvers();
    const reply = id => ok({payload:{id},job_id:id,items:[{}]});
    let requests = 0;
    ui.fetch = () => ++requests === 1 ? first.promise : Promise.resolve(reply("new"));
    const open = id => kind === "dojo" ? ui.openSavedDojoEntry(id,"puzzle")
      : kind === "mistakes" ? ui.openSavedMistakeSet(id) : ui.openSavedMajsoulEntry(id,"puzzle");
    const slow = open("old");
    await open("new");
    first.resolve(reply("old"));
    await slow;
    assert.deepEqual(applied, ["new"], kind);
  }
});

test("a pending archive read yields to a dropped file, a filter change or a new game", async () => {
  for (const action of ["file","filter","game"]) {
    const {ui,run} = playScene();
    run("activeTab='puzzle'; switchTab=()=>{}");
    const applied = [];
    ui.applyImportedJson = data => applied.push(data.id);
    const pending = Promise.withResolvers();
    ui.fetch = () => pending.promise;
    const old = ui.openSavedDojoEntry("old",action === "game" ? "play" : "puzzle");
    if (action === "file") await ui.importJsonFile({text:async()=>'{"id":"file"}'});
    else if (action === "filter") ui.cancelPuzzleRequest();
    else run("gState={session_id:'replacement'}");
    pending.resolve(ok({payload:{id:"old"}}));
    await old;
    assert.deepEqual(applied, action === "file" ? ["file"] : [], action);
  }
});

test("saved mistake detail opens the requested queue position or play turn", async () => {
  const {ui,run} = playScene();
  const job = {job_id:"new",wall_mode:"random",items:[{}, {}, {}]};
  ui.fetch = async () => ok(job);
  ui.requestAnimationFrame = () => {};
  run("renderPuzzleStats=_applyDockModeUi=()=>{}");
  let index, play;
  ui.loadMajsoulMistakeItem = i => {index=i;};
  ui.loadMajsoulPlayTurn = (...args) => {play=args;};
  await ui.openSavedMistakeSet("set",2,"puzzle");
  assert.equal(index,2);
  assert.equal(run("msJob.items.length"),3);
  await ui.openSavedMistakeSet("set",1,"play");
  assert.deepEqual(play,["new",1,"random"]);
});

test("Paipu sort, room search, rank, smart views, tags and menu counts", () => {
  const {ui,ids,run,nodes} = librarySession();
  assert.match(nodes.plViews.innerHTML,/#押引<small>2/);
  assert.doesNotMatch(nodes.plSortPop.innerHTML,/玉之间|房间|重置筛选/);
  for (const [sort,expected] of [["bad","baecd"],["play","beacd"],["rate","abcde"],["score","adebc"]]) {
    run(`plConditions.sort='${sort}';renderPaipuLibrary()`);
    assert.equal(ids(),expected);
    assert.equal(nodes.plSortBtn["aria-pressed"],true);
  }
  ui.clearPaipuFilters();
  run("plConditions.rank='4'");
  assert.equal(ids(),"b");
  ui.searchPaipu("玉之间");
  assert.equal(ids(),"");
  run("plConditions.rank=''");
  assert.equal(ids(),"a");
  ui.clearPaipuFilters();
  run("plConditions.status='bad'");
  assert.equal(ids(),"ab");
  ui.clearPaipuFilters();
  for (const [key,expected] of [["pending","de"],["bad","b"],["fourth","b"],["starred","a"],["#押引","ac"],["tenhou","b"]]) {
    ui.choosePaipuView(key);
    assert.equal(ids(),expected);
  }
});

test("Paipu metadata PATCH, optimistic star rollback and snapshot tag editing", async () => {
  const {ui,run,list} = librarySession();
  let stopped = false, toast;
  const event = {stopPropagation(){stopped=true;}};
  const sent = [];
  ui.fetch = async (url,opts) => {
    sent.push([url,opts.method,JSON.parse(opts.body)]);
    return {ok:true};
  };
  await ui.togglePaipuStar(event,"c");
  assert.ok(stopped);
  assert.equal(run("paipuLibSelectedId"),null);
  assert.deepEqual(sent[0],["/api/paipu/c/meta","PATCH",{starred:true}]);
  ui.togglePaipuSelection({target:{closest:()=>false}},"c");
  assert.match(list.innerHTML,/pl-editor/);
  await ui.editPaipuTag("c","  ## 押引 ");
  await ui.editPaipuTag("c"," # "+ "好".repeat(7));
  await ui.editPaipuTag("c","押引",true);
  assert.equal(sent.length,3);
  assert.deepEqual(sent[2][2],{tags:["好".repeat(5)]});
  ui.fetch = async () => ({ok:false});
  ui.showToast = t => {toast=t;};
  const saving = ui.togglePaipuStar(event,"c");
  assert.equal(ui.rows[2].starred,false);
  await saving;
  assert.equal(ui.rows[2].starred,true);
  assert.match(toast,/失败/);
});

test("Paipu bundles send explicit metadata on import and preserve absent legacy fields", async () => {
  const {ui} = librarySession();
  const saved = [];
  ui.showToast = () => {};
  ui.fetch = async (path,opts) => {
    if (path === "/api/paipu/save") saved.push(JSON.parse(opts.body));
    return {ok:true,json:async()=>({entries:[]})};
  };
  const entries = [
    {category:"play",payload:{turn:3},starred:false,tags:[]},
    {category:"puzzle",payload:{turn:4},starred:true,tags:["立直"]},
    {category:"majsoul",payload:{uuid:"test"}},
  ];
  await ui.applyImportedJson({format:"konten-dojo-paipu-bundle",version:1,entries});
  assert.deepEqual(saved,entries.slice().reverse());
});

test("Paipu menu and query scope export and confirmed deletion, including zero hits", async () => {
  const {ui,run,nodes,list,ids} = librarySession();
  const deleted = [];
  let bundle, prompt;
  ui.fetch = async (path,opts) => {
    if (opts?.method === "DELETE") deleted.push(path);
    return {ok:true,json:async()=>({payload:{turn:1},entries:ui.rows.filter(e=>e.id!=="a")})};
  };
  ui.downloadJson = data => {bundle=JSON.parse(JSON.stringify(data));};
  ui.choosePaipuView("majsoul");
  await ui.exportPaipuLibrary();
  assert.equal(bundle.entries.length,3);
  ui.searchPaipu("押引");
  assert.equal(nodes.plFabSummary.textContent,"命中 1 / 5 场");
  assert.equal(nodes.plExportBtn.textContent,"导出筛选结果(1)");
  await ui.exportPaipuLibrary();
  assert.equal(bundle.entries.length,1);
  assert.deepEqual(bundle.entries[0].tags,["押引"]);
  assert.equal(bundle.entries[0].starred,true);
  ui.togglePaipuSelection({target:{closest:()=>false}},"a");
  ui.searchPaipu("不存在");
  assert.equal(run("paipuLibSelectedId"),null);
  assert.match(list.innerHTML,/没有匹配的牌谱[^]*清除筛选/);
  assert.ok(nodes.plDeleteBtn.disabled && nodes.plExportBtn.disabled);
  await ui.deletePaipuLibrary();
  ui.clearPaipuFilters();
  assert.equal(ids(),"abcde");
  ui.searchPaipu("Alice");
  ui.window.confirm = text => {prompt=text;return true;};
  await ui.deletePaipuLibrary();
  assert.match(prompt,/筛选命中的 1 份/);
  assert.deepEqual(deleted,["/api/paipu/a"]);
});

test("Paipu selection scopes exports and deletes, and only bulk deletion prompts", async () => {
  const {ui,run,list} = session();
  const buttons = {plDeleteBtn:{},plExportBtn:{},plFabSummary:{},paipuLibList:list};
  ui.document.getElementById = id => buttons[id];
  const labels = () => [buttons.plDeleteBtn.textContent,buttons.plExportBtn.textContent];
  const all = ["删除全部牌谱","导出全部牌谱"];
  let rows = [{category:"puzzle",id:"p1",filename:"test.json"},{category:"play",id:"g2"}];
  const deleted = [];
  ui.fetch = async (path,opts) => {
    if (opts?.method === "DELETE") {
      deleted.push(path);
      rows = rows.filter(row => path !== "/api/paipu/" + row.id);
    } else if (path === "/api/paipu/file/p1") {
      return {ok:true,json:async()=>({payload:{turn:3}})};
    } else assert.equal(path,"/api/paipu/list?category=all");
    return {ok:true,json:async()=>({entries:rows})};
  };
  await ui.refreshPaipuLibrary();
  const click = (button=false) => ui.togglePaipuSelection({target:{closest:s=>button && s==="button"}},"p1");
  assert.deepEqual(labels(),all);
  assert.match(list.innerHTML,/onclick="togglePaipuSelection/);
  click(true);
  assert.deepEqual(labels(),all);
  click();
  assert.match(list.innerHTML,/class="pl-row-card"[^>]*data-selected="true"\s+data-id="p1"/);
  assert.equal(buttons.plFabSummary.textContent,"已选 1 份");
  assert.deepEqual(labels(),["删除牌谱","导出牌谱"]);
  let download;
  ui.downloadJson = (...args) => { download = args; };
  await ui.exportPaipuLibrary();
  assert.deepEqual(download,[{turn:3},"test.json"]);
  click();
  assert.deepEqual(labels(),all);
  click();
  ui.setPaipuLibFilter("play");
  assert.deepEqual(labels(),all);
  ui.setPaipuLibFilter("all");
  click();
  await ui.deletePaipuLibrary();
  assert.deepEqual(deleted,["/api/paipu/p1"]);
  assert.deepEqual(labels(),all);
  ui.window.confirm = message => {
    assert.equal(message,"确认删除全部 1 份牌谱吗？删除后无法恢复。");
    return false;
  };
  await ui.deletePaipuLibrary();
  assert.equal(deleted.length,1);
  ui.window.confirm = () => true;
  await ui.deletePaipuLibrary();
  assert.deepEqual(deleted,["/api/paipu/p1","/api/paipu/g2"]);
  assert.ok(buttons.plDeleteBtn.disabled && buttons.plExportBtn.disabled);
  assert.equal(run("paipuLibSelectedId"),null);
});

test("Paipu bundles round-trip all categories across filters and refresh after import", async () => {
  const {ui,run} = session();
  ui.rows = [{id:"p",category:"puzzle"},{id:"m",category:"majsoul",source:"tenhou",pov_seat:1}];
  run("paipuLibEntries=rows; setPaipuLibFilter('puzzle')");
  const saved = [];
  let bundle, filename, toast, refreshed = false;
  ui.downloadJson = (data,name) => { bundle = JSON.parse(JSON.stringify(data)); filename = name; };
  ui.showToast = text => { toast = text; };
  ui.fetch = async (path,opts) => {
    if (path === "/api/paipu/save") saved.push(JSON.parse(opts.body));
    if (path === "/api/paipu/list?category=all") refreshed = true;
    return {ok:true,json:async()=>({payload:{id:path.split("/").pop()},entries:ui.rows})};
  };
  await ui.exportPaipuLibrary();
  assert.match(filename,/^konten-dojo-paipu-all-\d{8}\.json$/);
  assert.deepEqual(bundle,{format:"konten-dojo-paipu-bundle",version:1,entries:[
    {category:"puzzle",payload:{id:"p"}},
    {category:"majsoul",source:"tenhou",pov_seat:1,payload:{id:"m"}},
  ]});
  await ui.applyImportedJson(bundle);
  assert.deepEqual(saved,bundle.entries.slice().reverse());
  assert.ok(refreshed);
  assert.equal(toast,"已导入 2 份牌谱");
});

test("review URL opens a saved replay on the requested seat", async () => {
  const {ui,run,list} = session();
  run("_applyDockModeUi=()=>{}");
  ui.document.querySelector = ()=>null;
  ui.fetch = async()=>ok({entries:[{category:"majsoul",id:"ms_demo",model_tag:MODEL,
    seats:[{seat:0,overall_luck:null},{seat:1,overall_luck:50},
      {seat:2,name:"本家",bad_count:1,overall_luck:50,luck_version:2,overall_luck_tag:"平常",luck_summary:["里宝×2"],
        bads:[{label:"东一局",turn:3,actual:"1m",best:"2m",relative_pt:-.085,q_loss:1.8}]}]}]});
  await ui.openPaipuReview("ms_demo","2");
  assert.match(list.innerHTML,/data-expanded/);
  assert.match(list.innerHTML,/pl-seat-pill active[^>]+>[^<]*本家/);
  assert.match(list.innerHTML,/pl-bads-box[^]*?pl-metrics[^]*?运气 <span class="luck-mid">50 平常<\/span>[^]*?<div>里宝×2<\/div>/);
  assert.match(list.innerHTML,/1m→2m[\s\S]*-0\.085 pt/);
  assert.match(list.innerHTML,/openSavedMajsoulEntry\('ms_demo','play',2,0\)">转全局/);
  for (const [seat, luck] of [[0,"—"],[1,"50"]]) {
    ui.setPaipuSeat("ms_demo",seat);
    const details = list.innerHTML.split('class="pl-bads-box"')[1];
    assert.match(details,new RegExp(`运气 <span class="luck-mid">${luck}\\s*</span>`));
    assert.doesNotMatch(details,/平常|里宝×2/);
  }
});

const flush = () => new Promise(resolve => setImmediate(resolve));
const ok = data => ({ok:true,json:async()=>data});

for (const [choice, other] of [["A", 560], ["D", 560], ["tie", 560], ["free", 0]]) {
  test("manual 500 pair after answer: " + choice, async () => {
    const {ui,run} = session();
    run("renderPuzzleAnswer=recordPuzzleAnswer=()=>{}");
    const calls = [];
    let n, idx;
    ui.fetch = async (path, opts) => {
      if (path.endsWith("explain_diff")) return ok({});
      if (!opts) {
        const data = {140:{n_rollouts:n}};
        if (idx !== undefined) data[idx] = {n_rollouts:n};
        return ok({status:"ready",job_id:"run"+n,n,data,report:{comparison:{status:"close"}}});
      }
      const body = JSON.parse(opts.body);
      calls.push([path,body]);
      if (path.endsWith("cancel_analysis")) return ok(body);
      ({n,other_id:idx} = body);
      return ok({job_id:"run"+n});
    };
    await ui.applyImportedJson(copy(example),"puzzle");
    run("pzData.puzzle_id='paired-eight'");
    await flush();
    assert.deepEqual(calls, []);
    if (choice === "free") {
      run("pzData.mode='free';pzData.all_legal=[...pzData.ranked,{action_idx:0,action_id:0}]");
      ui.answerFreeAction(0);
    } else if (choice === "tie") {
      run("pzData.options.find(o => o.letter === 'D').relative_pt = -.0141");
      ui.answerPuzzle("D");
    } else ui.answerPuzzle(choice);
    await flush();
    assert.equal(calls.length,0);
    const keys = ["140",String(other)].sort();
    ui.triggerDeepRollout();
    await flush();
    assert.deepEqual(calls.filter(([url])=>url.endsWith("public_rollout")).at(-1)[1],
      copy({puzzle_id:"paired-eight",n:500,other_id:other}));
    assert.equal(run("pzData.n_rollouts"),500);
    assert.equal(run("pzData.rollout_report.comparison.status"),"close");
    assert.deepEqual(Object.keys(run("pzData.analysis")).sort(),keys);
    ui.stopRollout();
    await flush();
    assert.equal(calls.length,1);
  });
}

test("rollout card keeps paired baselines, reports and comparison keys separate", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example),"puzzle");
  const pz = run("pzData");
  const [a,b,c] = pz.ranked;
  pz.puzzle_id = "multi";
  run("pzRevealed=true; renderPuzzleAnswer=()=>{}");
  const render = move => {
    pz._compareIdx = move.action_id;
    return ui.publicEvidence(pz,a,"",ui.comparisonMove(pz,a));
  };
  let starts = 0;
  ui.fetch = async (path,opts) => {
    if (opts) {
      const {other_id} = JSON.parse(opts.body);
      starts++;
      return ok({job_id:String(other_id)});
    }
    const id = path.split("/").pop();
    const firstPair = id === String(b.action_id);
    return ok({job_id:id,status:"ready",n:500,truncated:firstPair,data:{
      [a.action_id]:{robust_ev:firstPair ? 401 : 702,win_rate:26,deal_in_rate:10},
      [id]:{robust_ev:10,win_rate:22,deal_in_rate:8}
    }});
  };
  assert.match(render(b),/开始推演/);
  ui.triggerDeepRollout();
  await flush();
  const ab = render(b);
  assert.match(ab,/部分模拟达到步数上限[^]*\+401/);
  assert.doesNotMatch(ab,/开始推演/);
  assert.ok(render(c).includes(ui.puzzleActionName(a)+" vs "+ui.puzzleActionName(c)+" · 对比后续"));
  assert.match(render(c),/开始推演/);
  assert.doesNotMatch(render(c),/局均收支|部分模拟达到步数上限/);
  ui.triggerDeepRollout();
  await flush();
  assert.match(render(c),/\+702/);
  assert.doesNotMatch(render(c),/部分模拟达到步数上限/);
  assert.equal(render(b),ab);
  assert.equal(Object.keys(pz.analysis).length,3);
  ui.triggerDeepRollout();
  assert.equal(starts,2);
});

test("rollout polls update the progress bar and surface failed result rendering", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example),"puzzle");
  const errors = [], messages = [], status = {}, fill = {style:{}};
  ui.console = {error:err=>errors.push(err)};
  ui.showToast = text=>messages.push(text);
  ui.document.querySelector = selector => {
    assert.equal(selector,"#pzAnswerPanel .pz-validation");
    return {querySelector:q=>({"[role=status]":status,".pz-sim-progress-fill":fill})[q]};
  };
  let next, polls = 0;
  ui.setTimeout = (fn,ms) => { assert.equal(ms,500); next = fn; };
  ui.fetch = async (path,opts) => opts ? ok({job_id:"p"}) :
    ++polls <= 2 ? ok({status:"computing",completed:125*polls,job_id:"p"}) :
    ok({status:"ready",n:500,job_id:"p",data:{140:{},560:{}}});
  run("pzRevealed=true; pzData.puzzle_id='p'; renderPuzzleAnswer=()=>{throw Error('render failed')}; launchRollout(pzData,560)");
  for (const percent of [25,50]) {
    await flush();
    assert.equal(status.textContent,percent*5+" / 500");
    assert.equal(fill.style.width,percent+"%");
    next();
  }
  await flush();
  assert.equal(errors[0].message,"render failed");
  assert.match(messages[0],/推演结果显示失败.*render failed/);
  assert.equal(run("rollout"),null);
  assert.equal(run("pzData.analysis_status"),"ready");
});

test("stopping a rollout clears the next poll and cancels only its own job", async () => {
  const {ui,run} = session();
  const cancelled = [], timers = new Set();
  ui.AbortController = AbortController;
  ui.setTimeout = fn => { timers.add(fn); return fn; };
  ui.clearTimeout = fn => timers.delete(fn);
  await ui.applyImportedJson(copy(example), "puzzle");
  const initial = timers.size;
  let signal;
  ui.fetch = async (path, opts) => {
    if (path.endsWith("cancel_analysis")) cancelled.push(JSON.parse(opts.body).job_id);
    if (path.endsWith("/job")) signal = opts.signal;
    return ok({job_id:"job", status:"computing", completed:1});
  };
  run("pzData.puzzle_id='paired-eight'; launchRollout(pzData,560)");
  await flush();
  assert.equal(timers.size, initial + 1);
  ui.stopRollout();
  await flush();
  assert.equal(signal.aborted, true);
  assert.equal(timers.size, initial);
  assert.deepEqual(cancelled, ["job"]);
});

test("late starts and polls cannot cancel or overwrite a new import",async () => {
  const {ui,run} = session();
  const lateStart = Promise.withResolvers(), latePoll = Promise.withResolvers();
  const cancelled = [];
  let count = 0;
  ui.fetch = async (path,opts) => {
    if (path.endsWith("cancel_analysis")) {
      const body = JSON.parse(opts.body);
      cancelled.push(body.job_id);
      return ok(body);
    }
    if (opts) return ++count === 1 ? lateStart.promise : ok({job_id:"id"+count});
    if (path.endsWith("id2")) return latePoll.promise;
    return ok({job_id:"id3",status:"ready",n:500,data:{140:{win_rate:30}}});
  };
  for (let i=0;i<3;i++) {
    await ui.applyImportedJson(copy(example),"puzzle");
    run("pzData.puzzle_id='paired-eight'; launchRollout(pzData,560)");
    await flush();
  }
  lateStart.resolve(ok({job_id:"id1"}));
  latePoll.resolve(ok({job_id:"id2",status:"ready",n:500,data:{140:{win_rate:90}}}));
  await flush();
  assert.deepEqual(cancelled.sort(),["id1","id2"]);
  assert.equal(run("pzData.analysis[140].win_rate"),30);
  assert.equal(run("pzData.n_rollouts"),500);
});

test("export preserves public route, cost and paired evidence", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const pz = run("pzData");
  const row = {model_tag:MODEL,wins:12,deal_ins:10,avg_deal_in_pts:5800,draw_tenpai_rate:null,
    route_yaku_n:21,route_yaku:[{name:"立直",pct:72}],paired_tie_pct:48};
  pz.analysis = {[pz.ranked[0].action_id]:row};
  const item = ui.buildCurrentExportPayload().payload.satori_options.find(o => o.action_id === pz.ranked[0].action_id);
  for (const [k,v] of Object.entries(row)) assert.deepEqual(item.intent[k],v);
});

test("settlement never offers a persistent link for an unarchived review", () => {
  const {ui,run,node,base} = playScene();
  ui.frame = {...base,game_over:{match_uid:"finished",human_stats:{},standings:[]}};
  for (const status of [{archive_ok:false,archived_id:"invalid"},{paipu_id:"cached"}]) {
    ui.review = {...status,seats:[{seat:0,rank:1,bad_moves:1}]};
    run('gState=frame; playFullReviewUid="finished"; playFullReviewData=review; render()');
    assert.match(node("modalContent").innerHTML,/牌谱保存失败/);
    assert.doesNotMatch(node("modalContent").innerHTML,/已保存|openPlayReview/);
  }
});

test("saved mistake set starts at 1/N, prewarms and saves together or separately", async () => {
  const {ui,node,run} = playScene();
  ui.requestAnimationFrame = () => {};
  run("renderPuzzleStats=syncPuzzleRoom=_applyDockModeUi=setPuzzlePrefetch=()=>{}");
  const calls = [], saved = [], messages = [];
  let refreshes = 0;
  ui.refreshPaipuLibrary = async () => ++refreshes;
  ui.showToast = m => messages.push(m);
  ui.buildCurrentExportPayload = () => ({payload:{stage:"本题"}});
  const job = {job_id:"fresh",source:"tenhou",wall_mode:"random",items:[{label:"东1局"},{label:"南3局"}]};
  ui.fetch = async (path,opts) => {
    assert.equal(opts.method,"POST");
    const body = opts.body && JSON.parse(opts.body);
    let data;
    if (path === "/api/paipu/open_mistake_set/set") data = job;
    else if (path === "/api/majsoul_load_turn") {
      calls.push(body);
      data = {model_tag:MODEL,majsoul_meta:body};
    } else {
      saved.push([path,body]);
      data = {entry:{title:"本题",mistake_count:2}};
    }
    return {ok:true,json:async()=>data};
  };
  await ui.openSavedMistakeSet("set");
  assert.equal(run("msJobIdx"),0);
  assert.equal(node("pzSaveBtn").textContent,"保存错题集");
  assert.match(node("msQueueBar").innerHTML,/天凤错题 1\/2[^]*saveCurrentToLibrary\(true\)[^]*存本题/);
  assert.deepEqual(calls.map(c=>[c.job_id,c.item_index,c.wall_mode]),[["fresh",0,"random"],["fresh",1,"random"]]);
  await ui.loadMajsoulMistakeItem(1);
  assert.equal(calls.length,2);
  assert.match(node("msQueueBar").innerHTML,/2\/2/);
  await ui.saveCurrentToLibrary();
  await ui.saveCurrentToLibrary(true);
  assert.deepEqual(saved,[["/api/paipu/save_mistake_set/fresh",undefined],
    ["/api/paipu/save",{category:"puzzle",payload:{stage:"本题"}}]]);
  assert.ok(messages.includes("已保存错题集（2题）"));
  assert.equal(refreshes,2);
  const fetch = ui.fetch;
  ui.fetch = async path => {
    assert.equal(path,"/api/paipu/save_mistake_set/fresh");
    return ok({deduplicated:true,entry:{category:"majsoul",starred:true,tags:["押引","复习","错题集"]}});
  };
  await ui.saveCurrentToLibrary();
  assert.equal(messages.at(-1),"该局已在牌谱库，已收藏并标记 #错题集");
  assert.equal(refreshes,3);
  assert.match(ui.paipuChips({tags:["押引","复习","错题集"]}),/>#错题集<\/button>/);
  ui.fetch = fetch;
  ui.exitMajsoulQueue(true);
  assert.equal(node("pzSaveBtn").textContent,"保存牌谱");
  await ui.startMajsoulMistakeJob({...job,items:[job.items[0]]});
  assert.equal(node("pzSaveBtn").textContent,"保存牌谱");
  assert.doesNotMatch(node("msQueueBar").innerHTML,/存本题/);
  await ui.applyImportedJson({kind:"mistake_set",items:job.items,starred:true,tags:["复习"]});
  assert.equal(saved.at(-1)[1].category,"mistake_set");
  assert.equal(saved.at(-1)[1].starred,true);
  assert.deepEqual(saved.at(-1)[1].tags,["复习"]);
});

test("switching choices during mistake restore keeps the pending item", async () => {
  const {ui,run,node} = playScene();
  ui.AbortController = AbortController;
  ui.Option = class {};
  node("pzStageSel").replaceChildren = () => {};
  run("msJob={job_id:'queue',items:[{},{}]}; msJobIdx=0; prewarmNextMajsoulMistake=()=>{}");
  const requests = [];
  ui.fetch = (_,opts) => {
    const pending = Promise.withResolvers();
    requests.push({...pending,signal:opts.signal,body:JSON.parse(opts.body)});
    return pending.promise;
  };
  const first = ui.loadMajsoulMistakeItem(1);
  ui.setPuzzleChoices(2);
  assert.equal(requests[0].signal.aborted,true);
  assert.equal(requests[1].body.item_index,1);
  assert.equal(requests[1].body.num_choices,2);
  requests[0].reject(new DOMException("cancelled","AbortError"));
  await first;
  assert.equal(run("pzLoading && msJobIdx === 0"),true);
  requests[1].resolve(ok({model_tag:MODEL}));
  await flush();
  assert.equal(run("!pzLoading && msJobIdx === 1"),true);
});

test("mistake queue commits only successful requests and follows puzzle history", async () => {
  const {ui,run} = playScene();
  ui.requestAnimationFrame = () => {};
  ui.console = {error(){}};
  run("renderPuzzleStats=syncPuzzleRoom=_applyDockModeUi=setPuzzlePrefetch=prewarmNextMajsoulMistake=()=>{}");
  const requests = [];
  ui.fetch = (_,opts) => new Promise(resolve => {
    const {job_id,item_index} = JSON.parse(opts.body);
    requests.push((ok=true) => resolve({ok, text:async()=>"failed",
      json:async()=>({model_tag:MODEL,majsoul_meta:{job_id,item_index}})}));
  });
  const start = job_id => ui.startMajsoulMistakeJob({job_id,items:[{},{}]});
  const old = start("old"), current = start("current");
  requests.shift()();
  await old;
  assert.equal(run("pzLoading && msJobIdx === -1"),true);
  requests.shift()();
  await current;
  const failed = ui.loadMajsoulMistakeItem(1);
  requests.shift()(false);
  await failed;
  assert.equal(run("msJobIdx"),0);
  const next = ui.loadMajsoulMistakeItem(1);
  requests.shift()();
  await next;
  assert.equal(run("msJobIdx"),1);
  ui.restorePuzzleFromHistory(0);
  assert.equal(run("msJobIdx"),0);
  const late = ui.loadMajsoulMistakeItem(1);
  ui.exitMajsoulQueue(true);
  requests.shift()();
  await late;
  assert.equal(run("!msJob && !pzLoading && pzData.majsoul_meta.item_index === 0"),true);
});

test("imports serialize with play, resume bots on failure and resync stale undo", async () => {
  const {ui,run,base,timers} = playScene();
  ui.frame = {...base,waiting_for_bots:true,session_id:"old",rev:8};
  run("gState=frame");
  let finish;
  ui.fetch = (url,opts) => {
    assert.equal(url,"/api/import_game");
    assert.deepEqual(JSON.parse(opts.body),{seed:2,session_id:"old",rev:8});
    return new Promise(resolve => {finish=resolve;});
  };
  const pending = ui.loadReplayIntoPlay({seed:2});
  await assert.rejects(ui.loadReplayIntoPlay({seed:3}),/处理中/);
  finish({ok:false,text:async()=>"invalid replay"});
  await assert.rejects(pending,/invalid replay/);
  assert.equal(run("busy"),false);
  assert.ok(timers.some(t=>t.fn===ui.stepBotOnce && !t.cancelled));
  ui.fetch = async (url,opts) => {
    assert.equal(url,"/api/undo");
    assert.deepEqual(JSON.parse(opts.body),{session_id:"old",rev:8});
    return {ok:true,json:async()=>({...base,session_id:"new",rev:1,stale:true})};
  };
  await ui.undoPlayMove();
  assert.equal(run("gState.session_id"),"new");
});

test("unanswered multiple choice renders sorted shortcuts without mutating options", () => {
  const {ui,run,node}=puzzleScene();
  ui.bindPuzzleHandFocus=()=>{};
  node("pzAnswerPanel").closest=()=>node("scroll");
  ui.question.options.push({...ui.question.options[0], letter:"A", action_idx:8});
  run("renderPuzzleAnswer=realAnswer; renderPuzzle()");
  assert.match(node("pzAnswerPanel").innerHTML, /A\/C 或 1–2/);
  assert.equal(ui.question.options[0].letter,"C");
});

function puzzleScene(kind="dahai", actor=1) {
  const scene=playScene(), {ui,run,node,seals,base}=scene;
  const opt={mjai_type:kind, action_idx:7, pai:"5mr", letter:"C", label:kind, q_diff:0, is_best:true};
  ui.question={board:{...base, human_hand:["5mr"], last_actor:actor,
      riichi_declared:[false,true,false,false],riichi_accepted:[false,false,false,false],
      discards:[[],[{pai:"5mr",riichi:true}],[],[]]},
    options:[opt], ranked:[opt], shanten:1, waits:[], trigger_cue:{kind:"riichi",seat:1,index:0},
    discard_previews:kind==="dahai"?{"5mr":{shanten:0,waits:["3m","6m"],remaining:5,furiten:true}}:{}};
  ui.document.querySelector=s=>s==="#pzTableWrap .square-core"?{append:e=>seals.push(e)}:node(s);
  ui.document.querySelectorAll=s=>s.startsWith("#pzTableWrap")?seals:[];
  node("pzRiichiBar1").classList.toggle=(_,on)=>{scene.stick=on;};
  ui.requestAnimationFrame=()=>{};
  run(`activeTab="puzzle"; renderPuzzle=realRenderPuzzle; pzData=question;
    renderMajsoulQueueBar=recordPuzzleAnswer=loadPuzzleLessonEvidence=
    stopRollout=syncPuzzleRoom=renderPuzzleStats=_applyDockModeUi=()=>{};
    const realAnswer=renderPuzzleAnswer;
    renderPuzzleAnswer=()=>{document.getElementById("answer").visible=pzRevealed};
    renderPuzzle()`);
  return scene;
}

test("opponent chip retains its fill across level changes", ()=>{
  const {ui} = playScene();
  const fill = {style:{}};
  const chip = {firstElementChild:{}, querySelector:sel => sel === ".seat-threat-fill" ? fill : null};
  const el = {firstElementChild:chip, set innerHTML(_) { assert.fail("chip replaced"); }};
  for (const [level,meter] of [["low",7], ["low",8], ["hi",82]]) {
    const parts = ui.seatThreatParts({level,meter,mean_loss:6800,mangan_prob:.46,reasons:["第9巡","2副露"]},1);
    ui.updateSeatChip(el,"seat-chip"+parts.cls,parts.title,parts.loss,parts);
    assert.equal(fill.style.width,meter+"%");
    assert.equal(fill.className,"seat-threat-fill "+level);
    assert.match(chip.title,/第9巡 · 2副露 · 放铳均损/);
    assert.equal(chip.firstElementChild.innerHTML.includes("6.8k"),level==="hi");
  }
});

test("both tables show opponent pills and aligned total danger bars only with native data", async ()=>{
  const threat = {mean_loss:6800,mangan_prob:.46,top3:[{pai:"6s",p:.092}]};
  const danger = {
    seats:[null,{...threat,level:"low",meter:0},{...threat,level:"hi",meter:55,mangan_threat:true},
      {...threat,level:"mid",meter:20}],
    tiles:{"5m":{tier:"hi",p:.092,opponents:[{relative:"toimen",p:.088,loss:7800}]},
      E:{tier:"mid",p:.03}, N:{tier:"max",p:.15}}
  };
  for (const puzzle of [true,false]) {
    const {ui,node,base,advance}=puzzle ? puzzleScene() : playScene();
    const seat = s => node((puzzle ? "pzSeatInfo" : "seatInfo")+s).innerHTML;
    const hand = () => node(puzzle ? "pzHumanHand" : "humanHand").innerHTML;
    const board = {human_hand:["5mr","E","N","W"],dora_tiles:["5m"]};
    const draw = async table_danger => {
      if (puzzle) {
        Object.assign(ui.question.board,board);
        ui.question.table_danger=table_danger;
        ui.renderPuzzle();
      } else await advance({...base,...board,table_danger,legal_actions:[{kind:"discard",tile:"5mr",idx:0}]});
    };
    await draw(danger);
    assert.doesNotMatch(seat(0),/seat-threat-track/);
    assert.match(seat(1),/seat-chip.*has-threat threat-low.*seat-threat-fill low" style="width:6%/s);
    assert.doesNotMatch(seat(1),/seat-threat-loss/);
    assert.match(seat(2),/对家 · 放铳均损 6800 点 · 满贯\+ 46% · 高危牌：六索 9.2%/);
    assert.match(seat(2),/seat-threat-loss hi mangan">6.8k.*seat-threat-fill hi" style="width:55%/s);
    assert.match(seat(3),/threat-mid.*seat-threat-loss mid">6.8k/s);
    assert.equal(hand().match(/tile-danger-slot/g).length,4);
    assert.equal(hand().match(/tile-danger-bar/g).length,3);
    for (const tier of ["mid","hi","max"]) assert.ok(hand().includes("tile-danger-bar "+tier));
    assert.match(hand(),/red5 dora .*data-pai="5mr".*总即铳 9.2%（对家 8.8% · 均损 7800 点）/);
    if (puzzle) assert.match(hand(),/tile-opt-tag/);
    await draw(undefined);
    for (const s of [1,2,3]) assert.doesNotMatch(seat(s),/seat-threat-track|seat-threat-loss/);
    assert.doesNotMatch(hand(),/tile-danger-bar|总即铳/);
  }
});

test("puzzle previews survive gaps and internal focus, restore on exit and tolerate old JSON",()=>{
  const {ui,node}=puzzleScene();
  const hand=node("pzHumanHand"), status=node("pzHandStatus");
  hand.contains=()=>true;
  for (const revealed of [false,true]) {
    if (revealed) ui.answerPuzzle("C");
    assert.match(hand.innerHTML,/data-pai="5mr" tabindex="0"/);
    const e={target:{closest:()=>({dataset:{pai:"5mr"}})}};
    hand.onmouseover(e);
    hand.onmouseover({target:hand});
    hand.onfocusout({relatedTarget:{}});
    assert.match(status.innerHTML,/听 三万 六万（余 5 枚）.*振听/);
    hand.onmouseleave();
    assert.equal(status.innerHTML,"");
    hand.onfocusin(e);
    assert.match(status.innerHTML,/振听/);
    hand.onfocusout();
    assert.equal(status.innerHTML,"");
  }
  assert.ok(node("#pzHumanHand .mine + .tile").classList.contains("opponent-pulse"));
  delete ui.question.discard_previews;
  ui.renderPuzzle();
  assert.doesNotMatch(hand.innerHTML,/data-pai/);
  hand.onmouseover({target:{closest:()=>null}});
  assert.equal(status.innerHTML,"");
});

test("puzzle Enter and Space consume the answer event before the next-question shortcut",()=>{
  for(const key of ["Enter"," "]) {
    const {ui,node}=puzzleScene();
    const calls=[];
    node("pzHumanHand").onkeydown({key,preventDefault:()=>calls.push("prevent"),
      stopPropagation:()=>calls.push("stop"),target:{matches:()=>true,click:()=>{calls.push("click");ui.answerPuzzle("C");}}});
    assert.deepEqual(calls,["prevent","stop","click"]);
    assert.equal(node("answer").visible,true);
  }
});

test("puzzle stamps are immediate, single-shot and cleared on navigation",()=>{
  for(const [kind,actor,variant] of [["pon",1,"call"],["chi",1,"call"],["ankan",0,"call"],
      ["reach",0,"riichi"],["hora",1,"ron"],["hora",0,"tsumo"]]) {
    const {ui,node,seals,run}=puzzleScene(kind,actor);
    ui.answerPuzzle("C");
    assert.equal(node("answer").visible,true);
    ui.renderPuzzle();
    ui.answerPuzzle("C");
    assert.deepEqual(seals.map(s=>s.className),["opponent-seal seat-0 "+variant]);
    if(kind==="pon") run("pushPuzzleToHistory();restorePuzzleFromHistory(0)");
    else if(kind==="chi") run("pzData={...question,trigger_cue:null};resetPuzzlePicks();renderPuzzle()");
    else {
      run("gState = {board: question.board}");
      ui.switchTab("play",false);
    }
    assert.ok(seals[0].removed);
    assert.ok(!node("#pzRiver1 > :nth-child(1) > :nth-child(1)").classList.contains("opponent-pulse"));
  }
});

test("puzzle declaration, acceptance, legacy fallback and exact added kong pulse",()=>{
  const scene=puzzleScene(), {node,ui,run}=scene;
  assert.equal(scene.stick,false);
  const tile=node("#pzRiver1 > :nth-child(1) > :nth-child(1)");
  assert.ok(tile.classList.contains("opponent-pulse"));
  tile.onanimationend({target:tile,animationName:"opponent-glow"});
  ui.question.board.riichi_accepted[1]=true;
  ui.renderPuzzle();
  assert.ok(scene.stick);
  assert.ok(!tile.classList.contains("opponent-pulse"));
  delete ui.question.board.riichi_accepted;
  ui.renderPuzzle();
  assert.ok(scene.stick);
  ui.question.board.melds[1]=[{type:"kakan",tiles:["5m","5mr","5m","5m"],called_idx:0,added_idx:1}];
  run('pzData={...question,trigger_cue:{kind:"chankan",seat:1,index:0,added_idx:1}};renderPuzzle()');
  assert.ok(node("#pzMelds1 > :nth-child(1) .kan-added").classList.contains("opponent-pulse"));
  assert.deepEqual(copy(ui.tableActions([{mjai_type:"none",letter:"A"},{mjai_type:"hora",letter:"B"}]).buttons.map(a=>a.letter)),["B","A"]);
});


test("free puzzle previews legal red fives only and keeps live pulses isolated",()=>{
  const {ui,run,node}=puzzleScene();
  ui.question.board.human_hand.push("5m");
  run('pzData.mode="free"; pzData.all_legal=pzData.options; renderPuzzle(); pulseTableTile("#river1 .riichi-tile")');
  const hand=node("pzHumanHand");
  assert.match(hand.innerHTML,/answerFreeAction\(7\)/);
  assert.doesNotMatch(hand.innerHTML,/data-pai="5m"/);
  ui.answerFreeAction(7);
  hand.onmouseover({target:{closest:()=>({dataset:{pai:"5mr"}})}});
  assert.match(node("pzHandStatus").innerHTML,/三万 六万/);
  ui.clearOpponentCues("pz");
  assert.ok(node("#river1 .riichi-tile").classList.contains("opponent-pulse"));
  assert.ok(!node("#pzHumanHand .mine + .tile").classList.contains("opponent-pulse"));
});

test("old opening replay defaults to empty steps and old scores need no native ID", async () => {
  const {ui,run} = session();
  const data = copy(example);
  data.model = "satori-2.0";
  for (const o of data.satori_options) delete o.action_id;
  await ui.applyImportedJson(data,"puzzle");
  assert.equal(run("puzzleGrade(pzData.ranked[1])"),"");
  delete data.model;
  await ui.applyImportedJson(data,"puzzle");
  assert.equal(run("pzData.model_tag"),"satori-2.0");
  let sent;
  ui.fetch = async (_, opts) => {
    sent = JSON.parse(opts.body);
    return ok({model_tag:MODEL,board:{round_label:"东一"},turn:1});
  };
  await ui.applyImportedJson({...data,replay:{seed:11}},"puzzle");
  assert.deepEqual(sent,{seed:11,steps:[],max_choices:4});
});

test("current saved simulation and pt-only native grades survive a round trip", async () => {
  const {ui,run} = session();
  const data = copy(example);
  for (const option of data.satori_options) delete option.q;
  data.satori_options[0].intent = {model_tag:MODEL,n_rollouts:500,win_rate:30};
  data.analysis = {model_tag:MODEL,data:{560:{win_rate:21}}};
  await ui.applyImportedJson(data,"puzzle");
  const target = run("pzData");
  assert.equal(ui.puzzleGrade(target.ranked[1]),"mid");
  const html = ui.puzzleDiffCard(target,target.ranked[0],[]);
  assert.match(html,/500盘推演[^]*30\.0%[^]*21\.0%/);
  assert.doesNotMatch(html,/id="pzDeepBtn"/);
  assert.equal(ui.buildCurrentExportPayload().payload.satori_options[1].intent.win_rate,21);
});

test("pair-specific teaching ignores out-of-order replies and reuses completed pairs", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const target = run("pzData");
  const [a,b,c] = target.ranked;
  Object.assign(a,{shanten:1,ukeire:14,avg_tenpai_waits:5.3});
  const calls = [];
  ui.fetch = (path,opts) => {
    const req = Promise.withResolvers();
    calls.push({...req, body:JSON.parse(opts.body)});
    return req.promise;
  };
  let redraws = 0;
  ui.renderPuzzleAnswer = () => redraws++;
  ui.answerPuzzle(a.letter);
  function select(move) {
    const row = {dataset:{compare:String(move.action_id)}};
    ui.bindPuzzleEvidence({querySelectorAll:s=>s==="[data-compare]"?[row]:[],querySelector:()=>null});
    row.onclick();
  }
  select(c);
  assert.equal(ui.pickedAlternative(),c.action_id);
  assert.deepEqual(calls.map(r=>r.body.user_pai),[b.pai,c.pai]);
  const sent = calls[0].body.evidence[0];
  assert.deepEqual([sent.shanten,sent.ukeire,sent.avg_tenpai_waits],[1,14,5.3]);
  calls[1].resolve(ok({explanation:{summary:"第三手",diagram:{kind:"blocks"}}}));
  await flush();
  calls[0].resolve(ok({explanation:{summary:"已过期"}}));
  await flush();
  assert.equal(redraws,2);
  assert.deepEqual(Object.keys(target._evidence),["140::300"]);
  assert.equal(target._evidence[ui.lessonKey(target,a)].explanation.diagram.kind,"blocks");
  select(b);
  calls[2].resolve(ok({explanation:{summary:"第二手"}}));
  await flush();
  select(c);
  assert.equal(calls.length,3);
  assert.equal(target._evidence[ui.lessonKey(target,a)].explanation.summary,"第三手");
});

test("call requests bind the original pick and native evidence to the displayed pair", async () => {
  const {ui} = session();
  const [pon,pass] = copy(example.satori_options);
  Object.assign(pon,{mjai_type:"pon",action_id:631,pai:"P",consumed:["P","P"]});
  Object.assign(pass,{mjai_type:"none",action_id:680,pai:null,consumed:[]});
  const target = {ranked:[pon,pass],model_tag:"satori-3.1",board:{last_tile:"P",last_actor:3}};
  let request;
  ui.fetch = async (path,opts) => {
    request = [path,JSON.parse(opts.body)];
    return ok({});
  };
  await ui.loadPuzzleLessonEvidence(target,pass);
  const [path,body] = request;
  assert.equal(path,"/api/puzzle_explain_call");
  assert.equal(body.picked_action_id,680);
  assert.equal(body.selection,"other");
  assert.deepEqual(body.evidence.map(o=>o.action_id),[631,680]);
  assert.deepEqual(body.evidence[0].attack,pon.attack);
  assert.notEqual(ui.lessonKey(target,pon),ui.lessonKey(target,pass));
});

test("native cells, shape fallbacks and five route bands survive 500 simulations", () => {
  const {ui} = session();
  const first = {action_id:0, radar_v:3, label:"切南", mjai_type:"dahai", relative_pt:0,
    shanten:1, ukeire:18, avg_tenpai_waits:6.2, p_deal_in_now:.012, conditional_loss:5400,
    attack:{total_win_prob:.326,expected_win_points:5200,
      riichi:[5,5,20,30,10,8],dama:[0,0,0,0,0,18],called:[0,0,0,0,0,4],
      route_probs:{riichi:.326*.78,dama:.326*.18,called:.326*.04}}};
  const second = {...first,action_id:1,label:"切北",relative_pt:-.04,
    ledger_vs_best:{attack_eff:40.2,attack_val:24.7,defense_eff:-250.2,defense_val:-14.6},
    attack:{...first.attack,total_win_prob:.261,expected_win_points:5900,
      riichi:[5,0,0,0,0,0],dama:[0,0,0,0,0,0],called:[20,25,50,0,0,0],
      route_probs:{riichi:.261*.05,dama:0,called:.261*.95}},
    p_deal_in_now:.082,conditional_loss:8300,avg_tenpai_waits:4.1};
  const ranked = [first,second];
  const plain = html => html.replace(/<[^>]+>/g,"");
  const cells = () => plain(ui.outcomePanel(ranked).body);
  assert.match(ui.outcomePanel(ranked).body,/title="一向听平均待牌枚数 · 均待 6.2枚 \/ 均待 4.1枚"/);
  assert.match(cells(),/攻防净差-200点攻 \+65 · 防 -265/);
  assert.match(cells(),/32\.6%\/26\.1%均 \+5200\/\+5900/);
  assert.match(cells(),/1\.2%\/8\.2%均损 -5400\/-8300/);
  assert.match(cells(),/1向听\/1向听均待 6\.2\/4\.1枚/);
  const evidence = ui.teachingEvidence(first);
  assert.deepEqual([evidence.shanten,evidence.ukeire,evidence.avg_tenpai_waits],[1,18,6.2]);
  const instant = ui.outcomePanel(ranked);
  assert.match(instant.routes,/立直·速和 5.00%[^]*副露·高打 50.00% · 副露·速攻 45.00%/);
  assert.doesNotMatch(instant.routes,/route-riichi|route-dama|route-called|>副露·速 0%</);
  assert.match(instant.routes,/立直·高打 48.00% · 立直·速和 30.00% · 默听和 18.00% · 副露·高打 4.00% · 副露·速攻 0.00%/);
  assert.equal(instant.routes.match(/style="flex:/g).length,10);
  assert.doesNotMatch(instant.routes,/pz-outcome-key|<i [^>]*>[^<]/);
  assert.equal(instant.routes.match(/pz-points-legend/g).length,1);
  assert.ok(instant.routes.lastIndexOf("pz-outcomes") < instant.routes.indexOf("pz-points-legend"));
  assert.equal(instant.routes.match(/<b class="[ja]">[^<]+<\/b><div class="pz-outcomes"/g).length,2);
  assert.doesNotMatch(plain(instant.routes),/%/);
  assert.doesNotMatch(plain(ui.outcomePanel([first]).routes),/副露·速攻/);
  assert.match(instant.body,/class="negative">-200点[^]*class="positive">\+65[^]*class="negative">-265/);
  const row = {robust_ev:80,win_rate:25,deal_in_rate:10,tenpai_rate:55,tsumo_loss_rate:20,
    other_ron_rate:30,draw_rate:15,top_yaku:[{name:"平和",pct:30}]};
  const html = ui.publicEvidence({ranked,puzzle_id:"native",analysis_status:"ready",n_rollouts:500,
    rollout_report:{comparison:{status:"close"}},analysis:{0:row,1:row}},second,"<figure>六维</figure>");
  assert.doesNotMatch(html,/收支差在估计误差内|难分高下/);
  for (const status of ["close","uncertain"]) {
    assert.equal(ui.rolloutNotice({rollout_status:status},[row,row]),"");
  }
  for (const status of ["truncated","insufficient_samples","limited","unavailable"]) {
    assert.ok(ui.rolloutNotice({rollout_status:status},[row,row]));
  }
  assert.equal(html.match(/pz-public-metric/g).length,7);
  assert.ok(html.includes(instant.body) && html.includes(instant.routes));
  assert.match(html,/六维[^]*攻防净差[^]*和牌路线分布[^]*500盘推演 · 做牌路线与结局[^]*平和[^]*pz-outcome-key[^]*局均收支[^]*和牌率[^]*放铳率/);
  const card = html.split("pz-validation")[1];
  assert.deepEqual([...card.matchAll(/<div>([^<]+)<\/div><strong/g)].map(m => m[1]),["局均收支","和牌率","放铳率"]);
  assert.match(plain(ui.outcomePanel([first]).body),/攻防净差0点/);
  second.shanten = 2;
  assert.match(cells(),/均待 6.2枚\/进张 18枚/);
  second.shanten = 0;
  assert.match(cells(),/均待 6.2枚\/待牌 18枚/);
  first.shanten = 0;
  assert.match(cells(),/听牌\/听牌待牌 18\/18枚/);
  first.shanten = second.shanten = 2;
  assert.match(cells(),/进张 18\/18枚/);
  second.mjai_type = "pon";
  second.p_deal_in_now = 0;
  assert.match(cells(),/均损 -5400\/—[^]*2向听\/—/);
});

test("settlement uses the selected lesson and undoes through its original decision", async () => {
  const {ui,run,base,summary,node,cards} = playScene();
  const [best,actual] = copy(example.satori_options);
  actual.relative_pt = -.085;
  const agreed = ui.roundLessonCard({agreed:true,actual:best,best,other:actual});
  assert.match(agreed,/实打[^]*对照[^]*-0\.085 pt/);
  assert.doesNotMatch(agreed,/建议/);
  const lesson = {turn:3,summary_label:"本局一课 · 第3巡",actual,best,pick:actual,other:best,
    topic:"押退判断",text:"保留安全牌。",grade:"bad"};
  summary.ratings = {lesson,play_scores:[80,80,80,80],match_rates:[90,90,90,90]};
  summary.final_decision = {text:"末次决策"};
  const state = n => ({...base,replay:{seed:42,steps:Array(n).fill({0:0})},legal_actions:[{idx:0,action_id:actual.action_id}]});
  ui.rememberChoice(state(2),0);
  const mismatch = state(9);
  mismatch.replay.steps[2] = {0:1};
  assert.equal(ui.lessonStep({...mismatch,pending_round_summary:summary}),null);
  ui.frame = {...state(9),pending_round_summary:summary};
  run("gState=frame; render()");
  assert.equal(cards.at(-1),lesson);
  assert.match(node("modalContent").innerHTML,/本局一课[^]*实打[^]*-0\.085 pt[^]*建议[^]*保留安全牌[^]*重做这一手[^]*继续下一局/);
  assert.doesNotMatch(node("modalContent").innerHTML,/末次决策/);
  const replies = [state(2)];
  ui.fetch = async (url, options) => {
    assert.equal(url,"/api/undo");
    assert.equal(JSON.parse(options.body).target_step, 2);
    return {ok:true,json:async()=>replies.shift()};
  };
  await ui.redoRoundLesson();
  assert.equal(run("gState.replay.steps.length"),2);
  assert.equal(replies.length,0);
});

test("settlement chips, split payments and per-winner ranks", () => {
  const {ui,summary} = playScene();
  const w = {actor_name:"你",target_name:"对家",limit_name:"满贯",han:5,fu:30,
    delta:9300,base_points:8000,yaku:[{name:"宝牌",han:2,is_dora:true}]};
  const r = {...summary,honba:1,kyotaku:1,winners:[w]};
  const html = ui.settlementHeader(r,false);
  assert.match(html, /5番 30符.*<\/h2>/);
  assert.match(html, /yaku-chip gold">宝牌 <b>2番/);
  assert.match(html, /基本 8000 · 本场 \+300 · 供托 \+1000/);
  assert.match(ui.winBreakdown(r,{is_tsumo:true,tsumo_ko:2000,tsumo_oya:4000}), /2000\/4000/);
  assert.match(ui.winBreakdown(r,{is_tsumo:true,tsumo_ko:4000,is_dealer:true}), /4000 ALL/);
  r.winners.push({...w,delta:8300});
  const multi = ui.settlementHeader(r,false);
  assert.equal(multi.match(/mangan-stamp/g).length,2);
  assert.equal(multi.match(/供托/g).length,1);
  assert.doesNotMatch(ui.settlementHeader({...r,is_ryukyoku:true}), /yaku-chip|win-rank/);
});

test("open waits mark all or individual yakuless tiles on the table and hover", () => {
  const {ui,node,base} = playScene();
  const waits = ["E","8p"];
  for (const select of [false,true]) {
    const board = {...base,wait_options:select ? waits : [],no_yaku_waits:waits};
    const render = () => {
      ui.renderSharedTable("",board,0,select ? [] : waits,true);
      assert.match(node("furitenBadge").innerHTML,/振听/);
      return node("shantenBadge").innerHTML;
    };
    assert.match(render(),select ? /no-yaku">可听 东 8p（无役·选切）/ : /no-yaku">听 东 8p（无役）/);
    board.no_yaku_waits = ["8p"];
    assert.match(render(),select ? /可听 东 8p\(无役\)（选切）/ : /听 东 8p\(无役\)/);
  }
  const info = {shanten:0,waits,no_yaku_waits:["8p"],remaining:4,furiten:true};
  assert.match(ui.renderDiscardPreview(info),/听 东 八筒\(无役\)（余 4 枚）.*振听/);
  assert.match(ui.renderDiscardPreview({...info,waits:["8p"],remaining:2}),/no-yaku">听 八筒（余 2 枚 · 无役）/);
});

test("open wait labels survive import, recommendations, diagrams and export",async()=>{
  const {ui,run} = session();
  const data = copy(example);
  const waits = ["E","8p"];
  Object.assign(data.self,{shanten:0,waits,no_yaku_waits:["8p"]});
  for (const [i,o] of data.satori_options.entries()) {
    Object.assign(o,{shanten:0,ukeire:4,waits,no_yaku_waits:i ? ["8p"] : waits});
  }
  await ui.applyImportedJson(data,"puzzle");
  const pz = run("pzData");
  const html = ui.puzzleScores(pz,pz.ranked,pz.ranked[1],pz.ranked[1],[]);
  assert.match(html,/无役听牌·余4枚/);
  assert.match(html,/片和·余4枚/);
  const diagram = ui.puzzleDiagram({kind:"waits",title:"切牌后的听口",
    rows:[{groups:[waits],label:"听牌",no_yaku_waits:["8p"],dead:["8p"]}]},[],[]);
  assert.equal(diagram.match(/<small>无役<\/small>/g)?.length,1);
  assert.match(diagram,/pz-no-yaku.*pz-dead/);
  const out = ui.buildCurrentExportPayload().payload;
  assert.deepEqual([...out.self.no_yaku_waits],["8p"]);
  assert.deepEqual([...out.satori_options[0].no_yaku_waits],waits);
});

test("tenpai badge distinguishes alternative discards from one wait set", () => {
  const {ui,node,base,run} = playScene();
  assert.equal(run('inTenpai({shanten:0,waits:["3m"],preview_waits:true})'),false);
  assert.equal(run('inTenpai({shanten:0,waits:["3m"]})'),true);
  for (const [waits,options,expected] of [[["3m","6m"],[], "听 3m 6m"],[[],["3m","6m"],"可听 3m 6m（选切）"]]) {
    ui.renderSharedTable("", {...base,wait_options:options}, 0, waits, false);
    assert.ok(node("shantenBadge").innerHTML.includes(expected));
  }
});
