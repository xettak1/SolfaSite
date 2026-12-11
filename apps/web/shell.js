// SolfaSite shared shell: auth guard, API client, navigation, sidebar injection.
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
    if (res.status === 401) { setToken(null); window.location.href = "/index.html?expired=1"; }
    throw new Error(msg);
  }
  if (res.status === 204) return null;
  return res.json();
}

function requireAuth() {
  if (!getToken()) { window.location.href = "/index.html"; return false; }
  return true;
}
function signOut() { setToken(null); window.location.href = "/index.html"; }

const NAV_ITEMS = [
  { id: "library",   icon: "library_books", label: "Scores Library",      href: "/library.html" },
  { id: "converter", icon: "transform",     label: "Converter & Staging", href: "/converter.html" },
  { id: "review",    icon: "tune",          label: "Solfa Review",        href: "/review.html" },
  { id: "settings",  icon: "settings",      label: "Settings",            href: "/settings.html" },
];

function buildShell(activeId) {
  const user = sessionStorage.getItem("solfasite-user") || "cantor";
  const navHtml = NAV_ITEMS.map(n =>
    n.id === activeId
      ? `<a aria-current="page" class="flex items-center gap-space-sm px-space-sm py-1.5 rounded transition-colors bg-primary text-on-primary font-medium shadow-[0_1px_0_rgba(0,0,0,0.08)]" href="${n.href}"><span class="material-symbols-outlined text-[18px]">${n.icon}</span><span>${n.label}</span></a>`
      : `<a class="flex items-center gap-space-sm px-space-sm py-1.5 rounded text-on-surface-variant hover:bg-surface-container-high hover:text-on-surface transition-colors font-body-sm text-body-sm" href="${n.href}"><span class="material-symbols-outlined text-[18px]">${n.icon}</span><span>${n.label}</span></a>`
  ).join("\n");
  const sidebar = `<aside class="fixed left-0 top-0 h-screen w-64 bg-surface-container-low border-r border-outline-variant/40 z-50 flex flex-col justify-between select-none"><div class="flex flex-col"><div class="h-12 px-space-md border-b border-outline-variant/30 flex items-center gap-space-sm"><div class="w-6 h-6 rounded bg-primary flex items-center justify-center"><span class="font-solfa-cell text-label-sm text-on-primary font-bold">𝄞</span></div><div class="flex flex-col"><span class="font-headline-sm text-headline-sm font-semibold tracking-tight text-primary leading-none">SolfaSite</span><span class="font-label-sm text-label-sm text-outline tracking-wider uppercase text-[9px] mt-0.5">Archival Transcription</span></div></div><div class="px-space-md pt-space-md pb-space-xs"><span class="font-label-sm text-label-sm uppercase tracking-widest text-outline">Workspace Modules</span></div><nav class="px-space-sm flex flex-col gap-space-xs">${navHtml}</nav></div><div class="p-space-sm border-t border-outline-variant/40 bg-surface-container-low flex flex-col gap-space-xs"><div class="flex items-center gap-space-sm p-space-sm rounded bg-surface-container"><div class="w-8 h-8 rounded-full bg-primary flex items-center justify-center shrink-0"><span class="material-symbols-outlined text-on-primary text-[18px]">person</span></div><div class="flex flex-col min-w-0 flex-1"><span class="font-label-md text-label-md font-semibold text-on-surface truncate">${user}</span><span class="font-label-sm text-label-sm text-on-surface-variant truncate text-[10px]">${user.includes("@") ? user : user + "@solfasite.local"}</span></div></div><button class="flex items-center justify-between px-space-sm py-1.5 rounded text-on-surface-variant hover:bg-surface-container-high hover:text-error transition-colors font-body-sm text-body-sm w-full text-left" data-signout type="button"><span class="flex items-center gap-space-sm"><span class="material-symbols-outlined text-[18px]">logout</span>Sign Out</span><span class="font-label-sm text-label-sm text-outline text-[10px]">Esc</span></button></div></aside>`;
  const header = `<header class="fixed top-0 left-64 right-0 h-12 bg-surface/90 backdrop-blur-md border-b border-outline-variant/30 z-40 px-space-lg flex items-center justify-between"><div class="flex items-center gap-space-md"><div class="flex items-center gap-space-xs text-outline font-label-sm text-label-sm"><span class="material-symbols-outlined text-[16px]">folder_open</span><span>Archival Folio</span><span class="text-outline-variant">/</span><span class="text-on-surface font-medium">Transcription Desk</span></div></div><div class="flex items-center gap-space-md" id="shell-header-right"></div></header>`;
  document.body.insertAdjacentHTML("afterbegin", sidebar + header);
  document.body.classList.add("pl-64");
  $$("[data-signout]").forEach(el => el.addEventListener("click", signOut));
}

function fmtBytes(n) { if (!n) return "—"; if (n < 1024) return `${n} B`; if (n < 1048576) return `${(n/1024).toFixed(1)} KB`; return `${(n/1048576).toFixed(1)} MB`; }
function fmtDate(iso) { if (!iso) return "—"; return new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" }); }
function fmtTime(iso) { if (!iso) return ""; return new Date(iso).toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }) + " UTC"; }
function pitchName(pitch) { if (!pitch) return "—"; const acc = pitch.alter > 0 ? "#".repeat(pitch.alter) : pitch.alter < 0 ? "b".repeat(-pitch.alter) : ""; return `${pitch.step}${acc}${pitch.octave}`; }
async function downloadExport(projectId, format, revision) {
  const res = await fetch(`${api}/projects/${projectId}/exports`, { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify({ format }) });
  if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.error?.message || b.detail || `Export failed (${res.status})`); }
  const blob = await res.blob(); const url = URL.createObjectURL(blob); const a = document.createElement("a");
  a.href = url; const ext = format === "combined-pdf" ? "staff-solfa.pdf" : format;
  a.download = `solfasite-revision-${revision || "latest"}.${ext}`; a.click(); URL.revokeObjectURL(url);
}
