// Exercise the product scripts with local JSON and in-memory service replies.
// No server, browser, training or model initialization required.
"use strict";
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");
const MODEL = "Satori 2.0";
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
    o.is_best = 3 - o.q <= 0.25;
    o.attribution_available = true;
    o.components = {speed:1-i,shape:i/2,value:1,risk:-i,residual:o.q-2+1.5*i};
    o.p_deal_in_now = .01*(i+1);
  });
  return data;
}
const example = fixture("paired-eight");

function session() {
  const noop = () => {};
  const list = {};
  const context = vm.createContext({
    console, clearTimeout, setTimeout, window: {addEventListener:noop},
    document:{addEventListener:noop, getElementById:id => id==="paipuLibList" ? list : null},
    localStorage:{getItem:() => null,setItem:noop},
    fetch:async (path, opts) => {
      if (path === "/api/puzzle_public_rollout") {
        const {puzzle_id,n} = JSON.parse(opts.body);
        assert.equal(n,80);
        return {ok:true,json:async()=>({job_id:puzzle_id})};
      }
      if (path === "/api/puzzle_cancel_analysis") return {ok:true,json:async()=>JSON.parse(opts.body)};
      if (path.startsWith("/api/puzzle_analysis/")) return {ok:true,json:async()=>({
        job_id:path.split("/").pop(),status:"ready",data:{},n:80,
      })};
      assert.fail("Unexpected service request");
    },
  });
  const run = code => vm.runInContext(code,context);
  for (const file of ["table","play","puzzle_grade","explanation","puzzle","paipu_lib","app"]) {
    const source = readFileSync(join(__dirname,"..","frontend","js",file+".js"),"utf8");
    run(file === "app" ? source.slice(0,source.indexOf('mountTableStage("playTableWrap"')) : source);
  }
  run("activeTab='puzzle'; renderPuzzle=()=>{}; showToast=()=>{};");
  return {ui:context,run,list};
}

