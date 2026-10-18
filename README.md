# SolfaSite / satb-solfa

Accepts SATB staff notation (MusicXML first) and converts it to **movable-do
tonic sol-fa**, laid out for Soprano / Alto / Tenor / Bass, with a deterministic
conversion engine and verification layer. Follows `AGENTS.md`-style ground
rules: deterministic first, AI last; every module tested; fail loudly; never
claim unmeasured accuracy.

## Status: M0-M5 complete; Phase 3 forward OMR pipeline in progress

MusicXML/PDF/image -> typed score model -> movable-do sol-fa -> verification ->
text/HTML output + CLI, with a 31-piece regression benchmark. PDF and image
recognition uses a local Audiveris installation and requires human review. M5
adds the authenticated API, persistence, queue, and storage. See
`docs/IMPLEMENTATION_PLAN.md` for current phase status.

## Quick start (Ubuntu/macOS/WSL; Windows uses the same POSIX commands in bash)

```bash
# Prereqs: Python >=3.11 <3.13, uv (pip install uv), Git.
uv sync                                              # install engine + dev tooling
uv run pytest packages/music_engine/tests -q         # see PROGRESS.md
uv run solfa-cli convert golden/musicxml/g01_c_major_scale_satb.musicxml
uv run solfa-cli convert score.pdf --key C:major   # requires local Audiveris
uv run solfa-cli convert score.pdf --key C:major --output-dir review-output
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
golden/                   31 synthetic SATB fixtures + agent-authored expected sol-fa (pending human review)
scripts/                  build_golden_fixtures.py, check_import_boundary.py, evaluate_solfa.py
docs/                     IMPLEMENTATION_PLAN, DECISIONS, OPEN_QUESTIONS, OPERATIONS, DEPENDENCIES
services/api/              M5 API and persistence integration (in progress)
workers/                   Celery MusicXML conversion tasks
packages/omr/ apps/web/    later milestones
```

## Honest limitations (current)

- MusicXML only (MIDI at M7; PDF/images/OMR at M8 - none shipped, no accuracy claims).
- Golden sol-fa expectations are agent-authored from the convention tables and
  **must be reviewed by a knowledgeable human** before any accuracy statement
  (docs/OPEN_QUESTIONS.md Q10).
- API has no corrections, standalone verification, exports, or automatic retention cleanup yet.
- M5 integration gates have not been run. The service is for local/private development;
  production deployment needs operational review, secret management, and backups.
