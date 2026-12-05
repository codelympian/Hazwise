"""Re-embed every document after an embedding-model change: `make reembed`.

Changing EMBEDDING_MODEL / EMBEDDING_REVISION makes stored vectors incomparable
with new query vectors, so every document must be re-chunked and re-embedded
with the new model. This marks all documents for reprocessing (across all
orgs: an operator task, not a user action) and queues them.
If the vector *dimension* changes, a migration is needed first.
"""

import asyncio

from arq import create_pool
from arq.connections import RedisSettings
from sqlalchemy import select, update

from app.config import get_settings
from app.db.models import Document
from app.db.models.document import DocumentStatus, reprocessable
from app.db.session import get_engine, get_sessionmaker
from app.logging_config import configure_logging, get_logger
from app.worker.queue import ArqJobQueue


async def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=False)
    log = get_logger("app.reembed")
    pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    queue = ArqJobQueue(pool)
    async with get_sessionmaker()() as session:
        ids = (
            (
                await session.execute(
                    update(Document)
                    .where(
                        reprocessable(settings.ingest_job_timeout_s)
                    )  # skip live jobs, include stale
                    .values(
                        status=DocumentStatus.UPLOADED.value, error=None, processing_started_at=None
                    )
                    .returning(Document.id)
                )
            )
            .scalars()
            .all()
        )
        await session.commit()
        for document_id in ids:
            await queue.enqueue_ingest(document_id)
        total = (await session.execute(select(Document.id))).scalars().all()
    await pool.aclose()
    await get_engine().dispose()
    log.info("reembed_queued", queued=len(ids), total=len(total), model=settings.embedding_model)


if __name__ == "__main__":
    asyncio.run(main())
