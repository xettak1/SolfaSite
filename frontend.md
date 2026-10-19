# SolfaSite UI/UX Template Generation Script

## What this file is for

This is a **copy-ready prompt for a UI/UX design generator** (Figma AI, a
design assistant, or another tool that creates screens and prototypes). Give
the tool the prompt in the next section to generate the app's complete set of
page templates, shared design system, responsive variants, and clickable
prototype flows. This is a design deliverable; it does not ask the design
tool to implement the React app.

The API supports account access, projects, MusicXML/PDF/image upload, queued
conversion, result revisions, pitch corrections, verification, and JSON/CSV/HTML
exports. PDF and image uploads use the local Audiveris worker and require human
review of the recognized score. A dependency-free browser UI already handles
authentication, projects, uploads, job progress, and basic result review. Generate
high-fidelity templates that expand this functional base for the supported API,
not mock-only flows.

## Screen mapping

The newly supplied sign-in design belongs to page 1, **Sign In / Create Account**, and maps to `#auth-view` in `apps/web/index.html`. The earlier score-canvas design belongs to page 6, **Latest Result / Review Workspace**, and maps to `#result-panel`; it is not the sign-in screen. Keep authentication, project upload, and score-review content on their separate screens.

## Copy/paste prompt

```text
Act as a senior product designer and UI/UX systems designer. Create a polished,
complete, high-fidelity UI template set and clickable prototype for “SolfaSite,”
a web app that converts MusicXML staff scores into movable-do tonic sol-fa and
helps musicians review, verify, and correct the result.

DELIVERABLE
Create the page templates, reusable component library, typography/color/spacing
tokens, responsive layouts, and clickable prototype described below. This is a
design exercise: produce design screens/prototype, not application source code.
If your tool supports frames/pages, organize the output as:
1. Design system and reusable components.
2. Desktop page templates.
3. Tablet adaptations.
4. Mobile adaptations.
5. Clickable end-to-end prototype flows.
Use clearly labeled sample content only; make no claims that sample results are
real or accurate.

PRODUCT FACTS — DO NOT CONTRADICT THESE
- A signed-in user can create projects, upload MusicXML/PDF/images, queue conversion,
  inspect sol-fa and findings, change key/profile, create pitch-correction
  revisions, run verification, and export JSON, CSV, or HTML.
- Upload accepts .xml, .musicxml, .mxl, .pdf, .png, .jpg, .jpeg, .tif, .tiff,
  and .bmp with a 25 MB default limit. PDFs are limited to 30 pages; raster
  images must be single-frame and within the configured pixel limit. A PDF that
  produces multiple separate scores fails with instructions to split it.
  PDF/image conversion runs locally in the worker through Audiveris. Show its
  queued recognition stages and mandatory human review. PDF export remains
  unavailable.
- The two profile choices are “Curwen movable-do (la-based minor)” with ID
  curwen_la_minor_v1, and “Movable-do (doh-based minor)” with ID
  movable_do_doh_minor_v1.
- Key may be inferred by the engine or entered/confirmed by the user. The UI
  must make inferred versus user-confirmed key visible.
- Findings have error, warning, and review severities. Review findings require
  human attention. Verification means deterministic checks ran; it is not a
  guarantee of musical/OMR accuracy. Never use “perfect,” “correct score,” or
  “AI verified.”
- Results are immutable numbered revisions. A pitch correction creates a new
  revision linked to its parent; it does not silently overwrite the old one.
- There is no API for renaming projects, listing uploads, listing all older
  revisions, canceling jobs, or PDF export. Do not invent controls for these.

VISUAL DIRECTION
Design a warm, focused music workspace rather than an analytics dashboard.
Use a soft ivory/off-white canvas, near-black/navy typography, restrained deep
teal accent, quiet gray-green surfaces, and clear severity colors that also
have text labels/icons. Use generous whitespace, strong typographic hierarchy,
subtle rules, and a paper/score-inspired result canvas. Avoid gradients,
decorative charts, oversized marketing hero sections, cluttered card grids,
glass effects, and generic SaaS dashboard clichés.

Use a highly readable sans-serif for controls and navigation. Use a legible
monospaced or music-friendly face for sol-fa rows; maintain consistent columns,
measure alignment, and enough line height for octave marks and lyrics. Use a
compact, quiet navigation rail/sidebar on desktop and a collapsible/mobile
navigation pattern on smaller screens. Provide visible keyboard focus, strong
contrast, labeled fields, clear validation, and restrained motion. Respect
reduced-motion settings.

Create responsive template variants at desktop (1440 px), tablet (768 px), and
mobile (390 px). The score area may scroll horizontally inside its own region;
the overall page should not overflow horizontally. On mobile, convert side
panels to drawers/accordions and dialogs to full-screen sheets where needed.

GENERATE THESE PAGE TEMPLATES

1) SIGN IN - route /signin
- Use a calm, centered sign-in screen with SolfaSite branding, a short accurate
  product description, and a compact paper-like form card. Use the same tab
  treatment shown in the supplied sign-in design for Sign In and Create Account.
- Sign-in fields: email and password, accessible show/hide control, submit
  button, invalid-credentials alert, submitting state, and a dismissible
  session-expired notice when an authenticated request returns 401.
- Create Account tab: email, password, confirmation, visible mismatch error,
  and the actual password limit of 12-256 characters. Show the already-registered
  API error clearly.
- Never prefill sample credentials. Do not add password recovery or a
  remember-device option; the API does not provide either flow. Do not claim
  client-side parsing, zero telemetry, institutional verification, or security
  certifications. Avoid unsupported terms/privacy/security links.
- No social-login buttons. Keep keyboard focus, field labels, and validation
  states visible on desktop and mobile.

2) CREATE ACCOUNT — route /register
- Email, password, confirm password, create account button, sign-in link.
- Show helper text that password length must be 12–256 characters; don't invent
  special-character or strength requirements. Include mismatch and
  already-registered error states.

3) PROJECT DASHBOARD — route /projects
- App shell with SolfaSite wordmark, “Projects” navigation, user/session menu,
  and sign-out action. Main heading “Your scores,” concise explanatory copy,
  and a prominent “New project” action.
- Create a useful project list/table showing only available information:
  project name, created date, and open action. Include pagination controls.
- Include a calm empty state with a “Create a project” CTA, loading skeleton,
  retryable service-error state, new-project dialog, and delete-confirmation
  dialog. Do not invent filenames, project activity, upload counts, or charts.

The supplied **Score Library** design maps to this dashboard. It is implemented
in `#workspace-view` in `apps/web/index.html`, with a desktop workspace rail,
responsive project table, name search, conversion-state filters, sort control,
create/delete dialogs, empty/loading/error states, and API-backed pagination.
The project list API returns total counts and revision counts for these controls.
The dashboard labels projects with a revision as “Result available”; it does
not imply verification or musical correctness. Static sample scores, fabricated
finding counts, and batch export are omitted because those details/actions are
not available from the project-list API.

