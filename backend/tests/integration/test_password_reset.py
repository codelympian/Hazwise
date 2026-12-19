"""Forgot password: request a link, the worker emails it, the link sets a new password (ADR-091)."""

import re
import smtplib
from collections.abc import AsyncIterator

import pytest
from arq.worker import Retry
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.worker.password_reset import send_password_reset_email
from tests.helpers import TEST_PASSWORD, FakeMailer, FakeQueue, login, register

NEW_PASSWORD = "a-fresh-passphrase-after-reset"
_LINK = re.compile(r"(\S+/reset-password#token=(\S+))")


@pytest.fixture(autouse=True)
async def _no_cooldowns(_redis: Redis) -> AsyncIterator[None]:
    """Cooldown keys live in the real Redis; start every test without them."""

    async def clear() -> None:
        async for key in _redis.scan_iter("password-reset:*"):
            await _redis.delete(key)

    await clear()
    yield
    await clear()


async def ask_for_reset(client: AsyncClient, email: str) -> int:
    return (await client.post("/auth/password-reset", json={"email": email})).status_code


async def emailed_token(email: str) -> str:
    """Run the worker job for `email` and return the token from the link it sent."""
    mailer = FakeMailer()
    assert await send_password_reset_email({"mailer": mailer, "job_try": 1}, email) == "sent"
    assert len(mailer.sent) == 1
    found = _LINK.search(mailer.sent[0].get_content())
    assert found is not None
    return found.group(2)


async def confirm(client: AsyncClient, token: str, password: str = NEW_PASSWORD) -> int:
    response = await client.post(
        "/auth/password-reset/confirm", json={"token": token, "new_password": password}
    )
    return response.status_code


# ---------------------------------------------------------------- asking for a link


async def test_asking_queues_an_email_job_and_looks_the_same_for_unknown_emails(
    client: AsyncClient, queue: FakeQueue
) -> None:
    await register(client, "known@example.com")
    client.cookies.clear()

    known = await client.post("/auth/password-reset", json={"email": "Known@Example.com"})
    unknown = await client.post("/auth/password-reset", json={"email": "nobody@example.com"})

    assert known.status_code == unknown.status_code == 202
    assert known.content == unknown.content
    # The worker decides whether an account exists, so the API does the same work for both.
    assert queue.password_reset_jobs == ["known@example.com", "nobody@example.com"]


async def test_one_email_per_address_per_cooldown(client: AsyncClient, queue: FakeQueue) -> None:
    assert await ask_for_reset(client, "a@example.com") == 202
    assert await ask_for_reset(client, "a@example.com") == 202
    assert await ask_for_reset(client, "b@example.com") == 202

    assert queue.password_reset_jobs == ["a@example.com", "b@example.com"]


async def test_a_queue_outage_is_a_503_and_doesnt_start_the_cooldown(
    client: AsyncClient, queue: FakeQueue
) -> None:
    queue.broken = True
    assert await ask_for_reset(client, "a@example.com") == 503

    queue.broken = False
    assert await ask_for_reset(client, "a@example.com") == 202
    assert queue.password_reset_jobs == ["a@example.com"]


async def test_an_invalid_email_is_refused(client: AsyncClient, queue: FakeQueue) -> None:
    assert await ask_for_reset(client, "not-an-email") == 422
    assert queue.password_reset_jobs == []


# ---------------------------------------------------------------- the worker job


async def test_the_link_sets_a_new_password_and_ends_every_session(client: AsyncClient) -> None:
    await register(client, "reset@example.com")  # this client stays signed in
    token = await emailed_token("reset@example.com")

    assert await confirm(client, token) == 204

    assert (await client.get("/auth/me")).status_code == 401  # the old session ended
    client.cookies.clear()
    old = await client.post(
        "/auth/login", json={"email": "reset@example.com", "password": TEST_PASSWORD}
    )
    assert old.status_code == 401
    await login(client, "reset@example.com", NEW_PASSWORD)


async def test_no_email_for_unknown_or_deactivated_accounts(
    client: AsyncClient, session: AsyncSession
) -> None:
    await register(client, "gone@example.com")
    await session.execute(
        update(User).where(User.email == "gone@example.com").values(is_active=False)
    )
    await session.commit()
    mailer = FakeMailer()

    assert await send_password_reset_email({"mailer": mailer}, "nobody@example.com") == "no_account"
    assert await send_password_reset_email({"mailer": mailer}, "gone@example.com") == "no_account"
    assert mailer.sent == []


async def test_a_link_works_once(client: AsyncClient) -> None:
    await register(client, "once@example.com")
    token = await emailed_token("once@example.com")

    assert await confirm(client, token) == 204
    assert await confirm(client, token, "yet-another-passphrase") == 400
    client.cookies.clear()
    await login(client, "once@example.com", NEW_PASSWORD)


async def test_changing_the_password_cancels_an_open_link(client: AsyncClient) -> None:
    csrf = await register(client, "change@example.com")
    token = await emailed_token("change@example.com")
    changed = await client.post(
        "/auth/password",
        headers={"X-CSRF-Token": csrf},
        json={"current_password": TEST_PASSWORD, "new_password": "changed-in-settings"},
    )
    assert changed.status_code == 200

    assert await confirm(client, token) == 400


async def test_a_bad_token_or_a_short_password_is_refused(client: AsyncClient) -> None:
    await register(client, "bad@example.com")
    token = await emailed_token("bad@example.com")

    response = await client.post(
        "/auth/password-reset/confirm", json={"token": "garbage", "new_password": NEW_PASSWORD}
    )
    assert response.status_code == 400
    assert response.json()["detail"] == (
        "This reset link is invalid or has expired. Ask for a new one."
    )
    assert await confirm(client, token, "short") == 422
    assert await confirm(client, token) == 204  # neither refusal used up the link


async def test_a_mail_outage_is_retried_then_given_up(client: AsyncClient) -> None:
    await register(client, "retry@example.com")
    mailer = FakeMailer(error=ConnectionRefusedError("smtp down"))

    with pytest.raises(Retry):
        await send_password_reset_email({"mailer": mailer, "job_try": 1}, "retry@example.com")
    assert (
        await send_password_reset_email({"mailer": mailer, "job_try": 3}, "retry@example.com")
        == "failed"
    )


async def test_a_permanent_mail_failure_is_not_retried(client: AsyncClient) -> None:
    await register(client, "refused@example.com")
    mailer = FakeMailer(error=smtplib.SMTPAuthenticationError(535, b"bad credentials"))

    # A wrong SMTP password won't be right in 30 s either: stop at once (ADR-092).
    result = await send_password_reset_email(
        {"mailer": mailer, "job_try": 1}, "refused@example.com"
    )
    assert result == "failed"


async def test_without_smtp_settings_the_job_stops_without_retrying(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.config import get_settings

    await register(client, "nosmtp@example.com")
    monkeypatch.setattr(get_settings(), "smtp_host", "")

    assert await send_password_reset_email({"job_try": 1}, "nosmtp@example.com") == "not_configured"
