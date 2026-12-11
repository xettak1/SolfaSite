// Score playback in the browser (Web Audio API, no plugin or download).
//
// ScorePlayer.play(score, options) plays a NormalizedScore as the API returns it:
// each note event's sounding pitch (written octave + clef shift) at its onset,
// with tied notes joined into one sounding note. Onsets and durations are exact
// fractions of a quarter note ("3/2"), so playback follows the score's rhythm.
//
// options: { bpm = 90, parts = null (all) or [part_id, ...],
//            onMeasure(index), onEnd() }
(function () {
  const STEP = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const LOOKAHEAD_S = 0.6;   // schedule notes this far ahead
  const TICK_MS = 100;       // how often the scheduler wakes

  let ctx = null;
  let session = null;

  const frac = (text) => {
    const [n, d] = String(text).split("/");
    return Number(n) / (d === undefined ? 1 : Number(d));
  };
  const midiOf = (p) => (p.octave + 1) * 12 + STEP[p.step] + (p.alter || 0) + 12 * (p.sounding_octave_shift || 0);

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
    const notes = buildNotes(score, options.parts || null);
    if (!notes.length) { if (options.onEnd) options.onEnd(); return false; }
    const secondsPerQuarter = 60 / (options.bpm || 90);
    const voices = new Set(notes.map((n) => n.part)).size;
    const out = ctx.createGain();
    out.gain.value = 0.9;
    out.connect(ctx.destination);
    const level = 0.32 / Math.sqrt(Math.max(1, voices));
    const measureStarts = (score.measures || []).map((m) => frac(m.start_offset || "0"));
    const origin = ctx.currentTime + 0.1;
    const end = Math.max(...notes.map((n) => n.start + n.length));
    let next = 0, shownMeasure = -1;
    const s = { out, timer: 0, onEnd: options.onEnd };
    session = s;
    const tick = () => {
      if (session !== s) return;
      const horizon = (ctx.currentTime - origin + LOOKAHEAD_S) / secondsPerQuarter;
      while (next < notes.length && notes[next].start <= horizon) {
        const n = notes[next++];
        voice(origin + n.start * secondsPerQuarter, n.length * secondsPerQuarter, n.midi, level, out);
      }
      const nowQ = (ctx.currentTime - origin) / secondsPerQuarter;
      if (options.onMeasure) {
        let index = 0;
        while (index + 1 < measureStarts.length && measureStarts[index + 1] <= nowQ) index++;
        if (index !== shownMeasure && nowQ >= 0) { shownMeasure = index; options.onMeasure(index); }
      }
      if (nowQ > end + 0.1) stop();
    };
    s.timer = setInterval(tick, TICK_MS);
    tick();
    return true;
  }

  window.ScorePlayer = { play, stop, isPlaying: () => session !== null, buildNotes };
})();
