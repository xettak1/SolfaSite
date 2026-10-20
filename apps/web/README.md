# SolfaSite web UI

Build-free, multi-page browser client served by the FastAPI application at `/`.
Uses Tailwind CSS (CDN) with a shared `tailwind.config.js` theme and
Material Symbols icons.

## Pages

| File | Purpose |
|------|---------|
| `index.html` | Sign in / Create account (auth entry point) |
| `library.html` | Score Library — project list, stats, create/delete |
| `converter.html` | Upload & Conversion Setup — MusicXML dropzone, key/profile config, convert |
| `processing.html` | Processing Job — live progress, stage checklist, diagnostic console |
| `review.html` | Solfa Review — score paper canvas, findings inspector, pitch corrections, export |
| `settings.html` | Settings — notation, pipeline, verification, export tabs |

## Shared assets

| File | Purpose |
|------|---------|
| `shell.js` | Auth guard, API client, sidebar/header injection, format helpers |
| `tailwind.config.js` | Shared Tailwind theme (colors, spacing, typography) |

## Navigation flow

```
index.html (sign in)
  → library.html (score list)
    → converter.html?project=ID (upload + configure)
      → processing.html?project=ID&job=JOB_ID (poll until done)
        → review.html?project=ID (review + correct + export)
settings.html (preferences, accessible from sidebar)
```

## Running

Run the full stack with `docker compose up --build -d` as described in
`docs/OPERATIONS.md`. Open `http://localhost:8000/`. The API serves these
static files directly via `StaticFiles(directory="apps/web", html=True)`.

## Notes

- Web upload accepts MusicXML only (.xml, .musicxml, .mxl). PDF/OMR conversion
  exists exclusively in the companion local CLI pipeline.
- Profile and display preferences are stored in `localStorage`.
- The review page renders an authentic tonic sol-fa sheet layout with compound
  meter support (6/8 uses `d : r : m / f : s : l` format) and chromatic
  inflection colouring (de, ta, fe, se).

