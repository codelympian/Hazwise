"""The incident extraction task run by the Arq worker (Phase 5).

Queued after a document is ingested, if it's an incident source (report, near miss,
incident log, corrective-action log), and by `make extract` for backfills.

Job IDs make duplicates rare: `extract:<document>:<processed_at>`, so a document is
queued once per processing, and reprocessing it queues it again. A forced run gets
a unique ID. The service skips work already done, so a duplicate that slips through
costs nothing (see app/incidents/service.py).
"""

import time
import uuid
from datetime import datetime
from typing import Any

from arq.worker import Retry

from app.incidents.service import EXTRACTABLE_TYPES, extract_document, record_provider_failure
from app.llm.base import LLMConfigError, LLMError, LLMRejectedError
from app.llm.factory import get_llm_provider
from app.logging_config import get_logger

EXTRACT_TASK = "extract_incidents"
# A provider outage is retried with growing delays (1, then 2 minutes); after the
# last try it's recorded on the document, and `make extract` can run it again. A
# rejected request (bad request, credentials, model) is recorded at once.
MAX_PROVIDER_TRIES = 3

_log = get_logger("app.worker.extract")


def extraction_job_id(document_id: uuid.UUID, processed_at: datetime | None, force: bool) -> str:
    if force:
        return f"extract:{document_id}:force:{time.time_ns()}"
    stamp = int(processed_at.timestamp()) if processed_at else 0
    return f"extract:{document_id}:{stamp}"


async def enqueue_extraction(
    redis: Any,
    document_id: uuid.UUID,
    doc_type: str | None,
    processed_at: datetime | None,
    *,
    force: bool = False,
) -> bool:
    """Queue extraction for an incident source. False if not applicable or a
    job with the same ID is already queued or recently finished."""
    if redis is None or doc_type not in EXTRACTABLE_TYPES:
        return False
    job = await redis.enqueue_job(
        EXTRACT_TASK,
        str(document_id),
        force,
        _job_id=extraction_job_id(document_id, processed_at, force),
    )
    return job is not None


async def extract_incidents(ctx: dict[str, Any], document_id: str, force: bool = False) -> str:
    doc_id = uuid.UUID(document_id)
    log = _log.bind(document_id=document_id, job_id=ctx.get("job_id"))
    provider_name = "unknown"
    try:
        provider = get_llm_provider()
        provider_name = provider.name
        result = await extract_document(
            doc_id, provider=provider, embedder=ctx.get("embedder"), force=force
        )
    except (LLMConfigError, LLMRejectedError) as exc:  # retrying gets the same answer
        log.error("extract_provider_refused", error=str(exc))
        await record_provider_failure(doc_id, provider_name, str(exc))
        return "failed"
    except LLMError as exc:
        job_try = int(ctx.get("job_try", 1))
        if job_try < MAX_PROVIDER_TRIES:
            log.warning("extract_provider_error_retrying", error=str(exc), job_try=job_try)
            raise Retry(defer=60 * job_try) from exc
        log.error("extract_provider_error", error=str(exc), job_try=job_try)
        await record_provider_failure(doc_id, provider_name, str(exc))
        return "failed"
    log.info(
        "extract_done",
        status=result.status,
        incidents=result.incidents,
        failed_rows=result.failed_rows,
        unmatched_rows=result.unmatched_rows,
        reason=result.reason,
    )
    return result.status
