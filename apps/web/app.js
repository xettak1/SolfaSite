const $ = (selector) => document.querySelector(selector);
const api = "/api/v1";
const state = { token: sessionStorage.getItem("solfasite-token"), user: "", project: null, upload: null, page: 1, pages: 1, previewUrl: null, registering: false };

function authHeaders(extra = {}) {
  return { ...extra, Authorization: `Bearer ${state.token}` };
}

async function request(path, options = {}) {
  const response = await fetch(`${api}${path}`, { ...options, headers: authHeaders(options.headers || {}) });
  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const body = await response.json();
      message = body.error?.message || body.detail || message;
    } catch { /* the response may not be JSON */ }
    if (response.status === 401) signOut(true);
    throw new Error(message);
  }
  if (response.status === 204) return null;
  return response.json();
}

function showError(selector, error) { $(selector).textContent = error?.message || String(error); }

function signOut(expired = false) {
  sessionStorage.removeItem("solfasite-token");
  state.token = null;
  state.project = null;
  state.upload = null;
  if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
  state.previewUrl = null;
  $("#workspace-view").classList.add("hidden");
  $("#auth-view").classList.remove("hidden");
  document.body.classList.add("auth-mode");
  $("#signout-button").classList.add("hidden");
  $("#account-label").textContent = "";
  $("#session-alert").classList.toggle("hidden", !expired);
  document.title = "SolfaSite - Sign in";
  switchAuthTab("signin");
}

async function loadProjects() {
  const result = await request("/projects");
  const list = $("#project-list");
  list.replaceChildren();
  if (!result.items.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "No projects yet. Create one to upload your first score.";
    list.append(empty);
    return;
  }
  for (const project of result.items) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "project-card";
    const title = document.createElement("strong");
    title.textContent = project.name;
    const meta = document.createElement("span");
    meta.textContent = new Date(project.created_at).toLocaleDateString();
    button.append(title, meta);
    button.addEventListener("click", () => openProject(project));
    list.append(button);
  }
}

async function openProject(project) {
  state.project = project;
  state.upload = null;
  $("#selected-project-name").textContent = project.name;
  $("#project-panel").classList.remove("hidden");
  $("#result-panel").classList.add("hidden");
  $("#upload-error").textContent = "";
  $("#process-error").textContent = "";
  $("#process-status").textContent = "Choose a file to begin.";
  try {
    const latest = await request(`/projects/${project.id}/solfa`);
    state.upload = await request(`/projects/${project.id}/uploads/${latest.upload_id}`);
    showRevision(latest);
  } catch (error) {
    if (!String(error.message).includes("No processed revision")) showError("#workspace-error", error);
  }
  $("#project-panel").scrollIntoView({ behavior: "smooth", block: "start" });
}

function showRevision(revision) {
  state.upload = { ...(state.upload || {}), id: revision.upload_id };
  state.pages = state.upload.page_count || 1;
  state.page = 1;
  $("#result-panel").classList.remove("hidden");
  $("#revision-label").textContent = `Revision ${revision.number} · ${revision.tonic} ${revision.mode}`;
  $("#solfa-output").replaceChildren();
  const byId = new Map((revision.conversion.results || []).map((row) => [row.event_id, row]));
  const partNames = new Map((revision.score.parts || []).map((part) => [part.part_id, part.label || part.voice_role]));
  const table = document.createElement("table");
  table.className = "solfa-table";
  table.innerHTML = "<thead><tr><th>Part</th><th>Measure</th><th>Written pitch</th><th>Sol-fa</th><th>Lyric</th></tr></thead>";
  const body = document.createElement("tbody");
  for (const measure of revision.score.measures || []) {
    for (const event of measure.events || []) {
      const row = byId.get(event.event_id);
      const written = event.kind === "rest" ? "Rest" : event.pitch ? `${event.pitch.step}${event.pitch.alter ? (event.pitch.alter > 0 ? "#" : "b") : ""}${event.pitch.octave}` : "—";
      const cells = [partNames.get(event.part_id) || event.part_id, measure.number ?? measure.label ?? "—", written, row?.syllable || (event.kind === "rest" ? "Rest" : "?"), event.lyric || ""];
      const tr = document.createElement("tr");
      for (const value of cells) { const td = document.createElement("td"); td.textContent = value; tr.append(td); }
      body.append(tr);
    }
  }
  table.append(body);
  $("#solfa-output").append(table);
  const findings = [...(revision.findings || [])];
  const list = $("#finding-list");
  list.replaceChildren();
  if (!findings.length) {
    const item = document.createElement("li"); item.textContent = "No deterministic findings were returned. This does not certify OMR accuracy."; list.append(item);
  }
  for (const finding of findings) {
    const item = document.createElement("li");
    const severity = document.createElement("span"); severity.className = `severity ${finding.severity === "error" ? "error" : ""}`; severity.textContent = finding.severity;
    item.append(severity, document.createTextNode(`${finding.code}: ${finding.message}`)); list.append(item);
  }
  loadPreview();
}

