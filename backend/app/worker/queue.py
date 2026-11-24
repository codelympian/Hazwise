"""A thin job-queue interface, so the API doesn't depend on Arq directly (and tests can fake it)."""

import uuid
from typing import Protocol

from arq.connections import ArqRedis

INGEST_TASK = "ingest_document"


class JobQueue(Protocol):
    async def enqueue_ingest(self, document_id: uuid.UUID) -> None: ...


class ArqJobQueue:
    def __init__(self, pool: ArqRedis) -> None:
        self.pool = pool

    async def enqueue_ingest(self, document_id: uuid.UUID) -> None:
        await self.pool.enqueue_job(INGEST_TASK, str(document_id))
