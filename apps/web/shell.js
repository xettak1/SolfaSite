// SolfaSite shared shell: auth guard, API client, top bar, toasts, dialogs,
// preferences and format helpers. Loaded by every page.
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const api = "/api/v1";

function getToken() { return sessionStorage.getItem("solfasite-token"); }
function setToken(t) { t ? sessionStorage.setItem("solfasite-token", t) : sessionStorage.removeItem("solfasite-token"); }
function authHeaders(extra = {}) { return { ...extra, Authorization: `Bearer ${getToken()}` }; }

async function request(path, options = {}) {
  const res = await fetch(`${api}${path}`, { ...options, headers: authHeaders(options.headers || {}) });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try { const b = await res.json(); msg = b.error?.message || b.detail || msg; } catch {}
    // On the sign-in page a 401 is a wrong password, not an ended session.
    if (res.status === 401 && getToken()) leaveSession("expired");
    throw new Error(typeof msg === "string" ? msg : `Request failed (${res.status})`);
  }
  if (res.status === 204) return null;
  return res.json();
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
  return /^\/(library|review|converter|processing|settings)\.html(\?[^#\\]*)?$/.test(next) ? next : "/library.html";
}

// Escape text before putting it into HTML.
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// --- Preferences (per browser; never required for the app to work) --------
const PREF_DEFAULTS = { profile: "curwen_la_minor_v1", bpm: 90 };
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

// --- Top bar ----------------------------------------------------------------
const NAV_ITEMS = [
  { id: "library", label: "Scores", href: "/library.html" },
  { id: "settings", label: "Settings", href: "/settings.html" },
];

function buildShell(activeId) {
  const user = sessionStorage.getItem("solfasite-user") || "";
  const initial = esc((user[0] || "?").toUpperCase());
  const nav = NAV_ITEMS.map((n) => `<a href="${n.href}" class="px-3 h-9 inline-flex items-center rounded-lg text-[14px] font-medium transition-colors ${
    n.id === activeId ? "text-ink bg-[#eef1f1]" : "text-muted hover:text-ink hover:bg-[#f2f4f4]"}"${n.id === activeId ? ' aria-current="page"' : ""}>${n.label}</a>`).join("");
  const header = `
<header class="sticky top-0 z-30 bg-white/90 backdrop-blur border-b border-line">
  <div class="max-w-[1400px] mx-auto h-14 px-4 sm:px-6 flex items-center gap-4">
    <a href="/library.html" class="flex items-center gap-2.5 shrink-0" aria-label="SolfaSite home">
      <span class="w-8 h-8 rounded-lg bg-brand-600 text-white flex items-center justify-center font-mono text-[13px] font-bold tracking-tight">d·r</span>
      <span class="font-semibold text-[15px] text-ink hidden sm:inline">SolfaSite</span>
    </a>
    <nav class="flex items-center gap-1" aria-label="Main">${nav}</nav>
    <div class="ml-auto flex items-center gap-2">
      <a href="/converter.html" class="btn btn-primary btn-sm"><span class="material-symbols-outlined icon-xs">add</span><span class="hidden sm:inline">New score</span></a>
      <div class="relative">
        <button type="button" id="user-menu-btn" class="w-9 h-9 rounded-full bg-brand-50 text-brand-700 font-semibold text-[13px] flex items-center justify-center hover:bg-brand-100 transition-colors" aria-haspopup="menu" aria-expanded="false" aria-label="Account">${initial}</button>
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
function bindMenu(button, menu) {
  if (!button || !menu) return;
  const close = () => { menu.classList.add("hidden"); button.setAttribute("aria-expanded", "false"); };
  button.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = menu.classList.contains("hidden");
    $$(".menu").forEach((m) => m.classList.add("hidden"));
    menu.classList.toggle("hidden", !open);
    button.setAttribute("aria-expanded", String(open));
  });
  menu.addEventListener("click", (e) => { if (e.target.closest(".menu-item")) close(); });
  document.addEventListener("click", (e) => { if (!menu.contains(e.target)) close(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") close(); });
}

// --- Toasts and dialogs -------------------------------------------------------
function toast(message, kind = "info") {
  let region = $("#toast-region");
  if (!region) { region = document.createElement("div"); region.id = "toast-region"; region.setAttribute("aria-live", "polite"); document.body.append(region); }
  const icon = { success: "check_circle", error: "error", info: "info" }[kind] || "info";
  const el = document.createElement("div");
  el.className = `toast toast-${kind}`;
  el.innerHTML = `<span class="material-symbols-outlined">${icon}</span><span>${esc(message)}</span>`;
  region.append(el);
  setTimeout(() => el.remove(), kind === "error" ? 6000 : 3500);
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

// Download an export of the latest revision.
async function downloadExport(projectId, format, revision, name) {
  const res = await fetch(`${api}/projects/${projectId}/exports`, { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify({ format }) });
  if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.error?.message || b.detail || `Export failed (${res.status})`); }
  const blob = await res.blob(); const url = URL.createObjectURL(blob); const a = document.createElement("a");
  const ext = { "solfa-pdf": "tonic-solfa.pdf", pdf: "staff.pdf", "combined-pdf": "staff-and-solfa.pdf" }[format] || format;
  const base = (name || "").replace(/[^\w\- ]+/g, "").trim().replace(/\s+/g, "-") || "solfasite";
  a.href = url; a.download = `${base}-revision-${revision || "latest"}.${ext}`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
