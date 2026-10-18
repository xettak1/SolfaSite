function showRevision(revision) {
  state.revision = revision;
  state.upload = { ...(state.upload || {}), id: revision.upload_id };
  state.pages = state.upload.page_count || 1;
  state.page = 1;
  $("#result-panel").classList.remove("hidden");
  $("#result-heading").textContent = state.project?.name || "Sol-fa result";
  document.title = `SolfaSite - ${state.project?.name || "Latest Result / Review Workspace"}`;
  $("#revision-label").textContent = `Revision ${revision.number}${revision.parent_revision ? ` · from ${revision.parent_revision}` : " · immutable"}`;
  $("#key-label").textContent = `Key: ${revision.tonic} ${revision.mode} · ${revision.key_source || "source not recorded"}`;
  $("#profile-label").textContent = revision.profile_id || revision.conversion?.profile_id || "Sol-fa profile";
  const measures = revision.score.measures || [];
  $("#measure-summary").textContent = `${measures.length} measures · ${revision.verified ? "checks passed" : "review required"}`;
  $("#result-message").textContent = "";
  state.resultTab = "solfa";
  renderResultView();
  renderFindings(revision.findings || []);
  populateCorrectionEvents();
  loadPreview();
}

function pitchName(pitch) {
  if (!pitch) return "—";
  const accidental = pitch.alter > 0 ? "#".repeat(pitch.alter) : pitch.alter < 0 ? "b".repeat(-pitch.alter) : "";
  return `${pitch.step}${accidental}${pitch.octave}`;
}

function renderFindings(findings) {
  const list = $("#finding-list");
  list.replaceChildren();
  $("#finding-count").textContent = `${findings.length} finding${findings.length === 1 ? "" : "s"}`;
  if (!findings.length) {
    const item = document.createElement("li");
    item.textContent = "No deterministic findings were returned. This does not certify OMR accuracy.";
    list.append(item);
  }
  for (const finding of findings) {
    const item = document.createElement("li");
    const badge = document.createElement("span");
    badge.className = `severity ${finding.severity || "review"}`;
    badge.textContent = finding.severity || "review";
    item.append(badge, document.createTextNode(`${finding.code}: ${finding.message}`));
    list.append(item);
  }
}

