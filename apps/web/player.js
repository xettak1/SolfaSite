// Score playback in the browser (Web Audio API, no plugin or download).
//
// ScorePlayer.play(score, options) plays a NormalizedScore as the API returns it:
// each note event's sounding pitch (written octave + clef shift) at its onset,
// with tied notes joined into one sounding note. Onsets and durations are exact
// fractions of a quarter note ("3/2"), so playback follows the score's rhythm.
//
// The music is played the way a performer reads it:
// - Repeats: at a repeat sign the music goes back to the last start-repeat (or
//   the beginning) once, and on the way round the 2nd-time bars are played
//   instead of the 1st-time bars. A 1st-time ending with no repeat sign
//   (printed sol-fa sheets mark only the endings) repeats at its last bar.
// - D.C. / D.S.: go back to the beginning / the segno; on that pass repeats are
//   not taken again, the last ending is played, "Fine" ends the piece and
//   "To Coda" jumps to the coda.
// - Dynamics (pp ... ff) set the loudness of their voice (or all voices);
//   crescendo / diminuendo (hairpins or "cresc." / "dim.") change it gradually.
// - A fermata holds its notes longer before the music goes on.
//
// options: { bpm = 90, parts = null (all) or [part_id, ...],
//            singing = "none" | "ah" | "solfa" | "words", instrument = "none" | "plain" | "piano" | "epiano" | "organ" | "guitar" | "strings" | "flute" | "clarinet" | "trumpet"
//            (both at once: the instrument plays softly under the voices; the older
//            sound = "plain" | "piano" | "organ" | "choir" | "solfa" | "words" picks one of them),
//            mix = { S, A, T, B: loudness, 0 = silent, 1 = as written },
//            countIn = false, metronome = false, loop = false,
//            dohAt(index) = pitch class of doh in a bar (for singing sol-fa),
//            onMeasure(index), onEnd() }   (index = the bar in the score)
//
// "solfa" sings each note's sol-fa name; "words" sings the words under it. A voice
// with no words of its own sings those of a voice that starts a note at the same
// time; a note left over holds the vowel of the syllable before. On the second time
// through a repeat the second verse is sung.
(function () {
  const STEP = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const LOOKAHEAD_S = 1.2;   // schedule notes this far ahead (a busy or hidden tab wakes late)
  const TICK_MS = 100;       // how often the scheduler wakes
  const DYNAMIC_LEVEL = {
    pppp: 0.2, ppp: 0.28, pp: 0.38, p: 0.5, mp: 0.68, mf: 0.85, f: 1, ff: 1.18, fff: 1.32, ffff: 1.42,
    sf: 1.1, sfz: 1.15, sffz: 1.25, fz: 1.1, rf: 1.05, rfz: 1.1, fp: 0.5, sfp: 0.5, pf: 1,
  };
  const DEFAULT_LEVEL = 0.85;  // mezzo-forte until the score says otherwise

  let ctx = null;
  let session = null;

  const frac = (text) => {
    const [n, d] = String(text).split("/");
    return Number(n) / (d === undefined ? 1 : Number(d));
  };
  const midiOf = (p) => (p.octave + 1) * 12 + STEP[p.step] + (p.alter || 0) + 12 * (p.sounding_octave_shift || 0);
  const hasMark = (m, kind, value) => (m.markings || []).some((mk) => mk.kind === kind && (value === undefined || mk.value === value));

  // Bar indices in the order they are played (repeats, endings, D.C./D.S., Fine, Coda).
  function playOrder(measures) {
    const n = measures.length;
    const ending = (i) => (i >= 0 && i < n ? measures[i].repeat_ending || null : null);
    const ends = measures.map((m) => !!m.repeat_end);
    for (let i = 0; i < n; i++) {
      if (ending(i) !== 1 || ending(i + 1) === 1) continue;  // last bar of a 1st-time group
      let j = i, marked = false;
      while (j >= 0 && ending(j) === 1) { marked = marked || ends[j]; j--; }
      if (!marked) ends[i] = true;
    }
    const segno = measures.findIndex((m) => hasMark(m, "segno"));
    const order = [], repeated = new Set();
    let start = 0, second = false, jumped = false, i = 0, guard = 0;
    while (i < n && guard++ < n * 6) {
      const m = measures[i];
      if (m.repeat_start && !second && !jumped) start = i;
      // On the way round (and after D.C./D.S.) the 1st-time bars are passed over.
      if ((second || jumped) && ending(i) === 1) { i++; continue; }
      order.push(i);
      if (jumped && hasMark(m, "jump", "fine")) break;
      if (jumped && hasMark(m, "jump", "tocoda")) {
        const coda = measures.findIndex((x, k) => k > i && hasMark(x, "coda"));
        if (coda > i) { i = coda; continue; }
      }
      if (!jumped && ends[i] && !repeated.has(i)) { repeated.add(i); second = true; i = start; continue; }
      const leavesSecondEnding = second && ending(i) !== null && ending(i) !== 1 && ending(i + 1) !== ending(i);
      if (second && ((ends[i] && ending(i) === null) || leavesSecondEnding)) { second = false; start = i + 1; }
      if (!jumped && (hasMark(m, "jump", "dacapo") || hasMark(m, "jump", "dalsegno"))) {
        jumped = true; second = false;
        i = hasMark(m, "jump", "dalsegno") && segno >= 0 ? segno : 0;
        continue;
      }
      i++;
    }
    return order;
  }

  // The score laid out in playing order: repeated bars appear again, later in time.
  // Returns { score, from, marks } where from[k] is the score bar the k-th played
  // bar is, and marks are the markings at their played time (quarters).
  function unroll(score) {
    const measures = score.measures || [];
    const starts = measures.map((m) => frac(m.start_offset || "0"));
    const lengthOf = (i) => {
      if (i + 1 < measures.length) return starts[i + 1] - starts[i];
      const ends = (measures[i].events || []).map((e) => frac(e.onset) + frac(e.duration));
      const ts = measures[i].time_signature;
      return Math.max(ts ? (4 * ts.numerator) / ts.denominator : 0, ...ends.map((x) => x - starts[i]));
    };
    const order = playOrder(measures);
    const marks = [];
    let clock = starts[0] || 0;
    const out = order.map((index) => {
      const m = measures[index], shift = clock - starts[index];
      for (const mk of m.markings || []) marks.push({ ...mk, time: clock + frac(mk.offset || "0") });
      const copy = { ...m, start_offset: String(clock), events: (m.events || []).map((e) => ({ ...e, onset: String(frac(e.onset) + shift) })) };
      clock += lengthOf(index);
      return copy;
    });
    return { score: { ...score, measures: out }, from: order, marks };
  }

  // Loudness over time for one voice: dynamics jump, hairpins and cresc./dim. ramp.
  function loudness(marks, partId) {
    const mine = marks.filter((mk) => !mk.part_id || mk.part_id === partId).sort((a, b) => a.time - b.time);
    const isGrowth = (mk) => (mk.kind === "wedge" && mk.value !== "stop") || (mk.kind === "words" && /^(cresc|dim|decresc)/i.test(mk.value));
    const points = [{ time: 0, level: DEFAULT_LEVEL, ramp: false }];
    let level = DEFAULT_LEVEL;
    for (let k = 0; k < mine.length; k++) {
      const mk = mine[k];
      if (mk.kind === "dynamic" && DYNAMIC_LEVEL[mk.value] !== undefined) {
        level = DYNAMIC_LEVEL[mk.value];
        points.push({ time: mk.time, level, ramp: false });
      } else if (isGrowth(mk)) {
        const louder = mk.value === "crescendo" || /^cresc/i.test(mk.value);
        const stop = mine.slice(k + 1).find((x) => (x.kind === "wedge" && x.value === "stop") || x.kind === "dynamic" || isGrowth(x));
        const until = stop ? stop.time : mk.time + 8;
        const next = mine.slice(k + 1).find((x) => x.kind === "dynamic" && x.time >= until - 1e-6 && x.time <= until + 4 && DYNAMIC_LEVEL[x.value] !== undefined);
        const target = next ? DYNAMIC_LEVEL[next.value] : Math.max(0.2, Math.min(1.42, level * (louder ? 1.4 : 0.65)));
        points.push({ time: mk.time, level, ramp: false });
        points.push({ time: Math.max(until, mk.time + 0.25), level: target, ramp: true });
        level = target;
      }
    }
    points.sort((a, b) => a.time - b.time);
    return (t) => {
      let k = 0;
      while (k + 1 < points.length && points[k + 1].time <= t) k++;
      const here = points[k], next = points[k + 1];
      if (next && next.ramp && next.time > here.time) return here.level + (next.level - here.level) * ((t - here.time) / (next.time - here.time));
      return here.level;
    };
  }

  // Fermatas: every note struck under one is held longer, and what follows waits.
  // Returns a function mapping score time to played time.
  function fermataWarp(notes, marks) {
    const holds = [];
    for (const mk of marks.filter((x) => x.kind === "fermata")) {
      const under = notes.filter((n) => Math.abs(n.start - mk.time) < 1e-6);
      const length = Math.max(1, ...under.map((n) => n.length));
      if (holds.some((h) => Math.abs(h.at - (mk.time + length)) < 1e-6)) continue;
      holds.push({ at: mk.time + length, extra: Math.max(0.75, length * 0.6) });
    }
    return (t) => t + holds.reduce((sum, h) => sum + (h.at <= t + 1e-6 ? h.extra : 0), 0);
  }

  // One sounding note per tie chain: a "stop"/"continue" event extends the
  // open note of the same part and pitch instead of striking again.
  function buildNotes(score, parts, from = null) {
    const wanted = parts ? new Set(parts) : null;
    const open = new Map();
    const notes = [];
    const passes = new Map();
    (score.measures || []).forEach((measure, played) => {
      const bar = from ? from[played] : played;
      const pass = from ? (passes.get(bar) || 0) + 1 : 1;
      passes.set(bar, pass);
      for (const e of measure.events || []) {
        if (e.kind !== "note" || !e.pitch || e.grace) continue;
        if (wanted && !wanted.has(e.part_id)) continue;
        const midi = midiOf(e.pitch);
        const start = frac(e.onset), length = frac(e.duration);
        const key = `${e.part_id}|${e.voice_id || ""}|${midi}`;
        const tied = (e.tie === "stop" || e.tie === "continue") && open.get(key);
        if (tied && Math.abs(tied.start + tied.length - start) < 1e-6) {
          tied.length += length;
        } else {
          const note = { start, length, midi, part: e.part_id, bar, pass, words: wordsOf(e) };
          notes.push(note);
          if (e.tie === "start" || e.tie === "continue") open.set(key, note);
          continue;
        }
        if (e.tie === "stop") open.delete(key);
      }
    });
    return notes.sort((a, b) => a.start - b.start);
  }

  // A note's words by verse: { 1: "Yɛ", 2: "dɔ" }.
  function wordsOf(e) {
    const found = {};
    if (e.lyric) found[1] = e.lyric;
    for (const more of e.more_lyrics || []) if (more.text) found[more.verse] = more.text;
    return found;
  }
  // What each note sings, in the singing sounds: its sol-fa name, or the words of its verse.
  function syllables(notes, sound, dohAt) {
    if (sound === "solfa") {
      const NAMES = ["d", "de", "r", "ma", "m", "f", "fe", "s", "se", "l", "ta", "t"];
      for (const n of notes) n.sing = window.Singer.solfa(NAMES[(((n.midi - (dohAt ? dohAt(n.bar) : 0)) % 12) + 12) % 12]);
      return;
    }
    if (sound !== "words") {
      for (const n of notes) n.sing = window.Singer.words(sound === "choir" ? "ah" : "");
      return;
    }
    const verse = (n) => {
      const have = Object.keys(n.words).map(Number);
      return have.includes(n.pass) ? n.pass : have.includes(1) ? 1 : null;
    };
    // The main words are those of the part with the most words (the top voice). Every part sings
    // them, except in a bar where it has words of its own. A part holding a note keeps its syllable
    // while the others go on; when it moves again it joins them on the syllable being sung then.
    const count = new Map();
    for (const n of notes) if (verse(n) !== null) count.set(n.part, (count.get(n.part) || 0) + 1);
    const main = [...count].sort((x, y) => y[1] - x[1])[0]?.[0];
    const own = new Set(notes.filter((n) => n.part !== main && verse(n) !== null).map((n) => `${n.part}|${n.bar}|${n.pass}`));
    const lead = notes.filter((n) => n.part === main).sort((x, y) => x.start - y.start);
    // The main part's syllable sounding at a moment: the last one begun at or before it, while its
    // notes (and the slur after it) still sound. null when the main part rests.
    const syllableAt = (time) => {
      const sounding = lead.find((m) => m.start <= time + 1e-9 && time < m.start + m.length - 1e-9);
      if (!sounding) return null;
      let found = null;
      for (const m of lead) { if (m.start > sounding.start + 1e-9) break; if (verse(m) !== null) found = m; }
      return found;
    };
    const struck = new Map();  // any part's words struck at a moment (where the main part rests)
    for (const n of notes) {
      const key = `${n.start}|${n.pass}`;
      if (verse(n) !== null && !struck.has(key)) struck.set(key, n.words[verse(n)]);
    }
    const last = new Map(), joined = new Map();  // per part: what it sang, and the main syllable it is on
    const carry = (n) => {
      const before = last.get(n.part);
      return before ? { onset: [], vowels: before.vowels.slice(-1), coda: [] } : window.Singer.words("ah");
    };
    for (const n of [...notes].sort((x, y) => x.start - y.start)) {
      const v = verse(n);
      if (n.part === main || own.has(`${n.part}|${n.bar}|${n.pass}`)) {
        // Its own words; a note with no syllable carries on the vowel before it (a slur).
        n.sing = v !== null ? window.Singer.words(n.words[v]) : carry(n);
        if (v !== null) last.set(n.part, n.sing);
        continue;
      }
      const syllable = syllableAt(n.start);
      if (syllable) {
        if (joined.get(n.part) === syllable) { n.sing = carry(n); continue; }  // still on it: a slur
        n.sing = window.Singer.words(syllable.words[verse(syllable)]);
        joined.set(n.part, syllable);
        last.set(n.part, n.sing);
        continue;
      }
      const text = struck.get(`${n.start}|${n.pass}`);
      n.sing = text ? window.Singer.words(text) : carry(n);
      if (text) last.set(n.part, n.sing);
    }
  }

  // Notes with their played start and length (quarters) and loudness (1 = mf).
  function performance(score, parts) {
    const played = unroll(score);
    const notes = buildNotes(played.score, parts, played.from);
    const warp = fermataWarp(notes, played.marks);
    const curves = new Map();
    const curve = (part) => {
      if (!curves.has(part)) curves.set(part, loudness(played.marks, part));
      return curves.get(part);
    };
    const timed = notes.map((n) => ({
      ...n,
      at: warp(n.start),
      hold: warp(n.start + n.length) - warp(n.start),
      level: curve(n.part)(n.start) / DEFAULT_LEVEL,
    }));
    const barStarts = played.score.measures.map((m) => warp(frac(m.start_offset || "0")));
    return { notes: timed, barStarts, from: played.from };
  }

  function voice(when, seconds, midi, gainLevel, out) {
    const freq = 440 * Math.pow(2, (midi - 69) / 12);
    const osc = ctx.createOscillator();
    const overtone = ctx.createOscillator();
    const env = ctx.createGain();
    osc.type = "triangle";
    overtone.type = "sine";
    osc.frequency.value = freq;
    overtone.frequency.value = freq * 2;
    const overtoneGain = ctx.createGain();
    overtoneGain.gain.value = 0.15;
    osc.connect(env);
    overtone.connect(overtoneGain).connect(env);
    env.connect(out);
    const release = Math.min(0.08, seconds / 3);
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(gainLevel, when + 0.015);
    env.gain.linearRampToValueAtTime(gainLevel * 0.8, when + Math.max(0.02, seconds - release));
    env.gain.linearRampToValueAtTime(0, when + seconds);
    osc.start(when); overtone.start(when);
    osc.stop(when + seconds + 0.02); overtone.stop(when + seconds + 0.02);
  }

  // A struck string: bright at first, dying away.
  function piano(when, seconds, midi, gainLevel, out) {
    const freq = 440 * Math.pow(2, (midi - 69) / 12), env = ctx.createGain(), tone = ctx.createBiquadFilter();
    tone.type = "lowpass";
    tone.frequency.setValueAtTime(Math.min(12000, freq * 8), when);
    tone.frequency.exponentialRampToValueAtTime(Math.max(freq * 1.5, 300), when + Math.max(0.3, seconds));
    const ring = Math.max(0.25, Math.min(seconds, 4));
    const silent = struck(env, when, seconds, ring, gainLevel * 1.2, 0.25, 1.2, 0.007);
    for (const [times, level] of [[1, 1], [2, 0.45], [3, 0.2], [4, 0.12]]) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.frequency.value = freq * times * (1 + 0.0004 * times * times);
      g.gain.value = level;
      osc.connect(g).connect(tone);
      osc.start(when);
      osc.stop(silent);
    }
    tone.connect(env).connect(out);
  }
  // Struck or plucked: a quick rise to ``peak``, a fall to ``rest`` of it over ``fall`` seconds,
  // and a short smooth fade when the note is let go. Returns when the sound has died away.
  function struck(env, when, seconds, ring, peak, rest, fall, rise) {
    const off = when + Math.max(rise * 3, Math.min(seconds, ring));
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(peak, when + rise);
    env.gain.exponentialRampToValueAtTime(peak * rest, Math.max(when + rise * 2, Math.min(off, when + fall)));
    env.gain.setTargetAtTime(0, off, 0.025);
    return off + 0.25;
  }
  // Pipes: steady for as long as the note lasts.
  function organ(when, seconds, midi, gainLevel, out) {
    const freq = 440 * Math.pow(2, (midi - 69) / 12), env = ctx.createGain();
    for (const [times, level] of [[0.5, 0.35], [1, 1], [2, 0.5], [3, 0.18], [4, 0.22]]) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.type = "sine";
      osc.frequency.value = freq * times;
      g.gain.value = level * 0.55;
      osc.connect(g).connect(env);
      osc.start(when);
      osc.stop(when + seconds + 0.06);
    }
    env.connect(out);
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(gainLevel, when + 0.03);
    env.gain.setValueAtTime(gainLevel, when + Math.max(0.03, seconds - 0.03));
    env.gain.linearRampToValueAtTime(0, when + seconds + 0.04);
  }
  // --- More instruments, each made from a few oscillators (no recordings) ---------------------------
  const waves = new WeakMap();  // context -> name -> PeriodicWave
  function waveOf(name, harmonics) {
    const made = waves.get(ctx) || new Map();
    waves.set(ctx, made);
    if (!made.has(name)) {
      const real = new Float32Array(harmonics.length + 1), imag = new Float32Array(harmonics.length + 1);
      harmonics.forEach((level, k) => { imag[k + 1] = level; });
      made.set(name, ctx.createPeriodicWave(real, imag));
    }
    return made.get(name);
  }
  const hz = (midi) => 440 * Math.pow(2, (midi - 69) / 12);
  // A slight, slowly growing wobble of the pitch, as players and singers give a long note.
  function vibrato(osc, when, seconds, freq, depth, rate = 5.2) {
    if (seconds < 0.35) return;
    const lfo = ctx.createOscillator(), amount = ctx.createGain();
    lfo.frequency.value = rate;
    amount.gain.setValueAtTime(0, when);
    amount.gain.linearRampToValueAtTime(freq * depth, when + Math.min(0.6, seconds * 0.6));
    lfo.connect(amount).connect(osc.frequency);
    lfo.start(when);
    lfo.stop(when + seconds + 0.1);
  }
  // A held tone: a wave shaped by a filter and an envelope (attack, steady, release).
  function held(when, seconds, freq, gainLevel, out, { wave, attack, release, bright, swell = 0, wobble = 0 }) {
    const osc = ctx.createOscillator(), tone = ctx.createBiquadFilter(), env = ctx.createGain();
    osc.setPeriodicWave(wave);
    osc.frequency.value = freq;
    tone.type = "lowpass";
    tone.frequency.setValueAtTime(Math.min(16000, freq * (swell ? bright / 3 : bright)), when);
    if (swell) tone.frequency.linearRampToValueAtTime(Math.min(16000, freq * bright), when + swell);
    if (wobble) vibrato(osc, when, seconds, freq, wobble);
    osc.connect(tone).connect(env).connect(out);
    const end = when + seconds;
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(gainLevel, when + Math.min(attack, seconds / 2));
    env.gain.setValueAtTime(gainLevel, Math.max(when + Math.min(attack, seconds / 2), end - release));
    env.gain.linearRampToValueAtTime(0, end + 0.02);
    osc.start(when);
    osc.stop(end + 0.05);
  }
  // A blown pipe: few overtones, a soft start and a little breath in the pitch.
  function flute(when, seconds, midi, gainLevel, out) {
    held(when, seconds, hz(midi), gainLevel * 1.1, out,
      { wave: waveOf("flute", [1, 0.25, 0.08, 0.03]), attack: 0.07, release: 0.06, bright: 8, wobble: 0.004 });
  }
  // A reed with a hollow sound: the odd overtones only.
  function clarinet(when, seconds, midi, gainLevel, out) {
    held(when, seconds, hz(midi), gainLevel, out,
      { wave: waveOf("clarinet", [1, 0.02, 0.55, 0.02, 0.3, 0.01, 0.16, 0, 0.08]), attack: 0.04, release: 0.05, bright: 9 });
  }
  // Brass: the tone opens up just after the start.
  function trumpet(when, seconds, midi, gainLevel, out) {
    held(when, seconds, hz(midi), gainLevel * 0.9, out, {
      wave: waveOf("trumpet", [1, 0.85, 0.7, 0.55, 0.42, 0.3, 0.22, 0.15, 0.1, 0.07]),
      attack: 0.035, release: 0.05, bright: 7, swell: 0.08, wobble: 0.003,
    });
  }
  // Bowed strings: two players a little apart in pitch, a slow start.
  function strings(when, seconds, midi, gainLevel, out) {
    const wave = waveOf("strings", Array.from({ length: 14 }, (_, k) => 1 / (k + 1)));
    for (const cents of [-6, 6]) {
      held(when, seconds, hz(midi) * Math.pow(2, cents / 1200), gainLevel * 0.55, out,
        { wave, attack: 0.14, release: 0.12, bright: 5, wobble: 0.005 });
    }
  }
  // A plucked string: bright at first, then mellow and dying away.
  function guitar(when, seconds, midi, gainLevel, out) {
    const freq = hz(midi), osc = ctx.createOscillator(), tone = ctx.createBiquadFilter(), env = ctx.createGain();
    const ring = Math.max(0.3, Math.min(seconds + 0.25, 3));
    osc.setPeriodicWave(waveOf("guitar", Array.from({ length: 16 }, (_, k) => Math.sin((k + 1) * 0.6) / (k + 1))));
    osc.frequency.value = freq;
    tone.type = "lowpass";
    tone.Q.value = 1.5;
    tone.frequency.setValueAtTime(Math.min(14000, freq * 12), when);
    tone.frequency.exponentialRampToValueAtTime(Math.max(freq * 1.5, 250), when + ring);
    osc.connect(tone).connect(env).connect(out);
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(gainLevel * 1.3, when + 0.006);
    env.gain.exponentialRampToValueAtTime(gainLevel * 0.05, when + ring);
    env.gain.linearRampToValueAtTime(0, when + ring + 0.05);
    osc.start(when);
    osc.stop(when + ring + 0.1);
  }
  // An electric piano: a bell-like tine over a soft, round tone that fades.
  function epiano(when, seconds, midi, gainLevel, out) {
    const freq = hz(midi), carrier = ctx.createOscillator(), modulator = ctx.createOscillator();
    const depth = ctx.createGain(), env = ctx.createGain(), ring = Math.max(0.3, Math.min(seconds + 0.15, 3.5));
    carrier.frequency.value = freq;
    modulator.frequency.value = freq;
    depth.gain.setValueAtTime(freq * 2.2, when);
    depth.gain.exponentialRampToValueAtTime(freq * 0.15, when + 0.5);
    modulator.connect(depth).connect(carrier.frequency);
    carrier.connect(env).connect(out);
    const tine = ctx.createOscillator(), tineEnv = ctx.createGain();
    tine.frequency.value = freq * 7;
    tineEnv.gain.setValueAtTime(0, when);
    tineEnv.gain.linearRampToValueAtTime(gainLevel * 0.12, when + 0.004);
    tineEnv.gain.exponentialRampToValueAtTime(0.0001, when + 0.25);
    tine.connect(tineEnv).connect(out);
    const silent = struck(env, when, seconds, ring, gainLevel * 1.1, 0.3, 1.5, 0.006);
    for (const o of [carrier, modulator, tine]) { o.start(when); o.stop(silent); }
  }
  const INSTRUMENTS = { plain: voice, piano, epiano, organ, guitar, strings, flute, clarinet, trumpet };

  // A short tick for counting in and for the metronome.
  function click(when, first, out) {
    const osc = ctx.createOscillator(), env = ctx.createGain();
    osc.frequency.value = first ? 1500 : 1000;
    osc.connect(env).connect(out);
    env.gain.setValueAtTime(0, when);
    env.gain.linearRampToValueAtTime(first ? 0.35 : 0.22, when + 0.002);
    env.gain.exponentialRampToValueAtTime(0.001, when + 0.06);
    osc.start(when);
    osc.stop(when + 0.08);
  }
  // Beats of the played bars, in quarters: a dotted quarter in 6/8, 9/8 and 12/8.
  function beatsOf(score, barStarts) {
    const beats = [];
    (score.measures || []).forEach((m, k) => {
      const ts = m.time_signature || { numerator: 4, denominator: 4 };
      const compound = ts.denominator === 8 && ts.numerator % 3 === 0 && ts.numerator > 3;
      const beat = (4 / ts.denominator) * (compound ? 3 : 1);
      const end = k + 1 < barStarts.length ? barStarts[k + 1] : barStarts[k] + (4 * ts.numerator) / ts.denominator;
      for (let t = barStarts[k], n = 0; t < end - 1e-6; t += beat, n += 1) beats.push({ at: t, first: n === 0 });
    });
    return beats;
  }

  function stop() {
    if (!session) return;
    clearTimeout(session.again);
    const now = ctx.currentTime, out = session.out;
    for (const singer of session.singers || []) singer.stop(now);
    clearInterval(session.timer);
    // A short fade, not a cut: a cut is heard as a click (also when a change starts the music again).
    out.gain.cancelScheduledValues(now);
    out.gain.setValueAtTime(out.gain.value, now);
    out.gain.linearRampToValueAtTime(0, now + 0.04);
    setTimeout(() => { try { out.disconnect(); } catch {} }, 150);
    const done = session.onEnd;
    session = null;
    if (done) done();
  }

  // What sings and what plays, from the options (the older single ``sound`` too).
  function sounds(options) {
    if (options.singing || options.instrument) {
      return { singing: options.singing || "none", instrument: options.instrument || "none" };
    }
    const sound = options.sound || "plain", sings = { choir: "ah", solfa: "solfa", words: "words" }[sound];
    return sings ? { singing: sings, instrument: "none" } : { singing: "none", instrument: sound };
  }

  // Everything that will sound, in quarters from the first note: notes, clicks, bar starts.
  function arrange(score, options) {
    const { singing, instrument } = sounds(options), sung = singing !== "none" && !!window.Singer;
    const roles = new Map((score.parts || []).map((p) => [p.part_id, p.voice_role]));
    const mixOf = (part) => { const level = options.mix?.[roles.get(part) || part]; return level === undefined ? 1 : level; };
    const whole = performance(score, options.parts || null);
    // Carrying on from a played bar (after a change while playing): the music from there.
    const resume = Math.max(0, Math.min(options.resume || 0, whole.barStarts.length - 1)), t0 = whole.barStarts[resume] || 0;
    const barStarts = whole.barStarts.slice(resume).map((t) => t - t0), from = whole.from.slice(resume);
    const notes = whole.notes.filter((n) => mixOf(n.part) > 0 && n.at >= t0 - 1e-6).map((n) => (t0 ? { ...n, at: n.at - t0 } : n));
    if (!notes.length) return null;
    if (sung) syllables(notes, singing === "ah" ? "choir" : singing, options.dohAt);
    // Counting in: one full bar of beats before the music (before a pickup, too).
    const ts = (score.measures || [])[0]?.time_signature || { numerator: 4, denominator: 4 };
    const compound = ts.denominator === 8 && ts.numerator % 3 === 0 && ts.numerator > 3;
    const beat = (4 / ts.denominator) * (compound ? 3 : 1), lead = options.countIn && !resume ? (4 * ts.numerator) / ts.denominator : 0;
    const clicks = [];
    for (let t = 0; t < lead - 1e-6; t += beat) clicks.push({ at: t - lead, first: t === 0 });
    if (options.metronome) {
      clicks.push(...beatsOf(unroll(score).score, whole.barStarts).filter((c) => c.at >= t0 - 1e-6).map((c) => ({ ...c, at: c.at - t0 })));
    }
    clicks.sort((x, y) => x.at - y.at);
    return {
      instrument: sung || instrument !== "none" ? instrument : "plain", sung, roles, mixOf, notes, clicks, barStarts, from, lead, resume,
      secondsPerQuarter: 60 / (options.bpm || 90),
      base: 0.5 / Math.sqrt(Math.max(1, new Set(notes.map((n) => n.part)).size)),
      // Under the voices an instrument plays softly; alone, at its usual level.
      under: (sung ? 0.12 : 0.32) / Math.sqrt(Math.max(1, new Set(notes.map((n) => n.part)).size)),
      end: Math.max(...notes.map((n) => n.at + n.hold)),
    };
  }

  // Puts the sounds up to a time (in quarters) into ``ctx``, starting ``origin`` seconds in.
  function scheduler(plan, out, origin) {
    const { notes, clicks, secondsPerQuarter: spq } = plan;
    const singers = [], lanes = new Map();
    // Each sung part has its singers; a chord within one part takes one singer a note.
    const singerFor = (n) => {
      const list = lanes.get(n.part) || [];
      lanes.set(n.part, list);
      // The singer whose note ends just as this one starts carries on into it; otherwise any free one.
      let lane = list.find((l) => l.last && Math.abs(l.free - n.at) < 1e-6) || list.find((l) => l.free <= n.at + 1e-6);
      if (!lane) {
        lane = { free: 0, last: null, singer: window.Singer.part(ctx, plan.roles.get(n.part) || "T", out) };
        singers.push(lane.singer);
        list.push(lane);
      }
      return lane;
    };
    let next = 0, nextClick = 0;
    function upTo(horizon) {
      while (nextClick < clicks.length && clicks[nextClick].at <= horizon) {
        const c = clicks[nextClick++];
        click(origin + c.at * spq, c.first, out);
      }
      while (next < notes.length && notes[next].at <= horizon) {
        const n = notes[next++], when = origin + n.at * spq, seconds = n.hold * spq;
        if (when < ctx.currentTime) continue;  // too late to start cleanly (the page was held up)
        if (plan.instrument !== "none") {
          const played = Math.min(0.6, plan.under * n.level) * plan.mixOf(n.part);
          (INSTRUMENTS[plan.instrument] || voice)(when, seconds, n.midi, played, out);
        }
        if (!plan.sung) continue;
        const level = Math.min(0.6, plan.base * n.level) * plan.mixOf(n.part);
        const lane = singerFor(n);
        const joined = lane.last !== null && Math.abs(lane.last.at + lane.last.hold - n.at) < 1e-6;
        // Whether the next note of this part follows on, so the voice need not stop.
        const after = notes.slice(next).find((m) => m.part === n.part);
        const joinNext = !!after && Math.abs(n.at + n.hold - after.at) < 1e-6 && !after.sing.onset.some((c) => "ptkbdg".includes(c));
        lane.singer.sing(when, seconds, n.midi, level, n.sing, { joined, joinNext });
        lane.last = n;
        lane.free = n.at + n.hold;
      }
    }
    return { upTo, singers };
  }

  // The bar being played now, counted in played order from the start (repeats counted);
  // null when nothing plays. ``play(score, { ...options, resume: position() })`` carries on.
  function position() { return session ? session.played || 0 : null; }

  function play(score, options = {}) {
    stop();
    // "playback": larger sound buffers, so a busy computer does not break the sound up.
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)({ latencyHint: "playback" });
    if (ctx.state === "suspended") ctx.resume();
    const plan = arrange(score, options);
    if (!plan) { if (options.onEnd) options.onEnd(); return false; }
    const { secondsPerQuarter, barStarts, from, end } = plan;
    const out = master(ctx);
    const origin = ctx.currentTime + 0.1 + plan.lead * secondsPerQuarter;
    const work = scheduler(plan, out, origin);
    let shownMeasure = -1;
    const s = { out, timer: 0, onEnd: options.onEnd, singers: work.singers, again: 0, played: plan.resume };
    session = s;
    const tick = () => {
      if (session !== s) return;
      work.upTo((ctx.currentTime - origin + LOOKAHEAD_S) / secondsPerQuarter);
      const nowQ = (ctx.currentTime - origin) / secondsPerQuarter;
      let index = 0;
      while (index + 1 < barStarts.length && barStarts[index + 1] <= nowQ) index++;
      if (index !== shownMeasure && nowQ >= 0) {
        shownMeasure = index;
        s.played = plan.resume + index;
        if (options.onMeasure) options.onMeasure(from[index]);
      }
      if (nowQ > end + 0.1) {
        if (!options.loop) { stop(); return; }
        // Again from the start, after a short breath.
        clearInterval(s.timer);
        s.timer = 0;
        for (const singer of work.singers) singer.stop();
        s.again = setTimeout(() => { if (session === s) { session = null; play(score, { ...options, resume: 0 }); } }, 600);
      }
    };
    s.timer = setInterval(tick, TICK_MS);
    tick();
    return true;
  }

  // The last stage before the speakers: a limiter, so loud voices and the click never crackle.
  function master(context) {
    const out = context.createGain(), limit = context.createDynamicsCompressor();
    out.gain.value = 0.75;
    limit.threshold.value = -8;
    limit.knee.value = 6;
    limit.ratio.value = 12;
    limit.attack.value = 0.004;
    limit.release.value = 0.25;
    out.connect(limit).connect(context.destination);
    return out;
  }

  // The whole piece made at once, not played: an AudioBuffer (for saving as a file).
  async function render(score, options = {}, rate = 22050) {
    const plan = arrange(score, options);
    if (!plan) return null;
    const seconds = (plan.lead + plan.end) * plan.secondsPerQuarter + 1.5;
    const offline = new OfflineAudioContext(1, Math.ceil(seconds * rate), rate);
    const live = ctx;
    ctx = offline;
    try {
      const out = master(offline);
      scheduler(plan, out, 0.1 + plan.lead * plan.secondsPerQuarter).upTo(Infinity);
    } finally { ctx = live; }
    return offline.startRendering();
  }
  // An AudioBuffer as a WAV file (16-bit, one channel).
  function wav(buffer) {
    const data = buffer.getChannelData(0), bytes = new DataView(new ArrayBuffer(44 + data.length * 2));
    const text = (at, value) => [...value].forEach((ch, k) => bytes.setUint8(at + k, ch.charCodeAt(0)));
    text(0, "RIFF"); bytes.setUint32(4, 36 + data.length * 2, true); text(8, "WAVEfmt ");
    bytes.setUint32(16, 16, true); bytes.setUint16(20, 1, true); bytes.setUint16(22, 1, true);
    bytes.setUint32(24, buffer.sampleRate, true); bytes.setUint32(28, buffer.sampleRate * 2, true);
    bytes.setUint16(32, 2, true); bytes.setUint16(34, 16, true); text(36, "data"); bytes.setUint32(40, data.length * 2, true);
    for (let k = 0; k < data.length; k += 1) bytes.setInt16(44 + k * 2, Math.max(-1, Math.min(1, data[k])) * 32767, true);
    return new Blob([bytes], { type: "audio/wav" });
  }

  window.ScorePlayer = { play, stop, position, render, wav, isPlaying: () => session !== null, buildNotes, playOrder, unroll, performance, syllables };
})();
