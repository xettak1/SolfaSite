"""The branded email: both parts, the logo inside, a code that copies in one piece."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from email.message import EmailMessage
from types import SimpleNamespace

from app import emails
from app.mfa import code_email
from app.passwords import changed_email, reset_email


def _parts(message: EmailMessage) -> tuple[str, str]:
    text, html = message.get_body(("plain",)), message.get_body(("html",))
    assert text is not None and html is not None
    return text.get_content(), html.get_content()


def _verification(name: str = "Ama") -> EmailMessage:
    user = SimpleNamespace(email="ama@example.com", display_name=name)
    mail = code_email(user, "042917", "signin", datetime(2026, 12, 18, 14, 5, tzinfo=UTC), "203.0.113.9",
                      "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Mobile/15E148")
    return emails.build("ama@example.com", mail)


def test_a_code_email_has_text_and_html_and_the_logo_inside_it() -> None:
    message = _verification()
    assert message.get_content_type() == "multipart/alternative"
    text, html = _parts(message)
    assert "Verification code: 042917" in text.splitlines()
    assert 'src="cid:logo"' in html
    logos = [part for part in message.walk() if part.get_content_type() == "image/png"]
    assert len(logos) == 1 and logos[0]["Content-ID"] == "<logo>"
    assert "http" not in re.sub(r'href="[^"]*"|>[^<]*<', "", html)  # nothing is loaded from the internet


def test_the_code_starts_the_subject_and_the_first_sentence_and_stays_in_one_piece() -> None:
    message = _verification()
    text, html = _parts(message)
    assert message["Subject"].startswith("042917 ")
    assert "Hi Ama, your SolfaSite verification code is 042917." in text
    boxes = re.findall(r'<div style="[^"]*user-select:all;[^"]*">([^<]*)</div>', html)
    assert boxes == ["042917"]
    assert "18 Dec 2026, 14:05 UTC" in html and "Phone browser" in html


def test_what_users_typed_is_escaped() -> None:
    _, html = _parts(_verification(name='<b onmouseover="x">Ama</b>'))
    assert "<b onmouseover" not in html and "&lt;b onmouseover=&quot;x&quot;&gt;" in html


def test_the_password_emails_carry_a_button_and_its_link_in_text() -> None:
    text, html = _parts(emails.build("ama@example.com", reset_email("https://solfa.example/reset.html#token=abc")))
    assert "Choose a new password: https://solfa.example/reset.html#token=abc" in text
    assert 'href="https://solfa.example/reset.html#token=abc"' in html and "border-radius:999px" in html
    _, html = _parts(emails.build("ama@example.com", changed_email()))
    assert "Your password was changed" in html


def test_devices_are_named_from_the_user_agent() -> None:
    assert emails.device_of("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120") == "Computer browser"
    assert emails.device_of("Mozilla/5.0 (Linux; Android 14) Mobile Safari") == "Phone browser"
    assert emails.device_of(None) == "Unknown device"
