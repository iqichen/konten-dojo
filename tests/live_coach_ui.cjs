const testOrigin = process.env.DOJO_TEST_ORIGIN || "http://127.0.0.1:18765";
// Only the HTML shell and static assets come from the local server. All game
// states (including the initial /api/state) and every action are mocked here.
const assert = require("node:assert/strict");
const {chromium} = require("playwright-core");
const sample = require("./fixtures/scores/paired-eight.json");
const origin = testOrigin;

const hand = "2m 2m 5m 6m 8m 4p 5pr 9s E N N P C 1s".split(" ");
const start = {
  model_tag: "satori-3.0",
  game_mode: "4p-red-half", difficulties: ["saint", "saint", "saint"],
  names: ["自家", "下家", "对家", "上家"], seat_winds: ["东","南","西","北"],
  round_label: "东1局", honba: 0, kyotaku: 0, oya: 0, live_left: 69,
  scores: [25000,25000,25000,25000], dora_markers: ["1m"], dora_tiles: ["2m"],
  riichi_declared: [false,false,false,false], human_hand: hand, has_drawn_gap: true,
  opp_hand_counts: [14,13,13,13], melds: [[],[],[],[]], discards: [[],[],[],[]],
  turn: 1, legal_actions: hand.map((tile, idx) => ({kind:"discard", tile, idx})),
  shanten: 4, waits: [], wait_counts: [], ukeire_map: {}, at_furiten: false,
  waiting_for_bots: false, can_undo: false, game_over: null,
  pending_round_summary: null, last_decision: null,
};
const move = (pai, label, score, mjai_type = "dahai") =>
  ({pai, label, score, mjai_type, consumed: [], action_idx:score === 100 ? 1 : 2,
    action_id:({none:680,pon:611})[mjai_type] ?? ({"1s":362,"2m":20,"9s":520})[pai],
    radar_v:3, teaching_axes:{speed:55,shape:45,win:62,value:60,safety:70,control:50},
    conditional_loss:4900, opponents:["shimocha","toimen","kamicha"].map(relative=>({relative,deal_in_prob:.004})),
    relative_pt:Math.log(score / 100)*.85/17.76328491467708,
    attack:{total_win_prob:.31,expected_win_points:5200},shanten:1,ukeire:11,avg_tenpai_waits:5.1,
    q:Math.log(score / 100) * .85, p_deal_in_now:mjai_type==="dahai" ? .012 : null});
const bad = {
  puzzle_id:"live:bad", turn: 1, grade: "bad", defensive_ok: true, agreed: false, topic: "手牌路线", dora: ["2m"],
  pick: move("2m", "切二万", 0.25), other: move("1s", "切一索", 100),
  text: "切一索能保住这对宝牌。", plan: "保留门清立直的机会。",
  diagram: {kind: "shape", title: "保留对子", rows: [
    {label: "保留", cut: "1s", groups: [["2m","2m"]], note: "对子"},
  ]},
};
const pass = {
  turn: 1, grade: "ok", agreed: false, topic: "鸣牌取舍", dora: ["2m","1s"],
  pick: move(null, "过", 94, "none"), other: move("N", "碰北", 100, "pon"),
  text: "过了还能保留门清。", plan: "", diagram: null,
};
const final = {
  turn: 2, grade: "mid", agreed: false, topic: "手牌路线", dora: ["2m"],
  pick: move("9s", "切九索", 61), other: move("1s", "切一索", 100),
  text: "两种切法都能保住对子。", plan: "这里也可以先打一索。", diagram: null,
};
const justPlayed = {
  ...start, last_decision: bad, can_undo: true, waiting_for_bots: true, legal_actions: [],
  human_hand: hand.slice(1), has_drawn_gap: false, discards: [[{pai:"2m"}],[],[],[]],
};
const botDiscard = {
  ...justPlayed, live_left: 68, last_actor: 1, last_tile: "3s",
  discards: [[{pai:"2m"}],[{pai:"3s"}],[],[]],
  // A later dora reveal must not change the old decision's tile highlights.
  dora_markers: ["1m","9s"], dora_tiles: ["2m","1s"],
};
const humanCall = {
  ...botDiscard, waiting_for_bots: false, last_actor: 2, last_tile: "N",
  discards: [[{pai:"2m"}],[{pai:"3s"}],[{pai:"N"}],[]],
  legal_actions: [{kind:"pon", tile:"N", idx:27}, {kind:"pass", idx:28}],
  hint: {available:true, top:[{label:"本巡尚未选择", mjai:{type:"pon", pai:"N"}}]},
};
const nextTurn = {
  ...humanCall, turn: 2, last_decision: pass, legal_actions:[{kind:"discard", tile:"9s", idx:6}],
  human_hand: [...humanCall.human_hand,"5s"], has_drawn_gap: true, hint: null,
};
const agreed = {
  ...bad, grade: "ok", defensive_ok: false, agreed: true, pick: bad.other, other: {...bad.pick, score:31},
};
const accepted = {
  ...start, turn: 2, last_decision: agreed, can_undo: true, live_left: 65,
  human_hand: [...hand.slice(0,-1),"5s"], legal_actions:[{kind:"discard", tile:"9s", idx:7}],
  discards: [[{pai:"1s"}],[{pai:"3s"}],[{pai:"2p"}],[{pai:"3p"}]],
};
const settlement = {
  // The selected lesson precedes the last decision.
  ...accepted, legal_actions: [], last_decision: null,
  pending_round_summary: {
    round_label: start.round_label, is_ryukyoku: true, scores: start.scores, deltas: [0,0,0,0],
    ratings: {play_scores: [80,70,89,91], match_rates: [60,62,78,83], luck_scores: [42,48,61,68],
      luck_tags: ["","","",""], lesson: {...bad, summary_label:"本局一课 · 第1巡", actual:bad.pick, best:bad.other}},
    final_decision: final,
  },
};

