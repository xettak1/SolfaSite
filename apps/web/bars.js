// Whole bars of a song put in, taken out, moved, copied and pasted. A key or time set at a bar
// holds for the bars after it, so each change here keeps every other bar in the key and time it had.
const Bars = (function () {
  const H = typeof module !== "undefined" ? require("./harmony.js") : Harmony;
  const VOICES = ["S", "A", "T", "B"];
  const empty = () => ({ cells: {}, words: [], part_words: {}, repeat_start: false, repeat_end: false, ending: null, marks: [] });
  const keyAndTime = (song, n) => ({ doh: H.dohAt(song, n), time: H.timeAt(song, n).join("/") });

  /** Changes ``song.bars`` with ``edit(had)``. A new bar takes the key and time of the bar before
   * it, unless ``edit`` puts its own ({doh, time}) in ``had``. */
  function rearrange(song, edit) {
    const had = new Map(song.bars.map((bar, n) => [bar, keyAndTime(song, n)]));
    edit(had);
    let last = had.get(song.bars[0]) || { doh: song.doh, time: `${song.beats}/${song.beat_type}` };
    song.doh = last.doh;
    [song.beats, song.beat_type] = last.time.split("/").map(Number);
    song.pickup = Math.min(song.pickup, song.beats - 1);
    for (const bar of song.bars) {
      const own = had.get(bar) || last;
      bar.doh = own.doh === last.doh ? null : own.doh;
      bar.time = own.time === last.time ? null : own.time;
      last = own;
    }
  }

  // A short first bar written out as a full one: its pulses are the last of the bar.
  function whole(song, n) {
    const bar = structuredClone(song.bars[n]), short = n === 0 && song.pickup ? H.timeAt(song, 0)[0] - song.pickup : 0;
    if (!short) return bar;
    for (const voice of Object.keys(bar.cells)) bar.cells[voice] = [...Array(short).fill(""), ...bar.cells[voice].slice(0, song.pickup)];
    bar.marks = (bar.marks || []).map((mark) => ({ ...mark, pulse: mark.pulse + short }));
    return bar;
  }
  /** The bars ``from``..``to`` to keep for pasting. ``moved``: they were cut, so their repeats and signs go along. */
  function copy(song, from, to, moved = false) {
    const bars = [];
    for (let n = from; n <= to; n += 1) {
      const bar = { ...empty(), ...whole(song, n), ...keyAndTime(song, n) };
      if (!moved) {
        Object.assign(bar, { repeat_start: false, repeat_end: false, ending: null, sheet: [] });  // only the first is on the sheet
        bar.marks = (bar.marks || []).filter((mark) => ["dynamic", "wedge", "words", "fermata"].includes(mark.kind));
      }
      bars.push(bar);
    }
    return { bars, own_words: [...(song.own_words || [])], moved };
  }
  /** Puts copied bars in at ``index``, in place of the ``over`` bars there. They sound as they did where they came from. */
  function paste(song, kept, index, over = 0) {
    rearrange(song, (had) => {
      const bars = kept.bars.map((from) => {
        const bar = structuredClone(from);
        had.set(bar, { doh: from.doh, time: from.time });
        return bar;
      });
      song.bars.splice(index, over, ...bars);
    });
    const own = new Set([...(song.own_words || []), ...kept.own_words.filter((voice) => kept.bars.some((bar) => (bar.part_words?.[voice] || []).some((line) => line.trim())))]);
    song.own_words = VOICES.filter((voice) => own.has(voice));
  }
  /** Takes out the bars ``from``..``to``; a song keeps at least one, empty. */
  function remove(song, from, to) {
    rearrange(song, () => {
      song.bars.splice(from, to - from + 1);
      if (from === 0) song.pickup = 0;
      if (!song.bars.length) song.bars.push(empty());
    });
  }
  return { empty, rearrange, copy, paste, remove };
})();
if (typeof module !== "undefined") module.exports = Bars;
