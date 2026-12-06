"""`make recode`: recompute every incident's activity and hazard codes (ADR-053).

Run after a taxonomy change (`make seed` does it too). Free and safe to repeat: only
incidents whose codes change are written.
"""

import asyncio

from app.config import get_settings
from app.db.session import get_engine, get_sessionmaker
from app.logging_config import configure_logging, get_logger
from app.risk.coding import recode_incidents


async def main() -> None:
    configure_logging(get_settings().log_level, json=False)
    async with get_sessionmaker()() as session:
        changed = await recode_incidents(session)
        await session.commit()
    get_logger("app.risk").info("recode_complete", incidents_changed=changed)
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(main())
