const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const read = file => fs.readFileSync(path.join(__dirname, "../frontend", file), "utf8");
const app = read("js/app.js");
const play = read("js/play.js");
const puzzle = read("js/puzzle.js");

test("initial markup shows the first tab and only the play panels", () => {
  const html = read("index.html");
  assert.match(html, /id="modeSeg" data-idx="0"/);
  const buttons = [...html.matchAll(/class="mode-seg-btn( active)?" data-mode="(\w+)"[^>]*>([^<]+)/g)];
  assert.deepEqual(buttons.map(m => [!!m[1], m[2], m[3]]),
    [[true, "play", "全局"], [false, "puzzle", "何切"], [false, "paipu", "牌谱"]]);
  for (const id of ["playTableWrap", "subPlay", "playSideBody", "pzTableWrap", "subPuzzle", "puzzleSideBody"]) {
    const tag = html.match(new RegExp('<div [^>]*id="' + id + '"[^>]*>'))[0];
    assert.equal(tag.includes("display:none"), /pz|puzzle/i.test(id), id);
  }
});

async function startup(search = "", saved = {}) {
  const calls = [], nodes = {}, listeners = {};
  const noop = () => {};
  const node = id => nodes[id] ??= {
    style:{}, classList:{remove:noop}, replaceChildren:noop, querySelectorAll:()=>[],
    setAttribute(k,v) { this[k] = v; }
  };
  const ctx = vm.createContext({
    URLSearchParams, window:{location:{search}, addEventListener:noop},
    document:{hidden:false, getElementById:node, addEventListener:(k,f)=>listeners[k]=f},
    localStorage:{getItem:k=>k==="konten_dojo_pz_filters_v1" ? JSON.stringify(saved) : null, setItem:noop},
    Option:function(){}, busy:false, gState:null, pzLoading:false,
    scheduleBotStep:noop, cancelPuzzleLesson:noop, closePicker:noop, clearBotTimer:noop,
    clearOpponentCues:noop, interruptPlayEffects:noop, renderPuzzleStats:noop, stopRollout:noop,
    requestAnimationFrame:noop, rescaleAllTableStages:noop, initMajsoulImportFromUrl:async()=>false,
    loadPuzzle:()=>calls.push("/api/puzzle"), clearTimeout:noop,
    fetch:url=>{calls.push(url); return new Promise(()=>{});},
  });
  const run = source => vm.runInContext(source, ctx);
  run(play.slice(play.indexOf("let activeTab =")));
  run(play.slice(play.indexOf("let initialPlayRequest"), play.indexOf("function roundLessonCard")));
  run(puzzle.slice(0, puzzle.indexOf("let pzBestPick")));
  run(app.slice(app.indexOf("let libraryOpen"), app.indexOf("function _formatRiverCompact")));
  await run(app.slice(app.lastIndexOf("(async () => {")));
  return {calls, nodes, listeners, run};
}

test("play requests state first and warms one preferred puzzle without claiming it", async () => {
  const {calls, nodes, listeners, run} = await startup("", {stage:"call", level:"jade", num_choices:4});
  assert.equal(run("activeTab"), "play");
  assert.equal(nodes.modeSeg["data-idx"], "0");
  assert.deepEqual(calls, ["/api/state",
    "/api/puzzle/prefetch?enabled=true&first_only=true&stage=all&level=jade&num_choices=4"]);
  run("document.hidden = true");
  listeners.visibilitychange();
  assert.equal(calls.length, 2);
  run('document.hidden = false; switchTab("puzzle")');
  assert.equal(nodes.modeSeg["data-idx"], "1");
  assert.equal(calls.at(-1), "/api/puzzle");
  run('onMainModeChange("paipu")');
  assert.equal(nodes.modeSeg["data-idx"], "2");
});

test("explicit puzzle links still open the requested room", async () => {
  const {calls, run} = await startup("?level=guided&stage=early");
  assert.equal(run("activeTab"), "puzzle");
  assert.equal(run("pzLevel"), "silver");
  assert.equal(run("pzStage"), "efficiency");
  assert.deepEqual(calls, ["/api/puzzle"]);
});
