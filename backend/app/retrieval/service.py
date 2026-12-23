"""Hybrid retrieval: query → (expand) → vector + keyword → RRF → filters → rerank → top N
(at most N per document).

Every stage can be switched off through RetrievalConfig, so the evaluation can
compare vector-only, keyword-only, hybrid, and hybrid + rerank on the same questions.
"""

import asyncio
import time
import uuid

from sqlalchemy import tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.models.document import DocumentChunk
from app.db.repositories.base import OrgContext
from app.retrieval.diversity import cap_per_document
from app.retrieval.fusion import blend_with_rerank, reciprocal_rank_fusion
from app.retrieval.glossary import Glossary, get_glossary
from app.retrieval.neighbours import merge_neighbours, wanted_neighbours
from app.retrieval.rerank import Reranker
from app.retrieval.search import (
    PgVectorSearcher,
    VectorSearcher,
    best_window_texts,
    bm25_search,
    documents_named_in,
    keyword_search,
    scoped_chunks,
    to_chunk,
)
from app.retrieval.types import (
    RERANKED_MODES,
    WINDOW_MODES,
    RetrievalConfig,
    RetrievalFilters,
    RetrievalMode,
    RetrievalResult,
    RetrievedChunk,
)


def config_from_settings(settings: Settings, mode: RetrievalMode | None = None) -> RetrievalConfig:
    """The configured retrieval, or the same with another `mode`."""
    mode = mode or settings.retrieval_mode
    return RetrievalConfig(
        mode=mode,
        candidates=settings.retrieval_candidates,
        top_n=settings.retrieval_top_n,
        rerank_candidates=settings.window_rerank_candidates
        if mode in WINDOW_MODES
        else settings.rerank_candidates,
        rrf_k=settings.rrf_k,
        query_expansion=settings.query_expansion,
        neighbours=settings.retrieval_neighbours,
        max_per_document=settings.retrieval_max_per_document,
    )


