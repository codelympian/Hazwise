"""Incident analytics in SQL, scoped to the caller's org inside every query (ADR-009,
ADR-066).

Six small aggregate queries, however many incidents there are; no rows are pulled into
Python to be counted. "Counted" incidents match every filter. With a date range,
undated incidents can't be placed in it, so they aren't counted, and `undated` says how
many were left out; without one they count everywhere except on the timeline.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import ColumnElement, Date, cast, distinct, func, select
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models.incident import Incident
from app.db.repositories.base import OrgScopedRepository

TOP_FACTORS = 10
SEVERITY_LEVELS = range(1, 6)


@dataclass(frozen=True)
class AnalyticsFilters:
    site_id: uuid.UUID | None = None
    date_from: date | None = None
    date_to: date | None = None


@dataclass(frozen=True)
class Summary:
    total: int
    synthetic: bool
    undated: int
    untyped: int
    unrated_actual: int
    unrated_potential: int


@dataclass(frozen=True)
class FactorCount:
    label: str
    count: int


class AnalyticsRepository(OrgScopedRepository[Incident]):
    model = Incident

    def _scope(self, f: AnalyticsFilters) -> list[ColumnElement[bool]]:
        clauses: list[ColumnElement[bool]] = [Incident.org_id == self.ctx.org_id]
        if f.site_id is not None:
            clauses.append(Incident.site_id == f.site_id)
        return clauses

    def _counted(self, f: AnalyticsFilters) -> list[ColumnElement[bool]]:
        clauses = self._scope(f)
        if f.date_from is not None:  # NULL dates never satisfy a comparison
            clauses.append(Incident.incident_date >= f.date_from)
        if f.date_to is not None:
            clauses.append(Incident.incident_date <= f.date_to)
        return clauses

    async def summary(self, f: AnalyticsFilters) -> Summary:
        row = (
            await self.session.execute(
                select(
                    func.count(),
                    func.coalesce(func.bool_or(Incident.is_synthetic), False),
                    func.count().filter(Incident.incident_type.is_(None)),
                    func.count().filter(Incident.actual_severity.is_(None)),
                    func.count().filter(Incident.potential_severity.is_(None)),
                ).where(*self._counted(f))
            )
        ).one()
        undated = await self.session.scalar(
            select(func.count()).where(*self._scope(f), Incident.incident_date.is_(None))
        )
        return Summary(
            total=row[0],
            synthetic=row[1],
            undated=undated or 0,
            untyped=row[2],
            unrated_actual=row[3],
            unrated_potential=row[4],
        )

    async def per_quarter(self, f: AnalyticsFilters) -> dict[date, int]:
        quarter = cast(func.date_trunc("quarter", Incident.incident_date), Date).label("quarter")
        rows = await self.session.execute(
            select(quarter, func.count())
            .where(*self._counted(f), Incident.incident_date.is_not(None))
            .group_by(quarter)
        )
        return {start: count for start, count in rows.all()}

    async def per_type(self, f: AnalyticsFilters) -> dict[str, int]:
        rows = await self.session.execute(
            select(Incident.incident_type, func.count())
            .where(*self._counted(f), Incident.incident_type.is_not(None))
            .group_by(Incident.incident_type)
        )
        return {kind: count for kind, count in rows.all() if kind is not None}

    async def per_severity(self, f: AnalyticsFilters) -> tuple[dict[int, int], dict[int, int]]:
        async def count_by(column: InstrumentedAttribute[int | None]) -> dict[int, int]:
            rows = await self.session.execute(
                select(column, func.count())
                .where(*self._counted(f), column.is_not(None))
                .group_by(column)
            )
            return {level: count for level, count in rows.all() if level is not None}

        return (
            await count_by(Incident.actual_severity),
            await count_by(Incident.potential_severity),
        )

    async def top_factors(self, f: AnalyticsFilters) -> tuple[Sequence[FactorCount], int]:
        """The most frequent factors, counted as written: text that differs only in case
        or spacing is one factor, shown in its most common spelling. Each incident counts
        once per factor. Also returns how many distinct factors there are."""
        named = (
            select(
                Incident.id.label("incident_id"),
                func.unnest(Incident.contributing_factors).label("factor"),
            )
            .where(*self._counted(f))
            .subquery()
        )
        spelling = func.regexp_replace(func.btrim(named.c.factor), r"\s+", " ", "g")
        key = func.lower(spelling).label("key")
        incidents = func.count(distinct(named.c.incident_id)).label("incidents")
        rows = await self.session.execute(
            select(
                key,
                func.mode().within_group(spelling).label("label"),
                incidents,
                func.count().over().label("distinct_factors"),
            )
            .where(spelling != "")
            .group_by(key)
            .order_by(incidents.desc(), key)
            .limit(TOP_FACTORS)
        )
        found = rows.all()
        distinct_factors = found[0].distinct_factors if found else 0
        return [FactorCount(r.label, r.incidents) for r in found], distinct_factors
