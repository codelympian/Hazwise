"""The analysis task run by the Arq worker (Phase 7, ADR-058).

The API queues `analyse_assessment` after setting the assessment's run to `queued`;
the page polls until it is `done` or `failed`. The claim in the pipeline makes a
duplicate delivery a no-op, so jobs carry no custom ID and recovery can simply queue
again (see app/assessments/pipeline.py).
"""

import uuid
from typing import Any

from sqlalchemy import select

from app.assessments.pipeline import run_analysis, stale_run
from app.config import get_settings
from app.db.models.assessment import JobAssessment
from app.db.session import get_sessionmaker
from app.llm.base import LLMConfigError, LLMProvider
from app.llm.factory import get_llm_provider
from app.logging_config import get_logger

ANALYSE_TASK = "analyse_assessment"
_log = get_logger("app.worker.assess")


def _provider(ctx: dict[str, Any]) -> LLMProvider | None:
    if "llm" in ctx:  # tests inject a provider
        provider: LLMProvider | None = ctx["llm"]
        return provider
    try:
        return get_llm_provider()
    except LLMConfigError as exc:
        _log.error("llm_provider_unavailable", error=str(exc))
        return None


async def analyse_assessment(ctx: dict[str, Any], assessment_id: str) -> str:
    # The job carries only an ID the API generated; the run acts within that
    # assessment's own org, never across orgs.
    return await run_analysis(
        get_sessionmaker(),
        uuid.UUID(assessment_id),
        provider=_provider(ctx),
        embedder=ctx.get("embedder"),
        job_id=ctx.get("job_id"),
    )


async def recover_stale_assessments(ctx: dict[str, Any]) -> int:
    """Cron task (every 5 min, and at startup): queue again runs whose job was lost or
    whose worker died. The new job's claim takes the stale run over."""
    timeout = get_settings().assessment_job_timeout_s
    async with get_sessionmaker()() as session:
        stale = list(
            (await session.execute(select(JobAssessment.id).where(stale_run(timeout)))).scalars()
        )
    for assessment_id in stale:
        await ctx["redis"].enqueue_job(ANALYSE_TASK, str(assessment_id))
    if stale:
        _log.warning("stale_assessments_requeued", count=len(stale), ids=[str(i) for i in stale])
    return len(stale)
