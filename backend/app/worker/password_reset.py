"""The password reset email job run by the Arq worker (ADR-091).

The API queues this job for every request it accepts, whether or not the email has an
account, so the API's response and timing say nothing about which emails exist. Here
the worker looks the user up and emails a link only to an active account.

What a second run does: it sends another email with a fresh link. Both links work
until one is used, and using either cancels the other, so a duplicate is harmless.
The email address and the link are never logged.
"""

import smtplib
from typing import Any

from arq.worker import Retry

from app.config import get_settings
from app.core.password_reset import create_password_reset_token
from app.db.repositories.users import find_user_by_email_for_login
from app.db.session import get_sessionmaker
from app.logging_config import get_logger
from app.mail import (
    Mailer,
    MailNotConfiguredError,
    SmtpMailer,
    is_temporary,
    password_reset_email,
)

# A temporary SMTP failure (connection, 4xx) is retried after 30 s, then 60 s; after
# the last try the person can ask again. A late email's link is valid for its full lifetime.
MAX_MAIL_TRIES = 3

_log = get_logger("app.worker.password_reset")


async def send_password_reset_email(ctx: dict[str, Any], email: str) -> str:
    settings = get_settings()
    log = _log.bind(job_id=ctx.get("job_id"))
    async with get_sessionmaker()() as session:
        user = await find_user_by_email_for_login(session, email)
    if user is None or not user.is_active:
        log.info("password_reset_no_account")
        return "no_account"

    token = create_password_reset_token(user, settings)
    # In the fragment, not the query: browsers never send it to a server or in a Referer.
    link = f"{settings.frontend_url.rstrip('/')}/reset-password#token={token}"
    message = password_reset_email(
        to=user.email, full_name=user.full_name, link=link, settings=settings
    )
    mailer: Mailer = ctx.get("mailer") or SmtpMailer(settings)
    try:
        await mailer.send(message)
    except MailNotConfiguredError:
        log.error("password_reset_mail_not_configured", user_id=str(user.id))
        return "not_configured"
    except (OSError, smtplib.SMTPException) as exc:
        job_try = int(ctx.get("job_try", 1))
        # A refused login or sender fails the same way next time: no retry (ADR-092).
        if is_temporary(exc) and job_try < MAX_MAIL_TRIES:
            log.warning(
                "password_reset_mail_retrying",
                user_id=str(user.id),
                job_try=job_try,
                error=type(exc).__name__,
            )
            raise Retry(defer=30 * job_try) from exc
        log.error(
            "password_reset_mail_failed",
            user_id=str(user.id),
            job_try=job_try,
            error=type(exc).__name__,
        )
        return "failed"
    log.info("password_reset_mail_sent", user_id=str(user.id))
    return "sent"
