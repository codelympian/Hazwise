"""Password reset tokens for the emailed link (ADR-091).

A reset token is a signed JWT, and the server stores nothing for it:
- It names the user and expires after PASSWORD_RESET_EXPIRE_MINUTES.
- It carries a fingerprint of the user's password hash and session version. Resetting
  or changing the password changes both, so every link issued before that stops
  working: a link works once, and a password change in Settings cancels open links.
- It is signed with a key derived from JWT_SECRET for this purpose only, and has its
  own audience, so a reset token is never accepted as a session and a session token is
  never accepted as a reset token.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import jwt

from app.config import Settings

_AUDIENCE = "hazwise:password-reset"


class ResettableUser(Protocol):
    @property
    def id(self) -> uuid.UUID: ...
    @property
    def password_hash(self) -> str: ...
    @property
    def session_version(self) -> int: ...
    @property
    def is_active(self) -> bool: ...


@dataclass(frozen=True)
class ResetClaims:
    user_id: uuid.UUID
    fingerprint: str


def _signing_key(settings: Settings) -> bytes:
    # A key of its own, derived from the one secret, so session and reset tokens never mix.
    return hmac.new(settings.jwt_secret.encode(), b"password-reset", hashlib.sha256).digest()


def _fingerprint(user: ResettableUser, settings: Settings) -> str:
    state = f"{user.id}|{user.password_hash}|{user.session_version}".encode()
    return hmac.new(_signing_key(settings), state, hashlib.sha256).hexdigest()


def create_password_reset_token(
    user: ResettableUser, settings: Settings, *, now: datetime | None = None
) -> str:
    issued = now or datetime.now(UTC)
    payload = {
        "sub": str(user.id),
        "aud": _AUDIENCE,
        "fp": _fingerprint(user, settings),
        "iat": issued,
        "exp": issued + timedelta(minutes=settings.password_reset_expire_minutes),
    }
    return jwt.encode(payload, _signing_key(settings), algorithm="HS256")


def decode_password_reset_token(token: str, settings: Settings) -> ResetClaims | None:
    """The claims, or None if the token is invalid, expired, tampered with or not a reset token."""
    try:
        payload = jwt.decode(
            token,
            _signing_key(settings),
            algorithms=["HS256"],  # pinned: never trust the token's own "alg"
            audience=_AUDIENCE,
            options={"require": ["sub", "aud", "fp", "exp"]},
        )
        return ResetClaims(user_id=uuid.UUID(payload["sub"]), fingerprint=str(payload["fp"]))
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


def token_matches_user(claims: ResetClaims, user: ResettableUser, settings: Settings) -> bool:
    """True only for the same active user whose password hasn't changed since the token was made."""
    return (
        user.is_active
        and claims.user_id == user.id
        and hmac.compare_digest(claims.fingerprint, _fingerprint(user, settings))
    )
