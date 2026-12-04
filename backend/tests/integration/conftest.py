"""Integration fixtures: a real Postgres test database (never SQLite, never the dev DB).

Migrations run once per session (down to base, then up to head), so the migration
is tested too. Each test starts from empty tables. Every test in this folder is
marked `db`, so `pytest -m "not db"` (or `make test-unit`) skips them all.
"""

from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from alembic import command
from app.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.main import app
from tests.helpers import FakeQueue

_HERE = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if _HERE in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.db)


@pytest.fixture(scope="session", autouse=True)
def _migrated_database() -> Iterator[None]:
    """Sync fixture: Alembic's env.py runs its own event loop via asyncio.run()."""
    config = Config(str(_HERE.parents[1] / "alembic.ini"))
    # tests/conftest.py already pointed DATABASE_URL at the safeops_test database.
    config.attributes["database_url"] = get_settings().database_url
    command.downgrade(config, "base")
    command.upgrade(config, "head")
    yield


@pytest.fixture(autouse=True)
async def _clean_tables() -> AsyncIterator[None]:
    async with get_engine().begin() as conn:
        await conn.execute(text("TRUNCATE organizations, users RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as db_session:
        yield db_session


@pytest.fixture(scope="session")
async def _redis() -> AsyncIterator[Redis]:
    client = Redis.from_url(get_settings().redis_url)
    yield client
    await client.aclose()


@pytest.fixture
def queue() -> FakeQueue:
    return FakeQueue()


@pytest.fixture
async def client(_redis: Redis, queue: FakeQueue) -> AsyncIterator[AsyncClient]:
    # ASGITransport doesn't run the lifespan, so attach what it would have created.
    app.state.redis = _redis
    app.state.queue = queue
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as c:
        yield c
