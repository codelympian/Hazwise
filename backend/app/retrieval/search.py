"""The two first-stage searches. Both are org-scoped inside the SQL (spec §5.3, ADR-018).

- Vector search: cosine distance on the bge-small embeddings (pgvector, HNSW index),
  behind the VectorSearcher interface so the eval can swap in other embedding models
  while keeping the same chunks, filters and fusion (ADR-034).
- Keyword search: Postgres full-text search on the generated tsvector, OR-ing the
  query's terms and ranking with ts_rank_cd. This is *keyword search*, not BM25:
  Postgres's ranking has no document-length saturation or IDF in the BM25 sense.
"""

import asyncio
from typing import Any, Protocol

from sqlalchemy import ColumnElement, Select, Text, and_, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import Document, DocumentChunk
from app.db.repositories.base import OrgContext
from app.embeddings.base import EmbeddingProvider
from app.retrieval.types import RetrievalFilters, RetrievedChunk

# Ties (equal scores) break on filename then position, never on the random UUID, so the
# same index content ranks identically on every machine and every rebuild.
STABLE_ORDER = (Document.filename, DocumentChunk.chunk_index)

_COLUMNS = (
    DocumentChunk.id,
    DocumentChunk.document_id,
    func.coalesce(Document.title, Document.filename).label("document_title"),
    Document.filename,
    Document.doc_type,
    DocumentChunk.header,
    DocumentChunk.body,
    DocumentChunk.section_path,
    DocumentChunk.page_start,
    DocumentChunk.page_end,
    DocumentChunk.chunk_index,
)


def scoped_chunks(ctx: OrgContext, filters: RetrievalFilters) -> Select[*tuple[Any, ...]]:
    """Chunks the caller may see, with the metadata filters applied. Every search uses this."""
    conditions: list[ColumnElement[bool]] = [
        DocumentChunk.org_id == ctx.org_id,
        Document.org_id == ctx.org_id,  # belt and braces: the join itself is org-scoped too
        Document.status == "ready",
    ]
    if filters.doc_types:
        conditions.append(Document.doc_type.in_(filters.doc_types))
    if filters.site:
        conditions.append(Document.site.ilike(f"%{filters.site}%"))
    if filters.category:
        conditions.append(Document.category.ilike(f"%{filters.category}%"))
    if filters.date_from:
        conditions.append(Document.incident_date >= filters.date_from)
    if filters.date_to:
        conditions.append(Document.incident_date <= filters.date_to)
    if filters.min_severity:
        conditions.append(Document.severity >= filters.min_severity)
    if filters.chunk_ids:
        conditions.append(DocumentChunk.id.in_(filters.chunk_ids))
    return (
        select(*_COLUMNS)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(and_(*conditions))
    )


def to_chunk(row: object) -> RetrievedChunk:
    r = row._mapping  # type: ignore[attr-defined]
    return RetrievedChunk(
        chunk_id=r["id"],
        document_id=r["document_id"],
        document_title=r["document_title"],
        filename=r["filename"],
        doc_type=r["doc_type"],
        header=r["header"],
        body=r["body"],
        section_path=r["section_path"],
        page_start=r["page_start"],
        page_end=r["page_end"],
        chunk_index=r["chunk_index"],
    )


class VectorSearcher(Protocol):
    """First-stage vector search. Production uses pgvector; the eval swaps in other models."""

    @property
    def model_id(self) -> str: ...

    async def search(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        query: str,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[RetrievedChunk]: ...


class PgVectorSearcher:
    """Cosine search in Postgres with the pgvector HNSW index.

    HNSW finds the `ef_search` nearest vectors first and applies WHERE afterwards. When
    another org owns most of the chunks, the caller's org could get back too few results,
    or none. `hnsw.iterative_scan` keeps scanning until enough rows pass the filter
    (pgvector >= 0.8). `strict_order` keeps results exactly sorted by distance.
    """

    def __init__(self, embedder: EmbeddingProvider, ef_search: int = 100) -> None:
        self.embedder = embedder
        self.ef_search = int(ef_search)

    @property
    def model_id(self) -> str:
        return self.embedder.model_id

    async def search(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        query: str,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        # Queries use the BGE query instruction; passages were embedded without it.
        query_vector = await asyncio.to_thread(self.embedder.embed_query, query)
        # SET LOCAL lasts until the end of the current transaction only.
        await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        await session.execute(text(f"SET LOCAL hnsw.ef_search = {max(limit, self.ef_search)}"))
        distance = DocumentChunk.embedding.cosine_distance(query_vector)
        rows = await session.execute(
            scoped_chunks(ctx, filters)
            # Only compare vectors from the same model: mid-reembed, a document's chunks may
            # still carry the previous model's vectors, which aren't comparable.
            .where(DocumentChunk.embedding_model == self.embedder.model_id)
            .order_by(distance, *STABLE_ORDER)
            .limit(limit)
        )
        return [to_chunk(row) for row in rows]


def keyword_query(query: str, extra_terms: list[str]) -> ColumnElement[object]:
    """OR every query word (AND-ing all of them finds almost nothing for natural questions),
    plus each glossary alternative as a phrase, e.g. 'lockout <-> tagout'."""
    or_words = func.to_tsquery(
        "english", func.replace(func.plainto_tsquery("english", query).cast(Text), " & ", " | ")
    )
    combined: ColumnElement[object] = func.coalesce(or_words, func.to_tsquery("english", ""))
    for term in extra_terms:
        combined = combined.op("||")(func.phraseto_tsquery("english", term))
    return combined


async def keyword_search(
    session: AsyncSession,
    ctx: OrgContext,
    query: str,
    extra_terms: list[str],
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievedChunk]:
    tsquery = keyword_query(query, extra_terms)
    rank = func.ts_rank_cd(DocumentChunk.tsv, tsquery, 32)  # 32: rank / (rank + 1), scale 0..1
    stmt = (
        scoped_chunks(ctx, filters)
        .where(DocumentChunk.tsv.op("@@")(tsquery))
        .order_by(rank.desc(), *STABLE_ORDER)
        .limit(limit)
    )
    rows = await session.execute(stmt)
    return [to_chunk(row) for row in rows]
