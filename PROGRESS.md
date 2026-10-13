# SolfaSite — Progress Tracker

> Living document. Update at the end of every milestone or notable change.
> Last updated: 2026-10-13

## Status at a glance

| Milestone | Status | Commit | Notes |
|---|---|---|---|
| M0 — Environment | ✅ Done | — | uv 0.13.0, pnpm 12.11.2, Docker Desktop 29.8.2 verified |
| M1 — Monorepo scaffold + score model | ✅ Done | `04cef7c` | Canonical Pydantic model, Fraction round-trips, import boundary, docs, CI |
| M2 — MusicXML import + sol-fa engine | ✅ Done | `3b77b53` | Importer, profiles, converter, renderer, CLI, verification, golden fixtures |
| M3 — FastAPI upload service | ⬜ Not started | — | Blocked on: golden fixture human review, Q3 harmonic-minor names |
| M4 — Worker + persistence (Postgres/MinIO/Redis) | ⬜ Not started | — | Compose stack now running (see below) |
| M5 — Hardening/publishing | ⬜ Not started | — | |
| M6+ — Frontend/OMR/packaging | ⬜ Not started | — | |

## Verification gates (latest run: 2026-10-13)

| Gate | Result |
|---|---|
| pytest (music_engine) | ✅ 46 passed |
| ruff | ✅ clean |
| mypy --strict | ✅ clean (23 source files) |
| Import-boundary check | ✅ OK |
| Golden fixtures | ✅ 10/10 match manifest |
| Docker Compose stack | ✅ postgres / redis / minio all `(healthy)` |

## Done so far

- **M1:** monorepo scaffold (`packages/music_engine`, `services/*`, `golden`, `docs`); canonical score model with exact `Fraction` durations, provenance, validation; `scripts/check_import_boundary.py`; IMPLEMENTATION_PLAN / DECISIONS / OPEN_QUESTIONS / OPERATIONS / DEPENDENCIES docs; GitHub Actions CI (3.11/3.12 matrix).
- **M2:** hardened MusicXML importer (defusedxml, DTD/entity rejection, 25 MB/zip-bomb caps, .mxl support, multi-voice/staff split, SATB role inference with review findings); convention profiles (`curwen_la_minor_v1` default, `movable_do_doh_minor_v1`); `convert_score` (major/minor, octave marking, key-change markers); plain-text SATB renderer; `solfa-cli`; measure-aware round-trip + bar-sum verification; 10 golden fixtures + manifest.
- **Post-M2 fixes:** restored `TonicPitch` import + `Literal` typing in `roundtrip.py`; docker-compose verified end-to-end.

## Infra state (current)

- `docker compose up -d` runs: `postgres:16` (5432), `redis:7` (6379), `bitnamilegacy/minio:latest` (9000/9001) — all healthy (see DECISIONS D11 for why the MinIO tag deviates from Appendix D).
- No secrets committed; `.env.example` placeholders only.
- CI workflow written but not yet exercised (no remote push yet).

## Open items / flags for human review

1. **Golden fixtures are agent-authored** — need human review against the plan's worked examples before M3.
2. **OPEN_QUESTIONS Q3** — harmonic-minor raised-6th/7th syllable names (`ba`/`se` clash); owner decision required.
3. **OPEN_QUESTIONS Q4** — octave-mark reference octave is provisional (doh nearest middle C).
4. **MinIO image tag** — `bitnamilegacy/minio:latest` is a stopgap (DECISIONS D11); revisit at M5.
5. **CI** — push to remote and confirm the workflow runs green.
6. **Node/pnpm workspaces** — deliberately deferred to M6.

## Change log

- **2026-10-13** — Docker verification completed: Docker Desktop started, images pulled, compose stack healthy; compose switched to `bitnamilegacy/minio:latest` + `user: root` (D11); OPERATIONS limitation removed. M1/M2 committed (`04cef7c`, `3b77b53`, `f43d3d0`). 46 tests, ruff, mypy strict, boundary check all green.