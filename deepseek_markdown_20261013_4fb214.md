# SolfaConvert — Full Coding Agent Task File

> **Mission:** Build a production-ready web app that converts Western staff notation to Tonic Solfa (movable-do) arranged for SATB voices, with OMR support for PDFs/images and a music-theory verification layer.
>
> **Read this file top to bottom. Execute tasks in order. Do not skip ahead.**

---

## 0. GROUND RULES FOR THE AGENT

1. **Deterministic first, AI last.** The solfa conversion engine must be pure rules — no ML. ML is only allowed in OMR post-correction.
2. **Every module has tests.** No task is "done" until `pytest` passes.
3. **Every endpoint has Pydantic schemas.** No raw dicts in request/response bodies.
4. **No secrets in code.** Everything via `.env`.
5. **MusicXML is the canonical intermediate format.** Do not invent your own score serialization.
6. **Fail loudly.** Raise exceptions with context — no silent fallbacks.
7. **Commit per task.** One commit per completed task, message format: `task-N: <summary>`.
8. **Ask before adding dependencies.** Especially anything involving ML, audio, or exotic formats.

---

## 1. TECH STACK (FIXED)

| Layer         | Choice                                        |
|---------------|-----------------------------------------------|
| Backend       | Python 3.11 + FastAPI                         |
| Core engine   | Pure Python package (`solfa-engine`)          |
| Music parsing | `music21`                                     |
| OMR           | Audiveris (JAR) + oemer (Python)              |
| Queue         | Celery + Redis                                |
| DB            | PostgreSQL 16 (SQLAlchemy 2.x + Alembic)      |
| Storage       | S3-compatible (MinIO locally, R2/S3 in prod)  |
| Frontend      | Next.js 14 App Router + TypeScript + Tailwind |
| Music render  | OpenSheetMusicDisplay (OSMD) on frontend      |
| ML (v2 only)  | PyTorch — OMR post-correction classifier      |
| Package mgr   | `uv` (Python), `pnpm` (Node)                  |
| Deploy        | Docker Compose → Fly.io / Railway             |

---

## 2. REPO STRUCTURE
