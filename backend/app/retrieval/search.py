"""The two first-stage searches. Both are org-scoped inside the SQL (spec §5.3, ADR-018).

- Vector search: cosine distance on the bge-small embeddings (pgvector, HNSW index).
- Keyword search: Postgres full-text search on the generated tsvector, OR-ing the
  query's terms and ranking with ts_rank_cd. This is *keyword search*, not BM25:
  Postgres's ranking has no document-length saturation or IDF in the BM25 sense.
"""

from typing import Any

from sqlalchemy import ColumnElement, Select, Text, and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import Document, DocumentChunk
from app.db.repositories.base import OrgContext
from app.retrieval.types import RetrievalFilters, RetrievedChunk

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
)


def _scoped(ctx: OrgContext, filters: RetrievalFilters) -> Select[*tuple[Any, ...]]:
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
    return (
        select(*_COLUMNS)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(and_(*conditions))
    )


def _to_chunk(row: object) -> RetrievedChunk:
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
    )


async def vector_search(
    session: AsyncSession,
    ctx: OrgContext,
    query_vector: list[float],
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievedChunk]:
    distance = DocumentChunk.embedding.cosine_distance(query_vector)
    rows = await session.execute(
        _scoped(ctx, filters).order_by(distance, DocumentChunk.id).limit(limit)
    )
    return [_to_chunk(row) for row in rows]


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
        _scoped(ctx, filters)
        .where(DocumentChunk.tsv.op("@@")(tsquery))
        .order_by(rank.desc(), DocumentChunk.id)
        .limit(limit)
    )
    rows = await session.execute(stmt)
    return [_to_chunk(row) for row in rows]
