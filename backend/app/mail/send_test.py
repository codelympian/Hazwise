"""Send one test email with the current SMTP settings (ADR-092).

    make test-email TO=you@example.com
    # which runs, inside the worker container (so it uses the worker's settings):
    python -m app.mail.send_test you@example.com

With the default Docker Compose settings the email lands in Mailpit
(http://localhost:8025). With a real provider in .env it goes to the address given.
A failure is explained in terms of the .env settings to check. The password is never
printed.
"""

import asyncio
import re
import smtplib
import ssl
import sys
from collections.abc import Sequence

from app.config import Settings, get_settings
from app.mail import Mailer, MailNotConfiguredError, SmtpMailer, new_message

_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LOCAL_CATCHERS = {"mailpit", "localhost", "127.0.0.1"}


def _explain(error: Exception, s: Settings) -> str:
    where = f"{s.smtp_host}:{s.smtp_port}"
    reply = ""
    if isinstance(error, smtplib.SMTPResponseException):
        text = (
            error.smtp_error.decode(errors="replace")
            if isinstance(error.smtp_error, bytes)
            else str(error.smtp_error)
        )
        reply = f" (server said {error.smtp_code}: {text.strip()})"
    if isinstance(error, MailNotConfiguredError):
        return "SMTP_HOST is not set, so no email can be sent. Set it in .env (see the README)."
    if isinstance(error, smtplib.SMTPAuthenticationError):
        return (
            f"The server refused the login{reply}. Check SMTP_USERNAME and SMTP_PASSWORD. "
            "For Brevo: the SMTP login shown in its SMTP settings and an SMTP key, not an API key."
        )
    if isinstance(error, smtplib.SMTPSenderRefused):
        return (
            f"The server refused the sender {s.mail_from}{reply}. MAIL_FROM must be an address "
            "your provider lets you send from (for Brevo: a verified sender)."
        )
    if isinstance(error, smtplib.SMTPRecipientsRefused):
        return "The server refused the recipient address. Check the address and try another."
    if isinstance(error, smtplib.SMTPNotSupportedError):
        return f"The server at {where} doesn't support {s.smtp_security}. Check SMTP_SECURITY."
    if isinstance(error, ssl.SSLError | smtplib.SMTPServerDisconnected):
        return (
            f"The secure connection to {where} failed ({type(error).__name__}). SMTP_SECURITY must "
            "match the port: usually starttls for 587 and ssl for 465."
        )
    if isinstance(error, smtplib.SMTPResponseException):
        return f"The server rejected the email{reply}."
    if isinstance(error, OSError):
        return (
            f"Couldn't connect to {where} ({type(error).__name__}). Check SMTP_HOST and SMTP_PORT, "
            "and that the server is reachable from the worker container."
        )
    return f"Sending failed: {type(error).__name__}."


def run(argv: Sequence[str], settings: Settings, mailer: Mailer) -> int:
    """0 sent, 1 failed (explained), 2 wrong usage."""
    if len(argv) != 1 or not _ADDRESS.match(argv[0]):
        print("Usage: python -m app.mail.send_test you@example.com", file=sys.stderr)
        return 2
    to = argv[0]
    s = settings
    login = f"as {s.smtp_username}" if s.smtp_username else "without a login"
    print(
        f"Sending a test email to {to} through {s.smtp_host or '(no SMTP_HOST)'}:{s.smtp_port}, "
        f"security {s.smtp_security}, {login}, from {s.mail_from}."
    )
    message = new_message(
        to=to,
        subject="Hazwise test email",
        body=(
            "This is a test email from Hazwise.\n\n"
            "If you can read it, password reset emails will be delivered the same way.\n"
        ),
        settings=s,
    )
    try:
        asyncio.run(mailer.send(message))
    except Exception as error:
        print(f"Not sent. {_explain(error, s)}", file=sys.stderr)
        return 1
    if s.smtp_host in _LOCAL_CATCHERS and s.smtp_port == 1025:
        print("Sent to Mailpit. Open http://localhost:8025 to read it.")
    else:
        print(f"Sent. Check the inbox of {to}, and its spam folder.")
    return 0


def main() -> None:
    settings = get_settings()
    sys.exit(run(sys.argv[1:], settings, SmtpMailer(settings)))


if __name__ == "__main__":
    main()