class Retriever:
    def __init__(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        vector_searcher: VectorSearcher,
        reranker: Reranker | None,
        config: RetrievalConfig,
        glossary: Glossary | None = None,
    ) -> None:
        if config.mode in RERANKED_MODES and reranker is None:
            raise ValueError(f"{config.mode} mode needs a reranker")
        if config.mode in WINDOW_MODES and not isinstance(vector_searcher, PgVectorSearcher):
            raise ValueError(f"{config.mode} mode searches the windows stored in Postgres")
        self.session = session
        self.ctx = ctx
        self.vector_searcher = vector_searcher
        self.reranker = reranker
        self.config = config
        self.glossary = glossary or get_glossary()

    async def retrieve(
        self, query: str, filters: RetrievalFilters | None = None
    ) -> RetrievalResult:
        filters = filters or RetrievalFilters()
        cfg = self.config
        if cfg.mode in WINDOW_MODES:
            return await self._retrieve_with_windows(query, filters)
        timings: dict[str, float] = {}
        expanded = self.glossary.expand(query) if cfg.query_expansion else []

        vector_hits: list[RetrievedChunk] = []
        keyword_hits: list[RetrievedChunk] = []
        if cfg.mode != "keyword":
            started = time.perf_counter()
            vector_hits = await self.vector_searcher.search(
                self.session, self.ctx, query, filters, cfg.candidates
            )
            timings["vector_ms"] = round((time.perf_counter() - started) * 1000, 1)
        if cfg.mode != "vector":
            started = time.perf_counter()
            keyword_hits = await keyword_search(
                self.session, self.ctx, query, expanded, filters, cfg.candidates
            )
            timings["keyword_ms"] = round((time.perf_counter() - started) * 1000, 1)

        by_id: dict[object, RetrievedChunk] = {}
        for rank, chunk in enumerate(vector_hits, start=1):
            by_id.setdefault(chunk.chunk_id, chunk).vector_rank = rank
        for rank, chunk in enumerate(keyword_hits, start=1):
            by_id.setdefault(chunk.chunk_id, chunk).keyword_rank = rank

        if cfg.mode == "vector":
            ranked = vector_hits
        elif cfg.mode == "keyword":
            ranked = keyword_hits
        else:
            fused = reciprocal_rank_fusion(
                [[c.chunk_id for c in vector_hits], [c.chunk_id for c in keyword_hits]], k=cfg.rrf_k
            )
            ranked = []
            for chunk_id, score in fused:
                chunk = by_id[chunk_id]
                chunk.rrf_score = score
                ranked.append(chunk)

        if cfg.mode in RERANKED_MODES and self.reranker is not None and ranked:
            started = time.perf_counter()
            pool, rest = ranked[: cfg.rerank_candidates], ranked[cfg.rerank_candidates :]
            scores = await asyncio.to_thread(self.reranker.score, query, [c.text for c in pool])
            for chunk, score in zip(pool, scores, strict=True):
                chunk.rerank_score = score
            # The reranked pool goes first; anything beyond it keeps its fused order.
            if cfg.mode == "hybrid_blend":
                ranked = blend_with_rerank(pool, cfg.rrf_k) + rest
            else:
                ranked = sorted(pool, key=lambda c: -(c.rerank_score or 0.0)) + rest
            timings["rerank_ms"] = round((time.perf_counter() - started) * 1000, 1)

        return RetrievalResult(
            query=query,
            mode=cfg.mode,
            chunks=cap_per_document(ranked, cfg.top_n, cfg.max_per_document),
            expanded_terms=expanded,
            timings_ms=timings,
        )

    async def _retrieve_with_windows(
        self, query: str, filters: RetrievalFilters
    ) -> RetrievalResult:
        """Window vectors + keyword + BM25 → RRF → (small rerank, blended) → cap (ADR-093)."""
        cfg, searcher = self.config, self.vector_searcher
        assert isinstance(searcher, PgVectorSearcher)  # noqa: S101 - checked in __init__
        timings: dict[str, float] = {}
        started = time.perf_counter()

        def lap(stage: str) -> None:
            nonlocal started
            now = time.perf_counter()
            timings[stage] = round((now - started) * 1000, 1)
            started = now

        expanded = self.glossary.expand(query) if cfg.query_expansion else []
        scope = (self.session, self.ctx)
        vector = await searcher.embed(query)
        window_hits = await searcher.search_windows(*scope, vector, filters, cfg.candidates)
        lap("vector_ms")
        keyword_hits = await keyword_search(*scope, query, expanded, filters, cfg.candidates)
        lap("keyword_ms")
        bm25_hits = await bm25_search(*scope, query, expanded, filters, cfg.candidates)
        lap("bm25_ms")
        named = await documents_named_in(*scope, query, filters) if cfg.max_per_document else set()
        lap("named_ms")

        by_id: dict[uuid.UUID, RetrievedChunk] = {}
        for rank, chunk in enumerate(window_hits, start=1):
            by_id.setdefault(chunk.chunk_id, chunk).vector_rank = rank
        for rank, chunk in enumerate(keyword_hits, start=1):
            by_id.setdefault(chunk.chunk_id, chunk).keyword_rank = rank
        for rank, chunk in enumerate(bm25_hits, start=1):
            by_id.setdefault(chunk.chunk_id, chunk).bm25_rank = rank
        lists = [[c.chunk_id for c in hits] for hits in (window_hits, keyword_hits, bm25_hits)]
        ranked = []
        for chunk_id, score in reciprocal_rank_fusion(lists, k=cfg.rrf_k):
            by_id[chunk_id].rrf_score = score
            ranked.append(by_id[chunk_id])

        if cfg.mode in RERANKED_MODES and self.reranker is not None and ranked:
            started = time.perf_counter()
            pool, rest = ranked[: cfg.rerank_candidates], ranked[cfg.rerank_candidates :]
            # The reranker reads each chunk's best window, not the chunk: about 1 s for 12
            # on the laptop, and the fact isn't lost in the text around it.
            best = await best_window_texts(
                *scope, [c.chunk_id for c in pool], vector, searcher.model_id
            )
            passages = [best.get(c.chunk_id, c.text) for c in pool]
            scores = await asyncio.to_thread(self.reranker.score, query, passages)
            for chunk, score in zip(pool, scores, strict=True):
                chunk.rerank_score = score
            ranked = blend_with_rerank(pool, cfg.rrf_k) + rest
            lap("rerank_ms")

        return RetrievalResult(
            query=query,
            mode=cfg.mode,
            chunks=cap_per_document(ranked, cfg.top_n, cfg.max_per_document, uncapped=named),
            expanded_terms=expanded,
            timings_ms=timings,
        )

    async def add_neighbours(self, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        """The top `config.neighbours` chunks with the chunk after each merged in (ADR-078).

        Separate from `retrieve` so the retrieval eval keeps scoring the ranking itself.
        One query, org-scoped like every search, served by the unique index on
        (document_id, chunk_index).
        """
        count = self.config.neighbours
        keys = wanted_neighbours(chunks, count) if count else []
        loaded: dict[tuple[uuid.UUID, int], RetrievedChunk] = {}
        if keys:
            rows = await self.session.execute(
                scoped_chunks(self.ctx, RetrievalFilters()).where(
                    tuple_(DocumentChunk.document_id, DocumentChunk.chunk_index).in_(keys)
                )
            )
            loaded = {(c.document_id, c.chunk_index): c for c in map(to_chunk, rows)}
        return merge_neighbours(chunks, loaded, count)
