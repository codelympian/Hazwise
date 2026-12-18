"""Document use-cases shared by the API and the seed script."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models.document import DocType, Document, DocumentStatus
from app.db.repositories.base import OrgContext
from app.db.repositories.documents import DocumentRepository
from app.ingestion.validate import validate_upload
from app.storage.base import StorageBackend
from app.storage.local import new_storage_key


class DuplicateDocumentError(Exception):
    def __init__(self, existing_id: uuid.UUID | None) -> None:
        super().__init__("This file has already been uploaded")
        self.existing_id = existing_id


async def create_document(
    session: AsyncSession,
    ctx: OrgContext,
    storage: StorageBackend,
    raw_filename: str,
    data: bytes,
    *,
    max_bytes: int,
    is_synthetic: bool = False,
) -> Document:
    """Validate, store under a generated key, and record the document as `uploaded`.

    Raises IngestionError (invalid file) or DuplicateDocumentError (same bytes already
    uploaded to this org). Processing is queued separately by the caller.
    """
    validated = validate_upload(raw_filename, data, max_bytes)
    repo = DocumentRepository(session, ctx)
    existing = await repo.get_by_sha256(validated.sha256)
    if existing is not None:
        raise DuplicateDocumentError(existing.id)

    key = new_storage_key(ctx.org_id, validated.file_type.value)
    storage.put(key, data)
    document = repo.add(
        Document(
            uploaded_by=ctx.user_id,
            filename=validated.filename,
            storage_key=key,
            file_type=validated.file_type.value,
            size_bytes=validated.size_bytes,
            sha256=validated.sha256,
            status=DocumentStatus.UPLOADED.value,
            doc_type=DocType.OTHER.value,
            is_synthetic=is_synthetic,
        )
    )
    try:
        await session.commit()
    except IntegrityError:
        # Lost a race with an identical concurrent upload: clean up our copy.
        await session.rollback()
        storage.delete(key)
        raise DuplicateDocumentError(None) from None
    return document


def may_reprocess(ctx: OrgContext, uploaded_by: uuid.UUID | None) -> bool:
    """Admins, or whoever uploaded the document (ADR-090). Reprocessing pays for a new
    extraction and replaces the chunks old answers cited, so it isn't open to everyone.
    A document whose uploader isn't recorded is for admins only."""
    return ctx.role == Role.ADMIN or (uploaded_by is not None and uploaded_by == ctx.user_id)


class ReprocessConflictError(Exception):
    """The document is queued or being processed by a live job."""

    def __init__(self, status: str) -> None:
        super().__init__(f"Document is {status}")
        self.status = status


async def mark_for_reprocessing(
    session: AsyncSession, ctx: OrgContext, document_id: uuid.UUID
) -> Document | None:
    """Reset a ready, failed or stale document to `uploaded`.

    Returns None if it doesn't exist in this org. Raises ReprocessConflictError if a
    live job holds it (queued, or processing within the job timeout).
    """
    repo = DocumentRepository(session, ctx)
    document = await repo.reset_for_reprocessing(document_id, get_settings().ingest_job_timeout_s)
    await session.commit()
    if document is not None:
        return document
    existing = await repo.get(document_id)
    if existing is None:
        return None
    raise ReprocessConflictError(existing.status)
