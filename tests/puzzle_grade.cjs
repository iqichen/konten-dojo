// Run with node tests/puzzle_grade.cjs. No browser, server or inference required.
"use strict";
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");

function loadUi(globals, ...extra) {
  const context = vm.createContext(globals);
  // Load the same model identity and teaching rules as the product.
  for (const filename of ["table.js", "puzzle_grade.js", ...extra]) {
    const path = join(__dirname, "..", "frontend", "js", filename);
    vm.runInContext(readFileSync(path, "utf8"), context, {filename});
  }
  return context;
}
const ui = loadUi({pzData: null});
const assess = ui.assessPuzzleChoice;
const cut = (pai, q = 0) => ({mjai_type: "dahai", pai, q});
const best = cut("7p");
const other = cut("5m", -1.5);
const river = (...tiles) => tiles.map(pai => ({pai}));
const pressure = () => ({
  riichi_declared: [false, true, false, false],
  discards: [[], river("5m"), [], []],
});
const choice = (board, move = other, first = best) => assess({board, ranked: [first, move]}, move);

test("unrounded Q loss determines the grade independently of genbutsu", () => {
  for (const [loss, grade] of [[0, "ok"], [0.20, "ok"], [0.25, "ok"], [0.2501, "mid"],
                               [1.00, "mid"], [1.2499, "mid"], [1.25, "bad"], [3, "bad"]]) {
    const move = cut("5m", -loss);
    assert.equal(choice(null, move).grade, grade);
    const result = choice(pressure(), move);
    assert.equal(result.grade, grade);
    assert.equal(result.q_loss, loss);
    assert.equal(result.defensive_ok, true);
  }
  assert.equal(choice(null, cut("5m", 1)).q_loss, 0);
});

test("multiple correct answers, independent of pool size and rounded display weights", () => {
  const options = [best, cut("4s", -0.25), cut("9p", -0.26), cut("N", -1.25)];
  ui.pzData = {ranked: options};
  assert.deepEqual(options.map(ui.puzzleGrade), ["ok", "ok", "mid", "bad"]);
  const alt = {...options[1], rel_prob: 0, q_diff: -2, is_best: false};
  assert.equal(assess({ranked: [best, alt]}, alt).grade, "ok");
  assert.equal(assess({ranked: options, mode: "free"}, alt).grade, "ok");
});

test("red and ordinary fives share safety, but the action must improve coverage", () => {
  const board = pressure();
  board.discards[1][0].called = true;
  assert.equal(choice(board, cut("5mr", -1.5)).defensive_ok, true);
  board.discards[1] = river("5mr");
  assert.equal(choice(board).defensive_ok, true);
  assert.equal(choice(board, other, cut("5mr")).defensive_ok, false);
  assert.equal(choice(board, {...other, mjai_type: "reach"}).defensive_ok, false);
  assert.equal(choice(board, other, {...best, mjai_type: "reach"}).defensive_ok, true);
  assert.equal(choice(board, other, {...best, mjai_type: "pon"}).defensive_ok, false);
});

test("third-party discards count only from the actual riichi acceptance offset", () => {
  const board = pressure();
  board.discards = [[], river("E"), river("5m", "3s"), []];
  assert.equal(choice(board).defensive_ok, false);
  board.reach_offsets = [null, [0, 1, 1, 0], null, null];
  assert.equal(choice(board).defensive_ok, false);
  assert.equal(choice(board, cut("3s", -1.5)).defensive_ok, true);
  board.discards[2].push({pai: "5mr"});
  assert.equal(choice(board).defensive_ok, true);
  for (const offset of [[0, 0, 0, 0], [0, 1, -1, 0], [0, 1, 0.5, 0], [0, 1, 0, 1], [0, 1]]) {
    board.reach_offsets[1] = offset;
    assert.equal(choice(board).defensive_ok, false);
  }
});

test("two riichi opponents require coverage of both, each with its own timeline", () => {
  const board = pressure();
  board.riichi_declared[3] = true;
  board.discards = [[], river("E"), river("5m"), river("7p")];
  board.reach_offsets = [null, [0, 1, 0, 0], null, [0, 1, 1, 1]];
  assert.equal(choice(board).defensive_ok, false); // 5m passed only the earlier declaration.
  board.discards[2].push({pai: "5m"});
  assert.equal(choice(board).defensive_ok, false); // 7p also passed the first opponent.
  board.discards[3] = river("9s");
  assert.equal(choice(board).defensive_ok, true);
  board.discards[3] = [];
  assert.equal(choice(board).defensive_ok, false);
});

test("no hidden information, rollout state or future events are read", () => {
  const state = {ranked: [best, other], board: pressure()};
  const before = assess(state, other);
  for (const obj of [state, state.board]) {
    for (const key of ["hidden_hands", "ron_tiles", "wall", "replay", "analysis", "future"]) {
      Object.defineProperty(obj, key, {get() { assert.fail("unexpected read of " + key); }});
    }
  }
  assert.deepEqual(assess(state, other), before);
});

