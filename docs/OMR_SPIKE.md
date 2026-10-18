# Phase 2 OMR spike

Status: **decision gate complete for the no-cost scope** (2026-10-14)

## Scope and inputs

The owner supplied three staff notation PDFs under `test/`: `staff 1.pdf`
(6 pages: a cover, four music pages, and a lyrics-only page),
`W'ahwe Ahu-1(staff).pdf` (1 page), and `Yesom Nyame music(staff).pdf`
(4 pages). This gives 9 music pages. Two tonic-solfa PDFs are outside this
staff-notation OMR test. The staff scores
include multi-part/choral layouts; a 2-staff piano score is not yet represented
in the supplied sample set.

The PDFs were rendered locally to PNG at 300 dpi (the unusually large first
PDF was downscaled to 3000 px wide). The images and all OMR output are kept in
the operating system's temporary directory, outside the repository. The
original PDFs were not uploaded to a cloud service.

## Candidate services and libraries

| Candidate | Free access | Output and fit | Notes |
|---|---|---|---|
| Flat OMR API | No free conversion trial/sandbox. Capabilities lookup and draft/upload operations are free; starting conversion costs credits. Existing account plan allowances could cover use, but this has not been checked. | PDF/photo to MusicXML or MIDI; service supports multi-step recognition and review. | One credit/page. Current packs start at $9.99/30 pages. No conversion was started. |
| ScoreFlow API | API conversion requires a key and purchased credits. The consumer web service advertises 5 free credits per week at 2 pages/credit (up to 10 pages), but that is not a free API allowance. | PDF to MusicXML or MIDI. | API is EUR 0.05/credit; one API credit covers up to 5 pages. No conversion was started. |
| HOMR | Free, self-hosted open-source Python CLI (`homr[cpu]`); a public web demo also exists. | Image or PDF to MusicXML. | AGPL-3.0; README notes limitations around grand-staff semantic conversion. Demo is a hosted upload, not a documented free API; no files were sent there. |
| Audiveris | Free, self-hosted desktop/CLI. | Image/PDF to MusicXML; interactive score correction. | AGPL-3.0. Local benchmark is running below. |
| Newzik OMR API | No public free tier or price list found; contact sales. | Cloud OMR API. | Not evaluated. |

In short, no confirmed no-cost hosted OMR API was identified. ScoreFlow's free
consumer allowance may suit a manual one-off experiment, but its documented
API uses paid credits. HOMR's demo is another no-cost hosted experiment, but
would send the score pages to a third party. Neither was used.

## Local Audiveris run

Audiveris 5.11.0 was run on ten rendered pages: the nine notation pages plus
one lyrics-only page. It used its bundled Java CLI. Initial sandboxed attempts
failed because Java could not read the runtime's `java.security` file; the
approved elevated CLI launch worked. This does not upload score data.

Early structural observations from the logs and importer:

- `W'ahwe Ahu-1(staff).pdf`: Audiveris found 1 part across 5 systems in its
  layout analysis; the exported MusicXML contains 6 logical parts.
- `staff 1.pdf`, page 2 (first music page): Audiveris found 2 parts across 4
  systems.
- `staff 1.pdf`, page 6 contains lyrics only. Audiveris found no regularly
  spaced staff lines there; exclude it from the OMR score.
- All 9 music pages produced `.mxl` exports. The four `staff 1.pdf` pages
  imported as 4-7 logical parts, 10-12 measures, and each had 7-10
  `E_MEASURE_GRID_MISMATCH` errors. The four `Yesom Nyame` pages imported as
  3-6 logical parts and 15-16 measures, with no measure-grid errors. The
  `W'ahwe Ahu` page imported as 6 logical parts and 38 measures, also with no
  measure-grid errors. Pages with the same basename were exported to the same
  Audiveris output name, so `W'ahwe Ahu` was rerun into its own folder before
  inspection.
- Running each export through the current sol-fa CLI exposed additional
  deterministic errors: recomputation mismatches occur on 8 of 9 pages; the
  `staff 1.pdf` pages also fail measure-grid checks. The CLI reports many
  missing-event render gaps and voice range warnings. Thus a successful XML
  parse is not evidence that the score is correct or ready to use. Exact note
  accuracy cannot be scored without reference MusicXML.

| Input page | Imported parts | Measures | Import grid errors | Sol-fa recompute errors |
|---|---:|---:|---:|---:|
| `staff 1.pdf` p2 | 6 | 12 | 7 | 13 |
| `staff 1.pdf` p3 | 6 | 12 | 9 | 12 |
| `staff 1.pdf` p4 | 7 | 10 | 10 | 3 |
| `staff 1.pdf` p5 | 4 | 11 | 10 | 0 |
| `W'ahwe Ahu` p1 | 6 | 38 | 0 | 21 |
| `Yesom Nyame` p1 | 4 | 15 | 0 | 2 |
| `Yesom Nyame` p2 | 4 | 15 | 0 | 4 |
| `Yesom Nyame` p3 | 6 | 15 | 0 | 2 |
| `Yesom Nyame` p4 | 3 | 16 | 0 | 2 |

- Audiveris writes the standard MXL `META-INF/container.xml` wrapper. The
  importer previously tried to enforce a `<score-partwise>` root on that
  wrapper, so I fixed container parsing and added a regression test. The
  imported XML itself retains a DTD declaration; the hardened parser accepts
  the standard declaration while continuing to reject entity declarations.

The structural counts are useful smoke-test results only. A page may have no
grid error and still show many render gaps, range issues, or recomputation
errors after engine conversion. Processing took roughly one to three minutes
per page.

## Evaluation limits and next decision

The supplied PDFs do not include reference MusicXML, so note-level accuracy
cannot be scored automatically. A completed export must still be checked for
successful import into this project's strict MusicXML importer, part/staff
coverage, measure/rhythm consistency, and visual alignment against the PDF.
The current sample set also lacks an explicit 2-staff piano score.

**Decision: no-go for unattended PDF-to-sol-fa conversion with raw Audiveris
output.** A Phase 3 adapter remains reasonable if it preserves OMR findings,
requires review where the engine reports errors, and is evaluated against
human-reviewed MusicXML references. ScoreFlow's free web allowance is the
only no-cost hosted route found for a small manual comparison, but it is not
an API and would upload the owner's sheet music; it was not used. For a strict
no-cost, local path, Audiveris currently has the best tested availability but
needs correction/review. HOMR is a free local candidate with a CPU CLI, but its
grand-staff limitations make it a weaker fit for the supplied choral pages;
its model has not yet been benchmarked here. A local HOMR launch was attempted,
but dependency setup did not complete in this environment.

The no-cost Audiveris quality gate and recommendation are complete. Cloud
conversion was not run because no free hosted API tier was confirmed and the
owner had not authorized uploading the supplied PDFs or buying credits. A
reviewed piano-only sample and a second local engine benchmark remain useful
follow-up evaluations.

## References

- [Flat OMR API overview](https://flat.io/developers/docs/api/omr/)
- [Flat OMR billing](https://flat.io/developers/docs/api/omr/faq/credits)
- [Flat OMR trial/sandbox FAQ](https://flat.io/developers/docs/api/omr/faq/)
- [ScoreFlow API documentation](https://scoreflow.app/api-docs)
- [ScoreFlow terms and free tier](https://scoreflow.app/terms)
- [HOMR repository and usage](https://github.com/liebharc/homr)
- [Audiveris repository](https://github.com/Audiveris/audiveris)
- [Newzik OMR API](https://newzik.com/en/notre-api-omr)
