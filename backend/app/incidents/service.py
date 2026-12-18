"""Incident extraction against the database: one document in, incidents out.

Idempotency (backend-design:idempotency-and-side-effects). "What if this runs twice?"

- A document already extracted (same prompt version, since it was last processed)
  is skipped before any model call, so a duplicate job costs nothing. `force=True`
  re-extracts on purpose; the earlier extraction stays as history.
- The model call happens between two short transactions, never inside one.
- Incidents are found or created with INSERT ... ON CONFLICT on (org, incident ref);
  source links with ON CONFLICT DO NOTHING; corrective actions are upserted by their
  log reference or matched on description. Repeating any write changes nothing.
- The incident is rebuilt from the latest successful extraction of each source
  (`merge.build_incident`), so the result doesn't depend on job order, and a failed
  re-extraction never wipes values an earlier one found.
- A volume of several incident reports is extracted one section at a time (ADR-087).
  The unit of work is (document, section number): a section that already succeeded
  since the document was last processed is skipped before its model call, so a retry
  after a provider error pays only for the sections still missing. Each section's
  incident is found by (document, section), as a CSV row's is by (document, row).

Known gap: two jobs for the same document passing the "already extracted?" check at
the same instant both pay for a model call. The rebuild still gives one identical
incident; the cost is one duplicate fast-model call. Arq's job IDs make it rare.
"""

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.document import DocType, Document, DocumentChunk, DocumentStatus, FileType
from app.db.models.incident import (
    ActionSource,
    CorrectiveAction,
    ExtractionStatus,
    Incident,
    IncidentExtraction,
    IncidentSource,
    ReviewStatus,
    Site,
)
from app.db.models.organization import Organization
from app.db.session import get_sessionmaker
from app.embeddings.base import EmbeddingProvider
from app.incidents.csv_import import (
    ActionLogRow,
    CsvFormatError,
    parse_corrective_action_log,
    parse_incident_log,
)
from app.incidents.evidence import SourceChunk, extraction_evidence
from app.incidents.extract import PROMPT_VERSION, ExtractionOutcome, run_extraction
from app.incidents.merge import (
    MERGE_FIELDS,
    SourceExtraction,
    build_incident,
    embedding_text,
    flags_after_review,
    text_key,
)
from app.incidents.normalize import SiteNormaliser, SiteRef
from app.incidents.schema import NO_INCIDENT_NOTE, Extraction, finds_no_incident, values_of
from app.incidents.source import (
    ReportSection,
    document_blocks,
    render_blocks,
    report_sections,
)
from app.llm.base import LLMProvider
from app.logging_config import get_logger
from app.risk.codes import IncidentCoder
from app.risk.coding import apply_codes, load_coder
from app.storage.local import get_storage

_log = get_logger("app.incidents")

REPORT_TYPES = frozenset({DocType.INCIDENT_REPORT.value, DocType.NEAR_MISS.value})
EXTRACTABLE_TYPES = REPORT_TYPES | {
    DocType.INCIDENT_LOG.value,
    DocType.CORRECTIVE_ACTION_LOG.value,
}
CSV_PROVIDER = "csv"
CSV_PROMPT_VERSION = "csv-v1"  # the importer's version, recorded like a prompt version


@dataclass(frozen=True)
class ExtractResult:
    status: Literal["succeeded", "failed", "skipped", "imported", "no_incident"]
    incidents: int = 0
    failed_rows: int = 0
    unmatched_rows: int = 0
    reason: str | None = None


# ---------------------------------------------------------------- entry points


