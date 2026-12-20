// Chord hints for the composer: which notes of one voice make a good chord with
// what the other voices sing at the same moment. Advice only; it never changes
// the song. Pitches are MIDI numbers, chords are counted in semitones above doh.
const Harmony = (function () {
  const ORDER = ["S", "A", "T", "B"];
  const DOH = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
  const NOTES = { d: 0, de: 1, ra: 1, r: 2, re: 3, ma: 3, m: 4, f: 5, fe: 6, ba: 6, s: 7, se: 8, lo: 8, l: 9, le: 10, ta: 10, t: 11 };
  const NAMES = ["d", "de", "r", "ma", "m", "f", "fe", "s", "se", "l", "ta", "t"];
  // Comfortable for a choir, and the middle a voice starts from.
  const RANGE = { S: [60, 81, 70], A: [55, 74, 64], T: [48, 69, 57], B: [40, 62, 50] };
  // Tones from the root up (root, third, fifth, seventh). ``own``: the note outside the scale
  // that gives the chord away; it is offered only where somebody sings that note already.
  const CHORDS = [
    { id: "I", tones: [0, 4, 7], usual: 1 },
    { id: "V", tones: [7, 11, 2], usual: 0.9 },
    { id: "IV", tones: [5, 9, 0], usual: 0.85 },
    { id: "ii", tones: [2, 5, 9], usual: 0.6 },
    { id: "vi", tones: [9, 0, 4], usual: 0.6 },
    { id: "V7", tones: [7, 11, 2, 5], usual: 0.55 },
    { id: "iii", tones: [4, 7, 11], usual: 0.2 },
    { id: "vii°", tones: [11, 2, 5], usual: 0.1 },
    { id: "II7", tones: [2, 6, 9, 0], usual: 0.5, own: 6 },
    { id: "I7", tones: [0, 4, 7, 10], usual: 0.5, own: 10 },
    { id: "III7", tones: [4, 8, 11, 2], usual: 0.5, own: 8 },
  ];
  // How well one chord leads to the next, where it matters.
  const LEADS = {
    V: { I: 0.4, vi: 0.15, IV: -0.4, ii: -0.4 }, V7: { I: 0.6, vi: 0.2, IV: -0.4, ii: -0.4 }, "vii°": { I: 0.5 },
    IV: { V: 0.3, V7: 0.3, I: 0.25 }, ii: { V: 0.4, V7: 0.4, I: -0.2 }, vi: { ii: 0.25, IV: 0.25, V: 0.1 }, iii: { vi: 0.3, IV: 0.2 },
    II7: { V: 0.6, V7: 0.5 }, I7: { IV: 0.6 }, III7: { vi: 0.6 },
  };
  const pc = (pitch, doh) => (((pitch - doh) % 12) + 12) % 12;
  const dohOf = (name) => (DOH[name[0]] + (name[1] === "#" ? 1 : name[1] === "b" ? 11 : 0)) % 12;
  // The doh written without a mark: from middle C up for soprano and alto, an octave lower for tenor and bass.
  const plainDoh = (doh, voice) => 60 + dohOf(doh) - (voice === "T" || voice === "B" ? 12 : 0);
  // The doh in a bar: the last key set at or before it, else the song's.
  function dohAt(song, bar) {
    for (let n = Math.min(bar, song.bars.length - 1); n >= 0; n -= 1) if (song.bars[n].doh) return song.bars[n].doh;
    return song.doh;
  }
  // The time in a bar, as [beats, beat type]: the last one set at or before it, else the song's.
  function timeAt(song, bar) {
    for (let n = Math.min(bar, song.bars.length - 1); n >= 0; n -= 1) if (song.bars[n].time) return song.bars[n].time.split("/").map(Number);
    return [song.beats, song.beat_type];
  }
  const pulses = (song, bar) => (bar === 0 && song.pickup ? song.pickup : timeAt(song, bar)[0]);

  // One pulse as typed -> [{at, text}], ``at`` being its place in the pulse. The same
  // reading as the API's: "." is the half, "," a quarter step unless it is a low mark.
  const TOKEN = /((?:[a-z]+|-)(?:'|,(?![a-z-]))*)|(\.,|\.|,)/g;
  function slots(cell) {
    const text = (cell || "").replace(/[\s()]+/g, "").toLowerCase(), tokens = [...text.matchAll(TOKEN)];
    if (tokens.map((t) => t[0]).join("") !== text) return [];
    if (!tokens.some((t) => t[2]?.includes(","))) return text.split(".").map((part, n, all) => ({ at: n / all.length, text: part }));
    const found = [];
    let at = 0, marks = "";
    for (const [, note, mark] of tokens) {
      if (mark) { marks += mark; continue; }
      if (marks) at = marks.includes(".") ? (marks.includes(",") ? 0.75 : 0.5) : at + marks.length / 4;
      marks = "";
      found.push({ at, text: note });
    }
    return found;
  }
  function pitchOf(song, voice, text, bar) {
    const match = /^([a-z]+)('*)(,*)$/.exec(text);
    if (!match || !(match[1] in NOTES)) return null;
    return plainDoh(dohAt(song, bar), voice) + NOTES[match[1]] + 12 * (match[2].length - match[3].length);
  }
  function write(key, voice, pitch) {
    const up = pitch - plainDoh(key, voice), octave = Math.floor(up / 12);
    return NAMES[((up % 12) + 12) % 12] + (octave > 0 ? "'" : ",").repeat(Math.abs(octave));
  }
  // What a voice sounds at a moment; a hold is followed back to its note. Null: it rests.
  function sounding(song, voice, bar, pulse, at = 0) {
    for (let steps = 0; steps < 64 && bar >= 0; steps += 1) {
      const here = slots(song.bars[bar].cells[voice]?.[pulse]).filter((slot) => slot.at <= at + 1e-6);
      for (const slot of here.reverse()) if (slot.text !== "-") return slot.text ? pitchOf(song, voice, slot.text, bar) : null;
      if (!here.length) return null;
      at = 1;
      pulse -= 1;
      if (pulse < 0) { bar -= 1; if (bar >= 0) pulse = pulses(song, bar) - 1; }
    }
    return null;
  }
  function moment(song, bar, pulse, at) {
    const heard = {};
    for (const voice of ORDER) {
      if (!song.voices.includes(voice)) continue;
      const pitch = sounding(song, voice, bar, pulse, at);
      if (pitch !== null) heard[voice] = pitch;
    }
    return heard;
  }
  // The pulse before, for how a voice moves and which chord came last.
  function before(song, bar, pulse, at) {
    if (at > 0) return moment(song, bar, pulse, 0);
    if (pulse > 0) return moment(song, bar, pulse - 1, 1);
    return bar > 0 ? moment(song, bar - 1, pulses(song, bar - 1) - 1, 1) : {};
  }
  function fitting(tones) {
    return CHORDS.filter((chord) => tones.every((tone) => chord.tones.includes(tone)) && (chord.own === undefined || tones.includes(chord.own)));
  }
  // The chord that a set of voices makes, when two or more different notes say so.
  function chordOf(key, heard) {
    const doh = dohOf(key), tones = [...new Set(Object.values(heard).map((pitch) => pc(pitch, doh)))];
    if (tones.length < 2) return null;
    const low = heard.B === undefined ? null : pc(heard.B, doh);
    const worth = (chord) => chord.usual + (low === chord.tones[0] ? 0.5 : 0) - 0.4 * (chord.tones.length - tones.length);
    return fitting(tones).sort((a, b) => worth(b) - worth(a))[0] || null;
  }
  const spell = (chord) => chord.tones.map((tone) => NAMES[tone]).join(" ");

  /** Notes for ``voice`` at a place: {others, now, clash, notes: [{text, chord, tones}]}, best first. */
  function suggest(song, bar, voice, pulse, at = 0, most = 4) {
    const key = dohAt(song, bar), doh = dohOf(key), others = moment(song, bar, pulse, at), mine = others[voice];
    const now = chordOf(key, others), sung = Object.keys(others).length;
    const distinct = new Set(Object.values(others).map((pitch) => pc(pitch, doh))).size;
    delete others[voice];
    const last = before(song, bar, pulse, at), lastChord = chordOf(key, last);
    const tones = [...new Set(Object.values(others).map((pitch) => pc(pitch, doh)))];
    let chords = fitting(tones);
    // The others do not agree on a chord: follow the bass, or else the highest voice.
    const lead = ["B", "S", "A", "T"].find((v) => v in others);
    if (!chords.length && lead) chords = fitting([pc(others[lead], doh)]);
    const first = bar === 0 && pulse === 0, end = bar === song.bars.length - 1 && pulse === pulses(song, bar) - 1;
    const [lowest, highest, middle] = RANGE[voice], best = new Map();
    for (const chord of chords) {
      let worth = chord.usual + (lastChord ? LEADS[lastChord.id]?.[chord.id] || 0 : 0);
      if (chord.id === "I") worth += end ? 0.6 : first ? 0.3 : 0;
      if (others.B !== undefined && pc(others.B, doh) === chord.tones[0]) worth += 0.3;
      for (let pitch = lowest; pitch <= highest; pitch += 1) {
        const part = chord.tones.indexOf(pc(pitch, doh));
        if (part < 0) continue;
        let score = worth;
        // What the chord still needs, and what it has enough of.
        if (tones.includes(chord.tones[part])) score -= [0, 0.35, 0.05, 0.6][part] + (chord.tones[part] === 11 ? 0.3 : 0);
        else score += [0.3, 0.4, 0.1, 0][part];
        if (voice === "B") score += [0.5, 0, -0.4, -0.2][part];
        // A voice moves by step or small leap, and stays among its neighbours.
        if (last[voice] !== undefined) {
          const leap = Math.abs(pitch - last[voice]);
          score += leap === 0 ? 0.05 : -(voice === "B" ? 0.04 : 0.08) * Math.max(0, leap - 2) - (leap > 9 && leap !== 12 ? 0.4 : 0);
          if (pc(last[voice], doh) === 11 && pitch === last[voice] + 1) score += 0.25;
        } else score -= 0.04 * Math.abs(pitch - middle);
        for (const other of Object.keys(others)) {
          const above = ORDER.indexOf(voice) < ORDER.indexOf(other), gap = above ? pitch - others[other] : others[other] - pitch;
          const next = Math.abs(ORDER.indexOf(voice) - ORDER.indexOf(other)) === 1;
          if (gap < 0) score -= 1;
          if (next && gap > 12 && voice !== "B" && other !== "B") score -= 0.4;
          // Two voices a fifth or an octave apart should not move on together the same distance apart.
          if (last[voice] !== undefined && last[other] !== undefined && last[voice] !== pitch && last[other] !== others[other]) {
            const was = Math.abs(last[voice] - last[other]) % 12, is = Math.abs(gap) % 12;
            if (was === is && (is === 0 || is === 7)) score -= 0.8;
          }
        }
        const tone = pc(pitch, doh), found = best.get(tone);
        if (!found || score > found.score) best.set(tone, { score, pitch, chord });
      }
    }
    const ranked = [...best.values()].sort((a, b) => b.score - a.score);
    return {
      others: Object.entries(others).map(([name, pitch]) => ({ voice: name, text: write(key, name, pitch) })),
      now: now && { id: now.id, tones: spell(now) },
      clash: !now && sung > 1 && distinct > 1,
      notes: ranked.filter((note) => note.score > ranked[0].score - 1.1).slice(0, most)
        .map(({ pitch, chord }) => ({ text: write(key, voice, pitch), chord: chord.id, tones: spell(chord), sung: pitch === mine })),
    };
  }
  return { suggest, sounding, slots, pitchOf, dohAt, dohOf, timeAt, pulses, NOTES, RANGE };
})();
if (typeof module !== "undefined") module.exports = Harmony;
