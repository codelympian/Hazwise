"""Incident Library API (spec §5.5, §8, ADR-045).

Reading is open to every role in the org. Correcting and verifying are reviewer
and admin actions: each runs in one transaction that locks the incident row,
checks the reviewer saw the latest version (409 otherwise), applies the change,
and writes the audit entry. A correction keeps the extracted value as `original`
in the field's evidence; the extraction rows are never edited.
"""

import asyncio
import uuid
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record_audit
from app.core.deps import get_org_context, require_roles
from app.core.roles import Role
from app.db.models.incident import Incident, IncidentType, ReviewStatus
from app.db.repositories.base import OrgContext
from app.db.repositories.incidents import IncidentFilters, IncidentRepository, SiteRepository
from app.db.session import get_session
from app.embeddings.base import EmbeddingProvider, ModelNotAvailableError
from app.embeddings.fastembed_provider import get_embedding_provider
from app.incidents.merge import MERGE_FIELDS, embedding_text
from app.incidents.review import ReviewOutcome, ReviewState, correct, verify
from app.incidents.similar import DEFAULT_LIMIT, MAX_LIMIT, find_similar
from app.logging_config import get_logger
from app.risk.coding import apply_codes, load_coder
from app.schemas.errors import error_responses
from app.schemas.incidents import (
    CorrectiveActionOut,
    ExtractionOut,
    FieldEvidenceOut,
    FilterOptionOut,
    IncidentCorrection,
    IncidentDetailOut,
    IncidentFiltersOut,
    IncidentListItemOut,
    IncidentListOut,
    IncidentSort,
    IncidentSourceOut,
    ReviewEventOut,
    SimilarIncidentOut,
    SimilarIncidentsOut,
    SiteOptionOut,
    SortOrder,
    UserRefOut,
    VerifyRequest,
)

router = APIRouter(prefix="/incidents", tags=["incidents"], responses=error_responses(401, 403))
log = get_logger(__name__)

_reviewer = require_roles(Role.REVIEWER, Role.ADMIN)
NOT_FOUND = "Incident not found"
STALE = "This incident changed since you opened it. Reload it and try again."
_Text = Annotated[str | None, Query(max_length=200)]
_Severity = Annotated[int | None, Query(ge=1, le=5)]


def incident_embedder() -> EmbeddingProvider | None:
    """The local embedding model, to refresh a corrected incident's embedding. Without
    it the correction is still saved; similar-incident matching uses the old vector."""
    try:
        return get_embedding_provider()
    except ModelNotAvailableError:
        return None


def _filters(
    q: _Text = None,
    incident_type: IncidentType | None = None,
    site_id: uuid.UUID | None = None,
    hazard_category: _Text = None,
    activity: _Text = None,
    equipment: _Text = None,
    min_actual_severity: _Severity = None,
    min_potential_severity: _Severity = None,
    date_from: date | None = None,
    date_to: date | None = None,
    review_status: ReviewStatus | None = None,
    flagged: bool | None = None,
) -> IncidentFilters:
    return IncidentFilters(
        q=q,
        incident_type=incident_type.value if incident_type else None,
        site_id=site_id,
        hazard_category=hazard_category,
        activity=activity,
        equipment=equipment,
        min_actual_severity=min_actual_severity,
        min_potential_severity=min_potential_severity,
        date_from=date_from,
        date_to=date_to,
        review_status=review_status.value if review_status else None,
        flagged=flagged,
    )


# ------------------------------------------------------------------ read


