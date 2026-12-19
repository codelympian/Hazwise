"""Password reset tokens (ADR-091): signed, short-lived, and single-use through a
fingerprint of the user's password hash and session version."""

import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from app.config import Settings, get_settings
from app.core.password_reset import (
    create_password_reset_token,
    decode_password_reset_token,
    token_matches_user,
)
from app.core.security import create_session_token, decode_session_token, new_csrf_token


@dataclass(frozen=True)
class FakeUser:
    id: uuid.UUID
    password_hash: str
    session_version: int
    is_active: bool = True


def a_user() -> FakeUser:
    return FakeUser(id=uuid.uuid4(), password_hash="$argon2id$v=19$m=65536$old", session_version=3)


def settings() -> Settings:
    return get_settings()


def test_a_fresh_token_names_its_user_and_matches_them() -> None:
    user = a_user()
    claims = decode_password_reset_token(create_password_reset_token(user, settings()), settings())

    assert claims is not None
    assert claims.user_id == user.id
    assert token_matches_user(claims, user, settings())


def test_the_token_stops_matching_once_the_password_changes() -> None:
    user = a_user()
    claims = decode_password_reset_token(create_password_reset_token(user, settings()), settings())
    assert claims is not None

    assert not token_matches_user(claims, replace(user, password_hash="$argon2id$new"), settings())
    assert not token_matches_user(claims, replace(user, session_version=4), settings())


def test_a_deactivated_user_cannot_use_a_token() -> None:
    user = a_user()
    claims = decode_password_reset_token(create_password_reset_token(user, settings()), settings())
    assert claims is not None

    assert not token_matches_user(claims, replace(user, is_active=False), settings())


def test_a_token_for_one_user_does_not_match_another() -> None:
    user, other = a_user(), a_user()
    claims = decode_password_reset_token(create_password_reset_token(user, settings()), settings())
    assert claims is not None

    assert not token_matches_user(
        claims, replace(other, password_hash=user.password_hash), settings()
    )


def test_an_expired_token_is_refused() -> None:
    lifetime = timedelta(minutes=settings().password_reset_expire_minutes)
    issued = datetime.now(UTC) - lifetime - timedelta(seconds=1)
    token = create_password_reset_token(a_user(), settings(), now=issued)

    assert decode_password_reset_token(token, settings()) is None


def test_a_tampered_or_foreign_token_is_refused() -> None:
    token = create_password_reset_token(a_user(), settings())
    other_secret = settings().model_copy(update={"jwt_secret": "another-secret-0123456789abcdef"})

    assert decode_password_reset_token(token[:-2] + "xx", settings()) is None
    assert decode_password_reset_token(token, other_secret) is None
    assert decode_password_reset_token("not-a-token", settings()) is None


def test_session_and_reset_tokens_cannot_stand_in_for_each_other() -> None:
    user = a_user()
    session_token = create_session_token(
        user.id, new_csrf_token(), settings(), user.session_version
    )
    reset_token = create_password_reset_token(user, settings())

    assert decode_password_reset_token(session_token, settings()) is None
    assert decode_session_token(reset_token, settings()) is None
