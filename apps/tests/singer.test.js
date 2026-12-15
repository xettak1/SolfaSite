// Run with: node --test apps/tests/singer.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const Singer = require("../web/singer.js");

const parts = (s) => [s.onset.join("+"), s.vowels.join("+"), s.coda.join("+")];
const heard = (text) => { const s = Singer.words(text); return [s.onset.join("+"), s.vowels.join("+"), s.coda.join("+")]; };

test("sol-fa names are sung as their syllables", () => {
  assert.deepEqual(parts(Singer.solfa("d")), ["d", "o", ""]);
  assert.deepEqual(parts(Singer.solfa("m")), ["m", "i", ""]);
  assert.deepEqual(parts(Singer.solfa("ta")), ["t", "ɔ", ""]);
});

test("letters of Ghanaian languages keep their own sounds", () => {
  assert.deepEqual(heard("dɔ")[1], "ɔ");
  assert.deepEqual(heard("Yɛ")[1], "ɛ");
  assert.equal(heard("Kyerɛ")[0], "t+sh");
  assert.equal(heard("Nyame")[0], "n+y");
});

test("a sung syllable has one or two vowels and no endless loop on odd text", () => {
  for (const text of ["", "-", "_", "x", "strengths", "aaaaaa", "ŋ", "123", "Ɣɛ"]) {
    const s = Singer.words(text);
    assert.ok(s.vowels.length <= 2 && s.onset.length <= 2, text);
  }
});
