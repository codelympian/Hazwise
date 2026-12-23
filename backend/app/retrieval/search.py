"""The two first-stage searches. Both are org-scoped inside the SQL (spec §5.3, ADR-018).

- Vector search: cosine distance on the bge-small embeddings (pgvector, HNSW index),
  behind the VectorSearcher interface so the eval can swap in other embedding models
  while keeping the same chunks, filters and fusion (ADR-034).
- Keyword search: Postgres full-text search on the generated tsvector, OR-ing the
  query's terms and ranking with ts_rank_cd. This is *keyword search*, not BM25:
  Postgres's ranking has no document-length saturation or IDF in the BM25 sense.
"""

import asyncio
import uuid
from typing import Any, Protocol

from sqlalchemy import (
    ColumnElement,
    Float,
    Numeric,
    Select,
    Text,
    and_,
    any_,
    cast,
    column,
    func,
    literal,
    select,
    text,
    union_all,
)
from sqlalchemy.dialects.postgresql import ARRAY, TSQUERY, distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import ChunkWindow, Document, DocumentChunk
from app.db.repositories.base import OrgContext
from app.embeddings.base import EmbeddingProvider
from app.retrieval.named import name_words, named_documents
from app.retrieval.types import RetrievalFilters, RetrievedChunk

# Ties (equal scores) break on filename then position, never on the random UUID, so the
# same index content ranks identically on every machine and every rebuild.
STABLE_ORDER = (Document.filename, DocumentChunk.chunk_index)