4) NEW PROJECT / SCORE UPLOAD — route /projects/:projectId
- Breadcrumb/back link to Projects, project name, and upload-focused layout.
- Large drag/drop target and file-picker button, accepted file types and size
  note, selected filename/size, and remove/replace control.
- Accept .xml, .musicxml, .mxl, .pdf, .png, .jpg, .jpeg, .tif, .tiff, and .bmp
  up to 25 MB. PDFs allow up to 30 pages; image uploads are single-frame.
  Explain that OMR recognition is queued and the result needs human review.
  If a PDF contains multiple separate scores, explain how to split and retry.
- Conversion options panel: “Infer key from score” default, or “Set key” with
  tonic A–G plus optional flat/sharp and major/minor mode. Include profile
  selector with both profile names and short explanations. Provide small
  guidance that inferred key and OMR/import findings should be reviewed.
- Primary action “Convert to sol-fa.” Show separate upload and queueing states,
  disabled/double-submit state, invalid-format/oversize/invalid-MusicXML error,
  rate-limit/service error, and upload-success/process-failure retry state.

5) PROCESSING JOB — route /projects/:projectId/jobs/:jobId
- Focused progress page with project breadcrumb, score filename only if carried
  from the current navigation (never fabricate it), current status, stage label,
  accessible progress bar, and “Back to project.”
