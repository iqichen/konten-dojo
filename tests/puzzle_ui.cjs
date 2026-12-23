const testOrigin = process.env.DOJO_TEST_ORIGIN || "http://127.0.0.1:18765";
// Run against an isolated local test server.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 1280, height: 720}});
  const errors = [];
  page.on("pageerror", err => errors.push(err.message));
  page.on("request", request => {
    if (request.url().endsWith("/api/puzzle_explain_diff")) {
      const payload = request.postDataJSON();
      if (/hidden_hands|ron_tiles|analysis|replay|wall|stage/.test(JSON.stringify(payload))) errors.push("non-public input");
    }
  });
  const card = page.locator(".pz-diff-card");
  const bar = card.locator(".pz-diff-bar");
  const compact = async () => {
    assert.equal(await card.locator("details:not(.pz-model-detail)").count(),0);
    assert.equal(await page.locator("#pzAnswerPanel .hint-item:visible").count(), 0);
    assert.doesNotMatch(await card.innerText(), /盘推演| Q |同摸|下一巡|待牌见尽 \d/);
    assert((await bar.locator(".pz-diff-bar-txt").innerText()).length < 100);
    const rows = bar.locator(".pz-choice");
    const options = await page.evaluate(() => puzzleDisplayList(pzData, getPickedOptionObj()));
    assert.equal(await rows.count(), options.length);
    assert.deepEqual(await rows.locator(".pz-score-weight strong").allTextContents(), options.map(x => x.rel_prob + "%"));
    const grades = await page.evaluate(() => puzzleDisplayList(pzData, getPickedOptionObj())
      .map(o => puzzleGradeLabel(puzzleGrade(o))));
    assert.deepEqual(await rows.locator(".pz-score-grade").allTextContents(), grades);
    const picked = rows.filter({hasText:/同选|你选/});
    assert.equal(await picked.count(), 1);
    assert(await page.locator("#pzCardTitle").isHidden());
    assert.equal(await bar.locator(".pz-score-head b").innerText(), await page.evaluate(()=>pzData.model_tag+" 推荐度"));
    assert(await card.evaluate(el => [el, el.closest(".side-card"), el.querySelector(".pz-diff-bar")]
      .every(node => getComputedStyle(node).borderLeftWidth === "0px" && getComputedStyle(node).paddingLeft === "0px")));
    assert(await rows.evaluateAll(items => items.every(row => row.scrollWidth <= row.clientWidth+1)));
    await checkWidth();
  };
  const next = page.locator("#genPuzzleBtn");
  const ready = () => page.waitForFunction(() => !pzLoading && pzData && !pzRevealed);
  const answered = () => page.waitForFunction(() => {
    const el = document.querySelector(".pz-diff-card");
    return el && !el.textContent.includes("正在核对");
  });
  const checkWidth = async () => assert(await card.evaluate(el => el.scrollWidth <= el.clientWidth + 1));
  await page.goto(testOrigin + "/");
  await ready();
  if (await page.locator("#pzStageSel").inputValue() !== "speed_value") {
    await page.click('[aria-controls="pzStageSelMenu"]');
    await page.click('#pzStageSelMenu button[value="speed_value"]');
    await ready();
  }
  const first = await page.evaluate(() => pzData.ranked[0].letter);
  assert.equal(await page.locator(".pz-scores").count(), 0);
  await page.locator(".pz-card").filter({has: page.getByText(first, {exact: true})}).click();
  await answered();
  assert.match(await bar.innerText(), /同选/);
  await compact();
  assert.equal(await bar.locator(".pz-score-row").nth(1).getAttribute("aria-pressed"),"true");
  const stableText = () => bar.locator(".pz-scores,.pz-diff-bar-txt,.pz-hand-diagram,.pz-radar").allInnerTexts();
  const original = await stableText();
  await page.locator("#pzRevealBtn").click();
  assert.deepEqual(await stableText(), original);
  await next.click();
  await ready();
  await page.locator("#prevPzBtn").click();
  await answered();
  assert.deepEqual(await stableText(), original);
  console.log("PASS same choice, hidden toggle, next and back");

  await page.locator("#jsonFileInput").setInputFiles("tests/fixtures/scores/discard-6m-vs-3p.json");
  await ready();
  await page.keyboard.press("D");
  await answered();
  await compact();
  assert.equal(await bar.locator(".pz-ai-theme").innerText(), "· 牌效推进");
  assert.deepEqual(await bar.locator(".pz-ai-tag.warn").allTextContents(), ["代价","风险"]);
  assert.equal(await bar.locator(".pz-score-shape").first().innerText(), "1向听·15枚");
  assert.deepEqual(await bar.locator(".pz-score-action small").allTextContents(), ["A","D","C","B"]);
  assert.deepEqual(await bar.locator(".pz-score-weight strong").allTextContents(), ["40.8%","24.2%","18.2%","16.8%"]);
  assert.match(await bar.innerText(), /六万.*三筒、六筒.*雀头/);
  assert.equal(await bar.locator(".pz-scores ~ .pz-diff-bar-txt ~ .pz-hand-diagram ~ .pz-comparison").count(),1);
  const radar = card.locator(".pz-radar");
  assert.deepEqual(await radar.locator("text").evaluateAll(nodes=>nodes.map(n=>n.lastChild.textContent)),["速","形","势","守","番"]);
  const risks = bar.locator(".pz-score-row .pz-cut-risk");
  assert.equal(await radar.locator(".pz-cut-risk").count(),0);
  assert.deepEqual(await risks.allTextContents(), ["即铳 0.9%","即铳 4.4%","即铳 0.5%","即铳 3.9%"]);
  const shapes = radar.locator("polygon");
  assert.equal(await shapes.count(),2);
  const points = () => shapes.evaluateAll(els=>els.map(e=>e.getAttribute("points")));
  const before = await points();
  await bar.locator(".pz-score-row").nth(2).click();
  const after = await points();
  assert.deepEqual(await risks.allTextContents(), ["即铳 0.9%","即铳 4.4%","即铳 0.5%","即铳 3.9%"]);
  assert.equal(after[0],before[0]);
  assert.notEqual(after[1],before[1]);
  assert.equal(await page.locator("#pzDeepBtn").count(),0);
  await checkWidth();
  console.log("PASS saved Satori 2.0 demo and score components");

  await page.evaluate(data => applyImportedJson(data,"puzzle"), require("./fixtures/scores/riichi-pressure.json"));
  await ready();
  await page.keyboard.press("B");
  await answered();
  await compact();
  assert.equal(await bar.locator(".pz-ai-kicker").getAttribute("data-topic"), "AI解析");
  assert.match(await bar.innerText(), /七对子/);
  assert.equal(await bar.locator(".pz-hand-diagram").count(), 0);
  assert.match(await bar.innerText(), /三索能防上家/);
  assert.equal(await bar.locator(".pz-ai-theme").innerText(),"· 迂回兜牌");
  assert.match(await bar.locator(".pz-ai-lead").innerText(), /现物三索能防上家立直.*保住两向听/);
  assert.doesNotMatch(await bar.locator(".pz-diff-bar-txt").innerText(), /预计即铳率/);
  await checkWidth();

  await page.evaluate(data => applyImportedJson(data,"puzzle"), require("./fixtures/scores/exhausted-wait.json"));
  await ready();
  await page.keyboard.press("B");
  await answered();
  await compact();
  assert.match(await bar.innerText(), /九万.*见尽.*连六万也不能荣和/);
  assert.match(await bar.innerText(), /立直补役/);
  assert.equal(await card.locator("select").count(), 0);
  await checkWidth();
  console.log("PASS exhausted wait and riichi");

  const fixture = await page.evaluate(p => {
    p.model = SATORI_MODEL_TAG;
    delete p.replay;
    delete p.hidden_hands;
    delete p.round.reach_offsets;
    p.round.dora_markers = ["C"];
    p.round.dora_tiles = ["P"];
    p.self.hand = "1m 2m 3m 4m 5m 6m 7p 8p 9p 2s 3s 6s E".split(" ");
    p.self.drawn_tile = "E";
    p.players.forEach(s => Object.assign(s, {discards: [], melds: [], riichi: false}));
    p.satori_options = ["2s", "3s"].map((pai, i) => ({
      action_idx: 19+i, action_id:(19+i)*20,
      pai, label: "切 " + pai, letter: i ? "B" : "A", mjai_type: "dahai",
      q: i ? 0.45 : 0.5, rel_prob: i ? 48.5 : 51.5,
    }));
    p.user_choice = null;
    return p;
  }, require("./fixtures/scores/exhausted-wait.json"));
  const restore = async p => {
    await page.evaluate(data => applyImportedJson(data, "puzzle"), p);
    await page.locator(".pz-card").nth(1).click();
    await answered();
  };
  await restore(fixture);
  assert.deepEqual(await bar.locator(".pz-score-grade").allTextContents(), ["妙手", "妙手"]);
  assert.equal(await radar.count(),0);
  assert.equal(await page.locator("#pzDeepBtn").count(),0);
  await checkWidth();
  await restore({...fixture, players: undefined, satori_options: fixture.satori_options.map(o => ({...o, rel_prob: undefined}))});
  assert.deepEqual(await bar.locator(".pz-score-weight strong").allTextContents(), ["51.5%", "48.5%"]);
  assert.match(await bar.innerText(), /存档缺少/);
  console.log("PASS import, no samples, incomplete save");

  const reach = structuredClone(fixture);
  reach.self.hand[9] = "4s";
  reach.satori_options[0] = {...reach.satori_options[0], action_idx:120, action_id:404, p_deal_in_now:.031, label: "立直·切 三索", mjai_type:"reach", pai:"3s"};
  await restore(reach);
  assert.equal(await bar.locator(".pz-cut-risk").first().innerText(),"即铳 3.1%");
  assert.match(await bar.locator(".pz-choice").first().innerText(), /立直/);
  assert.match(await bar.innerText(), /默听.*无役/);
  await checkWidth();
  console.log("PASS riichi vs dama");

  await page.click('[aria-controls="pzChoiceSelMenu"]');
  await page.click('#pzChoiceSelMenu button[value="0"]');
  await ready();
  const outside = await page.evaluate(() => pzData.all_legal.find(o =>
    o.mjai_type === "dahai" && puzzleGrade(o) !== "ok" && !pzData.ranked.some(x => x.action_id === o.action_id)));
  assert(outside, "expected a non-winning discard outside top four");
  await page.locator(`#pzHumanHand [onclick="answerFreeAction(${outside.action_id})"]`).first().click();
  await answered();
  await compact();
  const payload = await page.evaluate(() => buildCurrentExportPayload().payload);
  assert.equal(payload.user_choice.label, outside.label);
  const count = await page.evaluate(() => pzData.ranked.length + 1);
  assert.equal(payload.user_choice.letter, String.fromCharCode(64 + count));
  assert.equal(payload.schema, "konten-dojo-v3");
  assert.equal(payload.model, "satori-3.0");
  assert.equal(payload.satori_options.length, count);
  assert.equal(await bar.locator(".pz-choice").count(), count);
  const risksShown = payload.satori_options.filter(o => ["dahai","reach"].includes(o.mjai_type))
    .map(o => o.p_deal_in_now).filter(Number.isFinite);
  assert.equal(await bar.locator(".pz-cut-risk").count(),
    risksShown.length);
  assert.match(await bar.locator(".pz-choice").last().innerText(), /你选/);
  await checkWidth();
  assert(await page.evaluate(()=>!pzData.analysis && !pzData.n_rollouts));
  const started = page.waitForResponse(r => r.url().endsWith("/api/puzzle_public_rollout") &&
    r.request().postDataJSON().n === 500);
  await page.locator("#pzDeepBtn").click();
  const response = await started;
  assert(response.ok());
  assert.equal(response.request().postDataJSON().other_id, outside.action_id);
  const {job_id} = await response.json();
  if (process.env.DOJO_FULL) {
    await page.waitForFunction(() => pzData.n_rollouts === 500, null, {timeout: 900000});
    const an = await page.evaluate(idx => pzData.analysis[idx], outside.action_id);
    assert.equal(an.sampling_revision, 2);
    assert.equal(an.paired_n, 500);
    assert(an.comparison.detail.includes(String(an.paired_n)));
    console.log("PASS deep analysis", an.paired_n, an.comparison.status);
  } else {
    const cancelled = page.waitForRequest(r => r.url().endsWith("/api/puzzle_cancel_analysis")
      && r.postDataJSON().job_id === job_id);
    await page.locator("#pzDeepBtn.running").click();
    await cancelled;
    assert.equal(await page.locator("#pzDeepBtn").innerText(), "500盘");
    console.log("PASS deep cancellation");
  }
  assert.deepEqual(errors, []);
  console.log("PASS free discard, export, no console errors");
}

(async () => {
  const browser = await chromium.launch({channel: "chrome", headless: true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
