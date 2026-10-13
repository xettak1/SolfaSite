# Operations notes

## Local commands that match this repo (AGENTS.md Part 14 rule: commands must match files)

```bash
# Install (uv workspace; Python >=3.11 <3.13)
uv sync                     # creates .venv, installs music-engine editable

# Tests (all 57 pass as of M4; see report of actual results)
uv run pytest packages/music_engine/tests -q

# Lint and type check
uv run ruff check packages/music_engine/src packages/music_engine/tests scripts
uv run mypy packages/music_engine/src scripts

# Import-boundary gate
uv run python scripts/check_import_boundary.py

# Regenerate the golden fixture files (never needed except when editing specs)
uv run python scripts/build_golden_fixtures.py

# M4 golden benchmark gate: full pipeline over all 30 golden pieces + coverage report
uv run python scripts/evaluate_solfa.py

# CLI demo
uv run solfa-cli convert golden/musicxml/g01_c_major_scale_satb.musicxml
uv run solfa-cli convert golden/musicxml/g10_tenor_clef_transposition.musicxml --marks ascii
uv run solfa-cli convert golden/musicxml/g05_modulation_c_to_g.musicxml --format html   # full HTML layout (M3)
# M3 flags: --format text|html, --no-lyrics; repeat/ending/metre/lyrics annotations on by default
```

## Environment limitations in this workspace (recorded, per working rule 8)

- **Docker verified (updated 2026-10-13)**: Docker Desktop 29.8.2 runs in this
  environment and `docker compose up -d` brings up postgres (healthy),
  redis (healthy) and minio (healthy). Notes:
  - `docker.exe` was not on PATH initially; Docker Desktop had to be started.
  - `minio/minio` no longer exists on Docker Hub (MinIO removed its images in
    2025) and anonymous pulls from quay.io returned 401 here, so the Compose
    file uses `bitnamilegacy/minio:latest` (with `user: root` for the named
    volume). This deviates from the plan's Appendix D image tag — recorded in
    docs/DECISIONS.md.
- pnpm was installed via npm corepack-enabling fallback (`npm i -g pnpm`); the Node
  workspace root is not needed for M1/M2 (frontend starts at M6) and package.json
  for pnpm workspaces is deferred to M6 rather than half-scaffolded now.
- GitHub Actions CI (.github/workflows/ci.yml) is written to run lint, mypy,
  boundary check, pytest, and the golden runner on a 3.11/3.12 matrix, but there
  is no remote repository in this environment, so a green CI run is NOT claimed.
- No secrets are committed; `.env.example` contains placeholders only.

## Safety status (honest)

- The CLI/API-free MVP processes local files only; **no auth, no persistence layer**:
  the current code is *not safe for public deployment* (ground rule from Part 11).
- Security tests in place: DTD/entity rejection, zip-bomb rejection, root-element
  validation, division sanitation, mid-measure attribute change rejection.
