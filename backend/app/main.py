import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from arq import create_pool
from arq.connections import RedisSettings
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app.api import (
    analytics,
    assessments,
    auth,
    conversations,
    documents,
    health,
    incidents,
    overview,
    risk,
    search,
    system,
    users,
)
from app.config import get_settings
from app.core.deps import CSRF_HEADER
from app.db.session import get_engine
from app.embeddings.base import ModelNotAvailableError
from app.embeddings.fastembed_provider import get_embedding_provider
from app.logging_config import configure_logging, get_logger
from app.middleware import RequestContextMiddleware
from app.retrieval.rerank import get_reranker
from app.retrieval.types import RERANKED_MODES
from app.worker.queue import ArqJobQueue


async def _warm_models() -> None:
    """Load the embedding model (and the reranker, if the retrieval mode uses it) in the
    background at startup, so the first search or question doesn't wait ~15 s for them.
    A missing model is logged, not fatal: the endpoints that need it return a clear 503."""
    try:
        await asyncio.to_thread(get_embedding_provider)
        get_logger("app").info("model.warm", model=get_settings().embedding_model)
        if get_settings().retrieval_mode in RERANKED_MODES:
            await asyncio.to_thread(get_reranker)
    except ModelNotAvailableError as exc:
        get_logger("app").warning("model.warm_failed", error=str(exc))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    app.state.redis = Redis.from_url(settings.redis_url)
    arq_pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    app.state.queue = ArqJobQueue(arq_pool)
    log = get_logger("app")
    log.info("startup", env=settings.app_env, llm_provider=settings.llm_provider)
    warmup = asyncio.create_task(_warm_models())
    try:
        yield
    finally:
        warmup.cancel()
        await app.state.redis.aclose()
        await arq_pool.aclose()
        await get_engine().dispose()
        log.info("shutdown")


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Hazwise API",
        version="0.1.0",
        description="HSE document intelligence and pre-job risk decision support. "
        "Advisory only: never a substitute for competent HSE review.",
        lifespan=lifespan,
    )

    for router in (
        health.router,
        system.router,
        auth.router,
        users.router,
        documents.router,
        search.router,
        conversations.router,
        conversations.feedback_router,
        incidents.router,
        risk.router,
        assessments.router,
        analytics.router,
        overview.router,
    ):
        app.include_router(router)

    # Order matters: the middleware added last runs first. CORS wraps everything,
    # so even error responses carry the right CORS headers.
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", CSRF_HEADER, "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    return app


app = create_app()
