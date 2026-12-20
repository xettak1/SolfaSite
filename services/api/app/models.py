"""Persistent entities for users, projects, uploads, jobs, and revisions."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def new_id() -> str:
    return str(uuid4())


def now_utc() -> datetime:
    return datetime.now(UTC)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    email_mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The name printed as composer on songs that do not name one of their own.
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    projects: Mapped[list[Project]] = relationship(back_populates="owner", cascade="all, delete-orphan")


class UserSession(Base):
    """One sign-in. The token names this row; without it, or once it has been
    idle too long, the token is refused."""

    __tablename__ = "user_sessions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PasswordReset(Base):
    """A link to choose a new password. Only its hash is kept, so reading this table opens no account."""

    __tablename__ = "password_resets"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuthAttempt(Base):
    """One try at signing in, registering or asking for a reset link; see ``attempts.py``."""

    __tablename__ = "auth_attempts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    kind: Mapped[str] = mapped_column(String(16))
    email_hash: Mapped[str] = mapped_column(String(64), index=True)
    ip_hash: Mapped[str] = mapped_column(String(64), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)


class EmailMfaChallenge(Base):
    __tablename__ = "email_mfa_challenges"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(16))
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    # "conversion" (an uploaded score) or "composition" (a song written here).
    kind: Mapped[str] = mapped_column(String(16), default="conversion", server_default="conversion")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    last_accessed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)
    owner: Mapped[User] = relationship(back_populates="projects")
    composition: Mapped[Composition | None] = relationship(cascade="all, delete-orphan")
    song_versions: Mapped[list[CompositionVersion]] = relationship(cascade="all, delete-orphan")
    uploads: Mapped[list[Upload]] = relationship(cascade="all, delete-orphan")
    jobs: Mapped[list[Job]] = relationship(cascade="all, delete-orphan")
    revisions: Mapped[list[Revision]] = relationship(cascade="all, delete-orphan")
    finding_acks: Mapped[list[FindingAck]] = relationship(cascade="all, delete-orphan")


class Composition(Base):
    """The song behind a composition project, exactly as its writer typed it."""

    __tablename__ = "compositions"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    version: Mapped[int] = mapped_column(Integer, default=1)  # goes up with every save
    song_json: Mapped[str] = mapped_column(Text)
    # None: follow the owner's account name. An empty string: no composer is credited.
    composer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subtitle: Mapped[str | None] = mapped_column(String(300), nullable=True)
    year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dedication: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class CompositionVersion(Base):
    """A song as it was when its writer gave it a name ("Choir version"). It never changes."""

    __tablename__ = "composition_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(200))
    song_json: Mapped[str] = mapped_column(Text)
    composer: Mapped[str | None] = mapped_column(String(200), nullable=True)
    subtitle: Mapped[str | None] = mapped_column(String(300), nullable=True)
    year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    dedication: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_composition_version_name"),)


class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    storage_key: Mapped[str] = mapped_column(String(512), unique=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    content_type: Mapped[str] = mapped_column(String(128))
    size_bytes: Mapped[int] = mapped_column(Integer)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # What its owner said it shows: "staff" or "solfa". Not set for MusicXML.
    notation: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    upload_id: Mapped[str] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))
    idempotency_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(24), default="queued")
    stage: Mapped[str] = mapped_column(String(80), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, onupdate=now_utc)
    __table_args__ = (UniqueConstraint("project_id", "idempotency_key", name="uq_job_project_idempotency"),)


class Revision(Base):
    __tablename__ = "revisions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    number: Mapped[int] = mapped_column(Integer)
    upload_id: Mapped[str] = mapped_column(ForeignKey("uploads.id", ondelete="CASCADE"))
    tonic: Mapped[str] = mapped_column(String(2))
    mode: Mapped[str] = mapped_column(String(12))
    profile_id: Mapped[str] = mapped_column(String(80))
    time_signature: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_json: Mapped[str] = mapped_column(Text)
    conversion_json: Mapped[str] = mapped_column(Text)
    findings_json: Mapped[str] = mapped_column(Text)
    parent_revision_id: Mapped[str | None] = mapped_column(
        ForeignKey("revisions.id", ondelete="SET NULL"), nullable=True
    )
    patch_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    __table_args__ = (UniqueConstraint("project_id", "number", name="uq_revision_project_number"),)


class FindingAck(Base):
    """A finding the project owner acknowledged as reviewed and accepted.

    Keyed by a hash of the finding's code/message/affected references, so an
    acknowledgement sticks to that exact finding and stops applying as soon as
    the score changes and the finding disappears or rewords itself.
    """

    __tablename__ = "finding_acks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    finding_key: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    __table_args__ = (UniqueConstraint("project_id", "finding_key", name="uq_ack_project_key"),)


class SharedScore(Base):
    """A finished score its owner put in the library for others to download: a copy, not a link."""

    __tablename__ = "shared_scores"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    title: Mapped[str] = mapped_column(String(200))
    composer: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    doh: Mapped[str | None] = mapped_column(String(40), nullable=True)
    meter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    bars: Mapped[int] = mapped_column(Integer)
    profile_id: Mapped[str] = mapped_column(String(80))
    score_json: Mapped[str] = mapped_column(Text)
    conversion_json: Mapped[str] = mapped_column(Text)
    current_version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    downloads: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc, index=True)


class SharedScoreEditRequest(Base):
    __tablename__ = "shared_score_edit_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    shared_score_id: Mapped[str] = mapped_column(ForeignKey("shared_scores.id", ondelete="CASCADE"), index=True)
    requester_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    __table_args__ = (UniqueConstraint("shared_score_id", "requester_id", name="uq_shared_edit_requester"),)


class SharedScoreWorkspace(Base):
    __tablename__ = "shared_score_workspaces"
    shared_score_id: Mapped[str] = mapped_column(
        ForeignKey("shared_scores.id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), unique=True, index=True
    )
    base_version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)


class SharedScoreVersion(Base):
    __tablename__ = "shared_score_versions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    shared_score_id: Mapped[str] = mapped_column(ForeignKey("shared_scores.id", ondelete="CASCADE"), index=True)
    version_number: Mapped[int] = mapped_column(Integer)
    base_version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    submitted_by: Mapped[str | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    request_id: Mapped[str | None] = mapped_column(
        ForeignKey("shared_score_edit_requests.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200))
    composer: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtitle: Mapped[str | None] = mapped_column(Text, nullable=True)
    doh: Mapped[str | None] = mapped_column(String(40), nullable=True)
    meter: Mapped[str | None] = mapped_column(String(10), nullable=True)
    bars: Mapped[int] = mapped_column(Integer)
    tonic: Mapped[str] = mapped_column(String(2))
    mode: Mapped[str] = mapped_column(String(12))
    profile_id: Mapped[str] = mapped_column(String(80))
    score_json: Mapped[str] = mapped_column(Text)
    conversion_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now_utc)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    __table_args__ = (UniqueConstraint("shared_score_id", "version_number", name="uq_shared_score_version"),)
