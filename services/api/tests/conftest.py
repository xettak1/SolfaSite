"""Isolate API integration tests from developer databases and uploads."""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

_api_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_api_root))
_repo_root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(_repo_root))
_tmp = tempfile.TemporaryDirectory(prefix=".api-tests-", dir=_repo_root)
_tmp_path = Path(_tmp.name)
os.environ["DATABASE_URL"] = f"sqlite:///{(_tmp_path / 'api.db').as_posix()}"
os.environ["STORAGE_BACKEND"] = "local"
os.environ["STORAGE_ROOT"] = str(_tmp_path / "uploads")
os.environ["ACCOUNTS_PER_ADDRESS_PER_HOUR"] = "100000"  # every test registers from one address
os.environ["SMTP_HOST"] = ""
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"  # nothing listens there: CI has no Redis, so no test may need one
os.environ["SECRET_KEY"] = "api-test-secret-key-long-enough-for-tests"


def pytest_sessionfinish(session: object, exitstatus: int) -> None:
    """Release SQLite's file handle before the temporary directory is removed."""
    from app.db import engine

    engine.dispose()
