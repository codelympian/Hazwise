"""Org-scoped incident queries for the Incident Library (spec §8).

Every statement carries `org_id = :current_org` in its WHERE clause (or joins through
a row that does), like the rest of the data-access layer.

Pagination is limit/offset with a total: the library sorts by several columns and
shows "page 2 of 4". An org has hundreds to a few thousand incidents, where offset
costs nothing noticeable (ADR-045). Lists are bounded by the API (limit ≤ 100).
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import Select, and_, func, or_, select

from app.db.models.audit import AuditLog
from app.db.models.document import Document
from app.db.models.incident import (
    CorrectiveAction,
    Incident,
    IncidentExtraction,
    IncidentSource,
    Site,
)
from app.db.models.user import User
from app.db.repositories.base import OrgScopedRepository

HISTORY_LIMIT = 50
EXTRACTION_LIMIT = 50
OPTION_LIMIT = 100

_LIST_COLUMNS = (
    Incident.id,
    Incident.incident_ref,
    Incident.title,
    Incident.summary,
    Incident.incident_date,
    Incident.site,
    Incident.site_id,
    Incident.activity,
    Incident.equipment,
    Incident.incident_type,
    Incident.hazard_category,
    Incident.actual_severity,
    Incident.potential_severity,
    Incident.review_status,
    Incident.is_synthetic,
    Incident.updated_at,
    func.jsonb_array_length(Incident.review_flags).label("flag_count"),
)
SORT_COLUMNS: dict[str, Any] = {
    "incident_date": Incident.incident_date,
    "actual_severity": Incident.actual_severity,
    "potential_severity": Incident.potential_severity,
    "incident_ref": Incident.incident_ref,
    "site": Incident.site,
    "updated_at": Incident.updated_at,
}


def _contains(text: str) -> str:
    """An ILIKE pattern that matches `text` literally (% and _ are not wildcards)."""
    escaped = text.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _folded(column: Any) -> Any:
    return func.lower(func.btrim(column))


@dataclass(frozen=True)
class IncidentFilters:
    q: str | None = None
    incident_type: str | None = None
    site_id: uuid.UUID | None = None
    hazard_category: str | None = None  # exact, ignoring case and outer spaces
    activity: str | None = None  # contains
    equipment: str | None = None  # contains
    min_actual_severity: int | None = None
    min_potential_severity: int | None = None
    date_from: date | None = None
    date_to: date | None = None
    review_status: str | None = None
    flagged: bool | None = None


class IncidentRepository(OrgScopedRepository[Incident]):
    model = Incident

    def _where(self, f: IncidentFilters) -> list[Any]:
        clauses: list[Any] = [Incident.org_id == self.ctx.org_id]
        if f.q and f.q.strip():
            pattern = _contains(f.q)
            clauses.append(
                or_(
                    Incident.incident_ref.ilike(pattern, escape="\\"),
                    Incident.title.ilike(pattern, escape="\\"),
                    Incident.summary.ilike(pattern, escape="\\"),
                )
            )
        if f.incident_type:
            clauses.append(Incident.incident_type == f.incident_type)
        if f.site_id:
            clauses.append(Incident.site_id == f.site_id)
        if f.hazard_category and f.hazard_category.strip():
            clauses.append(_folded(Incident.hazard_category) == f.hazard_category.strip().lower())
        if f.activity and f.activity.strip():
            clauses.append(Incident.activity.ilike(_contains(f.activity), escape="\\"))
        if f.equipment and f.equipment.strip():
            clauses.append(Incident.equipment.ilike(_contains(f.equipment), escape="\\"))
        if f.min_actual_severity:
            clauses.append(Incident.actual_severity >= f.min_actual_severity)
        if f.min_potential_severity:
            clauses.append(Incident.potential_severity >= f.min_potential_severity)
        if f.date_from:
            clauses.append(Incident.incident_date >= f.date_from)
        if f.date_to:
            clauses.append(Incident.incident_date <= f.date_to)
        if f.review_status:
            clauses.append(Incident.review_status == f.review_status)
        if f.flagged is not None:
            has_flags = func.jsonb_array_length(Incident.review_flags) > 0
            clauses.append(has_flags if f.flagged else ~has_flags)
        return clauses

    async def search(
        self,
        filters: IncidentFilters,
        *,
        sort: str = "incident_date",
        descending: bool = True,
        limit: int = 25,
        offset: int = 0,
    ) -> tuple[Sequence[Any], int]:
        """One page of list rows (no embeddings or evidence loaded) and the total."""
        where = self._where(filters)
        total = (
            await self.session.execute(select(func.count()).select_from(Incident).where(*where))
        ).scalar_one()
        column = SORT_COLUMNS[sort]
        ordering = column.desc() if descending else column.asc()
        rows = await self.session.execute(
            select(*_LIST_COLUMNS)
            .where(*where)
            # Blanks last either way; ties newest first; id keeps the pages stable.
            .order_by(
                ordering.nulls_last(), Incident.incident_date.desc().nulls_last(), Incident.id
            )
            .limit(limit)
            .offset(offset)
        )
        return rows.all(), total

    async def get_fresh(self, incident_id: uuid.UUID) -> Incident | None:
        """Re-read every column, even for an object already in the session."""
        result = await self.session.execute(
            self._select()
            .where(Incident.id == incident_id)
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def get_for_update(self, incident_id: uuid.UUID) -> Incident | None:
        """Lock the row for a review, so a concurrent review or a re-extraction waits
        for this transaction instead of overwriting it (ADR-045)."""
        result = await self.session.execute(
            self._select()
            .where(Incident.id == incident_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return result.scalar_one_or_none()

    async def sources(self, incident_id: uuid.UUID) -> Sequence[Any]:
        rows = await self.session.execute(
            select(
                IncidentSource.document_id,
                IncidentSource.csv_row,
                Document.title,
                Document.filename,
                Document.doc_type,
                Document.file_type,
            )
            .join(
                Document,
                and_(
                    Document.id == IncidentSource.document_id,
                    Document.org_id == IncidentSource.org_id,
                ),
            )
            .where(
                IncidentSource.org_id == self.ctx.org_id,
                IncidentSource.incident_id == incident_id,
            )
            .order_by(IncidentSource.csv_row.nulls_first(), Document.filename)
        )
        return rows.all()

    async def extractions(self, incident_id: uuid.UUID) -> Sequence[IncidentExtraction]:
        """Extraction history, newest first. The raw model output isn't loaded."""
        rows = await self.session.execute(
            select(IncidentExtraction)
            .where(
                IncidentExtraction.org_id == self.ctx.org_id,
                IncidentExtraction.incident_id == incident_id,
            )
            .order_by(IncidentExtraction.created_at.desc(), IncidentExtraction.id)
            .limit(EXTRACTION_LIMIT)
        )
        return rows.scalars().all()

    async def corrective_actions(self, incident_id: uuid.UUID) -> Sequence[CorrectiveAction]:
        rows = await self.session.execute(
            select(CorrectiveAction)
            .where(
                CorrectiveAction.org_id == self.ctx.org_id,
                CorrectiveAction.incident_id == incident_id,
            )
            .order_by(CorrectiveAction.action_ref.nulls_last(), CorrectiveAction.created_at)
        )
        return rows.scalars().all()

    async def history(self, incident_id: uuid.UUID) -> Sequence[Any]:
        """Review events from the audit log, newest first, with the actor's name."""
        rows = await self.session.execute(
            select(AuditLog, User.full_name.label("actor_name"))
            .outerjoin(User, User.id == AuditLog.actor_id)
            .where(
                AuditLog.org_id == self.ctx.org_id,
                AuditLog.entity_type == "incident",
                AuditLog.entity_id == incident_id,
            )
            .order_by(AuditLog.created_at.desc(), AuditLog.id)
            .limit(HISTORY_LIMIT)
        )
        return rows.all()

    async def user_name(self, user_id: uuid.UUID) -> str | None:
        return (
            await self.session.execute(
                select(User.full_name).where(User.id == user_id, User.org_id == self.ctx.org_id)
            )
        ).scalar_one_or_none()

    # ------------------------------------------------------------ filter options

    def _counted(self, column: Any) -> Select[Any, int]:
        """Distinct values of a free-text column (ignoring case), most used first."""
        key = _folded(column)
        return (
            select(func.min(func.btrim(column)).label("value"), func.count().label("count"))
            .where(Incident.org_id == self.ctx.org_id, column.is_not(None), key != "")
            .group_by(key)
            .order_by(func.count().desc(), key)
            .limit(OPTION_LIMIT)
        )

    async def filter_options(self) -> dict[str, Sequence[Any]]:
        sites = await self.session.execute(
            select(Site.id, Site.name, func.count(Incident.id).label("count"))
            .outerjoin(Incident, and_(Incident.site_id == Site.id, Incident.org_id == Site.org_id))
            .where(Site.org_id == self.ctx.org_id)
            .group_by(Site.id, Site.name)
            .order_by(Site.name)
        )
        types = await self.session.execute(
            select(Incident.incident_type.label("value"), func.count().label("count"))
            .where(Incident.org_id == self.ctx.org_id, Incident.incident_type.is_not(None))
            .group_by(Incident.incident_type)
            .order_by(func.count().desc(), Incident.incident_type)
        )
        return {
            "sites": sites.all(),
            "hazard_categories": (
                await self.session.execute(self._counted(Incident.hazard_category))
            ).all(),
            "activities": (await self.session.execute(self._counted(Incident.activity))).all(),
            "incident_types": types.all(),
        }


class SiteRepository(OrgScopedRepository[Site]):
    model = Site
