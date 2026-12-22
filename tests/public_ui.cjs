const testOrigin = process.env.DOJO_TEST_ORIGIN || "http://127.0.0.1:18765";
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");

async function run(browser) {
  const page = await browser.newPage({viewport:{width:1280,height:720}});
  const errors = [], requests = [];
  page.on("pageerror", e => errors.push(e.message));
  page.on("request", r => {
    const path = new URL(r.url()).pathname;
    if (r.method() === "POST" && path.startsWith("/api/puzzle_") &&
        !/^\/api\/puzzle_(public_rollout|select_action|cancel_analysis|explain_diff|explain_call)$/.test(path)) {
      errors.push("Unexpected puzzle request " + path);
    }
    if (r.url().endsWith("/api/puzzle_public_rollout")) requests.push(r.postDataJSON());
  });
  const card = page.locator(".pz-diff-card");
  const box = card.locator(".pz-comparison");
  const deep = page.locator("#pzDeepBtn");
  const done = n => page.waitForFunction(n => pzData.n_rollouts === n &&
    pzData.analysis_status === "ready", n, {timeout:300000});
  // Keep the real puzzle IDs and rollout service, restricting the sample to discards.
  await page.route("**/api/puzzle", route => route.continue({
    postData:JSON.stringify({...route.request().postDataJSON(), stage:"shape_value", num_choices:4})
  }));
  const generated = () => page.waitForFunction(() => pzData?.puzzle_id && !pzLoading && !pzRevealed);
  await page.goto(testOrigin + "/?level=gold&stage=shape_value");
  await generated();
  await done(80);
  const [id,first] = await page.evaluate(() => [pzData.puzzle_id,pzData.ranked[0]]);
  assert.deepEqual(requests, [{puzzle_id:id,n:80}]);
  assert.deepEqual(await page.evaluate(()=>Object.keys(pzData.analysis)), [String(first.action_idx)]);
  await page.keyboard.press(first.letter);
  assert.match(await box.innerText(), /80盘模拟/);
  assert.equal(await box.locator(".pz-outcomes").count(),1);
  assert.match(await box.innerText(),/局均收支[^]*和牌率[^]*放铳率[^]*听牌率/);
  const risks = await page.evaluate(() => pzData.ranked.slice(0,4).map(o => o.p_deal_in_now));
  assert.equal(await card.locator(".pz-cut-risk").count(),
    Math.max(...risks) - Math.min(...risks) >= .02 - Number.EPSILON ? risks.length : 0);
  assert.equal(await card.locator(".pz-comparison > .pz-radar + .pz-public-box").count(),1);
  await page.evaluate(() => {
    Object.assign(pzData.ranked[2], {mjai_type:"reach", attribution_available:false});
  });
  await card.locator(".pz-score-row").nth(2).click();
  assert.equal(await card.locator(".pz-radar").count(),0);
  assert(await box.locator(".pz-public-box").evaluate(el => el.offsetWidth === el.parentElement.clientWidth));
  await card.locator(".pz-score-row").nth(1).click();
  assert.equal(await card.locator(".pz-radar").count(),1);
  assert.equal(await deep.innerText(),"500盘");
  assert.equal(await box.locator(".pz-public-head #pzDeepBtn").count(),1);
  await deep.click();
  await done(500);
  assert.deepEqual(requests[1], {puzzle_id:id,n:500});
  assert.deepEqual(await page.evaluate(()=>Object.keys(pzData.analysis)), [String(first.action_idx)]);
  await page.click("#genPuzzleBtn");
  await generated();
  const [next,other] = await page.evaluate(() => [pzData.puzzle_id,
    pzData.ranked.find(o => puzzleGrade(o) !== "ok")]);
  assert(other, "need a distinct alternative");
  await page.keyboard.press(other.letter);
  await done(80);
  assert.match(await box.innerText(), /80盘模拟/);
  assert.equal(await box.locator(".pz-outcomes").count(),2);
  assert.match(await box.innerText(), /局均收支[^]* vs [^]*和牌率[^]*放铳率[^]*听牌率/);
  assert.match(await box.getAttribute("aria-label"), /你选/);
  assert.equal(await card.locator("details").count(),0);
  await deep.click();
  await done(500);
  assert.deepEqual(requests[3], {puzzle_id:next,n:500,other_idx:other.action_idx});
  assert.match(await box.innerText(),/500盘精算/);
  assert(await box.evaluate(el => el.scrollWidth <= el.clientWidth+1));
  await page.locator("#prevPzBtn").click();
  assert.match(await box.innerText(), /500盘精算/);
  assert.equal(requests.length,4);
  assert.deepEqual(errors,[]);
  console.log("PASS public 80 and 500, single and paired results, history and request targets");
}

(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err=>{console.error(err); process.exitCode=1;});
