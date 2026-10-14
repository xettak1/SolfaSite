# Database migrations

The first migration creates the M5 user, project, upload, job, and revision
tables. Configure `DATABASE_URL` and run `uv run alembic upgrade head` from the
repository root. Use `uv run alembic downgrade -1` to reverse the latest step.
