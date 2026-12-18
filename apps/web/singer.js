// A singing voice made in the browser: no recordings, no download.
//
// Each note is worked out sample by sample, as speech synthesisers do: a buzz like the
// vocal folds' (every harmonic, band-limited so high notes stay clean), passed through
// seven resonances in a row (the throat and mouth, "formants") that make the vowel. In a
// row, each resonance gives its neighbours their right loudness, so vowels come out
// as they should. Noise makes s, f, sh and the breath of h; short silences and bursts
// make p, t, k, b, d, g, and the formants glide from the consonant into the vowel, which
// is how the ear tells d from b and g. Every note is set to the same loudness whatever
// its pitch and vowel, and a high voice raises its first formant to its note, as
// sopranos do, so high notes neither fade nor whistle. A little wobble of pitch and
// loudness, a vibrato on held notes and a small room make it sound less like a machine.
//
// Singer.words(text) -> sounds of one sung syllable, read the way Akan, Ewe, Ga
// and English words are spelt. Singer.part(ctx, role, out) -> one voice that
// sings notes: part.sing(when, seconds, midi, level, sounds, { joined, joinNext }).
(function () {
  // Formants F1-F4 (Hz) of an adult male voice.
  const VOWELS = {
    a: [730, 1090, 2440, 3400], e: [420, 2000, 2600, 3500], ɛ: [560, 1800, 2500, 3500], i: [280, 2250, 2950, 3600],
    o: [430, 800, 2450, 3300], ɔ: [590, 880, 2450, 3300], u: [310, 800, 2250, 3200], ə: [500, 1450, 2500, 3400],
  };
  // Where the mouth is shut for a consonant, which bends the vowel's second formant.
  const PLACE = { lips: 900, teeth: 1700, back: 2300 };
  // Consonants: kind, place, voiced, and for noise its pitch and strength; ``q`` is how narrow the
  // noise is and ``time`` how long the sound lasts (s) when the note has room for it.
  // s is a strong, narrow, high hiss; f a weak one spread wide; t a sharp tick, then a puff of air
  // before the voice (without the puff "tee" is heard as "dee").
  const CONSONANTS = {
    p: { kind: "stop", place: "lips", noise: 900 }, b: { kind: "stop", place: "lips", voiced: true, noise: 900 },
    t: { kind: "stop", place: "teeth", noise: 5200, q: 1.1, time: 0.09, puff: 0.04 }, d: { kind: "stop", place: "teeth", voiced: true, noise: 4500 },
    k: { kind: "stop", place: "back", noise: 2300 }, g: { kind: "stop", place: "back", voiced: true, noise: 2200 },
    f: { kind: "hiss", place: "lips", noise: 4200, strength: 0.12, q: 0.7, time: 0.09 }, v: { kind: "hiss", place: "lips", voiced: true, noise: 5000, strength: 0.15 },
    s: { kind: "hiss", place: "teeth", noise: 6800, strength: 0.48, q: 3, time: 0.11 }, z: { kind: "hiss", place: "teeth", voiced: true, noise: 6000, strength: 0.2 },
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

  // How each part's voice differs: formants higher in higher voices (``scale``), how bright the buzz
  // is (``tilt``, Hz), how much breath is in it, and the "ring" of trained low voices (formants 4 and
  // 5 drawn together near 3 kHz, which carries a voice and its words through a choir).
  const VOICE = {
    S: { scale: 1.17, tilt: 5000, breath: 0.05, ring: false },
    A: { scale: 1.1, tilt: 4500, breath: 0.045, ring: false },
    T: { scale: 1.0, tilt: 5500, breath: 0.035, ring: true },
    B: { scale: 0.94, tilt: 5000, breath: 0.035, ring: true },
  };
  const WIDTHS = [80, 100, 150, 220, 300, 450, 600];  // bandwidths (Hz) of the formants (the top two are the same in every vowel)
  const HUM_WIDTHS = [90, 400, 600, 600, 600, 900, 900];  // m, n, ng: through the nose, only a low sound gets out
  const TOP = 11000;                            // highest harmonic made (Hz)
  const CONTROL = 64;                           // samples between updates of the mouth's shape

  // The buzz: one period of a wave with every harmonic at 1/n (as the vocal folds' pulses, heard
  // from the lips, fall off), made with a few harmonics or many. A note takes the wave with as many
  // as fit under ``TOP`` and the sample rate, so no harmonic folds back as a whistle.
  const SIZE = 2048;
  const waves = new Map();
  function wavesFor(rate) {
    if (!waves.has(rate)) {
      const list = [];
      for (let count = 2; count <= 512; count *= 2) {
        const table = new Float32Array(SIZE + 1);
        for (let n = 1; n <= count; n += 1) {
          // The top harmonics fade out, so changing wave is not heard.
          const fade = n > count * 0.75 ? 0.5 + 0.5 * Math.cos(Math.PI * (n - count * 0.75) / (count * 0.25)) : 1;
          const a = fade / n, step = (2 * Math.PI * n) / SIZE;
          for (let k = 0; k < SIZE; k += 1) table[k] += a * Math.sin(step * k);
        }
        table[SIZE] = table[0];
        list.push({ count, table });
      }
      waves.set(rate, list);
    }
    return waves.get(rate);
  }
  const waveFor = (list, f0, rate) => {
    const most = Math.min(TOP, rate * 0.45) / f0;
    let best = list[0];
    for (const w of list) if (w.count * 0.75 <= most) best = w;
    return best;
  };

  // A resonance (Klatt's): y = a·x + b·y1 + c·y2, loudness 1 at 0 Hz.
  function resonance(hz, width, rate) {
    const c = -Math.exp((-2 * Math.PI * width) / rate), b = 2 * Math.exp((-Math.PI * width) / rate) * Math.cos((2 * Math.PI * hz) / rate);
    return [1 - b - c, b, c];
  }
  // How loud a resonance makes a harmonic at ``hz``.
  function gainAt(coef, hz, rate) {
    const w = (2 * Math.PI * hz) / rate, [a, b, c] = coef;
    const re = 1 - b * Math.cos(w) - c * Math.cos(2 * w), im = b * Math.sin(w) + c * Math.sin(2 * w);
    return a / Math.hypot(re, im);
  }

  // A small room: a short, soft echo that blends the voices (made once for each output).
  const rooms = new WeakMap();
  function roomFor(ctx, out) {
    if (rooms.has(out)) return rooms.get(out);
    const rate = ctx.sampleRate, length = Math.floor(rate * 1.4), ir = ctx.createBuffer(1, length, rate), data = ir.getChannelData(0);
    let soft = 0;
    for (let k = Math.floor(rate * 0.012); k < length; k += 1) {
      const t = k / rate, damp = Math.min(0.95, 0.35 + t * 0.9);  // later echoes are darker
      soft += (1 - damp) * ((Math.random() * 2 - 1) - soft);
      data[k] = soft * Math.exp(-t / 0.18);
    }
    const verb = ctx.createConvolver(), wet = ctx.createGain();
    verb.buffer = ir;
    wet.gain.value = 0.32;
    verb.connect(wet).connect(out);
    rooms.set(out, verb);
    return verb;
  }

  // Values that move smoothly to targets set for given times (as Web Audio's setTargetAtTime).
  function param(value) { return { v: value, target: value, tau: 0.002, events: [] }; }
  function setAt(p, target, at, settle) {
    const event = { t: at, target, tau: Math.max(0.0015, settle / 3) };
    let k = p.events.length;
    while (k > 0 && p.events[k - 1].t > at) k -= 1;
    p.events.splice(k, 0, event);
  }
  function advance(p, t, dt) {
    while (p.events.length && p.events[0].t <= t) { const e = p.events.shift(); p.target = e.target; p.tau = e.tau; }
    const gap = p.target - p.v;
    if (gap === 0) return false;
    if (Math.abs(gap) < 1e-7 * (Math.abs(p.target) + 1e-3)) p.v = p.target;
    else p.v += gap * (1 - Math.exp(-dt / p.tau));
    return true;
  }
  function settleAll(p, t) {
    while (p.events.length && p.events[0].t <= t) { const e = p.events.shift(); p.target = e.target; p.tau = e.tau; }
    p.v = p.target;
  }

  /** One sung part. */
  function part(ctx, role, out, { room = true } = {}) {
    const voice = VOICE[role] || VOICE.T, rate = ctx.sampleRate, list = wavesFor(rate);
    const bus = ctx.createGain();
    bus.connect(out);
    if (room) bus.connect(roomFor(ctx, out));
    const playing = new Set();

    // The singer's state, carried from note to note so a line is sung without a seam.
    const P = {
      pitch: param(Math.log2(220)), vib: param(0), voice: param(0), breath: param(0), air: param(0),
      airHz: param(3000), airQ: param(1), level: param(1),
      F: [0, 1, 2, 3, 4, 5, 6].map((k) => param(VOWELS.ə[k] || [3900, 4950, 6000][k - 4])), B: WIDTHS.map((w) => param(w)),
    };
    const all = [P.pitch, P.vib, P.voice, P.breath, P.air, P.airHz, P.airQ, P.level, ...P.F, ...P.B];
    const S = {
      frame: 0, phase: 0, tilt: 0, y: new Float64Array(14), n1: 0, n2: 0, a1: 0, a2: 0, soft: 0,
      vibPhase: Math.random(), vibRate: 5.2 + Math.random() * 0.6, drift: 0, driftTo: 0, driftAt: 0,
      jitter: 1, shimmer: 1, wave: list[0], amp: 0, breathAmp: 0, airAmp: 0, seed: (Math.random() * 2147483647) | 0,
    };
    const tiltA = 1 - Math.exp((-2 * Math.PI * voice.tilt) / rate);

    // The mouth's shape for a vowel at a pitch: the voice's formants; a high note raises the first
    // formant to just above itself, as sopranos open the mouth on high notes.
    function vowelAt(vowel, hz) {
      const f = (VOWELS[vowel] || VOWELS.a).map((x) => x * voice.scale);
      f.push(3900 * voice.scale, 4950 * voice.scale, 6000 * voice.scale);
      f[0] = Math.pow(Math.pow(f[0], 4) + Math.pow(hz * 1.12, 4), 0.25);
      if (f[1] < f[0] * 1.35) f[1] = f[0] * 1.35;
      if (voice.ring) { f[3] = Math.min(f[3], 3000); f[4] = Math.max(f[3] + 350, Math.min(f[4], 3400)); }
      return f;
    }
    // The loudness to set so that a vowel at a pitch comes out as loud as any other.
    function evenness(formants, hz) {
      const coefs = formants.map((f, k) => resonance(f, WIDTHS[k], rate));
      const w = (2 * Math.PI) / rate;
      let sum = 0;
      for (let n = 1; n * hz < Math.min(5500, rate * 0.45); n += 1) {
        const f = n * hz, tilt = tiltA / Math.hypot(1 - (1 - tiltA) * Math.cos(w * f), (1 - tiltA) * Math.sin(w * f));
        let g = tilt / n;
        for (const c of coefs) g *= gainAt(c, f, rate);
        sum += g * g;
      }
      return Math.SQRT2 / Math.sqrt(sum || 1);
    }

    const slide = (p, value, at, settle = 0.012) => setAt(p, value, at, settle);
    const shape = (at, formants, settle = 0.012, widths = WIDTHS) => {
      formants.forEach((hz, k) => slide(P.F[k], Math.min(hz, rate * 0.45), at, settle));
      widths.forEach((w, k) => slide(P.B[k], w, at, settle));
    };

    // Makes the sound from the state's frame up to ``to`` into ``data`` (from ``offset``).
    const coefs = WIDTHS.map(() => [0, 0, 0]), made = WIDTHS.map(() => [-1, -1]);
    function render(to, data, offset) {
      let i = offset;
      while (S.frame < to) {
        const t = S.frame / rate, n = Math.min(CONTROL, to - S.frame), dt = n / rate;
        for (const p of all) advance(p, t, dt);
        // Pitch: the note, its vibrato, a slow drift as a singer's pitch wanders a little.
        if (t >= S.driftAt) { S.driftTo = (Math.random() * 2 - 1) * 4; S.driftAt = t + 0.15 + Math.random() * 0.2; }
        S.drift += (S.driftTo - S.drift) * (1 - Math.exp(-dt / 0.12));
        S.vibPhase += S.vibRate * dt;
        const cents = P.vib.v * Math.sin(2 * Math.PI * S.vibPhase) + S.drift;
        const f0 = Math.pow(2, P.pitch.v + cents / 1200);
        S.wave = waveFor(list, f0, rate);
        // A formant is worked out again only when it has moved.
        for (let k = 0; k < 7; k += 1) {
          const hz = P.F[k].v, width = P.B[k].v;
          if (hz !== made[k][0] || width !== made[k][1]) { coefs[k] = resonance(hz, width, rate); made[k][0] = hz; made[k][1] = width; }
        }
        // The fricative's filter: a band of noise (s, f, sh, the burst of a t).
        const w0 = (2 * Math.PI * Math.min(P.airHz.v, rate * 0.45)) / rate, alpha = Math.sin(w0) / (2 * P.airQ.v), a0 = 1 + alpha;
        const fb0 = alpha / a0, fa1 = (-2 * Math.cos(w0)) / a0, fa2 = (1 - alpha) / a0;
        // Loudness moves sample by sample within the block, never in steps.
        const amp0 = S.amp, amp1 = P.voice.v * P.level.v, br0 = S.breathAmp, br1 = P.breath.v * P.level.v;
        const air0 = S.airAmp, air1 = P.air.v;
        const table = S.wave.table, inc = f0 / rate, y = S.y;
        // The hot loop keeps everything in local variables (many times faster than arrays and objects).
        const [a0_, b0_, c0_] = coefs[0], [a1_, b1_, c1_] = coefs[1], [a2_, b2_, c2_] = coefs[2], [a3_, b3_, c3_] = coefs[3];
        const [a4_, b4_, c4_] = coefs[4], [a5_, b5_, c5_] = coefs[5], [a6_, b6_, c6_] = coefs[6];
        let p0 = y[0], q0 = y[1], p1 = y[2], q1 = y[3], p2 = y[4], q2 = y[5], p3 = y[6], q3 = y[7], p4 = y[8], q4 = y[9], p5 = y[10], q5 = y[11], p6 = y[12], q6 = y[13];
        let phase = S.phase, jitter = S.jitter, shimmer = S.shimmer, tilt = S.tilt, soft = S.soft, n1 = S.n1, n2 = S.n2, h1 = S.a1, h2 = S.a2, seed = S.seed;
        // No s, f or burst in this block: the noise filter rests (and starts again from silence).
        const hissing = air0 > 1e-6 || air1 > 1e-6;
        if (!hissing) { n1 = n2 = h1 = h2 = 0; }
        const dAmp = (amp1 - amp0) / n, dBr = (br1 - br0) / n, dAir = (air1 - air0) / n;
        let amp = amp0, br = br0, air = air0;
        for (let k = 0; k < n; k += 1, i += 1) {
          amp += dAmp; br += dBr; air += dAir;
          phase += inc * jitter;
          if (phase >= 1) {
            phase -= 1;
            // Each cycle of the folds is a little different in length and strength.
            jitter = 1 + (Math.random() - 0.5) * 0.004;
            shimmer = 1 + (Math.random() - 0.5) * 0.06;
          }
          const x = phase * SIZE, j = x | 0, buzz = table[j] + (table[j + 1] - table[j]) * (x - j);
          tilt += tiltA * (buzz - tilt);
          seed = (Math.imul(seed, 1664525) + 1013904223) | 0;  // noise (quicker than Math.random)
          const noise = seed / 2147483648;
          soft += 0.5 * (noise - soft);
          // Breath comes in puffs, while the folds are open.
          let v = tilt * amp * shimmer + soft * br * (phase < 0.55 ? 1 : 0.35), w;
          w = a0_ * v + b0_ * p0 + c0_ * q0; q0 = p0; p0 = w; v = w;
          w = a1_ * v + b1_ * p1 + c1_ * q1; q1 = p1; p1 = w; v = w;
          w = a2_ * v + b2_ * p2 + c2_ * q2; q2 = p2; p2 = w; v = w;
          w = a3_ * v + b3_ * p3 + c3_ * q3; q3 = p3; p3 = w; v = w;
          w = a4_ * v + b4_ * p4 + c4_ * q4; q4 = p4; p4 = w; v = w;
          w = a5_ * v + b5_ * p5 + c5_ * q5; q5 = p5; p5 = w; v = w;
          w = a6_ * v + b6_ * p6 + c6_ * q6; q6 = p6; p6 = w; v = w;
          if (hissing) {
            const hiss = fb0 * (noise - n2) - fa1 * h1 - fa2 * h2;
            n2 = n1; n1 = noise; h2 = h1; h1 = hiss;
            v += hiss * air;
          }
          data[i] = v;
        }
        y[0] = p0; y[1] = q0; y[2] = p1; y[3] = q1; y[4] = p2; y[5] = q2; y[6] = p3; y[7] = q3;
        y[8] = p4; y[9] = q4; y[10] = p5; y[11] = q5; y[12] = p6; y[13] = q6;
        S.phase = phase; S.jitter = jitter; S.shimmer = shimmer; S.tilt = tilt; S.soft = soft; S.n1 = n1; S.n2 = n2; S.a1 = h1; S.a2 = h2; S.seed = seed;
        S.amp = amp1; S.breathAmp = br1; S.airAmp = air1;
        S.frame += n;
      }
    }

    /** Sing one note. ``joined``: it follows the last without a break; ``joinNext``: so does the next. */
    function sing(when, seconds, midi, level, sounds, { joined = false, joinNext = false } = {}) {
      const hz = 440 * Math.pow(2, (midi - 69) / 12), end = when + seconds;
      const startFrame = Math.round(when * rate), endFrame = Math.max(startFrame + 1, Math.round(end * rate));
      // A short gap is sung through (the voice is silent there); after a long one the singer starts afresh.
      if (startFrame - S.frame > rate * 0.1 || S.frame === 0) {
        for (const p of all) settleAll(p, when);
        S.frame = startFrame; S.amp = 0; S.breathAmp = 0; S.airAmp = 0; S.y.fill(0);
      }
      const loud = 0.3 * level;
      const [first, second] = sounds.vowels.map((v) => vowelAt(v, hz));
      slide(P.level, evenness(first, hz), when, joined ? 0.03 : 0.002);
      const onset = sounds.onset.map((name) => CONSONANTS[name]).filter(Boolean);
      const coda = sounds.coda.map((name) => CONSONANTS[name]).filter(Boolean);
      // Consonants take a little of the note: each its own time, all together at most a third of it.
      const timeOf = (sound) => sound.time || 0.07, total = (list) => list.reduce((sum, sound) => sum + timeOf(sound), 0);
      const fit = Math.min(1, seconds / (3 * Math.max(0.001, total(onset) + total(coda))));
      const vowelAt0 = when + fit * total(onset), vowelEnd = end - fit * total(coda);
      // Pitch: a quick slide from the note before, as singers do.
      // Through an s, f or t the voice is silent: it moves there unheard, and comes in on the note.
      const unheard = onset.length > 0 && ["stop", "hiss"].includes(onset[0].kind) && !onset[0].voiced;
      if (unheard) slide(P.pitch, Math.log2(hz), when + Math.min(0.02, fit * 0.02), 0.006);
      else slide(P.pitch, Math.log2(hz), when, joined && when - S.frame / rate < 0.05 ? 0.075 : 0.006);
      // Vibrato comes in on a held note.
      slide(P.vib, 0, when, 0.09);
      if (seconds > 0.4) slide(P.vib, 30, when + 0.3, 1.2);
      slide(P.breath, voice.breath * loud, when, 0.06);

      let at = when;
      if (!joined) slide(P.voice, 0, at, 0.004);
      if (!onset.length) {
        shape(at, first, joined ? 0.05 : 0.006);
        slide(P.voice, loud, at, Math.min(0.05, seconds / 4));
      }
      for (const sound of onset) {
        const stop = at + fit * timeOf(sound);
        consonant(sound, at, stop, loud, first, sound === onset[onset.length - 1]);
        at = stop;
      }
      if (onset.length) {
        slide(P.voice, loud, at, 0.03);
        slide(P.air, 0, at, 0.02);
      }
      // A diphthong ("ay", "oi") glides into its second vowel late in the note.
      if (second) shape(vowelAt0 + (vowelEnd - vowelAt0) * 0.55, second, (vowelEnd - vowelAt0) * 0.4);
      at = vowelEnd;
      for (const sound of coda) {
        const stop = Math.min(end, at + fit * timeOf(sound));
        consonant(sound, at, stop, loud, second || first);
        at = stop;
      }
      const release = Math.min(0.06, seconds / 4);
      if (coda.length && coda[coda.length - 1].kind !== "stop") slide(P.voice, loud * 0.5, at, 0.02);
      if (!joinNext) {
        // The voice and its breath stop together, by the end of the note.
        const from = Math.max(at, end - release);
        slide(P.voice, 0, from, release * 0.6);
        slide(P.breath, 0, from, release * 0.6);
        slide(P.vib, 0, from, release);
      }
      slide(P.air, 0, end - 0.01, 0.01);

      // Make the note and play it. A note not followed straight on keeps a little tail.
      const from = S.frame, tail = joinNext ? 0 : Math.round(rate * 0.03);
      const buffer = ctx.createBuffer(1, Math.max(1, endFrame + tail - from), rate), data = buffer.getChannelData(0);
      render(endFrame, data, 0);
      if (tail) {
        render(endFrame + tail, data, endFrame - from);
        for (let k = 0; k < 128 && k < data.length; k += 1) data[data.length - 1 - k] *= k / 128;
      }
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(bus);
      // A start already past (the page was held up) plays from where the sound is now, in time.
      const late = Math.max(0, ctx.currentTime - from / rate);
      source.start(from / rate + late, late);
      playing.add(source);
      source.onended = () => { playing.delete(source); try { source.disconnect(); } catch {} };
    }

    function consonant(sound, from, to, loud, vowel, beforeVowel = false) {
      const length = to - from, locus = PLACE[sound.place] * Math.sqrt(voice.scale);
      if (sound.kind === "glide" || sound.kind === "hum") {
        // A glide (l r w y) starts from its own mouth shape; a hum (m n ŋ) lets only a low sound out by the nose.
        if (sound.kind === "hum") shape(from, [260 * voice.scale, locus, 2500 * voice.scale, 3300 * voice.scale, ...vowel.slice(4)], 0.01, HUM_WIDTHS);
        else shape(from, [...sound.formants.map((f) => f * voice.scale), ...vowel.slice(4)], 0.012);
        slide(P.voice, loud * (sound.kind === "hum" ? 0.75 : 0.8), from, 0.01);
        shape(from + length * 0.55, vowel, length * 0.45);
        return;
      }
      const bent = [vowel[0] * 0.6, locus, ...vowel.slice(2)];
      if (sound.kind === "stop") {
        // A closure (silence, or a murmur for b, d, g), a short burst, then the vowel from the closure.
        slide(P.voice, sound.voiced ? loud * 0.2 : 0, from, 0.012);
        shape(from, [250 * voice.scale, locus, ...vowel.slice(2)], 0.015);
        if (sound.puff && beforeVowel) {
          // t: shut, a sharp tick, then air through the opening mouth until the voice comes in.
          const tick = to - Math.min(sound.puff + 0.012, length * 0.6);
          slide(P.airHz, sound.noise * Math.sqrt(voice.scale), tick - 0.01, 0.003);
          slide(P.airQ, sound.q, tick - 0.01, 0.003);
          slide(P.air, loud * 1.3, tick, 0.004);
          slide(P.air, loud * 0.3, tick + 0.008, 0.015);
          slide(P.air, 0, to - 0.012, 0.015);
          shape(tick, bent, 0.004);
          shape(tick + 0.01, vowel, 0.05);
          return;
        }
        const burst = Math.max(from, to - Math.min(0.025, length / 2));
        slide(P.airHz, sound.noise, Math.max(from, burst - 0.01), 0.003);
        slide(P.airQ, 1.8, Math.max(from, burst - 0.01), 0.003);
        slide(P.air, loud * (sound.voiced ? 0.3 : 0.7), burst, 0.01);
        slide(P.air, 0, burst + 0.008, 0.03);
        shape(to - 0.004, bent, 0.004);
        shape(to, vowel, 0.05);
        return;
      }
      // Hiss (s, f, sh) or breath (h): noise, with a voice under it when voiced.
      slide(P.voice, sound.voiced ? loud * 0.35 : 0, from, 0.01);
      shape(from, bent, 0.015);
      slide(P.airHz, sound.noise * (sound.q ? Math.sqrt(voice.scale) : 1), from, 0.003);
      slide(P.airQ, sound.q || (sound.kind === "breath" ? 0.6 : 2.5), from, 0.003);
      if (sound.kind === "breath") {
        shape(from, vowel, 0.01);
        slide(P.breath, loud * 0.9, from, 0.012);
        slide(P.breath, voice.breath * loud, to, 0.015);
      } else {
        slide(P.air, loud * sound.strength * 3, from, Math.min(0.02, length / 3));
        slide(P.air, 0, Math.max(from, to - 0.015), 0.015);
      }
      shape(to, vowel, 0.04);
    }

    // Stopping fades the voice out first, so the end is not a click either.
    function stop(at = ctx.currentTime) {
      bus.gain.cancelScheduledValues(at);
      bus.gain.setTargetAtTime(0, at, 0.01);
      for (const source of playing) { try { source.stop(at + 0.08); } catch {} }
      setTimeout(() => { try { bus.disconnect(); } catch {} }, Math.max(0, (at - ctx.currentTime) * 1000) + 150);
    }
    return { sing, stop };
  }

  const Singer = { words, solfa, part, SOLFA, VOWELS };
  if (typeof module === "object" && module.exports) module.exports = Singer;
  else window.Singer = Singer;
})();