async def extract_document(
    document_id: uuid.UUID,
    *,
    provider: LLMProvider,
    embedder: EmbeddingProvider | None,
    force: bool = False,
) -> ExtractResult:
    """Extract incidents from one document. Provider errors (`LLMError`) propagate."""
    sessions = get_sessionmaker()
    async with sessions() as session:
        doc = await session.get(Document, document_id)
        if doc is None or doc.status != DocumentStatus.READY.value:
            return ExtractResult("skipped", reason="document isn't ready")
        if doc.doc_type not in EXTRACTABLE_TYPES:
            return ExtractResult("skipped", reason=f"{doc.doc_type} isn't an incident source")
        if doc.doc_type == DocType.CORRECTIVE_ACTION_LOG.value:
            return await _import_action_log(session, doc)
        version = (
            CSV_PROMPT_VERSION if doc.doc_type == DocType.INCIDENT_LOG.value else PROMPT_VERSION
        )
        if not force and await _already_extracted(session, doc, version):
            return ExtractResult("skipped", reason="already extracted")
        if doc.doc_type == DocType.INCIDENT_LOG.value:
            return await _import_incident_log(session, doc, embedder)

        data = get_storage().get(doc.storage_key)
        blocks = await asyncio.to_thread(document_blocks, data, FileType(doc.file_type))
        sections = report_sections(blocks)
        chunks = await _chunks(session, doc.id)
        title = doc.title or doc.filename
        if sections:
            done = set() if force else await _sections_done(session, doc, PROMPT_VERSION)
            sections = [s for s in sections if s.number not in done]
            if not sections:
                return ExtractResult("skipped", reason="already extracted")
        await session.rollback()  # end the read transaction before the model call

    if sections:
        return await _extract_sections(document_id, sections, chunks, title, provider, embedder)
    text = render_blocks(blocks)
    outcome = await run_extraction(provider, text, title=title)  # outside any transaction

    async with sessions() as session:
        doc = await session.get(Document, document_id)
        if doc is None:  # deleted while the model was working
            return ExtractResult("skipped", reason="document was deleted")
        return await _store_report_extraction(session, doc, outcome, chunks, embedder)


_QUEUE_ORDER = {
    DocType.INCIDENT_LOG.value: 0,  # cheap, and creates most incidents
    DocType.INCIDENT_REPORT.value: 1,
    DocType.NEAR_MISS.value: 1,
    DocType.CORRECTIVE_ACTION_LOG.value: 2,  # attaches to incidents that exist
}


async def pending_documents(
    session: AsyncSession, *, org_slug: str | None, force: bool
) -> list[Document]:
    """Ready incident sources still to extract (all of them with `force`), logs first.
    Action logs are always included: importing one again is a cheap upsert."""
    query = select(Document).where(
        Document.status == DocumentStatus.READY.value,
        Document.doc_type.in_(EXTRACTABLE_TYPES),
    )
    if org_slug is not None:
        query = query.join(Organization, Organization.id == Document.org_id).where(
            Organization.slug == org_slug
        )
    docs = list((await session.execute(query)).scalars())
    selected = []
    for doc in docs:
        if doc.doc_type == DocType.CORRECTIVE_ACTION_LOG.value or force:
            selected.append(doc)
            continue
        version = (
            CSV_PROMPT_VERSION if doc.doc_type == DocType.INCIDENT_LOG.value else PROMPT_VERSION
        )
        if not await _already_extracted(session, doc, version):
            selected.append(doc)
    return sorted(selected, key=lambda d: (_QUEUE_ORDER[d.doc_type], d.filename, str(d.id)))


async def record_provider_failure(document_id: uuid.UUID, provider: str, error: str) -> None:
    """The provider stayed unavailable for every retry: record it on the document."""
    async with get_sessionmaker()() as session:
        doc = await session.get(Document, document_id)
        if doc is None or doc.doc_type not in REPORT_TYPES:
            return
        session.add(
            IncidentExtraction(
                org_id=doc.org_id,
                document_id=doc.id,
                status=ExtractionStatus.FAILED.value,
                provider=provider,
                prompt_version=PROMPT_VERSION,
                attempts=0,
                error=error[:1000],
            )
        )
        await session.commit()


# ---------------------------------------------------------------- reports (LLM)


async def _extract_sections(
    document_id: uuid.UUID,
    sections: list[ReportSection],
    chunks: list[SourceChunk],
    title: str,
    provider: LLMProvider,
    embedder: EmbeddingProvider | None,
) -> ExtractResult:
    """One model call per section, each stored in its own short transaction. A provider
    error stops the loop and propagates (the job retries); finished sections stay."""
    results = []
    for section in sections:
        outcome = await run_extraction(provider, section.text, title=f"{title}: {section.heading}")
        async with get_sessionmaker()() as session:
            doc = await session.get(Document, document_id)
            if doc is None:  # deleted while the model was working
                return ExtractResult("skipped", reason="document was deleted")
            results.append(
                await _store_report_extraction(
                    session,
                    doc,
                    outcome,
                    _on_pages(chunks, section),
                    embedder,
                    section=section.number,
                )
            )
    incidents = sum(r.incidents for r in results)
    failed = sum(r.status == "failed" for r in results)
    _log.info(
        "volume_extracted",
        document_id=str(document_id),
        sections=len(sections),
        incidents=incidents,
        failed_sections=failed,
    )
    status: Literal["succeeded", "failed", "no_incident"] = (
        "succeeded" if incidents else "failed" if failed else "no_incident"
    )
    return ExtractResult(status, incidents=incidents, failed_rows=failed)