- Create queued, running, succeeded/transition, and failed variants. Failure
  state includes a readable message and retry/back action. Do not show a cancel
  button or promise an exact completion time.

The supplied **Score Import Session** design maps to this page. Its visual
language is implemented in the `#process-card` session panel in
`apps/web/index.html`, with live status and stage updates from the job API in
`apps/web/app.js`. The panel uses the real upload filename, size, page count,
job status, stage, and progress. Recognition is marked as not needed for
MusicXML. The sample session IDs, worker details, stdout messages, fabricated
durations, and estimated completion time from the static reference are omitted
because the API does not provide those values. In the current single-page
client this panel appears beside upload controls and remains visible while a
conversion runs; the separate route can be introduced if navigation is added.

6) LATEST RESULT / REVIEW WORKSPACE — route /projects/:projectId/results
- Make this the core product screen. Header shows project, revision number,
  tonic/mode, profile, and key source (inferred or user-confirmed). Add primary
  actions: “Verify,” “Change interpretation,” “Correct pitches,” and “Export.”
- Main content is a spacious score-review workspace. Provide two tabs or a
  balanced split view:
  A. “Sol-fa” view: aligned voice/part rows, measure numbers/barlines, beat
     separators, rests, held notes, lyric syllables, and octave marks. Use
     realistic but clearly sample sol-fa. Keep S/A/T/B or available part names
     readable. Missing mappings appear as “?” with an uncertainty indicator.
  B. “Source notes” view: structured note/event table grouped by part and
     measure, with pitch, rhythm/duration, staff/voice, lyric, and event ID.
     For PDF/image revisions, display the authenticated original-page preview
     with a PDF page selector beside the sol-fa. MusicXML has no raster preview.
- Add a review summary panel with counts derived from the visible sample data,
  filters for Error / Warning / Review, expandable finding details, affected
  measure/event references, and jump-to-row affordances. Severity always has
  text/icon as well as color. Never hide review findings by default.
- Include first-load skeleton, no-result state with upload CTA, no-findings
  state, review-required state, and API-load failure/retry state.
- Add verification-in-progress and verification-complete variants. Distinguish
  “Checks completed” from “No findings”; do not show a green correctness badge
  unless the API's verified value is true, and even then explain it only means
  deterministic checks passed.
- Add a “Change interpretation” dialog/sheet with required tonic, mode, and
  profile; explain this reconverts the stored MusicXML and creates a new
  processing job.
- Add a pitch-correction drawer/dialog: choose/search an event by part/measure,
  display its current written pitch, edit step A–G, accidental -2..2, octave
  -2..10, stage multiple edits, show a before/after summary, then “Create
  corrected revision.” Include validation and submission states. On success,
  show “Revision N created from revision P” and make the new revision visible.
- Export menu offers JSON, CSV, and HTML downloads. Do not make PDF active;
  optional disabled “PDF export — not available yet” may be shown.
- Do not design a revision-history browser. The API can fetch a known revision
  number but has no endpoint to list older revisions.

7) NOT FOUND / GLOBAL FEEDBACK TEMPLATES
- Branded 404 with a route back to Projects.
- Reusable toast/banner/dialog designs for saved revision, export started,
  session expiry, service unavailable, rate limit, and destructive delete.
- API error details may expose a request ID in a secondary “Details” disclosure;
  never display stack traces.

8) WORKBENCH RULES / SETTINGS — authenticated workspace screen
- Use the supplied Workbench Rules design for a tabbed settings screen: Notation,
  Pipeline, Audit, and Session.
- Let the user choose a default sol-fa profile and score display preferences
  (lyrics, uncertainty emphasis, and measure labels). Explain that these visual
  preferences are stored in this browser and do not rewrite saved revisions.
- Show ingestion formats/limits, key-selection behavior, and audit capabilities
  as service-managed information. Do not expose editable algorithm/audit
  switches until the API supports them.
- Show the current signed-in identity when available, plus working Save,
  Restore Defaults, and Sign Out actions. Include a clear return to Score Library.

