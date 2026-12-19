"""The password reset email (ADR-091) and the SMTP mailer's configuration guard."""

import pytest

from app.config import get_settings
from app.mail import MailNotConfiguredError, SmtpMailer, password_reset_email

LINK = "http://localhost:3000/reset-password#token=abc.def.ghi"


def test_the_reset_email_carries_the_link_and_says_how_long_it_lasts() -> None:
    message = password_reset_email(
        to="ada@example.com", full_name="Ada Lovelace", link=LINK, settings=get_settings()
    )

    assert message["To"] == "ada@example.com"
    assert message["From"] == get_settings().mail_from
    assert message["Subject"] == "Reset your Hazwise password"
    body = message.get_content()
    assert LINK in body
    assert "Ada Lovelace" in body
    assert f"{get_settings().password_reset_expire_minutes} minutes" in body
    # The token travels in the body only, never in a header that relays might log.
    assert all("abc.def.ghi" not in str(value) for value in message.values())


async def test_without_an_smtp_host_nothing_is_sent() -> None:
    settings = get_settings().model_copy(update={"smtp_host": ""})
    message = password_reset_email(
        to="ada@example.com", full_name="Ada", link=LINK, settings=settings
    )

    with pytest.raises(MailNotConfiguredError):
        await SmtpMailer(settings).send(message)
