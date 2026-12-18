import uuid
from collections.abc import Sequence

from sqlalchemy import Select, func, or_, select, update

from app.db.models.document import Document, DocumentChunk, DocumentStatus, reprocessable
from app.db.models.incident import IncidentExtraction
from app.db.repositories.base import OrgScopedRepository


class DocumentRepository(OrgScopedRepository[Document]):
    model = Document

    async def get_by_sha256(self, sha256: str) -> Document | None:
        result = await self.session.execute(self._select().where(Document.sha256 == sha256))
        return result.scalar_one_or_none()

    async def latest_extraction_status(self, document_id: uuid.UUID) -> str | None:
        """The status of the document's most recent extraction if it covered the whole
        document; None if it has none, or if it was one row or section of several."""
        result = await self.session.execute(
            select(IncidentExtraction.status, IncidentExtraction.source_row)
            .where(
                IncidentExtraction.org_id == self.ctx.org_id,
                IncidentExtraction.document_id == document_id,
            )
            .order_by(IncidentExtraction.created_at.desc(), IncidentExtraction.id.desc())
            .limit(1)
        )
        latest = result.one_or_none()
        return latest.status if latest is not None and latest.source_row is None else None

    def _filtered(
        self, *, status: str | None, doc_type: str | None, query: str | None
    ) -> Select[Document]:
        stmt = self._select()
        if status:
            stmt = stmt.where(Document.status == status)
        if doc_type:
            stmt = stmt.where(Document.doc_type == doc_type)
        if query:
            pattern = f"%{query.strip()}%"
            stmt = stmt.where(or_(Document.title.ilike(pattern), Document.filename.ilike(pattern)))
        return stmt

    async def search(
        self,
        *,
        status: str | None = None,
        doc_type: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Sequence[Document], int]:
        stmt = self._filtered(status=status, doc_type=doc_type, query=query)
        total = (
            await self.session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(Document.created_at.desc(), Document.id).limit(limit).offset(offset)
        )
        return rows.scalars().all(), total

    async def reset_for_reprocessing(
        self, document_id: uuid.UUID, timeout_s: int
    ) -> Document | None:
        """One conditional UPDATE: back to `uploaded` only if the document is ready, failed or
        stale. Returns None when nothing matched (missing, other org, or busy).

        Doing the check inside the UPDATE avoids a read-then-write race where two requests
        both see `ready` and both queue a job.
        """
        result = await self.session.execute(
            update(Document)
            .where(
                Document.id == document_id,
                Document.org_id == self.ctx.org_id,  # org scope inside the statement
                reprocessable(timeout_s),
            )
            .values(status=DocumentStatus.UPLOADED.value, error=None, processing_started_at=None)
            .returning(Document)
        )
        return result.scalar_one_or_none()


class ChunkRepository(OrgScopedRepository[DocumentChunk]):
    model = DocumentChunk

    async def for_document(
        self, document_id: uuid.UUID, *, limit: int = 20, offset: int = 0
    ) -> tuple[Sequence[DocumentChunk], int]:
        stmt = self._select().where(DocumentChunk.document_id == document_id)
        total = (
            await self.session.execute(select(func.count()).select_from(stmt.subquery()))
        ).scalar_one()
        rows = await self.session.execute(
            stmt.order_by(DocumentChunk.chunk_index).limit(limit).offset(offset)
        )
        return rows.scalars().all(), total
