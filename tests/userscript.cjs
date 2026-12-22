// Run the installed script against a fake browser, codec and loopback service.
const {test} = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const script = fs.readFileSync(require.resolve("../integrations/konten-dojo.user.js"), "utf8");
const noop = () => {};

test("the connector stays at 3.3 and displays the server's bad moves", () => {
  assert.match(script, /@version\s+3\.3\s*$/m);
  assert.match(script, /\$\{s\.bad_moves\}恶手/);
});

test("full review panel uses Satori scores and retries an expired import with the replay", async () => {
  const requests = [], opened = [];
  const seat = {seat:2, name:"玩家", overall_play:85, overall_luck:60, bad_moves:1};
  const review = {model_tag:"Satori 2.0", seats:[seat], paipu_id:"cached"};
  const rep = {uuid:"demo", head:{startTime:1234}};
  const window = {fetch:noop, XMLHttpRequest:class {}, WebSocket:class {}, open:url=>opened.push(url)};
  // Expose the installed connector before mounting its shadow DOM.
  const context = vm.createContext({
    window, console, TextEncoder, btoa, setTimeout:noop, requestAnimationFrame:noop,
    GM_xmlhttpRequest({url,data,onload}) {
      const payload = JSON.parse(data);
      requests.push([new URL(url).pathname,payload]);
      const result = url.endsWith("/review_all_seats") ? review : {url:"http://127.0.0.1:8765/?import_job=demo"};
      onload({status:payload.paipu_id ? 404 : 200,responseText:JSON.stringify(result)});
    },
  });
  vm.runInContext(script.slice(0,script.indexOf("  ensureMounted();")) +
    "globalThis.api = {state,requestDojoAllSeats,renderScoreTable,renderLuck,renderActionPill,sendToDojo};})();",context);
  const api = context.api;
  await api.requestDojoAllSeats(rep);
  assert.match(api.renderActionPill(126, "立直"), /立直切9索/);
  assert.match(api.renderActionPill(135, "立直"), /立直切赤5筒/);
  assert.match(api.renderActionPill(45, "跳过"), />过</);
  const rec = api.state.aiScores.get(rep.uuid);
  assert.equal(rec.error,null);
  assert.match(api.renderScoreTable(rep,rec), /操作分[^]*运气分[^]*玩家[^]*1恶手/);
  assert.equal(api.renderLuck({overall_luck:null}, true), "—");
  assert.match(api.renderLuck({overall_luck:60, overall_luck_tag:"平常"}, true), /60[^]*平常/);
  for (const [score,color] of [[80,"#fde047"],[79,"#4ade80"],[62,"#4ade80"],[61,"#cbd5e1"],
                               [39,"#cbd5e1"],[38,"#fb923c"],[21,"#fb923c"],[20,"#f87171"]]) {
    for (const overall of [true,false]) {
      const html = api.renderLuck({overall_luck:score,luck_score:score,luck_summary:["里宝×2","<一发>"]},overall);
      assert.ok(html.includes(color) && html.includes("里宝×2") && html.includes("&lt;一发&gt;"));
    }
  }
  for (const mode of ["puzzle","play","mistakes"]) {
    await api.sendToDojo(rep,rec.data,seat,mode,[{round_idx:1,ev_idx:12}]);
    const [[path,cached],[retry,full]] = requests.slice(-2);
    assert.equal(path,"/api/majsoul_import_job");
    assert.equal(retry,path);
    assert.equal(cached.paipu_id,"cached");
    assert.equal(full.mode,mode);
    assert.equal(full.pov_seat,2);
    assert.equal(full.model_tag,"Satori 2.0");
    assert.deepEqual(JSON.parse(Buffer.from(full.content_b64,"base64")),rep);
    assert.equal(opened.pop(),"http://127.0.0.1:8765/?import_job=demo");
  }
  review.model_tag = "Satori 1.0";
  await api.requestDojoAllSeats(rep);
  assert.match(api.state.aiScores.get(rep.uuid).error,/Satori 2\.0/);
});
