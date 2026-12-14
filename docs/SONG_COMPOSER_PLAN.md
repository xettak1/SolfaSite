# Song Composer (premium): plan

Status: sol-fa writing is built (`apps/web/composer.*`, `services/api/app/compositions.py`),
with live staff, words, repeats, playback, export and sharing. Not built: writing on the
staff, dynamics, and payment. Hosting and charging are in `HOSTING.md`.

## Goal

Let a paying user write a new song from scratch, in either tonic sol-fa or staff
notation, and always see (and hear, print and export) the other notation
generated for them as they write. A choir director who thinks in sol-fa gets a
correct staff score; a composer who writes on the staff gets a sol-fa copy for
the choir.

## What the user can do

1. Start a song: title, key (Doh = ?) or key signature, time signature, voices
   (S, A, T, B, or a subset such as SATB / SAB / unison), optional tempo.
2. Write in the notation they prefer:
   - **Sol-fa mode:** type into the same beat-slot grid the review page draws
     (`d :r .m | f :- :-`), with the keyboard: letters for notes, `'` and `,`
     for octave marks, `-` hold, space for a rest, `.`/`,` to split a beat,
     Tab/arrow keys between slots, Enter for the next bar. Chromatic names
     (de, fe, ta ...) are accepted as typed.
   - **Staff mode:** click on the staff or use the keyboard (A–G, up/down for
     octave, 1–7 for note length, `.` for a dot, `#`/`b` for accidentals),
     optionally a MIDI keyboard (Web MIDI) for pitch entry.
3. See the other notation update live beside or under the one being written,
   at every keystroke, with the same bar numbers.
4. Add words (one row per verse, hyphenated syllables), dynamics, cresc./dim.,
   fermatas, repeats with 1st/2nd-time bars, D.C./D.S./Fine/Coda. All of these
   already exist in the score model and the player (this release).
5. Play it back (all voices or one), with repeats, dynamics and fermatas, at any
   tempo; loop a selection of bars while writing.
6. Check it: the existing checks run on the song (voice ranges, bar lengths,
   parallel fifths/octaves as a later addition), with the Fix flow.
7. Export: sol-fa PDF, staff PDF, combined staff + sol-fa PDF, MusicXML (opens
   in MuseScore/Sibelius/Finale), HTML; share a read-only link (later).
8. Change the key, transpose, or switch minor style (doh- or lah-based) at any
   time; both notations follow.

## How it fits the existing system

The key design rule: **one score, two views.** The song is stored as the same
`NormalizedScore` the converter already produces. Neither notation is the
"source"; both are drawn from the score, so they can never drift apart.

| Piece | Today | Composer work |
|---|---|---|
| Score model | `NormalizedScore` with lyrics (verses), markings, repeats | none, or small additions (tempo marking, slurs, chord symbols later) |
| Sol-fa from score | `convert_score` + renderers | reuse as is |
| Staff from score | staff PDF renderer (server) | add an in-browser staff view (see below) |
| Sol-fa text to score | `parse_solfa_text` (typed sol-fa dialog) | reuse for paste-in and for the sol-fa grid's bar-by-bar parsing |
| Editing | `POST /projects/{id}/edits` with update/add/delete note, insert/delete bar; versions kept | add ops: set lyric, add/remove marking, set repeat/ending, set key/time from a bar, set tempo |
| Playback | `player.js` (repeats, D.C., dynamics, fermatas) | add loop-a-selection and a count-in |
| Checks | verification + Fix flow on the review page | reuse; add style checks later |
| Export | sol-fa PDF/HTML/CSV/JSON, staff PDF, combined PDF, MusicXML | reuse |

### In-browser staff view

The review page draws sol-fa in HTML; staff is only drawn server-side as PDF.
For live staff while typing, two options:

- **A. Render MusicXML with OpenSheetMusicDisplay (OSMD)** in the browser:
  mature, handles beams/ties/lyrics/dynamics, MIT licence; we already export
  MusicXML. Click-to-edit needs mapping OSMD's graphical notes back to our
  event ids (feasible through its cursor and note objects).
- **B. Draw with VexFlow directly** from the score JSON: full control over
  click targets and selection, more layout work (beaming, spacing, systems).