def _on_pages(chunks: list[SourceChunk], section: ReportSection) -> list[SourceChunk]:
    """The chunks on a section's pages, so a value's evidence can't point at another
    incident in the same volume. Formats without pages keep every chunk."""
    if section.page_start is None or section.page_end is None:
        return chunks
    lo, hi = section.page_start, section.page_end
    inside = [c for c in chunks if c.page is not None and lo <= c.page <= hi]
    return inside or chunks


async def _store_report_extraction(
    session: AsyncSession,
    doc: Document,
    outcome: ExtractionOutcome,
    chunks: list[SourceChunk],
    embedder: EmbeddingProvider | None,
    *,
    section: int | None = None,
) -> ExtractResult:
    extraction = outcome.extraction
    row = IncidentExtraction(
        org_id=doc.org_id,
        document_id=doc.id,
        source_row=section,
        status=outcome.status,
        provider=outcome.provider,
        model=outcome.model,
        prompt_version=outcome.prompt_version,
        attempts=outcome.attempts,
        raw_output=outcome.raw_output,
        validated_output=extraction.model_dump(mode="json") if extraction else None,
        field_evidence=extraction_evidence(extraction, chunks) if extraction else {},
        error=outcome.error,
        input_tokens=outcome.input_tokens,
        output_tokens=outcome.output_tokens,
        cost_usd=outcome.cost_usd,
        latency_ms=outcome.latency_ms,
    )
    session.add(row)
    if extraction is None:
        await session.commit()
        _log.info("extraction_failed", document_id=str(doc.id), error=outcome.error)
        return ExtractResult("failed", reason=outcome.error)
    if finds_no_incident(extraction):
        # A volume of several incidents (or none) comes back blank. Keep the output for
        # the audit trail, but don't create an empty incident from it (ADR-082).
        row.status = ExtractionStatus.NO_INCIDENT.value
        await session.commit()
        _log.info("extraction_found_no_incident", document_id=str(doc.id))
        return ExtractResult("no_incident", reason=NO_INCIDENT_NOTE)

    incident = await _find_or_create_incident(session, doc, extraction.incident_ref.value, section)
    await _link_source(session, incident, doc, section)
    row.incident_id = incident.id
    await session.flush()
    await _rebuild(session, incident, embedder)
    await _add_report_actions(session, incident, doc, extraction)
    if incident.incident_ref:
        logged = await _logged_action_rows(session, doc.org_id)
        for log_doc, action in logged:
            if action.incident_ref == incident.incident_ref:
                await _upsert_logged_action(session, incident, log_doc, action)
    await session.commit()
    return ExtractResult("succeeded", incidents=1)


async def _add_report_actions(
    session: AsyncSession, incident: Incident, doc: Document, extraction: Extraction
) -> None:
    """Add the report's corrective actions that the incident doesn't have yet."""
    existing = await _actions_of(session, incident.id)
    known = {text_key(a.description) for a in existing}
    for item in extraction.corrective_actions:
        key = text_key(item.description)
        if key in known:
            continue
        known.add(key)
        session.add(
            CorrectiveAction(
                org_id=incident.org_id,
                incident_id=incident.id,
                description=item.description,
                owner=item.owner,
                due_date=item.due_date,
                source=ActionSource.EXTRACTED.value,
                document_id=doc.id,
            )
        )
    await session.flush()


# ---------------------------------------------------------------- CSV logs


