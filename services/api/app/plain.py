"""What a user is told, in their own words, when something could not be done.

Error codes, exception texts and event ids stay in the log and the database.
Everything here says what happened to the score and what to do next.
"""

from __future__ import annotations

import re
from typing import Any

STAFF, SOLFA = "staff", "solfa"

# Why a conversion stopped, by the job's error code.
JOB_MESSAGES: dict[str, str] = {
    "E_UPLOAD_MISSING": "The uploaded file is no longer stored. Please upload it again.",
    "E_SOURCE_REVISION_MISSING": "That version of the score is no longer stored. Open the score and try again.",
    "E_SOLFA_PICTURE": (
        "This sol-fa sheet is a picture: a scan, a photo or handwriting. Only typed sol-fa sheets can be read for "
        "now. You can type it in yourself with the picture beside you."
    ),
    "E_SOLFA_KEY": "The notes were read, but the sheet doesn't say which key it is in. Choose the key to carry on.",
    "E_SOLFA_NOT_FOUND": (
        "No tonic sol-fa was found in this file. If it shows notes on staves, read it as staff notation instead."
    ),
    "E_OMR_FAILED": (
        "No staff music could be read from this file. If it is a tonic sol-fa sheet, read it as tonic sol-fa "
        "instead. If it is a photo, try a straighter, sharper one."
    ),
    "E_OMR_MULTIPLE_SCORES": (
        "This file holds more than one piece of music. Split it so that each file holds one piece, then upload them "
        "one at a time."
    ),
    "E_OMR_UNAVAILABLE": "Staff sheets can't be read at the moment. Please try again later.",
    "E_INPUT_UNSUPPORTED": "This file couldn't be read as a score. Check that it opens on your computer and retry.",
    "E_INTERRUPTED": "The conversion stopped before it finished. Your file is safe. Please try again.",
    "E_QUEUE_UNAVAILABLE": "Conversions can't be started at the moment. Please try again in a few minutes.",
}
_JOB_OTHER = "Something went wrong on our side and the score wasn't converted. Please try again."


def job_message(code: str | None) -> str | None:
    """The sentence for a failed job; ``None`` while nothing is wrong."""
    if code in (None, "E_RETRYING"):
        return None
    return JOB_MESSAGES.get(str(code), _JOB_OTHER)


def upload_message(reason: str) -> str:
    """Why a file was refused."""
    if "multi-frame" in reason or "page limit" in reason:
        return "This file has too many pages. Upload up to 30 pages at a time, one picture per file."
    if "pixel limit" in reason:
        return "The pages are too large to read. Save the file at a smaller size and try again."
    if "empty" in reason or "no pages" in reason:
        return "This file is empty."
    if "MB limit" in reason:
        return "This file is too large."
    return "This file couldn't be opened. It may be damaged, or its name may not match what is inside it."


def edit_message(reason: str) -> str:
    """Why a change to the score was refused."""
    if "extends past the bar" in reason or "beyond the bar" in reason:
        return "That doesn't fit in the bar. Choose a shorter length or an earlier beat."
    if "only measure" in reason:
        return "A score needs at least one bar."
    if "words go on notes" in reason:
        return "Words can only go under a note. Add the note first."
    if "unknown event_id" in reason or "unknown measure_id" in reason:
        return "That note has changed since you opened the page. Refresh the page and try again."
    return "That change couldn't be made. Check it and try again."


_CHECK_AGAIN = "Check this against the original sheet."
# Checks whose own text names ids or inner workings.
_FINDINGS: dict[str, str] = {
    "E_MEASURE_OVERFULL": "This bar has more beats than its time signature allows. Shorten or remove a note.",
    "W_MEASURE_UNDERFULL": "This bar has fewer beats than its time signature needs. Add the missing note or rest.",
    "W_FINAL_BAR_SHORT": "The last bar is shorter than the others. That is normal when the song starts off the beat.",
    "E_MEASURE_GRID_MISMATCH": "The voices don't have the same number of beats in this bar. " + _CHECK_AGAIN,
    "W_TIE_ORPHAN_STOP": "A held note here has nothing before it to hold. " + _CHECK_AGAIN,
    "W_TIE_UNCLOSED": "A tie starts here but doesn't reach another note. " + _CHECK_AGAIN,
    "R_VOICE_RANGE": "This note is unusually high or low for its voice. Its octave may be wrong.",
    "E_ALIAS_TOO_FAR": "This note can't be named in sol-fa in this key. Check the note, or the key.",
    "E_DOUBLE_ACCIDENTAL": "This note can't be named in sol-fa in this key. Check the note, or the key.",
    "W_GRACE_NOTES_SKIPPED": "Small ornamental notes were left out.",
    "W_TRANSPOSING_PART": "One part is written for an instrument that sounds at another pitch. Check its notes.",
    "W_EXTRA_VOICE": "There are more voices here than soprano, alto, tenor and bass. " + _CHECK_AGAIN,
    "R_KEY_INFERRED": "The key was worked out from the notes. If it is wrong, change it under More, Change key.",
    "R_VOICE_REGISTER_ASSIGNMENT": (
        "Each staff was split between two voices. Check the places where the voices cross or meet."
    ),
    "R_OMR_REVIEW": "This score was read from a printed page. Play it once and compare it with the sheet.",
    "R_SOLFA_SOURCE_REVIEW": "This score was read from a sol-fa sheet. Play it once and compare it with the sheet.",
}
_TECHNICAL = re.compile(
    r"\b(?:event|measure|part) '|event_id|converter|importer|engine|MusicXML|Audiveris|deterministic|recompute", re.I
)


def finding_message(finding: dict[str, Any]) -> str:
    """One check, worded for the person correcting the score."""
    code = str(finding.get("code") or "")
    if code in _FINDINGS:
        return _FINDINGS[code]
    text = str(finding.get("message") or "")
    if code.startswith(("E_RECOMPUTE", "E_ROUNDTRIP", "E_PROFILE", "W_RENDER", "E_DUPLICATE", "E_EVENT")):
        return "The sol-fa for this note may be wrong. " + _CHECK_AGAIN
    if not text or _TECHNICAL.search(text):
        return "Something here may not have been read correctly. " + _CHECK_AGAIN
    return text
