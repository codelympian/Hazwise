"""Rate limit values from .env, like RATE_LIMIT_LOGIN_IP=20/10m (ADR-092)."""

import pytest

from app.core.rate import Rate, describe_wait, parse_rate


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("20/10m", Rate(count=20, window_s=600)),
        ("5/h", Rate(count=5, window_s=3600)),
        ("60/1h", Rate(count=60, window_s=3600)),
        ("10/30s", Rate(count=10, window_s=30)),
        (" 3 / 1d ", Rate(count=3, window_s=86400)),
        ("off", Rate(count=0, window_s=1)),
        ("0/1m", Rate(count=0, window_s=60)),
    ],
)
def test_parses_count_per_period(text: str, expected: Rate) -> None:
    assert parse_rate(text) == expected


@pytest.mark.parametrize("text", ["", "20", "20/", "/10m", "abc/1m", "5/10x", "-1/1m", "5/0m"])
def test_refuses_anything_else(text: str) -> None:
    with pytest.raises(ValueError, match="like 20/10m"):
        parse_rate(text)


def test_zero_means_no_limit() -> None:
    assert not parse_rate("off").enabled
    assert parse_rate("1/1m").enabled


@pytest.mark.parametrize(
    ("seconds", "words"),
    [(1, "1 second"), (45, "45 seconds"), (60, "1 minute"), (61, "2 minutes"), (600, "10 minutes")],
)
def test_describes_the_wait_in_plain_words(seconds: int, words: str) -> None:
    assert describe_wait(seconds) == words


def test_limits_load_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # .env values arrive as plain strings such as "3/m"; startup must not crash on them.
    from app.config import Settings

    monkeypatch.setenv("RATE_LIMIT_LOGIN_IP", "3/m")
    monkeypatch.setenv("RATE_LIMIT_ASSISTANT_USER", "off")

    settings = Settings()

    assert settings.rate_limit_login_ip == Rate(3, 60)
    assert not settings.rate_limit_assistant_user.enabled
