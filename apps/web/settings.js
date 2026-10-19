const preferenceKey = "solfasite-ui-preferences-v1";
const defaultPreferences = Object.freeze({ profile: "curwen_la_minor_v1", showLyrics: true, highlightUnknown: true, showMeasures: true });
const validProfiles = new Set(["curwen_la_minor_v1", "movable_do_doh_minor_v1"]);

function readPreferences() {
  try {
    const saved = JSON.parse(localStorage.getItem(preferenceKey) || "{}");
    return {
      profile: validProfiles.has(saved.profile) ? saved.profile : defaultPreferences.profile,
      showLyrics: saved.showLyrics !== false,
      highlightUnknown: saved.highlightUnknown !== false,
      showMeasures: saved.showMeasures !== false,
    };
  } catch { return { ...defaultPreferences }; }
}

let preferences = readPreferences();
window.getSolfaPreferences = () => ({ ...preferences });

function syncPreferencesToForm() {
  const radio = document.querySelector(`input[name="default-profile"][value="${preferences.profile}"]`);
  if (radio) radio.checked = true;
  $("#pref-show-lyrics").checked = preferences.showLyrics;
  $("#pref-highlight-unknown").checked = preferences.highlightUnknown;
  $("#pref-show-measures").checked = preferences.showMeasures;
  $("#upload-form").elements.solfa_profile.value = preferences.profile;
  document.body.classList.toggle("hide-score-lyrics", !preferences.showLyrics);
  document.body.classList.toggle("dim-unknown-solfa", !preferences.highlightUnknown);
  document.body.classList.toggle("hide-measure-labels", !preferences.showMeasures);
}

function setSettingsTab(name) {
  document.querySelectorAll("[data-settings-tab]").forEach((tab) => {
    const active = tab.dataset.settingsTab === name;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-selected", String(active));
  });
  document.querySelectorAll(".settings-panel").forEach((panel) => panel.classList.toggle("hidden", panel.id !== `settings-${name}`));
}

function savePreferences() {
  preferences = {
    profile: document.querySelector('input[name="default-profile"]:checked')?.value || defaultPreferences.profile,
    showLyrics: $("#pref-show-lyrics").checked,
    highlightUnknown: $("#pref-highlight-unknown").checked,
    showMeasures: $("#pref-show-measures").checked,
  };
  localStorage.setItem(preferenceKey, JSON.stringify(preferences));
  syncPreferencesToForm();
  if (typeof renderResultView === "function") renderResultView();
  $("#settings-feedback").textContent = "Preferences saved in this browser.";
}

syncPreferencesToForm();
document.querySelectorAll("[data-settings-tab]").forEach((tab) => tab.addEventListener("click", () => setSettingsTab(tab.dataset.settingsTab)));
$("#save-settings").addEventListener("click", savePreferences);
$("#restore-settings").addEventListener("click", () => {
  preferences = { ...defaultPreferences };
  syncPreferencesToForm();
  $("#settings-feedback").textContent = "Defaults restored. Save preferences to keep them in this browser.";
  if (typeof renderResultView === "function") renderResultView();
});
$("#settings-signout").addEventListener("click", () => $("#signout-button").click());
$("#open-settings").addEventListener("click", () => {
  $("#settings-account").textContent = $("#account-label").textContent || "Signed-in account";
  document.body.classList.remove("workspace-mode");
  $("#workspace-view").classList.add("hidden");
  $("#settings-view").classList.remove("hidden");
  $("#settings-feedback").textContent = "";
  document.title = "SolfaSite - Workbench Rules";
  setSettingsTab("notation");
  window.scrollTo({ top: 0 });
});
$("#back-to-library").addEventListener("click", () => {
  document.body.classList.add("workspace-mode");
  $("#settings-view").classList.add("hidden");
  $("#workspace-view").classList.remove("hidden");
  document.title = "SolfaSite - Projects";
});
document.addEventListener("keydown", (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && !$("#settings-view").classList.contains("hidden")) {
    event.preventDefault(); savePreferences();
  }
});