async def _import_incident_log(
    session: AsyncSession, doc: Document, embedder: EmbeddingProvider | None
) -> ExtractResult:
    try:
        rows = parse_incident_log(get_storage().get(doc.storage_key))
    except CsvFormatError as exc:
        session.add(_csv_extraction(doc, None, ExtractionStatus.FAILED.value, error=str(exc)))
        await session.commit()
        return ExtractResult("failed", reason=str(exc))

    touched: dict[uuid.UUID, Incident] = {}
    failed = 0
    for row in rows:
        if row.extraction is None:
            failed += 1
            session.add(
                _csv_extraction(
                    doc, row.row, ExtractionStatus.FAILED.value, raw=row.raw, error=row.error
                )
            )
            continue
        incident = await _find_or_create_incident(
            session, doc, row.extraction.incident_ref.value, row.row
        )
        await _link_source(session, incident, doc, row.row)
        extraction = _csv_extraction(
            doc,
            row.row,
            ExtractionStatus.SUCCEEDED.value,
            raw=row.raw,
            validated=row.extraction.model_dump(mode="json"),
            evidence=row.evidence,
        )
        extraction.incident_id = incident.id
        session.add(extraction)
        touched[incident.id] = incident
    await session.flush()

    logged = await _logged_action_rows(session, doc.org_id)
    coder = await load_coder(session, doc.org_id)  # once for the whole log
    for incident in touched.values():
        await _rebuild(session, incident, embedder, coder)
        for log_doc, action in logged:
            if incident.incident_ref and action.incident_ref == incident.incident_ref:
                await _upsert_logged_action(session, incident, log_doc, action)
    await session.commit()
    _log.info(
        "incident_log_imported", document_id=str(doc.id), incidents=len(touched), failed_rows=failed
    )
    return ExtractResult("imported", incidents=len(touched), failed_rows=failed)


def _csv_extraction(
    doc: Document,
    row: int | None,
    status: str,
    *,
    raw: dict[str, str] | None = None,
    validated: dict[str, Any] | None = None,
    evidence: dict[str, Any] | None = None,
    error: str | None = None,
) -> IncidentExtraction:
    return IncidentExtraction(
        org_id=doc.org_id,
        document_id=doc.id,
        source_row=row,
        status=status,
        provider=CSV_PROVIDER,
        prompt_version=CSV_PROMPT_VERSION,
        attempts=0,
        raw_output=raw,
        validated_output=validated,
        field_evidence=evidence or {},
        error=error,
    )


async def _import_action_log(session: AsyncSession, doc: Document) -> ExtractResult:
    """Upsert every logged action whose incident exists. Rows for incidents not yet
    extracted are attached later, when their report or log row is extracted."""
    try:
        rows = parse_corrective_action_log(get_storage().get(doc.storage_key))
    except CsvFormatError as exc:
        _log.info("action_log_rejected", document_id=str(doc.id), error=str(exc))
        return ExtractResult("failed", reason=str(exc))
    refs = {r.incident_ref for r in rows if r.error is None and r.incident_ref}
    incidents = {
        i.incident_ref: i
        for i in (
            await session.execute(
                select(Incident).where(
                    Incident.org_id == doc.org_id, Incident.incident_ref.in_(refs)
                )
            )
        ).scalars()
    }
    failed = unmatched = 0
    for row in rows:
        if row.error is not None:
            failed += 1
        elif (incident := incidents.get(row.incident_ref)) is None:
            unmatched += 1
        else:
            await _upsert_logged_action(session, incident, doc, row)
    await session.commit()
    _log.info(
        "action_log_imported",
        document_id=str(doc.id),
        rows=len(rows),
        failed_rows=failed,
        unmatched_rows=unmatched,
    )
    return ExtractResult(
        "imported", incidents=len(incidents), failed_rows=failed, unmatched_rows=unmatched
    )


async def _logged_action_rows(
    session: AsyncSession, org_id: uuid.UUID
) -> list[tuple[Document, ActionLogRow]]:
    """Valid rows of the org's processed corrective-action logs."""
    docs = (
        await session.execute(
            select(Document).where(
                Document.org_id == org_id,
                Document.doc_type == DocType.CORRECTIVE_ACTION_LOG.value,
                Document.status == DocumentStatus.READY.value,
            )
        )
    ).scalars()
    out: list[tuple[Document, ActionLogRow]] = []
    for log_doc in docs:
        try:
            rows = parse_corrective_action_log(get_storage().get(log_doc.storage_key))
        except CsvFormatError:
            continue
        out.extend((log_doc, row) for row in rows if row.error is None)
    return out


