# OMR/OCR Reliability Plan

## Objective

Build a local-first pipeline that reads both **music notation symbols** and
**lyrics**, preserves their alignment, and is honest about uncertainty. “Very
reliable” must be demonstrated against human-corrected references; a successful
Audiveris run, valid MusicXML, or a clean parser is not evidence of note-level
accuracy.

The product must never silently turn a doubtful transcription into sol-fa. It
should either produce a result whose measured risk is within an agreed limit,
or identify exactly what a reviewer needs to inspect.

## What the current evidence says

`docs/OMR_SPIKE.md` reports that Audiveris 5.11.0 exported MusicXML for all 9
notation pages in the supplied 3 staff PDFs. But the output has not been
compared with reference MusicXML. Four `staff 1.pdf` pages had 7–10 measure
grid errors each, and the sol-fa recomputation check found mismatches on 8 of
9 pages. The available set also has no 2-staff piano-only example. These are
useful failure signals, not an accuracy benchmark.

The current CLI runs Audiveris once for each rendered page. That is a likely
source of avoidable startup cost on multi-page documents, and should be
measured against Audiveris book/PDF batch processing before replacing it.

Lyrics add a second task beyond text recognition: the OCR syllables must be
matched to the right voice, notes, melismas, and hyphenation. Research on
aligned music-and-lyrics transcription treats notation, text, and alignment
as separate metrics; it also finds that independent OMR/OCR plus heuristic
alignment can transcribe the components yet fail the alignment task. See the
[AMNLT paper](https://arxiv.org/abs/2412.04217) and its
[published version](https://www.sciencedirect.com/science/article/pii/S003132032500754X).

## Recommended architecture

Keep the deterministic music engine. Improve and evaluate the image-to-score
front end as a sequence of observable stages, with page/system coordinates
carried through the pipeline:

```text
PDF/image
  -> input quality and page-type analysis
  -> deskew / orientation / scale normalization
  -> page, system, staff, part, and text-region layout
  -> notation recognition ---------------------+
  -> lyric OCR and text-region geometry -------+-> note/lyric alignment
  -> MusicXML + source geometry + confidence/review metadata
  -> strict importer and musical consistency checks
  -> sol-fa conversion
  -> source-linked review or measured auto-accept gate
```

Do not try to solve notation symbols and lyrics with one generic OCR pass.
Notation has a constrained musical grammar and geometry; lyrics are ordinary
text, but their meaning depends on spatial and musical alignment.

### 1. Input quality and layout

- Accept PDF and raster inputs locally first. Preserve the original file and
  page number. Compute a stable input hash for repeatable evaluation and cache
  keys.
- Classify pages as music, lyrics-only, cover/title, blank, or mixed. Keep
  non-music pages in the report, but do not run them blindly through notation
  recognition or count them as failed score pages.
- Estimate skew, orientation, blur, contrast, staff-line spacing, and clipping.
  Apply only reversible, logged normalization. Keep original coordinates and
  a transform back from normalized pixels.
- Render at an adaptive scale based on detected staff spacing and recognizer
  requirements. Keep 300 DPI as the current baseline, not a universal optimum;
  compare quality and runtime at lower/higher scales on the same held-out set.
  Avoid unnecessary upscaling of already sharp vector PDFs.
- Segment page -> system -> staff/part/text regions while preserving group
  relationships (e.g. grand staff braces, choir parts, lyrics below each
  staff). Attach bounding boxes and source coordinates wherever available.
- Add explicit guards for page count, pixel count, malformed inputs, timeouts,
  and memory use. A page-quality failure should become a review result with a
  reason, not an empty or fabricated score.

### 2. Notation symbols

- Keep Audiveris as the baseline because it is installed and has already run on
  the samples. Its documented processing stages include staff/layout, clefs,
  key/time signatures, noteheads, stems/beams, measures/chords, and a text OCR
  stage. Export remains MusicXML, which fits the current importer. See the
  [Audiveris CLI stages and export documentation](https://github.com/Audiveris/audiveris/wiki/CLI-Arguments/8ff760079ef26b36e32def16930341791282da00).
- Before adding a custom note recognizer, benchmark the current Audiveris
  version and settings with reference scores. Tune scan scale and page/layout
  handling first; these are cheaper and easier to diagnose than training a
  model.
- Run a second, independently developed local recognizer as a challenger,
  not an assumed replacement. HOMR is a candidate: its current upstream
  describes image/PDF-to-MusicXML conversion and a transformer-based path; it
  must be tested on this project's choral, grand-staff, and print-quality
  distribution before adoption. See the
  [HOMR source repository](https://github.com/liebharc/homr). Check its current
  license and dependencies before shipping it; the existing OMR spike records
  AGPL licensing as a consideration.
- Normalize successful engine outputs into the same event representation,
  then compare event sequences by staff/system/measure. Use agreement as one
  risk feature, never as proof: recognizers can share failure modes. If they
  disagree, show the affected region and require review; do not majority-vote
  pitches or durations into a score.
- Preserve symbol-specific evidence: clef, key/time signature, notehead
  position, accidental, duration, rest, tie, beam, voice/staff assignment,
  barline, repeat, lyric marker, and source coordinates. Unsupported notation
  must be flagged. For missing key mode, use the owner's rule: sharps default
  to major, flats to minor; a no-accidental signature remains ambiguous.
- Run deterministic musical checks after import: measure duration/grid,
  voice range, tie balance, duplicate/missing events, key/accidental state,
  and independent sol-fa recomputation. These checks catch contradictions;
  they do not prove the image was read correctly.
- For two-staff scores, classify simultaneous higher/lower notes by staff
  register (treble S/A, bass T/B), and review the inferred assignment. Singleton
  notes use a threshold learned from paired notes when available.

### 3. Lyrics OCR and alignment

- Use Audiveris' text stage as a baseline, then compare it to OCR on isolated
  lyric-line crops. Audiveris documents Tesseract as its text-recognition
  component; its Windows installer does not include language packs by
  default, so check and explicitly configure installed OCR languages. See
  [Audiveris dependencies](https://github.com/Audiveris/audiveris/wiki/Dependencies)
  and [language installation](https://github.com/Audiveris/audiveris/blob/master/docs/_pages/tutorials/install/binaries.md).
- Evaluate a standalone OCR baseline on lyric crops, retaining word/character
  boxes and confidence. Tesseract can emit TSV with word boxes/confidences or
  hOCR with bounding boxes; see its
  [official output documentation](https://github.com/tesseract-ocr/tesseract/blob/main/doc/tesseract.1.asc).
  Compare engines on actual score crops and required languages before choosing
  a default. OCR confidence is a feature to calibrate, not a probability to
  trust without validation.
- Make lyric language an explicit input when known. Never autocorrect local,
  liturgical, transliterated, or unfamiliar words into a more common language.
  Keep the OCR's raw text, normalized display text, and any user edit separate.
- Align each text line to a specific staff/voice first, then align words and
  syllables to note events using horizontal geometry and music-aware rules.
  Represent one syllable spanning multiple notes, melismas, hyphenated
  syllables, rests, and lyric extenders explicitly. Do not assume one word or
  one syllable equals one note.
- Persist, per lyric token, raw OCR text, normalized text, language/model
  version, bounding box, confidence if available, staff/voice assignment,
  associated event IDs, and alignment status. A low-confidence word or
  uncertain melisma must be reviewable without discarding the note reading.
- Add lyric-only pages and lyrics beneath multiple voice parts to evaluation.
  Text recognition, staff/voice assignment, and note-to-syllable alignment
  must each have separate pass/fail metrics.

The AMNLT work formalizes the joint transcription/alignment problem and
reports that separate transcription followed by heuristic alignment can lose
the required correspondence. Its end-to-end results are promising, but its
data is Gregorian chant; it is evidence for measuring alignment separately,
not proof a model will transfer to these choir scores.

### 4. Confidence and human review

- Calibrate confidence on held-out reference data for this domain. Build a
  page/system risk score from available engine confidences, recognizer
  disagreement, input quality, layout confidence, MusicXML parse/structure
  findings, musical consistency, and lyric alignment uncertainty. Do not call
  the score a probability until calibration has been measured.
- Start in **review-all** mode. Then use three outcomes: accept, review a
  localized region, or reject/re-upload for unusable image quality. Only relax
  review for slices that independently meet agreed validation thresholds.
- Never auto-correct uncertain note/lyric content invisibly. Offer suggested
  alternatives with source crops and make the user confirm them. Preserve raw
  recognition and every correction in an immutable revision.
- Review UI should show the original page, recognized notation/structured
  notes, sol-fa, and lyrics together. Selecting a finding/event should
  highlight its source crop and corresponding part/measure/lyric. The Phase 3
  source-image and JSON review artifacts are the first step; they do not yet
  carry full event bounding boxes or lyric confidence.
- Capture reviewer corrections only with clear consent and record who/when,
  source version, model version, and corrected fields. Use corrections for
  evaluation/training only under an explicit retention and data-use policy.

## Evaluation data: the critical dependency

The current PDFs have no reference MusicXML, so no trustworthy note or lyric
accuracy score can be computed yet. Build a versioned private benchmark before
tuning thresholds or training a model:

1. Obtain permission to use the supplied scores as private evaluation data.
   Do not upload them to hosted services without explicit authorization.
2. Include the 9 notation pages already tested, the lyrics-only page as a
   negative/layout-classification example, plus additional representative
   pages for clean engravings, low-resolution scans, skew/photo capture,
   choral multi-part layouts, SATB, 2-staff piano, key changes, accidentals,
   tuplets/dots, ties, repeats/endings, and each lyric language/script.
3. Have a knowledgeable annotator create complete reference MusicXML and a
   separately verified lyric transcript aligned to event IDs. Double-annotate
   a subset and adjudicate disagreements so the reference itself is checked.
4. Split train/tuning/test by **work or publication**, never random page, to
   avoid near-duplicate systems leaking across splits. Keep the test split
   fixed and do not tune on it.
5. Version the images, references, license/consent, annotations, and scoring
   scripts. Record engine/model/version, settings, language packs, DPI, run
   time, memory, and output hashes for every run.

### Metrics to report separately

| Area | Metric | Why it matters |
|---|---|---|
| Layout | page/system/staff detection precision, recall, and coverage | Missing a staff can erase a voice while the rest parses normally. |
| Notes | event error rate and exact event accuracy (step, accidental, octave, onset, duration) | Pitch-only accuracy misses rhythmic or octave errors. |
| Rhythm | exact measure/rhythm match and duration/grid error rate | Current samples show measure-grid failures. |
| Symbols | per-class precision/recall for clefs, key/time signatures, accidentals, rests, ties, beams, barlines | Identifies which notation causes failures. |
| Parts | staff/part/voice assignment accuracy and complete-part rate | Choral scores can be parsed into the wrong number of logical parts. |
| Lyrics | character error rate, word error rate, exact syllable accuracy | Measures OCR independently from music recognition. |
| Alignment | lyric-to-note alignment precision/recall/F1; exact melisma/hyphen alignment | Measures whether recognized words are attached to the correct notes/voice. |
| End-to-end | exact page score match; exact sol-fa match after confirmed key/profile | Captures the actual user outcome rather than parse success. |
| Safety | silent-error rate, review/reject rate, calibration error | A system that knows when to stop is safer than one that guesses. |
| Efficiency | p50/p95 seconds per page, peak RAM, CPU/GPU use, cold/warm startup, pages/minute | Makes speed comparisons meaningful across document sizes. |

Report both aggregate and breakdowns by scan quality, layout type, language,
score density, and page type. Do not use character/word error alone for
lyrics, or note accuracy alone for complete MusicXML.

## Efficiency plan

1. **Measure first.** Benchmark cold start, warm processing, per-page stages,
   peak memory, and full-document time on the current 9 pages. Keep the same
   machine and settings for comparisons.
2. **Batch Audiveris by document.** Audiveris CLI supports PDF/image book
   inputs and can transcribe/export a book; compare this with the current
   one-process-per-page wrapper. Use isolated output folders and verify
   page-to-output mapping so same-named pages cannot overwrite each other.
   Keep the page-isolated fallback for page-level error recovery. See
   [Audiveris CLI input, batch, and export](https://github.com/Audiveris/audiveris/wiki/CLI-Arguments/8ff760079ef26b36e32def16930341791282da00).
3. **Avoid redundant render work.** Detect text/vector PDFs and image dimensions;
   choose one input path, render only once, and reuse normalized page/system
   crops for OMR, OCR, and review. Cache only by source hash + pipeline/model
   versions + settings.
4. **Parallelize safely.** Run independent documents concurrently with a
   configurable worker cap; avoid starting many JVMs or models at once. Keep
   per-document resource limits and cancellation/timeouts at the orchestration
   layer.
5. **Profile before adding models.** OCR on lyric crops may be cheap; a second
   full-page OMR pass costs more. Run the challenger only on pages/layouts
   where the first recognizer has high risk, unless the measured quality gain
   justifies a full ensemble.
6. **Keep intermediate artifacts optional.** Store source references and
   manifests by default; retain large rendered crops/model intermediates only
   for review, debugging, or an opted-in dataset. This limits storage and
   keeps routine processing efficient.

## Phased implementation plan

### Phase A — Establish truth and diagnose

- Annotate reference MusicXML and aligned lyrics for the existing 9 score
  pages; label page types and expected part/staff layout.
- Record a baseline for Audiveris 5.11.0 on the current pipeline, including
  note/rhythm/voice/lyric errors and runtime. Inspect Audiveris OCR language
  packs currently installed; run a controlled language-pack test.
- Add a benchmark runner that compares normalized MusicXML events, lyrics,
  and alignment against the reference and emits per-page diffs plus metrics.
- Gate every subsequent change against a fixed held-out set.

### Phase B — Make the current pipeline observable and faster

- Add structured stage timings, page classification, source/page hashes,
  recognizer version/config, and persisted review artifacts.
- Benchmark per-page versus whole-document Audiveris batch operation and
  adopt it only if output mapping and failure isolation remain correct.
- Preserve page/system/event coordinates and OCR text boxes through conversion.
- Add regression fixtures for all 9 pages, the lyrics-only page, malformed
  outputs, multiple output files, repeated basenames, and engine failures.

### Phase C — Improve lyrics end to end

- Compare Audiveris lyric output to OCR on staff-linked lyric crops using the
  correct language models and TSV/hOCR boxes.
- Implement explicit text-line -> voice/staff -> syllable -> note alignment.
- Extend the normalized model/import path and JSON review manifest with raw
  lyric OCR, normalized syllables, source boxes, confidence, and alignments.
- Review translations/transliterations carefully; no automatic rewriting.
- Gate each lyric language and score layout separately.

### Phase D — Improve notation recognition selectively

- Run a local HOMR bake-off on the exact held-out benchmark and compare it to
  Audiveris by layout/quality slice, runtime, memory, license, install burden,
  and exported MusicXML compatibility.
- If no existing engine meets targets, classify error sources first. Train or
  fine-tune a specialized model only when labeled examples and legal training
  rights are sufficient. Use synthetic scores for coverage/augmentation, not
  as the sole test set.
- Combine recognizers through localized agreement/disagreement and abstention,
  not silent voting. Feed all outputs through the same strict importer and
  deterministic musical checks.

### Phase E — Human review and calibrated release gates

- Add a source-linked correction UI for symbols, voice assignment, and lyrics;
  save corrections as immutable revisions and preserve original OCR output.
- Calibrate the risk score on tuning data, lock operating thresholds, then
  evaluate once on the held-out test set. Publish exact accuracy and review
  rates by input slice.
- Begin with review-all. Permit auto-accept only for document slices that
  meet pre-agreed exactness/safety thresholds with confidence bounds and have
  no high-severity structural or alignment findings. Everything outside the
  validated slice stays review-required.
- Re-run the benchmark on each recognizer/model/language-data upgrade.

## Decisions and non-goals

- **Do now:** reference data, independent scoring, current Audiveris timing and
  language audit, output/source alignment, and page/batch processing tests.
- **Do not do yet:** train a custom deep model, add hosted OCR/OMR, or auto-fix
  notes and lyrics. The project currently lacks the annotated data needed to
  evaluate those investments. Hosted processing also needs explicit user
  authorization and a privacy/license decision.
- **Licensing:** Audiveris and the HOMR candidate have licensing obligations
  recorded in project docs; re-check exact current terms before distribution
  or commercial deployment. Tesseract's OCR components have separate license
  terms; record third-party notices for the selected packaging.
- **Quality promise:** until benchmark references and release gates exist,
  describe this as local OMR with human review, not accurate automatic
  transcription.

## Primary references

- Ríos-Vila et al., *Aligned Music Notation and Lyrics Transcription*:
  [arXiv paper](https://arxiv.org/abs/2412.04217),
  [published Pattern Recognition paper](https://www.sciencedirect.com/science/article/pii/S003132032500754X).
- Ríos-Vila et al., *Sheet Music Transformer: End-To-End Optical Music
  Recognition Beyond Monophonic Transcription*:
  [arXiv paper](https://arxiv.org/abs/2402.07596).
- Shatri and Fazekas, *Optical Music Recognition: State of the Art and Major
  Challenges*: [arXiv paper](https://arxiv.org/abs/2006.07885).
- Audiveris: [CLI arguments and processing stages](https://github.com/Audiveris/audiveris/wiki/CLI-Arguments/8ff760079ef26b36e32def16930341791282da00),
  [dependencies](https://github.com/Audiveris/audiveris/wiki/Dependencies),
  [OCR language installation](https://github.com/Audiveris/audiveris/blob/master/docs/_pages/tutorials/install/binaries.md).
- HOMR: [upstream source and implementation notes](https://github.com/liebharc/homr).
- Tesseract: [official output options, including TSV and hOCR](https://github.com/tesseract-ocr/tesseract/blob/main/doc/tesseract.1.asc).
