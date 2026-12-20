// Run with: node --test apps/tests/bars.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const Harmony = require("../web/harmony.js");
const Bars = require("../web/bars.js");

const song = (bars, more = {}) => ({
  doh: "C", beats: 4, beat_type: 4, pickup: 0, tempo: 90, voices: ["S", "A"], own_words: [],
  bars: bars.map(([S, more_] ) => ({ ...Bars.empty(), doh: null, time: null, cells: { S: S.split(" ") }, ...more_ })), ...more,
});
const look = (s) => s.bars.map((bar, n) => `${bar.cells.S?.join("") || ""} ${Harmony.dohAt(s, n)} ${Harmony.timeAt(s, n).join("/")}`);
const mixed = () => song([["d d d d"], ["r r r", { doh: "G", time: "3/4" }], ["m m m"], ["f f f f", { doh: "C", time: "4/4" }]]);

test("pasted bars keep their key and time, and so do the bars around them", () => {
  const s = mixed(), was = look(s);
  Bars.paste(s, Bars.copy(s, 1, 2), 4);
  assert.deepEqual(look(s), [...was, was[1], was[2]]);
  Bars.paste(s, Bars.copy(s, 0, 0), 2);
  assert.deepEqual(look(s), [was[0], was[1], was[0], was[2], was[3], was[1], was[2]]);
});

test("taking out the bar where the key and time change leaves the others as they were", () => {
  const s = mixed(), was = look(s);
  Bars.remove(s, 1, 1);
  assert.deepEqual(look(s), [was[0], was[2], was[3]]);
  Bars.remove(s, 0, 0);
  assert.deepEqual(look(s), [was[2], was[3]]);
  assert.deepEqual([s.doh, s.beats, s.bars[0].doh, s.bars[0].time], ["G", 3, null, null]);
  Bars.remove(s, 0, 1);
  assert.equal(s.bars.length, 1);
  assert.deepEqual(s.bars[0].cells, {});
});

test("pasting over bars replaces them, and may go past the end", () => {
  const s = mixed(), was = look(s);
  Bars.paste(s, Bars.copy(s, 0, 1), 3, 2);
  assert.deepEqual(look(s), [was[0], was[1], was[2], was[0], was[1]]);
});

test("a copy leaves repeats and D.C. behind; bars that were cut take them along", () => {
  const marks = [{ kind: "dynamic", value: "f", pulse: 0, voice: null }, { kind: "jump", value: "dacapo", pulse: 3, voice: null }];
  const s = song([["d d d d", { repeat_end: true, ending: 1, marks }]]);
  const [copied] = Bars.copy(s, 0, 0).bars, [cut] = Bars.copy(s, 0, 0, true).bars;
  assert.deepEqual([copied.repeat_end, copied.ending, copied.marks.map((m) => m.value)], [false, null, ["f"]]);
  assert.deepEqual([cut.repeat_end, cut.ending, cut.marks.length], [true, 1, 2]);
  copied.cells.S[0] = "x";
  assert.equal(s.bars[0].cells.S[0], "d");
});

test("a pickup bar is pasted as the end of a full bar, and taken out with its short length", () => {
  const s = song([["s", { marks: [{ kind: "dynamic", value: "p", pulse: 0, voice: null }] }], ["d r m f"]], { pickup: 1 });
  const [bar] = Bars.copy(s, 0, 0).bars;
  assert.deepEqual([bar.cells.S, bar.marks[0].pulse], [["", "", "", "s"], 3]);
  Bars.remove(s, 0, 0);
  assert.deepEqual([s.pickup, look(s)], [0, ["drmf C 4/4"]]);
});

test("a voice's own words come along to another song", () => {
  const from = song([["d d d d", { part_words: { A: ["la la"] } }]], { own_words: ["A"] }), to = song([["d d d d"]], { doh: "F" });
  Bars.paste(to, Bars.copy(from, 0, 0), 1);
  assert.deepEqual([to.own_words, to.doh, to.bars[1].doh], [["A"], "F", "C"]);
});

test("a copied bar has no place on the uploaded sheet; a cut one keeps it", () => {
  const sheet = [{ page: 1, left: 0.1, top: 0.1, right: 0.2, bottom: 0.2 }];
  const s = { doh: "C", beats: 4, beat_type: 4, pickup: 0, bars: [{ ...Bars.empty(), sheet }] };
  assert.deepEqual(Bars.copy(s, 0, 0).bars[0].sheet, []);
  assert.deepEqual(Bars.copy(s, 0, 0, true).bars[0].sheet, sheet);
});