function renderResultView() {
  if (!state.revision) return;
  const revision = state.revision;
  const root = $("#solfa-output");
  root.replaceChildren();
  const results = new Map((revision.conversion.results || []).map((result) => [result.event_id, result]));
  const parts = revision.score.parts || [];
  const measures = revision.score.measures || [];

  if (state.resultTab === "notes") {
    const table = document.createElement("table");
    table.className = "notes-table";
    const head = document.createElement("thead");
    const header = document.createElement("tr");
    for (const label of ["Part", "Measure", "Pitch", "Duration", "Sol-fa", "Lyric", "Event"]) {
      const th = document.createElement("th"); th.textContent = label; header.append(th);
    }
    head.append(header); table.append(head);
    const body = document.createElement("tbody");
    for (const measure of measures) for (const event of measure.events || []) {
      const result = results.get(event.event_id);
      const cells = [
        parts.find((part) => part.part_id === event.part_id)?.label || event.part_id,
        measure.number ?? measure.label ?? "—",
        event.kind === "rest" ? "Rest" : pitchName(event.pitch),
        `${event.duration} quarter${event.duration === "1" ? "" : "s"}`,
        event.kind === "rest" ? "Rest" : result?.syllable || "?",
        event.lyric || "—",
      ];
      const row = document.createElement("tr");
      for (const value of cells) { const td = document.createElement("td"); td.textContent = String(value); row.append(td); }
      const actionCell = document.createElement("td");
      if (event.kind === "note") {
        const action = document.createElement("button"); action.type = "button"; action.textContent = "Correct";
        action.addEventListener("click", () => openCorrection(event.event_id)); actionCell.append(action);
      }
      row.append(actionCell); body.append(row);
    }
    table.append(body); root.append(table);
    return;
  }

  const grid = document.createElement("div"); grid.className = "score-grid";
  const measureCount = Math.max(measures.length, 1);
  grid.style.setProperty("--measure-count", measureCount);
  const header = document.createElement("div"); header.className = "score-grid-head";
  header.style.setProperty("--measure-count", measureCount);
  const partHeader = document.createElement("div"); partHeader.textContent = "Part"; header.append(partHeader);
  for (const measure of measures) {
    const heading = document.createElement("div"); heading.textContent = `Measure ${measure.number ?? measure.label ?? "—"}`; header.append(heading);
  }
  grid.append(header);

  for (const part of parts) {
    const row = document.createElement("div"); row.className = "score-grid-row";
    row.style.setProperty("--measure-count", measureCount);
    const identity = document.createElement("div"); identity.className = "score-part";
    const role = document.createElement("strong");
    role.textContent = part.voice_role && part.voice_role !== "unknown" ? part.voice_role : part.label || part.part_id;
    const label = document.createElement("small");
    label.textContent = part.label && part.label !== role.textContent ? part.label : `Staff ${part.staff_index || 1}`;
    identity.append(role, label); row.append(identity);

    for (const measure of measures) {
      const cell = document.createElement("div"); cell.className = "measure-cell";
      const events = (measure.events || [])
        .filter((event) => event.part_id === part.part_id)
        .sort((a, b) => Number(a.onset) - Number(b.onset));
      for (const event of events) {
        const result = results.get(event.event_id);
        const prefs = window.getSolfaPreferences ? window.getSolfaPreferences() : { highlightUnknown: true };
        const uncertain = event.kind !== "rest" && !result?.syllable;
        const token = document.createElement("span");
        token.className = `score-token${event.kind === "rest" ? " rest" : uncertain && prefs.highlightUnknown ? " unknown" : ""}`;
        token.textContent = event.kind === "rest" ? "rest" : result?.syllable || "?";
        token.title = `${event.kind === "rest" ? "Rest" : pitchName(event.pitch)} · onset ${event.onset} · duration ${event.duration} quarter${event.duration === "1" ? "" : "s"}`;
        if (event.kind === "note") {
          token.dataset.eventId = event.event_id; token.tabIndex = 0; token.setAttribute("role", "button");
          token.setAttribute("aria-label", `Correct ${pitchName(event.pitch)} at measure ${measure.number ?? measure.label}`);
          token.addEventListener("click", () => openCorrection(event.event_id));
          token.addEventListener("keydown", (keyEvent) => {
            if (keyEvent.key === "Enter" || keyEvent.key === " ") { keyEvent.preventDefault(); openCorrection(event.event_id); }
          });
        }
        cell.append(token);
      }
      // Keep the shared measure grid while leaving parts with no event silent.
      cell.setAttribute("aria-label", events.length ? `Measure ${measure.number ?? measure.label}: ${events.length} event${events.length === 1 ? "" : "s"}` : "No event assigned to this part for this measure");
      const lyrics = events.map((event) => event.lyric).filter(Boolean);
      if (lyrics.length) { const lyric = document.createElement("div"); lyric.className = "score-lyrics"; lyric.textContent = lyrics.join(" "); cell.append(lyric); }
      row.append(cell);
    }
    grid.append(row);
  }
  root.append(grid);
}

function populateCorrectionEvents() {
  const select = $("#correction-event");
  if (!select || !state.revision) return;
  select.replaceChildren();
  const parts = state.revision.score.parts || [];
  for (const measure of state.revision.score.measures || []) for (const event of measure.events || []) {
    if (event.kind !== "note" || !event.pitch) continue;
    const option = document.createElement("option"); option.value = event.event_id;
    const part = parts.find((item) => item.part_id === event.part_id);
    option.textContent = `${part?.voice_role || part?.label || event.part_id} · m${measure.number ?? measure.label} · ${pitchName(event.pitch)}`;
    option.dataset.step = event.pitch.step; option.dataset.alter = event.pitch.alter; option.dataset.octave = event.pitch.octave;
    select.append(option);
  }
  select.dispatchEvent(new Event("change"));
}

function openCorrection(eventId) {
  const select = $("#correction-event");
  if (eventId) select.value = eventId;
  select.dispatchEvent(new Event("change"));
  $("#correction-error").textContent = "";
  $("#correction-dialog").showModal();
}

async function loadPreview() {
  const previewable = state.upload?.content_type === "application/pdf" || state.upload?.content_type?.startsWith("image/");
  $("#source-preview-card").classList.toggle("hidden", !previewable);
  $(".review-layout").classList.toggle("without-source", !previewable);
  if (!state.project || !state.upload?.id || !previewable) {
    if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
    state.previewUrl = null;
    $("#source-preview").removeAttribute("src");
    return;
  }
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
  } catch (error) { $("#workspace-error").textContent = error.message; }
}

