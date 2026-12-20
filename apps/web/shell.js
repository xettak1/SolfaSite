// SolfaSite shared shell: auth guard, API client, top bar, toasts, dialogs,
// preferences and format helpers. Loaded by every page.
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const api = "/api/v1";

function getToken() { return sessionStorage.getItem("solfasite-token"); }
function setToken(t) { t ? sessionStorage.setItem("solfasite-token", t) : sessionStorage.removeItem("solfasite-token"); }
function authHeaders(extra = {}) { return { ...extra, Authorization: `Bearer ${getToken()}` }; }

// What to say when the server gave no words of its own.
const OFFLINE = "Can't reach SolfaSite. Check your connection and try again.";
const NOT_DONE = "That didn't work. Please try again in a moment.";
async function send(path, options = {}) {
  let res;
  try { res = await fetch(`${api}${path}`, { ...options, headers: authHeaders(options.headers || {}) }); }
  catch { throw new Error(OFFLINE); }
  if (res.ok) return res;
  let msg = "";
  try { const b = await res.json(); msg = b.error?.message || b.detail; } catch {}
  // On the sign-in page a 401 is a wrong password, not an ended session.
  if (res.status === 401 && getToken()) leaveSession("expired");
  throw Object.assign(new Error(typeof msg === "string" && msg ? msg : NOT_DONE), { status: res.status });
}
async function request(path, options = {}) {
  const res = await send(path, options);
  if (res.status === 204) return null;
  try { return await res.json(); } catch { throw new Error(NOT_DONE); }
}
const postJson = (path, body) => request(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

function requireAuth() {
  if (!getToken()) { window.location.href = "/index.html"; return false; }
  return true;
}
function forgetSession() {
  const token = getToken();
  // End it on the server too; "keepalive" lets this finish while the page changes.
  if (token) fetch(`${api}/auth/logout`, { method: "POST", headers: authHeaders(), keepalive: true }).catch(() => {});
  setToken(null);
  sessionStorage.removeItem("solfasite-user");
}
function signOut() { forgetSession(); window.location.href = "/index.html"; }
// Signed out by the clock: say why, and come back to this page after signing in.
function leaveSession(reason) {
  forgetSession();
  const back = encodeURIComponent(window.location.pathname + window.location.search);
  window.location.href = `/index.html?${reason}=1&next=${back}`;
}
// Only the app's own pages may follow a sign-in.
function pageAfterSignIn() {
  const next = new URLSearchParams(window.location.search).get("next") || "";
  return /^\/(library|review|converter|composer|processing|shared|settings)\.html(\?[^#\\]*)?$/.test(next) ? next : "/library.html";
}

// Escape text before putting it into HTML.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// --- Preferences (per browser; never required for the app to work) --------
const PLAY_DEFAULTS = { singing: "none", instrument: "plain", mix: { S: 1, A: 1, T: 1, B: 1 }, countIn: false, metronome: false, loop: false };
const PREF_DEFAULTS = { profile: "curwen_la_minor_v1", bpm: 90, hints: true, play: PLAY_DEFAULTS };
function getPrefs() {
  try { return { ...PREF_DEFAULTS, ...JSON.parse(localStorage.getItem("solfasite-prefs") || "{}") }; }
  catch { return { ...PREF_DEFAULTS }; }
}
function setPrefs(prefs) {
  try { localStorage.setItem("solfasite-prefs", JSON.stringify(prefs)); return true; } catch { return false; }
}

const PROFILES = {
  curwen_la_minor_v1: { name: "Curwen", detail: "Minor keys sung on lah. Chromatics de, re, fe, se, le / ra, ma, ba, lo, ta." },
  movable_do_doh_minor_v1: { name: "Movable doh", detail: "Minor keys sung on doh, with lowered me, le and te." },
};
const profileName = (id) => PROFILES[id]?.name || id || "—";

// --- How the music plays: kept per browser, used by every page that plays ------------------
const SINGING = [["none", "No singing"], ["ah", "Singing \"ah\""], ["solfa", "Singing the sol-fa names"], ["words", "Singing the words"]];
const INSTRUMENTS = [
  ["none", "No instrument"], ["plain", "Plain tone"], ["piano", "Piano"], ["epiano", "Electric piano"], ["organ", "Organ"],
  ["guitar", "Guitar"], ["strings", "Strings"], ["flute", "Flute"], ["clarinet", "Clarinet"], ["trumpet", "Trumpet"],
];
const MIX = [[0, "Off"], [0.35, "Soft"], [1, "Normal"], [1.7, "Loud"]];
const VOICE_NAMES = { S: "Soprano", A: "Alto", T: "Tenor", B: "Bass" };
// Keeps the choice and tells every control that shows it (the menu, the pickers by Play).
function savePlayPrefs(p) {
  if (p.singing === "none" && p.instrument === "none") p.instrument = "plain";
  setPrefs({ ...getPrefs(), play: p });
  document.dispatchEvent(new CustomEvent("play-prefs"));
}
function setPlaySound(p, key, value) {
  if (key === "singing" && p.singing === "none" && value !== "none" && p.instrument === "plain") {
    p.instrument = "none";
  }
  p[key] = value;
}
// The singing and the instrument, chosen beside the Play button; ``changed`` is told after.
function bindSoundPickers(singing, instrument, changed = () => {}) {
  const fill = () => {
    const p = playPrefs(), options = (list, now) => list.map(([id, name]) => `<option value="${id}" ${id === now ? "selected" : ""}>${name}</option>`).join("");
    singing.innerHTML = options(SINGING, p.singing);
    instrument.innerHTML = options(INSTRUMENTS, p.instrument);
  };
  const pick = (key) => (e) => { const p = playPrefs(); setPlaySound(p, key, e.target.value); savePlayPrefs(p); changed(p); };
  singing.addEventListener("change", pick("singing"));
  instrument.addEventListener("change", pick("instrument"));
  document.addEventListener("play-prefs", fill);
  fill();
}
function playPrefs() {
  const saved = getPrefs().play || {};
  const p = { ...PLAY_DEFAULTS, ...saved, mix: { ...PLAY_DEFAULTS.mix, ...(saved.mix || {}) } };
  if (saved.sound && !saved.singing) {  // saved before singing and instrument were two choices
    const sings = { choir: "ah", solfa: "solfa", words: "words" }[saved.sound];
    Object.assign(p, sings ? { singing: sings, instrument: "none" } : { singing: "none", instrument: saved.sound });
  }
  delete p.sound;
  if (p.singing === "none" && p.instrument === "none") p.instrument = "plain";
  return p;
}
// A panel under ``button`` to choose the sound, each voice's loudness, counting in,
// the metronome and playing again. ``changed`` is told after every choice; ``options()``
// gives what the page would play, for saving it as an audio file named ``name()``.
function bindPlaySettings(button, changed = () => {}, { score, options, name } = {}) {
  const panel = document.createElement("div");
  panel.className = "menu hidden play-settings";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "How the music plays");
  button.after(panel);
  const draw = () => {
    const p = playPrefs();
    panel.innerHTML = `<div class="menu-heading">Sound</div>
      <label class="choice-row"><span>Singing</span><select class="select select-sm" data-singing aria-label="Singing">${SINGING.map(([id, name]) => `<option value="${id}" ${id === p.singing ? "selected" : ""}>${name}</option>`).join("")}</select></label>
      <label class="choice-row"><span>Instrument</span><select class="select select-sm" data-instrument aria-label="Instrument">${INSTRUMENTS.map(([id, name]) => `<option value="${id}" ${id === p.instrument ? "selected" : ""}>${name}</option>`).join("")}</select></label>
      <p class="hint ${p.singing !== "none" ? "" : "hidden"}">The voices are made by the computer: they sound like a machine, not a choir.${p.instrument !== "none" ? " The instrument plays softly under them." : ""}</p>
      <div class="menu-heading">Voices</div>
      ${Object.entries(VOICE_NAMES).map(([v, name]) => `<div class="mix-row"><span>${name}</span><span class="seg seg-sm" role="radiogroup" aria-label="${name}">${MIX.map(([level, label]) =>
        `<button type="button" role="radio" data-voice="${v}" data-level="${level}" aria-checked="${p.mix[v] === level}">${label}</button>`).join("")}</span></div>`).join("")}
      <div class="menu-sep"></div>
      <label class="choice-line"><input type="checkbox" data-opt="countIn" ${p.countIn ? "checked" : ""}/>Count in one bar</label>
      <label class="choice-line"><input type="checkbox" data-opt="metronome" ${p.metronome ? "checked" : ""}/>Metronome</label>
      <label class="choice-line"><input type="checkbox" data-opt="loop" ${p.loop ? "checked" : ""}/>Play again at the end</label>
      <div class="flex flex-wrap gap-2 mt-1">${score ? '<button type="button" class="btn btn-secondary btn-sm" data-save><span class="material-symbols-outlined icon-xs">download</span>Save as audio</button>' : ""}
        <button type="button" class="btn btn-ghost btn-sm" data-reset>Back to the usual</button></div>
      ${score ? '<p class="hint !mt-0">The audio file plays as chosen above: a part loud and the others soft makes a practice track.</p>' : ""}`;
  };
  const save = (change) => {
    const p = playPrefs();
    change(p);
    savePlayPrefs(p);
    changed(p);
  };
  document.addEventListener("play-prefs", draw);
  panel.addEventListener("change", (e) => {
    if (e.target.matches("[data-singing]")) save((p) => setPlaySound(p, "singing", e.target.value));
    else if (e.target.matches("[data-instrument]")) save((p) => setPlaySound(p, "instrument", e.target.value));
    else if (e.target.dataset.opt) save((p) => { p[e.target.dataset.opt] = e.target.checked; });
  });
  panel.addEventListener("click", (e) => {
    e.stopPropagation();
    const level = e.target.closest("[data-level]");
    if (level) save((p) => { p.mix[level.dataset.voice] = Number(level.dataset.level); });
    if (e.target.closest("[data-reset]")) save((p) => Object.assign(p, structuredClone(PLAY_DEFAULTS)));
    const saving = e.target.closest("[data-save]");
    if (saving) saveAudio(saving);
  });
  async function saveAudio(button) {
    const music = score?.();
    if (!music) { toast("There are no notes to save yet"); return; }
    button.disabled = true;
    button.lastChild.textContent = "Making the file…";
    try {
      const made = await window.ScorePlayer.render(music, { ...playPrefs(), ...options() });
      if (!made) { toast("There are no notes to save with these voices"); return; }
      const url = URL.createObjectURL(window.ScorePlayer.wav(made)), a = document.createElement("a");
      const base = (name?.() || "").replace(/[\\/:*?"<>|]+/g, "").trim().replace(/\s+/g, "-") || "solfasite";
      a.href = url;
      a.download = `${base}.wav`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) { toast(`The audio file could not be made: ${err.message}`, "error"); }
    finally { button.disabled = false; button.lastChild.textContent = "Save as audio"; }
  }
  draw();
  bindMenu(button, panel);
  return panel;
}

// --- Top bar ----------------------------------------------------------------
const NAV_ITEMS = [
  { id: "library", label: "Scores", href: "/library.html" },
  { id: "composer", label: "Compose", href: "/composer.html" },
  { id: "shared", label: "Library", href: "/shared.html" },
  { id: "settings", label: "Settings", href: "/settings.html" },
];

function buildShell(activeId) {
  const user = sessionStorage.getItem("solfasite-user") || "";
  const initial = esc((user[0] || "?").toUpperCase());
  const nav = NAV_ITEMS.map((n) => `<a href="${n.href}" class="topbar-link${n.id === "settings" ? " max-sm:hidden" : ""}"${n.id === activeId ? ' aria-current="page"' : ""}>${n.label}</a>`).join("");
  const header = `
<header class="topbar">
  <div class="max-w-[1400px] mx-auto h-14 px-3 sm:px-6 flex items-center gap-1.5 sm:gap-6">
    <a href="/library.html" class="flex items-center gap-2.5 shrink-0" aria-label="SolfaSite home">
      <span class="brand-mark">d·r</span>
      <span class="brand-name hidden sm:inline">SolfaSite</span>
    </a>
    <nav class="topbar-nav" aria-label="Main">${nav}</nav>
    <div class="ml-auto flex items-center gap-2">
      <a href="/converter.html" class="btn btn-primary btn-sm"><span class="material-symbols-outlined icon-xs">add</span><span class="hidden sm:inline">New score</span></a>
      <div class="relative">
        <button type="button" id="user-menu-btn" class="avatar" aria-haspopup="menu" aria-expanded="false" aria-label="Account">${initial}</button>
        <div id="user-menu" class="menu hidden right-0 mt-2" role="menu">
          <div class="px-2.5 py-2"><div class="text-[12px] text-muted">Signed in as</div><div class="text-[13.5px] font-medium truncate max-w-[220px]">${esc(user) || "—"}</div></div>
          <div class="menu-sep"></div>
          <a class="menu-item" role="menuitem" href="/settings.html"><span class="material-symbols-outlined">settings</span>Settings</a>
          <button class="menu-item" role="menuitem" type="button" data-signout><span class="material-symbols-outlined">logout</span>Sign out</button>
        </div>
      </div>
    </div>
  </div>
</header>`;
  document.body.insertAdjacentHTML("afterbegin", header);
  bindMenu($("#user-menu-btn"), $("#user-menu"));
  $$("[data-signout]").forEach((el) => el.addEventListener("click", signOut));
}

// A button that opens/closes a dropdown; closes on outside click or Escape.
// A menu opens under its button; on a phone that can reach past the screen's edge.
function keepOnScreen(menu) {
  menu.style.transform = menu.style.maxHeight = menu.style.overflowY = "";
  const width = document.documentElement.clientWidth, box = menu.getBoundingClientRect();
  const shift = box.left < 8 ? 8 - box.left : Math.min(0, width - 8 - box.right);
  if (shift) menu.style.transform = `translateX(${shift}px)`;
  if (width < 640 && box.bottom > window.innerHeight - 8) {
    menu.style.maxHeight = `${Math.max(220, window.innerHeight - 8 - box.top)}px`;
    menu.style.overflowY = "auto";
  }
}

function bindMenu(button, menu) {
  if (!button || !menu) return;
  const close = () => { menu.classList.add("hidden"); button.setAttribute("aria-expanded", "false"); };
  button.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = menu.classList.contains("hidden");
    $$(".menu").forEach((m) => m.classList.add("hidden"));
    menu.classList.toggle("hidden", !open);
    if (open) keepOnScreen(menu);
    button.setAttribute("aria-expanded", String(open));
  });
  menu.addEventListener("click", (e) => { if (e.target.closest(".menu-item")) close(); });
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
}

// The eye in a password box shows or hides what is typed there.
document.addEventListener("click", (e) => {
  const eye = e.target.closest?.("[data-eye]");
  if (!eye) return;
  const box = $(`#${eye.dataset.eye}`), show = box.type === "password", name = show ? "Hide password" : "Show password";
  box.type = show ? "text" : "password";
  eye.firstElementChild.textContent = show ? "visibility_off" : "visibility";
  eye.setAttribute("aria-pressed", String(show));
  eye.setAttribute("aria-label", name);
  eye.title = name;
});

// --- Toasts and dialogs -------------------------------------------------------
function toast(message, kind = "info") {
  let region = $("#toast-region");
  if (!region) { region = document.createElement("div"); region.id = "toast-region"; region.setAttribute("aria-live", "polite"); document.body.append(region); }
  const icon = { success: "check_circle", error: "error", warning: "warning", info: "info" }[kind] || "info";
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.innerHTML = `<span class="material-symbols-outlined">${icon}</span><span>${esc(message)}</span>`;
  region.append(el);
  setTimeout(() => el.remove(), kind === "error" ? 6000 : kind === "warning" ? 9000 : 3500);
}

function confirmDialog({ title, message, confirmLabel = "Confirm", danger = false }) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "modal";
    dialog.innerHTML = `<form method="dialog">
      <div class="modal-header"><h2>${esc(title)}</h2></div>
      <div class="modal-body text-muted">${esc(message)}</div>
      <div class="modal-footer"><button class="btn btn-secondary" value="cancel">Cancel</button><button class="btn ${danger ? "btn-danger" : "btn-primary"}" value="ok">${esc(confirmLabel)}</button></div>
    </form>`;
    document.body.append(dialog);
    dialog.addEventListener("close", () => { resolve(dialog.returnValue === "ok"); dialog.remove(); });
    dialog.showModal();
  });
}