async def _upsert_logged_action(
    session: AsyncSession, incident: Incident, log_doc: Document, row: ActionLogRow
) -> None:
    """The action log is the record of action status: it updates in place, and an
    action already extracted from the report gains the log's reference and status."""
    if not (row.action_ref and row.description):  # invalid rows are filtered out before
        raise ValueError(f"Row {row.row} has no action reference or description")
    action = (
        await session.execute(
            select(CorrectiveAction).where(
                CorrectiveAction.org_id == incident.org_id,
                CorrectiveAction.action_ref == row.action_ref,
            )
        )
    ).scalar_one_or_none()
    if action is not None:
        action.incident_id = incident.id
        action.description = row.description
        action.owner = row.owner or action.owner
        action.due_date = row.due_date or action.due_date
        action.status = row.status
        return
    key = text_key(row.description)
    action = next(
        (
            a
            for a in await _actions_of(session, incident.id)
            if a.action_ref is None and text_key(a.description) == key
        ),
        None,
    )
    if action is not None:
        action.action_ref = row.action_ref
        action.status = row.status
        action.owner = action.owner or row.owner
        action.due_date = action.due_date or row.due_date
    else:
        session.add(
            CorrectiveAction(
                org_id=incident.org_id,
                incident_id=incident.id,
                action_ref=row.action_ref,
                description=row.description,
                owner=row.owner,
                due_date=row.due_date,
                status=row.status,
                source=ActionSource.CSV.value,
                document_id=log_doc.id,
            )
        )
    await session.flush()


# ---------------------------------------------------------------- shared steps


async def _already_extracted(session: AsyncSession, doc: Document, version: str) -> bool:
    query = (
        select(func.count())
        .select_from(IncidentExtraction)
        .where(
            IncidentExtraction.document_id == doc.id,
            # A run that found no incident is done too: asking again costs the same
            # and gives the same answer. Reprocessing or forcing runs it again.
            IncidentExtraction.status.in_(
                (ExtractionStatus.SUCCEEDED.value, ExtractionStatus.NO_INCIDENT.value)
            ),
            IncidentExtraction.prompt_version == version,
        )
    )
    if doc.doc_type in REPORT_TYPES:
        # Only a whole-document run counts here. A volume's sections are checked one by
        # one after the file is read (`_sections_done`), since only the file says how
        # many there are.
        query = query.where(IncidentExtraction.source_row.is_(None))
    if doc.processed_at is not None:  # reprocessing the document makes it due again
        query = query.where(IncidentExtraction.created_at >= doc.processed_at)
    return (await session.execute(query)).scalar_one() > 0


async def _sections_done(session: AsyncSession, doc: Document, version: str) -> set[int]:
    """Section numbers of a volume already extracted since the document was processed."""
    query = select(IncidentExtraction.source_row).where(
        IncidentExtraction.document_id == doc.id,
        IncidentExtraction.source_row.is_not(None),
        IncidentExtraction.status.in_(
            (ExtractionStatus.SUCCEEDED.value, ExtractionStatus.NO_INCIDENT.value)
        ),
        IncidentExtraction.prompt_version == version,
    )
    if doc.processed_at is not None:
        query = query.where(IncidentExtraction.created_at >= doc.processed_at)
    return {n for n in (await session.execute(query)).scalars() if n is not None}


async def _chunks(session: AsyncSession, document_id: uuid.UUID) -> list[SourceChunk]:
    rows = await session.execute(
        select(DocumentChunk.id, DocumentChunk.body, DocumentChunk.page_start)
        .where(DocumentChunk.document_id == document_id)
        .order_by(DocumentChunk.chunk_index)
    )
    return [SourceChunk(id=r.id, body=r.body, page=r.page_start) for r in rows]


async def _actions_of(session: AsyncSession, incident_id: uuid.UUID) -> list[CorrectiveAction]:
    rows = await session.execute(
        select(CorrectiveAction).where(CorrectiveAction.incident_id == incident_id)
    )
    return list(rows.scalars())