test("only new opponent calls and declarations in a forward step add one pause", async () => {
  const {ui,run} = session();
  const base = {round_label:"东1局",honba:0,oya:0,turn:3,live_left:58,
    waiting_for_bots:true,riichi_declared:[false,false,false,false],melds:[[],[],[],[]]};
  const cues = [], delays = [];
  ui.setTimeout = (_, delay) => delays.push(delay);
  ui.clearTimeout = () => {};
  ui.render = () => {};
  ui.showOpponentCue = action => cues.push(copy(action));
  ui.document.querySelectorAll = () => [];
  run("botSpeedMs = 400");
  async function advance(before, now, expected) {
    ui.frame = now;
    run("gState = frame");
    await ui.afterStateUpdate(before);
    assert.deepEqual(cues.splice(0), expected);
    assert.deepEqual(delays.splice(0), [expected.length ? 900 : 400]);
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
  await advance(base,self,[]);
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

test("dojo 4.5 and userscript 4.1 share the Satori model", () => {
  const {run} = session();
  assert.equal(run("SATORI_MODEL_TAG"), MODEL);
  const frontend = join(__dirname, "..", "frontend");
  const page = readFileSync(join(frontend, "index.html"), "utf8");
  const plugin = readFileSync(join(__dirname, "..", "integrations", "konten-dojo.user.js"), "utf8");
  assert.ok(page.includes("魂天道场 v4.5 · " + MODEL));
  assert.match(plugin, /@version\s+4\.1\s*$/m);
  assert.ok(plugin.includes("const VERSION = '4.1'"));
  assert.ok(plugin.includes("const SATORI_MODEL_TAG = '" + MODEL + "'"));
  const assets = Array.from(page.matchAll(/(?:href|src)="\/static\/([^"]+)"/g), m => m[1]);
  assert.ok(assets.includes("js/table.js?v=4.5"));
  for (const url of assets) {
    const [file, query] = url.split("?");
    assert.equal(query, "v=4.5", file);
    assert.ok(readFileSync(join(frontend, file)).length > 0, file);
  }
});

test("Satori 2.0 examples round-trip actual action numbers, Q and components",async () => {
  const {ui,run} = session();
  for (const file of scores) {
    const data = require("./fixtures/scores/" + file);
    assert.equal(data.model, MODEL);
    await ui.applyImportedJson(data,"puzzle");
    const pz = run("pzData");
    const html = ui.puzzleScores(pz,pz.ranked,pz.ranked[1],pz.ranked[1],[]);
    assert.match(html,/Satori 2\.0 推荐度/);
    const payload = ui.buildCurrentExportPayload().payload;
    assert.equal(payload.model,MODEL);
    assert.equal(payload.schema,"konten-dojo-v3");
    for (const [i,o] of data.satori_options.entries()) {
      const saved = payload.satori_options[i];
      assert.equal(saved.q,o.q);
      assert.equal(saved.is_best, data.satori_options[0].q - o.q <= 0.25);
      // Old exports can carry stale flags. Regrade from the original scores.
      if (file === "paired-eight.json" && o.letter === "D") assert.equal(saved.is_best, true);
      assert.equal(saved.action_idx,o.action_idx);
      assert.deepEqual(saved.components,o.components);
      assert.equal(saved.attribution_available,true);
      assert.equal(saved.p_deal_in_now,o.p_deal_in_now);
      assert.ok(o.p_deal_in_now >= 0 && o.p_deal_in_now <= 1);
      assert.deepEqual(Object.keys(o.components).sort(), ["residual","risk","shape","speed","value"]);
      assert.ok(Math.abs(Object.values(o.components).reduce((a,b) => a+b, 0) - o.q) <= 0.00051);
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
  assert.match(answer,/pz-score-head[^]*?Satori 2\.0 推荐度<\/b>\s*<span class="pz-topic">防守合理<\/span>/);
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
  const extra = {...c,action_idx:0,letter:"E",label:"切一万",pai:"1m",q:1,components:{speed:0,value:0,risk:0,shape:0,residual:1}};
  data.ranked.push(extra,{...extra,action_idx:1,letter:"F"});
  const render = pick => ui.puzzleDiffCard(data,pick,[]);
  for (const pick of [a,b,c,extra]) {
    const html = render(pick);
    assert.equal(html.match(/pz-score-row/g).length,pick === extra ? 5 : 4);
    assert.equal(html.match(/<polygon /g).length,2);
    assert.deepEqual([...html.matchAll(/<text [^>]*><title>([^<]+)<\/title>(.)<\/text>/g)].map(m=>m.slice(1)), [
      ["速：进张与听牌效率","速"], ["形：牌形与搭子质量","形"], ["势：场况及其他综合因素","势"],
      ["守：防守与避铳能力","守"], ["番：打点与和牌价值","番"],
    ]);
    assert.equal(html.match(/<circle /g).length,10);
    assert.equal(html.match(/<path d="M[^"]+Z"/g).length,3);
    assert.match(html,/stroke-dasharray/);
    assert.doesNotMatch(html,/NaN|Infinity|<details/);
    assert.ok(html.includes(`data-compare="${pick === a ? b.action_idx : pick.action_idx}" aria-pressed="true"`));
  }
  assert.equal(ui.buildCurrentExportPayload().payload.satori_options.length,6);
  data.ranked.length = 4;
  data.mode = "free";
  assert.equal(render(extra).match(/pz-score-row/g).length,5);
  const points = () => [...render(a).matchAll(/polygon points="([^"]+)"/g)].map(m=>m[1]);
  const before = points();
  assert.ok(before.every(p => p.split(" ").length === 5));
  const rings = [...render(a).matchAll(/<path d="M([^"]+)Z"/g)];
  for (const [i,ring] of rings.entries()) {
    const vertices = ring[1].split("L");
    assert.equal(vertices.length,5);
    vertices.forEach((vertex,j) => {
      const [x,y] = vertex.split(",").map(Number);
      const angle = j * 2 * Math.PI / 5;
      const r = 24 * (i+1);
      assert.ok(Math.abs(x-105-r*Math.sin(angle)) < .01);
      assert.ok(Math.abs(y-95+r*Math.cos(angle)) < .01);
    });
  }
  assert.equal(render(extra).match(/即铳 /g).length, 5);
  assert.equal(render(a).match(/即铳 /g).length, 4);
  assert.match(render(a),/pz-cut-risk warn">即铳 3.0%/);
  assert.doesNotMatch(ui.puzzleRadar(data,[a,b],b),/即铳 \d/);
  const row = {dataset:{compare:String(c.action_idx)}};
  ui.renderPuzzleAnswer = () => {};
  ui.bindPuzzleEvidence({querySelectorAll:q=>q==="[data-compare]"?[row]:[],querySelector:()=>null});
  row.onclick();
  assert.equal(points()[0],before[0]);
  assert.notEqual(points()[1],before[1]);
  assert.equal(render(a).match(/即铳 /g).length, 4);
  delete c.p_deal_in_now;
  assert.equal(render(a).match(/即铳 /g).length, 3);
  assert.doesNotMatch(ui.puzzleScores(data,[{...a,mjai_type:"pon"}],a,null,[]),/即铳/);
  const close = [.007,.004,.006,.002];
  close.forEach((p,i) => { data.ranked[i].p_deal_in_now = p; });
  assert.equal(render(a).match(/即铳 /g).length, 4);
  assert.equal(render(extra).match(/即铳 /g).length,5);
  const riskRows = (p, mjai_type = "dahai") => ui.puzzleScores(data,
    [{...a,p_deal_in_now:.01},{...b,mjai_type,p_deal_in_now:p}],a,null,[]);
  assert.equal(riskRows(.02999).match(/即铳 /g).length,2);
  assert.equal(riskRows(.03).match(/即铳 /g).length,2);
  assert.equal(riskRows(.9,"pon").match(/即铳 /g).length,1);
  assert.match(render(a),/pz-radar/);
  for (const mjai_type of ["reach","chi","pon","ankan","hora"]) {
    assert.equal(ui.puzzleRadar(data,[{...a,mjai_type},b],b),"");
    assert.equal(ui.puzzleRadar(data,[a,b],{...b,mjai_type}),"");
  }
  assert.doesNotMatch(ui.puzzleRadar(data,[a,b],{...b,attribution_available:false}),/<polygon/);
  c.components = null;
  assert.doesNotMatch(render(a),/pz-radar/);
  assert.doesNotMatch(render(a),/<polygon/);
  assert.doesNotMatch(ui.puzzleRadar(data,[a,{...b,q:b.q+1}],{...b,q:b.q+1}),/<polygon/);
});

test("only the answer requests teaching, late replies stay on their puzzle", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const data = run("pzData");
  const late = Promise.withResolvers();
  const paths = [];
  ui.fetch = (path,opts) => {
    assert.deepEqual(JSON.parse(opts.body).evidence, copy(data.ranked.slice(0,2)).map(
      ({components,p_deal_in_now}) => ({components,p_deal_in_now})));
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
  assert.equal(data._evidence.explanation.topic,"手牌路线");
  assert.equal(run("pzData._evidence"),undefined);
});

test("public results stay paired with the answer when the radar changes", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const pz = run("pzData");
  const [a,b,c] = pz.ranked;
  pz.puzzle_id = "test";
  pz._compareIdx = c.action_idx;
  pz.n_rollouts = 80;
  pz.analysis = {7:{win_rate:31,deal_in_rate:9,robust_ev:300},28:{win_rate:21,deal_in_rate:13,robust_ev:-80}};
  const bestVsSecond = ui.publicEvidence(pz,a);
  assert.match(bestVsSecond,/首选[^]*次选[^]*切南[^]*80盘[^]*局均收支[^]*\+300[^]* vs [^]*-80[^]*31%[^]*21%[^]*9%[^]*13%/);
  assert.equal(bestVsSecond.match(/pz-public-metric/g).length,3);
  const tiedPick = ui.publicEvidence(pz,{...b,q:a.q-.05});
  assert.match(tiedPick,/首选[^]*你选[^]*21%/);
  assert.equal(tiedPick.match(/pz-public-metric/g).length,3);
  const paired = ui.publicEvidence(pz,b);
  assert.match(paired,/首选[^]*你选[^]*切南[^]*80盘[^]*局均收支[^]*\+300[^]* vs [^]*-80[^]*31%[^]*21%[^]*9%[^]*13%/);
  assert.equal(paired.match(/pz-public-metric/g).length,3);
  const liveOk = ui.publicEvidence({...pz,live:true},a);
  assert.doesNotMatch(liveOk,/你选|次选|21%/);
  assert.equal(liveOk.match(/pz-public-metric/g).length,3);
  const liveTied = ui.publicEvidence({...pz,live:true},{...b,q:a.q-.05});
  assert.doesNotMatch(liveTied,/你选|次选|21%/);
  const settled = ui.publicEvidence({...pz,live:true,summary_label:"本局末次决策 · 第6巡"},a);
  assert.match(settled,/首选[^]*次选[^]*31%[^]*21%/);
  assert.equal(settled.match(/pz-public-metric/g).length,3);
  assert.doesNotMatch(paired,/<table/);
  Object.assign(pz,{analysis_status:"computing",analysis_total:500,analysis_completed:120});
  assert.match(ui.publicEvidence(pz,b),/模拟中 \(120\/500\)…[^]*取消/);
  const page = readFileSync(join(__dirname,"../frontend/index.html"),"utf8");
  assert.doesNotMatch(page,/id="pzDeepBtn"/);
  assert.doesNotMatch(page,/ukeirePanel|hintPanel|play-secondary|card-toggle|pzVerdictPill|pzIntentHint|pzDefense/);
  assert.equal(ui.rolloutStatus({analysis_status:"computing",analysis_completed:20}),"模拟中 (20/80)…");
  assert.match(paired,/pz-public-head[^]*80盘模拟[^]*id="pzDeepBtn"[^]*500盘/);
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
  ui.syncPuzzleRoom("throne","counter_intuitive");
  observers.get(stage)();
  const [trigger,menu] = stage.wrap.children;
  assert.equal(trigger.textContent, "逆直觉切");
  assert.deepEqual(menu.children.map(item=>item.textContent), ["本场综合","逆直觉切","南四决胜"]);
  ui.syncPuzzleRoom("gold","counter_intuitive");
  observers.get(stage)();
  assert.equal(trigger.textContent, "本场综合");
  assert.deepEqual(menu.children.map(item=>item.value), ["all","shape_value","call","riichi"]);
  assert.equal(menu.children[0]["aria-pressed"], "true");
  const added = Object.assign(new ui.HTMLSelectElement(), {nodeType:1,isConnected:true,matches:s=>s==="select"});
  observers.get(ui.document.body)([{addedNodes:[added]}]);
  assert.equal(added.hidden,true);
});

test("room links, legacy filters and history restoration rebuild only the matching topics", () => {
  const {ui,run} = session();
  const stage = {replaceChildren(...options){this.options = options;}};
  const room = {};
  ui.Option = class { constructor(text,value){Object.assign(this,{text,value});} };
  ui.document.getElementById = id => id === "pzStageSel" ? stage : room;
  for (const [level,topic,expected,selected,keys] of [
    [null,null,"gold","all","shape_value call riichi"],
    ["guided","early","silver","basic_eff","basic_eff safe_fold"],
    ["standard","efficiency","gold","shape_value","shape_value call riichi"],
    ["challenge","late","jade","defense","push_fold defense"],
    ["throne","mid","throne","all","counter_intuitive all_last"],
    [null,"all_last","throne","all_last","counter_intuitive all_last"],
    ["jade","push_fold","jade","push_fold","push_fold defense"],
    ["silver","push_fold","silver","all","basic_eff safe_fold"],
  ]) {
    ui.initPuzzleRoom(level,topic);
    assert.equal(room.value,expected);
    assert.equal(stage.value,selected);
    assert.equal(stage.options[0].text,"本场综合");
    assert.deepEqual(stage.options.map(o=>o.value),["all",...keys.split(" ")]);
    assert.equal(run("pzStage"),selected);
  }
});

test("live review folds across turns without folding puzzle explanations", () => {
  const {ui,run} = session();
  const box = {replaceChildren(){this.innerHTML = ""}};
  ui.document.getElementById = id => id === "playCoach" ? box : {};
  ui.document.querySelector = () => null;
  const [other,pick] = example.satori_options;
  const decision = {grade:"mid",pick,other,text:"选择",defensive_ok:true};
  ui.renderPlayCoach(decision);
  assert.match(box.innerHTML,/防守合理[^]*aria-expanded="true"[^]*▾/);
  ui.toggleLiveCoach();
  ui.renderPlayCoach({...decision,turn:2});
  assert.match(box.innerHTML,/Satori 2\.0 推荐度[^]*aria-expanded="false"[^]*▸/);
  assert.doesNotMatch(box.innerHTML,/防守合理|pz-score-row|AI解析|pz-radar|模拟/);
  const puzzle = {...run("liveCard"),live:false};
  const html = ui.puzzleDiffCard(puzzle,pick,[],{});
  assert.match(html,/pz-score-row/);
  assert.doesNotMatch(html,/live-fold/);
  ui.toggleLiveCoach();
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
  assert.match(box.innerHTML,/防守合理[^]*pz-legend[^]*>模拟<[^]*playDeepBtn[^]*500盘[^]*pz-radar[^]*AI解析/);
  assert.equal(box.innerHTML.match(/pz-cut-risk/g).length,2);
  ui.triggerDeepRollout(true);
  assert.deepEqual(requests[0][1],{puzzle_id:"live:one",n:500,other_idx:pick.action_idx});
  assert.match(box.innerHTML,/模拟中 \(0\/500\)…[^]*取消/);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"early"}));
  await flush();
  assert.deepEqual(requests.at(-1),["/api/puzzle_cancel_analysis",{job_id:"early"}]);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"late"}));
  await flush();
  ui.renderPlayCoach({...bad,grade:"ok",pick:{...pick,q:other.q-.05}});
  resolvePoll(reply({job_id:"late",status:"ready",data:{},n:500}));
  await flush();
  assert.deepEqual(requests.at(-1),["/api/puzzle_cancel_analysis",{job_id:"late"}]);
  assert.match(box.innerHTML,/pz-score-head[^]*Satori 2\.0 推荐度/);
  assert.doesNotMatch(box.innerHTML,/pz-comparison|pz-radar|playDeepBtn|牌效|ΔQ|与首选一致/);
  assert.equal(box.innerHTML.match(/pz-score-row/g).length,1);
  assert.equal(run("liveCard.analysis"),undefined);
  ui.renderPlayCoach({...bad,puzzle_id:"live:two",pick:{...pick,mjai_type:"reach"}});
  assert.doesNotMatch(box.innerHTML,/pz-radar/);
  ui.triggerDeepRollout(true);
  resolveStart(reply({job_id:"done"}));
  await flush();
  const data = {
    [other.action_idx]:{win_rate:30,deal_in_rate:8,robust_ev:100},
    [pick.action_idx]:{win_rate:25,deal_in_rate:12,robust_ev:-50},
  };
  resolvePoll(reply({job_id:"done",status:"ready",data,n:500}));
  await flush();
  assert.equal(box.innerHTML.match(/pz-public-metric/g).length,3);
  assert.match(box.innerHTML,/500盘精算[^]*局均收支[^]*30\.0%[^]*25\.0%[^]*8\.0%[^]*12\.0%/);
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

test("import never restores original-condition simulation results",async () => {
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
  const replay = {seed:73, steps:[{"0":13}], pov_seat:0};
  const response = {model_tag:MODEL,board:{round_label:"东2局"},turn:3};
  let called = 0;
  ui.fetch = async (path,opts) => {
    called++;
    assert.equal(path,"/api/import_as_puzzle");
    assert.deepEqual(JSON.parse(opts.body),{...replay,max_choices:4});
    return {ok:true,json:async () => response};
  };
  const input = {...example,model:"other", replay:{...replay,q:12,grade:"ok"},user_choice:{letter:"A"}};
  await ui.applyImportedJson(input);
  assert.equal(called,1);
  assert.equal(run("pzData"),response);
  await assert.rejects(ui.applyImportedJson({...input,replay:null}),/无法重新评估/);
  await assert.rejects(ui.applyImportedJson({...input,model:MODEL,schema:"old",replay:null}),/无法重新评估/);
  assert.equal(run("pzData"),response);
  assert.throws(()=>ui.checkedSatori({model_tag:"other"}),/版本不匹配/);
});

test("an invalid or repeated action cannot steal another option's stored score",async () => {
  const {ui} = session();
  for (const value of ["15",example.satori_options[0].action_idx,46,137,null]) {
    const sample = copy(example);
    sample.satori_options[1].action_idx = value;
    await assert.rejects(ui.applyImportedJson({...sample,replay:null}),/无法重新评估/);
  }
});

test("play exports use the current model and separate hints",async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(example);
  run("activeTab='play';gState={...pzData.board, model_tag:SATORI_MODEL_TAG, hint:{available:true, model_tag:SATORI_MODEL_TAG,top:[{idx:7}]}}");
  const payload = ui.buildCurrentExportPayload().payload;
  assert.equal(payload.model,MODEL);
  assert.equal(payload.schema,"konten-dojo-v3");
  assert.deepEqual(copy(payload.satori_hint),[{idx:7}]);
  assert.equal(payload.satori_options,undefined);
  run("gState.hint.model_tag='other'");
  assert.equal(ui.buildCurrentExportPayload().payload.satori_hint,null);
  run("gState.model_tag='other'");
  assert.equal(ui.buildCurrentExportPayload(),null);
});

test("Paipu ledger shows dated rows and a library summary, hiding headers for empty filters", () => {
  const {ui,run,list} = session();
  const summary = {};
  ui.document.getElementById = id => id === "plFabSummary" ? summary : id === "paipuLibList" ? list : null;
  run("paipuLibEntries=[];renderPaipuLibrary()");
  assert.equal(summary.textContent,"暂无牌谱");
  ui.rows = [
    {category:"majsoul",source:"tenhou",id:"t",rank:4,score:-1100,time_str:"2026-12-21 10:30"},
    {category:"puzzle",id:"p",title:"南4局 · 第10巡"},
    {category:"play",id:"g",title:"东2局"},
  ];
  run("paipuLibEntries=rows;renderPaipuLibrary()");
  assert.equal(summary.textContent,"2 局 · 1 题");
  assert.match(list.innerHTML,/日期[^]*来源[^]*顺位[^]*终局点[^]*操作[^]*12-21[^]*天凤[^]*4位[^]*-1,100/);
  assert.match(list.innerHTML,/何切[^]*南4 10巡[^]*重做[^]*转全局[^]*续局/);
  run("paipuLibFilter='majsoul';renderPaipuLibrary()");
  assert.doesNotMatch(list.innerHTML,/pl-ledger-head/);
  assert.equal(summary.textContent,"2 局 · 1 题");
});

test("older reviews show only final scores until a successful Satori 2.0 rescore",async () => {
  const {ui,run,list} = session();
  const row = {model_tag:"Satori 1.0",category:"majsoul",id:"replay1",rank:2,score:30900,overall_play:51,bad_count:77};
  ui.row = row;
  run("paipuLibEntries=[row];renderPaipuLibrary()");
  assert.match(list.innerHTML,/class="pl-row-card"[^>]*data-rank="2"/);
  assert.match(list.innerHTML,/class="pl-rank">2位<\/b>\s*<span class="pl-score">30,900<\/span>/);
  assert.match(list.innerHTML,/title="Satori 重评"[^>]*>\s*重评<\/button>/);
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
  assert.doesNotMatch(list.innerHTML,/Satori 重评/);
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
        bads:[{label:"东一局",turn:3,actual:"1m",best:"2m",q_loss:1.8}]}]}]});
  await ui.openPaipuReview("ms_demo","2");
  assert.match(list.innerHTML,/data-expanded/);
  assert.match(list.innerHTML,/pl-seat-pill active[^>]+>[^<]*本家/);
  assert.match(list.innerHTML,/pl-bads-box[^]*?pl-metrics[^]*?运气 <span class="luck-mid">50 平常<\/span>[^]*?<div>里宝×2<\/div>/);
  assert.match(list.innerHTML,/1m→2m[\s\S]*-1\.8/);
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