test("satori-3.0 starts its own history and leaves the previous key untouched", () => {
  const old = "konten_dojo_pz_stats_v1";
  const keys = {[old]: JSON.stringify({total:30, correct:17, history:[{modeN:4, qLoss:0.4}]})};
  const localStorage = {getItem:key => keys[key], setItem:(key,value) => { keys[key] = value; }};
  const session = loadUi({localStorage}, "puzzle.js");
  assert.equal(vm.runInContext("recentGrades.length", session), 0);
  assert.equal(JSON.parse(keys[old]).total,30);
});

test("recent grades migrate and persist only the last ten answers", () => {
  const model_tag = "satori-3.0";
  let stored = JSON.stringify({model_tag,total: 1, correct: 0, history: [{model_tag,modeN: 4, qLoss: 0.2,grade:"mid"}]});
  const localStorage = {getItem: () => stored, setItem: (_, value) => { stored = value; }};
  const near = cut("2s", -0.1);
  const options = [best, near, cut("5m", -1.2), cut("W", -1.7)];
  const lesson = {model_tag,ranked: options, options, stage: "defense", board: pressure()};
  const session = loadUi({localStorage, lesson}, "puzzle.js");
  vm.runInContext("pzData = lesson; renderPuzzleStats = () => {};", session);
  for (const option of options.slice(1)) session.recordPuzzleAnswer(option);
  assert.deepEqual(JSON.parse(stored).history.map(r => r.grade), ["mid","ok","mid","bad"]);
  for (let i = 0; i < 8; i++) session.recordPuzzleAnswer(best);
  const saved = JSON.parse(stored);
  assert.equal(saved.model_tag, model_tag);
  assert.equal(saved.history.length, 10);
  const pill = {};
  const reloaded = loadUi({localStorage, document:{getElementById: () => pill}}, "puzzle.js");
  reloaded.renderPuzzleStats();
  assert.deepEqual([...pill.innerHTML.matchAll(/class="pz-pip (\w+)"/g)].map(m => m[1]),
    ["mid", "bad", ...Array(8).fill("ok")]);
  assert.doesNotMatch(pill.innerHTML, /▾|button/);
});

test("missing scores and incomplete public records cannot earn a defensive tag", () => {
  for (const q of [undefined, null, NaN, Infinity, -Infinity, "0"]) {
    assert.equal(choice(pressure(), other, {q}).grade, "");
    assert.equal(choice(pressure(), {q, pai:"5m", mjai_type:"dahai"}).defensive_ok, false);
    assert.equal(assess({ranked: [best]}, {q}).grade, "");
  }
  assert.equal(assess(null, other).grade, "");
  assert.equal(assess({ranked: [best]}, null).grade, "");
  assert.equal(assess({ranked: [best], board: pressure(), _missingTable: true}, other).defensive_ok, false);
  assert.equal(choice(pressure(), other, cut("7pr")).defensive_ok, false);
  for (const board of [null, {}, {...pressure(), discards: [[], null, [], []]},
    {...pressure(), discards: "abcd"}, {...pressure(), discards: [[], [null], [], []]},
    {...pressure(), discards: [[], river("5m", "0m"), [], []]},
    {...pressure(), riichi_declared: [false, true, "false", false]},
    {...pressure(), riichi_declared: [true, false, false, false]}]) {
    assert.equal(choice(board).defensive_ok, false);
  }
});

test("C uses native policy loss before Q rounding, archives retain legacy boundaries", () => {
  for (const [pt, grade] of [[0,"ok"],[-.014,"ok"],[-.014001,"mid"],[-.069999,"mid"],[-.070,"bad"]]) {
    assert.equal(ui.gradeQ(0,-2,pt).grade,grade);
    assert.equal(choice({}, {...other,relative_pt:pt}).grade,grade);
  }
  assert.equal(ui.gradeQ(0,-.25,null).grade,"ok");
  assert.equal(ui.gradeQ(0,-1.25).grade,"bad");
});

test("3.0 restores native pt thresholds from Q only when pt is absent", () => {
  for (const [loss, expected] of [[.248,"ok"], [.25,"mid"], [1.243,"mid"], [1.244,"bad"]]) {
    const move = cut("5m", -loss);
    const target = {ranked:[best,move], model_tag:"satori-3.0"};
    assert.equal(assess(target,move).grade,expected);
    assert.equal(assess(target,{...move,relative_pt:-.010}).grade,"ok");
  }
  assert.equal(ui.gradeQ(0,-.31,null,"satori-2.0").grade,"mid");
  assert.equal(ui.gradeQ(0,-1.3,null).grade,"bad");
});
