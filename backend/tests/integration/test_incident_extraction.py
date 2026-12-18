"""The extraction service end to end, on real synthetic documents and a real database.

Each test names the property it protects: evidence is stored, re-runs are idempotent,
sources merge into one incident, a failure never wipes good values, and a reviewed
incident is never overwritten.
"""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from arq.worker import Retry
from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import (
    CorrectiveAction,
    Document,
    DocumentChunk,
    Incident,
    IncidentExtraction,
    IncidentSource,
    Site,
)
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.incidents.service import extract_document, pending_documents
from app.llm.base import LLMError, LLMRejectedError, LLMRequest, StreamEvent, Tier
from app.llm.mock import MockProvider
from app.worker.extract import extract_incidents
from app.worker.ingest import ingest_document
from tests.helpers import login
from tests.integration.corpus import CORPUS, ingest_bytes, ingest_corpus_file

_ingest = ingest_corpus_file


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


async def test_a_rejected_request_fails_without_retrying(
    session: AsyncSession, embedder: FastEmbedProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A 400 (or bad credentials) gets the same answer every time: retrying only delays
    # the failure by minutes, as the extraction eval's schema error showed (ADR-047).
    doc = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    refused = _Failing(LLMRejectedError("The provider rejected the request."))
    monkeypatch.setattr("app.worker.extract.get_llm_provider", lambda: refused)

    assert await extract_incidents({"embedder": embedder, "job_try": 1}, str(doc.id)) == "failed"
    failure = (await session.execute(select(IncidentExtraction))).scalar_one()
    assert failure.status == "failed" and "rejected the request" in (failure.error or "")


# Several short accounts with no report header: the extraction comes back blank.
_MULTI_INCIDENT = (
    b"Incident Reports, Volume 4\n\n"
    b"This volume collects short accounts of several unrelated events at different companies.\n\n"
    b"At a chemical plant a worker opened a valve on the wrong line and ammonia escaped.\n\n"
    b"At a steel mill a corroded pipe failed and released hot water onto a walkway.\n"
)


async def test_a_blank_extraction_creates_no_incident_and_is_not_repeated(
    session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    # Real-document brief item 6: a 13-incident volume produced one blank "Incident".
    doc = await ingest_bytes(session, embedder, "incident_reports_vol4.txt", _MULTI_INCIDENT)
    assert (await session.get(Document, doc.id)).doc_type == "incident_report"  # type: ignore[union-attr]

    result = await extract_document(doc.id, provider=mock, embedder=embedder)
    assert result.status == "no_incident"
    assert result.incidents == 0
    assert await _count(session, Incident, Incident.org_id == doc.org_id) == 0
    row = (
        await session.execute(
            select(IncidentExtraction).where(IncidentExtraction.document_id == doc.id)
        )
    ).scalar_one()
    assert row.status == "no_incident"
    assert row.incident_id is None
    assert row.validated_output is not None  # kept as produced, for the audit trail

    # Asked again (a re-queued job), the model isn't called a second time.
    again = await extract_document(doc.id, provider=mock, embedder=embedder)
    assert again.status == "skipped"


async def test_the_document_says_why_no_incident_was_created(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider, mock: MockProvider
) -> None:
    blank = await ingest_bytes(session, embedder, "incident_reports_vol4.txt", _MULTI_INCIDENT)
    report = await _ingest(session, embedder, "reports/ir-0030_fire.txt")
    for doc in (blank, report):
        await extract_document(doc.id, provider=mock, embedder=embedder)
    await login(client, "engineer@kestrel.example", get_settings().demo_password)

    note = (await client.get(f"/documents/{blank.id}")).json()["extraction_note"]
    assert note.startswith("No incident was created")
    assert "several" in note
    assert (await client.get(f"/documents/{report.id}")).json()["extraction_note"] is None


# ---------------------------------------------------------------- volumes (item 11)

_VOLUME = (
    b"Incident Reports, Volume 9 (fictional)\n\n"
    b"SUMMARY\n\n"
    b"This volume collects two unrelated events at fictional companies.\n\n"
    b"1. Alder Chemicals\n\n"
    b"March 3, 2021\n\n"
    b"Date of Incident: 2021-03-03\n"
    b"Incident Type: Fire\n\n"
    b"INCIDENT SUMMARY\n\n"
    b"A pump seal failed and released solvent vapour, which ignited.\n\n"
    b"2. Birch Refining\n\n"
    b"June 14, 2022\n\n"
    b"Date of Incident: 2022-06-14\n"
    b"Incident Type: Injury\n\n"
    b"A worker opened a flange on a line that had not been isolated.\n"
)


class _Counting:
    """The mock provider, counting calls and optionally failing on one section."""

    name = "mock"

    def __init__(self, fail_on: str | None = None, error: Exception | None = None) -> None:
        self.calls = 0
        self.fail_on, self.error = fail_on, error
        self.inner = MockProvider()

    def model_for(self, tier: Tier) -> str:
        return self.inner.model_for(tier)

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        self.calls += 1
        if self.fail_on and self.fail_on in request.messages[0].content:
            if self.error:
                raise self.error
            async for event in _Failing().stream(request):
                yield event
            return
        async for event in self.inner.stream(request):
            yield event


async def _volume_incidents(session: AsyncSession, document_id: Any) -> list[tuple[int, str]]:
    session.expire_all()
    rows = await session.execute(
        select(IncidentSource.csv_row, Incident.incident_date)
        .join(Incident, Incident.id == IncidentSource.incident_id)
        .where(IncidentSource.document_id == document_id)
        .order_by(IncidentSource.csv_row)
    )
    return [(r.csv_row, r.incident_date.isoformat()) for r in rows]


async def test_a_volume_creates_one_incident_per_section(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_bytes(session, embedder, "incident_reports_vol9.txt", _VOLUME)
    provider = _Counting()
    result = await extract_document(doc.id, provider=provider, embedder=embedder)
    assert (result.status, result.incidents, result.failed_rows) == ("succeeded", 2, 0)
    assert provider.calls == 2  # one call per section, not one for the whole volume
    assert await _volume_incidents(session, doc.id) == [(1, "2021-03-03"), (2, "2022-06-14")]

    rows = (
        await session.execute(
            select(IncidentExtraction).where(IncidentExtraction.document_id == doc.id)
        )
    ).scalars()
    assert sorted((r.source_row, r.status, r.incident_id is not None) for r in rows) == [
        (1, "succeeded", True),
        (2, "succeeded", True),
    ]


async def test_a_volume_runs_again_without_model_calls_or_duplicates(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_bytes(session, embedder, "incident_reports_vol9.txt", _VOLUME)
    await extract_document(doc.id, provider=_Counting(), embedder=embedder)

    again = _Counting()
    result = await extract_document(doc.id, provider=again, embedder=embedder)
    assert (result.status, again.calls) == ("skipped", 0)

    forced = _Counting()
    result = await extract_document(doc.id, provider=forced, embedder=embedder, force=True)
    assert (result.status, result.incidents, forced.calls) == ("succeeded", 2, 2)
    assert await _volume_incidents(session, doc.id) == [(1, "2021-03-03"), (2, "2022-06-14")]
    assert await _count(session, Incident, Incident.org_id == doc.org_id) == 2


async def test_after_a_provider_error_the_retry_pays_only_for_missing_sections(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_bytes(session, embedder, "incident_reports_vol9.txt", _VOLUME)
    down = _Counting(fail_on="Birch Refining", error=LLMError("Could not reach the provider."))
    with pytest.raises(LLMError):  # the worker turns this into an arq retry
        await extract_document(doc.id, provider=down, embedder=embedder)
    assert await _volume_incidents(session, doc.id) == [(1, "2021-03-03")]

    retry = _Counting()
    result = await extract_document(doc.id, provider=retry, embedder=embedder)
    assert (result.status, result.incidents, retry.calls) == ("succeeded", 1, 1)
    assert await _volume_incidents(session, doc.id) == [(1, "2021-03-03"), (2, "2022-06-14")]


async def test_a_section_that_fails_validation_is_retried_on_its_own(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_bytes(session, embedder, "incident_reports_vol9.txt", _VOLUME)
    result = await extract_document(
        doc.id,
        provider=_Counting(fail_on="Birch Refining"),
        embedder=embedder,
    )
    assert (result.status, result.incidents, result.failed_rows) == ("succeeded", 1, 1)
    failed = (
        await session.execute(
            select(IncidentExtraction).where(
                IncidentExtraction.document_id == doc.id, IncidentExtraction.status == "failed"
            )
        )
    ).scalar_one()
    assert (failed.source_row, failed.incident_id) == (2, None)

    retry = _Counting()
    result = await extract_document(doc.id, provider=retry, embedder=embedder)
    assert (result.incidents, retry.calls) == (1, 1)
    assert await _volume_incidents(session, doc.id) == [(1, "2021-03-03"), (2, "2022-06-14")]

    # Incidents were created, so the document doesn't say none were.
    await login(client, "engineer@kestrel.example", get_settings().demo_password)
    assert (await client.get(f"/documents/{doc.id}")).json()["extraction_note"] is None
