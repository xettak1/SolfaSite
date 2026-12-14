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
//            onMeasure(index), onEnd() }   (index = the bar in the score)
(function () {
  const STEP = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const LOOKAHEAD_S = 0.6;   // schedule notes this far ahead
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
  function buildNotes(score, parts) {
    const wanted = parts ? new Set(parts) : null;
    const open = new Map();
    const notes = [];
    for (const measure of score.measures || []) {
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
          const note = { start, length, midi, part: e.part_id };
          notes.push(note);
          if (e.tie === "start" || e.tie === "continue") open.set(key, note);
          continue;
        }
        if (e.tie === "stop") open.delete(key);
      }
    }
    return notes.sort((a, b) => a.start - b.start);
  }

  // Notes with their played start and length (quarters) and loudness (1 = mf).
  function performance(score, parts) {
    const played = unroll(score);
    const notes = buildNotes(played.score, parts);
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
    env.gain.setValueAtTime(gainLevel * 0.8, when + Math.max(0.02, seconds - release));
    env.gain.linearRampToValueAtTime(0, when + seconds);
    osc.start(when); overtone.start(when);
    osc.stop(when + seconds + 0.02); overtone.stop(when + seconds + 0.02);
  }

  function stop() {
    if (!session) return;
    clearInterval(session.timer);
    session.out.gain.cancelScheduledValues(ctx.currentTime);
    session.out.gain.setValueAtTime(0, ctx.currentTime);
    session.out.disconnect();
    const done = session.onEnd;
    session = null;
    if (done) done();
  }

  function play(score, options = {}) {
    stop();
    ctx = ctx || new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === "suspended") ctx.resume();
    const { notes, barStarts, from } = performance(score, options.parts || null);
    if (!notes.length) { if (options.onEnd) options.onEnd(); return false; }
    const secondsPerQuarter = 60 / (options.bpm || 90);
    const voices = new Set(notes.map((n) => n.part)).size;
    const out = ctx.createGain();
    out.gain.value = 0.9;
    out.connect(ctx.destination);
    const base = 0.32 / Math.sqrt(Math.max(1, voices));
    const origin = ctx.currentTime + 0.1;
    const end = Math.max(...notes.map((n) => n.at + n.hold));
    let next = 0, shownMeasure = -1;
    const s = { out, timer: 0, onEnd: options.onEnd };
    session = s;
    const tick = () => {
      if (session !== s) return;
      const horizon = (ctx.currentTime - origin + LOOKAHEAD_S) / secondsPerQuarter;
      while (next < notes.length && notes[next].at <= horizon) {
        const n = notes[next++];
        voice(origin + n.at * secondsPerQuarter, n.hold * secondsPerQuarter, n.midi, Math.min(0.6, base * n.level), out);
      }
      const nowQ = (ctx.currentTime - origin) / secondsPerQuarter;
      if (options.onMeasure) {
        let index = 0;
        while (index + 1 < barStarts.length && barStarts[index + 1] <= nowQ) index++;
        if (index !== shownMeasure && nowQ >= 0) { shownMeasure = index; options.onMeasure(from[index]); }
      }
      if (nowQ > end + 0.1) stop();
    };
    s.timer = setInterval(tick, TICK_MS);
    tick();
    return true;
  }

  window.ScorePlayer = { play, stop, isPlaying: () => session !== null, buildNotes, playOrder, unroll, performance };
})();