async function loadPreview() {
  if (!state.project || !state.upload?.id) return;
  const previewable = state.upload.content_type === "application/pdf" || state.upload.content_type?.startsWith("image/");
  $("#source-preview-card").classList.toggle("hidden", !previewable);
  if (!previewable) return;
  try {
    const response = await fetch(`${api}/projects/${state.project.id}/uploads/${state.upload.id}/preview?page=${state.page}`, { headers: authHeaders() });
    if (!response.ok) throw new Error("The source preview is not available for this upload.");
    const blob = await response.blob();
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = URL.createObjectURL(blob);
    $("#source-preview").src = state.previewUrl;
    $("#page-label").textContent = `Page ${state.page}${state.pages > 1 ? ` of ${state.pages}` : ""}`;
    $("#previous-page").disabled = state.page <= 1;
    $("#next-page").disabled = state.page >= state.pages;
  } catch (error) { showError("#workspace-error", error); }
}

async function pollJob(jobId) {
  const progress = $("#process-progress");
  progress.classList.remove("hidden");
  for (;;) {
    const job = await request(`/jobs/${jobId}`);
    progress.value = job.progress;
    $("#process-status").textContent = `${job.stage} · ${job.progress}%`;
    if (job.status === "failed") {
      $("#process-status").textContent = "Processing could not finish.";
      $("#process-error").textContent = job.error_detail || job.error_code || "Try another file or contact support.";
      return;
    }
    if (job.status === "succeeded") {
      $("#process-status").textContent = "Conversion complete. Review the result against the source.";
      showRevision(await request(`/projects/${state.project.id}/solfa`));
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1800));
  }
}

function switchAuthTab(tab) {
  const registering = tab === "register";
  state.registering = registering;
  $("#auth-form").classList.toggle("hidden", registering);
  $("#register-form").classList.toggle("hidden", !registering);
  $("#tab-signin").classList.toggle("active", !registering);
  $("#tab-register").classList.toggle("active", registering);
  $("#tab-signin").setAttribute("aria-selected", String(!registering));
  $("#tab-register").setAttribute("aria-selected", String(registering));
  $("#signin-switch-copy").classList.toggle("hidden", registering);
  $("#register-switch-copy").classList.toggle("hidden", !registering);
  $("#auth-error").textContent = "";
  $("#register-error").textContent = "";
}

function finishAuthentication(body, email) {
  state.token = body.access_token;
  state.user = email;
  sessionStorage.setItem("solfasite-token", state.token);
  $("#auth-view").classList.add("hidden");
  $("#workspace-view").classList.remove("hidden");
  document.body.classList.remove("auth-mode");
  document.title = "SolfaSite - Projects";
  $("#signout-button").classList.remove("hidden");
  $("#account-label").textContent = state.user;
}