$("#tab-solfa").addEventListener("click", () => {
  state.resultTab = "solfa"; $("#tab-solfa").setAttribute("aria-selected", "true"); $("#tab-notes").setAttribute("aria-selected", "false"); renderResultView();
});
$("#tab-notes").addEventListener("click", () => {
  state.resultTab = "notes"; $("#tab-solfa").setAttribute("aria-selected", "false"); $("#tab-notes").setAttribute("aria-selected", "true"); renderResultView();
});
$("#verify-button").addEventListener("click", async () => {
  if (!state.project) return;
  const button = $("#verify-button"); button.disabled = true; $("#result-message").textContent = "Running deterministic checks…";
  try {
    const result = await request(`/projects/${state.project.id}/verify`, { method: "POST" });
    state.revision.findings = result.findings; state.revision.verified = result.verified;
    $("#measure-summary").textContent = `${state.revision.score.measures.length} measures · checks completed`;
    $("#result-message").textContent = result.verified ? "Checks completed. Deterministic checks passed; this does not certify musical or OMR accuracy." : "Checks completed. Review the findings below; verification is not an accuracy guarantee.";
    renderFindings(result.findings);
  } catch (error) { $("#result-message").textContent = error.message; }
  finally { button.disabled = false; }
});

$("#interpret-button").addEventListener("click", () => {
  $("#interpret-error").textContent = "";
  const form = $("#interpret-form");
  const tonic = String(state.revision?.tonic || "C");
  form.elements.tonic.value = tonic.slice(0, 1);
  form.elements.accidental.value = tonic.slice(1);
  form.elements.mode.value = state.revision?.mode || "major";
  form.elements.solfa_profile.value = state.revision?.profile_id || "curwen_la_minor_v1";
  $("#interpret-dialog").showModal();
});
$("#interpret-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget); const button = $("#interpret-submit");
  button.disabled = true; $("#interpret-error").textContent = "";
  try {
    const queued = await request(`/projects/${state.project.id}/interpretation`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tonic: `${form.get("tonic")}${form.get("accidental")}`, mode: form.get("mode"), solfa_profile: form.get("solfa_profile") }) });
    $("#interpret-dialog").close(); $("#process-status").textContent = "Reinterpreting the stored MusicXML…"; $("#process-progress").classList.remove("hidden");
    await pollJob(queued.job_id);
  } catch (error) { $("#interpret-error").textContent = error.message; }
  finally { button.disabled = false; }
});

$("#correct-button").addEventListener("click", () => openCorrection());
$("#correction-event").addEventListener("change", (event) => {
  const option = event.currentTarget.selectedOptions[0]; if (!option) return;
  const form = $("#correction-form"); form.elements.step.value = option.dataset.step;
  form.elements.alter.value = option.dataset.alter; form.elements.octave.value = option.dataset.octave;
});
$("#correction-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = new FormData(event.currentTarget); const button = $("#correction-submit");
  button.disabled = true; $("#correction-error").textContent = "";
  try {
    const created = await request(`/projects/${state.project.id}/corrections`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ corrections: [{ event_id: form.get("event_id"), step: form.get("step"), alter: Number(form.get("alter")), octave: Number(form.get("octave")) }] }) });
    $("#correction-dialog").close();
    const revision = await request(`/projects/${state.project.id}/revisions/${created.number}`);
    state.revision = revision; showRevision(revision);
    $("#result-message").textContent = `Revision ${created.number} created from revision ${created.parent_revision}.`;
  } catch (error) { $("#correction-error").textContent = error.message; }
  finally { button.disabled = false; }
});

$("#export-format").addEventListener("change", async (event) => {
  const format = event.currentTarget.value; event.currentTarget.value = "";
  if (!format || !state.project) return;
  try {
    const response = await fetch(`${api}/projects/${state.project.id}/exports`, { method: "POST", headers: authHeaders({ "Content-Type": "application/json" }), body: JSON.stringify({ format }) });
    if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail || `Export failed (${response.status})`); }
    const blob = await response.blob(); const url = URL.createObjectURL(blob); const link = document.createElement("a");
    link.href = url; link.download = `solfasite-revision-${state.revision?.number || "latest"}.${format}`; link.click(); URL.revokeObjectURL(url);
    $("#result-message").textContent = `${format.toUpperCase()} export downloaded.`;
  } catch (error) { $("#result-message").textContent = error.message; }
});

