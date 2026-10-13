"""Import-boundary check (CI gate).

``packages/music_engine`` must not import from services/, workers/, packages/omr,
or any framework layer. Run: ``uv run python scripts/check_import_boundary.py``
"""

from __future__ import annotations

import pathlib
import sys

SRC = pathlib.Path("packages/music_engine/src")
FORBIDDEN = (
    "services",
    "workers",
    "omr",
    "fastapi",
    "flask",
    "sqlalchemy",
    "alembic",
    "celery",
    "redis",
    "anthropic",
    "torch",
    "music21",
)


def check_tree() -> list[str]:
    violations: list[str] = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for no, line in enumerate(text.splitlines(), start=1):
            stripped = line.strip()
            if not (stripped.startswith("import ") or stripped.startswith("from ")):
                continue
            module = stripped.split()[1].split(".")[0]
            if module in FORBIDDEN:
                violations.append(f"{path}:{no}: {stripped}")
    return violations


def main() -> int:
    violations = check_tree()
    if violations:
        print("import boundary violations:")
        for v in violations:
            print(" ", v)
        return 1
    print("import boundary OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