// --- What a page looked like, so a refresh (even an accidental one) comes back to it ------------
// Kept for this browser tab only: where the writer was, what was scrolled, open panels, what
// was half typed in an open box. ``name`` tells pages (and songs) apart.
function viewMemory(name) {
  const key = `solfasite-view-${name}`;
  let saved = {};
  try { saved = JSON.parse(sessionStorage.getItem(key) || "{}") || {}; } catch {}
  const keep = (patch) => {
    saved = { ...saved, ...patch };
    try { sessionStorage.setItem(key, JSON.stringify(saved)); } catch {}
  };
  return { saved, keep };
}
// Runs ``fn`` when the page is about to go away (refresh, closing, another page): it saves the view.
function onLeave(fn) {
  window.addEventListener("pagehide", fn);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") fn(); });
}
// The values typed in an open dialog, by field id; and putting them back.
function fieldsOf(box) {
  const fields = {};
  for (const el of box?.querySelectorAll("input[id], textarea[id], select[id]") || []) {
    if (el.type === "password" || el.type === "file") continue;
    fields[el.id] = el.type === "checkbox" ? el.checked : el.value;
  }
  return fields;
}
function dialogDraft(dialog) { return dialog?.open ? { id: dialog.id, fields: fieldsOf(dialog) } : null; }
function restoreDraft(draft) {
  for (const [id, value] of Object.entries(draft?.fields || {})) {
    const el = document.getElementById(id);
    if (!el) continue;
    if (el.type === "checkbox") { el.checked = !!value; el.dispatchEvent(new Event("change")); }
    else if (el.value !== value) { el.value = value; el.dispatchEvent(new Event("input", { bubbles: true })); }
  }
}

