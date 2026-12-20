// What differs between two versions of a song, bar by bar. Bars are matched so that the fewest
// changes tell the whole, so one bar put in near the start does not make every later bar look changed.
const Versions = (function () {
  const H = typeof module !== "undefined" ? require("./harmony.js") : Harmony;
  const VOICES = { S: "soprano", A: "alto", T: "tenor", B: "bass" };
  const trimmed = (list) => { const all = (list || []).map((text) => (text || "").trim()); while (all.length && !all[all.length - 1]) all.pop(); return all; };

  // A bar as it is sung and printed: its parts by the name they are told by.
  function parts(song, n) {
    const bar = song.bars[n], found = {};
    for (const voice of song.voices) found[`${VOICES[voice]} notes`] = trimmed((bar.cells?.[voice] || []).slice(0, H.pulses(song, n))).join(" : ");
    found.words = trimmed(bar.words).join(" / ");
    for (const voice of song.own_words || []) if (song.voices.includes(voice)) found[`${VOICES[voice]}'s words`] = trimmed(bar.part_words?.[voice]).join(" / ");
    found.key = H.dohAt(song, n);
    found.time = H.timeAt(song, n).join("/");
    found.length = String(H.pulses(song, n));
    found.markings = (bar.marks || []).map((m) => [m.pulse, m.voice || "", m.kind, m.value].join(" ")).sort().join(", ");
    found.repeats = [bar.repeat_start && "start", bar.repeat_end && "end", bar.ending && `${bar.ending}`].filter(Boolean).join(" ");
    return found;
  }
  const differing = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])].filter((name) => (a[name] || "") !== (b[name] || ""));

  /** [{kind: "same" | "changed" | "added" | "removed", before, after, what}] in song order; ``before``
   * and ``after`` are the places of the bar in each song (null where it is not there). */
  function bars(old, now) {
    const a = old.bars.map((_, n) => parts(old, n)), b = now.bars.map((_, n) => parts(now, n));
    const names = [...new Set([...Object.keys(a[0] || {}), ...Object.keys(b[0] || {})])];
    const ta = a.map((part) => names.map((name) => part[name] || "")), tb = b.map((part) => names.map((name) => part[name] || ""));
    // A bar put in or taken out counts 1; a changed bar between a half and 1, less the more of it is the same.
    const change = (x, y) => { let n = 0; for (let k = 0; k < x.length; k += 1) if (x[k] !== y[k]) n += 1; return n ? 0.5 + (0.5 * n) / x.length : 0; };
    // least[i][j]: the least that turns the old bars from i on into the new ones from j on.
    const least = Array.from({ length: a.length + 1 }, () => new Float64Array(b.length + 1));
    for (let i = a.length; i >= 0; i -= 1) {
      for (let j = b.length; j >= 0; j -= 1) {
        if (i === a.length || j === b.length) least[i][j] = a.length - i + b.length - j;
        else least[i][j] = Math.min(change(ta[i], tb[j]) + least[i + 1][j + 1], 1 + least[i + 1][j], 1 + least[i][j + 1]);
      }
    }
    const rows = [];
    let i = 0, j = 0;
    while (i < a.length || j < b.length) {
      const pair = i < a.length && j < b.length ? change(ta[i], tb[j]) : null;
      if (pair !== null && pair + least[i + 1][j + 1] <= least[i][j] + 1e-9) {
        rows.push({ kind: pair ? "changed" : "same", before: i, after: j, what: pair ? differing(a[i], b[j]) : [] });
        i += 1; j += 1;
      } else if (i < a.length && 1 + least[i + 1][j] <= least[i][j] + 1e-9) { rows.push({ kind: "removed", before: i, after: null, what: [] }); i += 1; }
      else { rows.push({ kind: "added", before: null, after: j, what: [] }); j += 1; }
    }
    return rows;
  }
  /** What differs for the song as a whole: [[name, before, after]]. */
  function whole(old, now) {
    const told = ({ song, title, credits = {} }) => ({
      Title: title || "", Composer: credits.composer ?? "", Description: credits.subtitle || "", Year: credits.year || "", Dedication: credits.dedication || "",
      Doh: song.doh, Time: `${song.beats}/${song.beat_type}`, "Pulses before bar 1": String(song.pickup), "Beats a minute": String(song.tempo), Voices: song.voices.join(" "), Bars: String(song.bars.length),
    });
    const a = told(old), b = told(now);
    return Object.keys(a).filter((name) => a[name] !== b[name]).map((name) => [name, a[name], b[name]]);
  }
  return { bars, whole, parts };
})();
if (typeof module !== "undefined") module.exports = Versions;