Recommendation: **A for the first release** (fastest path to a correct staff
view), with our own selection layer on top; revisit B if editing on the staff
feels limited. Either is loaded from a pinned CDN version, so the build stays
free of a bundler.

### Editing model

- The browser keeps the working score and applies edits locally for instant
  feedback, then sends the same edit ops to the server in small batches
  (debounced, e.g. every 2 s or on bar change). The server validates with the
  existing `apply_edits` and stores a new revision.
- To avoid hundreds of versions while typing, a composition keeps one
  **draft revision** that is updated in place, and the user saves named
  versions ("Save version") explicitly. Uploaded conversions keep the current
  one-version-per-edit behaviour.
- Undo/redo is local (a stack of applied ops with their inverses).

### Data and API changes

- `Project.kind`: `"conversion"` (today) or `"composition"`.
- `Revision.is_draft` for the in-place draft of a composition.
- `POST /compositions` → creates a project with an empty score from
  {title, key, mode, time signature, voices, bars} and returns it.
- New edit ops: `set_lyric`, `add_marking` / `remove_marking`,
  `set_repeat` (start/end/ending number), `set_key`, `set_time`, `set_tempo`.
- `PUT /projects/{id}/draft` (batched edit ops against the draft).
- Entitlements: `User.plan` (`free` / `premium`) plus a `subscriptions`
  table (provider, provider customer/subscription id, status, renews_at).

### Premium gating

- Free: the converter as today (uploads, review, edits, exports), perhaps
  with a monthly upload allowance.
- Premium: the composer, unlimited compositions, plus suggested extras:
  higher upload limits, combined PDF export without watermark, shared links.
- Enforced on the server (`/compositions`, `/draft` and premium exports check
  the plan); the browser only hides or labels what the plan does not include.
- Payments: a provider that takes Ghana cedis and mobile money, e.g.
  **Paystack** (cards + MoMo), with Stripe as an option for cards abroad.
  Webhooks update `subscriptions`; no card data touches our servers.

## Milestones

| # | Milestone | Contents | Rough size |
|---|---|---|---|
| C1 | Blank song + sol-fa writing | `/compositions`, composer page with the sol-fa grid editor (keyboard entry, holds, rests, beat splits, octave marks, chromatic names), live sol-fa render, playback, draft saving, undo/redo | 2–3 weeks |
| C2 | Live staff view | OSMD staff view beside the sol-fa grid, kept in sync; click a staff note to select the same event; key/time/transpose | 2 weeks |
| C3 | Staff writing | note entry on the staff (mouse + keyboard), accidentals, ties, dotted notes, voice switching; MIDI keyboard input | 2–3 weeks |
| C4 | Words and markings | verse rows, syllable hyphenation and melisma, dynamics, hairpins, fermata, repeats/endings, D.C./D.S./Fine/Coda editing UI | 1–2 weeks |
| C5 | Premium | plans, Paystack checkout + webhooks, server-side gating, account page billing section, receipts | 1–2 weeks |
| C6 | Polish | templates (hymn SATB, chorus SAB, unison), loop playback, print layouts, share links, onboarding tour | 1–2 weeks |

Each milestone ends with tests (engine round-trips for new edit ops, API
tests for gating and draft saving, browser tests for typing and sync) and a
demo build.

## Risks

- **Sol-fa rhythm entry is the hardest UX.** The grid must make beat
  splits obvious (`.`, `,`, `.,`) and reject impossible bars gently. Mitigate
  with the existing fixed beat templates and an on-screen helper row.
- **Staff click-editing with OSMD** may be awkward; option B (VexFlow) stays
  open.
- **Draft saving vs. versions** must not lose work: autosave with a visible
  "Saved" state, and a local backup in the browser until the server confirms.
- **Payments** add legal/tax work (receipts, refunds, VAT); choose the
  provider early.

## Decisions needed from the owner

1. Pricing and what exactly is premium (composer only, or also bigger limits
   and some exports)?
2. Payment provider: Paystack (MoMo + cards), Stripe, or both?
3. Which voice layouts to support first: SATB only, or also SAB / SA / unison
   with piano?
4. Staff view: accept OSMD (MusicXML-based) for the first release?
5. Should compositions be shareable with choir members (read-only link, maybe
   with playback) in the first release, or later?
