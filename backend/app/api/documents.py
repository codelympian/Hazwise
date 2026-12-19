import uuid
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.deps import get_org_context
from app.core.rate_limit import limit_per_user
from app.db.models.document import DocType, Document, DocumentStatus
from app.db.models.incident import ExtractionStatus
from app.db.repositories.base import OrgContext
from app.db.repositories.documents import ChunkRepository, DocumentRepository
from app.db.session import get_session
from app.documents.service import (
    DuplicateDocumentError,
    ReprocessConflictError,
    create_document,
    mark_for_reprocessing,
    may_reprocess,
)
from app.incidents.schema import NO_INCIDENT_NOTE
from app.ingestion.types import IngestionError
from app.logging_config import get_logger
from app.schemas.documents import (
    ChunkListOut,
    ChunkOut,
    DocumentDetailOut,
    DocumentListOut,
    DocumentOut,
)
from app.schemas.errors import error_responses
from app.storage.local import get_storage
from app.worker.queue import JobQueue

router = APIRouter(prefix="/documents", tags=["documents"], responses=error_responses(401, 403))
_log = get_logger(__name__)

_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
    "csv": "text/csv; charset=utf-8",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def get_queue(request: Request) -> JobQueue:
    queue: JobQueue = request.app.state.queue
    return queue


def _document_out(document: Document, ctx: OrgContext) -> DocumentOut:
    """A document; its chunk count only with technical details (ADR-090)."""
    out = DocumentOut.model_validate(document)
    return out if ctx.technical_details else out.model_copy(update={"chunk_count": None})


async def _get_or_404(
    session: AsyncSession, ctx: OrgContext, document_id: uuid.UUID
) -> DocumentDetailOut:
    document = await DocumentRepository(session, ctx).get(document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found")
    detail = DocumentDetailOut.model_validate(document)
    return detail.model_copy(
        update={
            "can_reprocess": may_reprocess(ctx, document.uploaded_by),
            **({} if ctx.technical_details else {"chunk_count": None}),
        }
    )


@router.post(
    "",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        **error_responses(409, 429),
        413: {"description": "File too large"},
        422: {"description": "Invalid file"},
    },
    dependencies=[Depends(limit_per_user("documents-user", "rate_limit_documents_user"))],
)
async def upload_document(
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT or CSV, up to MAX_UPLOAD_MB")],
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    queue: JobQueue = Depends(get_queue),
) -> DocumentOut:
    max_bytes = settings.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)  # never read more than the limit into memory
    if len(data) > max_bytes:
        raise HTTPException(
            status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"The file is larger than the {settings.max_upload_mb} MB limit.",
        )
    try:
        document = await create_document(
            session, ctx, get_storage(), file.filename or "upload", data, max_bytes=max_bytes
        )
    except IngestionError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    except DuplicateDocumentError:
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="This file has already been uploaded."
        ) from None
    await queue.enqueue_ingest(document.id)
    _log.info(
        "document_uploaded",
        document_id=str(document.id),
        file_type=document.file_type,
        size=document.size_bytes,
    )
    return _document_out(document, ctx)


@router.get("", response_model=DocumentListOut)
async def list_documents(
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    status_filter: Annotated[DocumentStatus | None, Query(alias="status")] = None,
    doc_type: DocType | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentListOut:
    items, total = await DocumentRepository(session, ctx).search(
        status=status_filter.value if status_filter else None,
        doc_type=doc_type.value if doc_type else None,
        query=q,
        limit=limit,
        offset=offset,
    )
    return DocumentListOut(items=[_document_out(d, ctx) for d in items], total=total)


@router.get("/{document_id}", response_model=DocumentDetailOut, responses=error_responses(404))
async def get_document(
    document_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> DocumentDetailOut:
    detail = await _get_or_404(session, ctx, document_id)
    latest = await DocumentRepository(session, ctx).latest_extraction_status(document_id)
    if latest == ExtractionStatus.NO_INCIDENT.value:
        detail.extraction_note = NO_INCIDENT_NOTE
    return detail


@router.get("/{document_id}/chunks", response_model=ChunkListOut, responses=error_responses(404))
async def list_chunks(
    document_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ChunkListOut:
    """A document's text, chunk by chunk. Everyone in the org reads it: the citation viewer
    shows it with the cited passage highlighted. Token counts only with technical details
    (ADR-090); the chunk list panel is hidden in the UI otherwise."""
    await _get_or_404(session, ctx, document_id)
    items, total = await ChunkRepository(session, ctx).for_document(
        document_id, limit=limit, offset=offset
    )
    out = [ChunkOut.model_validate(c) for c in items]
    if not ctx.technical_details:
        out = [c.model_copy(update={"token_count": None}) for c in out]
    return ChunkListOut(items=out, total=total)


@router.post(
    "/{document_id}/reprocess",
    response_model=DocumentOut,
    responses=error_responses(403, 404, 409, 429),
    dependencies=[Depends(limit_per_user("documents-user", "rate_limit_documents_user"))],
)
async def reprocess_document(
    document_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    queue: JobQueue = Depends(get_queue),
) -> DocumentOut:
    """Admins, or the document's uploader (ADR-090)."""
    existing = await DocumentRepository(session, ctx).get(document_id)
    if existing is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found")
    if not may_reprocess(ctx, existing.uploaded_by):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            detail="Only an admin or the person who uploaded this document can reprocess it.",
        )
    try:
        document = await mark_for_reprocessing(session, ctx, document_id)
    except ReprocessConflictError as exc:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"This document is already {exc.status}. Try again once it has finished.",
        ) from None
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found")
    await queue.enqueue_ingest(document.id)
    _log.info("document_reprocess_requested", document_id=str(document.id))
    return _document_out(document, ctx)


@router.get(
    "/{document_id}/file",
    response_class=Response,
    responses={**error_responses(404), 200: {"content": {"application/octet-stream": {}}}},
)
async def download_file(
    document_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> Response:
    document = await DocumentRepository(session, ctx).get(document_id)
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Document not found")
    disposition = "attachment" if document.file_type == "docx" else "inline"
    safe_name = document.filename.replace('"', "")
    return Response(
        content=get_storage().get(document.storage_key),
        media_type=_MEDIA_TYPES[document.file_type],
        headers={
            "Content-Disposition": f'{disposition}; filename="{safe_name}"',
            "X-Content-Type-Options": "nosniff",
            # Uploaded files are untrusted: never let the browser run anything in them.
            "Content-Security-Policy": "sandbox",
        },
    )