@router.get("", response_model=IncidentListOut)
async def list_incidents(
    filters: IncidentFilters = Depends(_filters),
    sort: IncidentSort = IncidentSort.INCIDENT_DATE,
    order: SortOrder = SortOrder.DESC,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> IncidentListOut:
    """Search, filter and sort the org's incidents. Undated or unrated incidents sort last."""
    rows, total = await IncidentRepository(session, ctx).search(
        filters,
        sort=sort.value,
        descending=order == SortOrder.DESC,
        limit=limit,
        offset=offset,
    )
    return IncidentListOut(
        items=[IncidentListItemOut.model_validate(r, from_attributes=True) for r in rows],
        total=total,
    )


@router.get("/filters", response_model=IncidentFiltersOut)
async def incident_filters(
    ctx: OrgContext = Depends(get_org_context), session: AsyncSession = Depends(get_session)
) -> IncidentFiltersOut:
    """Choices for the library's filters: the org's sites, and the categories,
    activities and types its incidents use, with counts."""
    options = await IncidentRepository(session, ctx).filter_options()
    return IncidentFiltersOut(
        sites=[SiteOptionOut(id=r.id, name=r.name, count=r.count) for r in options["sites"]],
        **{
            name: [FilterOptionOut(value=r.value, count=r.count) for r in options[name]]
            for name in ("hazard_categories", "activities", "incident_types")
        },
    )


@router.get("/{incident_id}", response_model=IncidentDetailOut, responses=error_responses(404))
async def get_incident(
    incident_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> IncidentDetailOut:
    """An incident with the evidence for each value, its sources, extraction history,
    corrective actions and review history."""
    return await _detail(IncidentRepository(session, ctx), incident_id)


@router.get(
    "/{incident_id}/similar", response_model=SimilarIncidentsOut, responses=error_responses(404)
)
async def similar_incidents(
    incident_id: uuid.UUID,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> SimilarIncidentsOut:
    """Past incidents like this one, each with the reasons it matched (ADR-043)."""
    result = await find_similar(session, ctx.org_id, incident_id, limit=limit)
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    return SimilarIncidentsOut(
        incident_id=incident_id,
        matches=[
            SimilarIncidentOut(
                id=m.incident.id,
                incident_ref=m.incident.incident_ref,
                title=m.incident.title,
                incident_date=m.incident.incident_date,
                site=m.incident.site,
                activity=m.incident.activity,
                hazard_category=m.incident.hazard_category,
                incident_type=m.incident.incident_type,
                review_status=m.incident.review_status,
                score=m.score,
                components={k: round(v, 4) for k, v in m.components.items()},
                reasons=m.reasons,
            )
            for m in result.matches
        ],
        statements=result.statements,
    )


_TECHNICAL_EXTRACTION_FIELDS = (
    "model",
    "prompt_version",
    "input_tokens",
    "output_tokens",
    "cost_usd",
    "latency_ms",
)


def _extraction_out(extraction: object, *, technical: bool) -> ExtractionOut:
    """An extraction run. Its model, prompt, tokens and cost only with technical details
    (ADR-075, ADR-090); whether it was AI or the incident log (provider) always."""
    out = ExtractionOut.model_validate(extraction)
    if technical:
        return out
    return out.model_copy(update=dict.fromkeys(_TECHNICAL_EXTRACTION_FIELDS))


async def _detail(repo: IncidentRepository, incident_id: uuid.UUID) -> IncidentDetailOut:
    incident = await repo.get_fresh(incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    reviewer = None
    if incident.reviewed_by is not None:
        name = await repo.user_name(incident.reviewed_by)
        reviewer = UserRefOut(id=incident.reviewed_by, full_name=name) if name else None
    history = [
        ReviewEventOut(
            action=row.AuditLog.action,
            actor_id=row.AuditLog.actor_id,
            actor_name=row.actor_name,
            before=row.AuditLog.before,
            after=row.AuditLog.after,
            reason=(row.AuditLog.after or {}).get("reason"),
            created_at=row.AuditLog.created_at,
        )
        for row in await repo.history(incident.id)
    ]
    return IncidentDetailOut(
        **{name: getattr(incident, name) for name in MERGE_FIELDS if name != "incident_ref"},
        incident_ref=incident.incident_ref,
        id=incident.id,
        title=incident.title,
        site_id=incident.site_id,
        evidence={
            name: FieldEvidenceOut.model_validate(value)
            for name, value in incident.field_evidence.items()
        },
        review_flags=incident.review_flags,
        review_status=incident.review_status,
        reviewed_by=reviewer,
        reviewed_at=incident.reviewed_at,
        is_synthetic=incident.is_synthetic,
        created_at=incident.created_at,
        updated_at=incident.updated_at,
        sources=[
            IncidentSourceOut.model_validate(r, from_attributes=True)
            for r in await repo.sources(incident.id)
        ],
        extractions=[
            _extraction_out(e, technical=repo.ctx.technical_details)
            for e in await repo.extractions(incident.id)
        ],
        corrective_actions=[
            CorrectiveActionOut.model_validate(a)
            for a in await repo.corrective_actions(incident.id)
        ],
        history=history,
    )


# ------------------------------------------------------------------ review


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


async def _locked(repo: IncidentRepository, incident_id: uuid.UUID, seen: datetime) -> Incident:
    incident = await repo.get_for_update(incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    if incident.updated_at != _as_utc(seen):
        raise HTTPException(status.HTTP_409_CONFLICT, detail=STALE)
    return incident


def _state(incident: Incident) -> ReviewState:
    values = {name: getattr(incident, name) for name in MERGE_FIELDS}
    values["site_id"] = incident.site_id
    return ReviewState(
        values=values,
        evidence=dict(incident.field_evidence),
        flags=list(incident.review_flags),
        status=incident.review_status,
    )


def _apply(incident: Incident, outcome: ReviewOutcome, ctx: OrgContext, at: datetime) -> None:
    for name, value in outcome.values.items():
        setattr(incident, name, value)
    incident.field_evidence = outcome.evidence
    incident.review_flags = outcome.flags
    incident.review_status = outcome.status
    incident.reviewed_by = ctx.user_id
    incident.reviewed_at = at


@router.patch(
    "/{incident_id}", response_model=IncidentDetailOut, responses=error_responses(404, 409)
)
async def correct_incident(
    incident_id: uuid.UUID,
    body: IncidentCorrection,
    ctx: OrgContext = Depends(_reviewer),
    session: AsyncSession = Depends(get_session),
    embedder: EmbeddingProvider | None = Depends(incident_embedder),
) -> IncidentDetailOut:
    """Correct extracted values (reviewer or admin). Only the fields sent change."""
    repo = IncidentRepository(session, ctx)
    incident = await _locked(repo, incident_id, body.expected_updated_at)
    changes = body.changes()
    if "site_id" in body.model_fields_set:
        site = await SiteRepository(session, ctx).get(body.site_id) if body.site_id else None
        if body.site_id and site is None:  # missing, or another org's: the same answer
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Unknown site")
        changes |= {"site": site.name if site else None, "site_id": site.id if site else None}

    now = datetime.now(UTC)
    outcome = correct(_state(incident), changes, actor_id=ctx.user_id, at=now)
    if outcome is None:  # nothing actually changed: no audit entry, no new version
        await session.rollback()
        return await _detail(repo, incident_id)

    _apply(incident, outcome, ctx, now)
    if outcome.recode:
        apply_codes(incident, await load_coder(session, ctx.org_id))
    if outcome.reembed:
        await _refresh_embedding(incident, embedder)
    after = outcome.after | ({"reason": body.reason} if body.reason else {})
    record_audit(
        session,
        ctx,
        action="incident.corrected",
        entity_type="incident",
        entity_id=incident.id,
        before=outcome.before,
        after=after,
    )
    await session.commit()
    log.info("incident_corrected", incident_id=str(incident_id), fields=sorted(outcome.after))
    return await _detail(repo, incident_id)


@router.post(
    "/{incident_id}/verify",
    response_model=IncidentDetailOut,
    responses=error_responses(404, 409),
)
async def verify_incident(
    incident_id: uuid.UUID,
    body: VerifyRequest,
    ctx: OrgContext = Depends(_reviewer),
    session: AsyncSession = Depends(get_session),
) -> IncidentDetailOut:
    """Confirm the incident's values (reviewer or admin). Clears its review flags."""
    repo = IncidentRepository(session, ctx)
    incident = await _locked(repo, incident_id, body.expected_updated_at)
    now = datetime.now(UTC)
    outcome = verify(_state(incident), actor_id=ctx.user_id, at=now)
    if outcome is None:  # already reviewed, nothing flagged
        await session.rollback()
        return await _detail(repo, incident_id)

    _apply(incident, outcome, ctx, now)
    record_audit(
        session,
        ctx,
        action="incident.verified",
        entity_type="incident",
        entity_id=incident.id,
        before=outcome.before,
        after=outcome.after,
    )
    await session.commit()
    log.info("incident_verified", incident_id=str(incident_id), status=outcome.status)
    return await _detail(repo, incident_id)


async def _refresh_embedding(incident: Incident, embedder: EmbeddingProvider | None) -> None:
    if embedder is None:
        log.warning("incident_embedding_stale", incident_id=str(incident.id))
        return
    values = {name: getattr(incident, name) for name in (*MERGE_FIELDS, "title")}
    (vector,) = await asyncio.to_thread(embedder.embed_passages, [embedding_text(values)])
    incident.summary_embedding = vector
