// Pure rendering checks. No browser, server or replay files.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const context = vm.createContext({SATORI_DISPLAY_NAME: "Satori 3.0", SATORI_MODEL_TAG: "satori-3.0"});
const css = fs.readFileSync(__dirname + "/../frontend/css/panel.css", "utf8");
const palette = {
  "play-top":"#f5c26b", "play-good":"#6ee7b7", "play-mid":"#d5e6de", "play-poor":"#f2a379",
  "luck-good":"#7dd3fc", "luck-mid":"#8aa99d", "luck-poor":"#c4b5fd",
};
for (const [tone, color] of Object.entries(palette)) {
  assert.match(css, new RegExp(`\\.pl-list\\s+\\.${tone}\\s*\\{[^}]*color:\\s*${color}`));
}
assert.match(css, /\.pl-track i\s*\{[^}]*background:\s*currentColor/);
assert.match(css, /\.pl-row-card\[data-rank="1"\]\s*\{[^}]*--accent:\s*#f5c26b/);
assert.match(css, /\.pl-row-card\[data-rank="4"\]\s*\{[^}]*--accent:\s*#e06c75/);
assert.doesNotMatch(css, /\.pl-row-card\[data-play-tone/);

for (const file of ["puzzle_grade", "explanation", "paipu_lib"]) {
  vm.runInContext(fs.readFileSync(__dirname + "/../frontend/js/" + file + ".js", "utf8"), context);
}

assert.equal(context.paipuPlayTone(85), "top");
assert.equal(context.paipuPlayTone(84), "good");
const game = {category:"majsoul", rank:1, match_rate:87.5, decisions:8, best_count:7,
  overall_play:89, overall_luck:54, overall_luck_tag:"好调", wins:2, deal_ins:0};
const old = {...game, rank:3, match_rate:null, overall_play:null, overall_luck:0};
const snapshots = ["play", "puzzle"].map(category => ({...game, category}));
assert.equal(context.paipuAverages(snapshots), "");
const averages = context.paipuAverages([...snapshots, game, old]);
assert.match(averages, /<b>2.00<\/b><span>均顺 · 2场/);
assert.match(averages, /平均妙手<\/span><b>87\.5%/);
assert.match(averages, /平均操作<\/span><b>89/);
assert.match(averages, /平均运气<\/span><b>27/);
const widths = html => Array.from(html.matchAll(/width:([\d.-]+)%/g), m => Number(m[1]));
assert.deepEqual(widths(averages), [87.5, 89, 27]);
const missing = context.paipuAverages([{...old, rank:null}]);
assert.match(missing, /<b>—<\/b><span>均顺/);
assert.match(missing, /平均操作<\/span><b>—/);
assert.match(missing, /平均运气<\/span><b>0/);
assert.deepEqual(widths(missing), [0, 0, 0]);
assert.deepEqual(widths(context.paipuAverages([{...game, overall_play:101, overall_luck:-1}])), [87.5, 100, 0]);
assert.match(context.paipuMetrics(game, game), /7\/8手 · 好调 · 和2 铳0/);
assert.match(context.paipuMetrics(game), /87\.5%.*7\/8手.*操作 .*89.*54 好调.*和2 铳0/);
assert.match(context.paipuMetrics(old, old), /—.*运气.*补算/);
const empty = {...game, decisions:0, match_rate:0};
assert.doesNotMatch(context.paipuMetrics(empty, empty), /0%|补算/);
assert.match(context.paipuAverages([empty]), /均妙手<\/span><b>—/);
assert.match(context.paipuMetrics(empty), /妙手 <span class="play-mid">—/);

for (const [rate, play, luck, tone] of [
  [85, 75, 62, "good"], [84.9, 74, 61, "mid"], [75, 62, 39, "mid"],
  [74.9, 61, 38, "poor"], [null, null, null, "mid"],
]) {
  const row = {...game, match_rate:rate, overall_play:play, overall_luck:luck, overall_luck_tag:null};
  const expected = ["play-" + tone, "play-" + tone, "luck-" + tone];
  for (const html of [context.paipuAverages([row]), context.paipuMetrics(row, row), context.paipuMetrics(row)]) {
    assert.deepEqual(html.match(/(?:play|luck)-(?:good|mid|poor)/g), expected);
  }
}
for (const tag of ["天选", "好调", "天和", "好运"]) assert.equal(context.paipuLuckTone(tag, 0), "luck-good");
for (const tag of ["天谴", "小背", "大背"]) assert.equal(context.paipuLuckTone(tag, 100), "luck-poor");
assert.equal(context.paipuLuckTone("平常", 100), "luck-mid");
assert.match(averages, /pl-average luck-poor/);
assert.match(context.paipuMetrics(game), /运气 <span class="luck-good">54 好调/);

const list = {};
context.document = {getElementById: id => id === "paipuLibList" ? list : null};
context.SATORI_MODEL_TAG = "current";
const seats = [85, 75, 74, null].map((match_rate, seat) => ({
  ...game, seat, rank:seat + 1, match_rate, bad_count:0, overall_play:64, overall_luck_tag:"小背",
}));
context.entries = [{...game, id:"match", model_tag:"current", score:25000, seats, pov_seat:0},
  {...old, id:"legacy"}, ...snapshots.map(s => ({...s, id:s.category, title:"快照"}))];
vm.runInContext('paipuLibEntries = entries; paipuLibExpandedId = "match";', context);
context.togglePaipuSelection({target:{closest:() => null}}, "match");
assert.match(list.innerHTML, /pl-row-card" data-rank="1" data-selected="true"/);
assert.match(list.innerHTML, /pl-row-card" data-rank="3" data-selected="false"/);
assert.doesNotMatch(list.innerHTML, /data-play-tone=/);
assert.deepEqual(list.innerHTML.match(/<small class="play-\w+">/g),
  ["good", "mid", "poor", "mid"].map(tone => `<small class="play-${tone}">`));
assert.match(list.innerHTML, /pl-bads-box[^]*?操作 <span class="play-mid">64.*运气 <span class="luck-poor">54 小背/);
assert.match(list.innerHTML, /pl-row-main[^]*?pl-row-sub[^]*?<\/div>\s*<\/div>\s*<div class="pl-bads-box"/);
assert.equal(list.innerHTML.match(/pl-row-card/g).length, 4);
assert.equal(list.innerHTML.match(/pl-row-sub/g).length, 3);
assert.equal(list.innerHTML.match(/class="pl-snapshot-tags"/g).length, 2);
for (const kind of ["play", "puzzle"]) assert(list.innerHTML.includes(`pl-row-card" data-kind="${kind}"`));
context.togglePaipuSelection({target:{closest:() => true}}, "match");
context.renderPaipuLibrary();
assert.match(list.innerHTML, /pl-row-card" data-rank="1" data-selected="true"/);
context.entries[0].overall_play = 64;
for (const rank of [1, 2, 3, 4]) {
  context.entries[0].rank = rank;
  context.renderPaipuLibrary();
  assert(list.innerHTML.includes(`pl-row-card" data-rank="${rank}" data-selected="true"`));
  assert.match(list.innerHTML, /pl-row-sub[^]*?操作 <span class="play-mid">64/);
}
seats[0].bads = [{label:"东一局",turn:1,actual:"1m",best:"2m",relative_pt:-.085,q_loss:42}];
context.renderPaipuLibrary();
assert.match(list.innerHTML, /-0\.085 pt/);
assert.doesNotMatch(list.innerHTML, /ΔQ|-42/);
delete seats[0].bads[0].relative_pt;
context.renderPaipuLibrary();
assert.equal(list.innerHTML.match(/旧版模型记录 · 请点击「重评」使用 Satori 3.0 更新/g).length,2);
assert.doesNotMatch(list.innerHTML, /pl-loss/);
context.setPaipuLibFilter("puzzle");
assert.doesNotMatch(list.innerHTML, /pl-averages/);
assert.equal(list.innerHTML.match(/pl-row-sub/g).length, 1);
assert.match(list.innerHTML, /class="pl-snapshot-subtitle"><\/span>\s*<div class="pl-snapshot-tags">[^]*?>\+标签<\/button>/);

const ranked = [{action_idx:1, label:"A"}, {action_idx:2, label:"B"}];
const target = {live:true, puzzle_id:"live:test", ranked, summary_label:"第6巡"};
context.puzzleActionName = move => move.label;
for (const pick of ranked) {
  const html = context.publicEvidence(target, pick);
  assert.match(html, /500盘推演</);
  assert.doesNotMatch(html, /80盘</);
  assert.doesNotMatch(context.publicEvidence({...target, analysis_status:"computing"}, pick), /80盘</);
}

// Show labels starting at a rounded 1%, keeping precise tooltips.
const tinyRoutes = context.winDistribution([{label:"切南",attack:{
  riichi:[946,0,0,0,0,0],dama:[49,0,0,0,0,0],called:[5,0,0,0,0,0]
}}]);
assert.match(tinyRoutes,/title="默听和 4.90%"><\/i>/);
assert.match(tinyRoutes,/title="副露·速攻 0.50%"><\/i>/);
assert.equal(tinyRoutes.replace(/<[^>]+>|\s/g,""),"切南立直·高立直·速默听副露·高副露·速");
assert.doesNotMatch(tinyRoutes,/route-riichi|route-dama|route-called|pz-outcome-key| 0%<\/span>/);
const edges = context.winDistribution([{label:"切南",attack:{
  riichi:[85,0,0,84,0,0],dama:[174,0,0,0,0,0],called:[482,0,175,0,0,0]
}}]);
assert.match(edges,/立直·高打 8.40% · 立直·速和 8.50% · 默听和 17.40% · 副露·高打 17.50% · 副露·速攻 48.20%/);
assert.match(tinyRoutes,/aria-label="([^"]+)" title="\1"/);

const firstMove = {action_idx:1,label:"切南"}, pickMove = {action_idx:2,label:"切北"};
const stats = {wins:132,deal_ins:39,win_rate:26.4,deal_in_rate:7.8,robust_ev:380,
  robust_win_pts:5400,avg_deal_in_pts:5800,instant_deal_in_rate:1,tenpai_rate:54.2,
  tsumo_loss_rate:23,other_ron_rate:24.8,draw_rate:18,draw_tenpai_rate:52,
  riichi_rate:18,call_rate:31,rank_up_rate:10,rank_down_rate:11,
  route_yaku:[{name:"平和",pct:56}],top_yaku:[{name:"立直",pct:50}]};
const alt = {...stats,route_yaku:[],wins:9,paired_baseline_better_pct:31,paired_tie_pct:48,
  paired_selected_better_pct:21,comparison:{status:"baseline_higher",delta:-260,half_width:110,detail:'a"b'}};
const puzzle = {puzzle_id:"routes",ranked:[firstMove,pickMove],n_rollouts:500,analysis:{1:stats,2:alt}};
const render = () => context.publicEvidence(puzzle,pickMove);
const htmlRoutes = render();
assert.equal(htmlRoutes.match(/局均收支/g).length,1);
assert.equal(htmlRoutes.match(/class="pz-outcomes"/g).length,2);
assert.equal(htmlRoutes.match(/style="flex:/g).length,10);
for (const part of ["26.4%","首选 +260 (±110)","a&quot;b","胜31 / 平48 / 负21%","流局听牌率","顺位下降",
  '<span class="pz-yaku-chip cj">平和 <b>56%</b></span>',
  '<span class="pz-yaku-chip ca">立直 <b>50%</b></span>',
  '均 <span class="j">+5400</span>/<span class="a">样本少</span>',
  'title="均损 -5800/-5800">均损 <span class="j">-5800</span>/<span class="a">-5800</span>',
  '顺位上升 <b><span class="j">10%</span> / <span class="a">10%</span></b>'
]) assert.ok(htmlRoutes.includes(part),part);
assert.equal(htmlRoutes.match(/class="pz-public-metric/g).length,3);
assert.match(htmlRoutes,/<div>和牌率<\/div><strong title="首选 切南 26\.4% \/ 你选 切北 26\.4%">/);
assert.match(css,/\.pz-public-box\s*\{[^}]*grid-template-columns:\s*repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
assert.match(css,/\.pz-validation \.pz-public-box\s*\{[^}]*grid-template-columns:\s*repeat\(3,\s*minmax\(0,\s*1fr\)\)/);
assert.ok(htmlRoutes.indexOf("pz-outcome-key") < htmlRoutes.indexOf("局均收支"));
assert.ok(htmlRoutes.indexOf("放铳率") < htmlRoutes.indexOf("立直与顺位"));
assert.match(css,/\.dock-body,\s*\.dock-body :is\([^)]*#playCoach\)\s*\{[^}]*scrollbar-width:\s*none/);
const drawer = {};
const drawerKey = htmlRoutes.match(/data-key="([^"]+)" aria-expanded="false"/)[1].replaceAll("&quot;", '"');
context.toggleRolloutDrawer({getAttribute:()=>"false",setAttribute(){},dataset:{key:drawerKey},
  closest:()=>({querySelector:()=>drawer})});
assert.equal(drawer.hidden,false);
assert.match(render(),/aria-expanded="true"/);
puzzle.n_rollouts = 80;
alt.deal_ins = 9;
alt.comparison.status = "close";
assert.match(render(),/>误差内 \(±110\)<\/small>[^]*26%/);
assert.doesNotMatch(render(),/胜31|-5800\/-5800/);
alt.comparison.status = "selected_higher";
assert.match(render(),/你选 \+260/);
puzzle.analysis_status = "computing";
assert.doesNotMatch(render(),/做牌路线与结局/);

const singleResult = context.publicEvidence({...puzzle,live:true,summary_label:"本局末次决策",
  ranked:[firstMove],analysis_status:"ready",analysis:{1:stats}},firstMove);
assert.equal(singleResult.match(/class="pz-outcomes"/g).length,1);
assert.doesNotMatch(singleResult,/胜31|切北| vs /);
