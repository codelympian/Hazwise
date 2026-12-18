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
from app.retrieval.search import VectorSearcher, keyword_search, scoped_chunks, to_chunk
from app.retrieval.types import (
    RERANKED_MODES,
    RetrievalConfig,
    RetrievalFilters,
    RetrievalResult,
    RetrievedChunk,
)


def config_from_settings(settings: Settings) -> RetrievalConfig:
    return RetrievalConfig(
        mode=settings.retrieval_mode,
        candidates=settings.retrieval_candidates,
        top_n=settings.retrieval_top_n,
        rerank_candidates=settings.rerank_candidates,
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
