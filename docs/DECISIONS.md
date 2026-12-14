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

## D12. Minor raised 6th/7th names: A.2 confirmed; doh-minor raised 6th/7th = parallel-major `la`/`ti` (M3)

- **Decision:** The owner answered OPEN_QUESTIONS Q3: keep the A.2 chromatic set with **no** `minor_raise_overrides`. For **doh-based** minor, a raised 6th/7th whose pitch coincides with the parallel-major scale tone is named from the major diatonic table before any chromatic colour: C minor A natural -> `la`, B natural -> `ti` (melodic/harmonic minor reads as the parallel major scale). La-based minor keeps resolving its raised 6th/7th through the raise table (`fi`/`si`).
- **Alternatives:** (a) the provisional A.3 `ba`/`se` (rejected in D4: collision with A.2 `se`); (b) always use the raw raise-table colours for doh-minor too (rejected: would render melodic minor as `li`-`ti`, inconsistent with the same scale's `ti` and with the round-trip verifier's scale-interval reading).
- **Reason:** The melodic-minor ascent *is* the parallel major scale of the tonic, so syllables must match it; the round-trip checker and the independent recomputation verifier (M3) both derive `la`/`ti` from scale intervals, and the forward converter now agrees.

## D13. `minor_tonic_of_fifths` accidental recomputed (M3 bugfix)

- **Bug:** the relative-minor tonic inherited the relative major's alter verbatim: Eb major (fifths -3) yielded "Cb" minor instead of C minor, silently shifting the octave reference window for every doh-based minor conversion in flat keys.
- **Fix:** the tonic letter drops two letters and its alter is recomputed so the pitch class sits a minor third below the major tonic. Regression: `test_m3.py::test_doh_minor_harmonic_seventh_is_ti` exercises fifths -3 end to end (conversion + round-trip + recompute).

## D14. M5 account authentication uses signed bearer tokens

- **Decision:** accounts use email plus passwords hashed with PBKDF2-HMAC-SHA256; successful registration/login returns a signed bearer token with a configurable lifetime (24 hours by default). `SECRET_KEY` signs tokens and must be at least 32 characters when `APP_ENV=production`.
- **Alternatives:** defer auth for a local-only API, use an external identity provider, or add a JWT framework dependency.
- **Reason:** M5 requires project ownership checks. This supplies a self-contained account path without adding another runtime dependency. The local development secret is ephemeral when `SECRET_KEY` is unset, so tokens stop working after the API restarts. Production requires a stable secret and still needs a broader deployment security review.

## D15. A key signature without a mode names its major key

- **Decision:** when MusicXML omits `<mode>`, read the signature as its major key (one flat: F, two flats: B flat, two sharps: D, none: C), per the owner's instruction of 2026-12-14. That tonic is the doh. The relative minor is kept as the other candidate and the user can choose it. An explicit MusicXML mode or user-selected interpretation takes precedence.
- **Reason:** this is how singers read a signature. The relative minor has the same signature, doh and la-based letters, so only the key's name differs. Replaces the earlier rule (sharps major, flats minor).

## D5. Mode authority: requested KeyContext governs, file mode conflicts are review findings

- If the MusicXML `<mode>` disagrees with the requested tonic/mode, the requested mode is used and finding `R_MODE_CONFLICT` (severity review) names both. Mode changes mid-piece are not supported in M2.

## D6. Voice separation heuristics (M2)

- 4 single-voice parts: roles from part-name keywords (Soprano/Alto/Tenor/Bass); if no names match and there are exactly 4 parts, roles assigned in document order with `R_VOICE_ORDER_GUESS`.
- Two-staff parts are split by staff and register: the upper/lower notes on treble map to S/A, and upper/lower notes on bass map to T/B. Simultaneous notes are ranked within their onset; singleton notes use a threshold estimated from paired notes (or voice means when pairs are absent). Rests follow the nearest note in their source voice. The inference is surfaced as `R_VOICE_REGISTER_ASSIGNMENT` for review.
- Every unresolved role is a review finding; never a silent guess.

## D7. Octave marks computed from the "doh nearest middle C" reference

- ref = pitch of the doh's pitch class closest to C4 (tie resolves upward, e.g. F#4 = ref 66). Unranked window = [ref, ref+12). The doh for la-based minor is the *relative major tonic* (C for A minor) so that the unmarked octave matches the worked examples (B.1, B.3). Provisional per OPEN_QUESTIONS Q4.

## D8. Rest rendering: blank cells, never `-`

- A rest holding space inside a beat renders empty cells; only *notes* build runs of `-`. Parts sharing a staff share its beat grid: if another part on that staff has an event for a beat, an empty part cell renders as silence. A beat with no event anywhere on the staff remains `?` and raises `W_RENDER_GAP`; a recognized note with no sol-fa mapping remains `?` and raises `W_RENDER_NO_RESULT`.

## D9. Error style: loud exceptions at the score level, error findings for per-note theory gaps

- Structural un-decidable states (measure counts disagree, mid-measure key change) raise `ImportError_` immediately. Per-note theory gaps (double accidentals, colour with no name in the profile) convert with a fallback mark plus an error/review finding, so a single odd note does not discard the whole score's output. Documented deviation from "raise on everything": choosing between abort-all and flag-one is the owner's call (OPEN_QUESTIONS Q11).

## D10. ruff line-length = 120

- Importer finding messages (user-visible sentences) read better on one line; 120 keeps them within limits without `# noqa`.

## D11. Compose MinIO image: `bitnamilegacy/minio:latest` (Docker verification update)

- **Decision:** `docker-compose.yml` uses `bitnamilegacy/minio:latest` with `user: root`, not the plan's Appendix D `minio/minio`.
- **Reason:** MinIO removed its Docker Hub images in 2025 (`minio/minio` pulls fail with "pull access denied"), and anonymous pulls from `quay.io/minio/minio` returned 401 in this environment. `bitnamilegacy/minio` is the last free Bitnami build and keeps the `MINIO_ROOT_*` env contract; `user: root` is required so it can write the root-owned named volume. Dev-only stack; revisit the tag choice at M5.
- **Verification:** `docker compose up -d` brings up postgres, redis, and minio all `(healthy)` — Docker Desktop 29.8.2.
