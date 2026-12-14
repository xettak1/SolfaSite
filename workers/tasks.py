"""Celery tasks for deterministic MusicXML processing."""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from celery import Task
from sqlalchemy import func, select

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app.auth import end_dead_sessions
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
        job.status, job.stage, job.progress = "running", "load", 5
        job.error_code, job.error_detail = None, None
        db.commit()
        raw = storage.get(upload.storage_key)

        from music_engine.importers.musicxml import infer_key_context, musicxml_to_score
        from music_engine.models.findings import VerificationFinding
        from music_engine.models.score import KeyContext, NormalizedScore
        from music_engine.solfa.convert import convert_score
        from music_engine.verification.recompute import recompute_check
        from music_engine.verification.roundtrip import roundtrip_check
        from music_engine.verification.rules import run_all_checks

        source_revision_id = options.get("_source_revision_id")
        omr_findings: list[VerificationFinding] = []
        solfa_context: KeyContext | None = None
        import_findings: list[VerificationFinding]
        if source_revision_id:
            source_revision = db.get(Revision, source_revision_id)
            if (
                source_revision is None
                or source_revision.project_id != job.project_id
                or source_revision.upload_id != upload.id
            ):
                job.status, job.stage, job.error_code = "failed", "load", "E_SOURCE_REVISION_MISSING"
                db.commit()
                return {"status": job.status}
            score = NormalizedScore.model_validate_json(source_revision.score_json)
            import_findings = []
        else:
            is_omr_input = Path(upload.filename).suffix.lower() in {
                ".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"
            }
            notation = options.get("source_notation") or "auto"
            solfa_score: NormalizedScore | None = None
            if Path(upload.filename).suffix.lower() == ".pdf" and notation != "staff":
                job.stage, job.progress = "read_solfa", 15
                db.commit()
                from solfa_omr.tonic_layout import TonicLayoutError, parse_tonic_pdf

                try:
                    solfa_score, solfa_context, solfa_findings = parse_tonic_pdf(
                        raw,
                        source_name=Path(upload.filename).stem,
                        tonic=options.get("tonic"),
                        mode=cast(Literal["major", "minor"] | None, options.get("mode")),
                        profile_id=str(options.get("solfa_profile") or "curwen_la_minor_v1"),
                    )
                except TonicLayoutError as exc:
                    if notation == "solfa":
                        job.status, job.stage, job.error_code = "failed", "read_solfa", "E_SOLFA_UNREADABLE"
                        job.error_detail = str(exc)[:1000]
                        db.commit()
                        return {"status": job.status}
            if solfa_score is not None:
                score = solfa_score
                import_findings = solfa_findings + [
                    VerificationFinding(
                        code="R_SOLFA_SOURCE_REVIEW",
                        severity="review",
                        message=(
                            "This staff score was read from a printed sol-fa sheet. Check notes, rhythms "
                            "and octaves against the source; it has not been accuracy-certified."
                        ),
                        affected=[f"upload:{upload.id}"],
                    )
                ]
            elif is_omr_input:
                job.stage, job.progress = "recognize", 15
                db.commit()
                from solfa_omr.recognised import correct_recognised
                from solfa_omr.source import OMRDocumentError, recognize_source

                try:
                    musicxml_bytes = recognize_source(
                        raw,
                        upload.filename,
                        max_bytes=settings.max_upload_mb * 1024 * 1024,
                    )
                except OMRDocumentError as exc:
                    job.status, job.stage, job.error_code = "failed", "recognize", exc.code
                    job.error_detail = str(exc)[:1000]
                    db.commit()
                    return {"status": job.status}
                job.stage, job.progress = "import", 45
                db.commit()
                pdf = raw if Path(upload.filename).suffix.lower() == ".pdf" else None
                musicxml_bytes, corrections = correct_recognised(musicxml_bytes, pdf)
                omr_findings.extend(corrections)
                score, import_findings = musicxml_to_score(musicxml_bytes, origin=upload.filename)
                omr_findings.append(
                    VerificationFinding(
                        code="R_OMR_REVIEW",
                        severity="review",
                        message=(
                            "Check recognized pitches, rhythms, voices, and lyrics against the uploaded source. "
                            "This result has not been accuracy-certified."
                        ),
                        affected=[f"upload:{upload.id}"],
                        evidence="Source preview is available from the authenticated upload preview route.",
                    )
                )
            else:
                job.stage, job.progress = "import", 15
                db.commit()
                score, import_findings = musicxml_to_score(raw, origin=upload.filename)
        if solfa_context is not None:
            # The sheet's "Doh = ..." line (or the user's key) states the key.
            inferred = solfa_context
            context_findings: list[VerificationFinding] = []
        else:
            inferred, context_findings = infer_key_context(score)
        ts_option = options.get("time_signature")
        ts_text = str(ts_option) if ts_option else None
        if ts_text:
            # Meter override: every bar is judged and laid out against it.
            from music_engine.editing import apply_time_signature, parse_time_signature

            score = apply_time_signature(score, parse_time_signature(ts_text))
        tonic = options.get("tonic") or inferred.tonic
        mode = options.get("mode") or inferred.mode
        context = KeyContext(
            tonic=tonic,
            mode=cast(Literal["major", "minor"], mode),
            source="user" if options.get("tonic") or options.get("mode") or solfa_context else inferred.source,
            candidates=inferred.candidates,
        )
        profile_id = str(options.get("solfa_profile") or "curwen_la_minor_v1")
        job.stage, job.progress = "convert", 60
        db.commit()
        converted = convert_score(score, context, profile_id=profile_id)
        fifths = score.measures[0].key_signature.fifths if score.measures and score.measures[0].key_signature else 0
        findings = omr_findings + import_findings + context_findings + converted.findings + run_all_checks(score)
        findings += roundtrip_check(score, converted, fifths, mode, profile_id)
        findings += recompute_check(score, converted, fifths, mode, profile_id)
        finding_models = {f.model_dump_json() for f in findings}
        findings_json = "[" + ",".join(sorted(finding_models)) + "]"

        ts_condition: Any = (
            Revision.time_signature == ts_text if ts_text is not None else Revision.time_signature.is_(None)
        )
        existing = None if options.get("rerun") else db.scalar(
            select(Revision).where(
                Revision.project_id == job.project_id,
                Revision.upload_id == upload.id,
                Revision.tonic == tonic,
                Revision.mode == mode,
                Revision.profile_id == profile_id,
                ts_condition,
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
                time_signature=ts_text,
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


@celery_app.task(name="solfasite.cleanup_idle_sessions")
def cleanup_idle_sessions() -> dict[str, int]:
    """Remove sign-ins that were left idle, so the table holds only live ones."""
    db = SessionLocal()
    try:
        return {"ended_sessions": end_dead_sessions(db)}
    finally:
        db.close()
