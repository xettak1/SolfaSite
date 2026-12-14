"""Environment-backed API settings."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parents[3] / ".env")


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./solfa.db")
    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")
    secret_key: str = os.getenv("SECRET_KEY", "")
    storage_backend: str = os.getenv("STORAGE_BACKEND", "local")
    storage_root: str = os.getenv("STORAGE_ROOT", "./data/uploads")
    s3_endpoint_url: str | None = os.getenv("S3_ENDPOINT_URL")
    s3_bucket: str = os.getenv("S3_BUCKET", "solfa-uploads")
    s3_access_key: str | None = os.getenv("S3_ACCESS_KEY")
    s3_secret_key: str | None = os.getenv("S3_SECRET_KEY")
    max_upload_mb: int = int(os.getenv("MAX_UPLOAD_MB", "25"))
    rate_limit_uploads_per_hour: int = int(os.getenv("RATE_LIMIT_UPLOADS_PER_HOUR", "20"))
    token_ttl_seconds: int = int(os.getenv("TOKEN_TTL_SECONDS", "86400"))
    # A signed-in page left alone this long is signed out, by the page and by the API.
    session_idle_minutes: int = max(1, int(os.getenv("SESSION_IDLE_MINUTES", "30")))
    retention_days: int = int(os.getenv("RETENTION_DAYS", "30"))


settings = Settings()
