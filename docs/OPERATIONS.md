# Operations notes

## Local commands that match this repo (AGENTS.md Part 14 rule: commands must match files)

```bash
# Install (uv workspace; Python >=3.12 <3.16; the Docker image runs 3.15)
uv sync                     # creates .venv, installs music-engine and solfa-omr editable

# Tests
uv run pytest packages/music_engine/tests -q
uv run pytest packages/omr/tests -q

# Lint and type check
uv run ruff check packages/music_engine/src packages/music_engine/tests scripts
uv run mypy packages/music_engine/src scripts
MYPYPATH=packages/music_engine/src uv run mypy services/api/app services/api/tests workers migrations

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
uv run solfa-cli convert score.pdf --key C:major  # local Audiveris; inspect review findings
# M3 flags: --format text|html, --no-lyrics; repeat/ending/metre/lyrics annotations on by default

# M5 local API (SQLite/local storage defaults)
# Run from the repo root so the API can import workers/ to queue jobs; give the
# API and worker the same absolute DATABASE_URL and STORAGE_ROOT, and set a
# SECRET_KEY so sign-ins survive an API restart. On Windows add --pool=solo to the worker.
uv run uvicorn app.main:app --app-dir services/api --reload --port 8000
uv run celery -A workers.tasks:celery_app worker -l info
uv run alembic upgrade head
uv run pytest services/api/tests -q
uv run celery -A workers.tasks:celery_app beat -l info
```

The browser app is served from the same API origin at `http://127.0.0.1:8000/`.
It includes sign-in/registration, projects, score upload, queue progress, source
previews, and review findings. Use PDF or image inputs to invoke the Audiveris
worker; MusicXML can be converted without Audiveris.

Web PDF/image conversion runs inside the Celery worker, not in the browser or
API request. Install Audiveris on the worker host and set `AUDIVERIS_EXECUTABLE`
to its executable when it is not discoverable on `PATH` (Windows also checks
`C:\Program Files\Audiveris\Audiveris.exe`). The API and worker must share the
same database, Redis queue, and upload storage. Audiveris OCR language packs
must be installed for the score's lyric language. The worker sends a whole PDF
book to Audiveris in one run; output with multiple independent scores is
rejected with a job error until multi-movement results are supported.

Apply migrations before running a database that predates web OMR:

```bash
uv run alembic upgrade head  # includes 0003_upload_media and 0004_job_error_detail
```

For the full containerized app, copy `.env.example` to `.env`, set a unique
`SECRET_KEY` (at least 32 characters when `APP_ENV=production`), and run:

```bash
docker compose up --build -d
docker compose ps
```

Compose builds one application image containing the API, Celery worker,
scheduler (ends idle sign-ins), dependencies, and Audiveris 5.11.0. It applies database
migrations before starting the API and worker. Open `http://localhost:8000/`.
The S3 backend creates its configured MinIO bucket when readiness checks find
it missing. The Compose defaults and published ports are intended for local
development; set private credentials and use a hardened deployment setup before
exposing the service.

## Environment limitations in this workspace (recorded, per working rule 8)

- **Earlier Docker status (2026-10-14)**: Docker CLI was present, but the engine
  pipe was unavailable in that workspace. The current Compose stack also builds
  and runs the app; verify it with `docker compose up --build -d`. Notes:
  - `docker.exe` was not on PATH initially; Docker Desktop had to be started.
  - `minio/minio` no longer exists on Docker Hub (MinIO removed its images in
    2025) and anonymous pulls from quay.io returned 401 here, so the Compose
    file uses `bitnamilegacy/minio:latest` (with `user: root` for the named
    volume). This deviates from the plan's Appendix D image tag — recorded in
    docs/DECISIONS.md.
- The browser client is build-free and served by FastAPI; a Node/pnpm workspace
  is not required for the current frontend.
- GitHub Actions CI (.github/workflows/ci.yml) is written to run lint, mypy,
  boundary check, pytest, and the golden runner on a 3.12/3.15 matrix, but there
  is no remote repository in this environment, so a green CI run is NOT claimed.
- No secrets are committed; `.env.example` contains placeholders only.

## Safety status (honest)

- The M5 API has bearer authentication, owner-scoped projects, persistence,
  private storage, background jobs, corrections, verification, and exports.
  Scores are never deleted automatically. Postgres/Redis/MinIO integration and production
  security review remain outstanding. Treat the service as local/private.
- Security tests in place: DTD/entity rejection, zip-bomb rejection, root-element
  validation, division sanitation, mid-measure attribute change rejection.
