"""The extraction service end to end, on real synthetic documents and a real database.

Each test names the property it protects: evidence is stored, re-runs are idempotent,
sources merge into one incident, a failure never wipes good values, and a reviewed
incident is never overwritten.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from arq.worker import Retry
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.roles import Role
from app.db.models import (
    CorrectiveAction,
    Document,
    DocumentChunk,
    Incident,
    IncidentExtraction,
    IncidentSource,
    Site,
    User,
)
from app.db.repositories.base import OrgContext
from app.documents.service import create_document
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.incidents.service import extract_document, pending_documents
from app.llm.base import LLMError, LLMRequest, StreamEvent, Tier
from app.llm.mock import MockProvider
from app.seed import seed_orgs
from app.storage.local import get_storage
from app.worker.extract import extract_incidents
from app.worker.ingest import ingest_document

CORPUS = Path(__file__).resolve().parents[3] / "data" / "synthetic" / "org_a"


@dataclass(frozen=True)
class Ingested:
    """Plain IDs: ORM objects expire when a test re-reads rows the service wrote."""

    id: uuid.UUID
    org_id: uuid.UUID


async def _ingest(session: AsyncSession, embedder: FastEmbedProvider, relative: str) -> Ingested:
    await seed_orgs(session, get_settings().demo_password)
    admin = (
        await session.execute(select(User).where(User.email == "admin@kestrel.example"))
    ).scalar_one()
    path = CORPUS / relative
    document = await create_document(
        session,
        OrgContext(admin.org_id, admin.id, Role.ADMIN),
        get_storage(),
        path.name,
        path.read_bytes(),
        max_bytes=20 * 1024 * 1024,
    )
    ingested = Ingested(document.id, document.org_id)
    assert await ingest_document({"embedder": embedder}, str(ingested.id)) == "ready"
    return ingested


async def _incident(session: AsyncSession, ref: str) -> Incident:
    session.expire_all()
    return (
        await session.execute(select(Incident).where(Incident.incident_ref == ref))
    ).scalar_one()


async def _count(session: AsyncSession, model: Any, *where: Any) -> int:
    return (
        await session.execute(select(func.count()).select_from(model).where(*where))
    ).scalar_one()


class _Failing:
    """A provider whose replies never validate (or that is down)."""

    name = "failing"

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def model_for(self, tier: Tier) -> str:
        return "failing"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        if self.error:
            raise self.error
        async for event in MockProvider().stream(
            LLMRequest(system="", messages=request.messages, purpose="general")
        ):
            yield event  # "[MOCK] ..." text: not JSON, so validation fails


@pytest.fixture
def mock() -> MockProvider:
    return MockProvider()


async def test_report_extraction_stores_incident_evidence_and_actions(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    result = await extract_document(doc.id, provider=mock, embedder=embedder)
    assert result.status == "succeeded"

    incident = await _incident(session, "IR-0030")
    kbr = (
        await session.execute(select(Site).where(Site.name == "Kestrel Bay Refinery (fictional)"))
    ).scalar_one()
    assert incident.org_id == doc.org_id
    assert (incident.site, incident.site_id) == (kbr.name, kbr.id)
    assert (incident.actual_severity, incident.incident_type) == (2, "property_damage")
    assert incident.title == "Property damage during Process operations"
    assert incident.review_status == "unreviewed"
    assert incident.summary_embedding is not None

    evidence = incident.field_evidence["actual_severity"]
    assert evidence["confidence"] == "high"
    assert evidence["quote"] == "Actual Severity: 2"
    chunk_ids = {
        str(c)
        for c in (
            await session.execute(
                select(DocumentChunk.id).where(DocumentChunk.document_id == doc.id)
            )
        ).scalars()
    }
    assert evidence["chunk_id"] in chunk_ids
    assert evidence["document_id"] == str(doc.id)

    extraction = (await session.execute(select(IncidentExtraction))).scalar_one()
    assert (extraction.status, extraction.attempts, extraction.provider) == ("succeeded", 1, "mock")
    assert extraction.incident_id == incident.id
    assert await _count(session, IncidentSource, IncidentSource.incident_id == incident.id) == 1
    actions = (await session.execute(select(CorrectiveAction))).scalars().all()
    assert len(actions) == 2
    assert {a.source for a in actions} == {"extracted"}


async def test_rerun_is_skipped_and_forced_rerun_does_not_duplicate(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    await extract_document(doc.id, provider=mock, embedder=embedder)

    again = await extract_document(doc.id, provider=_Failing(), embedder=embedder)
    assert again.status == "skipped"  # no second (paid) call
    assert await _count(session, IncidentExtraction) == 1

    forced = await extract_document(doc.id, provider=mock, embedder=embedder, force=True)
    assert forced.status == "succeeded"
    assert await _count(session, IncidentExtraction) == 2  # history is kept
    assert await _count(session, Incident) == 1
    assert await _count(session, IncidentSource) == 1
    assert await _count(session, CorrectiveAction) == 2


async def test_log_rows_and_report_merge_into_one_incident(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    log = await _ingest(session, embedder, "logs/incident_log.csv")
    report = await _ingest(session, embedder, "reports/ir-0030_fire.txt")

    imported = await extract_document(log.id, provider=_Failing(), embedder=embedder)
    assert imported.status == "imported"  # CSV never calls the model
    assert imported.incidents == 40
    assert await _count(session, Incident) == 40

    await extract_document(report.id, provider=mock, embedder=embedder)
    assert await _count(session, Incident) == 40  # the report joined its log row
    incident = await _incident(session, "IR-0030")
    assert await _count(session, IncidentSource, IncidentSource.incident_id == incident.id) == 2
    assert incident.review_flags == []  # the sources agree
    assert incident.field_evidence["actual_severity"]["source"] == "report"
    assert incident.equipment == "Electrical cabinet EC-14"  # only the report has it

    csv_rows = await _count(session, IncidentExtraction, IncidentExtraction.provider == "csv")
    assert csv_rows == 40
    log_only = await _incident(session, "IL-0001")
    assert log_only.field_evidence["actual_severity"]["row"] >= 1

    # Re-importing the same log changes nothing.
    assert (await extract_document(log.id, provider=mock, embedder=embedder)).status == "skipped"


async def test_action_log_rows_attach_once_whichever_arrives_first(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    actions_log = await _ingest(session, embedder, "logs/corrective_actions.csv")
    report = await _ingest(session, embedder, "reports/ir-0030_fire.txt")

    early = await extract_document(actions_log.id, provider=mock, embedder=embedder)
    assert early.status == "imported"
    assert early.unmatched_rows > 0  # no incidents exist yet
    assert await _count(session, CorrectiveAction) == 0

    await extract_document(report.id, provider=mock, embedder=embedder)
    incident = await _incident(session, "IR-0030")
    actions = (
        (
            await session.execute(
                select(CorrectiveAction).where(CorrectiveAction.incident_id == incident.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(actions) == 2  # the logged rows matched the report's actions
    assert all(a.action_ref and a.action_ref.startswith("CA-") for a in actions)
    assert all(a.status in {"open", "in_progress", "closed"} for a in actions)

    # Importing the log again updates in place.
    await extract_document(actions_log.id, provider=mock, embedder=embedder)
    assert await _count(session, CorrectiveAction) == 2


async def test_a_failed_reextraction_keeps_the_previous_values(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    await extract_document(doc.id, provider=mock, embedder=embedder)

    failed = await extract_document(doc.id, provider=_Failing(), embedder=embedder, force=True)
    assert failed.status == "failed"
    rows = (await session.execute(select(IncidentExtraction.status))).scalars().all()
    assert sorted(rows) == ["failed", "succeeded"]
    failure = (
        await session.execute(
            select(IncidentExtraction).where(IncidentExtraction.status == "failed")
        )
    ).scalar_one()
    assert failure.attempts == 2 and failure.error and "JSON" in failure.error
    assert (await _incident(session, "IR-0030")).actual_severity == 2


async def test_reviewed_incident_is_not_overwritten(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    await extract_document(doc.id, provider=mock, embedder=embedder)
    incident = await _incident(session, "IR-0030")
    original = incident.root_cause
    evidence = {
        **incident.field_evidence,
        "root_cause": {"source": "reviewer", "original": original},
    }
    await session.execute(
        update(Incident)
        .where(Incident.id == incident.id)
        .values(review_status="corrected", root_cause="Reviewer's wording", field_evidence=evidence)
    )
    await session.commit()

    await extract_document(doc.id, provider=mock, embedder=embedder, force=True)
    after = await _incident(session, "IR-0030")
    assert after.root_cause == "Reviewer's wording"
    assert after.review_status == "corrected"
    assert after.review_flags == []  # the source still says what the reviewer replaced


async def test_documents_that_are_not_incidents_are_skipped(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    procedure = next((CORPUS / "procedures").iterdir())
    doc = await _ingest(session, embedder, f"procedures/{procedure.name}")
    assert (await extract_document(doc.id, provider=mock, embedder=embedder)).status == "skipped"


class _RecordingRedis:
    def __init__(self) -> None:
        self.jobs: list[tuple[Any, ...]] = []
        self.ids: set[str] = set()

    async def enqueue_job(self, name: str, *args: Any, _job_id: str | None = None) -> Any:
        if _job_id in self.ids:  # Arq refuses a job ID it already holds
            return None
        self.ids.add(_job_id or "")
        self.jobs.append((name, *args, _job_id))
        return object()


async def test_ingestion_queues_extraction_for_incident_sources_only(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    report = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    procedure = next((CORPUS / "procedures").iterdir())
    other = await _ingest(session, embedder, f"procedures/{procedure.name}")
    redis = _RecordingRedis()
    for doc in (report, other):
        await session.execute(
            update(Document).where(Document.id == doc.id).values(status="uploaded")
        )
    await session.commit()

    assert await ingest_document({"embedder": embedder, "redis": redis}, str(report.id)) == "ready"
    assert await ingest_document({"embedder": embedder, "redis": redis}, str(other.id)) == "ready"
    assert [(name, doc_id, force) for name, doc_id, force, _ in redis.jobs] == [
        ("extract_incidents", str(report.id), False)
    ]
    assert redis.jobs[0][3].startswith(f"extract:{report.id}:")


async def test_backfill_selects_pending_sources_logs_first(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    done = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    pending = await _ingest(session, embedder, "reports/ir-0038_simops.pdf")
    log = await _ingest(session, embedder, "logs/incident_log.csv")
    procedure = next((CORPUS / "procedures").iterdir())
    await _ingest(session, embedder, f"procedures/{procedure.name}")
    await extract_document(done.id, provider=mock, embedder=embedder)

    selected = await pending_documents(session, org_slug=None, force=False)
    assert [d.id for d in selected] == [log.id, pending.id]  # logs first, done skipped
    forced = await pending_documents(session, org_slug="kestrel-energy-demo", force=True)
    assert {d.id for d in forced} == {log.id, pending.id, done.id}
    assert await pending_documents(session, org_slug="harrow-petrochem-demo", force=True) == []


async def test_provider_outage_retries_then_records_a_failure(
    session: AsyncSession, embedder: FastEmbedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    down = _Failing(LLMError("Could not reach the provider. Try again shortly."))
    monkeypatch.setattr("app.worker.extract.get_llm_provider", lambda: down)

    with pytest.raises(Retry):
        await extract_incidents({"embedder": embedder, "job_try": 1}, str(doc.id))
    assert await _count(session, IncidentExtraction) == 0  # an outage isn't a bad document

    last_try = {"embedder": embedder, "job_try": 3}
    assert await extract_incidents(last_try, str(doc.id)) == "failed"
    failure = (await session.execute(select(IncidentExtraction))).scalar_one()
    assert failure.status == "failed" and "reach the provider" in (failure.error or "")
