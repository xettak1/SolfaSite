# SolfaSite / satb-solfa

Accepts SATB staff notation (MusicXML first) and converts it to **movable-do
tonic sol-fa**, laid out for Soprano / Alto / Tenor / Bass, with a deterministic
conversion engine and verification layer. Follows `AGENTS.md`-style ground
rules: deterministic first, AI last; every module tested; fail loudly; never
claim unmeasured accuracy.

## Status: Milestones M1-M2 complete (engine MVP)

MusicXML -> typed score model -> movable-do sol-fa -> verification -> SATB
text layout + CLI. No API, frontend, MIDI, OMR or AI yet (M5+). See
`docs/IMPLEMENTATION_PLAN.md`.

## Quick start (Ubuntu/macOS/WSL; Windows uses the same POSIX commands in bash)

```bash
# Prereqs: Python >=3.11 <3.13, uv (pip install uv), Git.
uv sync                                              # install engine + dev tooling
uv run pytest packages/music_engine/tests -q         # 57 tests expected green
uv run solfa-cli convert golden/musicxml/g01_c_major_scale_satb.musicxml
```

Demo output (excerpt of the C-major golden piece):

```
== Golden 01 - C major scale, SATB
key: C major (user)
profile: curwen_la_minor_v1
S: d':r':m':f' | s':l':t':d''
A: s:l:t:d' | r':m':f':s'
T: m:f:s:l | t:d':r':m'
B: d,:s,,:d,:m, | d,:s,,:d,:d,
```

(Use `--marks ascii` for the plain-text `d,`/`d'` octave fallback.)

## Engine boundaries

`packages/music_engine` is pure Python: no framework, DB, OMR or AI imports.
Enforced by `scripts/check_import_boundary.py` (CI gate).

## Layout

```
packages/music_engine/    canonical models, importers, theory, solfa, render, verification, CLI
  src/music_engine/conventions/*.json   versioned sol-fa profiles (no hard-coded syllables)
golden/                   30 synthetic SATB fixtures + agent-authored expected sol-fa (pending human review)
scripts/                  build_golden_fixtures.py, check_import_boundary.py, evaluate_solfa.py
docs/                     IMPLEMENTATION_PLAN, DECISIONS, OPEN_QUESTIONS, OPERATIONS, DEPENDENCIES
services/ workers/ packages/omr/ apps/web/   scaffolded, populated in later milestones
```

## Honest limitations (M1/M2)

- MusicXML only (MIDI at M7; PDF/images/OMR at M8 - none shipped, no accuracy claims).
- Golden sol-fa expectations are agent-authored from the convention tables and
  **must be reviewed by a knowledgeable human** before any accuracy statement
  (docs/OPEN_QUESTIONS.md Q10).
- docker-compose dependencies (Postgres/Redis/MinIO) are scaffolded for M5 but not
  needed by the engine; Docker availability could not be verified in this workspace
  (docs/OPERATIONS.md).
- No auth/persistence: nothing here is safe to expose publicly yet.
