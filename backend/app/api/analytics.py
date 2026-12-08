"""Incident analytics for the Analytics page (spec §10, ADR-066).

Per-change security (backend-design:security-discipline):
- Exposes: counts over the caller's own org's incidents to any signed-in member, who
  can already read every one of those incidents in the library. No incident text
  except contributing-factor labels, which the library shows too.
- Trusts: three optional filters, validated by type (a UUID and two dates); a reversed
  date range is refused (422). A site id from another org matches nothing.
- Leaks nothing across orgs: every query is scoped to the caller's org.
- Reads only; no writes, no model calls.
"""

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_org_context
from app.db.models.incident import IncidentType
from app.db.repositories.analytics import SEVERITY_LEVELS, AnalyticsFilters, AnalyticsRepository
from app.db.repositories.base import OrgContext
from app.db.session import get_session
from app.schemas.analytics import (
    FactorCountOut,
    IncidentAnalyticsOut,
    QuarterCountOut,
    SeverityCountOut,
    TypeCountOut,
)
from app.schemas.errors import error_responses

router = APIRouter(prefix="/analytics", tags=["analytics"], responses=error_responses(401))


def _quarter_label(start: date) -> str:
    return f"{start.year}-Q{(start.month - 1) // 3 + 1}"


def _next_quarter(start: date) -> date:
    month = start.month + 3
    return date(start.year + (month > 12), (month - 1) % 12 + 1, 1)


def _quarters(counts: dict[date, int]) -> list[QuarterCountOut]:
    """Every quarter from the first to the last with incidents; empty ones are 0."""
    if not counts:
        return []
    out: list[QuarterCountOut] = []
    start, last = min(counts), max(counts)
    while start <= last:
        out.append(
            QuarterCountOut(quarter=_quarter_label(start), start=start, count=counts.get(start, 0))
        )
        start = _next_quarter(start)
    return out


def _filters(
    site_id: UUID | None = None,
    date_from: Annotated[date | None, Query()] = None,
    date_to: Annotated[date | None, Query()] = None,
) -> AnalyticsFilters:
    if date_from is not None and date_to is not None and date_to < date_from:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail="The end date is before the start date"
        )
    return AnalyticsFilters(site_id=site_id, date_from=date_from, date_to=date_to)


@router.get("/incidents", response_model=IncidentAnalyticsOut)
async def incident_analytics(
    filters: AnalyticsFilters = Depends(_filters),
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> IncidentAnalyticsOut:
    """The four incident charts (over time by quarter, by type, by actual and potential
    severity, top contributing factors), what each leaves out, and whether the data is
    synthetic. Filters: site and an inclusive date range."""
    repo = AnalyticsRepository(session, ctx)
    summary = await repo.summary(filters)
    per_type = await repo.per_type(filters)
    actual, potential = await repo.per_severity(filters)
    factors, distinct_factors = await repo.top_factors(filters)
    order = list(IncidentType)
    return IncidentAnalyticsOut(
        total=summary.total,
        synthetic=summary.synthetic,
        undated=summary.undated,
        untyped=summary.untyped,
        unrated_actual=summary.unrated_actual,
        unrated_potential=summary.unrated_potential,
        distinct_factors=distinct_factors,
        over_time=_quarters(await repo.per_quarter(filters)),
        by_type=sorted(
            (TypeCountOut(incident_type=t, count=per_type.get(t.value, 0)) for t in IncidentType),
            key=lambda c: (-c.count, order.index(c.incident_type)),
        ),
        by_severity=[
            SeverityCountOut(
                level=level, actual=actual.get(level, 0), potential=potential.get(level, 0)
            )
            for level in SEVERITY_LEVELS
        ],
        top_factors=[FactorCountOut(factor=f.label, count=f.count) for f in factors],
    )