async function submitCredentials(formElement, endpoint, errorSelector, buttonSelector, pendingLabel) {
  const formData = new FormData(formElement);
  const button = $(buttonSelector);
  button.disabled = true;
  button.textContent = pendingLabel;
  $(errorSelector).textContent = "";
  try {
    const response = await fetch(`${api}${endpoint}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: formData.get("email"), password: formData.get("password") }) });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error?.message || body.detail || (endpoint.endsWith("register") ? "Account creation failed." : "Invalid email or password."));
    finishAuthentication(body, formData.get("email"));
    try { await loadProjects(); } catch (error) { showError("#workspace-error", error); }
  } catch (error) { showError(errorSelector, error); }
  finally { button.disabled = false; button.innerHTML = `${endpoint.endsWith("register") ? "Create account" : "Sign in to SolfaSite"} <span aria-hidden="true">→</span>`; }
}

$("#auth-form").addEventListener("submit", (event) => {
  event.preventDefault();
  submitCredentials(event.currentTarget, "/auth/token", "#auth-error", "#auth-submit", "Signing in…");
});
$("#register-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const password = $("#register-password").value;
  if (password !== $("#register-confirm").value) {
    $("#register-mismatch").classList.remove("hidden");
    $("#register-error").textContent = "Please make sure both passwords match.";
    return;
  }
  $("#register-mismatch").classList.add("hidden");
  submitCredentials(event.currentTarget, "/auth/register", "#register-error", "#register-submit", "Creating account…");
});
$("#register-password").addEventListener("input", () => {
  const mismatch = $("#register-confirm").value && $("#register-password").value !== $("#register-confirm").value;
  $("#register-mismatch").classList.toggle("hidden", !mismatch);
});
$("#register-confirm").addEventListener("input", () => {
  const mismatch = $("#register-confirm").value && $("#register-password").value !== $("#register-confirm").value;
  $("#register-mismatch").classList.toggle("hidden", !mismatch);
});
$("#tab-signin").addEventListener("click", () => switchAuthTab("signin"));
$("#tab-register").addEventListener("click", () => switchAuthTab("register"));
document.querySelectorAll("[data-open-tab]").forEach((button) => button.addEventListener("click", () => switchAuthTab(button.dataset.openTab)));
document.querySelectorAll("[data-toggle-password]").forEach((button) => button.addEventListener("click", () => {
  const input = document.getElementById(button.dataset.togglePassword);
  const visible = input.type === "password";
  input.type = visible ? "text" : "password";
  button.textContent = visible ? "Hide" : "Show";
  button.setAttribute("aria-label", `${visible ? "Hide" : "Show"} password`);
}));
$("#dismiss-session").addEventListener("click", () => $("#session-alert").classList.add("hidden"));

$("#signout-button").addEventListener("click", () => signOut());
$("#project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = new FormData(event.currentTarget).get("name").trim();
  try { await request("/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }); event.currentTarget.reset(); await loadProjects(); }
  catch (error) { showError("#workspace-error", error); }
});
$("#back-projects").addEventListener("click", () => { state.project = null; $("#project-panel").classList.add("hidden"); });
$("#upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.project) return;
  $("#upload-error").textContent = ""; $("#process-error").textContent = "";
  $("#result-panel").classList.add("hidden");
  $("#process-status").textContent = "Uploading source file…";
  $("#process-progress").classList.add("hidden");
  const data = new FormData(event.currentTarget);
  try {
    const file = data.get("file");
    const form = new FormData(); form.append("file", file);
    const uploaded = await request(`/projects/${state.project.id}/uploads`, { method: "POST", body: form });
    state.upload = uploaded; state.pages = uploaded.page_count || 1;
    $("#process-status").textContent = "Queueing conversion…";
    const requestBody = { file_id: uploaded.id, solfa_profile: data.get("solfa_profile") };
    if (data.get("tonic")) requestBody.tonic = data.get("tonic");
    if (data.get("mode")) requestBody.mode = data.get("mode");
    const queued = await request(`/projects/${state.project.id}/process`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(requestBody) });
    await pollJob(queued.job_id);
  } catch (error) { $("#process-status").textContent = "Upload or processing failed."; showError("#upload-error", error); }
});
$("#previous-page").addEventListener("click", () => { if (state.page > 1) { state.page -= 1; loadPreview(); } });
$("#next-page").addEventListener("click", () => { if (state.page < state.pages) { state.page += 1; loadPreview(); } });
const dropZone = $(".drop-zone");
for (const name of ["dragenter", "dragover"]) dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.add("dragging"); });
for (const name of ["dragleave", "drop"]) dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.remove("dragging"); });
dropZone.addEventListener("drop", (event) => {
  const files = event.dataTransfer?.files;
  if (!files?.length) return;
  const transfer = new DataTransfer();
  transfer.items.add(files[0]);
  $("#score-file").files = transfer.files;
});

if (state.token) {
  $("#auth-view").classList.add("hidden");
  $("#workspace-view").classList.remove("hidden");
  document.body.classList.remove("auth-mode");
  document.title = "SolfaSite - Projects";
  $("#signout-button").classList.remove("hidden");
  $("#account-label").textContent = "Signed in";
  loadProjects().catch((error) => showError("#workspace-error", error));
}
