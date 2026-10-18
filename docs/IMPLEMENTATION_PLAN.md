# Implementation Plan (documented ground rules: Part 3)

This file records the current milestone checklist, updated at each stage.

## M1 - Scaffold and score model (DONE)

- [x] Monorepo scaffold (packages/music_engine, services/*, workers, golden, docs, .github)
- [x] uv workspace root + package pyproject with `solfa-cli` entry point
- [x] docker-compose.yml for Postgres 16, Redis 7, MinIO (Appendix D skeleton; **not verified - Docker is not available in this environment**, see OPERATIONS.md)
- [x] Canonical score model (Part 5) with Pydantic v2, exact Fraction onsets/durations, schema_version everywhere
- [x] Fraction round-trip validation tests (`test_import.py::test_fraction_round_trip`)
- [x] Import-boundary check (`scripts/check_import_boundary.py`, runs in tests via CI)
- [x] docs/: this file, DECISIONS.md, OPEN_QUESTIONS.md, OPERATIONS.md, DEPENDENCIES.md

## M2 - Engine MVP, MusicXML only (DONE)

- [x] Hardened MusicXML importer: defusedxml, no DTDs/entities (tested), byte/decompression/member caps, zip-bomb tested, .mxl support
- [x] parts/staves/voices, clefs incl. octave-transposing, key/time sigs (measure-level), rest/tie/chord/lyric, backup/forward, pickup bars
- [x] Voice separation: 4-part scores labeled from part names; 2-staff piano-style splits by voice+staff with register; ambiguity -> review findings
- [x] Convention profile loader (data-driven JSON, versioned) with `curwen_la_minor_v1` + `movable_do_doh_minor_v1`
- [x] `convert_score` for major and la-based/doh-based natural minor; syllables from profiles only
- [x] Octave marking (nearest-middle-C reference, upward tie), plain-text and rich marks
- [x] Chromatics by spelled-step-offset + expected alter (di/ri/fi/si/li vs ra/me/se/le/te, enharmonics distinct)
- [x] Modulation: key-signature changes tracked; key-change marker `d = s` computed
- [x] Plain-text SATB renderer (bars `|`, beats `:`, half-beats `.`, holds `-`, blank rests, `?` gaps flagged)
- [x] CLI: `solfa-cli convert file.musicxml --tonic C --mode major`
- [x] Deterministic verification: duplicate ids, orphan parts, roles, voice ranges, tie balance, measure sums, round-trip
- [x] Golden set v0: 10 synthetic SATB pieces with agent-authored expected sol-fa (PENDING HUMAN REVIEW, manifest records this)

## M3 - Full engine (DONE)

- [x] Harmonic and melodic minor: la-based raised 6th/7th via the A.2 raise table (`fi`/`si`); doh-based raised 6th/7th named as the parallel-major scale tones (`la`/`ti`, D12); descending melodic = natural minor, automatic
- [x] Q3 closed with the owner (A.2 names, no overrides) — see DECISIONS D12, OPEN_QUESTIONS Q3
- [x] Bugfix D13: `minor_tonic_of_fifths` recomputes the accidental (Eb major -> C minor, not Cb)
- [x] Repeats & endings: `<barline>` repeat directions and `<ending>` volta numbers imported; renderers annotate `|:`, `:|`, `[n]`
- [x] Time-signature changes mid-score annotated (`metre changes:` header); compound meters use dotted-quarter beats (6/8 -> two beats per bar)
- [x] Lyrics alignment: syllabic hyphenation (`Glo-`, `-ry-`) and melisma `<extend/>` continuation (`_`) rendered under each voice; `--no-lyrics` opt-out
- [x] HTML renderer (`render/html.py`): full Part 4.5 layout, measure-aligned systems of 4 bars, repeat/ending/metre/key-change annotations, HTML-escaped; `solfa-cli ... --format html`
- [x] Independent recomputation verifier (`verification/recompute.py`): re-derives every syllable from explicit scale-interval tables and diffs against the conversion (`E_RECOMPUTE_*` findings); wired into CLI
- [x] All engine tests pass; every unsupported case yields an explicit finding (double accidental -> `E_DOUBLE_ACCIDENTAL` error)

## M4 - Golden benchmark evaluation (DONE)

- [x] Golden set grown to 30 reviewed pieces (g01-g30; expected outputs hand-derived from the Appendix A/B convention tables): flat/sharp keys (Bb, Eb, D major), 3/4 and 9/8 meters, dotted rhythms, la-based minor chromatics (D minor, A minor, E minor), doh-based natural/melodic/harmonic minor (D, C minor; raised 6th/7th = `la`/`ti` per D12), raised+lowered chromatic tables, lyrics (hyphenation and melisma `<extend/>`), mid-score metre change, repeats with first/second endings, modulations to F and Eb (`d = f`, `d = m`)
- [x] Expected outputs now include the `metre:`/`metre changes:` header and lyric rows for every piece (renderer output since M3)
- [x] Per-piece convention profile recorded in `golden/manifest.json` (`curwen_la_minor_v1` or `movable_do_doh_minor_v1`)
- [x] `scripts/evaluate_solfa.py`: runs import -> convert -> render over the whole golden set, reports pass rate + coverage metrics (measures, modes, profiles, distinct feature labels); exits non-zero on any mismatch or a set below the 30-piece target
- [x] CI gate: "Golden benchmark (M4 evaluate_solfa)" step in `.github/workflows/ci.yml`

## M5 - API, persistence, queue, storage (DONE)

- [x] FastAPI app, environment configuration, error envelope, request IDs, liveness/readiness
- [x] SQLAlchemy entities and initial Alembic migration (users, projects, uploads, jobs, revisions)
- [x] Private local/S3-compatible storage, upload size/content validation and project deletion
- [x] Celery + Redis worker for MusicXML conversion, deterministic verification, retry handling
- [x] Bearer-token authentication, project ownership checks, pagination, Redis upload/processing rate limit
- [x] MusicXML project/upload/process/job/revision/interpretation API and OpenAPI docs
- [x] Focused API checks for cross-user access denial and no-duplicate revisions (isolated SQLite/local storage)
- [x] Pitch correction endpoint creates immutable parent-linked revisions and reconverts without re-import
- [x] Verification endpoint independently reruns structure, round-trip, and recomputation checks
- [x] JSON/CSV/HTML export; PDF explicitly returns 501 until implemented
- [x] Automated retention cleanup (30 days after last access), scheduled daily by Celery Beat
- [x] Run integration gates against Postgres, Redis, and MinIO; exercise Redis rate limits and service recovery (2026-10-14)
- Live integration: migrations 0001/0002 applied to an isolated disposable Postgres database; `/health` and `/ready` passed; MinIO upload/download matched byte-for-byte; Celery processed an API-created job and persisted revision 1; Redis rate limiting returned 429 at the configured threshold.
- Recovery integration: stopping Redis made readiness and upload fail closed, then both recovered; stopping Postgres made readiness return 503 with database false, then readiness and project reads recovered. Temporary database, user, project, rate-limit state, and uploaded objects were removed; Compose configuration and existing database volume were preserved.

## Product direction (owner-approved 2026-10-14)

Owner clarification of scope: **the app converts staff notation - mostly in PDF
format - to tonic sol-fa, and optionally tonic sol-fa (also supplied as PDF)
back to staff notation. Nothing is generated from scratch.** M5 (API/
  persistence/queue/storage) resumed on 2026-10-14 to complete its routes,
  retention work, and live service integration gates (closed above).

Approved phase sequence:

- [x] **Phase 1 - close out current compound-meter/golden work:** fix g31
  fixture (it had 4 quarters in one 2/4 bar; now two valid measures),
  regenerate g09/g18/g31 expected sol-fa via the test's ASCII pipeline, sync
  `build_golden_fixtures.py` (g09 rows fixed, g18 entry restored),
  reconstruct the three importer tests lost in a file-encoding incident
  (senza misura / additive / composite time), remove debug scratch files,
  re-run all gates (62 tests / benchmark 31/31 / ruff / mypy / boundary - all
  green), scoped commits (M5 WIP separately).
- [x] **Phase 2 - OMR spike (DONE, no-cost scope):** Audiveris ran on all 9
  notation pages across the 3 staff PDFs. Its `.mxl` output exposed a
  container-handling bug (fixed with a regression test) and quality problems
  in the current sol-fa pipeline (see `docs/OMR_SPIKE.md`). No free hosted OMR
  API conversion was confirmed; paid APIs were not used and owner PDFs were
  not uploaded. Recommendation: no-go for unattended conversion; only proceed
  with a review-first adapter. A separate piano-only reference score is still
  needed for later evaluation.
- [x] **Phase 3 - forward pipeline: PDF/image -> sol-fa (IMPLEMENTED).** New
  `packages/omr` package keeps the pure engine behind the import-boundary gate:
  PDF -> image (`pypdfium2`) -> local Audiveris -> MusicXML -> existing engine.
  Implemented: per-page PDF/raster conversion, isolated Audiveris subprocess,
  `solfa-cli convert score.pdf` integration while retaining MusicXML support,
  explicit tonic/mode `--key` override, and full engine structure/round-trip/
  recomputation findings surfaced alongside a mandatory OMR review finding.
  Real CLI integration verified with Audiveris 5.11.0 on the supplied
  one-page `W'ahwe Ahu-1(staff).pdf`: 300 DPI rendering, OMR, MusicXML import,
  sol-fa conversion, and verification completed; voice assignment and key
  findings were raised for review. `--output-dir` saves each source page image,
  MusicXML, sol-fa, and a JSON review manifest linking the artifacts and
  recording findings; it refuses overwrites. Engine tests cover 2-staff
  piano-style voice splitting, and the supplied OMR samples exercise choral
  scores, but a piano-only OMR reference remains unevaluated. The supplied
  PDFs lack reference MusicXML, so human note-accuracy evaluation remains a
  release gate; no accuracy claim is made. Automatic repair is deferred until
  that set exists.
- [ ] **Phase 4 - reverse: tonic sol-fa PDF -> staff.** Extract sol-fa text
  from the PDF (text extraction / OCR - easier than notation OMR), parse our
  sol-fa format, write MusicXML (new writer; engine is read-only today),
  render staff SVG/PDF (verovio or LilyPond). Also enables synthetic-PDF
  round-trip fixtures for Phase 3 regression tests.
- [ ] **Phase 5 - minimal local UI:** single-page local upload -> sol-fa
  result; no DB, no auth, no queue (not M5).

Explicitly deferred: M7 MIDI, M9 AI review, packaging. M5 was resumed on
2026-10-14 and completed with the live-service integration gates.
Out of scope entirely: music generation from scratch.

Risks: OMR accuracy on scanned sheets (de-risked by the Phase 2 spike);
engine assumes 4 SATB voices - the Phase 3 tolerance adapter must generalize
for 2-staff piano/choral input.
