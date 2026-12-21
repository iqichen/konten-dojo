// Run with node tests/mahjong_terms.cjs. The browser script needs no DOM.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = {};
const file = path.join(__dirname, "../frontend/js/mahjong_terms.js");
vm.runInNewContext(fs.readFileSync(file, "utf8"), context, {filename: file});
const {puzzleTerms, puzzleTermMeaning} = context;
const names = text => Array.from(puzzleTerms(text), entry => entry.term);

// Use the wording of decision_tip.py and listening_tip.py.
assert.deepEqual(names("这手顺子多，适合留门清，往立直平和做。"), ["平和", "立直", "门清"]);
assert.deepEqual(names("切三筒进张多。切六万拆坎张，三筒、六筒都能配成雀头。"),
  ["雀头", "坎张", "进张"]);
assert.deepEqual(names("切五筒听三六万，默听通常没役。想荣和就立直，想留退路就先默听。"),
  ["默听", "立直", "役"]);
assert.deepEqual(names("切五筒听三六万，想荣和可考虑立直补役。改切四万后，你打过的九万虽已见尽，仍会造成振听，连六万也不能荣和。"),
  ["振听", "见尽", "立直"]);
assert.deepEqual(names("有了白这组役牌，其他搭子就可以吃碰抢速度。"), ["役牌", "鸣牌", "搭子"]);
assert.deepEqual(names("手里已经有四对，可以往七对子做。"), ["七对子"]);
assert.deepEqual(names("手里已经有四对，对子里还有宝牌，可以往七对子做。"), ["七对子", "宝牌", "对子"]);
assert.deepEqual(names("现物三索能防上家的立直，仍须防对家。").sort(), ["现物", "立直"].sort());
assert.deepEqual(names("三色同顺也叫三色。"), ["三色同顺"]);
assert.deepEqual(names("三色同刻"), ["三色同刻"]);
assert.deepEqual(names("切三万拆嵌张，留下两面。"), ["坎张", "两面"]);
assert.deepEqual(names("开门后可以吃碰。"), ["鸣牌"]);
assert.deepEqual(names("清一色 混一色 断幺九 七对子 三色同顺").length, 3);

for (const key of ["向听", "进张", "听牌", "宝牌", "一向听", "现物", "顺子", "字牌", "断幺九", "对对和", "一气通贯", "荣和", "自摸"]) {
  const meaning = puzzleTermMeaning(key);
  assert.ok(meaning && meaning.length <= 42, key);
  assert.equal(puzzleTerms(key)[0].meaning, meaning, key);
}
assert.match(puzzleTermMeaning("平和"), /门清.*顺子.*雀头.*两面/);
assert.match(puzzleTermMeaning("振听"), /三万或六万都不能和.*自摸/);
assert.match(puzzleTermMeaning("宝牌"), /光有宝牌不能和/);
assert.equal(puzzleTermMeaning(" 三色 "), puzzleTermMeaning("三色同顺"));
for (const value of ["", "对家", "toString", "__proto__", null, undefined, ["立直"], 12]) {
  assert.deepEqual(names(value), []);
  assert.equal(puzzleTermMeaning(value), "");
}
console.log("mahjong_terms ok");
