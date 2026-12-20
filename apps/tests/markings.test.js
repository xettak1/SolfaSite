// Run with: node --test apps/tests/markings.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const context = { window: {} };
vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../web/player.js"), "utf8"), context);
const { performance } = context.window.ScorePlayer;

// Bars of four quarter notes for a soprano and an alto; ``marks`` by bar number.
function score(bars, marks = {}, more = {}) {
  return { parts: ["S", "A"].map((v) => ({ part_id: v, voice_role: v })), measures: Array.from({ length: bars }, (_, b) => ({
    start_offset: String(b * 4), time_signature: { numerator: 4, denominator: 4 }, markings: marks[b] || [], ...(more[b] || {}),
    events: ["S", "A"].flatMap((v) => [0, 1, 2, 3].map((p) => ({
      kind: "note", part_id: v, onset: String(b * 4 + p), duration: "1", tie: "none", pitch: { step: "C", octave: 4, alter: 0 } }))),
  })) };
}
const words = (value, offset = "0") => ({ kind: "words", value, offset });
const dynamic = (value, offset = "0", part_id = null) => ({ kind: "dynamic", value, offset, part_id });
const voice = (played, part) => played.notes.filter((n) => n.part === part);

test("rit. slows little by little and a tempo takes the tempo up again", () => {
  const s = voice(performance(score(3, { 0: [words("rit.")], 1: [words("a tempo")] })), "S");
  const lengths = s.map((n) => n.hold);
  for (let k = 1; k < 4; k++) assert.ok(lengths[k] > lengths[k - 1], `${lengths}`);
  assert.ok(lengths[0] > 1 && lengths[3] < 1 / 0.75);
  for (const length of lengths.slice(4)) assert.ok(Math.abs(length - 1) < 1e-9);
  for (let k = 1; k < s.length; k++) assert.ok(Math.abs(s[k - 1].at + s[k - 1].hold - s[k].at) < 1e-9);
});

test("accel. quickens, and a repeat starts in the first tempo", () => {
  const s = voice(performance(score(2, { 1: [words("accel.")] }, { 1: { repeat_end: true } })), "S");
  assert.equal(s.length, 16);
  assert.ok(s[7].hold < s[4].hold && s[4].hold < 1);
  assert.ok(Math.abs(s[8].hold - 1) < 1e-9);
});

test("without tempo words nothing moves", () => {
  const played = performance(score(2));
  assert.deepEqual([...played.barStarts], [0, 4]);
  assert.ok(played.notes.every((n) => Math.abs(n.hold - 1) < 1e-9));
});

test("sfz is one loud note, fp is soft after it, and one voice's dynamic leaves the others", () => {
  const s = voice(performance(score(1, { 0: [dynamic("sfz", "1")] })), "S").map((n) => n.level);
  assert.ok(s[1] > s[0] && s[2] === s[0]);
  const f = voice(performance(score(1, { 0: [dynamic("fp", "1")] })), "S").map((n) => n.level);
  assert.ok(f[1] > f[2] && f[2] < f[0]);
  const both = performance(score(1, { 0: [dynamic("p", "0", "A")] }));
  assert.ok(voice(both, "A")[0].level < voice(both, "S")[0].level);
});
