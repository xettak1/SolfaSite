const $ = (selector) => document.querySelector(selector);
const api = "/api/v1";
const state = { token: sessionStorage.getItem("solfasite-token"), user: "", project: null, upload: null, page: 1, pages: 1, previewUrl: null, registering: false, projectsOffset: 0, pageSize: 10, pendingDeleteProject: null, projectQuery: "", projectFilter: "all", projectSort: "created", projectSearchTimer: null };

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
  document.body.classList.remove("workspace-mode");
  $("#signout-button").classList.add("hidden");
  $("#open-settings").classList.add("hidden");
  $("#settings-view").classList.add("hidden");
  $("#account-label").textContent = "";
  $("#session-alert").classList.toggle("hidden", !expired);
  document.title = "SolfaSite - Sign in";
  switchAuthTab("signin");
}

async function loadProjects() {
  const list = $("#project-list");
  list.replaceChildren();
  $("#workspace-error").textContent = "";
  $("#retry-projects").classList.add("hidden");
  list.classList.remove("hidden");
  $("#project-table-head").classList.add("hidden");
  $("#project-empty").classList.add("hidden");
  const loading = document.createElement("p"); loading.className = "muted project-loading"; loading.textContent = "Loading your projects…"; list.append(loading);
  let result;
  const params = new URLSearchParams({ limit: String(state.pageSize + 1), offset: String(state.projectsOffset), sort: state.projectSort });
  if (state.projectQuery) params.set("q", state.projectQuery);
  if (state.projectFilter === "converted") params.set("has_revision", "true");
  if (state.projectFilter === "unconverted") params.set("has_revision", "false");
  try { result = await request(`/projects?${params}`); }
  catch (error) {
    list.replaceChildren(); list.classList.remove("hidden");
    showError("#workspace-error", error); $("#retry-projects").classList.remove("hidden");
    throw error;
  }
  if (result.items.length === 0 && state.projectsOffset > 0) {
    state.projectsOffset = Math.max(0, state.projectsOffset - state.pageSize);
    return loadProjects();
  }
  const hasNextPage = result.items.length > state.pageSize;
  if (hasNextPage) result.items.pop();
  list.replaceChildren();
  const empty = result.items.length === 0 && state.projectsOffset === 0;
  $("#project-empty").classList.toggle("hidden", !empty);
  $("#project-table-head").classList.toggle("hidden", empty);
  list.classList.toggle("hidden", empty);
  const multiplePages = result.total > state.pageSize;
  $("#project-pagination").classList.toggle("hidden", empty || !multiplePages);
  $("#project-page-label").textContent = result.items.length
    ? `Showing ${state.projectsOffset + 1}–${state.projectsOffset + result.items.length} of ${result.total} projects`
    : "No projects on this page";
  $("#projects-previous").disabled = state.projectsOffset === 0;
  $("#projects-next").disabled = state.projectsOffset + result.items.length >= result.total || !hasNextPage;
  const noMatch = state.projectQuery || state.projectFilter !== "all";
  $("#project-empty-title").textContent = noMatch ? "No matching scores" : "No projects yet";
  $("#project-empty-copy").textContent = noMatch ? "Try a different search or filter, or create a new project." : "Create your first project to start converting scores into tonic sol-fa.";
  $("[data-open-project-dialog]").classList.toggle("hidden", Boolean(noMatch));
  document.querySelectorAll("[data-project-filter]").forEach((button) => {
    const active = button.dataset.projectFilter === state.projectFilter;
    button.classList.toggle("active", active); button.setAttribute("aria-pressed", String(active));
  });
  $("#project-total-label").textContent = `${result.total} ${result.total === 1 ? "project" : "projects"}`;
  for (const project of result.items) {
    const card = document.createElement("article");
    card.className = "project-row";
    card.setAttribute("role", "row");
    const title = document.createElement("strong");
    title.textContent = project.name;
    const meta = document.createElement("span"); meta.textContent = `Created ${new Date(project.created_at).toLocaleDateString()}`;
    const revision = document.createElement("span"); revision.className = "project-revision"; revision.textContent = project.revision_count ? `${project.revision_count} revision${project.revision_count === 1 ? "" : "s"}` : "No revision";
    const titleLine = document.createElement("div"); titleLine.className = "project-title-line"; titleLine.append(title, revision);
    const identity = document.createElement("div"); identity.className = "project-row-identity"; identity.setAttribute("role", "cell");
    const icon = document.createElement("span"); icon.className = "project-card-icon"; icon.setAttribute("aria-hidden", "true"); icon.textContent = "♫";
    const text = document.createElement("div"); text.className = "project-card-text"; text.append(titleLine, meta);
    identity.append(icon, text);
    const dateCell = document.createElement("span"); dateCell.className = "project-date-cell"; dateCell.setAttribute("role", "cell"); dateCell.textContent = new Date(project.created_at).toLocaleDateString();
    const statusCell = document.createElement("span"); statusCell.className = `project-status ${project.revision_count ? "has-revision" : "no-revision"}`; statusCell.setAttribute("role", "cell"); statusCell.textContent = project.revision_count ? "Revision available" : "No revision yet";
    const remove = document.createElement("button"); remove.type = "button"; remove.className = "project-delete"; remove.textContent = "Delete"; remove.setAttribute("aria-label", `Delete ${project.name}`);
    remove.addEventListener("click", () => openDeleteProject(project));
    const deleteCell = document.createElement("div"); deleteCell.className = "project-delete-cell"; deleteCell.setAttribute("role", "cell"); deleteCell.append(remove);
    const actions = document.createElement("div"); actions.className = "project-card-actions"; actions.setAttribute("role", "cell");
    const open = document.createElement("button"); open.type = "button"; open.className = "quiet-button"; open.textContent = "Open project →"; open.addEventListener("click", () => openProject(project));
    actions.append(open);
    card.append(identity, dateCell, statusCell, actions, deleteCell);
    list.append(card);
  }
}

