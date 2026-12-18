"""SolfaSite's emails: one branded layout, one send function; each email gives only its content.

Every message goes as plain text and HTML with the same content. The HTML is built for strict
mail clients (Gmail, Outlook, Apple Mail, Android): tables for layout, every style inline, solid
colours behind every gradient, nothing loaded from the internet. The logo travels inside the
message (``cid:logo``). A code is one piece of text that selects in one tap, and it starts the
subject and the first sentence, where Gmail, iOS and Android offer their own "Copy code" button.
"""

# Email HTML carries every style inline, so its lines run long.
# ruff: noqa: E501

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import make_msgid
from html import escape
from pathlib import Path

from app.config import settings
from app.mail import deliver

SITE = "SolfaSite"
_LOGO = Path(__file__).parent / "email_assets" / "logo.png"

# The app's colours (apps/web/tailwind.config.js).
BRAND, BRAND_DARK, BRAND_LIGHT = "#1f5f64", "#184c50", "#4f9498"
INK, TEXT, MUTED, LINE, CANVAS, TINT = "#15201f", "#334443", "#5b6766", "#e2e6e6", "#eef3f3", "#eef6f6"
FONT = "'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
MONO = "Consolas, 'Courier New', monospace"


@dataclass
class Email:
    """What one email says; the layout does the rest."""

    subject: str
    heading: str
    lines: list[str] = field(default_factory=list)
    code: str | None = None
    code_label: str = "Your code"
    code_hint: str = "Valid for 10 minutes."
    button: tuple[str, str] | None = None  # (label, url)
    details: list[tuple[str, str]] | None = None
    details_title: str = "Activity details"
    note: str | None = None
    footer: str | None = None


def site_url() -> str:
    return settings.public_url.rstrip("/")


def when(moment: datetime) -> str:
    """A time people read at a glance: "18 Dec 2026, 14:05 UTC"."""
    return f"{moment.day} {moment:%b %Y, %H:%M} UTC"


def device_of(user_agent: str | None) -> str:
    """The kind of device a request came from, from its User-Agent."""
    agent = (user_agent or "").lower()
    if not agent:
        return "Unknown device"
    if "solfasite" in agent or "okhttp" in agent or "dalvik" in agent:
        return "SolfaSite app"
    if any(word in agent for word in ("iphone", "android", "mobile", "ipod")):
        return "Phone browser"
    if "ipad" in agent or "tablet" in agent:
        return "Tablet browser"
    return "Computer browser"


# --------------------------------------------------------------------------- the HTML


def _paragraphs(lines: list[str]) -> str:
    return "".join(
        f'<p style="margin:0 0 14px;font-size:15px;line-height:1.6;color:{TEXT};">'
        f"{escape(line).replace(chr(10), '<br>')}</p>"
        for line in lines
    )


def _code_box(mail: Email) -> str:
    if not mail.code:
        return ""
    return f"""
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:6px 0 20px;">
  <tr><td style="background-color:{TINT};border:1px solid #cfe3e4;border-radius:14px;padding:18px 16px;text-align:center;">
    <div style="font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:{MUTED};font-weight:600;margin:0 0 10px;">{escape(mail.code_label)}</div>
    <div style="display:inline-block;padding:12px 20px;background-color:#ffffff;border:1px solid #afd3d5;border-radius:12px;font-size:30px;font-weight:700;letter-spacing:.18em;color:{INK};font-family:{MONO};-webkit-user-select:all;user-select:all;">{escape(mail.code)}</div>
    <div style="font-size:12px;line-height:1.5;color:{MUTED};margin:12px 0 0;">Tap or double-click the code to select it, then copy.<br>{escape(mail.code_hint)}</div>
  </td></tr>
</table>"""


def _button(mail: Email) -> str:
    if not mail.button:
        return ""
    label, url = mail.button
    return f"""
<table role="presentation" cellspacing="0" cellpadding="0" border="0" style="margin:6px 0 22px;">
  <tr><td style="border-radius:999px;background-color:{BRAND};background-image:linear-gradient(135deg,{BRAND_DARK},{BRAND},{BRAND_LIGHT});">
    <a href="{escape(url, quote=True)}" style="display:inline-block;padding:13px 26px;font-size:15px;font-weight:600;color:#ffffff;text-decoration:none;border-radius:999px;font-family:{FONT};">{escape(label)}</a>
  </td></tr>
</table>
<p style="margin:0 0 18px;font-size:12px;line-height:1.5;color:{MUTED};">If the button doesn't work, copy this link into your browser:<br>
<a href="{escape(url, quote=True)}" style="color:{BRAND};word-break:break-all;">{escape(url)}</a></p>"""


def _details(mail: Email) -> str:
    if not mail.details:
        return ""
    rows = "".join(
        f'<tr><td width="130" style="padding:5px 12px 5px 0;font-size:13px;color:{MUTED};vertical-align:top;">{escape(label)}</td>'
        f'<td style="padding:5px 0;font-size:13px;font-weight:600;color:{INK};word-break:break-word;">{escape(value)}</td></tr>'
        for label, value in mail.details
    )
    return f"""
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:8px 0 18px;border-top:1px solid {LINE};">
  <tr><td style="padding:16px 0 6px;font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:{MUTED};font-weight:600;">{escape(mail.details_title)}</td></tr>
  <tr><td><table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">{rows}</table></td></tr>
</table>"""