async function run(browser) {
  const page = await browser.newPage({viewport:{width:1440,height:900}, serviceWorkers:"block"});
  page.setDefaultTimeout(8000);
  const errors = [], calls = [], replies = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("dialog", async d => { errors.push(d.message()); await d.dismiss(); });
  // Intercept first, then navigate. No unknown endpoint or non-GET can continue.
  await page.route("**/*", async route => {
    const req = route.request(), url = new URL(req.url()), path = url.pathname;
    if (url.origin === origin && req.method() === "GET") {
      if (path === "/" || path.startsWith("/static/")) return route.continue();
      if (path === "/favicon.ico") return route.fulfill({status:204});
      if (path === "/api/state") return route.fulfill({json:start});
      if (path === "/api/health") return route.fulfill({json:{model_tag:start.model_tag}});
    }
    if (url.origin === origin && path === "/api/puzzle/prefetch" && req.method() === "POST") {
      assert.match(url.searchParams.get("enabled"), /^(true|false)$/);
      return route.fulfill({json:{ok:true}});
    }
    if (url.origin === origin && path === "/api/puzzle" && req.method() === "POST") {
      const board = await page.evaluate(data => _boardFromImportedJson(data), sample);
      return route.fulfill({json:{board, model_tag:start.model_tag, mode:"single", stage:sample.stage_key,
        options:sample.satori_options, ranked:sample.satori_options, turn:sample.round.turn}});
    }
    if (url.origin === origin && req.method() === "POST" && replies[0]?.path === path) {
      const {response, arrived} = replies.shift();
      calls.push([path, req.postDataJSON()?.action_idx]);
      arrived();
      return route.fulfill({json:await response});
    }
    errors.push("unexpected request " + req.method() + " " + path);
    return route.abort();
  });
  function mock(path, state, hold = false) {
    let release, arrived;
    const response = new Promise(resolve => { release = () => resolve(state); });
    const requested = new Promise(resolve => { arrived = resolve; });
    replies.push({path, response, arrived});
    if (!hold) release();
    const wait = () => Promise.race([requested, new Promise((_, reject) => {
      const timer = setTimeout(() => reject(new Error("missing mock request " + path)), 8000);
      requested.then(() => clearTimeout(timer));
    })]);
    return {release, wait};
  }

  const coach = page.locator("#playCoach");
  const bar = page.locator("#actionBar");
  const undo = page.locator("#undoPlayBtn");
  const two = page.locator('#humanHand .tile.playable[data-tile-key="2m"]').first();
  async function empty() {
    await coach.waitFor({state:"hidden"});
    assert.equal(await coach.textContent(), "");
    assert.equal(await bar.locator(".coach-inline").count(), 0);
    assert.equal(await page.locator("#humanHand .hint-pick").count(), 0);
  }
  async function visible(d, grade) {
    const ok = d.grade === "ok";
    await coach.getByText(ok ? d.pick.label : d.text, {exact:false}).first().waitFor();
    const text = await coach.innerText();
    assert(text.includes(grade) && text.includes(d.pick.label) && (ok || text.includes(d.other.label)), text);
    assert(!text.includes("本巡尚未选择"));
    assert.equal(await coach.locator("[data-hand-tiles]").count(), 0);
    assert.equal(await coach.locator(".pz-score-row").count(), ok ? 1 : 2);
    assert.equal(await coach.locator(".pz-score-head b").innerText(), "satori-3.0 推荐度");
    assert(await coach.locator(".pz-diff-card").evaluate(el =>
      getComputedStyle(el).borderLeftWidth === "0px" && el.querySelector(".pz-scores").clientWidth === el.clientWidth));
    assert.equal(await coach.locator(".pz-comparison").count(), 1);
    assert.equal(await coach.locator(".pz-public-metric").count(),4);
    assert.equal(await coach.locator("#playDeepBtn").count(), ok ? 0 : 1);
    const overflow = await coach.evaluate(root => [root, ...root.querySelectorAll(
      ".pz-score-row,.pz-diagram-row"
    )].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.id || el.className));
    assert.deepEqual(overflow, []);
  }

  await page.goto(origin + "/");
  await page.waitForFunction(() => gState && activeTab === "play" && !pzLoading);
  await page.evaluate(() => setBotSpeed(200));
  assert.equal(await page.locator('[data-mode="play"].active').count(), 1);
  await two.waitFor();
  await empty();

  const submitted = mock("/api/action", justPlayed, true);
  const firstBot = mock("/api/step_bot", botDiscard, true);
  const secondBot = mock("/api/step_bot", humanCall, true);
  await two.click();
  await submitted.wait();
  await empty();
  submitted.release();
  await visible(bad, "恶手");
  assert.match(await bar.innerText(), /恶手.*切二万.*防守合理/);
  assert.match(await coach.innerText(), /防守合理/);
  assert.equal(await coach.locator(".pz-hand-diagram").count(), 1);
  const old = await coach.innerHTML();
  await firstBot.wait();
  firstBot.release();
  await secondBot.wait();
  assert.equal(await coach.innerHTML(), old);
  assert.equal(await coach.locator('.tile.dora[data-tile-key="1s"]').count(), 0);
  secondBot.release();
  await bar.getByText("碰 北").waitFor();
  assert.equal(await bar.locator(".coach-inline").count(), 0);
  assert.doesNotMatch(await coach.innerText(), /碰北|切五索/);
  assert.equal(await coach.innerHTML(), old);
  await page.setViewportSize({width:980,height:720});
  await visible(bad, "恶手");
  console.log("PASS submit, bot turns, snapshot dora, current call remains ungraded");

  mock("/api/action", nextTurn);
  await bar.getByText("跳过", {exact:false}).click();
  await visible(pass, "妙手");
  assert.match(await coach.innerText(), /两手都好/);
  assert.equal(await coach.locator(".pz-hand-diagram").count(), 0);
  assert.equal(await page.locator("#humanHand .hint-pick").count(), 0);
  assert.doesNotMatch(await coach.innerText(), /五索|九索|切二万/);
  mock("/api/undo", humanCall);
  await undo.click();
  await visible(bad, "恶手");
  mock("/api/undo", start);
  await undo.click();
  await two.waitFor();
  await empty();
  console.log("PASS compact call review, undo restores previous decision then clears");

  mock("/api/action", accepted);
  await page.locator('#humanHand .tile.playable[data-tile-key="1s"]').click();
  await visible(agreed, "妙手");
  assert.match(await coach.innerText(), /选对了|同选/);
  assert.doesNotMatch(await coach.innerText(), /两手都好/);
  mock("/api/action", settlement);
  await page.locator('#humanHand .tile.playable[data-tile-key="9s"]').click();
  const modal = page.locator("#summaryModal.show");
  const recap = modal.locator(".round-lesson");
  await recap.waitFor();
  const detail = await recap.innerText();
  for (const part of ["本局一课", "实打", "建议", bad.pick.label, bad.other.label, bad.text, bad.plan, "31.0%", "1.2%", " pt"]) assert(detail.includes(part), detail);
  assert.doesNotMatch(detail, /切九索|碰北|两种切法/);
  mock("/api/next_round", {...start, round_label:"东2局"});
  await modal.locator(".round-footer .primary").click();
  await modal.waitFor({state:"hidden"});
  await page.locator("#roundTitle").getByText("东2局").waitFor();
  await empty();
  assert.deepEqual(calls.filter(([p]) => p === "/api/action").map(([,idx]) => idx), [0,28,13,7]);
  assert.equal(replies.length, 0);
  assert.deepEqual(errors, []);
  console.log("PASS settlement prefers the selected lesson, new round clears, all game APIs mocked");
}

(async () => {
  const browser = await chromium.launch({channel:"chrome", headless:true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
