// Moving a song, or some of its bars, to another key, and how far each voice then has to
// reach. Sol-fa is read from its doh, so the notes keep their names: the doh changes, and an
// octave mark (' or ,) is added or taken away where the new doh would put a note an octave off.
const Transpose = (function () {
  const H = typeof module !== "undefined" ? require("./harmony.js") : Harmony;
  // Every key under its simplest name: the fewest sharps or flats. F# and Gb have six each.
  const SIMPLEST = ["C", "Db", "D", "Eb", "E", "F", null, "G", "Ab", "A", "Bb", "B"];
  const FIFTHS = { C: 0, G: 1, D: 2, A: 3, E: 4, B: 5, "F#": 6, "C#": 7, F: -1, Bb: -2, Eb: -3, Ab: -4, Db: -5, Gb: -6, Cb: -7 };
  const LETTERS = { sharp: ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"], flat: ["C", "D♭", "D", "E♭", "E", "F", "G♭", "G", "A♭", "A", "B♭", "B"] };
  const wrap = (n) => ((n % 12) + 12) % 12;
  const nameOf = (pc, flats) => SIMPLEST[pc] || (flats ? "Gb" : "F#");
  const isFlat = (doh) => FIFTHS[doh] < 0;

  /** "3 flats", "1 sharp", "no sharps or flats". */
  function signature(doh) {
    const n = FIFTHS[doh];
    return n ? `${Math.abs(n)} ${n > 0 ? "sharp" : "flat"}${Math.abs(n) === 1 ? "" : "s"}` : "no sharps or flats";
  }
  /** A pitch by its name on the staff, spelt for the key: 70 in F is B♭4. */
  const pitchName = (pitch, doh) => LETTERS[isFlat(doh) ? "flat" : "sharp"][wrap(pitch)] + (Math.floor(pitch / 12) - 1);

  // One pulse with each of its notes put ``by`` octaves higher. A "," right before the next note
  // splits the pulse; any other "," is a low mark. Slur marks may stand between.
  const NOTE = /([a-z]+)((?:[()]*(?:'|,(?![()]*[a-z-])))*)/gi;
  function remark(cell, by) {
    const text = (cell || "").replace(/\s+/g, "");
    if (!by || !text) return cell;
    return text.replace(NOTE, (all, note, marks) => {
      if (!(note.toLowerCase() in H.NOTES)) return all;
      const octave = marks.split("'").length - marks.split(",").length + by;
      return note + (octave > 0 ? "'" : ",").repeat(Math.abs(octave)) + marks.replace(/[',]/g, "");
    });
  }

  /**
   * The song with the bars ``from``..``to`` sounding ``semitones`` higher (lower below zero). The
   * key changes inside them move as far; after them the song is back in the key it had.
   * ``doh`` is the name wanted for the first bar's new key (it settles F# or Gb).
   */
  function transpose(song, semitones, { doh = null, from = 0, to = song.bars.length - 1 } = {}) {
    const flats = doh ? isFlat(doh) : semitones < 0 || isFlat(H.dohAt(song, from));
    const first = H.dohAt(song, from), inside = (n) => n >= from && n <= to;
    const moved = (old) => (doh && old === first ? doh : nameOf(wrap(H.dohOf(old) + semitones), flats));
    const key = from === 0 ? moved(song.doh) : song.doh;
    let before = key;
    const bars = song.bars.map((bar, n) => {
      const old = H.dohAt(song, n), now = inside(n) ? moved(old) : old;
      const next = { ...bar, doh: now === before ? null : now };
      before = now;
      if (!inside(n)) return next;
      const by = (semitones - (H.dohOf(now) - H.dohOf(old))) / 12;
      next.cells = Object.fromEntries(Object.entries(bar.cells || {}).map(([voice, cells]) => [voice, cells.map((cell) => remark(cell, by))]));
      return next;
    });
    return { ...song, doh: key, bars };
  }

  /** For each voice its lowest and highest note, and the bars where it leaves a choir's range. */
  function reach(song, from = 0, to = song.bars.length - 1) {
    return ["S", "A", "T", "B"].filter((voice) => song.voices.includes(voice)).map((voice) => {
      const [lowest, highest] = H.RANGE[voice], found = { voice, low: null, high: null, tooLow: [], tooHigh: [], lowest, highest };
      for (let n = from; n <= to; n += 1) {
        const pulses = n === 0 && song.pickup ? song.pickup : song.beats;
        const pitches = (song.bars[n].cells?.[voice] || []).slice(0, pulses)
          .flatMap((cell) => H.slots(cell)).map((slot) => H.pitchOf(song, voice, slot.text, n)).filter((pitch) => pitch !== null);
        if (!pitches.length) continue;
        const low = Math.min(...pitches), high = Math.max(...pitches);
        if (found.low === null || low < found.low) found.low = low;
        if (found.high === null || high > found.high) found.high = high;
        if (low < lowest) found.tooLow.push(n);
        if (high > highest) found.tooHigh.push(n);
      }
      return found;
    });
  }
  /** Semitones from one key to another the near way round: -5 to 6. */
  const nearest = (from, to) => { const up = wrap(H.dohOf(to) - H.dohOf(from)); return up > 6 ? up - 12 : up; };
  return { transpose, reach, remark, signature, pitchName, nearest };
})();
if (typeof module !== "undefined") module.exports = Transpose;
