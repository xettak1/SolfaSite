# OMR accuracy evaluation

Audiveris recognition and the sol-fa conversion pipeline are implemented, but
the repository does not contain human-verified MusicXML for the supplied PDF
samples. Therefore, no note-accuracy score can be claimed yet.

To create a repeatable local evaluation set, put each reviewed source PDF next
to its corrected MusicXML reference and copy
`datasets/omr/reference_manifest.example.json` to `reference_manifest.json`.
Add one record per score; keep the corrected reference aligned to the source's
written pitches, parts, and rhythms. Then run:

```bash
uv run python scripts/evaluate_omr.py datasets/omr/reference_manifest.json \
  --output datasets/omr/accuracy-report.json
```

The runner invokes the configured local Audiveris executable and reports pitch
accuracy after sequence alignment, reference-note recall, exact pitch/onset/
duration event accuracy, and missed/extra notes overall and by inferred SATB
role. Keep this set disjoint from synthetic MusicXML golden fixtures. Add
multiple scans per supported notation style before using aggregate scores as a
release gate; separately inspect role labels, key/mode inference, lyrics, and
uncertain findings against the page images. The metrics do not assess engraving
quality or lyric OCR.
