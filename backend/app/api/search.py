import uuid
from dataclasses import replace
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.core.deps import get_org_context
from app.db.models.document import DocType
from app.db.repositories.base import OrgContext
from app.db.session import get_session
from app.embeddings.base import ModelNotAvailableError
from app.embeddings.fastembed_provider import get_embedding_provider
from app.retrieval.rerank import get_reranker
from app.retrieval.search import PgVectorSearcher
from app.retrieval.service import Retriever, config_from_settings
from app.retrieval.types import RERANKED_MODES, RetrievalFilters, RetrievalMode
from app.schemas.errors import error_responses

router = APIRouter(prefix="/search", tags=["search"], responses=error_responses(401, 403))


class SearchHitOut(BaseModel):
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    doc_type: str
    header: str
    body: str
    page_start: int | None
    page_end: int | None
    vector_rank: int | None
    keyword_rank: int | None
    bm25_rank: int | None
    rrf_score: float | None
    rerank_score: float | None


class SearchOut(BaseModel):
    query: str
    mode: RetrievalMode
    expanded_terms: list[str]
    timings_ms: dict[str, float]
    hits: list[SearchHitOut]


@router.get(
    "", response_model=SearchOut, responses={503: {"description": "A local model isn't downloaded"}}
)
async def search(
    q: Annotated[str, Query(min_length=2, max_length=500)],
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    settings: Settings = Depends(get_settings),
    mode: RetrievalMode | None = None,
    doc_type: Annotated[list[DocType] | None, Query()] = None,
    site: Annotated[str | None, Query(max_length=200)] = None,
    category: Annotated[str | None, Query(max_length=100)] = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_severity: Annotated[int | None, Query(ge=1, le=5)] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 8,
) -> SearchOut:
    """Hybrid retrieval over the caller's own documents, with per-stage ranks for inspection."""
    config = replace(config_from_settings(settings, mode), top_n=limit)
    try:
        reranker = get_reranker() if config.mode in RERANKED_MODES else None
        searcher = PgVectorSearcher(get_embedding_provider(), settings.hnsw_ef_search)
        retriever = Retriever(session, ctx, searcher, reranker, config)
    except ModelNotAvailableError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from None
    filters = RetrievalFilters(
        doc_types=tuple(d.value for d in doc_type or []),
        site=site,
        category=category,
        date_from=date_from,
        date_to=date_to,
        min_severity=min_severity,
    )
    result = await retriever.retrieve(q, filters)
    return SearchOut(
        query=result.query,
        mode=mode or settings.retrieval_mode,  # the mode this search ran with
        expanded_terms=result.expanded_terms,
        timings_ms=result.timings_ms,
        hits=[
            SearchHitOut(**{k: getattr(c, k) for k in SearchHitOut.model_fields})
            for c in result.chunks
        ],
    )
