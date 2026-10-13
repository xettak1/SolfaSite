# Decisions (AGENTS.md Part 3 rule 7 - with alternatives and reasons)

## D1. Own MusicXML parser instead of music21 (M2)

- **Decision:** `packages/music_engine/importers/musicxml.py` parses with `defusedxml` directly; `music21` is NOT a dependency yet.
- **Alternatives:** (a) music21-backed importer (stack table names it as the parse layer); (b) defusedxml from day one.
- **Reason:** The score model is deliberately strict (exact Fractions, provenance, spelling); adapting music21 output would add a translation layer we would still have to test from scratch, and music21 hard to lock down for untrusted-upload security paths. The stack decision is not reversed: music21 can later back the *optional* import features (e.g. humdrum) - see OPEN_QUESTIONS. Adding music21 needs the owner's approval (ground rule 13), so we built without it. Defusedxml was explicitly permitted by the plan ("defusedxml or an equivalent hardened configuration").

## D2. Element-count cap: byte caps instead of a custom parse Target

- **Decision:** Caps = MAX_XML_BYTES 25 MB, MXL members 64, decompressed total 100 MB. No custom ElementTree target counting elements.
- **Reason:** A custom Target (defusedxml TreeBuilder shim) added rough failure paths mid-implementation; with a hard byte cap plus defusedxml's entity/DTD rejection, the practical DoS surface (billion laughs, zip bombs - both covered by tests) is bounded. Note in OPERATIONS: a deeply nested XML payload could still stress stack; revisit at M5 with a depth-capped parser.

## D3. min differentiation: degrees from spelled-letter offset, not semitones

- Per spec 6.3: degree = (note letter - doh letter) mod 7; chromatic raised/lowered chosen by `effective_alter - expected_alter(key signature)`. So in G major F# is `ti`, F-natural is `te`; in C major C# is `di`, Db is `ra`. Round-trip verification enforces the same mapping backwards.

## D4. Minor raised 6th/7th names ("ba"/"se") DROPPED from the default profile

- **Decision:** `curwen_la_minor_v1` currently defines no `minor_raise_overrides`; raised colours in minor use the standard major-context table (raised 7th -> `si`, raised 6th -> `fi`).
- **Reason:** AGENTS.md A.3's provisional names collide with the A.2 table (`se` = lowered so). The profile validator rejects duplicated chromatic names on purpose - so a single score cannot render two different pitches with the same syllable. This is exactly OPEN_QUESTIONS Q3; the owner must confirm (or provide a tradition-specific table) before M3 closes.

## D5. Mode authority: requested KeyContext governs, file mode conflicts are review findings

- If the MusicXML `<mode>` disagrees with the requested tonic/mode, the requested mode is used and finding `R_MODE_CONFLICT` (severity review) names both. Mode changes mid-piece are not supported in M2.

## D6. Voice separation heuristics (M2)

- 4 single-voice parts: roles from part-name keywords (Soprano/Alto/Tenor/Bass); if no names match and there are exactly 4 parts, roles assigned in document order with `R_VOICE_ORDER_GUESS`.
- Multi-voice/multi-staff parts are split into virtual parts `<pid>-v<n>`; on 2-staff scores staff 1 holds S (higher register) and A, staff 2 holds T and B; extra voices beyond SATB remain unassigned (`W_EXTRA_VOICE`, review).
- Every unresolved role is a review finding; never a silent guess.

## D7. Octave marks computed from the "doh nearest middle C" reference

- ref = pitch of the doh's pitch class closest to C4 (tie resolves upward, e.g. F#4 = ref 66). Unranked window = [ref, ref+12). The doh for la-based minor is the *relative major tonic* (C for A minor) so that the unmarked octave matches the worked examples (B.1, B.3). Provisional per OPEN_QUESTIONS Q4.

## D8. Rest rendering: blank cells, never `-`

- A rest holding space inside a beat renders empty cells; only *notes* build runs of `-`. A gap from missing notation renders `?` and raises `W_RENDER_GAP` review items.

## D9. Error style: loud exceptions at the score level, error findings for per-note theory gaps

- Structural un-decidable states (measure counts disagree, mid-measure key change) raise `ImportError_` immediately. Per-note theory gaps (double accidentals, colour with no name in the profile) convert with a fallback mark plus an error/review finding, so a single odd note does not discard the whole score's output. Documented deviation from "raise on everything": choosing between abort-all and flag-one is the owner's call (OPEN_QUESTIONS Q11).

## D10. ruff line-length = 120

- Importer finding messages (user-visible sentences) read better on one line; 120 keeps them within limits without `# noqa`.

## D11. Compose MinIO image: `bitnamilegacy/minio:latest` (Docker verification update)

- **Decision:** `docker-compose.yml` uses `bitnamilegacy/minio:latest` with `user: root`, not the plan's Appendix D `minio/minio`.
- **Reason:** MinIO removed its Docker Hub images in 2025 (`minio/minio` pulls fail with "pull access denied"), and anonymous pulls from `quay.io/minio/minio` returned 401 in this environment. `bitnamilegacy/minio` is the last free Bitnami build and keeps the `MINIO_ROOT_*` env contract; `user: root` is required so it can write the root-owned named volume. Dev-only stack; revisit the tag choice at M5.
- **Verification:** `docker compose up -d` brings up postgres, redis, and minio all `(healthy)` — Docker Desktop 29.8.2.
