# SolfaSite / satb-solfa

Accepts SATB staff notation (MusicXML first) and converts it to **movable-do
tonic sol-fa**, laid out for Soprano / Alto / Tenor / Bass, with a deterministic
conversion engine and verification layer. Follows `AGENTS.md`-style ground
rules: deterministic first, AI last; every module tested; fail loudly; never
claim unmeasured accuracy.

## Status: M0-M5 complete; Phase 3 forward and Phase 4 reverse pipelines implemented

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
uv run solfa-cli reverse solfa.pdf --output-dir staff-output
```

Demo output (excerpt of the C-major golden piece):

```
== Golden 01 - C major scale, SATB
key: C major (user)
profile: curwen_la_minor_v1
S: d' :r' :m' :f' | s' :l' :t' :d''
A: s :l :t :d' | r' :m' :f' :s'
T: m' :f' :s' :l' | t' :d'' :r'' :m''
B: d :s, :d :m | d :s, :d :d
```

(Use `--marks ascii` for the plain-text `d,`/`d'` octave fallback. Soprano and alto marks
count from the doh nearest middle C; tenor and bass from the bass-staff doh an octave lower.)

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
services/api/              authenticated API for MusicXML, PDF, and image uploads
workers/                   Celery conversion and local Audiveris OMR tasks
packages/omr/              PDF/image validation, preview, and Audiveris adapter
apps/web/                  build-free browser upload and review interface
```

## Honest limitations (current)

- MusicXML, PDF, and common raster image uploads are accepted by the API. PDF/image
  recognition runs through local Audiveris in a worker and requires human review;
  accuracy is not certified. Known misreadings (a stray octave clef on one
  system, notes put at the wrong moment of a bar) are corrected and reported as
  checks. The words come from the PDF's own text when it has any; on scans they
  are only as good as character recognition. MIDI is not shipped. Reverse conversion supports
  text-layer SolfaSite-style sol-fa PDFs; scanned PDFs require local Tesseract.
  The generated staff PDF is a basic vector rendering and every result carries
  a review requirement.
- Golden sol-fa expectations are agent-authored from the convention tables and
  **must be reviewed by a knowledgeable human** before any accuracy statement
  (docs/OPEN_QUESTIONS.md Q10).
- The API supports corrections, standalone verification, JSON/CSV/HTML exports,
  printable PDF sheets (tonic sol-fa, staff, or both, with the words).
  Scores stay until their owner deletes them.
- A sign-in that is not used for `SESSION_IDLE_MINUTES` (30 by default) ends, in
  the page and in the database.
- The current browser UI covers authentication, projects, PDF/image upload,
  queued conversion, and source-linked result review. Advanced correction and
  export controls remain API-only pending the generated high-fidelity templates.
- M5 Postgres/Redis/MinIO integration gates passed. Production deployment still
  needs operational review, secret management, and backups.
