"""The ingestion task run by the Arq worker."""

import uuid
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models.document import Document, DocumentStatus
from app.db.session import get_sessionmaker
from app.ingestion.chunker import Chunker, ChunkingConfig
from app.ingestion.pipeline import ingest
from app.ingestion.types import IngestionError
from app.logging_config import get_logger
from app.storage.local import get_storage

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
    """Atomically move uploaded → processing. If another worker (or a duplicate job)
    already claimed it, this returns None and the job does nothing: idempotent."""
    result = await session.execute(
        update(Document)
        .where(Document.id == document_id, Document.status == DocumentStatus.UPLOADED.value)
        .values(status=DocumentStatus.PROCESSING.value, error=None)
        .returning(Document)
    )
    await session.commit()
    return result.scalar_one_or_none()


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
            return "ready"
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
