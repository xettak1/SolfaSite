# Celery workers

From the repository root, start a worker with:

```powershell
uv run celery -A workers.tasks:celery_app worker -l info
```

M5 handles MusicXML conversion and deterministic verification. Redis is the
broker; failed processing jobs are retried up to three times.