The supplied **Workbench Rules** design maps to this screen, implemented in
`#settings-view` in `apps/web/index.html` and `apps/web/settings.js`. Profile and
display preferences are stored locally and the profile is applied as the default
for new jobs. Pipeline and audit details remain read-only because the API has no
user-configurable settings endpoint.

SHARED COMPONENTS TO DESIGN
- Desktop/mobile app navigation and page header.
- Buttons: primary, secondary, quiet, destructive, icon-only; include hover,
  focus, disabled, and loading states.
- Text/email/password fields, select, radio/toggle, checkbox, file drop zone,
  inline validation/help/error.
- Modal, mobile sheet, confirmation dialog, toast, banner, tooltip, tabs,
  pagination, empty state, skeleton, retry error state.
- Finding badge and finding row for all three severities.
- Job progress indicator.
- Sol-fa score row/measure header and source-note table row.
- Responsive profile selector, key selector, export menu.

PROTOTYPE FLOWS TO CONNECT
1. Register -> projects empty -> create project -> upload MusicXML -> choose
   inferred key/profile -> processing -> result/review.
2. Sign in -> dashboard existing project -> latest result -> filter findings
   -> open an affected note/source event.
3. Result -> change interpretation -> processing -> new result.
4. Result -> stage two pitch corrections -> confirm new immutable revision ->
   inspect the new revision.
5. Result -> verify -> read verification findings -> export HTML/CSV/JSON.
6. Dashboard -> delete project -> confirmation -> updated empty/list state.
7. Upload PDF/image -> show recognition progress -> open source-linked review.
   For a PDF containing multiple independent scores, show split-document
   guidance and permit another upload.

CONTENT AND DATA RULES
- Use plausible, clearly labeled design-sample data such as a project “Hymn
  study,” revision 2, key C major, and a short sol-fa phrase. Mark the screen
  file/prototype as sample content; never imply these are measured accuracy
  results.
- Do not show real user PDFs, personal names, emails, API tokens, or credentials.
- Do not claim OMR accuracy or that a human has reviewed a score.
- Avoid fake “AI confidence” percentages; the web API does not expose an OMR
  confidence score.
- Make the interface feel complete and usable without adding unsupported
  controls such as rename, cancel, revision history, or PDF export.

OUTPUT CHECKLIST
- All seven page templates plus meaningful empty/loading/error/success states.
- Shared component library and named design tokens.
- Desktop, tablet, and mobile variants for the dashboard, upload, processing,
  and result workspace; responsive variants for auth and dialogs as well.
- Clickable connections for all seven prototype flows above.
- Consistent typography, spacing, score alignment, labels, focus states, and
  accessibility behavior.
- A final overview/cover frame listing the generated pages and the OMR human
  review requirement.
```

## API facts used by the prompt

These constraints were checked against `services/api/app/main.py`,
`services/api/app/schemas.py`, `services/api/app/config.py`, and
`workers/tasks.py`. The principal existing routes are:

- Register/sign in: `POST /api/v1/auth/register`,
  `POST /api/v1/auth/token`
- Projects: `GET/POST /api/v1/projects`, `GET/DELETE
  /api/v1/projects/{project_id}`
- Upload and process: `POST /api/v1/projects/{project_id}/uploads`,
  `POST /api/v1/projects/{project_id}/process`,
  `GET /api/v1/jobs/{job_id}`. Upload metadata/source/preview:
  `GET /api/v1/projects/{project_id}/uploads/{upload_id}`,
  `/uploads/{upload_id}/source`, and `/uploads/{upload_id}/preview?page=1`.
- Latest/known result: `GET /api/v1/projects/{project_id}/solfa`,
  `GET /api/v1/projects/{project_id}/revisions/{revision_number}`
- Reinterpret, correct, verify: `POST /api/v1/projects/{project_id}/interpretation`,
  `/corrections`, and `/verify`
- Export: `POST /api/v1/projects/{project_id}/exports` with JSON, CSV, or HTML;
  PDF responds with 501.

The API accepts validated MusicXML, PDF, and image uploads and queues PDF/image
recognition through local Audiveris. Keep `frontend.md` as a design-generation
brief. Once UI/UX templates are approved, they can be handed to a separate
frontend implementation task. PDF export remains unavailable.
