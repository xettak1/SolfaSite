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

## In the browser

Run the stack (`docker compose up --build -d`, see `docs/OPERATIONS.md`) and open
`http://localhost:8000/`. Signed-in users can:

- **Convert** a MusicXML file, PDF or picture of staff notation into tonic sol-fa, or a
  sol-fa sheet into staff notation, then check and correct it note by note (every change
  is a new version) and export printable PDFs, MusicXML, JSON, CSV or HTML.
- **Compose** in tonic sol-fa: type notes pulse by pulse (`d :r :d.r :m`), with the staff
  drawn live underneath, several verses of words, repeats and 1st/2nd-time bars, and
  **chord hints** that suggest notes making a good chord with the other voices.
  Bars can be moved by their menu, by Alt+Shift+←/→, or by dragging their number.
- **Place words** the way a sol-fa sheet does: one syllable under each pulse (a pulse
  such as `r.d` is sung on one syllable) unless there is a syllable for every note;
  a word on the staff can be dragged onto another note, and `_` leaves a note without one.
- **Type Ghanaian letters** (ɛ ɔ ŋ ɖ ƒ ɣ ʋ) from keys shown under any text field, or
  with Alt+E, O, N, D, F, G, V; they print correctly in the PDFs.
- **Listen**: next to Play, choose the **singing** (none, "ah", the sol-fa names, or the
  words) and the **instrument** (plain tone, piano, electric piano, organ, guitar,
  strings, flute, clarinet, trumpet), alone or together. The sound menu sets each
  voice's level (a practice track: your part loud, the others soft), count-in,
  metronome and playing again, and saves the music as a WAV file. A change while the
  music plays carries on from the bar it has reached. All sound is made in the browser.
- **Share** scores in a shared library, and set a default sol-fa style and tempo.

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
packages/omr/              PDF/image validation, Audiveris adapter, composer (compose.py), sheet PDF/SVG drawing
apps/web/                  build-free browser app (see apps/web/README.md)
apps/tests/                node tests for the browser's chord hints and singing voice
```

## Honest limitations (current)

- MusicXML, PDF, and common raster image uploads are accepted by the API. PDF/image
  recognition runs through local Audiveris in a worker and requires human review;
  accuracy is not certified. Known misreadings (a stray octave clef on one
  system, notes put at the wrong moment of a bar) are corrected and reported as
  checks. The words come from the PDF's own text when it has any; on scans they
  are only as good as character recognition. MIDI is not shipped.
- Printed four-voice tonic sol-fa is read from scans and photos too
  (`packages/omr/src/solfa_omr/scan/`, a small network of our own that needs no
  graphics card). Notes, octaves, rhythm, slurs (the line under the notes) and the
  key line (`Doh = F`, `Key G`) are read; the words, the title, key changes and `D.C.` are not, and only
  the first tune on a page is taken. Bars it is unsure of are listed for checking.
  Handwriting is not covered.
- Reverse conversion supports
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
- The singing voices and instruments are made by the computer in the browser (no
  recordings). The voice is a formant synthesiser: every note comes out equally loud in
  any key and vowels stay clear on high notes, but it is still a synthetic voice, not a
  recorded choir, and English spelling is read only roughly. Words can be dragged on the composer's staff, not yet on the staff
  of a converted score.
- The page styling (Tailwind), fonts and icons are loaded from CDNs: on a slow or no
  connection the icons show as words such as `play_arrow`.
- M5 Postgres/Redis/MinIO integration gates passed. Production deployment still
  needs operational review, secret management, and backups.
