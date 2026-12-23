"""Arq worker entry point: `arq app.worker.settings.WorkerSettings`.

Heavy work (parsing, chunking, embedding) always runs here, never inside an API
request. The embedding model is loaded once per worker process, at startup.
"""

import asyncio
from typing import Any, ClassVar

from arq import cron, func
from arq.connections import RedisSettings

from app.config import get_settings, worker_max_jobs
from app.embeddings.base import ModelNotAvailableError
from app.embeddings.fastembed_provider import get_embedding_provider
from app.logging_config import configure_logging, get_logger
from app.worker.assess import analyse_assessment, recover_stale_assessments
from app.worker.extract import extract_incidents
from app.worker.ingest import ingest_document, recover_stale_documents
from app.worker.password_reset import send_password_reset_email
from app.worker.queue import PASSWORD_RESET_TASK

_log = get_logger("app.worker")


async def ping(ctx: dict[str, Any]) -> str:
    _log.info("task_ping", job_id=ctx.get("job_id"))
    return "pong"


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, json=settings.log_json)
    try:
        ctx["embedder"] = await asyncio.to_thread(get_embedding_provider)
    except ModelNotAvailableError as exc:
        # Keep the worker up: jobs will fail with a clear, user-visible reason
        # instead of the worker crash-looping silently.
        ctx["embedder"] = None
        _log.error("embedding_model_unavailable", error=str(exc))
    _log.info("worker_startup", env=settings.app_env, embedder_ready=ctx["embedder"] is not None)
    # Documents and analyses left by a worker that died get picked up again.
    await recover_stale_documents(ctx)
    await recover_stale_assessments(ctx)


async def shutdown(ctx: dict[str, Any]) -> None:
    _log.info("worker_shutdown")


class WorkerSettings:
    functions: ClassVar[list[Any]] = [
        ping,
        ingest_document,
        recover_stale_documents,
        extract_incidents,
        func(analyse_assessment, timeout=get_settings().assessment_job_timeout_s),
        recover_stale_assessments,
        # keep_result=0: the job's argument is an email address, so don't keep it in Redis
        # after the job has run (ADR-091).
        func(send_password_reset_email, name=PASSWORD_RESET_TASK, keep_result=0),
    ]
    cron_jobs: ClassVar[list[Any]] = [
        cron(recover_stale_documents, minute=set(range(0, 60, 5)), run_at_startup=False),
        cron(recover_stale_assessments, minute=set(range(2, 60, 5)), run_at_startup=False),
    ]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    # Embedding is CPU-bound: jobs x EMBEDDING_THREADS stays within the core count (ADR-032).
    max_jobs = worker_max_jobs(get_settings())
    job_timeout = get_settings().ingest_job_timeout_s
