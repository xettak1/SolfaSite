# SolfaSite web UI

A multi-page browser client with no build step, served by the FastAPI application at `/`.
It uses Tailwind CSS (CDN) for layout, a shared `ui.css` for components, the Inter and
JetBrains Mono fonts, and Material Symbols icons.

## Pages

| File | Purpose |
|------|---------|
| `index.html` | Sign in / create account / ask for a password reset link |
| `reset.html` | Choose a new password, opened from the emailed link |
| `library.html` | Scores: search, sort, open, delete, and review shared-score collaboration requests |
| `converter.html` | Upload a score and say whether it is staff notation or tonic sol-fa (required; nothing is guessed) |
| `processing.html` | Conversion progress; says in plain words why a sheet couldn't be read and what to do next |
| `review.html` | The sol-fa sheet: edit notes, words or details; playback, checks, export, sharing, and submit collaborator versions for owner review |
| `composer.html` | Write a song in tonic sol-fa (live staff, verses, repeats, chord hints, moving bars, dragging words, slurs typed `(d r m)` and ties), or open an uploaded score beside its sheet, or type in a sheet that couldn't be read beside its picture |
| `shared.html` | The shared library: search, preview, download, and request permission to edit another person's score |
| `settings.html` | Default sol-fa style, default tempo, account |

## Shared assets

| File | Purpose |
|------|---------|
| `shell.js` | Auth guard, API client, top bar, menus, toasts, confirm dialog, preferences, format helpers |
| `ui.css` | Buttons, cards, form fields, badges, notices, menus, dialogs, tabs and the sol-fa sheet |
| `tailwind.config.js` | Tailwind theme: brand colours and fonts |
| `harmony.js` | Chord hints for the composer: notes that make a good chord with the other voices (tests: `node --test apps/tests/harmony.test.js`) |
| `bars.js` | Bars put in, taken out, moved, copied and pasted, each keeping its key and time (tests: `node --test apps/tests/bars.test.js`) |
| `versions.js` | What differs between two versions of a song, bar by bar (tests: `node --test apps/tests/versions.test.js`) |
| `transpose.js` | Moves a song or some of its bars to another key, and finds notes outside each voice's range (tests: `node --test apps/tests/transpose.test.js`) |
| `player.js` | Score playback with the Web Audio API: voices singing ("ah", the sol-fa names, or the words) and an instrument (plain tone, piano, electric piano, organ, guitar, strings, flute, clarinet, trumpet), alone or together; the level of each voice, count-in, metronome, playing again, saving as a WAV file; a change while playing carries on from the bar reached |
| `singer.js` | The singing voice, made in the browser from formants (no recordings): reads Akan, Ewe, Ga and English spellings into sounds (tests: `node --test apps/tests/singer.test.js`) |

## Composer

- Notes are typed pulse by pulse (keys on screen too): a space goes to the next pulse, `.`
  splits a pulse in halves (`r.d`) and `;` splits off a quarter (shown as `,`, as in `-,f`),
  `'` and `,` after a note put it an octave up or down, `-` holds, and an empty pulse is a rest. The staff under the grid is
  drawn by the server (`render_staff_svg`) after each save.
- **Words**: one line per bar and verse. When a bar has fewer syllables than notes, each
  syllable goes to the first note struck in its pulse and the rest of that pulse is sung on
  it, as under a printed sol-fa sheet; with a syllable for every note, each note has its own.
  `-` joins the syllables of a word and `_` leaves a note without one (`compose.py`,
  `_sung_notes`). On the staff, drag a word onto another note of its bar: the line is
  rewritten to match (the words after it move along only when in the way). Tap a word to
  edit its line.
- **Bars**: the bar number opens a menu (add, copy, empty, delete, move left or right,
  repeats, 1st/2nd time). Alt+Shift+← / → moves the bar being written, and a bar can be
  dragged by its number. A pickup bar stays first. A new key or time can start at a bar; bars
  moved or taken out leave the others in the key and time they had.
- **Several bars**: Shift and a click on a bar number (or "Select bars from here" in its menu)
  selects bars to copy, cut, empty, delete or transpose. Copied bars can go into another song.
- **Chord hints** (`harmony.js`) appear under the keys while writing; they can be turned off.

## Playback

- Beside Play: **Singing** (none, "ah", the sol-fa names, the words) and **Instrument**
  (none, plain tone, piano, electric piano, organ, guitar, strings, flute, clarinet,
  trumpet). Both at once: the instrument plays softly under the voices.