function openNewProjectDialog() {
  $("#project-create-error").textContent = "";
  $("#project-form").reset();
  $("#new-project-dialog").showModal();
  $("#project-name").focus();
}

function openDeleteProject(project) {
  state.pendingDeleteProject = project;
  $("#delete-project-name").textContent = project.name;
  $("#project-delete-error").textContent = "";
  $("#delete-project-dialog").showModal();
}

async function openProject(project) {
  state.project = project;
  state.upload = null;
  if (window.getSolfaPreferences) $("#upload-form").elements.solfa_profile.value = window.getSolfaPreferences().profile;
  $("#selected-project-name").textContent = project.name;
  $("#project-panel").classList.remove("hidden");
  $("#result-panel").classList.add("hidden");
  $("#upload-error").textContent = "";
  $("#process-error").textContent = "";
  $("#process-status").textContent = "Choose a file to begin.";
  setJobUpload(null);
  $("#job-state").textContent = "Ready";
  $("#job-state").dataset.state = "ready";
  $("#process-percent").textContent = "0%";
  $("#process-progress").value = 0;
  document.querySelectorAll("[data-job-stage]").forEach((item) => {
    item.classList.remove("is-done", "is-active", "is-failed");
    item.querySelector("em").textContent = "Waiting";
  });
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
    renderJobProgress(job);
    if (job.status === "failed") {
      $("#process-error").textContent = job.error_detail || job.error_code || "Try another file or contact support.";
      return;
    }
    if (job.status === "succeeded") {
      showRevision(await request(`/projects/${state.project.id}/solfa`));
      return;
    }
    await new Promise((resolve) => window.setTimeout(resolve, 1800));
  }
}

