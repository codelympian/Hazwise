"""Rate limits (ADR-092): per IP on the sign-in endpoints, per email for failed logins,
per user on the actions that cost money or CPU. Over a limit: 429 with Retry-After.

The rest of the suite runs with limits off (tests/conftest.py); these tests turn them on.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient, Response
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.core.rate import Rate
from app.main import app
from tests.helpers import TEST_PASSWORD, login, register

GENEROUS = Rate(count=1000, window_s=3600)


@pytest.fixture
def limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """Limits on, every one generous; a test tightens the one it checks."""
    settings = get_settings()
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    for name in type(settings).model_fields:
        if name.startswith("rate_limit_") and name != "rate_limit_enabled":
            monkeypatch.setattr(settings, name, GENEROUS)
    yield settings


@pytest.fixture(autouse=True)
async def _no_counters(_redis: Redis) -> AsyncIterator[None]:
    async def clear() -> None:
        async for key in _redis.scan_iter("ratelimit:*"):
            await _redis.delete(key)
        async for key in _redis.scan_iter("password-reset:*"):
            await _redis.delete(key)

    await clear()
    yield
    await clear()


async def attempt(client: AsyncClient, email: str, password: str) -> Response:
    return await client.post("/auth/login", json={"email": email, "password": password})


def assert_limited(response: Response) -> None:
    assert response.status_code == 429, response.text
    wait = int(response.headers["Retry-After"])
    assert 0 < wait <= 3600
    assert response.json()["detail"].startswith("Too many requests. Try again in ")


# ---------------------------------------------------------------- per IP


async def test_sign_in_attempts_are_limited_per_ip(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_login_ip = Rate(count=3, window_s=600)
    for _ in range(3):
        assert (await attempt(client, "x@example.com", "wrong-password")).status_code == 401

    assert_limited(await attempt(client, "x@example.com", "wrong-password"))


async def test_sign_up_is_limited_per_ip(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_register_ip = Rate(count=1, window_s=3600)
    await register(client, "first@example.com")
    client.cookies.clear()

    response = await client.post(
        "/auth/register",
        json={
            "org_name": "Second",
            "full_name": "S",
            "email": "second@example.com",
            "password": TEST_PASSWORD,
        },
    )
    assert_limited(response)


async def test_reset_requests_and_confirmations_are_limited_per_ip(
    client: AsyncClient, limits: Settings
) -> None:
    limits.rate_limit_password_reset_ip = Rate(count=1, window_s=900)
    limits.rate_limit_password_reset_confirm_ip = Rate(count=1, window_s=900)

    assert (
        await client.post("/auth/password-reset", json={"email": "a@example.com"})
    ).status_code == 202
    assert_limited(await client.post("/auth/password-reset", json={"email": "b@example.com"}))

    body = {"token": "garbage", "new_password": "long-enough-passphrase"}
    assert (await client.post("/auth/password-reset/confirm", json=body)).status_code == 400
    assert_limited(await client.post("/auth/password-reset/confirm", json=body))


# ---------------------------------------------------------------- per email, failures only


async def test_failed_logins_lock_that_email_only(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_login_email = Rate(count=2, window_s=600)
    await register(client, "target@example.com")
    await register(client, "other@example.com", org_name="Other")
    client.cookies.clear()

    for _ in range(2):
        assert (await attempt(client, "target@example.com", "wrong-password")).status_code == 401
    # Even the right password waits now: the guesser can't tell when they hit it.
    assert_limited(await attempt(client, "target@example.com", TEST_PASSWORD))
    assert (await attempt(client, "other@example.com", TEST_PASSWORD)).status_code == 200


async def test_unknown_emails_are_counted_like_real_ones(
    client: AsyncClient, limits: Settings
) -> None:
    limits.rate_limit_login_email = Rate(count=1, window_s=600)
    assert (await attempt(client, "nobody@example.com", "wrong-password")).status_code == 401
    assert_limited(await attempt(client, "nobody@example.com", "wrong-password"))


async def test_changing_the_case_of_the_email_counts_as_the_same_address(
    client: AsyncClient, limits: Settings
) -> None:
    limits.rate_limit_login_email = Rate(count=2, window_s=600)
    assert (await attempt(client, "Target@Example.com", "wrong-password")).status_code == 401
    assert (await attempt(client, "TARGET@example.COM", "wrong-password")).status_code == 401
    assert_limited(await attempt(client, "target@example.com", "wrong-password"))


async def test_parallel_guesses_cant_slip_past_the_email_lock(
    client: AsyncClient, limits: Settings
) -> None:
    # Guesses sent together must not all pass the check before any of them is counted.
    limits.rate_limit_login_email = Rate(count=2, window_s=600)
    responses = await asyncio.gather(
        *(attempt(client, "target@example.com", "wrong-password") for _ in range(6))
    )
    statuses = sorted(r.status_code for r in responses)
    assert statuses == [401, 401, 429, 429, 429, 429]


async def test_successful_logins_dont_count(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_login_email = Rate(count=1, window_s=600)
    await register(client, "ok@example.com")
    for _ in range(3):
        client.cookies.clear()
        await login(client, "ok@example.com")


# ---------------------------------------------------------------- per user


async def upload(client: AsyncClient, csrf: str, text: str) -> Response:
    return await client.post(
        "/documents",
        headers={"X-CSRF-Token": csrf},
        files={"file": ("notes.txt", f"Toolbox talk notes: {text}\n".encode() * 20, "text/plain")},
    )


async def test_costly_actions_are_limited_per_user(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_documents_user = Rate(count=1, window_s=3600)
    csrf = await register(client, "admin@example.com")
    created = await client.post(
        "/users",
        headers={"X-CSRF-Token": csrf},
        json={
            "full_name": "E",
            "email": "eng@example.com",
            "password": TEST_PASSWORD,
            "role": "engineer",
        },
    )
    assert created.status_code == 201

    assert (await upload(client, csrf, "first")).status_code == 201
    assert_limited(await upload(client, csrf, "second"))

    # Another user in the same org has their own allowance.
    client.cookies.clear()
    engineer_csrf = await login(client, "eng@example.com")
    assert (await upload(client, engineer_csrf, "third")).status_code == 201


def test_every_costly_endpoint_has_its_limit() -> None:
    expected = {
        ("POST", "/auth/login"): "login-ip",
        ("POST", "/auth/register"): "register-ip",
        ("POST", "/auth/password-reset"): "password-reset-ip",
        ("POST", "/auth/password-reset/confirm"): "password-reset-confirm-ip",
        ("POST", "/conversations/{conversation_id}/messages"): "assistant-user",
        ("POST", "/assessments/{assessment_id}/run"): "analysis-user",
        ("POST", "/documents"): "documents-user",
        ("POST", "/documents/{document_id}/reprocess"): "documents-user",
    }
    found: dict[tuple[str, str], str] = {}
    # FastAPI 0.165 keeps each included router whole: look inside it.
    routes = [
        inner
        for outer in app.routes
        for inner in getattr(getattr(outer, "original_router", None), "routes", [outer])
    ]
    for route in routes:
        if not isinstance(route, APIRoute):
            continue
        for dependency in route.dependant.dependencies:
            bucket = getattr(dependency.call, "rate_bucket", None)
            if bucket:
                for method in route.methods or ():
                    found[(method, route.path)] = bucket
    assert found == expected


# ---------------------------------------------------------------- switches and failures


async def test_limits_can_be_switched_off(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_login_ip = Rate(count=1, window_s=600)
    limits.rate_limit_enabled = False
    for _ in range(3):
        assert (await attempt(client, "x@example.com", "wrong-password")).status_code == 401


class BrokenRedis:
    def __getattr__(self, name: str) -> Any:
        async def fail(*args: Any, **kwargs: Any) -> Any:
            raise ConnectionError("redis unavailable")

        return fail

    def pipeline(self, *args: Any, **kwargs: Any) -> Any:
        raise ConnectionError("redis unavailable")


async def test_without_redis_requests_go_through(client: AsyncClient, limits: Settings) -> None:
    limits.rate_limit_login_ip = Rate(count=1, window_s=600)
    real = app.state.redis
    app.state.redis = BrokenRedis()
    try:
        for _ in range(3):
            assert (await attempt(client, "x@example.com", "wrong-password")).status_code == 401
    finally:
        app.state.redis = real