for (const [choice, other] of [["A", 28], ["D", 28], ["tie", 28], ["free", 0]]) {
  test("public pre-run, submitted action and 500 targets: " + choice, async () => {
    const {ui,run} = session();
    run("renderPuzzleAnswer=recordPuzzleAnswer=()=>{}");
    const calls = [];
    let n, idx;
    ui.fetch = async (path, opts) => {
      if (path.endsWith("explain_diff")) return ok({});
      if (!opts) {
        const data = {7:{n_rollouts:n}};
        if (idx !== undefined) data[idx] = {n_rollouts:n};
        return ok({status:"ready",job_id:"run"+n,n,data});
      }
      const body = JSON.parse(opts.body);
      calls.push([path,body]);
      if (path.endsWith("cancel_analysis")) return ok(body);
      if (path.endsWith("select_action")) idx = body.other_idx;
      else ({n,other_idx:idx} = body);
      return ok({job_id:"run"+n});
    };
    await ui.applyImportedJson(copy(example),"puzzle");
    run("pzData.puzzle_id='paired-eight'; startRollout()");
    await flush();
    assert.deepEqual(calls,[["/api/puzzle_public_rollout",{puzzle_id:"paired-eight",n:80}]]);
    assert.deepEqual(Object.keys(run("pzData.analysis")), ["7"]);
    if (choice === "free") {
      run("pzData.mode='free';pzData.all_legal=[...pzData.ranked,{action_idx:0}]");
      ui.answerFreeAction(0);
    } else if (choice === "tie") {
      run("pzData.options.find(o => o.letter === 'D').q = pzData.ranked[0].q - .25");
      ui.answerPuzzle("D");
    } else ui.answerPuzzle(choice);
    await flush();
    assert.equal(calls.length,other === undefined ? 1 : 2);
    if (other !== undefined) assert.deepEqual(calls[1],
      ["/api/puzzle_select_action",{job_id:"run80",other_idx:other}]);
    const keys = other === undefined ? ["7"] : ["7",String(other)].sort();
    assert.deepEqual(Object.keys(run("pzData.analysis")).sort(),keys);
    ui.triggerDeepRollout();
    await flush();
    assert.deepEqual(calls.filter(([url])=>url.endsWith("public_rollout")).at(-1)[1],
      copy({puzzle_id:"paired-eight",n:500,other_idx:other,base_job_id:"run80"}));
    assert.equal(run("pzData.n_rollouts"),500);
    assert.deepEqual(Object.keys(run("pzData.analysis")).sort(),keys);
    ui.stopRollout();
    await flush();
    assert.deepEqual(calls.at(-1),["/api/puzzle_cancel_analysis",{job_id:"run500"}]);
  });
}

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
    return ok({job_id:"id3",status:"ready",n:80,data:{7:{win_rate:30}}});
  };
  for (let i=0;i<3;i++) {
    await ui.applyImportedJson(copy(example),"puzzle");
    run("pzData.puzzle_id='paired-eight'; startRollout()");
    await flush();
  }
  lateStart.resolve(ok({job_id:"id1"}));
  latePoll.resolve(ok({job_id:"id2",status:"ready",n:500,data:{7:{win_rate:90}}}));
  await flush();
  assert.deepEqual(cancelled.sort(),["id1","id2"]);
  assert.equal(run("pzData.analysis[7].win_rate"),30);
  assert.equal(run("pzData.n_rollouts"),80);
});

test("export preserves public route, cost and paired evidence", async () => {
  const {ui,run} = session();
  await ui.applyImportedJson(copy(example));
  const pz = run("pzData");
  const row = {model_tag:MODEL,wins:12,deal_ins:10,avg_deal_in_pts:5800,draw_tenpai_rate:null,
    route_yaku_n:21,route_yaku:[{name:"立直",pct:72}],paired_tie_pct:48};
  pz.analysis = {[pz.ranked[0].action_idx]:row};
  const item = ui.buildCurrentExportPayload().payload.satori_options.find(o => o.action_idx === pz.ranked[0].action_idx);
  for (const [k,v] of Object.entries(row)) assert.deepEqual(item.intent[k],v);
});
