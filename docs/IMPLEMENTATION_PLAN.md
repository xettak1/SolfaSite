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

## M5+ (NOT STARTED)

M5 API/persistence/queue/storage, M6 frontend, M7 MIDI, M8 OMR, M9 AI review, M10 production hardening.
