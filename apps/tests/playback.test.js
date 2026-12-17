// Run with: node --test apps/tests/playback.test.js
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const shell = fs.readFileSync(path.join(__dirname, "../web/shell.js"), "utf8");
const context = { document: { addEventListener() {} } };
vm.runInNewContext(`${shell}\nglobalThis.setPlaySound = setPlaySound;`, context);

test("choosing singing disables the default plain-tone accompaniment", () => {
  const prefs = { singing: "none", instrument: "plain" };

  context.setPlaySound(prefs, "singing", "words");

  assert.equal(prefs.singing, "words");
  assert.equal(prefs.instrument, "none");
});

test("choosing singing preserves an explicitly selected instrument", () => {
  const prefs = { singing: "none", instrument: "piano" };

  context.setPlaySound(prefs, "singing", "solfa");

  assert.equal(prefs.singing, "solfa");
  assert.equal(prefs.instrument, "piano");
});