// Close a <dialog> when its backdrop is clicked.
function closeOnBackdrop(dialog) {
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
}

// --- Idle sign-out ----------------------------------------------------------------
// A page nobody is using is signed out. Moving the mouse, typing, touching,
// scrolling and playing the score all count as use, in any tab. The API applies
// the same limit to its side of the session, so it is told when the page is in use.
const WARN_SECONDS = 60;
function idleLimit() { return (Number(sessionStorage.getItem("solfasite-idle")) || 1800) * 1000; }
function lastActive() { try { return Number(localStorage.getItem("solfasite-active")) || 0; } catch { return 0; } }

function watchIdle() {
  if (!getToken()) return;
  let seen = Date.now(), told = Date.now(), warning = null, done = false;
  const latest = () => Math.max(seen, lastActive());
  const mark = () => {
    seen = Date.now();
    try { localStorage.setItem("solfasite-active", String(seen)); } catch {}
  };
  const tell = () => {
    told = Date.now();
    request("/auth/active", { method: "POST" })
      .then((r) => sessionStorage.setItem("solfasite-idle", String(r.idle_timeout_seconds))).catch(() => {});
  };
  const check = () => {
    if (done) return;
    if (window.ScorePlayer?.isPlaying()) mark();
    const limit = idleLimit(), left = latest() + limit - Date.now();
    if (left <= 0) { done = true; leaveSession("idle"); return; }
    if (left > Math.min(WARN_SECONDS * 1000, limit / 2)) { warning?.remove(); warning = null; }
    else {
      if (!warning) {
        warning = document.createElement("dialog");
        warning.className = "modal";
        warning.id = "idle-warning";
        warning.innerHTML = `<form method="dialog"><div class="p-6"><h2 class="text-[17px] font-semibold">Are you still there?</h2>
          <p class="text-muted mt-2" role="timer">You will be signed out in <strong data-left></strong> seconds because this page is not in use.</p></div>
          <div class="px-6 pb-6 flex justify-end gap-2"><button class="btn btn-secondary" type="button" data-leave>Sign out now</button>
          <button class="btn btn-primary" value="stay">Stay signed in</button></div></form>`;
        warning.querySelector("[data-leave]").addEventListener("click", signOut);
        warning.addEventListener("close", () => { mark(); tell(); warning?.remove(); warning = null; });
        document.body.append(warning);
        warning.showModal();
      }
      warning.querySelector("[data-left]").textContent = String(Math.ceil(left / 1000));
    }
    // Keep the API's clock in step well inside the limit.
    if (latest() > told && Date.now() - told > Math.min(120000, limit / 4)) tell();
  };
  const onUse = () => {
    // After sleep the first movement must not revive a session that has run out,
    // and once the warning is up, only its button keeps the session.
    if (Date.now() - seen < 1000) return;
    check();
    if (!done && !warning) mark();
  };
  mark();
  tell();
  ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"]
    .forEach((type) => document.addEventListener(type, onUse, { passive: true, capture: true }));
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
  setInterval(check, 1000);
}
document.addEventListener("DOMContentLoaded", watchIdle);

