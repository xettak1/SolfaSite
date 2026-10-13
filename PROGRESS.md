# SolfaSite — Progress Tracker

> Living document. Update at the end of every milestone or notable change.
> Last updated: 2026-10-13

## Status at a glance

| Milestone | Status | Commit | Notes |
|---|---|---|---|
| M0 — Environment | ✅ Done | — | uv 0.13.0, pnpm 12.11.2, Docker Desktop 29.8.2 verified |
| M1 — Monorepo scaffold + score model | ✅ Done | `04cef7c` | Canonical Pydantic model, Fraction round-trips, import boundary, docs, CI |
| M2 — MusicXML import + sol-fa engine | ✅ Done | `3b77b53` | Importer, profiles, converter, renderer, CLI, verification, golden fixtures |
| M3 — Full engine (harmonic/melodic minor, repeats, lyrics, HTML, recompute) | ✅ Done | `task-5` | Q3 answered (A.2 names, D12); D13 minor-tonic bugfix; see IMPLEMENTATION_PLAN M3 |
| M4 — Golden benchmark runner | ✅ Done | `task-6` | 30 pieces (g01–g30), `evaluate_solfa.py`, CI gating; see IMPLEMENTATION_PLAN M4 |
| M5 — API, persistence, queue, storage | ⬜ Not started | — | Compose stack now running (see below) |
| M6+ — Frontend/OMR/packaging | ⬜ Not started | — | |

## Verification gates (latest run: 2026-10-13)

| Gate | Result |
|---|---|
| pytest (music_engine) | ✅ 57 passed |
| ruff | ✅ clean |
| mypy --strict | ✅ clean (26 source files) |
| Import-boundary check | ✅ OK |
| Golden fixtures | ✅ 30/30 match manifest |
| Golden benchmark (`evaluate_solfa.py`) | ✅ 30/30 pass (100%), 67 measures, 75 feature labels, both profiles |
| Docker Compose stack | ✅ postgres / redis / minio all `(healthy)` |

## Done so far

- **M1:** monorepo scaffold (`packages/music_engine`, `services/*`, `golden`, `docs`); canonical score model with exact `Fraction` durations, provenance, validation; `scripts/check_import_boundary.py`; IMPLEMENTATION_PLAN / DECISIONS / OPEN_QUESTIONS / OPERATIONS / DEPENDENCIES docs; GitHub Actions CI (3.11/3.12 matrix).
- **M2:** hardened MusicXML importer (defusedxml, DTD/entity rejection, 25 MB/zip-bomb caps, .mxl support, multi-voice/staff split, SATB role inference with review findings); convention profiles (`curwen_la_minor_v1` default, `movable_do_doh_minor_v1`); `convert_score` (major/minor, octave marking, key-change markers); plain-text SATB renderer; `solfa-cli`; measure-aware round-trip + bar-sum verification; 10 golden fixtures + manifest.
- **Post-M2 fixes:** restored `TonicPitch` import + `Literal` typing in `roundtrip.py`; docker-compose verified end-to-end.
- **M3:** harmonic/melodic minor (la-based `fi`/`si` via A.2 raise table; doh-based raised 6th/7th = parallel-major `la`/`ti` per owner's Q3 answer, D12); D13 bugfix (`minor_tonic_of_fifths` accidental); repeats/endings import + `|:` `:|` `[n]` annotations; mid-score metre-change annotations; compound-meter dotted-quarter beats; lyrics rows with syllabic hyphenation and `<extend/>` melisma (`_`); full-layout HTML renderer (`--format html`); independent recomputation verifier wired into CLI and tests (56 tests total).
- **M4:** golden benchmark evaluation — fixture set grown from 10 to 30 pieces (g11–g30 cover flat/sharp keys, 3/4, 9/8, dotted rhythms, la-based minor chromatics in D/A/E minor, doh-based natural/melodic/harmonic minor with `la`/`ti` (D12), raised + lowered chromatic tables, lyrics hyphenation + melisma, mid-score metre change, repeats with first/second endings, modulations to F and Eb); all expected outputs regenerated to include `metre:`/`metre changes:` headers and lyric rows; per-piece profile recorded in the manifest; new `scripts/evaluate_solfa.py` runs the full pipeline over the set with pass/coverage reporting (30/30, 67 measures, 75 feature labels) and is wired as a CI gate; `test_golden.py` relevance extended to metre/lyric rows + a ≥30-piece size assertion (57 tests total).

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

- **2026-10-13 (M4)** — Golden benchmark evaluation completed: golden set grown to 30 pieces (g01–g30, feature matrix in IMPLEMENTATION_PLAN M4), expected outputs extended with metre headers and lyric rows, per-piece profiles in the manifest, `scripts/evaluate_solfa.py` benchmark runner with pass/coverage report, CI gating step added. Gates: 57 tests, ruff, mypy strict (26 files), import boundary, golden fixtures 30/30, benchmark 30/30 — all green. Committed as `task-6`.
- **2026-10-13 (M3)** — Full engine milestone completed: harmonic/melodic minor (Q3 answered by owner: A.2 names; doh-minor raised 6th/7th = parallel-major `la`/`ti`, D12), `minor_tonic_of_fifths` accidental bugfix (D13), repeats/endings/metre annotations, lyrics rows (hyphenation + melisma), full-layout HTML renderer, independent recomputation verifier, CLI `--format html` / `--no-lyrics`. Gates: 56 tests, ruff, mypy strict (25 files), import boundary, golden fixtures — all green. Committed as `task-5`.
- **2026-10-13** — Docker verification completed: Docker Desktop started, images pulled, compose stack healthy; compose switched to `bitnamilegacy/minio:latest` + `user: root` (D11); OPERATIONS limitation removed. M1/M2 committed (`04cef7c`, `3b77b53`, `f43d3d0`). 46 tests, ruff, mypy strict, boundary check all green.