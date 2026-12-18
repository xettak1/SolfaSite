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

// A stand-in for an AudioContext: keeps the sound of every note the singer makes.
function fakeContext(rate = 24000) {
  const notes = [];
  const node = () => ({ connect: (to) => to || node(), disconnect() {}, gain: { value: 1, cancelScheduledValues() {}, setTargetAtTime() {} } });
  return {
    sampleRate: rate, currentTime: 0, notes,
    createGain: node, createConvolver: node,
    createBuffer: (channels, length) => { const data = new Float32Array(length); return { length, getChannelData: () => data }; },
    createBufferSource() {
      const source = { ...node(), buffer: null, start(at) { notes.push({ at, data: source.buffer.getChannelData(0) }); }, stop() {} };
      return source;
    },
  };
}
const rmsDb = (data) => {
  const middle = data.subarray(Math.floor(data.length * 0.4), Math.floor(data.length * 0.8));
  return 10 * Math.log10(middle.reduce((sum, v) => sum + v * v, 0) / middle.length);
};

test("every note of d r m f s l t d' is sung as loud as the others, in every voice, low key and high", () => {
  const scale = [[0, "d"], [2, "r"], [4, "m"], [5, "f"], [7, "s"], [9, "l"], [11, "t"], [12, "d"]];
  for (const [role, doh] of [["S", 60], ["S", 71], ["A", 55], ["A", 66], ["T", 48], ["T", 59], ["B", 41], ["B", 52]]) {
    const ctx = fakeContext(), voice = Singer.part(ctx, role, ctx.createGain(), { room: false });
    scale.forEach(([step, name], k) => voice.sing(0.1 + k * 0.5, 0.5, doh + step, 0.5, Singer.solfa(name), { joined: k > 0, joinNext: k < 7 && name !== "t" }));
    const levels = ctx.notes.map((n) => rmsDb(n.data));
    assert.equal(levels.length, 8);
    for (const n of ctx.notes) assert.ok(n.data.every((v) => Number.isFinite(v) && Math.abs(v) < 1), `${role} ${doh}: clean samples`);
    assert.ok(Math.max(...levels) - Math.min(...levels) < 2, `${role} doh ${doh}: ${levels.map((l) => l.toFixed(1)).join(" ")}`);
  }
});

test("notes sung straight on are joined sample for sample", () => {
  const ctx = fakeContext(), voice = Singer.part(ctx, "T", ctx.createGain(), { room: false });
  for (let k = 0; k < 4; k += 1) voice.sing(0.1 + k * 0.25, 0.25, 55 + k, 0.5, Singer.words("la"), { joined: k > 0, joinNext: k < 3 });
  for (let k = 1; k < 4; k += 1) {
    const before = ctx.notes[k - 1], after = ctx.notes[k];
    assert.equal(Math.round(before.at * ctx.sampleRate) + before.data.length, Math.round(after.at * ctx.sampleRate));
    // No jump at the seam bigger than the voice's own steps from sample to sample.
    const jump = Math.abs(after.data[0] - before.data[before.data.length - 1]);
    let step = 0;
    for (let i = 1; i < before.data.length; i += 1) step = Math.max(step, Math.abs(before.data[i] - before.data[i - 1]));
    assert.ok(jump <= step, `seam ${k}: ${jump} > ${step}`);
  }
});

test("f, s and t keep their own sounds in every key: s strong, f soft, t a tick after silence", () => {
  const rate = 24000, level = (data, from, to) => {
    const piece = data.subarray(Math.round(from * rate), Math.round(to * rate));
    return 10 * Math.log10(piece.reduce((sum, v) => sum + v * v, 0) / piece.length + 1e-12);
  };
  for (const [role, low] of [["S", 60], ["A", 55], ["T", 48], ["B", 41]]) {
    for (let key = 0; key < 12; key += 1) {
      const sung = (name, step) => {
        const ctx = fakeContext(rate), voice = Singer.part(ctx, role, ctx.createGain(), { room: false });
        voice.sing(0.5, 0.6, low + key + step, 0.5, Singer.solfa(name));
        return ctx.notes[0].data;
      };
      const f = sung("f", 5), s = sung("s", 7), t = sung("t", 11), where = `${role} doh ${low + key}`;
      assert.ok(level(s, 0.03, 0.08) > level(f, 0.03, 0.07) + 4, `${where}: s louder than f`);
      assert.ok(level(t, 0.038, 0.06) > level(t, 0.005, 0.025) + 15, `${where}: t is shut, then ticks`);
      for (const [name, data] of [["f", f], ["s", s], ["t", t]]) {
        assert.ok(level(data, 0.25, 0.45) > level(data, 0.03, 0.07) + 5, `${where}: the vowel of ${name} leads`);
      }
    }
  }
});
