// Run with: node --test apps/tests/harmony.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const Harmony = require("../web/harmony.js");

const song = (bars, more = {}) => ({
  doh: "C", beats: 4, beat_type: 4, pickup: 0, voices: ["S", "A", "T", "B"],
  bars: bars.map((cells) => ({ cells: Object.fromEntries(Object.entries(cells).map(([v, line]) => [v, line.split(":").map((c) => c.trim())])) })), ...more,
});
const texts = (hint) => hint.notes.map((n) => n.text);

test("the bass under a doh is offered doh first", () => {
  const hint = Harmony.suggest(song([{ S: "d' :d' :d' :d'" }]), 0, "B", 0);
  assert.match(texts(hint)[0], /^d,*$/);
  assert.equal(hint.notes[0].tones, "d m s");
});

test("a chord that lacks its third is offered the third", () => {
  const hint = Harmony.suggest(song([{ S: "d'", T: "s", B: "d" }]), 0, "A", 0);
  assert.equal(texts(hint)[0], "m");
  assert.equal(hint.notes[0].chord, "I");
});

test("every note offered belongs to a chord with what the others sing", () => {
  const s = song([{ S: "m :r :f :t", B: "d :s, :r :s," }]);
  for (let pulse = 0; pulse < 4; pulse += 1) {
    for (const { text, tones } of Harmony.suggest(s, 0, "T", pulse).notes) {
      const set = tones.split(" ");
      for (const cell of [text, s.bars[0].cells.S[pulse], s.bars[0].cells.B[pulse]]) assert.ok(set.includes(cell.replace(/[',]/g, "")), `${cell} in ${tones}`);
    }
  }
});

test("soh seven leads home to doh", () => {
  const hint = Harmony.suggest(song([{ S: "t :d'", A: "f :m", B: "s, :" }]), 0, "B", 1);
  assert.match(texts(hint)[0], /^d,?$/);
});

test("holds, halves and quarters sound at the right moment", () => {
  const s = song([{ S: "d :- :m.f :s,l" }, { S: "- :d'.,t :s, :" }]);
  const at = (bar, pulse, place) => Harmony.sounding(s, "S", bar, pulse, place);
  assert.equal(at(0, 1), 60);
  assert.deepEqual([at(0, 2, 0), at(0, 2, 0.5)], [64, 65]);
  assert.deepEqual([at(0, 3, 0), at(0, 3, 0.25)], [67, 69]);
  assert.equal(at(1, 0), 69);
  assert.deepEqual([at(1, 1, 0.5), at(1, 1, 0.75)], [72, 71]);
  assert.equal(at(1, 2), 55);
  assert.equal(at(1, 3), null);
});

test("notes stay in the range of the voice in every key", () => {
  for (const doh of ["C", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"]) {
    for (const voice of "SATB") {
      const s = song([{}], { doh }), [low, high] = Harmony.RANGE[voice], notes = Harmony.suggest(s, 0, voice, 0).notes;
      assert.ok(notes.length >= 3);
      for (const { text } of notes) {
        s.bars[0].cells = { [voice]: [text] };
        const pitch = Harmony.sounding(s, voice, 0, 0);
        assert.ok(pitch >= low && pitch <= high, `${doh} ${voice} ${text}`);
      }
    }
  }
});

test("voices that make no common chord are pointed out, and still get an answer", () => {
  const hint = Harmony.suggest(song([{ S: "d'", A: "t", B: "r" }]), 0, "T", 0);
  assert.ok(hint.clash && hint.now === null && hint.notes.length);
});

test("chords outside the key are offered only where their own note is sung", () => {
  assert.ok(Harmony.suggest(song([{ S: "r'" }]), 0, "T", 0).notes.every((n) => !n.tones.includes("fe")));
  assert.equal(Harmony.suggest(song([{ S: "fe'", B: "r" }]), 0, "A", 0).notes[0].tones, "r fe l d");
});

test("cells that cannot be read are passed over", () => {
  const hint = Harmony.suggest(song([{ S: "xx", A: "d..,", B: "d" }]), 0, "T", 0);
  assert.ok(hint.others.some((o) => o.voice === "B") && !hint.others.some((o) => o.voice === "S"));
});
