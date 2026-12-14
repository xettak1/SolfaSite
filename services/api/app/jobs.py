"""Telling a conversion that is still being worked on from one that has stopped.

A worker marks its job as alive every ``BEAT_SECONDS``. When it is killed, or
loses the database for good, the marks end, and whoever next asks about the job
finds it stopped. Nobody is left waiting for a conversion that will never end.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

from sqlalchemy import update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import Job

logger = logging.getLogger("solfasite.jobs")

BEAT_SECONDS = 30.0
# Longer than a worker's waits between its tries (``workers.tasks.RETRY_WAITS``).
RUNNING_SILENCE = timedelta(minutes=5)
# A queued job may honestly wait behind others; after this long its message is lost.
QUEUED_SILENCE = timedelta(hours=2)


def end_if_stopped(db: Session, job: Job) -> None:
    """Mark a job as failed when nothing has worked on it for too long."""
    limit = {"running": RUNNING_SILENCE, "queued": QUEUED_SILENCE}.get(job.status)
    if limit is None:
        return
    now = datetime.now(UTC)
    last = job.updated_at if job.updated_at.tzinfo else job.updated_at.replace(tzinfo=UTC)
    if now - last <= limit:
        return
    # Only if it is still silent: the worker may have marked or finished it just now.
    db.execute(
        update(Job)
        .where(Job.id == job.id, Job.status == job.status, Job.updated_at == job.updated_at)
        .values(status="failed", stage="stopped", error_code="E_INTERRUPTED", updated_at=now)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.refresh(job)
    logger.warning("job %s had stopped; now %s", job.id, job.status)


@contextmanager
def kept_alive(job_id: str) -> Iterator[None]:
    """Mark the job as alive, from a thread of its own, for as long as the block runs."""
    done = threading.Event()

    def beat() -> None:
        while not done.wait(BEAT_SECONDS):
            try:
                with SessionLocal() as db:
                    alive = update(Job).where(Job.id == job_id, Job.status == "running")
                    db.execute(alive.values(updated_at=datetime.now(UTC)))
                    db.commit()
            except SQLAlchemyError as exc:
                logger.warning("job %s could not be marked as alive: %s", job_id, type(exc).__name__)

    thread = threading.Thread(target=beat, name=f"job-{job_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=5)
