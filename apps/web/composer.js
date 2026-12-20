// The song composer. The grid holds exactly what was typed (one text per
// pulse); the API makes the score, the staff and the list of unreadable cells
// from it at every save. Only the chord hints (harmony.js) and transposing (transpose.js) look at pitches here.
(function () {
  if (!requireAuth()) return;
  buildShell("composer");

  const DOHS = ["C", "Db", "D", "Eb", "E", "F", "F#", "Gb", "G", "Ab", "A", "Bb", "B"];
  const TIMES = ["2/4", "3/4", "4/4", "6/8"];  // what songs here mostly use; any other is typed
  const OTHER_TIME = "other";
  const ORDER = ["S", "A", "T", "B"];
  const NAMES = { S: "Soprano", A: "Alto", T: "Tenor", B: "Bass" };
  const CHROMATIC = new Set(["de", "re", "fe", "se", "le", "ra", "ma", "ba", "lo", "ta"]);
  const MAX_BARS = 300;
  const options = (values) => values.map((v) => `<option>${v}</option>`).join("");
  const keyName = (d) => d.replace("b", "♭").replace("#", "♯");
  const dohOptions = DOHS.map((d) => `<option value="${d}">${keyName(d)}</option>`).join("");
  const pickupOptions = (beats) => Array.from({ length: beats }, (_, n) => `<option value="${n}">${n || "None"}</option>`).join("");
  // The usual times to pick from, and "Other…" to type one (9/8, 5/4, 12/8 …). ``onPick`` is
  // called with each time chosen; the function returned shows a time without choosing it.
  // ``before`` is the text of a first choice that sets no time (its value is "").
  function timePicker(select, onPick, before = null) {
    const typed = document.createElement("input");
    typed.className = select.className.replaceAll("select", "input") + " hidden";
    Object.assign(typed, { type: "text", placeholder: "e.g. 9/8", maxLength: 7, autocomplete: "off" });
    typed.setAttribute("aria-label", "Type the time, for example 9/8");
    select.after(typed);
    let now = "4/4";
    const show = (time) => {
      now = time;
      select.innerHTML = (before === null ? "" : `<option value="">${before}</option>`) + options(!time || TIMES.includes(time) ? TIMES : [...TIMES, time]) + `<option value="${OTHER_TIME}">Other…</option>`;
      select.value = time;
      typed.setCustomValidity("");
      typed.classList.add("hidden");
      select.classList.remove("hidden");
    };
    const accept = () => {
      if (typed.classList.contains("hidden")) return;
      if (!typed.value.trim()) { show(now); return; }
      const found = typed.value.match(/^\s*(\d{1,2})\s*\/\s*([248])\s*$/), beats = found ? Number(found[1]) : 0;
      if (beats < 1 || beats > 12) {
        typed.setCustomValidity("Type a time such as 9/8 or 5/4: 1 to 12 beats, over 2, 4 or 8.");
        typed.reportValidity();
        return;
      }
      const time = `${beats}/${found[2]}`, changed = time !== now;
      show(time);
      if (changed) onPick(time);
    };
    select.addEventListener("change", () => {
      if (select.value !== OTHER_TIME) { show(select.value); onPick(now); return; }
      select.classList.add("hidden");
      typed.classList.remove("hidden");
      typed.value = "";
      typed.focus();
    });
    typed.addEventListener("input", () => typed.setCustomValidity(""));
    typed.addEventListener("change", accept);
    typed.addEventListener("blur", () => { if (!typed.value.trim()) show(now); });
    typed.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); accept(); }
      else if (e.key === "Escape") { typed.value = ""; show(now); select.focus(); }
    });
    return show;
  }
  const emptyBar = Bars.empty;
  // The markings to choose from: [kind, value, as shown, what it does].
  const DYNAMICS = [["ppp", "as soft as possible"], ["pp", "very soft"], ["p", "soft"], ["mp", "fairly soft"], ["mf", "fairly loud"], ["f", "loud"],
    ["ff", "very loud"], ["fff", "as loud as possible"], ["sfz", "one strong note"], ["fp", "loud, then soft at once"]];
  const MARKS = [
    DYNAMICS.map(([value, tip]) => ["dynamic", value, value, `${value}: ${tip}`]),
    [["wedge", "crescendo", "cresc.", "Grow louder from here, to the next dynamic or the end sign"], ["wedge", "diminuendo", "dim.", "Grow softer from here, to the next dynamic or the end sign"],
      ["wedge", "stop", "end", "The cresc. or dim. ends here"]],
    [["fermata", "fermata", "Pause", "Hold this note longer (fermata)"], ["words", "rit.", "rit.", "Slow down from here"], ["words", "accel.", "accel.", "Get faster from here"],
      ["words", "a tempo", "a tempo", "Back to the first tempo"]],
    [["segno", "segno", "Segno", "The sign D.S. goes back to, at the start of this bar"], ["jump", "tocoda", "To Coda", "After D.C. or D.S., go from here to the Coda"], ["coda", "coda", "Coda", "The Coda starts with this bar"],
      ["jump", "dacapo", "D.C.", "Go back to the beginning after this bar"], ["jump", "dalsegno", "D.S.", "Go back to the Segno after this bar"], ["jump", "fine", "Fine", "After D.C. or D.S., the song ends with this bar"]],
  ];
  const ALL_MARKS = MARKS.flat();
  const markText = (m) => (m.value === "stop" && m.kind === "wedge" ? "⌐" : ALL_MARKS.find((x) => x[0] === m.kind && x[1] === m.value)?.[2] || m.value);

  const projectId = new URLSearchParams(location.search).get("project");
  if (projectId) openSong(); else startForm();

  // --- A new song ---------------------------------------------------------------
  function startForm() {
    $("#start").classList.remove("hidden");
    $("#new-doh").innerHTML = dohOptions;
    let time = "4/4";
    const fill = (picked) => { time = picked; $("#new-pickup").innerHTML = pickupOptions(Number(time.split("/")[0])); };
    timePicker($("#new-time"), fill)(time);
    fill(time);
    $("#new-title").focus();
    $("#start-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const [beats, beat_type] = time.split("/").map(Number);
      const pickup = Number($("#new-pickup").value);
      const count = Math.max(1, Math.min(64, Number($("#new-bars").value) || 8)) + (pickup ? 1 : 0);
      $("#start-btn").disabled = true;
      try {
        const made = await postJson("/compositions", {
          title: $("#new-title").value,
          song: {
            doh: $("#new-doh").value, beats, beat_type, pickup, tempo: 90,
            voices: [...$("#new-voices").value], bars: Array.from({ length: count }, emptyBar),
          },
        });
        location.replace(`/composer.html?project=${encodeURIComponent(made.id)}`);
      } catch (err) { toast(err.message, "error"); $("#start-btn").disabled = false; }
    });
  }

  // --- The uploaded sheet, beside the grid to type from or compare with ------
  // ``pick(page, x, y)`` hears where the sheet is pressed. The answer's ``follow(places)`` marks
  // a bar on the sheet, and turns and scrolls to it when it is another bar than before.
  function showPictures(files, pick) {
    const pages = (files || []).flatMap((f) => Array.from({ length: f.pages }, (_, i) => ({ id: f.upload_id, page: i + 1, read: f.read })));
    if (!pages.length) return null;
    $("#picture").classList.remove("hidden");
    $("#grid-area").classList.add("with-picture");
    const img = $("#picture-view img"), urls = new Map();
    const view = $("#picture-view"), paper = $("#picture-page");
    let now = 0, zoom = 100, marked = [], followed = "", due = false;
    const here = () => marked.filter((place) => pages[now].read && place.page === pages[now].page);
    const mark = () => {
      paper.querySelectorAll(".sheet-bar").forEach((el) => el.remove());
      if (!img.src) return;
      for (const p of here()) {
        const box = document.createElement("div");
        box.className = "sheet-bar";
        Object.assign(box.style, { left: `${p.left * 100}%`, top: `${p.top * 100}%`, width: `${(p.right - p.left) * 100}%`, height: `${(p.bottom - p.top) * 100}%` });
        paper.append(box);
      }
      const box = due && img.complete && img.naturalWidth && paper.querySelector(".sheet-bar");
      if (!box) return;
      due = false;
      // Only as far as needed: a bar already in view leaves the sheet where it is.
      const into = (from, size, start, room) => (from >= start && from + size <= start + room ? start : from - Math.max(0, (room - size) / 2));
      view.scrollTo({ top: into(box.offsetTop, box.offsetHeight, view.scrollTop, view.clientHeight), left: into(box.offsetLeft, box.offsetWidth, view.scrollLeft, view.clientWidth) });
    };
    img.addEventListener("load", mark);
    const show = async (n) => {
      now = Math.max(0, Math.min(pages.length - 1, n));
      const wanted = now, { id, page } = pages[now];
      $("#picture-label").textContent = pages.length > 1 ? `Your sheet, page ${now + 1} of ${pages.length}` : "Your sheet";
      $("#picture-prev").disabled = now === 0;
      $("#picture-next").disabled = now === pages.length - 1;
      try {
        if (!urls.has(now)) urls.set(now, URL.createObjectURL(await (await send(`/projects/${encodeURIComponent(projectId)}/uploads/${encodeURIComponent(id)}/preview?page=${page}`)).blob()));
        if (wanted === now) { img.src = urls.get(now); view.scrollTop = 0; mark(); }
      } catch (err) { $("#picture-label").textContent = err.message; }
    };
    const size = (by) => { zoom = Math.max(50, Math.min(300, zoom + by)); paper.style.width = `${zoom}%`; due = true; mark(); };
    $("#picture-prev").addEventListener("click", () => show(now - 1));
    $("#picture-next").addEventListener("click", () => show(now + 1));
    $("#picture-out").addEventListener("click", () => size(-25));
    $("#picture-in").addEventListener("click", () => size(25));
    paper.addEventListener("click", (e) => {
      const box = paper.getBoundingClientRect();
      if (pages[now].read) pick(pages[now].page, (e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height);
    });
    show(0);
    return {
      follow(places) {
        marked = places;
        const next = JSON.stringify(places);
        if (next === followed) return;
        followed = next;
        due = places.length > 0;
        const page = due ? pages.findIndex((p) => p.read && p.page === places[0].page) : -1;
        if (page >= 0 && !here().length) show(page); else mark();
      },
    };
  }

  // --- An open song ---------------------------------------------------------------
  async function openSong() {
    const path = `/compositions/${encodeURIComponent(projectId)}`;
    const backupKey = `solfasite-song-${projectId}`;
    let song, title, version, score, problems, pictures, shared, credits = {}, composerShown = null;
    try {
      const got = await request(path);
      ({ song, title, version, score, problems, pictures, shared_id: shared } = got);
      // Credits go back with every save: a save without them would clear them.
      const c = got.credits || {};
      credits = { composer: c.composer ?? null, subtitle: c.subtitle ?? null, year: c.year ?? null, dedication: c.dedication ?? null };
      composerShown = c.composer_shown ?? null;
      $("#staff").innerHTML = got.staff_svg;
    } catch (err) {
      document.body.insertAdjacentHTML("beforeend", `<main class="max-w-[620px] mx-auto px-4 py-16 text-center"><h1 class="text-[20px] font-semibold">This song can't be opened</h1><p class="text-muted mt-2">${esc(err.message)}</p><a class="btn btn-primary mt-5" href="/library.html">Back to your scores</a></main>`);
      return;
    }
    $("#editor").classList.remove("hidden");
    song.own_words = song.own_words || [];
    for (const bar of song.bars) bar.part_words = bar.part_words || {};
    const sheet = showPictures(pictures, (page, x, y) => {
      const on = (p) => p.page === page && x >= p.left && x <= p.right && y >= p.top && y <= p.bottom;
      const bar = song.bars.findIndex((b) => (b.sheet || []).some(on));
      if (bar >= 0) goTo(bar, at.voice, 0);
    });
    $("#picture-page").classList.toggle("has-bars", song.bars.some((b) => b.sheet?.length));
    $("#finish-end").classList.toggle("hidden", !sheet);

    const at = { bar: 0, voice: ORDER.find((v) => song.voices.includes(v)), pulse: 0 };  // where the writer is
    // A song read from a sheet: what the grid could not hold exactly, to check against the sheet.
    function showReading() {
      let notes = null;
      try { notes = JSON.parse(sessionStorage.getItem(`reading-${projectId}`) || "null"); } catch { notes = null; }
      if (!Array.isArray(notes)) return;
      const rows = Object.entries(CHECK_GROUPS).map(([id, group]) => {
        const mine = notes.filter((n) => checkGroup(n) === id);
        const bars = [...new Set(mine.map((n) => n.bar))].sort((a, b) => a - b);
        return bars.length ? `<div class="reading-row"><span class="reading-kind"><span class="material-symbols-outlined icon-xs">${group.icon}</span>${group.name}<span class="count">${bars.length}</span></span><span>${bars.map((b) => {
          const why = mine.filter((n) => n.bar === b).map((n) => (n.voice ? `${NAMES[n.voice]}: ` : "") + n.message).join("\n");
          return `<button type="button" class="reading-bar" data-bar="${b}" title="${esc(why)}">${esc(barName(b))}</button>`;
        }).join(" ")}</span></div>` : "";
      }).join("");
      $("#reading-text").innerHTML = rows
        ? `Check these bars against it. Point at a bar to see why, or press it to go there.${rows}`
        : "Every bar was written into the grid as read. Check the words and notes against the sheet beside it.";
      // The bars to check stay behind a button until they are wanted.
      const count = new Set(notes.map((n) => n.bar)).size, show = $("#reading-show");
      const open = (on) => {
        $("#reading-text").classList.toggle("hidden", !on);
        show.setAttribute("aria-expanded", String(on));
        show.textContent = on ? "Hide" : `Show ${count} bar${count === 1 ? "" : "s"} to check`;
      };
      if (rows) {
        show.classList.remove("hidden");
        show.addEventListener("click", () => open(show.getAttribute("aria-expanded") !== "true"));
        open(false);
      }
      $("#reading-notes").classList.remove("hidden");
      $("#reading-notes").addEventListener("click", (e) => {
        const b = e.target.closest(".reading-bar");
        if (b) goTo(Number(b.dataset.bar), at.voice, 0);
      });
      $("#reading-close").addEventListener("click", () => {
        $("#reading-notes").classList.add("hidden");
        try { sessionStorage.removeItem(`reading-${projectId}`); } catch { /* nothing kept */ }
      });
    }
    const undo = [], redo = [];
    let lastKey = null, dirty = false, saving = null, timer = 0, columns = 4;
    let quarter = false;  // the last "," typed began a quarter step, not a low note

    const voices = () => ORDER.filter((v) => song.voices.includes(v));
    const pulses = (bar) => Harmony.pulses(song, bar);
    const timeAt = (bar) => Harmony.timeAt(song, bar);
    const verses = () => Math.max(1, ...song.bars.map((b) => b.words.length));
    const compound = (beats) => beats >= 6 && beats % 3 === 0;
    const barName = (bar) => (song.pickup ? (bar === 0 ? "Pickup" : bar) : bar + 1);
    const cellText = (bar, voice, pulse) => song.bars[bar].cells[voice]?.[pulse] || "";
    const inputAt = (bar, voice, pulse) => $(`.cell input[data-bar="${bar}"][data-voice="${voice}"][data-pulse="${pulse}"]`);

    // --- A copy in the browser until the server has the song ------------------------
    const keepCopy = () => { try { localStorage.setItem(backupKey, JSON.stringify({ version, song, title })); } catch {} };
    const dropCopy = () => { try { localStorage.removeItem(backupKey); } catch {} };
    try {
      const left = JSON.parse(localStorage.getItem(backupKey) || "null");
      if (left && left.version === version && JSON.stringify([left.title, left.song]) !== JSON.stringify([title, song])) {
        song = left.song; title = left.title; dirty = true;
        toast("Brought back changes that had not been saved", "success");
      } else dropCopy();
    } catch { dropCopy(); }

    // --- Changing the song ------------------------------------------------------
    // Typing in one cell is one step to undo; ``key`` names the step.
    function change(key, edit, redraw = false) {
      if (key === null || key !== lastKey) { undo.push(JSON.stringify(song)); if (undo.length > 300) undo.shift(); }
      lastKey = key;
      redo.length = 0;
      edit();
      touched();
      if (redraw) render();
    }
    function touched() {
      dirty = true;
      keepCopy();
      showState("Saving…");
      showHistory();
      saveSoon(500);
    }
    function showHistory() { $("#undo").disabled = !undo.length; $("#redo").disabled = !redo.length; }
    function step(from, to) {
      if (!from.length) return;
      to.push(JSON.stringify(song));
      song = { ...JSON.parse(from.pop()), finished: song.finished };
      lastKey = null;
      selected = null;
      touched();
      settings();
      goTo(at.bar, at.voice, at.pulse);
    }
    // Redraw and stand at a place that still exists.
    function goTo(bar, voice, pulse) {
      at.bar = Math.max(0, Math.min(bar, song.bars.length - 1));
      at.voice = song.voices.includes(voice) ? voice : voices()[0];
      at.pulse = Math.max(0, Math.min(pulse, pulses(at.bar) - 1));
      render();
      focusCell(at.bar, at.voice, at.pulse);
    }
    function setCell(bar, voice, pulse, text) {
      const cells = song.bars[bar].cells[voice] || (song.bars[bar].cells[voice] = []);
      while (cells.length <= pulse) cells.push("");
      cells[pulse] = text.slice(0, 24);
    }
    const full = () => {
      if (song.bars.length < MAX_BARS) return false;
      toast(`A song can have ${MAX_BARS} bars`, "error");
      return true;
    };

    // --- Saving -------------------------------------------------------------------
    function showState(text) { $("#save-state").textContent = text; }
    function saveSoon(wait) { clearTimeout(timer); timer = setTimeout(save, wait); }
    // Saves what is on the page now; one request at a time.
    async function save() {
      clearTimeout(timer);
      while (saving) await saving;
      if (!dirty) return;
      dirty = false;
      saving = send();
      await saving;
      saving = null;
    }
    async function send() {
      try {
        const res = await fetch(`${api}${path}`, {
          method: "PUT", headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify({ title: title.trim() || "Untitled song", version, song, ...credits }),
        });
        const body = await res.json().catch(() => ({}));
        if (res.ok) {
          ({ version, score, problems } = body);
          if (body.credits) composerShown = body.credits.composer_shown ?? null;
          $("#staff").innerHTML = body.staff_svg;
          if (!dirty) carryOn();
          if (dirty) keepCopy(); else { dropCopy(); showState("Saved"); }
          showProblems();
          showActive();
          return;
        }
        dirty = true;
        if (res.status === 401) { leaveSession("expired"); return; }
        if (res.status === 409) { await settle(); return; }
        showState("Not saved");
        if (res.status < 500) { toast(body.error?.message || "This song could not be saved", "error"); return; }
      } catch { dirty = true; }
      showState("Not saved, retrying…");
      saveSoon(5000);
    }
    async function settle() {
      showState("Not saved");
      const mine = await confirmDialog({
        title: "This song was changed somewhere else",
        message: "It was saved from another tab or device. Keep what is on this page and replace the other, or cancel to open the other one.",
        confirmLabel: "Keep this page",
      });
      if (!mine) { dirty = false; dropCopy(); location.reload(); return; }
      version = (await request(path)).version;
      saveSoon(0);
    }
    window.addEventListener("beforeunload", (e) => { if (dirty && getToken()) e.preventDefault(); });

    // --- Composer, year, description, dedication ------------------------------------
    const creditsDialog = $("#credits-dialog");
    closeOnBackdrop(creditsDialog);
    $$("[data-close]", creditsDialog).forEach((b) => b.addEventListener("click", () => creditsDialog.close()));
    $("#cr-nobody").addEventListener("change", (e) => { $("#cr-composer").disabled = e.target.checked; });
    $("#credits-btn").addEventListener("click", () => {
      // With no name of its own the song credits the account's name, shown here as the hint.
      $("#cr-composer").value = credits.composer || "";
      $("#cr-composer").placeholder = credits.composer === null && composerShown ? `${composerShown} (your account name)` : "Who wrote it";
      $("#cr-nobody").checked = credits.composer === "";
      $("#cr-composer").disabled = credits.composer === "";
      $("#cr-year").value = credits.year || "";
      $("#cr-subtitle").value = credits.subtitle || "";
      $("#cr-dedication").value = credits.dedication || "";
      creditsDialog.returnValue = "";
      creditsDialog.showModal();
    });
    creditsDialog.addEventListener("close", () => {
      if (creditsDialog.returnValue !== "ok") return;
      const text = (id) => $(id).value.trim() || null;
      const next = {
        composer: $("#cr-nobody").checked ? "" : text("#cr-composer"),
        year: text("#cr-year"), subtitle: text("#cr-subtitle"), dedication: text("#cr-dedication"),
      };
      const was = { composer: credits.composer, year: credits.year, subtitle: credits.subtitle, dedication: credits.dedication };
      if (JSON.stringify(next) === JSON.stringify(was)) return;
      credits = next;
      dirty = true;
      showState("Saving…");
      saveSoon(0);
    });

    // --- Drawing the grid -----------------------------------------------------------
    function separator(bar, pulse) {
      if (pulse === 0) return "";
      const beats = timeAt(bar)[0], place = pulse + (bar === 0 && song.pickup ? beats - song.pickup : 0);
      if (compound(beats)) return place % 3 === 0 ? "/" : ":";
      return beats === 4 && place === 2 ? "|" : ":";
    }
    const widths = (bar) => Array.from({ length: pulses(bar) }, (_, p) =>
      `minmax(0, ${Math.max(3, ...voices().map((v) => cellText(bar, v, p).length + 1)) + 1}fr)`).join(" ");
    // Voices and verses from top to bottom; words stand between alto and tenor.
    // A voice with words of its own (not the top one, which sings the main words) has them under it.
    const ownVoices = () => voices().slice(1).filter((v) => song.own_words.includes(v));
    function rowPlan() {
      const words = Array.from({ length: verses() }, (_, n) => n);
      const withOwn = (list) => list.flatMap((v) => (ownVoices().includes(v) ? [v, ...words.map((n) => ({ own: v, verse: n }))] : [v]));
      const high = withOwn(voices().filter((v) => v === "S" || v === "A")), low = withOwn(voices().filter((v) => v === "T" || v === "B"));
      const rows = high.length ? [...high, ...words, ...low] : [...low, ...words];
      return marksShown() ? [{ marks: true }, ...rows] : rows;
    }
    const marksOf = (bar) => song.bars[bar].marks || [];
    const marksShown = () => !$("#marks").classList.contains("hidden") || song.bars.some((bar) => bar.marks?.length);
    const rowSizes = (plan) => `grid-template-rows:22px repeat(${plan.length},26px)`;
    function barHtml(index, plan) {
      const bar = song.bars[index], count = pulses(index), name = barName(index);
      const rows = plan.map((row, r) => {
        if (row.marks) {
          return Array.from({ length: count }, (_, p) => `<span class="mark-slot" style="grid-row:${r + 2};grid-column:${p + 1}">${marksOf(index).filter((m) => m.pulse === p).map((m) => {
            const text = `${m.voice ? `${m.voice}: ` : ""}${m.kind === "wedge" && m.value === "stop" ? "end" : markText(m)}`;
            return `<button type="button" class="mark${["fermata", "segno", "coda", "jump"].includes(m.kind) ? " is-sign" : ""}" data-bar="${index}" data-pulse="${p}" data-voice="${m.voice || ""}" title="Change or remove" aria-label="${esc(text)}, bar ${name}, pulse ${p + 1}">${esc(text)}</button>`;
          }).join("")}</span>`).join("");
        }
        if (typeof row === "object") {
          const text = bar.part_words?.[row.own]?.[row.verse] || "";
          return `<input class="words" data-letters="dock" style="grid-row:${r + 2}" data-bar="${index}" data-own="${row.own}" data-verse="${row.verse}" value="${esc(text)}" maxlength="300" spellcheck="false" autocomplete="off" aria-label="${NAMES[row.own]}'s own words, verse ${row.verse + 1}, bar ${name}"${index === 0 && !text ? ` placeholder="${NAMES[row.own]}'s words${row.verse ? `, verse ${row.verse + 1}` : ""}"` : ""}/>`;
        }
        if (typeof row === "number") {
          const text = bar.words[row] || "";
          return `<input class="words" data-letters="dock" style="grid-row:${r + 2}" data-bar="${index}" data-verse="${row}" value="${esc(text)}" maxlength="300" spellcheck="false" autocomplete="off" aria-label="Words, verse ${row + 1}, bar ${name}"${index === 0 && !text ? ` placeholder="Words${row ? `, verse ${row + 1}` : ": A-men"}"` : ""}/>`;
        }
        return Array.from({ length: count }, (_, p) =>
          `<label class="cell" style="grid-row:${r + 2};grid-column:${p + 1}"><i aria-hidden="true">${separator(index, p)}</i><input data-bar="${index}" data-voice="${row}" data-pulse="${p}" value="${esc(cellText(index, row, p))}" maxlength="24" autocapitalize="off" autocomplete="off" autocorrect="off" spellcheck="false" aria-label="${NAMES[row]}, bar ${name}, pulse ${p + 1}"/></label>`).join("");
      }).join("");
      const ending = (bar.doh ? `<span class="key-mark" title="The key changes here">Doh = ${keyName(bar.doh)}</span>` : "")
        + (bar.time ? `<span class="key-mark" title="The time changes here">${bar.time}</span>` : "")
        + (bar.ending ? `<span class="ending">${["", "1st", "2nd", "3rd", "4th"][bar.ending]} time</span>` : "");
      return `<div class="cbar${bar.repeat_start ? " repeat-start" : ""}${bar.repeat_end ? " repeat-end" : ""}" data-bar="${index}" style="grid-template-columns:${widths(index)};${rowSizes(plan)};flex-grow:${count}"><div class="cbar-head" style="grid-row:1;grid-column:1/-1"><button type="button" class="bar-no" data-bar="${index}" aria-haspopup="menu" aria-label="Bar ${name} options" title="Bar options">${name}</button>${ending}</div>${rows}</div>`;
    }
    const mostBeats = () => Math.max(song.beats, ...song.bars.map((bar) => (bar.time ? Number(bar.time.split("/")[0]) : 0)));
    const fitColumns = () => Math.max(1, Math.min(6, Math.floor(($("#grid").clientWidth - 24) / Math.max(mostBeats() * 58, 150))));
    function render() {
      columns = fitColumns();
      const plan = rowPlan(), lines = [];
      const gutter = `<div class="gutter" style="${rowSizes(plan)}" aria-hidden="true"><span></span>${plan.map((row) => (row.marks ? "<span></span>" : typeof row === "object" ? `<span class="own-mark" title="${NAMES[row.own]}'s own words">${row.own}♪</span>` : `<span>${typeof row === "number" ? "" : row}</span>`)).join("")}</div>`;
      for (let first = 0; first < song.bars.length; first += columns) {
        const last = Math.min(first + columns, song.bars.length);
        let bars = "";
        for (let n = first; n < last; n++) bars += barHtml(n, plan);
        // The bars of a short last line keep the usual size.
        const spare = columns - (last - first);
        lines.push(`<div class="line">${gutter}${bars}${spare ? `<div style="flex:${spare * timeAt(song.bars.length - 1)[0]} 1 0"></div>` : ""}</div>`);
      }
      $("#grid").innerHTML = lines.join("");
      showSelected();
      showProblems();
      showActive();
    }

    // --- Where the writer is ------------------------------------------------------------
    function focusCell(bar, voice, pulse) {
      const input = inputAt(bar, voice, pulse);
      if (!input) return;
      input.focus({ preventScroll: true });
      input.setSelectionRange(input.value.length, input.value.length);
      const box = input.getBoundingClientRect();  // the dock covers the bottom of the window
      const floor = window.innerHeight - $("#dock").offsetHeight - 90;
      if (box.bottom > floor) window.scrollBy({ top: box.bottom - floor });
      else {  // and on a narrow screen the sheet its top
        const ceiling = sheet && window.innerWidth < 1100 ? $("#picture").getBoundingClientRect().bottom + 40 : 110;
        if (box.top < ceiling) window.scrollBy({ top: box.top - ceiling });
      }
    }
    // One pulse on or back, over barlines; ``grow`` adds a bar after the last one.
    function move(by, grow = false) {
      let { bar, pulse } = at;
      pulse += by;
      if (pulse < 0) {
        if (bar === 0) return false;
        bar -= 1; pulse = pulses(bar) - 1;
      } else if (pulse >= pulses(bar)) {
        if (bar + 1 >= song.bars.length) {
          if (!grow || full()) return false;
          change(null, () => song.bars.push(emptyBar()), true);
        }
        bar += 1; pulse = 0;
      }
      focusCell(bar, at.voice, pulse);
      return true;
    }
    function showActive() {
      sheet?.follow(song.bars[at.bar]?.sheet || []);
      showHints();
      showMarks();
      $$(".is-active").forEach((el) => el.classList.remove("is-active"));
      $(`.cbar[data-bar="${at.bar}"]`)?.classList.add("is-active");
      const area = $(`#staff .bar-area[data-bar="${at.bar}"]`);
      area?.classList.add("is-active");
      $("[data-bar-name]").textContent = barName(at.bar);
      if (area && !ScorePlayer.isPlaying()) showInStaff(area);
      const here = problems.find((p) => p.bar === at.bar && p.voice === at.voice && p.pulse === at.pulse)
        || problems.find((p) => p.bar === at.bar) || problems[0];
      $("#problem").textContent = here ? `Bar ${barName(here.bar)}${here.voice ? `, ${NAMES[here.voice].toLowerCase()}` : ""}: ${here.message}` : "";
    }
    // Notes that make a good chord at the writer's place. After a "." the second half counts.
    const unfinished = (text) => text.endsWith(".") || text.endsWith(".,") || text.endsWith("(");
    function showHints() {
      const row = $("#hints"), on = getPrefs().hints;
      if (row.classList.toggle("hidden", !on)) return;
      const text = cellText(at.bar, at.voice, at.pulse), place = text.endsWith(".,") ? 0.75 : text.endsWith(".") ? 0.5 : 0;
      const hint = Harmony.suggest(song, at.bar, at.voice, at.pulse, place);
      const sung = hint.others.map((o) => `${o.voice} ${o.text}`).join(", ");
      const state = hint.clash ? '<span class="hint-state is-clash">No common chord here</span>'
        : hint.now ? `<span class="hint-state" title="The chord sung here">Chord ${hint.now.id}: ${hint.now.tones}</span>` : "";
      row.innerHTML = `<span class="hint-for">${NAMES[at.voice]}${sung ? ` with <b>${esc(sung)}</b>` : ""}</span>`
        + hint.notes.map((n) => `<button type="button" class="key hint-note" data-note="${esc(n.text)}" aria-pressed="${n.sung && !place}" title="Chord ${n.chord}: ${n.tones}" aria-label="${esc(n.text)}, chord ${n.tones}">${esc(n.text)}<small>${n.tones}</small></button>`).join("") + state;
    }
    // --- Markings: put over the pulse the writer is on ---------------------------------------
    let marksFor = "";  // the voice dynamics are meant for; "" is the whole choir
    // D.C., D.S., Fine and To Coda stand at the end of their bar, Segno and Coda at its start.
    const markPulse = (kind) => (kind === "jump" ? pulses(at.bar) - 1 : kind === "segno" || kind === "coda" ? 0 : at.pulse);
    const oneVoice = (kind, value) => kind === "dynamic" || kind === "wedge" || (kind === "words" && /^(cresc|dim|decresc)/i.test(value));
    const isMark = (m, kind, value) => m.kind === kind && m.value === value && m.pulse === markPulse(kind)
      && (m.voice || "") === (oneVoice(kind, value) ? marksFor : "");
    function showMarks() {
      const row = $("#marks");
      if (row.classList.contains("hidden")) return;
      if (marksFor) marksFor = at.voice;
      const choice = (kind, value, text, tip) => `<button type="button" class="key${kind === "dynamic" ? " is-dyn" : ""}" data-kind="${kind}" data-value="${esc(value)}" aria-pressed="${marksOf(at.bar).some((m) => isMark(m, kind, value))}" title="${esc(tip)}">${esc(text)}</button>`;
      const own = marksOf(at.bar).filter((m) => m.kind === "words" && m.pulse === at.pulse && !ALL_MARKS.some((x) => x[0] === "words" && x[1] === m.value));
      const typing = $("#mark-text")?.value || "", here = document.activeElement?.id === "mark-text";
      row.innerHTML = `<label class="mark-set">For <select class="select select-sm !w-auto" id="mark-for" aria-label="Which voices the dynamics are for"><option value="">all voices</option><option value="one"${marksFor ? " selected" : ""}>${NAMES[at.voice].toLowerCase()} only</option></select></label>`
        + MARKS.map((set) => `<span class="mark-set">${set.map((m) => choice(...m)).join("")}</span>`).join("")
        + `<span class="mark-set">${own.map((m) => choice("words", m.value, m.value, "Remove")).join("")}<input class="input input-sm" id="mark-text" maxlength="40" autocomplete="off" aria-label="Type a marking" placeholder="Type one: mf, dolce"/></span>`;
      $("#mark-text").value = typing;
      if (here) $("#mark-text").focus();  // a save redraws the row while a marking is being typed
    }
    function toggleMark(kind, value) {
      const bar = at.bar, pulse = markPulse(kind), voice = oneVoice(kind, value) && marksFor ? marksFor : null;
      change(null, () => {
        const marks = marksOf(bar), on = marks.some((m) => isMark(m, kind, value));
        // One dynamic (and one cresc. or dim.) at a time for a voice: a new one takes the old one's place.
        const replaced = (m) => ["dynamic", "wedge"].includes(kind) && m.kind === kind && m.pulse === pulse && (!voice || !m.voice || m.voice === voice) && !(voice && !m.voice);
        song.bars[bar].marks = marks.filter((m) => !isMark(m, kind, value) && !replaced(m));
        if (!on) song.bars[bar].marks.push({ kind, value, pulse, voice });
      });
      goTo(bar, at.voice, at.pulse);
    }
    // "mf", "cresc", "D.S." typed by hand are the signs themselves; anything else is a word over the music.
    function typedMark(text) {
      const plain = (s) => s.toLowerCase().replace(/[\s.]/g, "");
      const known = { dc: ["jump", "dacapo"], dacapo: ["jump", "dacapo"], ds: ["jump", "dalsegno"], dalsegno: ["jump", "dalsegno"], fermata: ["fermata", "fermata"], decresc: ["wedge", "diminuendo"],
        crescendo: ["wedge", "crescendo"], diminuendo: ["wedge", "diminuendo"], rall: ["words", "rall."], ritardando: ["words", "rit."], atempo: ["words", "a tempo"], end: null }[plain(text)];
      return known || ALL_MARKS.find((m) => m[1] !== "stop" && plain(m[2]) === plain(text))?.slice(0, 2) || ["words", text];
    }
    function openMarks(open) {
      $("#marks").classList.toggle("hidden", !open);
      $("#marks-toggle").setAttribute("aria-expanded", String(open));
      goTo(at.bar, at.voice, at.pulse);
      dockHeight();
    }
    $("#marks-toggle").addEventListener("click", () => openMarks($("#marks").classList.contains("hidden")));
    $("#marks").addEventListener("pointerdown", (e) => { if (e.target.closest("button")) e.preventDefault(); });
    $("#marks").addEventListener("click", (e) => {
      const button = e.target.closest("[data-kind]");
      if (button) toggleMark(button.dataset.kind, button.dataset.value);
    });
    $("#marks").addEventListener("change", (e) => {
      if (e.target.id !== "mark-for") return;
      marksFor = e.target.value ? at.voice : "";
      showMarks();
    });
    $("#marks").addEventListener("keydown", (e) => {
      if (e.target.id !== "mark-text") return;
      if (e.key === "Escape") { focusCell(at.bar, at.voice, at.pulse); return; }
      if (e.key !== "Enter") return;
      e.preventDefault();
      const text = e.target.value.trim();
      e.target.value = "";
      if (text) toggleMark(...typedMark(text));
    });
    function showInStaff(area) {
      const view = $("#staff"), box = area.getBoundingClientRect(), seen = view.getBoundingClientRect();
      if (box.top < seen.top || box.bottom > seen.bottom) view.scrollTop += box.top - seen.top - 4;
    }
    function showProblems() {
      $$("#grid .is-wrong").forEach((el) => { el.classList.remove("is-wrong"); el.removeAttribute("title"); el.removeAttribute("aria-invalid"); });
      for (const p of problems) {
        const el = p.verse ? $(`.words[data-bar="${p.bar}"][data-verse="${p.verse - 1}"]${p.voice ? `[data-own="${p.voice}"]` : ":not([data-own])"}`) : inputAt(p.bar, p.voice, p.pulse);
        if (!el) continue;
        el.classList.add("is-wrong");
        el.title = p.message;
        el.setAttribute("aria-invalid", "true");
      }
    }

    // --- Typing -------------------------------------------------------------------------
    function write(text) {
      const { bar, voice, pulse } = at;
      change(`cell-${bar}-${voice}-${pulse}`, () => setCell(bar, voice, pulse, text));
      const input = inputAt(bar, voice, pulse);
      if (input.value !== text) input.value = text;
      $(`.cbar[data-bar="${bar}"]`).style.gridTemplateColumns = widths(bar);
      showHints();
    }
    // A character typed at the end of a cell, as a writer means it: a new note
    // after a whole one belongs to the next pulse. False: nothing special.
    function typed(char) {
      const text = cellText(at.bar, at.voice, at.pulse);
      const waiting = text === "" || text.endsWith(".") || text.endsWith(".,") || text.endsWith("(") || (quarter && text.endsWith(","));
      if (" :|/".includes(char)) { move(1, true); return true; }
      if (char === ";") { if (text) { write(`${text},`); quarter = true; } return true; }
      if (char === "(") {
        if (waiting) write(`${text}(`);
        else if (move(1, true)) write("(");
        return true;
      }
      if (char === "~") { tie(); return true; }
      if (char === "-") {
        if (waiting) write(`${text}-`);
        else if (move(1, true)) write("-");
        return true;
      }
      const letter = char.toLowerCase();
      if (!/[a-z]/.test(letter)) return false;
      const before = text.match(/[a-z]+$/)?.[0] || "";
      if (waiting || CHROMATIC.has(before + letter) || !"drmfsltb".includes(letter)) write(text + letter);
      else if (move(1, true)) write(letter);
      return true;
    }

    // Slurs are typed "(" before the first note and ")" after the last. The Slur key opens one,
    // or closes the one open in this voice, or takes back a "(" with no note after it yet.
    function openSlur(bar, voice, pulse) {
      let open = 0;
      for (let b = 0; b <= bar; b++) {
        (song.bars[b].cells[voice] || []).forEach((text, p) => {
          if (b < bar || p < pulse) for (const c of text) open += c === "(" ? 1 : c === ")" ? -1 : 0;
        });
      }
      return open > 0;
    }
    function slur() {
      const text = cellText(at.bar, at.voice, at.pulse), note = /[a-z-]/i.test(text);
      if (text.endsWith("(") || text.endsWith(")")) write(text.slice(0, -1));
      else if (note && openSlur(at.bar, at.voice, at.pulse)) write(`${text})`);
      else if (text.startsWith("(")) write(text.slice(1));
      else write(note ? `(${text}` : `${text}(`);
    }
    // A tie holds the note on into the next pulse: that pulse becomes "-" (or starts with it).
    function tie() {
      const text = cellText(at.bar, at.voice, at.pulse);
      if (!/[a-z]/i.test(text)) { toast("Put the caret on a note to tie it to the next pulse", "error"); return; }
      const last = text.replace(/[()]/g, "").split(/[.,]/).filter(Boolean).pop() || "";
      if (!move(1, true)) return;
      const next = cellText(at.bar, at.voice, at.pulse), first = next.replace(/^\(/, "").split(/[.,]/)[0].replace(/\)$/, "");
      if (!next) write("-");
      else if (first === last.replace(/[)]/g, "")) write(next.replace(first, "-"));
      else if (first !== "-") toast(`The next pulse starts with ${first}, not ${last}: a tie joins two of the same note`, "error");
    }

    const grid = $("#grid");
    grid.addEventListener("focusin", (e) => {
      const { bar, voice, pulse } = e.target.dataset;
      if (bar === undefined || e.target.tagName !== "INPUT") return;
      if (Number(bar) !== at.bar || (voice && (voice !== at.voice || Number(pulse) !== at.pulse))) { lastKey = null; quarter = false; }
      at.bar = Number(bar);
      if (voice) { at.voice = voice; at.pulse = Number(pulse); }
      showActive();
    });
    grid.addEventListener("beforeinput", (e) => {
      const el = e.target;
      if (!el.dataset.voice || e.inputType !== "insertText" || e.data?.length !== 1 || e.isComposing) return;
      const atEnd = el.selectionStart === el.value.length;
      if ((" :|/".includes(e.data) || atEnd) && typed(e.data)) e.preventDefault();
    });
    grid.addEventListener("input", (e) => {
      const el = e.target;
      if (el.dataset.voice) {
        const caret = el.selectionStart;
        write(el.value.toLowerCase());
        el.setSelectionRange(caret, caret);
        return;
      }
      const bar = Number(el.dataset.bar), verse = Number(el.dataset.verse), own = el.dataset.own;
      change(`words-${bar}-${verse}-${own || ""}`, () => {
        const target = song.bars[bar];
        if (own) target.part_words = { ...target.part_words, [own]: target.part_words?.[own] || [] };
        const words = own ? target.part_words[own] : target.words;
        while (words.length <= verse) words.push("");
        words[verse] = el.value;
      });
    });
    grid.addEventListener("keydown", (e) => {
      const el = e.target;
      if (e.ctrlKey || e.metaKey || e.altKey || el.tagName !== "INPUT") return;
      const go = (fn) => { e.preventDefault(); fn(); };
      if (el.dataset.verse !== undefined) {
        if (e.key !== "Enter") return;
        go(() => $(`.words[data-bar="${at.bar + (e.shiftKey ? -1 : 1)}"][data-verse="${el.dataset.verse}"]${el.dataset.own ? `[data-own="${el.dataset.own}"]` : ":not([data-own])"}`)?.focus());
        return;
      }
      const start = el.selectionStart === 0 && el.selectionEnd === 0, end = el.selectionStart === el.value.length;
      if (e.key === "Tab") { if (move(e.shiftKey ? -1 : 1)) e.preventDefault(); }
      else if (e.key === "ArrowLeft" && start) go(() => move(-1));
      else if (e.key === "ArrowRight" && end) go(() => move(1));
      else if (e.key === "Backspace" && el.value === "") go(() => move(-1));
      else if (e.key === "ArrowUp" || e.key === "ArrowDown") go(() => {
        const next = voices()[voices().indexOf(at.voice) + (e.key === "ArrowUp" ? -1 : 1)];
        if (next) focusCell(at.bar, next, at.pulse);
      });
      else if (e.key === "Enter") go(() => {
        if (e.shiftKey) { if (at.bar) focusCell(at.bar - 1, at.voice, 0); return; }
        if (at.bar + 1 >= song.bars.length) { if (full()) return; change(null, () => song.bars.push(emptyBar()), true); }
        focusCell(at.bar + 1, at.voice, 0);
      });
    });
    // Pasted sol-fa ("d :r :m | f :-") is laid out over the pulses from here on.
    grid.addEventListener("paste", (e) => {
      if (!e.target.dataset.voice) return;
      const text = (e.clipboardData?.getData("text") || "").replace(/^\s*[SATB]\s*:/, "").toLowerCase();
      if (!/[:|/\n]/.test(text)) return;
      e.preventDefault();
      const parts = text.replace(/^[\s|]+|[\s|]+$/g, "").split(/\s*(?:\|+|:|\/|\n)\s*/);
      let { bar, pulse } = at;
      change(null, () => {
        for (const part of parts) {
          if (pulse >= pulses(bar)) { bar += 1; pulse = 0; }
          if (bar >= song.bars.length) { if (full()) { bar -= 1; break; } song.bars.push(emptyBar()); }
          setCell(bar, at.voice, pulse++, part);
        }
      });
      goTo(bar, at.voice, pulse - 1);
    });
    document.addEventListener("keydown", (e) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.target.id === "title" || song.finished) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) { e.preventDefault(); step(undo, redo); }
      else if (key === "y" || key === "z") { e.preventDefault(); step(redo, undo); }
      else if (key === "s") { e.preventDefault(); save(); }
      else if (key === "d") {
        e.preventDefault();
        if ($("#marks").classList.contains("hidden")) openMarks(true);
        $("#mark-text").focus();
      }
    });

    // Keys on the screen, for touch and for finding the signs.
    const signs = [["'", "High", "An octave up (')"], [",", "Low", "An octave down (,)"], ["-", "Hold", "Hold the note for a pulse (-)"],
      [" ", "Next", "Next pulse; a pulse left empty is a rest (space)"], [".", "½", "Split the pulse in halves (.)"], [";", "¼", "Split off a quarter (;)"],
      ["(", "Slur", "Slur: press on the first note, then on the last; slurred notes are sung on one syllable. Typed as ( and )"],
      ["~", "Tie", "Tie this note to the next pulse: it is held on (the same as -)"]];
    $("#keys").innerHTML = [..."drmfslt"].map((n) => `<button type="button" class="key" data-type="${n}">${n}</button>`).join("")
      + signs.map(([c, label, tip]) => `<button type="button" class="key key-word" data-type="${c}" title="${tip}">${label}</button>`).join("");
    $("#keys").addEventListener("pointerdown", (e) => e.preventDefault());  // the cell keeps the caret
    $("#keys").addEventListener("click", (e) => {
      const char = e.target.closest("[data-type]")?.dataset.type;
      if (!char) return;
      if (!document.activeElement?.dataset?.voice) focusCell(at.bar, at.voice, at.pulse);
      if (char === "(") slur();
      else if (!typed(char)) write(cellText(at.bar, at.voice, at.pulse) + char);
    });
    $("#hints").addEventListener("pointerdown", (e) => { if (e.target.closest("button")) e.preventDefault(); });
    $("#hints").addEventListener("click", (e) => {
      const note = e.target.closest("[data-note]")?.dataset.note;
      if (!note) return;
      const text = cellText(at.bar, at.voice, at.pulse);
      focusCell(at.bar, at.voice, at.pulse);
      write(unfinished(text) ? text + note : note);
      focusCell(at.bar, at.voice, at.pulse);  // the caret goes after the note
    });
    $("#hints-on").checked = getPrefs().hints;
    $("#hints-on").addEventListener("change", (e) => { setPrefs({ ...getPrefs(), hints: e.target.checked }); showHints(); dockHeight(); });
    $("#undo").addEventListener("click", () => step(undo, redo));
    $("#redo").addEventListener("click", () => step(redo, undo));

    // --- Bars -----------------------------------------------------------------------------
    const menu = $("#bar-menu");
    let menuBar = 0;
    // The doh in a bar: the last key set at or before it, else the song's.
    const dohAt = (index) => Harmony.dohAt(song, index);
    // Notes past the end of a shorter bar are kept, not shown: say so when a new time hides some.
    function hiddenNotes() {
      return song.bars.flatMap((bar, n) => (voices().some((v) => (bar.cells[v] || []).slice(pulses(n)).some((text) => text.trim())) ? [n] : []));
    }
    function newTime(edit) {
      const before = new Set(hiddenNotes());
      change(null, edit);
      const lost = hiddenNotes().filter((n) => !before.has(n));
      if (lost.length) toast(`Some notes in ${barList(lost)} do not fit the new time and are not shown. They are kept, and come back with a longer time.`, "warning");
    }
    const closeMenu = () => menu.classList.add("hidden");
    grid.addEventListener("click", (e) => {
      const mark = e.target.closest(".mark");
      if (mark) {  // stand where it is, with the signs open to change it
        marksFor = mark.dataset.voice;
        Object.assign(at, { bar: Number(mark.dataset.bar), pulse: Number(mark.dataset.pulse), voice: mark.dataset.voice || at.voice });
        openMarks(true);
        return;
      }
      const button = e.target.closest(".bar-no");
      if (!button) return;
      e.stopPropagation();
      if (barDragged) { barDragged = false; return; }  // the end of a drag, not a click
      menuBar = Number(button.dataset.bar);
      // With bars selected (or Shift held) a bar's number selects up to that bar.
      if (selected || e.shiftKey) { closeMenu(); choose(selected ? selected.start : at.bar, menuBar); return; }
      const bar = song.bars[menuBar];
      const item = (act, label, icon) => `<button class="menu-item" type="button" role="menuitem" data-act="${act}"><span class="material-symbols-outlined">${icon}</span>${label}</button>`;
      const ticked = (act, label, on) => `<button class="menu-item" type="button" role="menuitemcheckbox" aria-checked="${on}" data-act="${act}"><span class="material-symbols-outlined"${on ? "" : ' style="visibility:hidden"'}>check</span>${label}</button>`;
      menu.innerHTML = item("before", "Add a bar before", "add") + item("after", "Add a bar after", "add")
        + item("copy", "Copy this bar after it", "content_copy") + item("clear", "Empty this bar", "backspace")
        + (song.bars.length > 1 ? item("delete", "Delete this bar", "delete") : "")
        + item("select", "Select bars from here", "select_all")
        + (kept() ? item("paste", `Paste ${countBars(kept().bars.length)} after`, "content_paste") + (menuBar || !song.pickup ? item("over", "Paste over the bars from here", "content_paste_go") : "") : "")
        + (canMove(menuBar, menuBar - 1) ? item("left", "Move left", "arrow_back") : "")
        + (canMove(menuBar, menuBar + 1) ? item("right", "Move right", "arrow_forward") : "") + '<div class="menu-sep"></div>'
        + ticked("start", "Repeat starts here", bar.repeat_start) + ticked("end", "Repeat ends here", bar.repeat_end)
        + ticked("first", "1st time bar", bar.ending === 1) + ticked("second", "2nd time bar", bar.ending === 2)
        + '<div class="menu-sep"></div>'
        + `<label class="menu-key"><span class="material-symbols-outlined">music_note</span>Doh from here
            <select class="select select-sm" data-key aria-label="Key from bar ${barName(menuBar)} on">
            <option value="">${menuBar ? `as before (${keyName(dohAt(menuBar - 1))})` : `the song's (${keyName(song.doh)})`}</option>${dohOptions}</select></label>`
        + (menuBar ? `<label class="menu-key"><span class="material-symbols-outlined">timer</span>Time from here
            <select class="select select-sm" data-time aria-label="Time from bar ${barName(menuBar)} on"></select></label>` : "");
      menu.querySelector("[data-key]").value = bar.doh || "";
      if (menuBar) {
        const n = menuBar;
        timePicker(menu.querySelector("[data-time]"), (time) => {
          newTime(() => { song.bars[n].time = time || null; });
          closeMenu();
          goTo(n, at.voice, 0);
        }, `as before (${timeAt(n - 1).join("/")})`)(bar.time || "");
      }
      const box = button.getBoundingClientRect();
      menu.classList.remove("hidden");
      menu.style.position = "fixed";
      menu.style.left = `${Math.min(box.left, window.innerWidth - 240)}px`;
      menu.style.top = `${Math.max(8, Math.min(box.bottom + 4, window.innerHeight - menu.offsetHeight - 8))}px`;
      menu.querySelector("button").focus({ preventScroll: true });
    });
    document.addEventListener("click", closeMenu);
    // A new key from a bar on: the notes there are read in that doh until another bar sets one.
    menu.addEventListener("click", (e) => { if (e.target.closest(".menu-key")) e.stopPropagation(); });
    menu.addEventListener("change", (e) => {
      if (!e.target.matches("[data-key]")) return;
      const n = menuBar, doh = e.target.value || null;
      change(null, () => { song.bars[n].doh = doh; });
      closeMenu();
      goTo(n, at.voice, 0);
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeMenu(); });
    window.addEventListener("scroll", closeMenu, { passive: true });
    menu.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]")?.dataset.act, n = menuBar;
      if (act === "left" || act === "right") { moveBar(n, n + (act === "left" ? -1 : 1)); return; }
      if (!act || (["before", "after", "copy"].includes(act) && full())) return;
      if (act === "select") { choose(n, n); return; }
      if (act === "paste" || act === "over") { pasteBars(n, act === "over"); return; }
      change(null, () => {
        const bars = song.bars, bar = bars[n];
        if (act === "before") Bars.rearrange(song, () => bars.splice(n, 0, emptyBar()));
        else if (act === "after") Bars.rearrange(song, () => bars.splice(n + 1, 0, emptyBar()));
        else if (act === "copy") Bars.paste(song, Bars.copy(song, n, n), n + 1);
        else if (act === "clear") { bar.cells = {}; bar.words = bar.words.map(() => ""); bar.part_words = {}; bar.marks = []; }
        else if (act === "delete") Bars.remove(song, n, n);
        else if (act === "start") bar.repeat_start = !bar.repeat_start;
        else if (act === "end") bar.repeat_end = !bar.repeat_end;
        else if (act === "first") bar.ending = bar.ending === 1 ? null : 1;
        else if (act === "second") bar.ending = bar.ending === 2 ? null : 2;
      });
      settings();
      goTo(act === "after" || act === "copy" ? n + 1 : n, at.voice, 0);
    });
    // --- Several bars at once: select, copy, cut, paste, empty, delete, transpose ---------------
    // Copied bars are kept in the browser, so they can be pasted into another song too.
    const KEPT = "solfasite-bars", CLIP = "application/x-solfasite-bars";
    let selected = null;  // {start, end}: the bar selected first and the last one chosen
    const countBars = (n) => (n === 1 ? "1 bar" : `${n} bars`);
    const kept = () => { try { const found = JSON.parse(localStorage.getItem(KEPT) || "null"); return found?.bars?.length ? found : null; } catch { return null; } };
    const keep = (bars) => { try { localStorage.setItem(KEPT, JSON.stringify(bars)); return true; } catch { toast("These bars could not be copied: the browser's storage is full", "error"); return false; } };
    const chosen = () => ({ from: Math.min(selected.start, selected.end), to: Math.max(selected.start, selected.end) });
    function choose(start, end) {
      selected = start === null ? null : { start, end };
      showSelected();
    }
    function showSelected() {
      if (selected && Math.max(selected.start, selected.end) >= song.bars.length) selected = null;
      const { from, to } = selected ? chosen() : { from: -1, to: -2 };
      $$("#grid .cbar").forEach((el) => el.classList.toggle("is-selected", Number(el.dataset.bar) >= from && Number(el.dataset.bar) <= to));
      $("#select-bar").classList.toggle("hidden", !selected);
      $("#editor").classList.toggle("is-selecting", !!selected);
      dockHeight();  // the bar of buttons stands just above the keys
      if (selected) $("#select-text").textContent = from === to ? `Bar ${barName(from)} selected. Press another bar's number to select up to it.` : `Bars ${barName(from)} to ${barName(to)} selected`;
    }
    function selectedAct(act) {
      if (!selected) return;
      const { from, to } = chosen(), count = countBars(to - from + 1);
      if (act === "transpose") { openTranspose(from, to); return; }
      if ((act === "copy" || act === "cut") && !keep(Bars.copy(song, from, to, act === "cut"))) return;
      choose(null);
      if (act === "cut" || act === "delete") change(null, () => Bars.remove(song, from, to));
      else if (act === "clear") change(null, () => {
        for (const bar of song.bars.slice(from, to + 1)) Object.assign(bar, { cells: {}, words: bar.words.map(() => ""), part_words: {}, marks: [] });
      });
      settings();
      goTo(act === "copy" ? to : from, at.voice, 0);
      if (act === "copy" || act === "cut") toast(`${count} ${act === "cut" ? "cut" : "copied"}. To paste, press the number of a bar, or Ctrl+V in it.`, "success");
      else if (act === "delete") toast(`${count} deleted. Undo brings ${to === from ? "it" : "them"} back.`);
    }
    // After bar ``n``, or in place of the bars from ``n`` on.
    function pasteBars(n, over = false) {
      const bars = kept();
      if (!bars) return;
      const count = bars.bars.length, index = over ? n : n + 1, replaced = over ? Math.min(count, song.bars.length - n) : 0;
      if (song.bars.length - replaced + count > MAX_BARS) { toast(`A song can have ${MAX_BARS} bars`, "error"); return; }
      change(null, () => Bars.paste(song, bars, index, replaced));
      if (bars.moved) {  // pasted again, they are a copy: the repeats and signs went with the first
        keep(Bars.copy(song, index, index + count - 1));
      }
      choose(null);
      settings();
      goTo(index, at.voice, 0);
    }
    $("#select-bar").addEventListener("click", (e) => {
      const act = e.target.closest("[data-do]")?.dataset.do;
      if (act === "close") { choose(null); return; }
      // As Ctrl+C would, so that Ctrl+V pastes them; done here where the browser does not allow that.
      if (act === "copy" || act === "cut") document.execCommand(act);
      if (act) selectedAct(act);
    });
    for (const act of ["copy", "cut"]) document.addEventListener(act, (e) => {
      if (!selected || $("dialog[open]")) return;
      e.preventDefault();
      e.clipboardData.setData(CLIP, "bars");  // Ctrl+V then means these bars, until something else is copied
      selectedAct(act);
    });
    document.addEventListener("paste", (e) => {
      if (![...(e.clipboardData?.types || [])].includes(CLIP) || !kept() || $("dialog[open]") || song.finished) return;
      e.preventDefault();
      e.stopPropagation();
      pasteBars(at.bar);
    }, true);
    document.addEventListener("keydown", (e) => {
      if (!selected || $("dialog[open]")) return;
      if (e.key === "Escape") choose(null);
      else if (e.key === "Delete" && document.activeElement?.tagName !== "INPUT") { e.preventDefault(); selectedAct("delete"); }
    });

    // Moving a bar: its notes, words and repeat marks go with it. A pickup bar stays first.
    const canMove = (from, to) => to >= 0 && to < song.bars.length && from !== to && !(song.pickup && (from === 0 || to === 0));
    function moveBar(from, to, quiet = false) {
      if (!canMove(from, to)) {
        if (!quiet && song.pickup && (from === 0 || to === 0)) toast("The pickup bar stays at the start");
        return;
      }
      change(null, () => Bars.rearrange(song, () => { const [bar] = song.bars.splice(from, 1); song.bars.splice(to, 0, bar); }));
      settings();
      goTo(to, at.voice, at.bar === from ? at.pulse : 0);
      showState("Saving…");
    }
    // Alt+Shift+← / → moves the bar being written.
    grid.addEventListener("keydown", (e) => {
      if (!e.altKey || !e.shiftKey || e.ctrlKey || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      e.stopPropagation();
      moveBar(at.bar, at.bar + (e.key === "ArrowLeft" ? -1 : 1));
    }, true);
    // Dragging a bar by its number to another place.
    let barDragged = false, barHeld = null;
    grid.addEventListener("pointerdown", (e) => {
      const button = e.target.closest(".bar-no");
      if (!button || e.button > 0) return;
      barHeld = { from: Number(button.dataset.bar), x: e.clientX, y: e.clientY, moving: false, to: null, ghost: null, mark: null };
    });
    const unmark = () => { barHeld?.mark?.classList.remove("drop-before", "drop-after"); };
    document.addEventListener("pointermove", (e) => {
      const h = barHeld;
      if (!h) return;
      if (!h.moving) {
        if (Math.hypot(e.clientX - h.x, e.clientY - h.y) < 8) return;
        h.moving = true;
        h.ghost = document.createElement("div");
        h.ghost.className = "bar-ghost";
        h.ghost.textContent = `Bar ${$(`.bar-no[data-bar="${h.from}"]`)?.textContent || h.from + 1}`;
        document.body.append(h.ghost);
        $(`.cbar[data-bar="${h.from}"]`)?.classList.add("is-moving");
      }
      e.preventDefault();
      h.ghost.style.left = `${e.clientX}px`;
      h.ghost.style.top = `${e.clientY}px`;
      const over = document.elementFromPoint(e.clientX, e.clientY)?.closest(".cbar");
      unmark();
      h.mark = null; h.to = null;
      if (!over) return;
      const t = Number(over.dataset.bar), box = over.getBoundingClientRect(), after = e.clientX > box.left + box.width / 2;
      const to = after ? (t >= h.from ? t : t + 1) : (t > h.from ? t - 1 : t);
      if (!canMove(h.from, to)) return;
      h.to = to; h.mark = over;
      over.classList.add(after ? "drop-after" : "drop-before");
    }, { passive: false });
    const dropBar = (keep) => {
      const h = barHeld;
      barHeld = null;
      if (!h || !h.moving) return;
      barDragged = true;
      setTimeout(() => { barDragged = false; }, 400);
      unmark();
      h.ghost.remove();
      $(`.cbar.is-moving`)?.classList.remove("is-moving");
      if (keep && h.to !== null) moveBar(h.from, h.to, true);
    };
    document.addEventListener("pointerup", () => dropBar(true));
    document.addEventListener("pointercancel", () => dropBar(false));

    $("#add-bar").addEventListener("click", () => {
      if (full()) return;
      change(null, () => song.bars.push(emptyBar()));
      goTo(song.bars.length - 1, at.voice, 0);
    });
    $("#add-verse").addEventListener("click", () => {
      const next = verses();
      if (next >= 8) { toast("A song can have 8 verses", "error"); return; }
      change(null, () => { while (song.bars[0].words.length <= next) song.bars[0].words.push(""); }, true);
      $(`.words[data-bar="0"][data-verse="${next}"]:not([data-own])`)?.focus();
    });

    // --- Settings ----------------------------------------------------------------------------
    $("#doh").innerHTML = dohOptions;
    function settings() {
      const heard = $("#listen").value;
      document.title = `${title || "Untitled song"} · SolfaSite`;
      $("#title").value = title;
      $("#doh").value = song.doh;
      showTime(`${song.beats}/${song.beat_type}`);
      $("#pickup").innerHTML = pickupOptions(song.beats);
      $("#pickup").value = String(song.pickup);
      $("#tempo").value = song.tempo;
      $("#voices").innerHTML = ORDER.map((v) => `<button type="button" data-voice="${v}" aria-pressed="${song.voices.includes(v)}" aria-label="${NAMES[v]}" title="${NAMES[v]}">${v}</button>`).join("");
      $("#own-words").innerHTML = voices().slice(1).map((v) => `<button type="button" data-voice="${v}" aria-pressed="${song.own_words.includes(v)}" aria-label="${NAMES[v]} has words of its own" title="${NAMES[v]} sings words of its own">${v}</button>`).join("") || `<span class="text-muted">-</span>`;
      $("#listen").innerHTML = `<option value="">All voices</option>${voices().map((v) => `<option value="${v}">${NAMES[v]}</option>`).join("")}`;
      $("#listen").value = voices().includes(heard) ? heard : "";
      showHistory();
    }
    $("#title").addEventListener("input", (e) => { title = e.target.value; document.title = `${title || "Untitled song"} · SolfaSite`; touched(); });
    $("#doh").addEventListener("change", (e) => change(null, () => { song.doh = e.target.value; }));
    const showTime = timePicker($("#time"), (time) => {
      newTime(() => {
        [song.beats, song.beat_type] = time.split("/").map(Number);
        song.pickup = Math.min(song.pickup, song.beats - 1);
      });
      settings();
      at.pulse = 0;
      render();
    });
    $("#pickup").addEventListener("change", (e) => { at.pulse = 0; change(null, () => { song.pickup = Number(e.target.value); }, true); });
    $("#tempo").addEventListener("change", (e) => {
      const value = Math.round(Math.max(30, Math.min(240, Number(e.target.value) || 90)));
      e.target.value = value;
      change(null, () => { song.tempo = value; });
    });
    $("#voices").addEventListener("click", (e) => {
      const voice = e.target.closest("[data-voice]")?.dataset.voice;
      if (!voice) return;
      const has = song.voices.includes(voice);
      if (has && song.voices.length === 1) { toast("A song needs at least one voice"); return; }
      // A voice taken out keeps its notes, and has them again when it is put back.
      change(null, () => { song.voices = ORDER.filter((v) => (v === voice ? !has : song.voices.includes(v))); });
      if (!song.voices.includes(at.voice)) at.voice = voices()[0];
      settings();
      render();
    });

    $("#own-words").addEventListener("click", (e) => {
      const voice = e.target.closest("[data-voice]")?.dataset.voice;
      if (!voice) return;
      // Switched off, the voice's own words are kept (and come back when it is switched on again).
      change(null, () => {
        song.own_words = song.own_words.includes(voice) ? song.own_words.filter((v) => v !== voice) : [...song.own_words, voice];
      });
      settings();
      render();
    });

    // --- Transposing ---------------------------------------------------------------------------
    const trDialog = $("#transpose-dialog");
    let shift = 0, trKey = null;  // semitones to move by, up above zero; the key the bars are in now
    closeOnBackdrop(trDialog);
    $$("[data-close]", trDialog).forEach((b) => b.addEventListener("click", () => trDialog.close()));
    const barIndex = (typed) => Math.max(0, Math.min(song.bars.length - 1, (Math.round(Number(typed)) || 0) - (song.pickup ? 0 : 1)));
    // The bars to move, first to last, whichever way round they were typed.
    function trBars() {
      if (!$("#tr-part").value) return { from: 0, to: song.bars.length - 1 };
      const ends = [barIndex($("#tr-from").value), barIndex($("#tr-to").value)];
      return { from: Math.min(...ends), to: Math.max(...ends) };
    }
    const barList = (bars) => `${bars.length === 1 ? "bar" : "bars"} ${bars.slice(0, 8).map(barName).join(", ")}${bars.length > 8 ? ` and ${bars.length - 8} more` : ""}`;
    // "above A5 in bars 3, 7": what a voice cannot comfortably sing.
    const strain = (r, doh) => [[r.tooHigh, "above", r.highest], [r.tooLow, "below", r.lowest]].filter(([bars]) => bars.length)
      .map(([bars, side, limit]) => `${side} ${Transpose.pitchName(limit, doh)} in ${barList(bars)}`).join(", ");
    const trResult = () => Transpose.transpose(song, shift, { doh: $("#tr-doh").value, ...trBars() });
    function showTranspose() {
      const { from, to } = trBars(), old = dohAt(from), doh = $("#tr-doh").value, up = ((shift % 12) + 12) % 12;
      $("#tr-bars").classList.toggle("hidden", !$("#tr-part").value);
      $("#tr-bars").classList.toggle("inline-flex", !!$("#tr-part").value);
      const steps = (n) => `${n} semitone${n === 1 ? "" : "s"}`;
      $("#tr-way").innerHTML = (up ? [[up, "Up"], [up - 12, "Down"]] : [[0, "As it is"], [12, "Octave up"], [-12, "Octave down"]])
        .map(([by, label]) => `<button type="button" data-by="${by}" aria-pressed="${by === shift}">${label}${up ? ` ${steps(Math.abs(by))}` : ""}</button>`).join("");
      const was = Transpose.reach(song, from, to), next = Transpose.reach(trResult(), from, to), same = !shift;
      const span = (r, key) => (r.low === null ? "no notes" : `${Transpose.pitchName(r.low, key)} to ${Transpose.pitchName(r.high, key)}`);
      $("#tr-reach").innerHTML = next.map((r, n) => {
        const why = strain(r, doh);
        return `<div class="reach${why ? " is-far" : ""}"><b>${NAMES[r.voice]}</b><span>${same || r.low === null ? "" : `<s>${span(was[n], old)}</s> `}${span(r, doh)}</span>${why ? `<small>${esc(why[0].toUpperCase() + why.slice(1))}</small>` : ""}</div>`;
      }).join("");
      $("#tr-ok").disabled = same && doh === old;
    }
    // The keys to choose, for the bars chosen; the one they are in now stands first.
    function trKeys() {
      const old = dohAt(trBars().from), all = DOHS.includes(old) ? DOHS : [old, ...DOHS];
      $("#tr-doh").innerHTML = all.map((d) => `<option value="${d}">${keyName(d)} (${Transpose.signature(d)})${d === old ? ", as now" : ""}</option>`).join("");
      $("#tr-doh").value = old;
      trKey = old;
      shift = 0;
      showTranspose();
    }
    // With bars selected, those are the bars to move.
    $("#transpose-btn").addEventListener("click", () => { if (selected) openTranspose(chosen().from, chosen().to); else openTranspose(); });
    function openTranspose(from = null, to = from) {
      $("#tr-part").value = from === null ? "" : "bars";
      for (const [id, bar] of [["#tr-from", from], ["#tr-to", to]]) {
        Object.assign($(id), { min: song.pickup ? 0 : 1, max: song.bars.length - (song.pickup ? 1 : 0) });
        $(id).value = (bar ?? at.bar) + (song.pickup ? 0 : 1);
      }
      trKeys();
      trDialog.returnValue = "";
      trDialog.showModal();
      $("#tr-doh").focus();
    }
    for (const id of ["#tr-part", "#tr-from", "#tr-to"]) $(id).addEventListener("change", () => {
      // The key and way chosen stay, unless the first bar chosen now is in another key.
      const chosen = $("#tr-doh").value, by = shift, old = trKey;
      trKeys();
      if (old === trKey) { $("#tr-doh").value = chosen; shift = by; showTranspose(); }
    });
    $("#tr-doh").addEventListener("change", (e) => { shift = Transpose.nearest(dohAt(trBars().from), e.target.value); showTranspose(); });
    $("#tr-way").addEventListener("click", (e) => {
      const by = e.target.closest("[data-by]")?.dataset.by;
      if (by === undefined) return;
      shift = Number(by);
      showTranspose();
      $(`#tr-way [data-by="${by}"]`).focus();
    });
    trDialog.addEventListener("close", () => {
      if (trDialog.returnValue !== "ok") return;
      const { from, to } = trBars(), doh = $("#tr-doh").value, next = trResult();
      if (next.bars.some((bar) => Object.values(bar.cells).some((cells) => cells.some((text) => text.length > 24)))) {
        toast("One pulse would have too many octave marks. Choose a nearer key, or the other way.", "error");
        return;
      }
      change(null, () => { song = next; });
      choose(null);
      settings();
      goTo(at.bar, at.voice, at.pulse);
      const far = Transpose.reach(song, from, to).filter((r) => strain(r, doh));
      const moved = !$("#tr-part").value ? "The song is" : from === to ? `Bar ${barName(from)} is` : `Bars ${barName(from)} to ${barName(to)} are`;
      const now = Math.abs(shift) === 12 ? `an octave ${shift > 0 ? "higher" : "lower"}` : `in ${keyName(doh)}`;
      toast(`${moved} now ${now}.${far.map((r) => ` ${NAMES[r.voice]} goes ${strain(r, doh)}.`).join("")}`, far.length ? "warning" : "success");
    });

    // --- Versions: the song kept under a name --------------------------------------------------
    const vrDialog = $("#versions-dialog"), vrPath = `${path}/versions`, NOW = "now";
    let vrItems = [];
    closeOnBackdrop(vrDialog);
    $("[data-close]", vrDialog).addEventListener("click", () => vrDialog.close());
    const vrAt = (id) => `${vrPath}/${encodeURIComponent(id)}`;
    const vrBusy = async (work) => { try { await work(); } catch (err) { toast(err.message, "error"); } };
    // The server keeps the song as it was last saved, so what is on the page goes there first.
    async function settled() {
      await save();
      if (dirty) throw new Error("The song isn't saved yet. Try again in a moment.");
    }
    async function listVersions() {
      vrItems = (await request(vrPath)).items;
      const button = (act, label, more = "") => `<button class="btn btn-secondary btn-sm" type="button" data-vr="${act}"${more}>${label}</button>`;
      const icon = (act, name, label) => `<button class="btn btn-ghost btn-icon btn-sm" type="button" data-vr="${act}" title="${label}" aria-label="${label}"><span class="material-symbols-outlined icon-sm">${name}</span></button>`;
      $("#vr-list").innerHTML = vrItems.map((v) => `<div class="vr-item" data-id="${esc(v.id)}"><div class="vr-what"><b>${esc(v.name)}</b><small>${fmtDate(v.created_at)}, ${fmtTime(v.created_at)} · ${countBars(v.bars)} · Doh ${keyName(v.doh)} · ${v.time}</small></div>
        ${button("compare", "Compare")}${button("restore", "Go back to it")}${icon("rename", "edit", "Rename")}${icon("delete", "delete", "Delete")}</div>`).join("")
        || `<p class="hint">No versions yet. Keep one before a big change, such as a new arrangement: you can compare with it and go back to it at any time.</p>`;
    }
    const showAll = (all) => { $("#vr-all").classList.toggle("hidden", !all); $("#vr-compare").classList.toggle("hidden", all); };
    $("#versions-btn").addEventListener("click", () => vrBusy(async () => {
      await listVersions();
      showAll(true);
      $("#vr-name").value = "";
      vrDialog.showModal();
      $("#vr-name").focus();
    }));
    $("#vr-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const name = $("#vr-name").value.trim();
      if (!name) { toast("Give the version a name first", "error"); return; }
      $("#vr-keep").disabled = true;
      vrBusy(async () => {
        await settled();
        await postJson(vrPath, { name });
        $("#vr-name").value = "";
        await listVersions();
      }).finally(() => { $("#vr-keep").disabled = false; });
    });
    $("#vr-list").addEventListener("click", (e) => {
      const act = e.target.closest("[data-vr]")?.dataset.vr, row = e.target.closest("[data-id]"), item = vrItems.find((v) => v.id === row?.dataset.id);
      if (!act || !item) return;
      vrBusy(async () => {
        if (act === "compare") await compare(item.id, NOW);
        else if (act === "restore") await goBack(item);
        else if (act === "rename") rename(row, item);
        else if (await confirmDialog({ title: `Delete “${item.name}”?`, message: "This version is deleted for good. The song itself stays as it is.", confirmLabel: "Delete", danger: true })) {
          await request(vrAt(item.id), { method: "DELETE" });
          await listVersions();
        }
      });
    });
    // The name becomes a box to type in: Enter keeps it, Escape leaves it as it was.
    function rename(row, item) {
      const box = document.createElement("input");
      Object.assign(box, { className: "input input-sm", value: item.name, maxLength: 100 });
      box.setAttribute("aria-label", "New name");
      $("b", row).replaceWith(box);
      box.select();
      let done = false;
      const finish = (keepIt) => {
        if (done) return;
        done = true;
        const name = box.value.trim();
        vrBusy(async () => {
          if (keepIt && name && name !== item.name) await request(vrAt(item.id), { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
        }).then(() => vrBusy(listVersions));
      };
      box.addEventListener("keydown", (e) => {
        if (e.key !== "Enter" && e.key !== "Escape") return;
        e.preventDefault();
        e.stopPropagation();
        finish(e.key === "Enter");
      });
      box.addEventListener("blur", () => finish(true));
    }
    async function goBack(item) {
      if (!await confirmDialog({ title: `Go back to “${item.name}”?`, message: "The song becomes what it was in this version. The song as it is now is kept as a version too, so you can return to it.", confirmLabel: "Go back to it" })) return;
      await settled();
      const before = JSON.stringify(song), got = await postJson(`${vrAt(item.id)}/restore`, { version });
      undo.push(before);
      redo.length = 0;
      lastKey = null;
      selected = null;
      ({ song, title, version, score, problems } = got);
      song.own_words = song.own_words || [];
      credits = { composer: got.credits.composer, subtitle: got.credits.subtitle, year: got.credits.year, dedication: got.credits.dedication };
      composerShown = got.credits.composer_shown ?? null;
      $("#staff").innerHTML = got.staff_svg;
      dropCopy();
      vrDialog.close();
      settings();
      goTo(at.bar, at.voice, at.pulse);
      showState("Saved");
      carryOn();
      toast(`The song is now “${item.name}”.${got.kept_as ? ` What it was is kept as “${got.kept_as}”.` : ""}`, "success");
    }
    // One version (or the song now) as {song, title, credits}.
    const vrContent = (id) => (id === NOW ? { song, title, credits } : request(vrAt(id)));
    async function compare(oldId, nowId) {
      const choices = `<option value="${NOW}">The song now</option>${vrItems.map((v) => `<option value="${esc(v.id)}">${esc(v.name)}</option>`).join("")}`;
      for (const [id, value] of [["#vr-old", oldId], ["#vr-now", nowId]]) { $(id).innerHTML = choices; $(id).value = value; }
      const [old, now] = await Promise.all([vrContent(oldId), vrContent(nowId)]);
      const rows = Versions.bars(old.song, now.song), whole = Versions.whole(old, now), changed = rows.filter((row) => row.kind !== "same");
      const nameIn = (side, n) => (side.song.pickup ? (n === 0 ? "Pickup" : `Bar ${n}`) : `Bar ${n + 1}`);
      const sides = (a, b) => `<del>${esc(a) || "nothing"}</del><ins>${esc(b) || "nothing"}</ins>`;
      const shown = (row) => {
        const a = row.before === null ? {} : Versions.parts(old.song, row.before), b = row.after === null ? {} : Versions.parts(now.song, row.after);
        const here = row.after === null ? nameIn(old, row.before) : nameIn(now, row.after);
        if (row.kind !== "changed") {
          const all = row.kind === "added" ? b : a, text = Object.entries(all).filter(([name, value]) => value && (name.endsWith("notes") || name.endsWith("words")));
          return `<div class="vr-row"><b>${here}</b><span class="vr-kind is-${row.kind}">${row.kind === "added" ? "Added" : "Taken out"}</span>${text.map(([name, value]) => `<div class="vr-part"><i>${esc(name)}</i><${row.kind === "added" ? "ins" : "del"}>${esc(value)}</${row.kind === "added" ? "ins" : "del"}></div>`).join("")}</div>`;
        }
        const moved = row.before !== null && nameIn(old, row.before) !== here ? `<small>was ${nameIn(old, row.before).toLowerCase()}</small>` : "";
        const told = (name, text) => (name === "key" ? keyName(text) : text);
        return `<div class="vr-row"><b>${here}</b><span class="vr-kind">Changed</span>${moved}${row.what.filter((name) => name !== "length").map((name) => `<div class="vr-part"><i>${esc(name)}</i>${sides(told(name, a[name] || ""), told(name, b[name] || ""))}</div>`).join("")}</div>`;
      };
      $("#vr-diff").innerHTML = `<p class="hint">${changed.length || whole.length ? `${changed.length ? `${countBars(changed.length)} differ${changed.length === 1 ? "s" : ""}` : "Every bar is the same"}, ${countBars(rows.length - changed.length)} the same.` : "These two are the same."}</p>`
        + (whole.length ? `<div class="vr-row"><b>The song</b>${whole.map(([name, a, b]) => `<div class="vr-part"><i>${name}</i>${sides(a, b)}</div>`).join("")}</div>` : "")
        + changed.map(shown).join("");
      showAll(false);
    }
    $("#vr-back").addEventListener("click", () => showAll(true));
    for (const id of ["#vr-old", "#vr-now"]) $(id).addEventListener("change", () => vrBusy(() => compare($("#vr-old").value, $("#vr-now").value)));

    // --- Listening --------------------------------------------------------------------------------
    const quarters = (text) => { const [n, d] = String(text).split("/"); return Number(n) / Number(d || 1); };
    function fromBar(whole, first) {
      const origin = quarters(whole.measures[first].start_offset);
      // The loudness in force at that bar, each voice's last dynamic before it, goes along.
      const inForce = new Map();
      for (const m of whole.measures.slice(0, first)) for (const mk of m.markings || []) if (mk.kind === "dynamic" && !/^(sf|fz|rf|fp)/.test(mk.value)) {
        if (!mk.part_id) inForce.clear();
        inForce.set(mk.part_id || "", { ...mk, offset: "0" });
      }
      return { ...whole, measures: whole.measures.slice(first).map((m, k) => ({
        ...m, markings: k ? m.markings : [...inForce.values(), ...(m.markings || [])], start_offset: String(quarters(m.start_offset) - origin),
        events: m.events.map((ev) => ({ ...ev, onset: String(quarters(ev.onset) - origin) })),
      })) };
    }
    function showPlaying(index) {
      $$(".is-playing").forEach((el) => el.classList.remove("is-playing"));
      if (index === null) return;
      $(`.cbar[data-bar="${index}"]`)?.classList.add("is-playing");
      const area = $(`#staff .bar-area[data-bar="${index}"]`);
      if (area) { area.classList.add("is-playing"); showInStaff(area); }
      const printed = song.finished && $(`#piece-sheet .bar-area[data-bar="${index}"]`);
      if (!printed) return;
      printed.classList.add("is-playing");
      const box = printed.getBoundingClientRect();
      if (box.top < 70 || box.bottom > window.innerHeight) window.scrollBy({ top: box.top - 90, behavior: "smooth" });
    }
    function playButton(on) {
      $("#play .material-symbols-outlined").textContent = on ? "stop" : "play_arrow";
      $("#play [data-label]").textContent = on ? "Stop" : "Play";
    }
    // Tempo, voices and doh as the song has them; the music starts at bar `first`.
    function playing(first = 0) {
      const heard = $("#listen").value;
      const pitch = (d) => ({ C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[d[0]] + (d[1] === "#" ? 1 : d[1] === "b" ? -1 : 0) + 12) % 12;
      return {
        bpm: (song.tempo * (compound(song.beats) ? 3 : 1) * 4) / song.beat_type,  // the player counts quarters
        parts: heard ? [heard] : null,
        dohAt: (index) => pitch(dohAt(first + index)),
      };
    }
    let playedFrom = 0;  // the bar the music was started from
    async function play(first, resume = 0) {
      playedFrom = first;
      await save();
      const started = ScorePlayer.play(fromBar(score, first), {
        ...playPrefs(), ...playing(first), resume,
        onMeasure: (index) => showPlaying(first + index),
        onEnd: () => { showPlaying(null); playButton(false); },
      });
      playButton(ScorePlayer.isPlaying());
      if (!started) toast("There are no notes to play yet");
    }
    $("#play").addEventListener("click", () => { if (ScorePlayer.isPlaying()) ScorePlayer.stop(); else play(0); });
    $("#play-here").addEventListener("click", () => play(at.bar));
    // A change while the music plays (sound, voices, tempo, notes, words) is heard from the bar it has reached.
    function carryOn() {
      if (!ScorePlayer.isPlaying()) return;
      const reached = ScorePlayer.position() || 0;
      ScorePlayer.stop();
      play(playedFrom, reached);
    }
    $("#listen").addEventListener("change", carryOn);
    bindSoundPickers($("#sing-pick"), $("#inst-pick"), carryOn);
    bindPlaySettings($("#sound-btn"), carryOn, {
      score: () => score, options: playing, name: () => title,
    });

    // --- Words dragged on the staff ----------------------------------------------------------------
    // The staff marks each word (.word-spot) and each note (.note-spot) with its bar and its place in
    // the bar. A word put down on another note of its bar rewrites that bar's line of words; the
    // words after it move along only when they are in the way, and "_" keeps a note without a word.
    const placeOf = (text) => { const [a, b] = String(text).split("/").map(Number); return b ? a / b : a; };
    // The moments of a bar where a voice singing the main words strikes a note (as in compose.py):
    // the words are the whole choir's. ``event`` is the highest note struck then, ``above`` whether
    // the soprano or alto (the notes just above the words) strikes one.
    function sungNotes(bar, verse = 1) {
      const measure = score?.measures?.[bar];
      if (!measure) return [];
      const own = (v) => v !== voices()[0] && song.own_words.includes(v) && !!(song.bars[bar].part_words?.[v]?.[verse - 1] || "").trim();
      const singing = voices().filter((v) => !own(v)), high = singing.filter((v) => v === "S" || v === "A");
      const start = placeOf(measure.start_offset), found = new Map();
      for (const e of measure.events) {
        if (!singing.includes(e.part_id) || e.kind !== "note" || ["stop", "continue"].includes(e.tie) || ["stop", "continue"].includes(e.slur)) continue;
        const at = placeOf(e.onset) - start, key = at.toFixed(6), seen = found.get(key);
        const isAbove = high.includes(e.part_id), isTop = e.part_id === voices()[0];
        if (!seen) found.set(key, { at, event: e, above: isAbove, top: isTop });
        else {
          if (ORDER.indexOf(e.part_id) < ORDER.indexOf(seen.event.part_id)) seen.event = e;
          seen.above ||= isAbove;
          seen.top ||= isTop;
        }
      }
      const list = [...found.values()].sort((x, y) => x.at - y.at);
      if (!high.length) list.forEach((m) => { m.above = true; });
      return list;
    }
    function lyricOf(event, verse) {
      if (verse === 1) return event.lyric ? { text: event.lyric, on: ["begin", "middle"].includes(event.lyric_syllabic) } : null;
      const line = (event.more_lyrics || []).find((l) => l.verse === verse);
      return line?.text ? { text: line.text, on: ["begin", "middle"].includes(line.syllabic) } : null;
    }
    // Which moments the server gives a bar's syllables to (as in compose.py): the melody's first,
    // then the rest of soprano and alto, then the other voices'; within each, one a pulse first.
    function takers(notes, count, bar) {
      if (count >= notes.length) return notes.map((_, k) => k);
      const unit = 4 / timeAt(bar)[1], pulse = (k) => Math.floor(notes[k].at / unit + 1e-9);
      const pick = (pool, need) => {
        if (need >= pool.length) return pool;
        const firsts = pool.filter((k, n) => n === 0 || pulse(k) !== pulse(pool[n - 1]));
        if (need <= firsts.length) return firsts.slice(0, need);
        const extra = pool.filter((k) => !firsts.includes(k)).slice(0, need - firsts.length);
        return pool.filter((k) => firsts.includes(k) || extra.includes(k));
      };
      let chosen = [];
      for (const inTier of [(n) => n.top, (n) => n.above, () => true]) {
        const need = count - chosen.length;
        if (need <= 0) break;
        const pool = notes.map((_, k) => k).filter((k) => inTier(notes[k]) && !chosen.includes(k));
        chosen = [...chosen, ...pick(pool, need)].sort((x, y) => x - y);
      }
      return chosen;
    }
    function moveWord(bar, verse, fromAt, toAt) {
      const notes = sungNotes(bar, verse);
      const from = notes.findIndex((n) => Math.abs(n.at - fromAt) < 1e-6), to = notes.findIndex((n) => Math.abs(n.at - toAt) < 1e-6);
      if (from < 0 || to < 0 || from === to) return false;
      const typed = (song.bars[bar].words[verse - 1] || "").split(/\s+/).flatMap((w) => w.split(/(?<=[^-])-+/)).filter((p) => p.replace(/-/g, ""));
      if (typed.length > notes.length) { toast("This bar has more syllables than places with a note: shorten its words first", "error"); return false; }
      const words = [], places = [];
      notes.forEach((n, k) => { const sung = lyricOf(n.event, verse); if (sung) { words.push(sung); places.push(k); } });
      const which = places.indexOf(from);
      if (which < 0) return false;
      places[which] = to;
      for (let k = which + 1; k < places.length; k++) places[k] = Math.max(places[k], places[k - 1] + 1);
      for (let k = which - 1; k >= 0; k--) places[k] = Math.min(places[k], places[k + 1] - 1);
      if (places[0] < 0 || places[places.length - 1] >= notes.length) { toast("There is no room for the other words of this bar", "error"); return false; }
      // As few marks as will do: the words alone when the server would put them there anyway.
      const plain = takers(notes, words.length, bar);
      let text;
      if (plain.every((k, n) => k === places[n])) text = words.map((w) => w.text + (w.on ? "-" : "")).join(" ");
      else {
        const last = places[places.length - 1];
        text = notes.slice(0, last + 1).map((_, k) => { const n = places.indexOf(k); return n < 0 ? "_" : words[n].text + (words[n].on ? "-" : ""); }).join(" ");
        if (!takers(notes, last + 1, bar).every((k, n) => k === n)) text += " _".repeat(notes.length - last - 1);
      }
      change(null, () => {
        const line = song.bars[bar].words;
        while (line.length < verse) line.push("");
        line[verse - 1] = text;
      }, true);
      return true;
    }
    function dragWords() {
      const view = $("#staff");
      let held = null;
      const spotsOf = (bar) => [...view.querySelectorAll(`.note-spot[data-bar="${bar}"]`)]
        .filter((s) => sungNotes(bar).some((n) => Math.abs(n.at - placeOf(s.dataset.at)) < 1e-6));
      const nearest = (x) => {
        let best = null, gap = Infinity;
        for (const s of held.targets) {
          const box = s.getBoundingClientRect(), d = Math.abs(box.left + box.width / 2 - x);
          if (d < gap) { gap = d; best = s; }
        }
        return best;
      };
      view.addEventListener("pointerdown", (e) => {
        const spot = e.target.closest?.(".word-spot");
        if (!spot || e.button > 0) return;
        e.preventDefault();
        const bar = Number(spot.dataset.bar), verse = Number(spot.dataset.verse || 1), at = placeOf(spot.dataset.at);
        const note = sungNotes(bar).find((n) => Math.abs(n.at - at) < 1e-6);
        const ghost = document.createElement("div");
        ghost.className = "word-ghost";
        ghost.textContent = (note && lyricOf(note.event, verse)?.text) || "";
        document.body.append(ghost);
        held = { spot, bar, verse, at, ghost, x0: e.clientX, y0: e.clientY, moved: false, target: null, targets: spotsOf(bar) };
        spot.classList.add("is-held");
        spot.setPointerCapture?.(e.pointerId);
        place(e);
      });
      const place = (e) => {
        held.ghost.style.left = `${e.clientX}px`;
        held.ghost.style.top = `${e.clientY}px`;
        if (Math.hypot(e.clientX - held.x0, e.clientY - held.y0) > 5) held.moved = true;
        held.ghost.classList.toggle("hidden", !held.moved);
        const target = held.moved ? nearest(e.clientX) : null;
        if (target !== held.target) { held.target?.classList.remove("is-target"); target?.classList.add("is-target"); held.target = target; }
      };
      view.addEventListener("pointermove", (e) => { if (held) place(e); });
      const end = async (e, drop) => {
        if (!held) return;
        const h = held;
        held = null;
        h.ghost.remove();
        h.spot.classList.remove("is-held");
        h.target?.classList.remove("is-target");
        if (!drop) return;
        if (!h.moved) {  // a tap on a word: write the words of that bar
          const input = $(`.words[data-bar="${h.bar}"][data-verse="${h.verse - 1}"]:not([data-own])`);
          if (input) { input.focus(); input.scrollIntoView({ block: "nearest" }); }
          return;
        }
        if (!h.target) return;
        await save();  // the notes and words as the server last made them
        moveWord(h.bar, h.verse, h.at, placeOf(h.target.dataset.at));
      };
      view.addEventListener("pointerup", (e) => end(e, true));
      view.addEventListener("pointercancel", (e) => end(e, false));
      document.addEventListener("keydown", (e) => { if (held && e.key === "Escape") end(e, false); });
    }

    // --- Staff, export ---------------------------------------------------------------------------------
    $("#staff").addEventListener("click", (e) => {
      const area = e.target.closest(".bar-area");
      if (area) focusCell(Number(area.dataset.bar), at.voice, 0);
    });
    dragWords();
    const dockHeight = () => document.documentElement.style.setProperty("--dock", `${$("#dock").offsetHeight}px`);
    $("#dock-toggle").addEventListener("click", () => {
      const closed = $("#dock").classList.toggle("is-closed");
      $("#dock-toggle").setAttribute("aria-expanded", String(!closed));
      dockHeight();
    });
    $("#settings-toggle").addEventListener("click", (e) => {
      e.currentTarget.setAttribute("aria-expanded", String($("#editor").classList.toggle("show-settings")));
    });
    // An iPhone lays its keyboard over the page: lift the keys and staff above it.
    const seen = window.visualViewport;
    if (seen) {
      const lift = () => {
        const covered = seen.scale > 1.01 ? 0 : Math.max(0, window.innerHeight - seen.height - seen.offsetTop);
        $("#dock").style.bottom = `${covered}px`;
      };
      seen.addEventListener("resize", lift);
      seen.addEventListener("scroll", lift);
    }
    bindMenu($("#export-btn"), $("#export-menu"));
    $("#export-menu").addEventListener("click", async (e) => {
      const format = e.target.closest("[data-fmt]")?.dataset.fmt;
      if (!format) return;
      try {
        await save();
        if (dirty) throw new Error("The song could not be saved, so it was not exported");
        await downloadExport(projectId, format, title);
        if (problems.length) toast(`Exported, but ${problems.length === 1 ? "one place" : `${problems.length} places`} marked red could not be read`);
      } catch (err) { toast(err.message, "error"); }
    });
    const showShared = () => {
      $("#share-btn [data-label]").textContent = shared ? "Shared" : "Share";
      $("#share-btn").setAttribute("aria-label", shared ? "Shared" : "Share");
    };
    showShared();
    $("#share-btn").addEventListener("click", async () => {
      await save();
      if (dirty) { toast("The song isn't saved yet, so it can't be shared. Try again in a moment.", "error"); return; }
      const before = shared, done = await shareDialog(projectId, before);
      if (!done) return;
      shared = done.id;
      showShared();
      toast(!done.id ? "Taken out of the library" : before ? "The library copy is up to date" : "Shared in the library", "success");
    });
    // --- The complete piece: after comparing, the song alone in one notation ---------------------
    let pieceTurn = 0;
    async function showPiece(notation) {
      const turn = ++pieceTurn;
      if (song.finished !== notation) { song.finished = notation; touched(); }
      choose(null);
      closeMenu();
      $("#editor").classList.add("is-finished");
      $("#piece").classList.remove("hidden");
      $("#title").readOnly = true;
      $$("[data-piece]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.piece === notation)));
      await save();
      try {
        if (dirty) throw new Error("The song isn't saved yet. Try again in a moment.");
        const got = await request(`${path}/piece?notation=${notation}`);
        if (turn !== pieceTurn) return;
        $("#piece-sheet").innerHTML = got.svg;
        const left = problems.length, note = $("#piece-note");
        note.textContent = left ? `${left === 1 ? "One place" : `${left} places`} in the song could not be read and sound${left === 1 ? "s" : ""} as a rest. Go back to editing to put it right.` : "";
        note.classList.toggle("hidden", !left);
      } catch (err) { if (turn === pieceTurn) toast(err.message, "error"); }
    }
    function backToEditing() {
      pieceTurn++;
      song.finished = null;
      touched();
      $("#editor").classList.remove("is-finished");
      $("#piece").classList.add("hidden");
      $("#title").readOnly = false;
      dockHeight();
      goTo(at.bar, at.voice, at.pulse);
    }
    $$("[data-finish]").forEach((b) => b.addEventListener("click", () => {
      // First in the notation the sheet did not have.
      showPiece(pictures.find((p) => p.read)?.notation === "solfa" ? "staff" : "solfa");
      window.scrollTo(0, 0);
    }));
    $("#piece").addEventListener("click", (e) => {
      const notation = e.target.closest("[data-piece]")?.dataset.piece, area = e.target.closest(".bar-area");
      if (notation && notation !== song.finished) showPiece(notation);
      else if (area) { if (ScorePlayer.isPlaying()) ScorePlayer.stop(); play(Number(area.dataset.bar)); }
    });
    $("#piece-back").addEventListener("click", backToEditing);
    $("#piece-pdf").addEventListener("click", () => $(`#export-menu [data-fmt="${song.finished === "staff" ? "pdf" : "solfa-pdf"}"]`).click());
    let resizing;
    window.addEventListener("resize", () => {
      clearTimeout(resizing);
      resizing = setTimeout(() => { dockHeight(); if (fitColumns() !== columns) render(); }, 150);
    });

    // Typing from a sheet, or on a phone, needs the room; the staff opens with its button.
    // After a refresh the page comes back as it was: the same place, panels and half-typed details.
    const view = viewMemory(`song-${projectId}`), was = view.saved;
    onLeave(() => view.keep({
      at: { ...at }, scrollY: window.scrollY, staff: $("#staff").scrollTop,
      settings: $("#editor").classList.contains("show-settings"), dockClosed: $("#dock").classList.contains("is-closed"),
      listen: $("#listen").value, draft: dialogDraft(creditsDialog),
    }));
    const dockClosed = was.dockClosed ?? ((pictures?.length && window.innerHeight < 1300) || window.innerWidth < 640 || window.innerHeight < 500);
    if (dockClosed) $("#dock-toggle").click();
    if (was.settings) $("#settings-toggle").click();
    settings();
    if (was.listen && voices().includes(was.listen)) $("#listen").value = was.listen;
    dockHeight();
    render();
    if (dirty) { showState("Saving…"); save(); } else showState("Saved");
    const back = was.at, fits = back && back.bar < song.bars.length && voices().includes(back.voice) && back.pulse < pulses(back.bar);
    if (fits) focusCell(back.bar, back.voice, back.pulse); else focusCell(0, at.voice, 0);
    if (was.scrollY !== undefined) requestAnimationFrame(() => { window.scrollTo(0, was.scrollY); $("#staff").scrollTop = was.staff || 0; });
    if (was.draft?.id === "credits-dialog") { $("#credits-btn").click(); restoreDraft(was.draft); }
    showReading();
    if (song.finished) showPiece(song.finished);
  }
})();
