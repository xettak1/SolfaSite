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
| POST | `/api/v1/auth/active` | Tell the API the page is in use (keeps the session alive) |
| POST | `/api/v1/auth/logout` | End this sign-in; its token stops working |
| POST | `/api/v1/auth/forgot` | Email a link for choosing a new password; the same 202 whether or not the address has an account |
| POST | `/api/v1/auth/reset` | Set a new password with the link's `token`; 204, or 410 if the link is used or too old |
| POST | `/api/v1/projects` | Create owned project |
| GET | `/api/v1/projects?limit=50&offset=0&q=&has_revision=&sort=created` | Paginated owned projects with revision counts and total; optional name search, conversion-state filter, and `created`/`name` sort |
| GET | `/api/v1/projects/{project_id}` | Project details |
| DELETE | `/api/v1/projects/{project_id}` | Delete project and stored source files |
| POST | `/api/v1/projects/{project_id}/uploads` | Upload MusicXML, PDF, PNG, JPEG, TIFF, or BMP (25 MB default; PDFs up to 30 pages) |
| GET | `/api/v1/projects/{project_id}/uploads/{upload_id}` | Read upload metadata, including page count |
| GET | `/api/v1/projects/{project_id}/uploads/{upload_id}/source` | Read the owner-scoped original upload |
| GET | `/api/v1/projects/{project_id}/uploads/{upload_id}/preview?page=1` | Render an owner-scoped PDF page/image as PNG |
| POST | `/api/v1/projects/{project_id}/process` | Queue conversion; request has `file_id`, optional `tonic`/`mode`, and `solfa_profile` |
| GET | `/api/v1/jobs/{job_id}` | Read status/stage/progress and actionable error code/detail |
| GET | `/api/v1/projects/{project_id}/revisions/{revision_number}` | Read immutable result revision |
| GET | `/api/v1/projects/{project_id}/solfa` | Read latest revision |
| POST | `/api/v1/projects/{project_id}/interpretation` | Queue reconversion with confirmed key/profile from stored source |
| POST | `/api/v1/projects/{project_id}/corrections` | Apply pitch edits as a new revision linked to its parent |
| POST | `/api/v1/projects/{project_id}/verify` | Independently recompute conversion, round-trip, and structure checks |
| POST | `/api/v1/projects/{project_id}/exports` | Download `json`, `csv`, `html`, or a printable sheet: `solfa-pdf` (tonic sol-fa), `pdf` (staff), `combined-pdf` (both) |

Repeated identical process/interpretation requests share an idempotency key.
Corrections create immutable child revisions and retain the original upload.
Upload and processing
requests share the configured Redis per-account hourly limit
(`RATE_LIMIT_UPLOADS_PER_HOUR`, 20 by default).

FastAPI's OpenAPI schema is served at `/openapi.json` and Swagger UI at `/docs`.

## M5 status

The API also supports pitch corrections, deterministic verification, and JSON/CSV/
HTML exports.
The upload endpoint validates file signatures, PDF page bounds, image format,
and pixel limits before storing anything. The worker sends a complete PDF book
or one raster image to Audiveris, imports the resulting single MusicXML score,
and adds an `R_OMR_REVIEW` finding. PDFs exporting multiple independent scores
fail with `E_OMR_MULTIPLE_SCORES` instead of silently dropping movements.
Recognition failures include a client-readable `error_detail` in job status.
Interpreting a recognized PDF/image reuses its stored normalized score; it does
not invoke Audiveris again. Run Audiveris on the worker host and configure
`AUDIVERIS_EXECUTABLE` if it is not discoverable automatically.
Scores are never deleted automatically, only by their owner. Postgres/Redis/MinIO integration
and production deployment still require operational review, secret management,
and backups.

## Sessions

Each sign-in is a row in `user_sessions`, named by its token. A session that is
not used for `SESSION_IDLE_MINUTES` (30 by default) is refused with 401 and
removed; `solfasite.cleanup_idle_sessions` clears the rest every 15 minutes.
`TOKEN_TTL_SECONDS` (a day) is the longest any sign-in lasts. Requests a page
makes by itself, such as progress polling, carry `X-Background: 1` and do not
count as use.

`POST /projects/{id}/process` takes `"rerun": true` to read an upload again with
the current reader; the result is saved as a new version.

## Conversions that stop

A failed try is repeated after 10, 45 and 120 seconds, which outlasts a database
restart. While a worker is on a job it updates `jobs.updated_at` every 30 seconds.
A running job silent for 5 minutes, or a queued one for 2 hours, is reported as
`failed` with `E_INTERRUPTED` when its status is next read, and can be started
again. A job that takes its worker down twice is given up.

## Sign-in limits and password reset

Tries are counted in `auth_attempts` (email and address are stored hashed), so
limits hold across restarts and several API processes. Over a limit the answer is 429.

| What | Limit |
|---|---|
| Wrong passwords, one account from one address | 5 in 15 minutes |
| Wrong passwords, one account from anywhere | 20 in 15 minutes |
| Wrong passwords, one address for any account | 50 in 15 minutes |
| New accounts from one address | 20 an hour |
| Reset emails for one account | 3 an hour (further ones are silently not sent) |
| Reset requests from one address | 20 an hour |

A reset link works once, for 30 minutes, and only the newest one works. Using it
ends every sign-in of the account. Sending needs `SMTP_HOST` and `MAIL_FROM`:
without them, development writes the link to the API log and production answers 503.

## Score type, sharing and songs

- `POST /projects/{id}/process` needs `source_notation`: `staff` or `solfa` (not for
  MusicXML). Each has one reader; there is no guessing and no fallback.
- `GET /jobs/{id}` gives `error_code` and a plain `message`. Exception texts stay in the log.
- Findings carry `plain`, the text to show.
- `POST /projects/{id}/edits` also takes `set_words` (`event_id`, `verse`, `text`; a trailing
  hyphen joins the next note) and `set_details` (`title`, `composer`, `subtitle`).
- `POST /projects/{id}/share` with `has_permission: true` puts a copy in the library.
- `GET /library?q=`, `GET /library/{id}` (first 8 bars), `POST /library/{id}/export`,
  `DELETE /library/{id}` (owner only).
- `GET /library/{id}/collaboration` reads the caller's request status.
- `POST /library/{id}/edit-requests` asks the owner to approve editing.
- `POST /library/{id}/edit-requests/{request_id}/decision` lets the owner approve,
  decline, or revoke a request.
- `POST /library/{id}/workspace` opens the separate workspace for an approved
  collaborator; `POST /projects/{id}/edits` saves workspace changes as revisions.
- `POST /projects/{id}/collaboration-submissions` submits the latest workspace
  revision for owner review. It is not published until approved.
- `GET /collaboration/inbox` lists the owner's pending requests and proposed
  versions; `POST /library/{id}/versions/{version_id}/decision` approves or
  declines a proposal.
- `POST|GET|PUT /compositions`, and `POST /compositions/from-upload/{upload_id}` to type in a
  sheet that could not be read.
