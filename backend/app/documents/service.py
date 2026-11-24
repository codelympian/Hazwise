"""Document use-cases shared by the API and the seed script."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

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


async def mark_for_reprocessing(
    session: AsyncSession, ctx: OrgContext, document_id: uuid.UUID
) -> Document | None:
    document = await DocumentRepository(session, ctx).get(document_id)
    if document is None:
        return None
    document.status = DocumentStatus.UPLOADED.value
    document.error = None
    await session.commit()
    return document