// --- Letters of Ghanaian languages ---------------------------------------------
// A field marked data-letters shows ɛ, ɔ and the others beside it while it is
// being typed in. Alt with the key below types the same letter (Alt+Shift: capital).
const LETTERS_GH = [["ɛ", "Ɛ", "E"], ["ɔ", "Ɔ", "O"], ["ŋ", "Ŋ", "N"], ["ɖ", "Ɖ", "D"], ["ƒ", "Ƒ", "F"], ["ɣ", "Ɣ", "G"], ["ʋ", "Ʋ", "V"]];

function watchLetters() {
  let field = null, capital = false;
  const bar = document.createElement("div");
  bar.id = "letters";
  bar.setAttribute("role", "group");
  bar.setAttribute("aria-label", "Local letters");
  const draw = () => {
    bar.innerHTML = LETTERS_GH.map(([low, high, key]) => `<button type="button" class="letter" tabindex="-1" data-letter="${capital ? high : low}" title="Alt+${capital ? "Shift+" : ""}${key}">${capital ? high : low}</button>`).join("")
      + `<button type="button" class="letter" tabindex="-1" data-capital aria-pressed="${capital}" aria-label="Capital letters" title="Capital letters">⇧</button>`;
  };
  const insert = (letter) => {
    // As if typed: the field's own undo, its length limit and its "input" event all work.
    if (document.execCommand("insertText", false, letter)) return;
    if (field.maxLength >= 0 && field.value.length >= field.maxLength) return;
    field.setRangeText(letter, field.selectionStart, field.selectionEnd, "end");
    field.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const place = () => {
    if (!field || bar.classList.contains("is-docked")) return;
    const box = field.getBoundingClientRect(), seen = window.visualViewport;
    const top = seen?.offsetTop || 0, bottom = top + (seen?.height || window.innerHeight), width = document.documentElement.clientWidth;
    const below = box.bottom + 6, fits = below + bar.offsetHeight <= bottom - 4;
    bar.style.top = `${Math.max(top + 4, fits ? below : box.top - bar.offsetHeight - 6)}px`;
    bar.style.left = `${Math.max(8, Math.min(box.left, width - bar.offsetWidth - 8))}px`;
  };
  const hide = () => {
    field = null;
    bar.remove();
    $("#dock")?.classList.remove("has-letters");
  };
  const show = (el) => {
    hide();
    field = el;
    capital = false;
    draw();
    // The composer has a strip for keys already: the letters take its place.
    const dock = el.dataset.letters === "dock" && $("#dock .dock-bar");
    bar.classList.toggle("is-docked", Boolean(dock));
    if (dock) { dock.prepend(bar); $("#dock").classList.add("has-letters"); return; }
    (el.closest("dialog") || document.body).append(bar);
    place();
  };
  // Pressing a letter must not take the caret out of the field.
  ["pointerdown", "mousedown"].forEach((type) => bar.addEventListener(type, (e) => e.preventDefault()));
  bar.addEventListener("click", (e) => {
    const button = e.target.closest("button");
    if (!button || !field) return;
    e.stopPropagation();
    if (button.dataset.letter) insert(button.dataset.letter);
    const next = "capital" in button.dataset && !capital;
    if (next !== capital) { capital = next; draw(); }
  });
  document.addEventListener("focusin", (e) => { if (e.target.matches?.("[data-letters]")) show(e.target); else if (field) hide(); });
  document.addEventListener("focusout", (e) => { if (e.target === field) hide(); });
  document.addEventListener("keydown", (e) => {
    if (!field || e.target !== field || !e.altKey || e.ctrlKey || e.metaKey) return;
    const letter = LETTERS_GH.find(([, , key]) => e.code === `Key${key}`);
    if (!letter) return;
    e.preventDefault();
    e.stopPropagation();
    insert(letter[e.shiftKey ? 1 : 0]);
  }, true);
  document.addEventListener("scroll", place, { passive: true, capture: true });
  window.addEventListener("resize", place);
  window.visualViewport?.addEventListener("resize", place);
  if (document.activeElement?.matches("[data-letters]")) show(document.activeElement);
}
document.addEventListener("DOMContentLoaded", watchLetters);

// --- Formatting -----------------------------------------------------------------
function fmtBytes(n) { if (!n) return "—"; if (n < 1024) return `${n} B`; if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`; return `${(n / 1048576).toFixed(1)} MB`; }
function fmtDate(iso) { if (!iso) return "—"; return new Date(iso).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }); }
function fmtTime(iso) { if (!iso) return ""; return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }); }
function fmtRelative(iso) {
  if (!iso) return "—";
  const seconds = (Date.now() - new Date(iso).getTime()) / 1000;
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)} h ago`;
  if (seconds < 7 * 86400) return `${Math.floor(seconds / 86400)} d ago`;
  return fmtDate(iso);
}
function pitchName(pitch) { if (!pitch) return "—"; const acc = pitch.alter > 0 ? "#".repeat(pitch.alter) : pitch.alter < 0 ? "b".repeat(-pitch.alter) : ""; return `${pitch.step}${acc}${pitch.octave}`; }

// Save a file the API made. `path` answers with the file itself.
const FILE_ENDINGS = { "solfa-pdf": "tonic-solfa.pdf", pdf: "staff.pdf", "combined-pdf": "staff-and-solfa.pdf" };
async function saveFile(path, format, name) {
  const res = await send(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ format }) });
  const url = URL.createObjectURL(await res.blob()), a = document.createElement("a");
  const base = (name || "").replace(/[\\/:*?"<>|]+/g, "").trim().replace(/\s+/g, "-") || "solfasite";
  a.href = url; a.download = `${base}-${FILE_ENDINGS[format] || `score.${format}`}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
// Download an export of the latest version.
const downloadExport = (projectId, format, name) => saveFile(`/projects/${encodeURIComponent(projectId)}/exports`, format, name);

// The kinds of check on a score, in the order to work through them.
const CHECK_GROUPS = {
  print: { name: "Hard to read", icon: "document_search" },
  beats: { name: "Beats and bars", icon: "straighten" },
  notes: { name: "Notes and octaves", icon: "music_note" },
  held: { name: "Held notes and ties", icon: "link" },
  voices: { name: "Voices", icon: "groups" },
  words: { name: "Words", icon: "lyrics" },
  key: { name: "Key, time and repeats", icon: "key" },
  grid: { name: "Written differently here", icon: "grid_on" },
  general: { name: "The whole score", icon: "description" },
};
const checkGroup = (f) => (CHECK_GROUPS[f.category] ? f.category : "general");

// The kinds of sheet. Each has its own reader; the upload page suggests one and the user can change it.
const SCORE_TYPES = {
  staff: { name: "Staff notation", icon: "music_note", detail: "Notes on five-line staves. PDF, scan or photo." },
  solfa: { name: "Tonic sol-fa", icon: "table_rows", detail: "Letters like d :r :m, for four voices. Typed PDF, or a clear scan or photo of print." },
  both: { name: "Combined", icon: "library_music", detail: "Staff and sol-fa printed together. The sol-fa is read; the staff if it cannot be." },
};
const scoreTypeChoices = (name, checked = "") => Object.entries(SCORE_TYPES).map(([id, s]) => `
  <label class="choice"><input type="radio" name="${name}" value="${id}" ${id === checked ? "checked" : ""}/>
    <span><span class="flex items-center gap-1.5 font-medium"><span class="material-symbols-outlined icon-sm text-brand-600">${s.icon}</span>${s.name}</span>
    <span class="block text-[13px] text-muted mt-0.5">${s.detail}</span></span></label>`).join("");

// Put a score in the shared library, bring its copy up to date, or take it out.
function shareDialog(projectId, sharedId) {
  return new Promise((resolve) => {
    const dialog = document.createElement("dialog");
    dialog.className = "modal";
    dialog.innerHTML = `<form method="dialog">
      <div class="modal-header"><h2>${sharedId ? "Shared in the library" : "Share in the library"}</h2></div>
      <div class="modal-body flex flex-col gap-4">
        <p class="text-muted">${sharedId ? "Others see the copy you shared. Update it to include your latest changes."
          : "Anyone with an account can then find this score and download it, so they don't have to correct it again. They get a copy; only you can change yours."}</p>
        <label class="choice"><input type="checkbox" data-permission/><span>I wrote this piece, or I have permission to share it.</span></label>
        <div class="notice notice-danger hidden" role="alert"><span class="material-symbols-outlined">error</span><span></span></div>
      </div>
      <div class="modal-footer">${sharedId ? '<button class="btn btn-danger-ghost mr-auto" type="button" data-stop>Stop sharing</button>' : ""}
        <button class="btn btn-secondary" value="cancel">Cancel</button>
        <button class="btn btn-primary" type="button" data-share disabled>${sharedId ? "Update" : "Share"}</button></div></form>`;
    document.body.append(dialog);
    const go = $("[data-share]", dialog), agreed = $("[data-permission]", dialog);
    let result = null;
    const run = async (button, work) => {
      button.disabled = true;
      try { result = await work(); dialog.close(); }
      catch (err) { const box = $(".notice-danger", dialog); box.lastElementChild.textContent = err.message; box.classList.remove("hidden"); button.disabled = false; }
    };
    agreed.addEventListener("change", () => { go.disabled = !agreed.checked; });
    go.addEventListener("click", () => run(go, async () => ({ id: (await postJson(`/projects/${encodeURIComponent(projectId)}/share`, { has_permission: true })).id })));
    $("[data-stop]", dialog)?.addEventListener("click", (e) => run(e.currentTarget, async () => { await request(`/library/${encodeURIComponent(sharedId)}`, { method: "DELETE" }); return { id: null }; }));
    dialog.addEventListener("close", () => { dialog.remove(); resolve(result); });
    dialog.showModal();
  });
}
