"""Eval-only vector search for embedding models that don't fit the vector(384) column.

It plugs into the production Retriever through the VectorSearcher interface, so
keyword search, RRF fusion and reranking are the same code. Candidate chunks come
from the *production* `scoped_chunks` query (same org scope, same filters). Only
the vector scoring happens in memory, with that model's vectors.
"""

import asyncio
import uuid
from collections.abc import Callable

import numpy as np
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.base import OrgContext
from app.retrieval.search import scoped_chunks, to_chunk
from app.retrieval.types import RetrievalFilters, RetrievedChunk


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


class InMemoryVectorSearcher:
    def __init__(
        self,
        model_id: str,
        embed_query: Callable[[str], np.ndarray],
        vectors: dict[uuid.UUID, np.ndarray],
    ) -> None:
        self._model_id = model_id
        self._embed_query = embed_query
        self._ids = list(vectors)
        self._row = {chunk_id: i for i, chunk_id in enumerate(self._ids)}
        self._matrix = normalize_rows(np.stack([vectors[i] for i in self._ids]).astype(np.float32))

    @property
    def model_id(self) -> str:
        return self._model_id

    async def search(
        self,
        session: AsyncSession,
        ctx: OrgContext,
        query: str,
        filters: RetrievalFilters,
        limit: int,
    ) -> list[RetrievedChunk]:
        rows = [
            r
            for r in (await session.execute(scoped_chunks(ctx, filters))).all()
            if r.id in self._row
        ]
        if not rows:
            return []
        query_vector = np.asarray(
            await asyncio.to_thread(self._embed_query, query), dtype=np.float32
        )
        query_vector /= np.linalg.norm(query_vector) or 1.0
        scores = self._matrix[[self._row[r.id] for r in rows]] @ query_vector
        # Highest similarity first; ties break on filename then position, as in the SQL path.
        order = sorted(
            range(len(rows)),
            key=lambda i: (-float(scores[i]), rows[i].filename, rows[i].chunk_index),
        )
        return [to_chunk(rows[i]) for i in order[:limit]]