# Windows fetched per chunk wanted. Several windows of one chunk can match, and only the
# best counts; a chunk has about 3.
WINDOWS_PER_CHUNK = 5
MAX_EF_SEARCH = 1000  # pgvector's limit; the iterative scan fetches more if needed
# BM25's usual constants: how fast repeats stop counting, and how much length matters.
BM25_K1 = 1.2
BM25_B = 0.75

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

    async def embed(self, query: str) -> list[float]:
        # Queries use the BGE query instruction; passages were embedded without it.
        return await asyncio.to_thread(self.embedder.embed_query, query)

    async def _tune_hnsw(self, session: AsyncSession, limit: int) -> None:
        # SET LOCAL lasts until the end of the current transaction only.
        await session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
        ef_search = min(max(limit, self.ef_search), MAX_EF_SEARCH)
        await session.execute(text(f"SET LOCAL hnsw.ef_search = {ef_search}"))

    async def search_windows(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        query_vector: list[float],
        filters: RetrievalFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        """Chunks ordered by their best window (ADR-093)."""
        fetch = limit * WINDOWS_PER_CHUNK
        await self._tune_hnsw(session, fetch)
        rows = await session.execute(
            scoped_chunks(ctx, filters)
            .join(ChunkWindow, ChunkWindow.chunk_id == DocumentChunk.id)
            .where(
                ChunkWindow.org_id == ctx.org_id,
                ChunkWindow.embedding_model == self.embedder.model_id,
            )
            .order_by(
                ChunkWindow.embedding.cosine_distance(query_vector),
                *STABLE_ORDER,
                ChunkWindow.window_index,
            )
            .limit(fetch)
        )
        best: dict[uuid.UUID, RetrievedChunk] = {}
        for chunk in map(to_chunk, rows):
            best.setdefault(chunk.chunk_id, chunk)
        return list(best.values())[:limit]

    async def search(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        query: str,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        query_vector = await self.embed(query)
        await self._tune_hnsw(session, limit)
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
    # A cast, not to_tsquery: these words are stemmed already, and stemming them again turns
    # some into words no document has ("warehouse" -> "warehous" -> "wareh").
    words = func.replace(func.plainto_tsquery("english", query).cast(Text), " & ", " | ")
    combined: ColumnElement[object] = cast(words, TSQUERY)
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


async def bm25_search(
    session: AsyncSession,
    ctx: OrgContext,
    query: str,
    extra_terms: list[str],
    filters: RetrievalFilters,
    limit: int,
) -> list[RetrievedChunk]:
    """BM25 over the same tsvector: a rare word counts for more than one on every page.

    `ts_rank_cd` has no word-rarity weight, so in a question about Bio-Lab the name, which
    is on nearly every page of that report, outvoted "9-1-1" (ADR-093). Rarity is measured
    over the chunks the caller may see, never another org's. A glossary alternative counts
    as one term, found or not.
    """
    scope = (
        scoped_chunks(ctx, filters)
        .with_only_columns(
            DocumentChunk.id.label("id"),
            DocumentChunk.token_count.label("length"),
            DocumentChunk.tsv.label("tsv"),
        )
        .cte("scope")
        .prefix_with("NOT MATERIALIZED", dialect="postgresql")
    )
    stats = select(
        cast(func.count(), Float).label("n"),
        cast(func.avg(scope.c.length), Float).label("mean_length"),
    ).cte("stats")
    # One row per distinct word of the chunk, with its positions.
    lexeme = (
        func.unnest(scope.c.tsv)
        .table_valued(column("lexeme", Text), column("positions"), column("weights"))
        .render_derived(name="lexemes")
    )
    query_lexemes = func.tsvector_to_array(func.to_tsvector("english", query), type_=ARRAY(Text))
    # (chunk, length, term, times the term occurs in the chunk)
    parts: list[Select[*tuple[Any, ...]]] = [
        select(
            scope.c.id,
            scope.c.length,
            lexeme.c.lexeme.label("term"),
            cast(func.cardinality(lexeme.c.positions), Float).label("tf"),
        )
        .select_from(scope)
        .join(lexeme, literal(True))
        .where(
            scope.c.tsv.op("@@")(keyword_query(query, [])),
            lexeme.c.lexeme == any_(query_lexemes),
        )
    ]
    for index, term in enumerate(extra_terms):
        parts.append(
            select(
                scope.c.id,
                scope.c.length,
                # A lexeme never contains a space, so this can't clash with one.
                literal(f"glossary {index}").label("term"),
                literal(1.0, Float).label("tf"),
            ).where(scope.c.tsv.op("@@")(func.phraseto_tsquery("english", term)))
        )
    found = union_all(*parts).cte("found")
    weighed = select(
        found, cast(func.count().over(partition_by=found.c.term), Float).label("df")
    ).cte("weighed")
    rarity = func.ln(1 + (stats.c.n - weighed.c.df + 0.5) / (weighed.c.df + 0.5))
    length_norm = 1 - BM25_B + BM25_B * weighed.c.length / stats.c.mean_length
    frequency = weighed.c.tf * (BM25_K1 + 1) / (weighed.c.tf + BM25_K1 * length_norm)
    scores = (
        select(
            weighed.c.id,
            # Rounded, so equal chunks tie and STABLE_ORDER decides, whatever the row order.
            func.round(cast(func.sum(rarity * frequency), Numeric), 6).label("score"),
        )
        .join_from(weighed, stats, literal(True))
        .group_by(weighed.c.id)
        .cte("scores")
    )
    rows = await session.execute(
        scoped_chunks(ctx, filters)
        .join(scores, scores.c.id == DocumentChunk.id)
        .order_by(scores.c.score.desc(), *STABLE_ORDER)
        .limit(limit)
    )
    return [to_chunk(row) for row in rows]


async def documents_named_in(
    session: AsyncSession, ctx: OrgContext, query: str, filters: RetrievalFilters
) -> set[uuid.UUID]:
    """Documents a proper name in the question points to (see `app.retrieval.named`)."""
    words = name_words(query)
    if not words:
        return set()
    word = func.unnest(cast(words, ARRAY(Text))).table_valued(column("word", Text))
    word = word.render_derived(name="words")
    rows = await session.execute(
        scoped_chunks(ctx, filters)
        .with_only_columns(
            word.c.word, DocumentChunk.document_id, func.count(), Document.chunk_count
        )
        .join(word, DocumentChunk.tsv.op("@@")(func.plainto_tsquery("english", word.c.word)))
        .group_by(word.c.word, DocumentChunk.document_id, Document.chunk_count)
    )
    return named_documents([(r[0], r[1], r[2], r[3]) for r in rows])


async def best_window_texts(
    session: AsyncSession,
    ctx: OrgContext,
    chunk_ids: list[uuid.UUID],
    query_vector: list[float],
    model_id: str,
) -> dict[uuid.UUID, str]:
    """For each chunk, the text of the window closest to the question."""
    rows = await session.execute(
        select(ChunkWindow.chunk_id, ChunkWindow.text)
        .ext(distinct_on(ChunkWindow.chunk_id))
        .where(
            ChunkWindow.org_id == ctx.org_id,
            ChunkWindow.chunk_id.in_(chunk_ids),
            ChunkWindow.embedding_model == model_id,
        )
        .order_by(
            ChunkWindow.chunk_id,
            ChunkWindow.embedding.cosine_distance(query_vector),
            ChunkWindow.window_index,
        )
    )
    return {row.chunk_id: row.text for row in rows}