def _note(mail: Email) -> str:
    if not mail.note:
        return ""
    return (
        '<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin:4px 0 6px;">'
        f'<tr><td style="border-left:3px solid #f59e0b;background-color:#fffbeb;padding:10px 14px;font-size:13px;'
        f'line-height:1.5;color:#78350f;border-radius:0 8px 8px 0;">{escape(mail.note)}</td></tr></table>'
    )


def render_html(mail: Email, logo: bool = True) -> str:
    """The HTML part. ``logo=False`` leaves the logo tile out (a preview without the attachment)."""
    preheader = mail.heading + (f" - {mail.code}" if mail.code else "")
    tile = (
        '<td width="60" style="width:60px;padding:0 16px 0 0;vertical-align:middle;">'
        '<img src="cid:logo" width="60" height="60" alt="" '
        'style="display:block;width:60px;height:60px;border:0;border-radius:14px;background-color:#ffffff;"></td>'
        if logo else ""
    )
    footer_extra = (
        f'<p style="margin:0 0 6px;font-size:12px;line-height:1.5;color:{MUTED};">{escape(mail.footer)}</p>'
        if mail.footer else ""
    )
    url = site_url()
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light">
<title>{escape(mail.subject)}</title>
</head>
<body style="margin:0;padding:0;background-color:{CANVAS};font-family:{FONT};">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;">{escape(preheader)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="background-color:{CANVAS};">
<tr><td align="center" style="padding:28px 12px;">
  <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="max-width:600px;width:100%;">
    <tr><td style="background-color:{BRAND};background-image:linear-gradient(135deg,{BRAND_DARK},{BRAND},{BRAND_LIGHT});border-radius:16px 16px 0 0;padding:26px 28px;">
      <table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr>
        {tile}
        <td style="vertical-align:middle;">
          <div style="font-size:11px;letter-spacing:.18em;text-transform:uppercase;color:#bfe0e2;font-weight:600;">{SITE}</div>
          <div style="font-size:20px;font-weight:700;color:#ffffff;line-height:1.3;">Tonic sol-fa for every choir</div>
        </td>
      </tr></table>
    </td></tr>
    <tr><td height="4" style="height:4px;line-height:4px;font-size:0;background-color:{BRAND_LIGHT};background-image:linear-gradient(90deg,#7fb6b9,{BRAND},#f2b84b);">&nbsp;</td></tr>
    <tr><td style="background-color:#ffffff;border-radius:0 0 16px 16px;padding:30px 28px;">
      <h1 style="margin:0 0 14px;font-size:22px;line-height:1.3;font-weight:700;color:{BRAND_DARK};font-family:{FONT};">{escape(mail.heading)}</h1>
      {_paragraphs(mail.lines)}
      {_code_box(mail)}
      {_button(mail)}
      {_details(mail)}
      {_note(mail)}
      <table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="margin-top:22px;border-top:1px solid {LINE};">
        <tr><td style="padding-top:16px;">
          <p style="margin:0 0 6px;font-size:12px;line-height:1.5;color:{MUTED};">Sent by {SITE}.</p>
          {footer_extra}
          <p style="margin:0;font-size:12px;"><a href="{escape(url, quote=True)}" style="color:{BRAND};text-decoration:none;">{escape(url.split('://')[-1])}</a></p>
        </td></tr>
      </table>
    </td></tr>
  </table>
</td></tr>
</table>
</body>
</html>"""


def render_text(mail: Email) -> str:
    """The plain-text part, with the same content."""
    parts = [SITE, "", mail.heading, ""]
    parts += [line for text in mail.lines for line in (text, "")]
    if mail.code:
        parts += [f"{mail.code_label}: {mail.code}", mail.code_hint, ""]
    if mail.button:
        parts += [f"{mail.button[0]}: {mail.button[1]}", ""]
    if mail.details:
        parts += [mail.details_title + ":"] + [f"  {label}: {value}" for label, value in mail.details] + [""]
    if mail.note:
        parts += [mail.note, ""]
    if mail.footer:
        parts += [mail.footer, ""]
    parts += ["--", SITE, site_url()]
    return "\n".join(parts) + "\n"


def build(to: str, mail: Email) -> EmailMessage:
    """The whole message: text, then HTML with the logo inside it."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.mail_from, to, mail.subject
    message["Message-ID"] = make_msgid(domain=(settings.mail_from.rsplit("@", 1)[-1].strip("> ") or None))
    message.set_content(render_text(mail))
    has_logo = _LOGO.exists()
    message.add_alternative(render_html(mail, logo=has_logo), subtype="html")
    if has_logo:
        html_part = message.get_payload()[1]
        html_part.add_related(_LOGO.read_bytes(), "image", "png", cid="<logo>", filename="logo.png",
                              disposition="inline")
    return message


def send(to: str, mail: Email) -> bool:
    """Send one email; False when it could not be sent (never claim it was)."""
    return deliver(build(to, mail))
