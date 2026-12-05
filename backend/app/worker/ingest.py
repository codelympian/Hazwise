"""The ingestion task run by the Arq worker."""

import uuid
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models.document import Document, DocumentStatus, stale_processing
from app.db.session import get_sessionmaker
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.pipeline import ingest
from app.ingestion.types import IngestionError
from app.logging_config import get_logger
from app.storage.local import get_storage
from app.worker.extract import enqueue_extraction

_log = get_logger("app.worker.ingest")
MODEL_MISSING = (
    "The embedding model isn't available on the worker. "
    "An administrator needs to run `make download-models`, then reprocess this document."
)


def chunker_from_settings(counter: Any) -> Chunker:
    settings = get_settings()
    return Chunker(
        counter,
        ChunkingConfig(
            target_tokens=settings.chunk_target_tokens,
            overlap_ratio=settings.chunk_overlap_ratio,
            max_tokens=settings.embedding_max_tokens,
        ),
    )


async def claim(session: AsyncSession, document_id: uuid.UUID) -> Document | None:
    """Atomically move uploaded (or stale processing) → processing, stamping the start time.

    If another worker holds a *fresh* claim, or a duplicate job already finished it,
    nothing matches and the job does nothing: idempotent. A claim older than the job
    timeout belongs to a dead job, so it may be taken over (ADR-033).
    """
    timeout = get_settings().ingest_job_timeout_s
    result = await session.execute(
        update(Document)
        .where(
            Document.id == document_id,
            or_(Document.status == DocumentStatus.UPLOADED.value, stale_processing(timeout)),
        )
        .values(
            status=DocumentStatus.PROCESSING.value, error=None, processing_started_at=func.now()
        )
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none()


async def find_stale(session: AsyncSession) -> list[uuid.UUID]:
    """Documents stuck in `processing` past the job timeout (their worker died)."""
    timeout = get_settings().ingest_job_timeout_s
    rows = await session.execute(select(Document.id).where(stale_processing(timeout)))
    return list(rows.scalars())


async def recover_stale_documents(ctx: dict[str, Any]) -> int:
    """Cron task (every 5 min, and at startup): re-queue documents whose job died.

    The re-queued job's claim takes the stale row over. Fresh claims are left alone.
    """
    async with get_sessionmaker()() as session:
        stale = await find_stale(session)
    for document_id in stale:
        await ctx["redis"].enqueue_job("ingest_document", str(document_id))
    if stale:
        _log.warning("stale_documents_requeued", count=len(stale), ids=[str(i) for i in stale])
    return len(stale)


async def mark_failed(session: AsyncSession, document_id: uuid.UUID, reason: str) -> None:
    await session.rollback()
    await session.execute(
        update(Document)
        .where(Document.id == document_id)
        .values(status=DocumentStatus.FAILED.value, error=reason[:1000])
    )
    await session.commit()


async def ingest_document(ctx: dict[str, Any], document_id: str) -> str:
    # The job carries only an ID the API generated. The worker acts as the system
    # within the document's own org, and never across orgs.
    doc_id = uuid.UUID(document_id)
    async with get_sessionmaker()() as session:
        document = await claim(session, doc_id)
        if document is None:
            _log.info("ingest_skipped", document_id=document_id)
            return "skipped"
        log = _log.bind(
            document_id=document_id, org_id=str(document.org_id), job_id=ctx.get("job_id")
        )
        try:
            embedder = ctx.get("embedder")
            if embedder is None:
                raise IngestionError(MODEL_MISSING)
            data = get_storage().get(document.storage_key)
            await ingest(session, document, data, embedder, chunker_from_settings(embedder))
            log.info("ingest_ready", chunks=document.chunk_count, doc_type=document.doc_type)
        except IngestionError as exc:
            log.info("ingest_failed", reason=str(exc))
            await mark_failed(session, doc_id, str(exc))
            return "failed"
        except Exception:
            log.exception("ingest_crashed")
            await mark_failed(
                session,
                doc_id,
                f"Unexpected error while processing this document (job {ctx.get('job_id')}). "
                "Try Reprocess. If it fails again, check the worker logs.",
            )
            return "failed"

        # The document is ready (committed). Queuing extraction is a separate step: if
        # it fails, the document stays ready and `make extract` picks it up.
        try:
            await enqueue_extraction(
                ctx.get("redis"), document.id, document.doc_type, document.processed_at
            )
        except Exception:
            log.exception("extract_enqueue_failed")
        return "ready"
