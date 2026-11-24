import uuid
from collections.abc import Sequence

from sqlalchemy import Select, func, or_, select

from app.db.models.document import Document, DocumentChunk
from app.db.repositories.base import OrgScopedRepository


class DocumentRepository(OrgScopedRepository[Document]):
    model = Document

    async def get_by_sha256(self, sha256: str) -> Document | None:
        result = await self.session.execute(self._select().where(Document.sha256 == sha256))
        return result.scalar_one_or_none()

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
