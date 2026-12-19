"""A thin job-queue interface, so the API doesn't depend on Arq directly (and tests can fake it)."""

import uuid
from typing import Protocol

from arq.connections import ArqRedis

INGEST_TASK = "ingest_document"
ANALYSE_TASK = "analyse_assessment"  # app/worker/assess.py
PASSWORD_RESET_TASK = "send_password_reset_email"  # noqa: S105 - a task name, not a secret


class JobQueue(Protocol):
    async def enqueue_ingest(self, document_id: uuid.UUID) -> None: ...

    async def enqueue_analysis(self, assessment_id: uuid.UUID) -> None: ...

    async def enqueue_password_reset(self, email: str) -> None: ...


class ArqJobQueue:
    def __init__(self, pool: ArqRedis) -> None:
        self.pool = pool

    async def enqueue_ingest(self, document_id: uuid.UUID) -> None:
        await self.pool.enqueue_job(INGEST_TASK, str(document_id))

    async def enqueue_analysis(self, assessment_id: uuid.UUID) -> None:
        # No job ID: the run's claim makes a duplicate delivery a no-op (ADR-063).
        await self.pool.enqueue_job(ANALYSE_TASK, str(assessment_id))

    async def enqueue_password_reset(self, email: str) -> None:
        # No job ID: the API's cooldown already limits one address to one job a minute.
        await self.pool.enqueue_job(PASSWORD_RESET_TASK, email)
