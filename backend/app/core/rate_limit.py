"""Rate limits counted in Redis (ADR-092).

Each limit has a bucket ("login-ip", "assistant-user", ...) and counts requests per
identity (an IP address, an email, a user id) in fixed windows: the key for 20/10m
lives for one 10-minute window, then a new count starts. That allows a burst of up to
twice the limit across a window boundary, which is fine for these limits.

Identities are hashed in the keys, so Redis holds no email or IP addresses. If Redis
is down, the request goes through and a warning is logged: a limiter outage shouldn't
take sign-in down with it.

Over a limit the API answers 429 with Retry-After (seconds) and a plain message.
"""

import hashlib
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.core.deps import AuthState, get_auth
from app.core.rate import Rate, describe_wait
from app.logging_config import get_logger

_log = get_logger(__name__)


def too_many_requests(retry_after: int) -> HTTPException:
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        detail=f"Too many requests. Try again in {describe_wait(retry_after)}.",
        headers={"Retry-After": str(retry_after)},
    )


def _window(bucket: str, identity: str, rate: Rate, now: float) -> tuple[str, int]:
    """The counter's key for the current window, and the seconds until the window ends."""
    index = int(now // rate.window_s)
    digest = hashlib.sha256(identity.encode()).hexdigest()[:32]
    retry_after = max(1, math.ceil((index + 1) * rate.window_s - now))
    return f"ratelimit:{bucket}:{digest}:{index}", retry_after


def _active(rate: Rate, settings: Settings) -> bool:
    return settings.rate_limit_enabled and rate.enabled


async def hit(
    redis: Any,
    bucket: str,
    identity: str,
    rate: Rate,
    settings: Settings,
    *,
    now: float | None = None,
) -> str | None:
    """Count this request, and refuse it (429) once the window's count is over the limit.

    Returns the counter's key, so a caller that counts only failures can refund() a
    success; None when nothing was counted (limit off, or Redis unavailable). Counting
    first, in one INCR, is what stops parallel requests all slipping under the limit.
    """
    if not _active(rate, settings):
        return None
    key, retry_after = _window(bucket, identity, rate, time.time() if now is None else now)
    try:
        async with redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, rate.window_s + 1)
            count, _ = await pipe.execute()
    except Exception as exc:
        _log.warning("rate_limit_unavailable", bucket=bucket, error=type(exc).__name__)
        return None
    if int(count) > rate.count:
        _log.info("rate_limited", bucket=bucket, retry_after=retry_after)
        raise too_many_requests(retry_after)
    return key


async def refund(redis: Any, key: str | None) -> None:
    """Take back one count from hit(), e.g. for a sign-in that succeeded."""
    if key is None:
        return
    try:
        await redis.decr(key)
    except Exception as exc:
        _log.warning("rate_limit_unavailable", error=type(exc).__name__)


def client_ip(request: Request) -> str:
    """The connecting address. Behind a reverse proxy, run uvicorn with --proxy-headers and
    --forwarded-allow-ips so this is the visitor's address, not the proxy's (ADR-092)."""
    return request.client.host if request.client else "unknown"


Limiter = Callable[..., Awaitable[None]]


def limit_per_ip(bucket: str, setting: str) -> Limiter:
    """A route dependency counting requests per client IP against Settings.<setting>."""

    async def dependency(request: Request, settings: Settings = Depends(get_settings)) -> None:
        rate: Rate = getattr(settings, setting)
        await hit(request.app.state.redis, bucket, client_ip(request), rate, settings)

    dependency.rate_bucket = bucket  # type: ignore[attr-defined]
    return dependency


def limit_per_user(bucket: str, setting: str) -> Limiter:
    """A route dependency counting requests per signed-in user against Settings.<setting>.
    It runs after authentication, so an anonymous request is refused (401) uncounted."""

    async def dependency(
        request: Request,
        auth: AuthState = Depends(get_auth),
        settings: Settings = Depends(get_settings),
    ) -> None:
        rate: Rate = getattr(settings, setting)
        await hit(request.app.state.redis, bucket, str(auth.user.id), rate, settings)

    dependency.rate_bucket = bucket  # type: ignore[attr-defined]
    return dependency
