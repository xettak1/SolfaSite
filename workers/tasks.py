"""Celery tasks for deterministic MusicXML processing."""

from __future__ import annotations

import logging
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, cast

from celery import Task
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app.attempts import forget_old_attempts
from app.auth import end_dead_sessions
from app.config import settings
from app.db import SessionLocal
from app.jobs import kept_alive
from app.models import Job, PasswordReset, Revision, Upload
from app.queue import celery_app
from app.storage import storage
from music_engine.exceptions import MusicEngineError

logger = logging.getLogger("solfasite.tasks")

# Seconds before each new try: together more than a database takes to restart,
# each less than the silence after which a job counts as stopped (``app.jobs``).
RETRY_WAITS = (10, 45, 120)


def _set_state(job_id: str, status: str, stage: str, error_code: str) -> bool:
    """Write how a try ended; ``False`` when the database can't be reached."""
    try:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job is not None:
                job.status, job.stage, job.error_code = status, stage, error_code
                db.commit()
        return True
    except SQLAlchemyError as exc:
        logger.warning("job %s could not be marked as %s: %s", job_id, status, type(exc).__name__)
        return False


@celery_app.task(bind=True, name="solfasite.process_musicxml", max_retries=len(RETRY_WAITS))
def process_musicxml(self: Task, job_id: str, options: dict[str, str | None]) -> dict[str, str | int]:
    """Convert an upload. However a try ends, the job says so or is tried again."""
    try:
        with kept_alive(job_id):
            return _convert(job_id, options, redelivered=bool((self.request.delivery_info or {}).get("redelivered")))
    except Exception as exc:
        last = self.request.retries >= len(RETRY_WAITS)
        if isinstance(exc, MusicEngineError):
            # The file itself is the trouble, so another try would end the same way.
            if _set_state(job_id, "failed", "processing", "E_INPUT_UNSUPPORTED"):
                return {"status": "failed"}
        elif last:
            _set_state(job_id, "failed", "processing", "E_PROCESSING_FAILED")
        else:
            _set_state(job_id, "queued", "retry", "E_RETRYING")
        if last:
            raise
        raise self.retry(exc=exc, countdown=RETRY_WAITS[self.request.retries]) from exc


def _convert(job_id: str, options: dict[str, str | None], *, redelivered: bool) -> dict[str, str | int]:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job is None:
            return {"status": "missing"}
        if job.status in ("succeeded", "failed"):
            # An old copy of the message: the job was finished, or given up, meanwhile.
            return {"status": job.status}
        if redelivered and job.error_code == "E_INTERRUPTED":
            # The worker died on this job twice; a third try would take it down again.
            job.status, job.stage = "failed", "processing"
            db.commit()
            return {"status": job.status}
        upload = db.get(Upload, job.upload_id)
        if upload is None:
            job.status, job.stage, job.error_code = "failed", "load", "E_UPLOAD_MISSING"
            db.commit()
            return {"status": job.status}
        job.status, job.stage, job.progress = "running", "load", 5
        job.error_code, job.error_detail = "E_INTERRUPTED" if redelivered else None, None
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
            # The user said what the file shows, and each answer has one reader. A sheet
            # its reader cannot read is never tried with the other, except a combined
            # sheet: its sol-fa text is read first, and its staff when there is none.
            notation = options.get("source_notation") or upload.notation or "staff"
            solfa_score: NormalizedScore | None = None
            fallback: VerificationFinding | None = None
            if is_omr_input and notation in ("solfa", "both"):
                job.stage, job.progress = "read_solfa", 15
                db.commit()
                from solfa_omr.scan import parse_solfa_sheet
                from solfa_omr.tonic_layout import TonicKeyError, TonicLayoutError, TonicScanError

                try:
                    solfa_score, solfa_context, solfa_findings = parse_solfa_sheet(
                        raw,
                        source_name=Path(upload.filename).stem,
                        is_pdf=Path(upload.filename).suffix.lower() == ".pdf",
                        tonic=options.get("tonic"),
                        mode=cast(Literal["major", "minor"] | None, options.get("mode")),
                        profile_id=str(options.get("solfa_profile") or "curwen_la_minor_v1"),
                    )
                except TonicLayoutError as exc:
                    if notation == "both":
                        fallback = VerificationFinding(
                            code="R_BOTH_READ_STAFF",
                            severity="review",
                            message=f"The sol-fa on this sheet could not be read ({exc}), so the staff was "
                            "read instead. Check the notes against the sheet.",
                            affected=[f"upload:{upload.id}"],
                        )
                    else:
                        code = {TonicScanError: "E_SOLFA_PICTURE", TonicKeyError: "E_SOLFA_KEY"}.get(
                            type(exc), "E_SOLFA_NOT_FOUND"
                        )
                        job.status, job.stage, job.error_code = "failed", "read_solfa", code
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
                from solfa_omr.recognised import correct_recognised, drop_empty_parts, fold_stray_parts, mark_places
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
                is_pdf = Path(upload.filename).suffix.lower() == ".pdf"
                musicxml_bytes, corrections = correct_recognised(
                    musicxml_bytes, pdf=raw if is_pdf else None, picture=None if is_pdf else raw
                )
                omr_findings.extend(corrections)
                score, import_findings = musicxml_to_score(musicxml_bytes, origin=upload.filename)
                mark_places(score, musicxml_bytes)
                omr_findings.extend(fold_stray_parts(score) + drop_empty_parts(score))
                if fallback is not None:
                    omr_findings.append(fallback)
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
        job.status, job.stage, job.progress, job.error_code = "succeeded", "complete", 100, None
        db.commit()
        return {"status": job.status, "revision": existing.number if existing else number}
    finally:
        db.close()


@celery_app.task(name="solfasite.cleanup_idle_sessions")
def cleanup_idle_sessions() -> dict[str, int]:
    """Remove sign-ins that were left idle, so the table holds only live ones.

    Old sign-in tries and reset links go with them.
    """
    db = SessionLocal()
    try:
        forget_old_attempts(db)
        db.execute(delete(PasswordReset).where(PasswordReset.expires_at < datetime.now(UTC) - timedelta(days=1)))
        db.commit()
        return {"ended_sessions": end_dead_sessions(db)}
    finally:
        db.close()
