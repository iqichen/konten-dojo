const testOrigin = process.env.DOJO_TEST_ORIGIN || "http://127.0.0.1:18765";
// Exercise saved imports and a synthetic near-tie against the local server.
const assert = require("node:assert/strict");
const {chromium} = require("playwright-core");

const grades = {
  ok: "妙手", mid: "本手", bad: "恶手",
};

const syntheticLesson = require("./synthetic_lesson.js");

async function run(browser) {
  const page = await browser.newPage({viewport: {width: 1280, height: 720}});
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const panel = page.locator("#pzAnswerPanel");
  const options = panel.locator(".pz-score-row.pz-choice");
  const diagram = panel.locator(".pz-hand-diagram");
  const diagramRows = diagram.locator(".pz-diagram-row");
  const title = page.locator("#pzCardTitle");

  await page.goto(testOrigin + "/");
  await page.locator('[data-mode="puzzle"]').click();
  await page.waitForFunction(() => pzData && !pzLoading);
  async function open(name) {
    await page.evaluate(data => applyImportedJson(data, "puzzle"), syntheticLesson(name));
  }

  async function checkLayout() {
    // Both desktop and compact widths must show the scores, including the bars.
    // The panel may scroll vertically. Do not assume a specific row height.
    const overflow = await panel.evaluate(root => [root, ...root.querySelectorAll(
      ".pz-diff-card,.pz-comparison,.pz-public-box,.pz-score-weight,.pz-score-row,.pz-hand-diagram,.pz-diagram-row"
    )].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.className || el.id));
    assert.deepEqual(overflow, [], "horizontal overflow");
    if (await diagram.count()) assert(await diagram.locator("img").evaluateAll(tiles => tiles.length > 0 &&
      tiles.every(tile => tile.getBoundingClientRect().width > 0)), "missing tile faces");
    const widths = await options.evaluateAll(rows => rows.map(row => {
      const track = row.querySelector(".pz-score-track");
      const action = row.querySelector(".pz-score-action").getBoundingClientRect();
      const weight = row.querySelector("strong").getBoundingClientRect();
      const bar = track.getBoundingClientRect();
      return {
        height: bar.height,
        rightAligned: bar.left >= action.right && bar.top >= weight.bottom,
        row: row.getBoundingClientRect().width,
        track: track.getBoundingClientRect().width,
        fill: track.firstElementChild.getBoundingClientRect().width,
      };
    }));
    const weights = (await options.locator(".pz-score-weight strong").allTextContents()).map(parseFloat);
    for (const [i, {row, track, fill, height, rightAligned}] of widths.entries()) {
      assert.equal(height,4);
      assert(rightAligned, "track must sit below the weight and right of the action");
      assert(track > 0 && track + 1 >= row / 2, `short track in row ${i + 1}: ${track} of ${row}`);
      const expected = track * weights[i] / weights[0];
      assert(Math.abs(fill - expected) <= 2, `row ${i + 1} fill ${fill} should be ${expected}`);
    }
  }

  async function answer(letter, expected, withDiagram = true) {
    assert.equal(await options.count(), 0);
    assert.equal(await diagram.count(), 0);
    assert(await title.isVisible());
    const ranked = await page.evaluate(() => pzData.ranked.map(({letter, rel_prob, relative_pt}) => ({letter, rel_prob, relative_pt})));
    await page.keyboard.press(letter);
    if (withDiagram) {
      await diagramRows.first().waitFor();
      await page.waitForFunction(() => {
        const images = [...document.querySelectorAll(".pz-hand-diagram img")];
        return images.length && images.every(img => img.complete && img.naturalWidth > 0);
      });
    } else {
      await panel.getByText(/三索能防上家/).first().waitFor();
      assert.equal(await diagram.count(), 0);
    }
    assert(await title.isHidden());
    assert.equal(await panel.locator(".mine .pz-score-grade").innerText(), grades[expected]);
    assert.equal(await panel.locator(".pz-score-head b").innerText(), "satori-3.0 推荐度");
    assert.doesNotMatch(await panel.innerText(), /ΔQ|与首选一致/);
    assert.equal(await options.count(), ranked.length);
    assert.equal(await panel.locator(".pz-choice.mine").count(), 1);
    assert.equal(await panel.locator("details").count(),0);
    for (const [i, item] of ranked.entries()) {
      const row = options.nth(i);
      const loss = Math.max(0, -item.relative_pt);
      const grade = loss <= .014 ? "ok" : loss >= .070 ? "bad" : "mid";
      const classes = await row.evaluate(el => Array.from(el.classList));
      assert(classes.includes(grade), item.letter + " has the wrong grade style");
      assert.equal(classes.includes("mine"), item.letter === letter);
      assert.equal(await row.locator(".pz-score-grade").innerText(), grades[grade]);
      assert.equal(await row.locator(".pz-score-weight strong").innerText(), item.rel_prob + "%");
    }
    const columns = () => panel.locator(".pz-comparison").evaluate(el =>
      el.childElementCount ? getComputedStyle(el).gridTemplateColumns.split(" ").length : 0);
    const hasRadar = await page.evaluate(() => pzData.ranked.every(o => o.teaching_axes));
    assert.equal(await columns(),hasRadar ? 2 : 0);
    await checkLayout();
    await page.setViewportSize({width: 980, height: 720});
    assert.equal(await columns(),hasRadar ? 2 : 0);
    assert.equal((await page.locator(".right-dock").boundingBox()).width,340);
    await checkLayout();
    await panel.evaluate(el => el.style.width = "260px");
    assert.equal(await columns(),hasRadar ? 1 : 0);
    await checkLayout();
    await panel.evaluate(el => el.style.removeProperty("width"));
    await page.setViewportSize({width: 1280, height: 720});
  }

  const tiles = async locator => locator.locator("img").evaluateAll(images => images.map(img => img.alt));
  await open("riichi-pressure");
  await answer("B", "mid", false);
  assert.match(await panel.innerText(), /七对子/);
  console.log("PASS pressure without an unrelated hand diagram, mid-grade feedback");

  await open("discard-6m-vs-3p");
  await answer("A", "ok");
  assert.equal(await diagramRows.count(), 2);
  assert.deepEqual((await tiles(diagram.locator(".pz-ghost"))).sort(), ["3p", "6p"]);
  for (const row of await diagramRows.all()) {
    const real = await row.locator("img").evaluateAll(imgs =>
      imgs.filter(img => !img.closest(".pz-ghost")).map(img => img.alt));
    assert.deepEqual(real.sort(), ["1p", "2p", "3p", "3p", "4p", "5pr", "6p"]);
  }
  console.log("PASS first choice, two possible pairs and their missing tiles");

  // A lower recommendation weight can still be an equally correct decision.
  await page.evaluate(async () => {
    const sample = buildCurrentExportPayload().payload;
    sample.user_choice = null;
    sample.satori_options = sample.satori_options.slice(0, 2).map((o, i) => ({
      action_idx: o.action_idx, action_id:o.action_id,
      label: o.label, pai: o.pai, mjai_type: o.mjai_type, letter: i ? "B" : "A",
      relative_pt:i ? -.003 : 0, q: i ? 0.45 : 0.5, rel_prob: i ? 48.5 : 51.5,
    }));
    await applyImportedJson(sample, "puzzle");
  });
  await answer("B", "ok");
  assert.deepEqual(await options.locator(".pz-score-grade").allTextContents(), ["妙手", "妙手"]);
  assert.equal(await panel.locator(".pz-choice.mine.ok").count(), 1);
  const exported = await page.evaluate(() => buildCurrentExportPayload().payload);
  assert.equal(exported.model, "satori-3.0");
  assert(exported.user_choice.is_best && exported.satori_options.every(o=>o.is_best));
  console.log("PASS second choice marked correct in a near-tie");

  await open("exhausted-wait");
  await answer("B", "bad");
  assert.equal(await diagramRows.count(), 2);
  const risky = diagramRows.filter({has: page.locator(".pz-dead")});
  assert.deepEqual(await tiles(risky.locator(".pz-dead")), ["9m"]);
  assert((await tiles(risky)).includes("6m"));
  assert.match(await risky.innerText(), /振听/);
  assert.deepEqual(errors, []);
  console.log("PASS exhausted wait, furiten and incorrect feedback at both widths");
}

(async () => {
  const browser = await chromium.launch({channel: "chrome", headless: true});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err => { console.error(err); process.exitCode = 1; });
