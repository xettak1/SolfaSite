# Operations notes

## Local commands that match this repo (AGENTS.md Part 14 rule: commands must match files)

```bash
# Install (uv workspace; Python >=3.11 <3.13)
uv sync                     # creates .venv, installs music-engine editable

# Tests (all 46 pass as of M2; see report of actual results)
uv run pytest packages/music_engine/tests -q

# Lint and type check
uv run ruff check packages/music_engine/src packages/music_engine/tests scripts
uv run mypy packages/music_engine/src scripts

# Import-boundary gate
uv run python scripts/check_import_boundary.py

# Regenerate the golden fixture files (never needed except when editing specs)
uv run python scripts/build_golden_fixtures.py

# CLI demo
uv run solfa-cli convert golden/musicxml/g01_c_major_scale_satb.musicxml
uv run solfa-cli convert golden/musicxml/g10_tenor_clef_transposition.musicxml --marks ascii
```

## Environment limitations in this workspace (recorded, per working rule 8)

- **Docker is not available in this environment**, so `docker compose up postgres redis minio`
  could NOT be verified locally. The Compose file matches Appendix D of the plan;
  verify on a machine with Docker before M5 (M1's "done when" clause lists it).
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
