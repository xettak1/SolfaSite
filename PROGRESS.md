# SolfaSite — Progress Tracker

> Living document. Update at the end of every milestone or notable change.
> Last updated: 2026-10-18

## Status at a glance

| Milestone | Status | Commit | Notes |
|---|---|---|---|
| M0 — Environment | ✅ Done | — | uv 0.13.0, pnpm 12.11.2, Docker Desktop 29.8.2 verified |
| M1 — Monorepo scaffold + score model | ✅ Done | `04cef7c` | Canonical Pydantic model, Fraction round-trips, import boundary, docs, CI |
| M2 — MusicXML import + sol-fa engine | ✅ Done | `3b77b53` | Importer, profiles, converter, renderer, CLI, verification, golden fixtures |
| M3 — Full engine (harmonic/melodic minor, repeats, lyrics, HTML, recompute) | ✅ Done | `task-5` | Q3 answered (A.2 names, D12); D13 minor-tonic bugfix; see IMPLEMENTATION_PLAN M3 |
| M4 — Golden benchmark runner | ✅ Done | `task-6` | 31 pieces (g01–g31), `evaluate_solfa.py`, CI gating; see IMPLEMENTATION_PLAN M4 |
| M5 — API, persistence, queue, storage | ✅ Done | — | API, migrations, workers, retention, and live Postgres/Redis/MinIO integration and recovery gates complete |
| Product pivot ? PDF staff <-> tonic sol-fa | ?? In progress | ? | Phases 1?5 implemented; accuracy evaluation and real-world reverse-PDF review remain release gates |
| M6+ ? Frontend/OMR/packaging | ? Implemented | ? | Responsive web review UI and Compose app stack added |

## Verification gates (latest run: 2026-10-14)

| Gate | Result |
|---|---|
| pytest (music_engine) | ✅ 62 passed |
| ruff | ✅ clean |
| mypy --strict | ✅ clean (27 source files) |
| Import-boundary check | ✅ OK |
| Golden fixtures | ✅ 31/31 match manifest |
| Golden benchmark (`evaluate_solfa.py`) | ✅ 31/31 pass (100%), 69 measures, 78 feature labels, both profiles |
| Docker Compose stack | ✅ postgres / redis / minio all `(healthy)` |
| M5 live integration | ✅ Postgres migrations, API readiness, MinIO round-trip, Celery job/revision, rate limiting, Redis/Postgres failure and recovery |
| Phase 3 OMR package | ✅ 8 package tests + 63 engine tests; Ruff, strict mypy (27 files), golden benchmark, import boundary; Audiveris CLI end-to-end pass |

## Done so far

