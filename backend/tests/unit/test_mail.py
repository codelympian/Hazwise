"""Outgoing email (ADR-091, ADR-092): the reset message, the SMTP connection modes,
which failures are worth retrying, and the test-email command."""

import smtplib
from email.message import EmailMessage
from typing import Any, ClassVar

import pytest
from pydantic import SecretStr

from app.config import Settings, get_settings
from app.mail import MailNotConfiguredError, SmtpMailer, is_temporary, password_reset_email
from app.mail.send_test import run as send_test

LINK = "http://localhost:3000/reset-password#token=abc.def.ghi"


def smtp_settings(**changes: Any) -> Settings:
    # model_copy doesn't validate, so wrap the password as the settings would.
    if "smtp_password" in changes:
        changes["smtp_password"] = SecretStr(changes["smtp_password"])
    return get_settings().model_copy(
        update={"smtp_host": "smtp.example.com", "smtp_port": 587, **changes}
    )


def a_message(settings: Settings | None = None) -> EmailMessage:
    return password_reset_email(
        to="ada@example.com",
        full_name="Ada Lovelace",
        link=LINK,
        settings=settings or get_settings(),
    )


# ---------------------------------------------------------------- the message


def test_the_reset_email_carries_the_link_and_says_how_long_it_lasts() -> None:
    message = a_message()

    assert message["To"] == "ada@example.com"
    assert message["From"] == get_settings().mail_from
    assert message["Subject"] == "Reset your Hazwise password"
    body = message.get_content()
    assert LINK in body
    assert "Ada Lovelace" in body
    assert f"{get_settings().password_reset_expire_minutes} minutes" in body
    # The token travels in the body only, never in a header that relays might log.
    assert all("abc.def.ghi" not in str(value) for value in message.values())


def test_the_message_has_the_headers_spam_filters_expect() -> None:
    message = a_message(
        get_settings().model_copy(update={"mail_from": "Hazwise <reset@hazwise.example>"})
    )

    assert message["Date"]
    assert message["Message-ID"].endswith("@hazwise.example>")


# ---------------------------------------------------------------- connecting


class FakeSMTP:
    """Stands in for smtplib.SMTP / SMTP_SSL and records what the mailer did."""

    instances: ClassVar[list["FakeSMTP"]] = []

    def __init__(self, host: str, port: int, timeout: float, **kwargs: Any) -> None:
        self.host, self.port, self.timeout = host, port, timeout
        self.ssl = "context" in kwargs
        self.calls: list[str] = []
        FakeSMTP.instances.append(self)

    def __enter__(self) -> "FakeSMTP":
        return self

    def __exit__(self, *args: object) -> None:
        self.calls.append("quit")

    def starttls(self, **kwargs: Any) -> None:
        self.calls.append("starttls")

    def login(self, user: str, password: str) -> None:
        self.calls.append(f"login {user} {password}")

    def send_message(self, message: EmailMessage) -> None:
        self.calls.append("send")


@pytest.fixture
def fake_smtp(monkeypatch: pytest.MonkeyPatch) -> list[FakeSMTP]:
    FakeSMTP.instances = []
    monkeypatch.setattr("app.mail.smtplib.SMTP", FakeSMTP)
    monkeypatch.setattr("app.mail.smtplib.SMTP_SSL", FakeSMTP)
    return FakeSMTP.instances


async def test_starttls_upgrades_the_connection_before_logging_in(
    fake_smtp: list[FakeSMTP],
) -> None:
    settings = smtp_settings(smtp_security="starttls", smtp_username="user", smtp_password="key")
    await SmtpMailer(settings).send(a_message(settings))

    (smtp,) = fake_smtp
    assert not smtp.ssl
    assert smtp.calls == ["starttls", "login user key", "send", "quit"]


async def test_ssl_connects_encrypted_from_the_start(fake_smtp: list[FakeSMTP]) -> None:
    settings = smtp_settings(
        smtp_security="ssl", smtp_port=465, smtp_username="user", smtp_password="key"
    )
    await SmtpMailer(settings).send(a_message(settings))

    (smtp,) = fake_smtp
    assert smtp.ssl and smtp.port == 465
    assert smtp.calls == ["login user key", "send", "quit"]


