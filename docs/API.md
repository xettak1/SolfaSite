# SolfaSite API (M5)

Run the API from `services/api` with `uv run uvicorn app.main:app --reload --port 8000`.
Run the worker from the repository root with `uv run celery -A workers.tasks:celery_app worker -l info`.
Apply the PostgreSQL schema using `uv run alembic upgrade head`. Local development
defaults to SQLite and local private file storage; configure `.env` to use the
Compose PostgreSQL, Redis, and MinIO services.

All JSON responses include a `request_id` field and `X-Request-ID` header. Errors
use `{"error":{"code":"...","message":"...","details":{},"request_id":"..."}}`.
Pass an `Authorization: Bearer <token>` header to all project/job routes.

## Authentication and supported routes

| Method | Path | Purpose |
|---|---|---|
| GET | `/health` | Liveness |
| GET | `/ready` | Database, queue, and storage readiness |
| POST | `/api/v1/auth/register` | Create account and return bearer token (password minimum 12 characters) |
| POST | `/api/v1/auth/token` | Sign in and receive bearer token |
| POST | `/api/v1/projects` | Create owned project |
| GET | `/api/v1/projects?limit=50&offset=0` | Paginated list of owned projects |
| GET | `/api/v1/projects/{project_id}` | Project details |
| DELETE | `/api/v1/projects/{project_id}` | Delete project and stored source files |
| POST | `/api/v1/projects/{project_id}/uploads` | Upload valid `.xml`, `.musicxml`, or `.mxl` (25 MB default) |
| POST | `/api/v1/projects/{project_id}/process` | Queue conversion; request has `file_id`, optional `tonic`/`mode`, and `solfa_profile` |
| GET | `/api/v1/jobs/{job_id}` | Read status/stage/progress |
| GET | `/api/v1/projects/{project_id}/revisions/{revision_number}` | Read immutable result revision |
| GET | `/api/v1/projects/{project_id}/solfa` | Read latest revision |
| POST | `/api/v1/projects/{project_id}/interpretation` | Queue reconversion with confirmed key/profile from stored source |
| POST | `/api/v1/projects/{project_id}/corrections` | Apply pitch edits as a new revision linked to its parent |
| POST | `/api/v1/projects/{project_id}/verify` | Independently recompute conversion, round-trip, and structure checks |
| POST | `/api/v1/projects/{project_id}/exports` | Download JSON, CSV, or HTML (`{"format":"json"}`); PDF returns 501 |

Repeated identical process/interpretation requests share an idempotency key.
Corrections create immutable child revisions and retain the original upload.
Upload and processing
requests share the configured Redis per-account hourly limit
(`RATE_LIMIT_UPLOADS_PER_HOUR`, 20 by default).

FastAPI's OpenAPI schema is served at `/openapi.json` and Swagger UI at `/docs`.

## M5 status

The API also supports pitch corrections, deterministic verification, JSON/CSV/
HTML exports, and the daily `solfasite.cleanup_expired_projects` Celery Beat task.
Projects untouched for `RETENTION_DAYS` (30 by default) are deleted with their
stored files. PDF export is not implemented. Postgres/Redis/MinIO integration
gates still need a running Compose stack. Production deployment still needs
operational review, secret management, and backups.
