const testOrigin = process.env.DOJO_TEST_ORIGIN || "http://127.0.0.1:18765";
// Run on the local test service with Playwright Core and Chrome installed.
const {chromium} = require("playwright-core");
const assert = require("node:assert/strict");

const syntheticLesson = require("./synthetic_lesson.js");

async function run(browser) {
  const page = await browser.newPage({viewport:{width:980,height:720}});
  const url = testOrigin + "/";
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  let explanations = 0;
  page.on("request", req => {
    if (req.url().includes("/api/puzzle_explain_")) explanations++;
    if (req.url().includes("/api/puzzle_explain_") &&
      /hidden_hands|ron_tiles|analysis|replay|wall|stage|rel_prob|raw_prob/.test(req.postData()))
      errors.push("unexpected information in explanation");
  });
  const ready = level => page.waitForFunction(v => pzData?.level === v && !pzRevealed && !pzLoading, level);
  const answered = () => page.waitForFunction(() => {
    const el = document.querySelector(".pz-ai-lead");
    return pzRevealed && el && !el.textContent.includes("正在核对");
  });
  const stats = () => page.evaluate(() => [[...recentGrades], pzBestPick, puzzleGrade(getPickedOptionObj())]);
  const trigger = id => page.locator(`[aria-controls="${id}Menu"]`);
  async function choose(id, value) {
    await trigger(id).click();
    await page.locator(`#${id}Menu button[value="${value}"]`).click();
    assert.equal(await page.inputValue("#" + id), value);
  }
  const inView = () => page.evaluate(() =>
    [...document.querySelectorAll("#subPuzzle, .pz-stats-pill,.pz-glossary,.pz-comparison,.pz-public-box,.pz-score-weight,.pz-diff-card,.pz-diagram-row")]
      .filter(el => el.scrollWidth > el.clientWidth+1).map(el => el.className));

  const open = name => page.evaluate(data => applyImportedJson(data,"puzzle"),
    syntheticLesson(name));
  await page.goto(url + "?level=guided&stage=early");
  await ready("silver");
  assert.equal(await trigger("pzStageSel").textContent(), "牌理手筋");
  assert.equal(await trigger("pzLevelSel").textContent(), "银");
  assert.equal(await page.locator(".pz-scores,.pz-hand-diagram").count(), 0);
  await open("three-suits");
  assert.equal(await page.inputValue("#pzChoiceSel"), "2");
  await page.keyboard.press("A");
  await answered();
  assert.equal(await page.locator(".pz-score-shape").getByText("1向听·16枚").count(), 2);
  assert.equal(await page.locator('.pz-ghost .tile[data-tile-key="4s"]').count(), 1);
  assert.match(await page.locator(".pz-diff-bar-txt").innerText(), /四索[^]*三色同顺/);
  assert.deepEqual(await inView(), []);
  await open("discard-6m-vs-3p");
  await open("paired-eight");
  await page.keyboard.press("D");
  await answered();
  assert.deepEqual(await stats(), [[],"D","ok"]);
  assert.equal(await page.locator(".pz-score-row.ok").count(), 2);
  assert.equal(await page.locator(".pz-score-row.mine .pz-score-grade").innerText(), "妙手");
  assert.equal(await page.locator("#pzAnswerPanel .pz-score-head b").innerText(), "satori-3.0 推荐度");
  assert.match(await page.locator(".pz-diff-bar-txt").innerText(), /七八九万[^]*雀头/);
  assert.deepEqual(await inView(), []);
  const diagram = page.locator(".pz-diagram-groups").last();
  const highlighted = page.locator("#pzHumanHand .pz-hand-match");
  await diagram.hover();
  assert.equal(await highlighted.count(), 4);
  await diagram.click();
  await page.mouse.move(1,1);
  await page.evaluate(() => renderPuzzleAnswer());
  assert(await diagram.evaluate(el => document.activeElement === el));
  assert.equal(await diagram.getAttribute("aria-pressed"), "true");
  assert.deepEqual((await highlighted.evaluateAll(els => els.map(el => el.dataset.tileKey))).sort(), ["7m","8m","8m","9m"]);
  await page.keyboard.press("Escape");
  assert.equal(await highlighted.count(), 0);
  await page.click('[data-term="向听"]');
  assert.match(await page.locator(".pz-glossary .pz-meaning").innerText(), /差一步/);
  await page.click("#prevPzBtn");
  assert.equal(await page.evaluate(() => pzData.ranked[0].pai), "6m");
  await page.click("#genPuzzleBtn");
  await answered();
  assert.equal(await page.locator('[data-term="向听"]').getAttribute("aria-pressed"), "true");
  console.log("PASS silver imports, unranked second choice, pin, Escape, terms, history");

  await page.goto(url + "?level=challenge");
  await ready("jade");
  await open("paired-eight");
  await page.keyboard.press("D");
  await answered();
  const before = await stats();
  const selected = page.locator('[data-compare][aria-pressed="true"]');
  assert.equal(await selected.getAttribute("data-compare"),"560");
  const count = explanations;
  await page.locator('[data-compare="300"]').click();
  assert.equal(await selected.getAttribute("data-compare"),"300");
  assert.match(await page.locator(".pz-score-row.mine").innerText(), /切南/);
  assert.match(await page.locator(".pz-score-row").nth(2).innerText(), /对照/);
  assert.deepEqual(await stats(), before);
  assert.equal(await page.evaluate(() => buildCurrentExportPayload().payload.user_choice.letter), "D");
  await page.locator('[data-compare="560"]').press("Enter");
  assert.equal(explanations,count);
  await answered();
  assert.match(await page.locator(".pz-diff-bar-txt").innerText(), /七八九万[^]*雀头/);
  assert.deepEqual(await inView(), []);
  console.log("PASS jade comparisons preserve grade, pick and export");

  await page.setViewportSize({width:1280,height:720});
  await trigger("pzLevelSel").click();
  await trigger("pzChoiceSel").click();
  assert.equal(await page.locator(".tb-menu:visible").count(), 1);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator(".tb-menu:visible").count(), 0);
  assert.deepEqual(await page.locator("#pzLevelSelMenu button").allTextContents(), ["银之间","金之间","玉之间","王座之间"]);
  await choose("pzLevelSel","silver");
  await ready("silver");
  await choose("pzStageSel","efficiency");
  await ready("silver");
  assert.equal(await page.locator(".pz-lesson-goal").count(), 1);
  assert.equal(await page.locator(".pz-scores").count(), 0);
  assert.equal(await page.evaluate(() => pzData.stage), "efficiency");
  await page.keyboard.press(await page.evaluate(() => pzData.ranked[0].letter));
  await answered();
  assert.equal(await page.locator(".pz-glossary").count(), 1);
  assert.equal(await page.locator(".pz-compare-select").count(), 0);
  await choose("pzLevelSel","jade");
  await ready("jade");
  assert.equal(await trigger("pzStageSel").textContent(), "牌理手筋");
  assert.deepEqual(await page.locator("#pzStageSelMenu button").allTextContents(), ["综合演练","牌理手筋","速攻打点","副露抉择","立直决断","押引攻防","弃和避铳","终局顺位"]);
  await page.keyboard.press(await page.evaluate(() => pzData.ranked[1].letter));
  await answered();
  const original = await stats();
  await page.locator("[data-compare]").last().click();
  const saved = await selected.getAttribute("data-compare");
  await answered();
  assert.deepEqual(await stats(), original);
  assert.equal(original[0].length, 2);
  await page.click("#prevPzBtn");
  assert.equal(await trigger("pzLevelSel").textContent(), "银");
  assert.equal(await trigger("pzStageSel").textContent(), "牌理手筋");
  await page.click("#genPuzzleBtn");
  assert.equal(await page.locator("#pzLevelSel").inputValue(), "jade");
  assert.equal(await selected.getAttribute("data-compare"), saved);
  await choose("pzLevelSel","gold");
  await ready("gold");
  assert.equal(await page.locator(".pz-lesson-goal").count(), 1);
  console.log("PASS generated levels, pick and grade persistence, no extra stats");
  await choose("pzStageSel","call");
  await page.waitForFunction(() => !pzLoading && pzData?.stage === "call" && !pzRevealed);
  assert.equal(await page.inputValue("#pzChoiceSel"), "2");
  await page.evaluate(() => { pzData.is_counter_intuitive = true; renderPuzzle(); });
  assert.equal(await page.locator(".pz-counter-badge").count(), 0);
  const option = page.locator(".pz-call-option").first();
  assert([3,4].includes(await option.locator(".tile").count()));
  await option.click();
  await answered();
  assert.equal(await page.locator(".pz-counter-badge").innerText(), "反直觉");
  assert.equal(await page.locator('.pz-hand-diagram[data-kind="call"] .pz-diagram-row').count(), 2);
  assert.doesNotMatch(await page.locator(".pz-diff-bar-txt").innerText(), /暂时只有|未能核对|没能还原/);
  assert.deepEqual(await inView(), []);
  assert(await page.evaluate(() => !pzData.analysis && !pzData.n_rollouts));
  assert.equal(await page.locator(".pz-public-metric").count(),4);
  await choose("pzChoiceSel","0");
  await page.waitForFunction(() => !pzLoading && pzData?.mode === "free" && pzData.stage === "call");
  assert.equal(await page.locator("#pzOptions .pz-card").count(), 0);
  const actions = page.locator("#pzActionBar [onclick*='answerFreeAction']");
  assert(await actions.count() >= 2);
  await actions.first().click();
  await answered();
  console.log("PASS call tiles, instant Outcome comparison");
  assert.deepEqual(errors, []);
}

(async () => {
  const browser = await chromium.launch({channel:"chrome",headless:true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