async def test_a_local_server_without_login_gets_neither_tls_nor_login(
    fake_smtp: list[FakeSMTP],
) -> None:
    settings = smtp_settings(smtp_host="mailpit", smtp_port=1025, smtp_security="none")
    await SmtpMailer(settings).send(a_message(settings))

    assert fake_smtp[0].calls == ["send", "quit"]


async def test_without_an_smtp_host_nothing_is_sent() -> None:
    settings = get_settings().model_copy(update={"smtp_host": ""})
    with pytest.raises(MailNotConfiguredError):
        await SmtpMailer(settings).send(a_message(settings))


@pytest.mark.parametrize(
    ("error", "temporary"),
    [
        (ConnectionRefusedError("down"), True),
        (TimeoutError("slow"), True),
        (smtplib.SMTPServerDisconnected("gone"), True),
        (smtplib.SMTPResponseException(451, b"try later"), True),
        (smtplib.SMTPAuthenticationError(535, b"bad credentials"), False),
        (smtplib.SMTPSenderRefused(550, b"sender not verified", "reset@x.example"), False),
        (smtplib.SMTPRecipientsRefused({"a@x.example": (550, b"no such user")}), False),
        (smtplib.SMTPDataError(554, b"rejected"), False),
    ],
)
def test_only_temporary_failures_are_worth_retrying(error: Exception, temporary: bool) -> None:
    assert is_temporary(error) is temporary


# ---------------------------------------------------------------- make test-email


class RecordingMailer:
    def __init__(self, error: Exception | None = None) -> None:
        self.sent: list[EmailMessage] = []
        self.error = error

    async def send(self, message: EmailMessage) -> None:
        if self.error:
            raise self.error
        self.sent.append(message)


def test_the_test_email_command_sends_and_points_at_mailpit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = smtp_settings(smtp_host="mailpit", smtp_port=1025, smtp_security="none")
    mailer = RecordingMailer()

    assert send_test(["you@example.com"], settings, mailer) == 0

    (message,) = mailer.sent
    assert message["To"] == "you@example.com"
    assert message["Subject"] == "Hazwise test email"
    out = capsys.readouterr().out
    assert "mailpit:1025" in out
    assert "http://localhost:8025" in out


def test_the_test_email_command_explains_a_failure_without_the_password(
    capsys: pytest.CaptureFixture[str],
) -> None:
    settings = smtp_settings(
        smtp_security="starttls", smtp_username="user", smtp_password="s3cret-key"
    )
    mailer = RecordingMailer(smtplib.SMTPAuthenticationError(535, b"bad credentials"))

    assert send_test(["you@example.com"], settings, mailer) == 1

    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert "SMTP_USERNAME" in output and "SMTP_PASSWORD" in output
    assert "s3cret-key" not in output


def test_the_test_email_command_needs_one_address(capsys: pytest.CaptureFixture[str]) -> None:
    assert send_test([], smtp_settings(), RecordingMailer()) == 2
    assert send_test(["not-an-email"], smtp_settings(), RecordingMailer()) == 2


# ---------------------------------------------------------------- production settings


def production(**changes: Any) -> Settings:
    values = {
        "app_env": "production",
        "jwt_secret": "a-long-production-secret-0123456789abcdef",
        "frontend_url": "https://hazwise.example",
        **changes,
    }
    return Settings(**values)


def test_production_refuses_a_password_sent_unencrypted() -> None:
    with pytest.raises(ValueError, match="SMTP_SECURITY"):
        production(smtp_host="smtp.example.com", smtp_username="user", smtp_security="none")
    production(smtp_host="smtp.example.com", smtp_username="user", smtp_security="starttls")


def test_production_refuses_reset_links_to_localhost() -> None:
    with pytest.raises(ValueError, match="FRONTEND_URL"):
        production(frontend_url="http://localhost:3000")
