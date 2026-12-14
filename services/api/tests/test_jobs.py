"""A conversion always ends: done, failed with a reason, or tried again."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import workers.tasks as tasks
from celery.exceptions import Retry
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

import app.jobs as jobs
from app.db import SessionLocal
from app.limits import upload_rate_limit
from app.main import app
from app.models import Job

FIXTURE = Path(__file__).resolve().parents[3] / "golden" / "musicxml" / "g01_c_major_scale_satb.musicxml"
DATABASE_GONE = OperationalError("SELECT 1", {}, Exception("the database system is in recovery mode"))


class Score:
    """One uploaded score, and its conversion."""

    def __init__(self, client: TestClient, email: str) -> None:
        self.client = client
        made = client.post("/api/v1/auth/register", json={"email": email, "password": "correct-horse-battery"})
        self.auth = {"Authorization": f"Bearer {made.json()['access_token']}"}
        self.project = client.post("/api/v1/projects", json={"name": "Scale"}, headers=self.auth).json()["id"]
        with FIXTURE.open("rb") as stream:
            upload = client.post(
                f"/api/v1/projects/{self.project}/uploads",
                headers=self.auth,
                files={"file": (FIXTURE.name, stream, "application/xml")},
            )
        self.request = {"file_id": upload.json()["id"]}
        self.job = self.process().json()["job_id"]

    def process(self) -> Any:
        return self.client.post(f"/api/v1/projects/{self.project}/process", json=self.request, headers=self.auth)

    def status(self) -> dict[str, Any]:
        found: dict[str, Any] = self.client.get(f"/api/v1/jobs/{self.job}", headers=self.auth).json()
        return found

    def versions(self) -> int:
        return int(self.client.get(f"/api/v1/projects/{self.project}", headers=self.auth).json()["revisions"])

    def set(self, **values: Any) -> None:
        with SessionLocal() as db:
            db.execute(update(Job).where(Job.id == self.job).values(**values))
            db.commit()


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    messages: list[str] = []
    monkeypatch.setattr(tasks.process_musicxml, "apply_async", lambda args, **_: messages.append(args[0]))
    return messages


@pytest.fixture
def client(sent: list[str]) -> Iterator[TestClient]:
    app.dependency_overrides[upload_rate_limit] = lambda: None
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def fail_with(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    def convert(*_: Any, **__: Any) -> None:
        raise error

    monkeypatch.setattr(tasks, "_convert", convert)


def test_a_database_restart_in_mid_conversion_is_tried_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    score = Score(client, "restart@example.com")
    score.set(status="running", stage="recognize")
    waits: list[int] = []

    def retry(*, exc: Exception, countdown: int) -> Retry:
        waits.append(countdown)
        return Retry(exc=exc)

    def no_database() -> None:
        raise DATABASE_GONE

    with monkeypatch.context() as broken:
        fail_with(broken, DATABASE_GONE)
        broken.setattr(tasks, "SessionLocal", no_database)  # the failure can't be written down either
        broken.setattr(tasks.process_musicxml, "retry", retry)
        tasks.process_musicxml.apply(args=[score.job, score.request])
    assert waits == [tasks.RETRY_WAITS[0]]

    tasks.process_musicxml.apply(args=[score.job, score.request], throw=True)  # the database is back
    assert score.status()["status"] == "succeeded"
    assert score.versions() == 1


def test_waits_outlast_a_restart_but_not_the_silence_limit() -> None:
    assert sum(tasks.RETRY_WAITS) >= 120
    assert max(tasks.RETRY_WAITS) < jobs.RUNNING_SILENCE.total_seconds()


def test_the_last_try_ends_in_a_plain_failure(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    score = Score(client, "last@example.com")
    fail_with(monkeypatch, RuntimeError("boom"))
    tasks.process_musicxml.apply(args=[score.job, score.request], retries=len(tasks.RETRY_WAITS))
    status = score.status()
    assert (status["status"], status["error_code"]) == ("failed", "E_PROCESSING_FAILED")
    assert "try again" in status["message"]


@pytest.mark.parametrize(("state", "silence"), [("running", timedelta(minutes=6)), ("queued", timedelta(hours=3))])
def test_a_job_nobody_works_on_is_found_stopped_and_can_start_again(
    client: TestClient, sent: list[str], state: str, silence: timedelta
) -> None:
    score = Score(client, f"silent-{state}@example.com")
    score.set(status=state, updated_at=datetime.now(UTC) - silence)
    status = score.status()
    assert (status["status"], status["error_code"]) == ("failed", "E_INTERRUPTED")
    assert "Your file is safe" in status["message"]

    sent.clear()
    again = score.process().json()
    assert (again["job_id"], again["status"]) == (score.job, "queued")
    assert sent == [score.job]


def test_a_job_at_work_is_left_alone(client: TestClient) -> None:
    score = Score(client, "working@example.com")
    score.set(status="running", updated_at=datetime.now(UTC) - timedelta(minutes=4))
    assert score.status()["status"] == "running"


def test_a_long_conversion_keeps_marking_itself_alive(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    score = Score(client, "long@example.com")
    score.set(status="running", updated_at=datetime.now(UTC) - timedelta(hours=1))
    monkeypatch.setattr(jobs, "BEAT_SECONDS", 0.02)
    with jobs.kept_alive(score.job):
        threading.Event().wait(0.5)
    assert score.status()["status"] == "running"
    assert not [t for t in threading.enumerate() if t.name == f"job-{score.job}"]


def test_a_second_copy_of_the_message_changes_nothing(client: TestClient) -> None:
    score = Score(client, "copy@example.com")
    options = {**score.request, "rerun": True}
    tasks.process_musicxml.apply(args=[score.job, options], throw=True)
    tasks.process_musicxml.apply(args=[score.job, options], throw=True)
    assert score.versions() == 1


def test_a_job_that_kills_its_worker_twice_is_given_up(client: TestClient) -> None:
    score = Score(client, "deadly@example.com")
    score.set(status="running", error_code="E_INTERRUPTED")  # as the second try left it
    assert tasks._convert(score.job, score.request, redelivered=True) == {"status": "failed"}
    assert score.status()["error_code"] == "E_INTERRUPTED"


def test_a_job_whose_worker_died_once_is_converted(client: TestClient) -> None:
    score = Score(client, "unlucky@example.com")
    score.set(status="running")
    assert tasks._convert(score.job, score.request, redelivered=True)["status"] == "succeeded"
    assert score.status()["error_code"] is None


def test_changing_the_key_with_the_queue_down_says_so(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    score = Score(client, "queue-down@example.com")
    tasks.process_musicxml.apply(args=[score.job, score.request], throw=True)

    def down(**_: Any) -> None:
        raise ConnectionError("redis")

    monkeypatch.setattr(tasks.process_musicxml, "apply_async", down)
    body = {"tonic": "G", "mode": "major"}
    answer = client.post(f"/api/v1/projects/{score.project}/interpretation", json=body, headers=score.auth)
    assert answer.status_code == 503
    sent: list[str] = []
    monkeypatch.setattr(tasks.process_musicxml, "apply_async", lambda args, **_: sent.append(args[0]))
    again = client.post(f"/api/v1/projects/{score.project}/interpretation", json=body, headers=score.auth)
    assert again.json()["status"] == "queued" and len(sent) == 1
