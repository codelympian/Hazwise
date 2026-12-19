"""Outgoing email (ADR-091, ADR-092): the password reset message and an SMTP sender.

Only the worker sends email, never an API request. Any SMTP server works, set in .env
(SMTP_HOST, SMTP_PORT, SMTP_SECURITY, SMTP_USERNAME, SMTP_PASSWORD, MAIL_FROM). Locally,
Docker Compose points SMTP_HOST at Mailpit, which keeps every message for viewing at
http://localhost:8025. `make test-email TO=you@example.com` checks the settings.
"""

import asyncio
import smtplib
import ssl
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime, make_msgid, parseaddr
from typing import Protocol

from app.config import Settings


class MailNotConfiguredError(RuntimeError):
    """SMTP_HOST is blank, so this deployment can't send email."""


class Mailer(Protocol):
    async def send(self, message: EmailMessage) -> None: ...


class SmtpMailer:
    """Sends through the configured SMTP server. The blocking smtplib calls run in a
    thread, with a timeout, so a slow server can't stall the worker's event loop."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def send(self, message: EmailMessage) -> None:
        if not self.settings.smtp_host.strip():
            raise MailNotConfiguredError("SMTP_HOST is not set")
        await asyncio.to_thread(self._send_blocking, message)

    def _send_blocking(self, message: EmailMessage) -> None:
        s = self.settings
        smtp: smtplib.SMTP
        if s.smtp_security == "ssl":
            smtp = smtplib.SMTP_SSL(
                s.smtp_host,
                s.smtp_port,
                timeout=s.smtp_timeout_s,
                context=ssl.create_default_context(),
            )
        else:
            smtp = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.smtp_timeout_s)
        with smtp:
            if s.smtp_security == "starttls":
                smtp.starttls(context=ssl.create_default_context())
            if s.smtp_username:
                smtp.login(s.smtp_username, s.smtp_password.get_secret_value())
            smtp.send_message(message)


def is_temporary(error: Exception) -> bool:
    """Worth retrying? Connection problems and 4xx replies are; 5xx replies (bad login,
    unverified sender, rejected recipient) will fail the same way next time."""
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return any(code < 500 for code, _ in error.recipients.values())
    if isinstance(error, smtplib.SMTPResponseException):
        return error.smtp_code < 500
    return isinstance(error, OSError | smtplib.SMTPException)


def new_message(*, to: str, subject: str, body: str, settings: Settings) -> EmailMessage:
    """A plain-text message with the Date and Message-ID headers spam filters expect."""
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = format_datetime(datetime.now(UTC))
    sender_domain = parseaddr(settings.mail_from)[1].rpartition("@")[2] or None
    message["Message-ID"] = make_msgid(domain=sender_domain)
    message.set_content(body)
    return message


def password_reset_email(*, to: str, full_name: str, link: str, settings: Settings) -> EmailMessage:
    minutes = settings.password_reset_expire_minutes
    return new_message(
        to=to,
        subject="Reset your Hazwise password",
        body=(
            f"Hello {full_name},\n\n"
            f"Someone asked to reset the password of the Hazwise account for {to}.\n"
            f"To choose a new password, open this link within {minutes} minutes:\n\n"
            f"{link}\n\n"
            "The link works once. Resetting your password signs you out on every device.\n\n"
            "If you didn't ask for this, ignore this email: your password stays the same.\n"
        ),
        settings=settings,
    )
