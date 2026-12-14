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

    app_env: str = os.getenv("APP_ENV", "development")
    # Where people open the site; links in emails start with it.
    public_url: str = os.getenv("PUBLIC_URL") or "http://localhost:8000"

    # Email, through any SMTP service. Without a host no email is sent.
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT") or "587")
    smtp_user: str = os.getenv("SMTP_USER", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_tls: bool = os.getenv("SMTP_TLS", "true").lower() != "false"
    mail_from: str = os.getenv("MAIL_FROM", "")

    # Failed sign-ins in 15 minutes: one account from one address, one account
    # from anywhere, and one address on any account (a choir may share one).
    signin_tries: int = int(os.getenv("SIGNIN_TRIES", "5"))
    signin_tries_per_account: int = int(os.getenv("SIGNIN_TRIES_PER_ACCOUNT", "20"))
    signin_tries_per_address: int = int(os.getenv("SIGNIN_TRIES_PER_ADDRESS", "50"))
    accounts_per_address_per_hour: int = int(os.getenv("ACCOUNTS_PER_ADDRESS_PER_HOUR", "20"))
    resets_per_account_per_hour: int = int(os.getenv("RESETS_PER_ACCOUNT_PER_HOUR", "3"))
    resets_per_address_per_hour: int = int(os.getenv("RESETS_PER_ADDRESS_PER_HOUR", "20"))


settings = Settings()