function renderJobProgress(job) {
  const percent = Math.max(0, Math.min(100, Number(job.progress) || 0));
  const stageOrder = ["load", "recognize", "import", "convert"];
  const currentIndex = stageOrder.indexOf(job.stage);
  const completed = job.status === "succeeded" ? stageOrder.length : currentIndex;
  const file = state.upload;
  const isImageOrPdf = file?.content_type === "application/pdf" || file?.content_type?.startsWith("image/");
  $("#process-progress").value = percent;
  $("#process-progress").setAttribute("aria-valuenow", String(percent));
  $("#process-percent").textContent = `${percent}%`;
  $("#job-state").textContent = job.status === "succeeded" ? "Complete" : job.status === "failed" ? "Failed" : job.status === "queued" ? "Queued" : "In progress";
  $("#job-state").dataset.state = job.status;
  $("#process-status").textContent = job.status === "succeeded"
    ? "Conversion complete. Review the result against the source."
    : job.status === "failed" ? "Processing could not finish."
      : `${job.stage === "queued" ? "Waiting for a worker" : stageLabel(job.stage)} · ${percent}%`;
  document.querySelectorAll("[data-job-stage]").forEach((item) => {
    const name = item.dataset.jobStage;
    const index = stageOrder.indexOf(name);
    const skipped = name === "recognize" && !isImageOrPdf;
    const done = skipped || (job.status === "succeeded" || index < completed);
    const active = job.status !== "failed" && job.status !== "succeeded" && name === job.stage;
    item.classList.toggle("is-done", done);
    item.classList.toggle("is-active", active);
    item.classList.toggle("is-failed", job.status === "failed" && active);
    item.querySelector("em").textContent = skipped ? "Not needed" : done ? "Done" : active ? (job.status === "queued" ? "Queued" : "Working") : "Waiting";
  });
}

function stageLabel(stage) {
  return ({ load: "Validating source", recognize: "Recognizing notation", import: "Reading score structure", convert: "Converting to sol-fa", complete: "Complete" })[stage] || "Processing score";
}

function setJobUpload(file) {
  $("#job-filename").textContent = file?.filename || file?.name || "No score selected";
  const size = Number(file?.size_bytes ?? file?.size);
  const sizeLabel = Number.isFinite(size) && size > 0 ? `${(size / (1024 * 1024)).toFixed(size < 1024 * 1024 ? 2 : 1)} MB` : "Score file";
  const details = [sizeLabel];
  if (file?.page_count) details.push(`${file.page_count} ${file.page_count === 1 ? "page" : "pages"}`);
  if (file?.content_type) details.push(isStaffSource(file.content_type) ? "PDF/image score" : "MusicXML score");
  $("#job-file-meta").textContent = details.join(" · ");
}

