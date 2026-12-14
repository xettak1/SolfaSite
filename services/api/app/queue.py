"""Celery application and retry policy."""

from celery import Celery

from app.config import settings

celery_app = Celery("solfasite", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    beat_schedule={
        # Nothing here removes scores: they stay until their owner deletes them.
        "idle-session-cleanup": {
            "task": "solfasite.cleanup_idle_sessions",
            "schedule": 900.0,
        },
    },
)
