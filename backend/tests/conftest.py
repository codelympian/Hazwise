"""Shared test setup. No database here: unit tests must run without Postgres or Redis.

- tests/unit/:        pure tests. Some load the local model files (tokenizer limits,
                      the synthetic corpus), but none touches Postgres or Redis.
                      Run them alone with `make test-unit`.
- tests/integration/: tests against real Postgres and Redis. Their fixtures live in
                      tests/integration/conftest.py, and every test there is marked `db`.

The environment is set before the app is imported, so the app reads test settings.
"""

import os
import tempfile

import pytest
from sqlalchemy.engine import make_url

from app.config import Settings, get_settings

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or make_url(Settings().database_url).set(
    database="hazwise_test"
).render_as_string(hide_password=False)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["APP_ENV"] = "test"
os.environ["LOG_JSON"] = "false"
os.environ["JWT_SECRET"] = "test-secret-not-for-production-use-0123456789"
# Tests never call a paid LLM API, even if the developer's .env selects one.
os.environ["LLM_PROVIDER"] = "mock"
os.environ["ANTHROPIC_API_KEY"] = ""
os.environ["OPENAI_API_KEY"] = ""
# Rate limits are off, so tests can sign in and upload freely; test_rate_limits.py
# turns them on (ADR-092).
os.environ["RATE_LIMIT_ENABLED"] = "false"
# Uploaded files go to a throwaway folder, never the dev storage.
os.environ["STORAGE_LOCAL_PATH"] = tempfile.mkdtemp(prefix="hazwise-test-storage-")
get_settings.cache_clear()

from app.embeddings.fastembed_provider import FastEmbedProvider  # noqa: E402


@pytest.fixture(scope="session")
def embedder() -> FastEmbedProvider:
    """The real pinned model. Fails (never skips) if it hasn't been downloaded, so the
    chunk-size limit test can't silently pass in CI."""
    return FastEmbedProvider(get_settings())
