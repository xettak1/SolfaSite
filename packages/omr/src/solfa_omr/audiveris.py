"""Small, isolated wrapper around the locally installed Audiveris CLI."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


class AudiverisError(RuntimeError):
    """Audiveris is missing, timed out, or failed to produce MusicXML."""


class AudiverisUnavailableError(AudiverisError):
    """The configured executable could not be launched."""


def run_audiveris(image: Path, output_dir: Path, *, timeout: int = 300) -> Path:
    executable = os.environ.get("AUDIVERIS_EXECUTABLE") or shutil.which("audiveris") or "audiveris"
    if executable == "audiveris" and os.name == "nt":
        installed = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Audiveris" / "Audiveris.exe"
        if installed.is_file():
            executable = str(installed)
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [executable, "-batch", "-transcribe", "-export", "-output", str(output_dir), str(image)]
    try:
        completed = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise AudiverisUnavailableError(f"Audiveris executable not found: {executable}") from exc
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AudiverisError(f"Could not run Audiveris: {exc}") from exc
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-2000:]
        raise AudiverisError(f"Audiveris exited with status {completed.returncode}: {detail}")
    candidates = sorted(output_dir.rglob("*.mxl")) + sorted(output_dir.rglob("*.musicxml"))
    if not candidates:
        raise AudiverisError("Audiveris completed but produced no .mxl or .musicxml file")
    return candidates[0]
