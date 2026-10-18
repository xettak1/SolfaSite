# Solfa OMR adapter

`solfa-omr` is the review-first forward adapter from a PDF or raster score to
tonic sol-fa. It renders PDF pages at 300 DPI with pypdfium2, runs a locally installed
Audiveris executable, and sends each returned MusicXML file through the
existing `music-engine` importer and converter.

Run it from the workspace after `uv sync`:

```text
solfa-cli convert score.pdf --key C:major
solfa-cli convert score.pdf --key C:major --output-dir review-output
```

Audiveris must be on `PATH`, or its executable can be set with
`AUDIVERIS_EXECUTABLE`. Each successful page includes a review finding because
OMR pitches, voices, and rhythms must be checked against the source. MusicXML
that the strict engine cannot import is preserved in the page result and
reported as a review finding. A page that Audiveris cannot recognize receives
its own review finding while later pages continue. Inputs are processed in a temporary workspace;
the caller receives MusicXML bytes and rendered text, not temporary paths.
`--output-dir` writes each source page image, page-level MusicXML and
text/HTML, and a JSON review manifest with findings and links to that page's
artifacts. This lets a reviewer compare each result directly with its source
page. Existing artifacts are never overwritten.

The adapter does not repair notation or merge pages. The engine has coverage
for 2-staff piano voice splitting and choral scores, but OMR accuracy on a
piano-only reference has not been measured. The supplied PDF set has no
reference MusicXML, so human note-accuracy evaluation remains a release gate;
the mandatory findings are not an accuracy guarantee.
