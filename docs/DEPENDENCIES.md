# Dependencies (ground rule 13: approved and recorded)

Runtime dependencies installed for M1/M2 (verified with `uv pip list` during setup):

| Package | Version installed | License (per PyPI metadata) | Purpose | Added by |
|---|---|---|---|---|
| pydantic | 2.x | MIT | canonical score models (spec requirement) | scaffold |
| defusedxml | 0.7.x | PSF-2.0-like (Python Software Foundation) | hardened XML parse | scaffold |

Dev-only dependency groups:

| Package | Purpose |
|---|---|
| pytest / pytest-cov | test runner, coverage (M4 will enforce thresholds) |
| ruff | lint |
| mypy | strict typing gate for the engine |
| import-linter | declared in dev group; CI boundary check currently uses scripts/check_import_boundary.py |

M5 runtime dependencies (locked in `uv.lock`):

| Package | Purpose |
|---|---|
| FastAPI / Uvicorn | HTTP API and development server |
| SQLAlchemy / Alembic / psycopg | PostgreSQL persistence and migrations |
| Celery / Redis | Background task queue and rate-limit counters |
| boto3 | S3-compatible object storage, including local MinIO |
| python-multipart / email-validator | Validated multipart uploads and account email validation |

Deferred:

- `music21` - optional deep-parsing features (DECISIONS D1, OPEN_QUESTIONS 12)
- `audiveris` (AGPL, Java) / `oemer` - M8 OMR; **AGPL licensing review required before any commercial hosted use** (AGENTS.md 7.4, OPEN_QUESTIONS 8)
- `anthropic` SDK - M9, optional
- Anything ML/audio/exotic - ask first

License notes: no OMR engine or ML library is shipped in M1/M2; the Audiveris
license question is therefore still open (no obligations incurred yet).
