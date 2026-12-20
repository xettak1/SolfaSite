// Run with: node --test apps/tests/transpose.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const Harmony = require("../web/harmony.js");
const Transpose = require("../web/transpose.js");

const song = (bars, more = {}) => ({
  doh: "C", beats: 4, beat_type: 4, pickup: 0, voices: ["S", "A", "T", "B"],
  bars: bars.map(({ doh = null, ...cells }) => ({ doh, cells: Object.fromEntries(Object.entries(cells).map(([v, line]) => [v, line.split(":").map((c) => c.trim())])) })), ...more,
});
const pitches = (s, from = 0, to = s.bars.length - 1) => s.bars.slice(from, to + 1).flatMap((bar, k) => Object.entries(bar.cells)
  .flatMap(([voice, cells]) => cells.flatMap((cell) => Harmony.slots(cell).map((slot) => [slot.at, Harmony.pitchOf(s, voice, slot.text, from + k)]))));
const up = (list, by) => list.map(([at, pitch]) => [at, pitch === null ? null : pitch + by]);
const HARD = song([
  { S: "(d':t).l,s:d,r.m,f:-", A: "s,.fe:d.,r:(m,(r:d)", T: "d'.t,l:ta:-.s:", B: "d,:s,,.d:d,,r:(d.r)" },
  { doh: "Ab", S: "m:-.r:de':", B: "l,:d,.,t,:ra:ma" },
]);

test("every key and way moves every sound exactly as far, and leaves the rhythm alone", () => {
  for (let by = -12; by <= 12; by += 1) assert.deepEqual(pitches(Transpose.transpose(HARD, by)), up(pitches(HARD), by), `by ${by}`);
});

test("there and back again gives the song as it was", () => {
  for (let by = -11; by <= 11; by += 1) {
    assert.deepEqual(Transpose.transpose(Transpose.transpose(HARD, by), -by, { doh: "C" }), HARD, `by ${by}`);
  }
});

test("notes keep their names; only a doh that wraps round needs octave marks", () => {
  const s = song([{ S: "d:m:s:d'" }]);
  assert.deepEqual(Transpose.transpose(s, 2).bars[0].cells.S, ["d", "m", "s", "d'"]);
  assert.deepEqual(Transpose.transpose(s, -1).bars[0].cells.S, ["d,", "m,", "s,", "d"]);
  assert.equal(Transpose.transpose(s, -1).doh, "B");
});

test("a low mark put before a quarter step does not swallow it", () => {
  assert.equal(Transpose.remark("d,r", -1), "d,,r,");
  assert.equal(Transpose.remark("d,,r,", 1), "d,r");
  assert.equal(Transpose.remark("(d,)", 1), "(d)");
  assert.equal(Transpose.remark("d.(r,)", 1), "d'.(r)");
  assert.equal(Transpose.remark("dx.-", 1), "dx.-");
});

test("keys get their simplest name, and F# or Gb as chosen", () => {
  const s = song([{ S: "d:d:d:d" }, { doh: "G", S: "d:d:d:d" }]);
  const names = (x) => [x.doh, x.bars[1].doh];
  assert.deepEqual(names(Transpose.transpose(s, 1)), ["Db", "Ab"]);
  assert.deepEqual(names(Transpose.transpose(s, 6, { doh: "Gb" })), ["Gb", "Db"]);
  assert.deepEqual(names(Transpose.transpose(s, 6, { doh: "F#" })), ["F#", "Db"]);
  assert.equal(Transpose.signature("Eb"), "3 flats");
  assert.equal(Transpose.signature("G"), "1 sharp");
});

test("some bars move and the song then goes back to its key", () => {
  const s = song([{ S: "d:r:m:f" }, { S: "d:r:m:f" }, { S: "d:r:m:f" }]);
  const moved = Transpose.transpose(s, 2, { from: 1, to: 1 });
  assert.deepEqual([moved.doh, ...moved.bars.map((b) => b.doh)], ["C", null, "D", "C"]);
  assert.deepEqual(pitches(moved, 1, 1), up(pitches(s, 1, 1), 2));
  assert.deepEqual(pitches(moved, 2, 2), pitches(s, 2, 2));
  assert.deepEqual(Transpose.transpose(moved, -2, { from: 1, to: 1 }), s);
  const first = Transpose.transpose(s, -3, { from: 0, to: 0 });
  assert.deepEqual([first.doh, ...first.bars.map((b) => b.doh)], ["A", null, "C", null]);
});

test("the first bar may set its own key", () => {
  const s = song([{ doh: "F", S: "d:r:m:f" }, { S: "d:r:m:f" }]);
  const moved = Transpose.transpose(s, 2, { doh: "G" });
  assert.equal(Harmony.dohAt(moved, 1), "G");
  assert.deepEqual(pitches(moved), up(pitches(s), 2));
});

test("notes above A5 for soprano and below E2 for bass are found by bar", () => {
  const s = song([{ S: "l':s:m:d", B: "m,:d:d:d" }, { S: "d:d:d:d", B: "d:d:d:d" }]);
  const far = (x) => Transpose.reach(x).map((r) => [r.voice, r.tooLow, r.tooHigh]);
  assert.deepEqual(far(s), [["S", [], []], ["A", [], []], ["T", [], []], ["B", [], []]]);
  assert.deepEqual(far(Transpose.transpose(s, 1))[0], ["S", [], [0]]);
  assert.deepEqual(far(Transpose.transpose(s, -1))[3], ["B", [0], []]);
  assert.equal(Transpose.reach(s)[1].low, null);
  assert.equal(Transpose.pitchName(81, "C"), "A5");
  assert.equal(Transpose.pitchName(70, "F"), "B♭4");
});

test("chord hints follow a key set at a bar, and read slurred notes", () => {
  const plain = song([{ S: "d:d:d:d" }, { S: "m", B: "d" }]), keyed = song([{ S: "d:d:d:d" }, { doh: "F", S: "(m", B: "d" }]);
  const notes = (s) => Harmony.suggest(s, 1, "A", 0).notes[0].tones;
  assert.equal(notes(keyed), notes(plain));
  assert.equal(Harmony.sounding(keyed, "S", 1, 0), 69);
});

test("the near way round", () => {
  assert.equal(Transpose.nearest("C", "B"), -1);
  assert.equal(Transpose.nearest("C", "F#"), 6);
  assert.equal(Transpose.nearest("Bb", "C"), 2);
});

test("a time set at a bar holds on, and gives each bar its pulses", () => {
  const s = song([{ S: "d:d:d:d" }, { S: "d:r:m:t'" }, { S: "d:d:d" }, { S: "d:d:d:d:d:d" }], { pickup: 1 });
  s.bars[1].time = "3/4";
  s.bars[3].time = "6/8";
  assert.deepEqual([0, 1, 2, 3].map((n) => Harmony.pulses(s, n)), [1, 3, 3, 6]);
  assert.deepEqual(Harmony.timeAt(s, 2), [3, 4]);
  assert.equal(Transpose.reach(s)[0].high, 64);  // the fourth pulse is past the end of a 3/4 bar
  assert.equal(Transpose.transpose(s, 2).bars[3].time, "6/8");
});
