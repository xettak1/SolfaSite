"""Write every SolfaSite email to an .html file, to look at in a browser.

    uv run python scripts/preview_emails.py [folder]

The logo is copied next to the files (in a real email it travels inside the message).
Each email is also written without the logo, to check the header both ways.
"""

from __future__ import annotations

import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "api"))

from app import emails  # noqa: E402
from app.mfa import code_email  # noqa: E402
from app.passwords import changed_email, reset_email  # noqa: E402


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "email-previews")
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(Path(emails.__file__).parent / "email_assets" / "logo.png", folder / "logo.png")
    user = SimpleNamespace(email="ama@example.com", display_name="Ama Mensah")
    now = datetime(2026, 12, 18, 14, 5, tzinfo=UTC)
    phone = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148"
    examples = {
        "verification-code": code_email(user, "042917", "signin", now, "203.0.113.9", phone),
        "verification-setup": code_email(user, "731508", "enroll", now, "203.0.113.9", phone),
        "password-reset": reset_email(f"{emails.site_url()}/reset.html#token=example-token"),
        "password-changed": changed_email(),
    }
    for name, mail in examples.items():
        (folder / f"{name}.html").write_text(emails.render_html(mail).replace("cid:logo", "logo.png"), encoding="utf-8")
        (folder / f"{name}-no-logo.html").write_text(emails.render_html(mail, logo=False), encoding="utf-8")
        (folder / f"{name}.txt").write_text(emails.render_text(mail), encoding="utf-8")
        print(folder / f"{name}.html")


if __name__ == "__main__":
    main()