async def _find_or_create_incident(
    session: AsyncSession, doc: Document, ref: str | None, csv_row: int | None
) -> Incident:
    """One incident per (org, incident ref). Without a ref, the incident this source
    produced before (same document, same CSV row), else a new one."""
    incident_id: uuid.UUID | None = None
    if ref:
        incident_id = (
            await session.execute(
                pg_insert(Incident)
                .values(
                    id=uuid.uuid4(),
                    org_id=doc.org_id,
                    incident_ref=ref,
                    title="Incident",
                    is_synthetic=doc.is_synthetic,
                )
                .on_conflict_do_nothing(
                    index_elements=["org_id", "incident_ref"],
                    index_where=Incident.incident_ref.is_not(None),
                )
                .returning(Incident.id)
            )
        ).scalar_one_or_none()
        if incident_id is None:  # it already existed
            incident_id = (
                await session.execute(
                    select(Incident.id).where(
                        Incident.org_id == doc.org_id, Incident.incident_ref == ref
                    )
                )
            ).scalar_one()
    else:
        query = select(IncidentSource.incident_id).where(IncidentSource.document_id == doc.id)
        query = query.where(
            IncidentSource.csv_row == csv_row
            if csv_row is not None
            else IncidentSource.csv_row.is_(None)
        )
        incident_id = (await session.execute(query.limit(1))).scalar_one_or_none()
        if incident_id is None:
            created = Incident(org_id=doc.org_id, title="Incident", is_synthetic=doc.is_synthetic)
            session.add(created)
            await session.flush()
            return created
    # Lock the row and re-read it: a reviewer saving at this moment holds the same lock
    # (ADR-045), so we wait for them and then see the incident is reviewed, instead of
    # deciding from a stale read and overwriting their correction.
    incident = await session.get(
        Incident, incident_id, with_for_update=True, populate_existing=True
    )
    if incident is None:  # found or created above, in this transaction
        raise LookupError(f"Incident {incident_id} vanished mid-transaction")
    return incident


async def _link_source(
    session: AsyncSession, incident: Incident, doc: Document, csv_row: int | None
) -> None:
    await session.execute(
        pg_insert(IncidentSource)
        .values(incident_id=incident.id, document_id=doc.id, org_id=doc.org_id, csv_row=csv_row)
        .on_conflict_do_nothing()
    )


async def _site_normaliser(session: AsyncSession, org_id: uuid.UUID) -> SiteNormaliser:
    sites = (await session.execute(select(Site).where(Site.org_id == org_id))).scalars()
    return SiteNormaliser([SiteRef(s.id, s.name, tuple(s.aliases)) for s in sites])


async def _rebuild(
    session: AsyncSession,
    incident: Incident,
    embedder: EmbeddingProvider | None,
    coder: IncidentCoder | None = None,
) -> None:
    """Recompute the incident from the latest successful extraction of each source.
    `coder` is the org's taxonomy matcher, loaded here if the caller hasn't."""
    source_key = func.coalesce(IncidentExtraction.source_row, 0)
    latest = (
        await session.execute(
            select(IncidentExtraction)
            .where(
                IncidentExtraction.incident_id == incident.id,
                IncidentExtraction.status == ExtractionStatus.SUCCEEDED.value,
            )
            .ext(distinct_on(IncidentExtraction.document_id, source_key))
            .order_by(
                IncidentExtraction.document_id,
                source_key,
                IncidentExtraction.created_at.desc(),
                IncidentExtraction.id.desc(),
            )
        )
    ).scalars()
    sources = [
        SourceExtraction(
            extraction_id=e.id,
            document_id=e.document_id,
            kind="csv" if e.provider == CSV_PROVIDER else "report",
            values=values_of(Extraction.model_validate_json(json.dumps(e.validated_output))),
            evidence=e.field_evidence,
        )
        for e in latest
    ]
    if not sources:
        return
    merged = build_incident(sources, await _site_normaliser(session, incident.org_id))

    if incident.review_status != ReviewStatus.UNREVIEWED.value:
        current = {name: getattr(incident, name) for name in MERGE_FIELDS}
        new = flags_after_review(current, incident.field_evidence, merged, incident.review_flags)
        if new:
            incident.review_flags = [*incident.review_flags, *new]
        return

    for name in (*MERGE_FIELDS, "site_id", "title"):
        setattr(incident, name, merged.values[name])
    incident.field_evidence = merged.evidence
    incident.review_flags = merged.flags
    apply_codes(incident, coder or await load_coder(session, incident.org_id))
    if embedder is not None:
        text = embedding_text(merged.values)
        (vector,) = await asyncio.to_thread(embedder.embed_passages, [text])
        incident.summary_embedding = vector
    await session.flush()
