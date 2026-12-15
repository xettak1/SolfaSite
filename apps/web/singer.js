// A singing voice made in the browser (Web Audio API): no recordings, no download.
//
// A buzz at the note's pitch is shaped by four resonances (formants) into a
// vowel, as a throat and mouth shape the voice; noise makes s, f, sh and the
// breath of h; short silences and bursts make p, t, k, b, d, g. It sounds
// like a machine, not a choir, but each syllable can be heard on its pitch.
//
// Singer.words(text) -> sounds of one sung syllable, read the way Akan, Ewe, Ga
// and English words are spelt. Singer.part(ctx, role, out) -> one voice that
// sings notes: part.sing(when, seconds, midi, level, sounds, { joined, joinNext }).
(function () {
  // Formants (Hz) of an adult male voice, with the loudness of each.
  const VOWELS = {
    a: [[730, 1090, 2440, 3400], [1, 0.5, 0.25, 0.1]],
    e: [[420, 2000, 2600, 3500], [1, 0.5, 0.35, 0.14]],
    ɛ: [[560, 1800, 2500, 3500], [1, 0.45, 0.28, 0.12]],
    i: [[280, 2250, 2950, 3600], [0.8, 0.6, 0.45, 0.2]],
    o: [[430, 800, 2450, 3300], [1, 0.55, 0.12, 0.06]],
    ɔ: [[590, 880, 2450, 3300], [1, 0.55, 0.15, 0.07]],
    u: [[310, 800, 2250, 3200], [1, 0.35, 0.08, 0.04]],
    ə: [[500, 1450, 2500, 3400], [1, 0.45, 0.2, 0.1]],
  };
  // Where the mouth is shut for a consonant, which bends the vowel's second formant.
  const PLACE = { lips: 900, teeth: 1700, back: 2300 };
  // Consonants: kind, place, voiced, and for noise its pitch and strength.
  const CONSONANTS = {
    p: { kind: "stop", place: "lips", noise: 900 }, b: { kind: "stop", place: "lips", voiced: true, noise: 900 },
    t: { kind: "stop", place: "teeth", noise: 5500 }, d: { kind: "stop", place: "teeth", voiced: true, noise: 4500 },
    k: { kind: "stop", place: "back", noise: 2300 }, g: { kind: "stop", place: "back", voiced: true, noise: 2200 },
    f: { kind: "hiss", place: "lips", noise: 5500, strength: 0.18 }, v: { kind: "hiss", place: "lips", voiced: true, noise: 5000, strength: 0.15 },
    s: { kind: "hiss", place: "teeth", noise: 6500, strength: 0.3 }, z: { kind: "hiss", place: "teeth", voiced: true, noise: 6000, strength: 0.2 },
    sh: { kind: "hiss", place: "back", noise: 3200, strength: 0.35 }, zh: { kind: "hiss", place: "back", voiced: true, noise: 3000, strength: 0.25 },
    h: { kind: "breath", place: "teeth", noise: 1500, strength: 0.35 },
    m: { kind: "hum", place: "lips" }, n: { kind: "hum", place: "teeth" }, ŋ: { kind: "hum", place: "back" },
    l: { kind: "glide", formants: [380, 1250, 2700, 3400] }, r: { kind: "glide", formants: [420, 1250, 1650, 3300] },
    w: { kind: "glide", formants: [300, 650, 2200, 3200] }, y: { kind: "glide", formants: [280, 2200, 3000, 3600] },
  };
  // Spellings, longest first: what each is sung as.
  const SPELLINGS = [
    ["tch", ["t", "sh"]], ["sch", ["s", "k"]],
    ["ch", ["t", "sh"]], ["ky", ["t", "sh"]], ["gy", ["d", "zh"]], ["hy", ["sh"]], ["sh", ["sh"]], ["th", ["t"]], ["ph", ["f"]],
    ["ts", ["t", "s"]], ["dz", ["d", "z"]], ["kp", ["p"]], ["gb", ["b"]], ["ny", ["n", "y"]], ["ng", ["ŋ"]], ["hw", ["sh", "w"]],
    ["ck", ["k"]], ["qu", ["k", "w"]], ["wh", ["w"]],
    ["c", ["k"]], ["j", ["d", "zh"]], ["q", ["k"]], ["x", ["k", "s"]], ["ƒ", ["f"]], ["ʋ", ["v"]], ["ɖ", ["d"]], ["ɣ", ["g"]], ["ŋ", ["ŋ"]],
  ];
  const VOWEL_SPELLINGS = [
    ["ee", ["i"]], ["ea", ["i"]], ["oo", ["u"]], ["ou", ["a", "u"]], ["ow", ["o"]], ["ai", ["a", "i"]], ["ay", ["e", "i"]],
    ["ei", ["e", "i"]], ["ey", ["e", "i"]], ["oa", ["o"]], ["oi", ["ɔ", "i"]], ["oy", ["ɔ", "i"]], ["au", ["ɔ"]], ["aw", ["ɔ"]], ["ie", ["i"]],
    ["a", ["a"]], ["e", ["ɛ"]], ["ɛ", ["ɛ"]], ["i", ["i"]], ["o", ["o"]], ["ɔ", ["ɔ"]], ["u", ["u"]], ["ə", ["ə"]],
  ];
  // The sol-fa names as sung.
  const SOLFA = {
    d: "doh", r: "ray", m: "mee", f: "fah", s: "soh", l: "lah", t: "tee",
    de: "dee", ra: "rah", re: "ree", ma: "mah", fe: "fee", ba: "bah", se: "see", lo: "loh", le: "lee", ta: "taw",
  };

  /** A syllable as written -> { onset: [consonant], vowels: [vowel], coda: [consonant] }.
   *  A word written under one note is sung as its first syllable ("Nyame" -> "nya"). */
  function words(text) {
    const plain = String(text || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-zɛɔŋɖƒɣʋə]/g, "");
    let rest = plain;
    const take = (table) => {
      const found = table.find(([spelt]) => rest.startsWith(spelt));
      if (!found) return null;
      rest = rest.slice(found[0].length);
      return found[1];
    };
    const parts = [];  // [{ vowel: bool, sounds }]
    while (rest) {
      // "y" after a consonant at the end is a vowel ("my", "sky").
      if (rest === "y" && parts.length && !parts.some((p) => p.vowel)) { parts.push({ vowel: true, sounds: ["a", "i"] }); break; }
      const vowel = take(VOWEL_SPELLINGS);
      if (vowel) { parts.push({ vowel: true, sounds: vowel }); continue; }
      const sounds = take(SPELLINGS) || (CONSONANTS[rest[0]] ? [rest[0]] : null);
      if (sounds && sounds.length === 1 && sounds[0] === rest[0] && !SPELLINGS.some(([spelt]) => spelt === rest[0])) rest = rest.slice(1);
      if (sounds) parts.push({ vowel: false, sounds }); else rest = rest.slice(1);
    }
    const first = parts.findIndex((p) => p.vowel);
    if (first < 0) return { onset: parts.flatMap((p) => p.sounds).slice(-2), vowels: ["ə"], coda: [] };
    let last = first;
    while (parts[last + 1]?.vowel) last += 1;
    const after = parts.slice(last + 1), again = after.findIndex((p) => p.vowel);
    // Consonants after the vowel close this syllable only when no vowel follows.
    const coda = again < 0 ? after.flatMap((p) => p.sounds) : [];
    if (coda[coda.length - 1] === "h") coda.pop();  // "doh", "lah": the h is not sounded
    return {
      onset: parts.slice(0, first).flatMap((p) => p.sounds).slice(-2),
      vowels: parts.slice(first, last + 1).flatMap((p) => p.sounds).slice(0, 2),
      coda: coda.slice(0, 2),
    };
  }
  const solfa = (name) => words(SOLFA[name] || name);

  // Sounds a voice of each part makes: its formants are higher in higher voices.
  // ``level``: low voices come out quieter through the mouth's shapes (their strong harmonics lie
  // below them), so they are raised to sing as loud as the high ones and their words are heard.
  const VOICE = {
    S: { scale: 1.18, breath: 0.03, level: 1 }, A: { scale: 1.1, breath: 0.025, level: 1.25 },
    T: { scale: 1.02, breath: 0.02, level: 1.9 }, B: { scale: 0.94, breath: 0.02, level: 1.9 },
  };
  // Made once for each audio context (one plays, others make files).
  const made = new WeakMap();
  const madeFor = (ctx) => { if (!made.has(ctx)) made.set(ctx, {}); return made.get(ctx); };
  function buzz(ctx) {
    // A voice's buzz: every harmonic, falling off with height as a throat's does.
    const own = madeFor(ctx);
    if (!own.source) {
      const count = 48, real = new Float32Array(count + 1), imag = new Float32Array(count + 1);
      for (let n = 1; n <= count; n += 1) imag[n] = 1 / Math.pow(n, 1.15);
      own.source = ctx.createPeriodicWave(real, imag);
    }
    return own.source;
  }
  function hiss(ctx) {
    const own = madeFor(ctx);
    if (!own.noise) {
      const noise = own.noise = ctx.createBuffer(1, ctx.sampleRate * 2, ctx.sampleRate);
      const data = noise.getChannelData(0);
      for (let k = 0; k < data.length; k += 1) data[k] = Math.random() * 2 - 1;
    }
    return own.noise;
  }

  /** One sung part: a buzz through four formants, and noise for the consonants. */
  function part(ctx, role, out) {
    const voice = VOICE[role] || VOICE.T;
    const osc = ctx.createOscillator(), vibrato = ctx.createOscillator(), depth = ctx.createGain();
    osc.setPeriodicWave(buzz(ctx));
    vibrato.frequency.value = 5.1 + Math.random() * 0.6;
    depth.gain.value = 0;
    vibrato.connect(depth).connect(osc.detune);
    const voiced = ctx.createGain();
    voiced.gain.value = 0;
    osc.connect(voiced);
    const air = ctx.createBufferSource(), airFilter = ctx.createBiquadFilter(), airGain = ctx.createGain();
    air.buffer = hiss(ctx);
    air.loop = true;
    airFilter.type = "bandpass";
    airGain.gain.value = 0;
    air.connect(airFilter).connect(airGain);
    const mix = ctx.createGain();
    mix.gain.value = 1;
    const filters = [0, 1, 2, 3].map((index) => {
      const filter = ctx.createBiquadFilter(), gain = ctx.createGain();
      filter.type = "bandpass";
      filter.Q.value = [6, 11, 14, 16][index];
      voiced.connect(filter).connect(gain).connect(mix);
      return { filter, gain };
    });
    // A breath through the mouth's formants (h, and a little in every vowel).
    const breath = ctx.createGain();
    breath.gain.value = 0;
    air.connect(breath);
    breath.connect(filters[1].filter);
    breath.connect(filters[2].filter);
    airGain.connect(mix);
    mix.connect(out);
    osc.start();
    vibrato.start();
    air.start();

    // Every change of loudness or of the mouth's shape is a quick, smooth slide (an exponential
    // approach of a few milliseconds), never a jump: a jump in a sound's level or in a filter is
    // heard as a click, and many clicks sound like a scratch. ``settle`` is how long it takes.
    const slide = (param, value, at, settle = 0.012) => param.setTargetAtTime(value, Math.max(0, at), Math.max(0.0015, settle / 3));
    const shape = (at, formants, loudness, settle = 0.012) => {
      formants.forEach((hz, index) => {
        const { filter, gain } = filters[index];
        slide(filter.frequency, Math.min(hz * voice.scale, ctx.sampleRate / 2.2), at, settle);
        slide(gain.gain, loudness[index], at, settle);
      });
    };
    const vowelShape = (vowel) => VOWELS[vowel] || VOWELS.a;
    let lastEnd = 0;

    /** Sing one note. ``joined``: it follows the last without a break; ``joinNext``: so does the next. */
    function sing(when, seconds, midi, level, sounds, { joined = false, joinNext = false } = {}) {
      const hz = 440 * Math.pow(2, (midi - 69) / 12), end = when + seconds;
      const loud = 0.55 * level * voice.level;
      const [first, second] = sounds.vowels.map(vowelShape);
      // Consonants take a little of the note: at most a third, and never more than 0.07 s each
      // (a long s or f is heard as a sound of its own, hanging on the note before).
      const each = Math.min(0.07, seconds / (3 * Math.max(1, sounds.onset.length + sounds.coda.length)));
      const onset = sounds.onset.map((name) => CONSONANTS[name]).filter(Boolean);
      const coda = sounds.coda.map((name) => CONSONANTS[name]).filter(Boolean);
      const vowelAt = when + each * onset.length, vowelEnd = end - each * coda.length;
      // Pitch: a quick slide from the note before, as singers do (a pitch change never clicks).
      osc.frequency.cancelScheduledValues(when);
      if (joined && when - lastEnd < 0.05) osc.frequency.setTargetAtTime(hz, when, 0.025);
      else osc.frequency.setTargetAtTime(hz, when, 0.002);
      // Vibrato comes in on a held note.
      slide(depth.gain, 0, when, 0.03);
      if (seconds > 0.35) slide(depth.gain, 28, when + 0.25, 0.4);
      // Breath in the voice: more in the high voices.
      slide(breath.gain, voice.breath * loud, when, 0.02);

      let at = when;
      if (!joined) slide(voiced.gain, 0, at, 0.004);
      if (!onset.length) {
        shape(at, first[0], first[1], 0.006);
        slide(voiced.gain, loud, at, Math.min(0.04, seconds / 4));
      }
      for (const sound of onset) {
        const stop = at + each;
        consonant(sound, at, stop, loud, first);
        at = stop;
      }
      // The vowel, gliding into its second part in a diphthong ("ay", "oi").
      if (onset.length) {
        shape(at, first[0], first[1], 0.035);
        slide(voiced.gain, loud, at, 0.03);
        slide(airGain.gain, 0, at, 0.02);
      }
      if (second) shape(vowelAt + (vowelEnd - vowelAt) * 0.6, second[0], second[1], (vowelEnd - vowelAt) * 0.4);
      at = vowelEnd;
      for (const sound of coda) {
        const stop = Math.min(end, at + each);
        consonant(sound, at, stop, loud, second || first);
        at = stop;
      }
      // The note ends with a short fade, unless the next one follows straight on.
      const release = Math.min(0.05, seconds / 4);
      // After a closing m, n, l or s the voice sounds on a little; after a closing t or k it stays shut.
      if (coda.length && coda[coda.length - 1].kind !== "stop") slide(voiced.gain, loud * 0.5, at, 0.02);
      if (!joinNext) slide(voiced.gain, 0, Math.max(at, end - release), release);
      // The breath stops with the voice: left on, it whispers on after the note ("mee-shh").
      if (!joinNext) slide(breath.gain, 0, Math.max(at, end - release), release);
      slide(airGain.gain, 0, end - 0.01, 0.01);
      lastEnd = end;
    }

    function consonant(sound, from, to, loud, vowel) {
      const length = to - from, locus = PLACE[sound.place];
      if (sound.kind === "glide" || sound.kind === "hum") {
        // A glide (l r w y) starts from its own mouth shape; a hum (m n ŋ) lets only a low sound out by the nose.
        shape(from, sound.kind === "hum" ? [260, locus, 2600, 3400] : sound.formants,
          sound.kind === "hum" ? [1, 0.08, 0.04, 0.02] : vowel[1], 0.008);
        slide(voiced.gain, loud * (sound.kind === "hum" ? 0.6 : 0.7), from, 0.008);
        shape(from + length * 0.5, vowel[0], vowel[1], length * 0.5);
        return;
      }
      const vowelBent = [vowel[0][0] * 0.7, locus, vowel[0][2], vowel[0][3]];
      if (sound.kind === "stop") {
        // A closure (silence, or a murmur for b, d, g), a short burst, then the vowel from the closure.
        // The burst swells and dies over some milliseconds: a burst of 1 ms is heard as a click,
        // and so is a mouth shape that jumps while the voice still sounds.
        slide(voiced.gain, sound.voiced ? loud * 0.15 : 0, from, 0.015);
        shape(from, [250, locus, 2500, 3300], [1, 0.1, 0.05, 0.02], 0.02);
        const burst = Math.max(from, to - Math.min(0.03, length / 2));
        airFilter.frequency.setTargetAtTime(sound.noise, Math.max(from, burst - 0.012), 0.002);
        airFilter.Q.setTargetAtTime(1.2, Math.max(from, burst - 0.012), 0.002);
        // A t's air is high and bright; low, it is heard as "ch" ("tee" as "chee").
        slide(airGain.gain, loud * (sound.voiced ? 0.15 : 0.3), burst, 0.012);
        slide(airGain.gain, 0, burst + 0.008, 0.04);
        shape(to, vowelBent, vowel[1], 0.02);
        return;
      }
      // Hiss (s, f, sh) or breath (h): noise, with a voice under it when voiced.
      slide(voiced.gain, sound.voiced ? loud * 0.3 : 0, from, 0.008);
      shape(from, vowelBent, vowel[1], 0.008);
      airFilter.frequency.setTargetAtTime(sound.noise, from, 0.002);
      airFilter.Q.setTargetAtTime(sound.kind === "breath" ? 0.5 : 2.5, from, 0.002);
      slide(airGain.gain, loud * sound.strength, from, Math.min(0.02, length / 3));
      slide(airGain.gain, 0, Math.max(from, to - 0.015), 0.015);
      if (sound.kind === "breath") slide(breath.gain, loud * sound.strength, from, 0.01), slide(breath.gain, voice.breath * loud, to, 0.01);
    }

    // Stopping fades the voice out first, so the end is not a click either.
    function stop(at = ctx.currentTime) {
      for (const param of [voiced.gain, airGain.gain, breath.gain]) { param.cancelScheduledValues(at); param.setTargetAtTime(0, at, 0.008); }
      for (const node of [osc, vibrato, air]) { try { node.stop(at + 0.06); } catch {} }
      setTimeout(() => { try { mix.disconnect(); } catch {} }, Math.max(0, (at - ctx.currentTime) * 1000) + 120);
    }
    return { sing, stop };
  }

  const Singer = { words, solfa, part, SOLFA };
  if (typeof module === "object" && module.exports) module.exports = Singer;
  else window.Singer = Singer;
})();