- The sound button opens the rest: each voice Off / Soft / Normal / Loud, count in one bar,
  metronome, play again at the end, **Save as audio** (a WAV of the music as chosen) and
  Back to the usual. The choices are kept in `solfasite-prefs` (`play`) and shared by every page.
- A change while the music plays (sound, a voice's level, the voices heard, tempo, or a note
  in the composer once saved) carries on from the bar reached: `ScorePlayer.position()` and the
  `resume` option of `ScorePlayer.play`.
- Words are sung with the verse of each time through a repeat; a voice without words sings
  those of the voice above it.

## Navigation flow

```
index.html (sign in)
  → library.html (scores)
    → converter.html            (new score: the project is created on Convert)
    → converter.html?project=ID (add a file to an existing score)
      → processing.html?project=ID&job=JOB_ID (polls until done)
        → review.html?project=ID (check, correct, play, export)
settings.html (top bar)
```

## Shared-score collaboration

From a shared score, a colleague can request edit permission. The owner approves
or declines requests from the Scores page. Approved collaborators edit a separate
workspace and submit proposed versions; the shared library changes only after
the owner approves a proposal. Editing pauses while a proposal is awaiting review.

## Running

Run the full stack with `docker compose up --build -d`, as described in
`docs/OPERATIONS.md`, then open `http://localhost:8000/`. The API serves these
files directly from `apps/web` with `Cache-Control: no-cache`, so a browser checks
for a newer copy each time (an unchanged file costs a short "not modified").

Tests for the browser code: `node --test apps/tests/harmony.test.js apps/tests/singer.test.js`.

## Notes

- Preferences (`solfasite-prefs`: default sol-fa style and tempo, chord hints, and how the
  music plays) are kept in `localStorage`.
  The sign-in token is kept in `sessionStorage`.
- On the review page, click a note to edit it. Drag a box across the sheet (mouse or pen)
  to pick several notes, Shift- or Ctrl-click to add or take away one, Ctrl+A to pick every
  note and Esc to clear. Click a voice letter (S, A, T, B) at the start of a line to pick
  that voice across the line, or double-click a voice inside a bar to pick it in that bar
  (Shift adds to the selection). Several notes can be moved a scale step or an octave, given one
  length, turned into rests or removed together. Point at a bar to add a note, insert a bar
  or delete one. Every change is saved as a new version. Space plays or stops the score.
- A field marked `data-letters` shows the letters ɛ ɔ ŋ ɖ ƒ ɣ ʋ while it is being typed in
  (`watchLetters` in `shell.js`); Alt+E, O, N, D, F, G, V type them too, with Shift for capitals.
- Checks: each check that points at notes or bars has a Fix button, and bars with open
  checks carry a coloured dot by their number (red error, amber warning, blue review).
  Fix selects the notes in the editor and shows the check above it, with Previous / Next
  and Mark as checked; after a save the strip says when the check has cleared.
- The review sheet draws every bar as a fixed template of beat slots for its time
  signature: 2/4 has 2 slots, 3/4 has 3 and 4/4 has 4; 6/8 has 3 + 3 eighth slots split by `/`.
  Notes fill the slots in printed Curwen style: `:` starts a beat, `.` marks the half beat,
  `,` a quarter step and `.,` the three-quarter point. `-` holds a note and a rest is left blank.
  All voices and the words row share the slot columns. A pickup (off-beat start) fills the
  end of bar 1, and bars are numbered on the page from 1. As many bars go on a line as fit
  (4, 3 or 2).
- Words (lyrics) appear between the upper and lower voices, one row per verse in printed
  order (verse 1 is `lyric` on an event, later verses are `more_lyrics`). In four-part scores
  those rows merge the soprano, alto and tenor words (soprano first), and the bass gets rows
  of its own under it only when it sings different words. Printed sol-fa PDFs have every
  words line read too (see `packages/omr/src/solfa_omr/tonic_layout.py`).
- Chromatic notes (de, fe, ta …) are shown by their full name in bold teal.
- Repeats: the sheet shows ‖: and :‖ and "1st time" / "2nd time" over the endings, and
  playback follows them (`player.js` plays the bars in repeat order; a 1st-time ending with
  no repeat sign, as printed sol-fa sheets have, repeats at its last bar).

## Sign-in and idle pages

`shell.js` signs a page out when nobody has used it for the time the API gives
(30 minutes by default; `SESSION_IDLE_MINUTES`). Pointer, keyboard, touch and
scroll count as use in any tab, and so does playing a score. A minute before the
end it asks "Are you still there?". After signing in again the user is back on
the page they left.
