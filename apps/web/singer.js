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
    t: { kind: "stop", place: "teeth", noise: 4200 }, d: { kind: "stop", place: "teeth", voiced: true, noise: 3800 },
    k: { kind: "stop", place: "back", noise: 2300 }, g: { kind: "stop", place: "back", voiced: true, noise: 2200 },
    f: { kind: "hiss", place: "lips", noise: 5500, strength: 0.25 }, v: { kind: "hiss", place: "lips", voiced: true, noise: 5000, strength: 0.15 },
    s: { kind: "hiss", place: "teeth", noise: 6500, strength: 0.6 }, z: { kind: "hiss", place: "teeth", voiced: true, noise: 6000, strength: 0.35 },
    sh: { kind: "hiss", place: "back", noise: 3200, strength: 0.6 }, zh: { kind: "hiss", place: "back", voiced: true, noise: 3000, strength: 0.35 },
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
  const VOICE = { S: { scale: 1.18, breath: 0.05 }, A: { scale: 1.1, breath: 0.04 }, T: { scale: 1.02, breath: 0.03 }, B: { scale: 0.94, breath: 0.03 } };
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

    const shape = (when, formants, loudness, glide) => {
      formants.forEach((hz, index) => {
        const { filter, gain } = filters[index];
        const target = Math.min(hz * voice.scale, ctx.sampleRate / 2.2);
        if (glide) { filter.frequency.linearRampToValueAtTime(target, when); gain.gain.linearRampToValueAtTime(loudness[index], when); }
        else { filter.frequency.setValueAtTime(target, when); gain.gain.setValueAtTime(loudness[index], when); }
      });
    };
    const vowelShape = (vowel) => VOWELS[vowel] || VOWELS.a;
    let lastEnd = 0;

    /** Sing one note. ``joined``: it follows the last without a break; ``joinNext``: so does the next. */
    function sing(when, seconds, midi, level, sounds, { joined = false, joinNext = false } = {}) {
      const hz = 440 * Math.pow(2, (midi - 69) / 12), end = when + seconds;
      const loud = 0.55 * level;
      const [first, second] = sounds.vowels.map(vowelShape);
      // Consonants take a little of the note: at most a third, and never more than 0.1 s each.
      const each = Math.min(0.1, seconds / (3 * Math.max(1, sounds.onset.length + sounds.coda.length)));
      const onset = sounds.onset.map((name) => CONSONANTS[name]).filter(Boolean);
      const coda = sounds.coda.map((name) => CONSONANTS[name]).filter(Boolean);
      const vowelAt = when + each * onset.length, vowelEnd = end - each * coda.length;
      // Pitch: a quick slide from the note before, as singers do.
      osc.frequency.cancelScheduledValues(when);
      if (joined && when - lastEnd < 0.05) osc.frequency.setTargetAtTime(hz, when, 0.025);
      else osc.frequency.setValueAtTime(hz, when);
      // Vibrato comes in on a held note.
      depth.gain.setValueAtTime(0, when);
      if (seconds > 0.35) depth.gain.linearRampToValueAtTime(0, when + 0.25), depth.gain.linearRampToValueAtTime(28, Math.min(end, when + 0.7));
      // Breath in the voice: more in the high voices.
      breath.gain.setValueAtTime(voice.breath * loud, when);

      let at = when;
      if (!joined) voiced.gain.setValueAtTime(0, at);
      if (!onset.length) {
        shape(at, first[0], first[1], false);
        voiced.gain.linearRampToValueAtTime(loud, at + Math.min(0.04, seconds / 4));
      }
      for (const sound of onset) {
        const stop = at + each;
        consonant(sound, at, stop, loud, first);
        at = stop;
      }
      // The vowel, gliding into its second part in a diphthong ("ay", "oi").
      shape(at + 0.035, first[0], first[1], true);
      voiced.gain.linearRampToValueAtTime(loud, at + 0.03);
      airGain.gain.setValueAtTime(0, at + 0.03);
      if (second) {
        const glide = vowelAt + (vowelEnd - vowelAt) * 0.6;
        shape(glide, first[0], first[1], true);
        shape(vowelEnd, second[0], second[1], true);
      }
      at = vowelEnd;
      for (const sound of coda) {
        const stop = Math.min(end, at + each);
        consonant(sound, at, stop, loud, second || first);
        at = stop;
      }
      // The note ends, unless the next one follows straight on.
      voiced.gain.setValueAtTime(loud * (coda.length ? 0.5 : 1), Math.max(at, end - 0.04));
      if (!joinNext) voiced.gain.linearRampToValueAtTime(0, end);
      airGain.gain.setValueAtTime(0, end);
      lastEnd = end;
    }

    function consonant(sound, from, to, loud, vowel) {
      const length = to - from, locus = PLACE[sound.place];
      if (sound.kind === "glide") {
        shape(from, sound.formants, vowel[1], false);
        voiced.gain.setValueAtTime(loud * 0.7, from);
        shape(to, vowel[0], vowel[1], true);
        return;
      }
      if (sound.kind === "hum") {
        // Lips or tongue closed: only a low hum gets out through the nose.
        shape(from, [260, locus, 2600, 3400], [1, 0.08, 0.04, 0.02], false);
        voiced.gain.setValueAtTime(loud * 0.6, from);
        shape(to, vowel[0], vowel[1], true);
        return;
      }
      const vowelBent = [vowel[0][0] * 0.7, locus, vowel[0][2], vowel[0][3]];
      if (sound.kind === "stop") {
        // Silence (or a murmur for b, d, g), a short burst, then the vowel from the closure.
        voiced.gain.setValueAtTime(sound.voiced ? loud * 0.15 : 0, from);
        shape(from, [250, locus, 2500, 3300], [1, 0.1, 0.05, 0.02], false);
        const burst = Math.max(from, to - Math.min(0.025, length / 2));
        airFilter.frequency.setValueAtTime(sound.noise, burst);
        airFilter.Q.setValueAtTime(1.2, burst);
        airGain.gain.setValueAtTime(loud * (sound.voiced ? 0.25 : 0.5), burst);
        airGain.gain.linearRampToValueAtTime(0, to + 0.02);
        shape(to, vowelBent, vowel[1], false);
        voiced.gain.setValueAtTime(sound.voiced ? loud * 0.15 : 0, to);
        return;
      }
      // Hiss (s, f, sh) or breath (h): noise, with a voice under it when voiced.
      voiced.gain.setValueAtTime(sound.voiced ? loud * 0.3 : 0, from);
      shape(from, vowelBent, vowel[1], false);
      airFilter.frequency.setValueAtTime(sound.noise, from);
      airFilter.Q.setValueAtTime(sound.kind === "breath" ? 0.5 : 2.5, from);
      airGain.gain.setValueAtTime(0, from);
      airGain.gain.linearRampToValueAtTime(loud * sound.strength, from + Math.min(0.02, length / 3));
      airGain.gain.setValueAtTime(loud * sound.strength, Math.max(from, to - 0.015));
      airGain.gain.linearRampToValueAtTime(0, to);
      if (sound.kind === "breath") breath.gain.setValueAtTime(loud * sound.strength, from), breath.gain.setValueAtTime(voice.breath * loud, to);
    }

    function stop() {
      for (const node of [osc, vibrato, air]) { try { node.stop(); } catch {} }
      mix.disconnect();
    }
    return { sing, stop };
  }

  const Singer = { words, solfa, part, SOLFA };
  if (typeof module === "object" && module.exports) module.exports = Singer;
  else window.Singer = Singer;
})();