- **M1:** monorepo scaffold (`packages/music_engine`, `services/*`, `golden`, `docs`); canonical score model with exact `Fraction` durations, provenance, validation; `scripts/check_import_boundary.py`; IMPLEMENTATION_PLAN / DECISIONS / OPEN_QUESTIONS / OPERATIONS / DEPENDENCIES docs; GitHub Actions CI (3.11/3.12 matrix).
- **M2:** hardened MusicXML importer (defusedxml, DTD/entity rejection, 25 MB/zip-bomb caps, .mxl support, multi-voice/staff split, SATB role inference with review findings); convention profiles (`curwen_la_minor_v1` default, `movable_do_doh_minor_v1`); `convert_score` (major/minor, octave marking, key-change markers); plain-text SATB renderer; `solfa-cli`; measure-aware round-trip + bar-sum verification; 10 golden fixtures + manifest.
- **Post-M2 fixes:** restored `TonicPitch` import + `Literal` typing in `roundtrip.py`; docker-compose verified end-to-end.
- **M3:** harmonic/melodic minor (la-based `fi`/`si` via A.2 raise table; doh-based raised 6th/7th = parallel-major `la`/`ti` per owner's Q3 answer, D12); D13 bugfix (`minor_tonic_of_fifths` accidental); repeats/endings import + `|:` `:|` `[n]` annotations; mid-score metre-change annotations; compound-meter dotted-quarter beats; lyrics rows with syllabic hyphenation and `<extend/>` melisma (`_`); full-layout HTML renderer (`--format html`); independent recomputation verifier wired into CLI and tests (56 tests total).
- **M4:** golden benchmark evaluation — fixture set grown from 10 to 30 pieces (g11–g30 cover flat/sharp keys, 3/4, 9/8, dotted rhythms, la-based minor chromatics in D/A/E minor, doh-based natural/melodic/harmonic minor with `la`/`ti` (D12), raised + lowered chromatic tables, lyrics hyphenation + melisma, mid-score metre change, repeats with first/second endings, modulations to F and Eb); all expected outputs regenerated to include `metre:`/`metre changes:` headers and lyric rows; per-piece profile recorded in the manifest; new `scripts/evaluate_solfa.py` runs the full pipeline over the set with pass/coverage reporting (30/30, 67 measures, 75 feature labels) and is wired as a CI gate; `test_golden.py` relevance extended to metre/lyric rows + a ≥30-piece size assertion (57 tests total).
- **M5 (completed 2026-10-14):** added immutable pitch corrections with parent revision links, deterministic verification, JSON/CSV/HTML exports (PDF returns 501), project last-access tracking, and daily 30-day retention cleanup. Added Alembic migration 0002. API tests pass on isolated SQLite/local storage; live integration applied migrations to disposable Postgres, verified readiness, MinIO byte round-trip, Celery processing and revision persistence, rate limiting, and Redis/Postgres outage detection and recovery. Test data and the temporary database were removed; the existing Compose database volume was preserved.
- **Phase 3 (implementation complete):** added the `solfa-omr` workspace package and routed `solfa-cli convert` so MusicXML uses the pure engine while PDF/raster input uses pypdfium2/Pillow at 300 DPI and a timeout-bounded local Audiveris subprocess. Supports `--key TONIC:major|minor`, text/HTML output, profiles, ASCII marks, and `--output-dir`. Each page saves its source image, MusicXML, sol-fa, and JSON review manifest with findings, so reviewers can compare recognition directly with notation. Failed recognition/imports become per-page review findings. Audiveris 5.11.0 completed a real local CLI run on `W'ahwe Ahu-1(staff).pdf`; it generated MusicXML and sol-fa with voice-assignment/key review findings. Combined package and engine tests: 71 passed; Ruff, strict mypy (27 files), benchmark (31/31), and import boundary all pass. Piano-style voice splitting is engine-tested, and choral PDFs were exercised in Phase 2, but piano-only OMR quality and human note-level accuracy remain release gates because the sample PDFs have no reference MusicXML.

- **2026-12-14 (phones, and conversions that stop):** the note editor slides up over
  the sheet on small screens, menus stay on screen, the composer folds its settings
  away, and lines of music break to fit. A conversion can no longer stay "running"
  for good when the database or its worker stops (`services/api/app/jobs.py`).
- **2026-12-14 (password reset and sign-in limits):** "Forgot password?" emails a
  link that works once for 30 minutes and signs the account out everywhere; wrong
  passwords, new accounts and reset requests are limited (`docs/API.md`). Migration
  0009. Checked in a browser against the Docker stack. Outstanding: a real email
  service's SMTP details, and confirming the address of new accounts.
- **2026-12-14 (score type, editing, library, composer):** the user says whether a sheet is
  staff or sol-fa; messages are plain and offer a next step. The sol-fa reader takes "KEY F"
  and other usual headings, older Akan fonts, and title, composer and description. Notes can be
  added by clicking an empty beat; words and heading are editable; notes show their sol-fa name.
  Corrected scores can be shared and downloaded from a library (payment later). On staff sheets
  a note both voices share is given to both, a moving bass stays bass while the tenor rests, and
  a note ends where the next of its voice starts (Okura me mu bars 2, 4, 14, 16). Song composer
  built. The 30-day automatic deletion is removed: scores stay until their owner deletes them.
  `docs/HOSTING.md` and `docker-compose.prod.yml` added (not yet tried on a server).

- **2026-10-14 (in progress, not yet committed):** compound-meter render/golden sync continued from a previous agent session. Owner clarified the product scope: **staff notation (mostly PDF) -> tonic sol-fa, and optionally tonic sol-fa (PDF) -> staff; no music generation from scratch.** Approved plan: (1) finish current test/golden fixes, (2) OMR spike on the owner's real PDFs comparing local/open-source (Audiveris, AGPL) and cloud APIs, (3) PDF/image -> sol-fa pipeline with `--key` override and a tolerance adapter for messy OMR output, (4) reverse sol-fa-PDF -> staff, (5) minimal local UI. Scope: SATB **and** 2-staff piano/choral. M5 paused (foundation will be committed separately). Work completed today: `test_m3` compound assertion corrected to the actual all-`d` fixture output, renderer now wraps a whole compound line in one pair of bars (`| m1 | m2 |` instead of `| m1 ||| m2 |`), `build_golden_fixtures.py` g09 expected rows fixed and the g18 entry restored, invalid g31 fixture corrected (it had 4 quarters crammed into one 2/4 bar; now two valid measures), g09/g18/g31 expected sol-fa regenerated through the test's ASCII pipeline, the three importer tests lost in a file-encoding incident reconstructed (senza misura / additive / composite time), and leftover debug scratch files removed. **Gates re-run and green: 62 tests, benchmark 31/31, ruff, mypy strict, import boundary.** Committed in two scoped commits (M5 WIP separately; meter/golden files only).

## Infra state (current)

- `docker compose up -d` runs: `postgres:16` (5432), `redis:7` (6379), `bitnamilegacy/minio:latest` (9000/9001) — all healthy (see DECISIONS D11 for why the MinIO tag deviates from Appendix D).
- No secrets committed; `.env.example` placeholders only.
- CI workflow written but not yet exercised (no remote push yet).

## Open items / flags for human review

1. **Golden fixtures are agent-authored** — the set is now at the M4 target of 30 pieces and every expected output was hand-derived from the convention tables, but they are still PENDING HUMAN REVIEW against the plan's worked examples before the benchmark numbers can be cited as measured accuracy (OPEN_QUESTIONS Q10).
2. **OPEN_QUESTIONS Q4** — octave-mark reference octave is provisional (doh nearest middle C).
3. **MinIO image tag** — `bitnamilegacy/minio:latest` is a stopgap (DECISIONS D11); revisit at M5.
4. **CI** — push to remote and confirm the workflow runs green.
5. **Node/pnpm workspaces** — deliberately deferred to M6.

## Change log

- **2026-10-18 (Phase 5 completion):** completed API-backed Score Library
  filtering/search/sort/pagination and revision counts; review UI controls for
  source preview, verification, interpretation, pitch corrections, and
  JSON/CSV/HTML export are implemented. Added regression coverage for project
  listing behavior, an app image with pinned Audiveris, migration/API/worker/
  retention scheduler services in Compose, and instructions to launch the full
  app. Added an OMR reference comparison runner and documentation. Accuracy
  results remain pending human-corrected MusicXML references.

- **2026-10-18 (review workspace):** implemented the first designed result screen
  from the UI/UX brief, including source preview, aligned measure/part grid,
  structured notes, findings, verification, key/profile reinterpretation,
  pitch corrections, and JSON/CSV/HTML exports. Empty part cells remain silent
  on the shared staff beat; recognized notes with unresolved sol-fa remain
  reviewable as `?`.
- **2026-10-18 (key inference policy):** implemented the owner's convention for
  missing MusicXML mode: sharp signatures default to major, flat signatures to
  minor, and no-accidental signatures remain C major/A minor ambiguous. Explicit
  file mode and user interpretation retain priority. Added tests for all three
  cases plus explicit minor mode.
- **2026-10-18 (two-staff register assignment):** updated the MusicXML importer
  to split two-staff notes by register: treble upper/lower notes become S/A and
  bass upper/lower notes become T/B, including simultaneous notes encoded in
  one MusicXML voice. Singleton pitches use a threshold learned from paired
  notes, and an explicit review finding records the heuristic. On Yesom Nyame,
  the imported roles now contain 282/328/317/289 notes (S/A/T/B), and render-gap
  findings dropped from 456 to 148; timing and pitch review findings remain.

- **2026-10-18 (web PDF/image integration):** the authenticated upload API now
  accepts validated MusicXML, PDF, and PNG/JPEG/TIFF/BMP. PDF pages are bounded
  (30 maximum), previews are owner-scoped and rendered as PNG, and jobs carry
  readable OMR failure details. Celery submits a whole PDF book to Audiveris,
  requires exactly one score, and marks successful OMR revisions for human
  review. Interpretation changes reuse the normalized score. Updated the
  UI/UX generator brief, API/operations docs, and README. Verification: 19 OMR
  and API tests passed; Ruff, strict mypy, migration chain through 0004, real API upload ->
  Audiveris worker -> revision/preview smoke test passed; a separate real
  four-page PDF run yielded one MusicXML score. A build-free browser client is
  served from the API root for authentication, projects, score uploads, job
  progress, preview, and review. Human note-accuracy evaluation remains a
  release gate; advanced correction/export controls remain API-only.

- **2026-10-18 (Phase 4 reverse conversion):** added `solfa-cli reverse` for
  text-layer SolfaSite-style tonic sol-fa PDFs. It validates declared key,
  profile, metre, and aligned voice rows; rejects unsupported repeats and
  incomplete bars; writes MusicXML, a vector staff PDF, and a review manifest.
  Local Tesseract OCR is used only for image-only PDF pages when installed, and
  those results are marked for review. Synthetic PDF tests cover extraction,
  pitch mapping, compound metre, MusicXML round-trip, rendering, and output
  overwrite protection. Phase 4 is implemented; review of the basic engraving
  and broader real-world sol-fa PDF formats remains outstanding.

- **2026-10-14 (Phase 3 implementation complete):** added source-page image retention and a per-page JSON review manifest to `--output-dir`, including links to MusicXML/sol-fa artifacts and surfaced findings. Fixed the strict-mypy issues found during the final gate. Verification: 71 tests, Ruff, strict mypy (27 files), golden benchmark 31/31, import boundary, and `git diff --check` pass. Human note-accuracy review remains a release gate; the available PDFs have no reference MusicXML.
- **2026-10-14 (M5 and Phase 3):** M5 live integration and service recovery gates passed; temporary integration state cleaned. Started Phase 3 with the `solfa-omr` package, PDF/raster pipeline, Audiveris adapter, key override, review findings, and initial tests.

- **2026-10-14 (in progress)** — Compound-meter/golden sync + product-direction plan approved by owner. Phase 1 complete: 62 tests, ruff, mypy strict, import boundary, golden fixtures 31/31, benchmark 31/31 all green; g31 fixture corrected to a valid 2/4 bar; three importer time-signature tests restored.
- **2026-10-13 (M4)** — Golden benchmark evaluation completed: golden set grown to 30 pieces (g01–g30, feature matrix in IMPLEMENTATION_PLAN M4), expected outputs extended with metre headers and lyric rows, per-piece profiles in the manifest, `scripts/evaluate_solfa.py` benchmark runner with pass/coverage report, CI gating step added. Gates: 57 tests, ruff, mypy strict (26 files), import boundary, golden fixtures 30/30, benchmark 30/30 — all green. Committed as `task-6`.
- **2026-10-13 (M3)** — Full engine milestone completed: harmonic/melodic minor (Q3 answered by owner: A.2 names; doh-minor raised 6th/7th = parallel-major `la`/`ti`, D12), `minor_tonic_of_fifths` accidental bugfix (D13), repeats/endings/metre annotations, lyrics rows (hyphenation + melisma), full-layout HTML renderer, independent recomputation verifier, CLI `--format html` / `--no-lyrics`. Gates: 56 tests, ruff, mypy strict (25 files), import boundary, golden fixtures — all green. Committed as `task-5`.
- **2026-10-13** — Docker verification completed: Docker Desktop started, images pulled, compose stack healthy; compose switched to `bitnamilegacy/minio:latest` + `user: root` (D11); OPERATIONS limitation removed. M1/M2 committed (`04cef7c`, `3b77b53`, `f43d3d0`). 46 tests, ruff, mypy strict, boundary check all green.
