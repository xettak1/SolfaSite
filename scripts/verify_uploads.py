"""Verify that each database upload exists in local storage and matches its SHA-256."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Upload


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    root = Path(settings.storage_root).resolve()
    missing: list[str] = []
    mismatched: list[str] = []
    unsafe: list[str] = []
    with SessionLocal() as db:
        uploads = db.scalars(select(Upload).order_by(Upload.storage_key)).all()
        for upload in uploads:
            path = (root / upload.storage_key).resolve()
            if not path.is_relative_to(root):
                unsafe.append(upload.storage_key)
            elif not path.is_file():
                missing.append(upload.storage_key)
            elif _sha256(path) != upload.sha256:
                mismatched.append(upload.storage_key)

    print(f"Database uploads: {len(uploads)}")
    print(f"Missing files: {len(missing)}")
    print(f"SHA-256 mismatches: {len(mismatched)}")
    print(f"Unsafe storage paths: {len(unsafe)}")
    for label, keys in (("Missing", missing), ("Hash mismatch", mismatched), ("Unsafe", unsafe)):
        for key in keys:
            print(f"{label}: {key}")
    return int(bool(missing or mismatched or unsafe))


if __name__ == "__main__":
    sys.exit(main())
