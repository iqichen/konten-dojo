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
    pzData.analysis_status === "ready", n, {timeout:900000});
  // Keep the real puzzle IDs and rollout service, restricting the sample to discards.
  await page.route("**/api/puzzle", route => route.continue({
    postData:JSON.stringify({...route.request().postDataJSON(), stage:"speed_value", num_choices:4})
  }));
  const generated = () => page.waitForFunction(() => pzData?.puzzle_id && !pzLoading && !pzRevealed);
  await page.goto(testOrigin + "/?level=gold&stage=speed_value");
  await generated();

  const [id,first] = await page.evaluate(() => [pzData.puzzle_id,pzData.ranked[0]]);
  assert.deepEqual(requests, []);
  const second = await page.evaluate(()=>pzData.ranked[1].action_id);
  await page.keyboard.press(first.letter);
  assert.deepEqual(requests, []);
  assert.equal(await box.locator(".pz-outcomes").count(),2);
  assert.equal(await box.locator(".pz-public-metric").count(),4);
  assert.match(await box.innerText(),/攻防净差[^]*和牌率[^]*即铳率[^]*向听数/);
  assert.equal(await box.locator(".pz-points .pz-outcomes i").count(),10);
  assert.equal(await box.locator(".pz-points .pz-outcome-key").count(),0);
  assert.equal(await box.locator(".pz-points .pz-outcomes").first().evaluate(n => n.offsetHeight),5);
  const bars = await box.locator(".pz-points .pz-route").evaluateAll(rows => rows.map(row => {
    const name = row.querySelector("b").getBoundingClientRect();
    const bar = row.querySelector(".pz-outcomes").getBoundingClientRect();
    return [bar.left,bar.width,Math.abs(name.top + name.height/2 - bar.top - bar.height/2)];
  }));
  assert.deepEqual(bars[0].slice(0,2),bars[1].slice(0,2));
  assert.ok(bars.every(([,width,offset]) => width > 0 && offset < 1));
  const legend = box.locator(".pz-points > .pz-points-legend:last-child span");
  assert.deepEqual(await legend.allTextContents(),["立直·高","立直·速","默听","副露·高","副露·速"]);
  assert.ok(await legend.evaluateAll(items => items.every(item => {
    const dot = item.querySelector("i");
    const band = item.closest(".pz-points").querySelector(".pz-outcomes i."+dot.className);
    return item.offsetTop === items[0].offsetTop && dot.offsetWidth === 7 && dot.offsetHeight === 7 &&
      getComputedStyle(dot).backgroundColor === getComputedStyle(band).backgroundColor;
  })));
  for (const route of await box.locator(".pz-points .pz-route").all()) {
    assert.equal(await route.locator(".pz-outcomes").textContent().then(t => t.trim()),"");
    assert.deepEqual(await route.locator(".pz-outcomes i").evaluateAll(nodes =>
      nodes.map(n => getComputedStyle(n).backgroundColor)),
      ["rgb(239, 100, 97)", "rgb(244, 162, 97)", "rgb(226, 192, 107)", "rgb(78, 168, 222)", "rgb(100, 223, 223)"]);
    assert.equal((await route.textContent()).trim(),await route.locator("b").textContent());
    assert.ok(await route.locator(".pz-outcomes").evaluate(n => n.title === n.getAttribute("aria-label")));
  }
  for (const label of await box.locator(".pz-points .pz-outcomes").evaluateAll(nodes => nodes.map(n => n.title)))
    assert.match(label,/立直·高打.*立直·速和.*默听和.*副露·高打.*副露·速攻/);
  assert.doesNotMatch(await box.innerText(),/80盘|AI 预估/);
  const risks = await page.evaluate(() => pzData.ranked.slice(0,4).map(o => o.p_deal_in_now));
  assert.equal(await card.locator(".pz-cut-risk").count(),
    risks.filter(Number.isFinite).length);
  assert.equal(await card.locator(".pz-comparison > .pz-radar + .pz-public-box").count(),1);
  assert.deepEqual(await card.locator(".pz-radar text").evaluateAll(nodes=>nodes.map(n=>n.lastChild.textContent)),[..."速和番防避形"]);
  await card.locator(".pz-score-row").nth(1).click();
  assert.equal(await card.locator(".pz-radar").count(),1);
  assert.equal(await deep.innerText(),"开始推演");
  assert.equal(await box.locator(".pz-validation #pzDeepBtn").count(),1);
  await deep.click();
  await done(500);
  assert.equal(await box.locator(".pz-validation .pz-public-metric").count(),3);
  assert.equal(await box.locator(".pz-points + .pz-validation .pz-outcomes").count(),2);
  assert.deepEqual(requests[0], {puzzle_id:id,n:500,other_id:second});
  assert.deepEqual(await page.evaluate(()=>Object.keys(pzData.analysis).sort()), [String(first.action_id), String(second)].sort());
  await page.click("#genPuzzleBtn");
  await generated();
  const [next,other] = await page.evaluate(() => [pzData.puzzle_id,
    pzData.ranked.find(o => puzzleGrade(o) !== "ok")]);
  assert(other, "need a distinct alternative");
  await page.keyboard.press(other.letter);
  assert.equal(requests.length,1);
  assert.equal(await box.locator(".pz-outcomes").count(),2);
  assert.match(await box.getAttribute("aria-label"), /你选/);
  assert.equal(await card.locator("details").count(),0);
  await deep.click();
  await done(500);
  assert.deepEqual(requests[1], {puzzle_id:next,n:500,other_id:other.action_id});
  assert.match(await box.innerText(),/500盘推演 · 做牌路线与结局/);
  assert(await box.evaluate(el => el.scrollWidth <= el.clientWidth+1));
  await page.locator("#prevPzBtn").click();
  assert.match(await box.innerText(), /500盘推演 · 做牌路线与结局/);
  assert.equal(requests.length,2);
  assert.deepEqual(errors,[]);
  console.log("PASS native Outcome and manual 500, single and paired results, history and request targets");
}

(async()=>{
  const browser=await chromium.launch({channel:"chrome",headless:true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err=>{console.error(err); process.exitCode=1;});
