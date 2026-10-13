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

## M3+ (NOT STARTED)

M3 full engine (harmonic/melodic minor, repeats/expansion, lyrics alignment, independent recomputation),
M4 golden benchmark evaluation, M5 API/persistence/queue/storage, M6 frontend, M7 MIDI, M8 OMR,
M9 AI review, M10 production hardening.
