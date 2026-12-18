"""Sending email through any SMTP service (``SMTP_*`` settings)."""

from __future__ import annotations

import logging
import smtplib
import ssl
import time
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger("solfasite.mail")


def mail_ready() -> bool:
    return bool(settings.smtp_host.strip() and settings.mail_from.strip())


def send_mail(to: str, subject: str, text: str, html: str | None = None) -> bool:
    """Send a message with an optional HTML alternative; never logs its contents."""
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = settings.mail_from, to, subject
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")
    return deliver(message)


def deliver(message: EmailMessage) -> bool:
    """Hand a finished message to the SMTP server, trying three times. False when it could not
    be sent: the caller says so, and never tells the user it went."""
    context = ssl.create_default_context()
    for attempt in range(3):
        try:
            if settings.smtp_port == 465:
                server: smtplib.SMTP = smtplib.SMTP_SSL(settings.smtp_host, 465, timeout=15, context=context)
            else:
                server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15)
            with server:
                if settings.smtp_port != 465 and settings.smtp_tls:
                    server.starttls(context=context)
                if settings.smtp_user:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(message)
            return True
        except (OSError, smtplib.SMTPException) as exc:
            logger.warning(
                "email try %d failed on SMTP port %d: %s: %s",
                attempt + 1,
                settings.smtp_port,
                type(exc).__name__,
                exc,
            )
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    logger.error("an email could not be sent; check the SMTP settings")
    return False