function isStaffSource(contentType) {
  return contentType === "application/pdf" || contentType?.startsWith("image/");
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
  document.body.classList.add("workspace-mode");
  document.title = "SolfaSite - Projects";
  $("#signout-button").classList.remove("hidden");
  $("#open-settings").classList.remove("hidden");
  $("#account-label").textContent = state.user;
  $("#sidebar-account-name").textContent = state.user;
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
$("#sidebar-settings").addEventListener("click", () => $("#open-settings").click());
$("#project-search").addEventListener("input", (event) => {
  window.clearTimeout(state.projectSearchTimer);
  const query = event.currentTarget.value.trim();
  state.projectSearchTimer = window.setTimeout(async () => {
    state.projectQuery = query; state.projectsOffset = 0;
    try { await loadProjects(); } catch { /* loadProjects shows the retryable error */ }
  }, 250);
});
document.querySelectorAll("[data-project-filter]").forEach((button) => button.addEventListener("click", async () => {
  state.projectFilter = button.dataset.projectFilter; state.projectsOffset = 0;
  try { await loadProjects(); } catch { /* loadProjects shows the retryable error */ }
}));
$("#project-sort").addEventListener("change", async (event) => {
  state.projectSort = event.currentTarget.value; state.projectsOffset = 0;
  try { await loadProjects(); } catch { /* loadProjects shows the retryable error */ }
});
$("#open-project-dialog").addEventListener("click", openNewProjectDialog);
document.querySelectorAll("[data-open-project-dialog]").forEach((button) => button.addEventListener("click", openNewProjectDialog));
$("#cancel-project-create").addEventListener("click", () => $("#new-project-dialog").close());
$("#project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = new FormData(event.currentTarget).get("name").trim();
  const button = $("#project-submit"); button.disabled = true; $("#project-create-error").textContent = "";
  try {
    await request("/projects", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) });
    $("#new-project-dialog").close(); state.projectsOffset = 0; state.projectQuery = ""; state.projectFilter = "all"; $("#project-search").value = ""; await loadProjects();
  } catch (error) { showError("#project-create-error", error); }
  finally { button.disabled = false; }
});
$("#cancel-project-delete").addEventListener("click", () => { $("#delete-project-dialog").close(); state.pendingDeleteProject = null; });
$("#delete-project-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.pendingDeleteProject) return;
  const project = state.pendingDeleteProject;
  const button = $("#confirm-project-delete"); button.disabled = true; $("#project-delete-error").textContent = "";
  try {
    await request(`/projects/${project.id}`, { method: "DELETE" });
    if (state.project?.id === project.id) {
      state.project = null; state.upload = null; $("#project-panel").classList.add("hidden");
      if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
      state.previewUrl = null;
    }
    state.pendingDeleteProject = null; $("#delete-project-dialog").close(); await loadProjects();
  } catch (error) { showError("#project-delete-error", error); }
  finally { button.disabled = false; }
});
$("#projects-previous").addEventListener("click", async () => { state.projectsOffset = Math.max(0, state.projectsOffset - state.pageSize); try { await loadProjects(); } catch (error) { showError("#workspace-error", error); } });
$("#projects-next").addEventListener("click", async () => { state.projectsOffset += state.pageSize; try { await loadProjects(); } catch (error) { state.projectsOffset = Math.max(0, state.projectsOffset - state.pageSize); showError("#workspace-error", error); } });
$("#retry-projects").addEventListener("click", async () => { try { await loadProjects(); } catch { /* loadProjects shows the retryable error */ } });
$("#back-projects").addEventListener("click", () => { state.project = null; $("#project-panel").classList.add("hidden"); window.scrollTo({ top: 0, behavior: "smooth" }); });
$("#upload-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.project) return;
  $("#upload-error").textContent = ""; $("#process-error").textContent = "";
  $("#result-panel").classList.add("hidden");
  $("#process-status").textContent = "Uploading source file…";
  $("#process-progress").classList.add("hidden");
  const data = new FormData(event.currentTarget);
  setJobUpload(data.get("file"));
  try {
    const file = data.get("file");
    const form = new FormData(); form.append("file", file);
    const uploaded = await request(`/projects/${state.project.id}/uploads`, { method: "POST", body: form });
    state.upload = uploaded; state.pages = uploaded.page_count || 1;
    setJobUpload(uploaded);
    $("#process-status").textContent = "Queueing conversion…";
    const requestBody = { file_id: uploaded.id, solfa_profile: data.get("solfa_profile") };
    if (data.get("tonic")) requestBody.tonic = data.get("tonic");
    if (data.get("mode")) requestBody.mode = data.get("mode");
    const queued = await request(`/projects/${state.project.id}/process`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(requestBody) });
    renderJobProgress({ status: queued.status, stage: "queued", progress: 0 });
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
  document.body.classList.add("workspace-mode");
  document.title = "SolfaSite - Projects";
  $("#signout-button").classList.remove("hidden");
  $("#open-settings").classList.remove("hidden");
  $("#account-label").textContent = "Signed in";
  $("#sidebar-account-name").textContent = "Signed in";
  loadProjects().catch((error) => showError("#workspace-error", error));
}
