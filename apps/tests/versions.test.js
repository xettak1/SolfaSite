// Run with: node --test apps/tests/versions.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const Versions = require("../web/versions.js");

const song = (bars, more = {}) => ({
  doh: "C", beats: 4, beat_type: 4, pickup: 0, tempo: 90, voices: ["S"], own_words: [],
  bars: bars.map((bar) => (typeof bar === "string" ? { cells: { S: bar.split(" ") }, words: [], marks: [] } : bar)), ...more,
});
const told = (a, b) => Versions.bars(a, b).map((row) => `${row.kind} ${row.before ?? "-"}>${row.after ?? "-"}${row.what.length ? ` ${row.what}` : ""}`);

test("a bar put in or taken out does not make the bars after it look changed", () => {
  const a = song(["d d d d", "r r r r", "m m m m"]), b = song(["d d d d", "f f f f", "r r r r", "m m m m"]);
  assert.deepEqual(told(a, b), ["same 0>0", "added ->1", "same 1>2", "same 2>3"]);
  assert.deepEqual(told(b, a), ["same 0>0", "removed 1>-", "same 2>1", "same 3>2"]);
});

test("bars that come again are matched with the fewest changes, either way round", () => {
  const a = song(["d r m f", "s f m r", "d r m f", "d - - -"]), b = song(["d r m s", "l f m r", "d r m f", "t t", "d - - -"]);
  assert.deepEqual(told(a, b), ["changed 0>0 soprano notes", "changed 1>1 soprano notes", "same 2>2", "added ->3", "same 3>4"]);
  assert.deepEqual(told(b, a), ["changed 0>0 soprano notes", "changed 1>1 soprano notes", "same 2>2", "removed 3>-", "same 4>3"]);
});

test("a changed bar says what changed in it", () => {
  const bar = (S, words, marks = []) => ({ cells: { S: S.split(" ") }, words: [words], marks });
  const a = song([bar("d r", "A-men"), "m m"]), b = song([bar("d f", "A-men", [{ kind: "dynamic", value: "p", pulse: 0, voice: null }]), "m m"]);
  assert.deepEqual(told(a, b), ["changed 0>0 soprano notes,markings", "same 1>1"]);
});

test("a new key changes the bars it reaches; blank pulses and missing lists change nothing", () => {
  const a = song(["d", "r", "m"]), b = song(["d   ", "r", "m"]);
  b.bars[0] = { cells: { S: ["d", "", ""] }, words: [""], part_words: {}, marks: [] };
  assert.deepEqual(told(a, b), ["same 0>0", "same 1>1", "same 2>2"]);
  b.bars[1].doh = "G";
  assert.deepEqual(told(a, b), ["same 0>0", "changed 1>1 key", "changed 2>2 key"]);
});

test("the song's own settings are compared by name", () => {
  const a = { song: song(["d"]), title: "Glory", credits: { composer: null } }, b = { song: song(["d"], { doh: "F", tempo: 72 }), title: "Glory be", credits: { composer: "Ama" } };
  assert.deepEqual(Versions.whole(a, b), [["Title", "Glory", "Glory be"], ["Composer", "", "Ama"], ["Doh", "C", "F"], ["Beats a minute", "90", "72"]]);
  assert.deepEqual(Versions.whole(a, a), []);
});

test("songs of 300 bars are compared quickly", () => {
  const many = (shift) => song(Array.from({ length: 300 }, (_, n) => `${"drmfslt"[(n + shift) % 7]} ${"drmfslt"[n % 5]}`));
  const start = performance.now();
  assert.ok(Versions.bars(many(0), many(1)).length >= 300);
  assert.ok(performance.now() - start < 1000);
});
