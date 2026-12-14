# Open questions for the product owner

Per AGENTS.md, the agent logs items here and continues with the documented default
until the owner answers.

| # | Question | Current default in code | Where it matters |
|---|---|---|---|
| 1 | Chromatic syllable set for your choirs (Appendix A.2 or another tradition?) | **Decided:** Curwen, as on the choir's printed sheets: de re fe se le / ra ma ba lo ta, naturals doh ray me fah soh lah te (`curwen_la_minor_v1` v4). `movable_do_doh_minor_v1` keeps A.2 | profile JSON tables |
| 2 | Minor-key convention: la-based or doh-based? | la-based (`curwen_la_minor_v1`) as default profile; doh-based available as second profile | profile selection per revision |
| 3 | Names for the raised 6th/7th in minor (provisional A.3 names "ba"/"se" collide with the A.2 table) | **ANSWERED (2026-10-13)**: keep A.2 names, no overrides (DECISIONS D12). La-based minor: raised 7th -> `si`, raised 6th -> `fi`. Doh-based minor: raised 6th/7th that coincide with the parallel-major scale tone are `la`/`ti` | solfa/convert.py, solfa/profiles JSON |
| 4 | Octave reference: unmarked octave = doh nearest middle C; ties resolve upward - correct for tenor/bass reading? | yes (nearest_middle_c, upward) | solfa/octave.py |
| 5 | Want `!` secondary-accent marks inside bars? which bar/beat symbols match your printed sheets? | symbols defined in profiles; `!` supported but OFF | renderer |
| 6 | Authentication required before first public beta? | not built in M1/M2; OPERATIONS.md states local MVP is NOT safe for public deployment | services/api (M5+) |
| 7 | Upload retention period | answered 2026-12-14: never deleted automatically; the owner deletes them | M5 storage layer |
| 8 | OMR licensing posture (private/open/commercial)? | Audiveris deferred to M8; no OMR code shipped | packages/omr, DEPENDENCIES.md |
| 9 | Export formats needed for the MVP? JSON/CSV/HTML only, PDF later? | none yet (M6 exports) | M6 |
| 10 | Who provides/reviews the human-checked golden sol-fa files (choirmaster/teacher)? | **CURRENT SET IS AGENT-AUTHORED**: 10 synthetic pieces verified against the convention tables, manifest records `agent-authored-pending-human-review`. Do not cite accuracy numbers until a human reviews them. | golden/ |
| 11 | When per-note theory is unsupported, abort the whole score or convert-and-flag? | convert-and-flag with error findings (D9) | solfa/convert.py |
| 12 | music21 as a supporting library: approve adding it (large dependency) for extra import formats? | not added yet (see DECISIONS D1) | pyproject deps |
