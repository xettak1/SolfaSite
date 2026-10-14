"""Celery tasks for deterministic MusicXML processing."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from celery import Task
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app.config import settings
from app.db import SessionLocal
from app.models import Job, Project, Revision, Upload
from app.queue import celery_app
from app.storage import storage
from music_engine.exceptions import MusicEngineError


@celery_app.task(bind=True, name="solfasite.process_musicxml", max_retries=3, default_retry_delay=10)
def process_musicxml(self: Task, job_id: str, options: dict[str, str | None]) -> dict[str, str | int]:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job is None:
            return {"status": "missing"}
        upload = db.get(Upload, job.upload_id)
        if upload is None:
            job.status, job.stage, job.error_code = "failed", "load", "E_UPLOAD_MISSING"
            db.commit()
            return {"status": job.status}
        job.status, job.stage, job.progress = "running", "import", 10
        db.commit()
        raw = storage.get(upload.storage_key)

        from music_engine.importers.musicxml import infer_key_context, musicxml_to_score
        from music_engine.models.score import KeyContext
        from music_engine.solfa.convert import convert_score
        from music_engine.verification.recompute import recompute_check
        from music_engine.verification.roundtrip import roundtrip_check
        from music_engine.verification.rules import run_all_checks

        score, import_findings = musicxml_to_score(raw, origin=upload.filename)
        inferred, context_findings = infer_key_context(score)
        tonic = options.get("tonic") or inferred.tonic
        mode = options.get("mode") or inferred.mode
        context = KeyContext(
            tonic=tonic,
            mode=cast(Literal["major", "minor"], mode),
            source="user" if options.get("tonic") or options.get("mode") else inferred.source,
            candidates=inferred.candidates,
        )
        profile_id = str(options.get("solfa_profile") or "curwen_la_minor_v1")
        job.stage, job.progress = "convert", 55
        db.commit()
        converted = convert_score(score, context, profile_id=profile_id)
        fifths = score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
        findings = import_findings + context_findings + converted.findings + run_all_checks(score)
        findings += roundtrip_check(score, converted, fifths, mode, profile_id)
        findings += recompute_check(score, converted, fifths, mode, profile_id)
        finding_models = {f.model_dump_json() for f in findings}
        findings_json = "[" + ",".join(sorted(finding_models)) + "]"

        existing = db.scalar(
            select(Revision).where(
                Revision.project_id == job.project_id,
                Revision.upload_id == upload.id,
                Revision.tonic == tonic,
                Revision.mode == mode,
                Revision.profile_id == profile_id,
            )
        )
        if existing is None:
            number = (
                db.scalar(select(func.max(Revision.number)).where(Revision.project_id == job.project_id)) or 0
            ) + 1
            revision = Revision(
                project_id=job.project_id,
                number=number,
                upload_id=upload.id,
                tonic=tonic,
                mode=mode,
                profile_id=profile_id,
                score_json=score.model_dump_json(),
                conversion_json=converted.model_dump_json(),
                findings_json=findings_json,
            )
            db.add(revision)
        job.status, job.stage, job.progress = "succeeded", "complete", 100
        db.commit()
        return {"status": job.status, "revision": existing.number if existing else number}
    except MusicEngineError:
        db.rollback()
        job = db.get(Job, job_id)
        if job is not None:
            job.status, job.stage, job.error_code = "failed", "processing", "E_INPUT_UNSUPPORTED"
            db.commit()
        return {"status": "failed"}
    except Exception as exc:
        db.rollback()
        job = db.get(Job, job_id)
        if job is not None:
            if self.request.retries >= self.max_retries:
                job.status, job.stage, job.error_code = "failed", "processing", "E_PROCESSING_FAILED"
            else:
                job.status, job.stage, job.error_code = "queued", "retry", "E_RETRYING"
            db.commit()
        if self.request.retries >= self.max_retries:
            raise
        raise self.retry(exc=exc) from exc
    finally:
        db.close()


@celery_app.task(name="solfasite.cleanup_expired_projects")
def cleanup_expired_projects() -> dict[str, int]:
    """Delete projects not accessed within configured retention; remove private blobs first."""
    db = SessionLocal()
    deleted = 0
    cutoff = datetime.now(UTC) - timedelta(days=settings.retention_days)
    try:
        projects = db.scalars(select(Project).where(Project.last_accessed_at < cutoff)).all()
        for project in projects:
            for key in db.scalars(select(Upload.storage_key).where(Upload.project_id == project.id)).all():
                storage.delete(key)
            db.delete(project)
            deleted += 1
        db.commit()
        return {"deleted_projects": deleted}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
