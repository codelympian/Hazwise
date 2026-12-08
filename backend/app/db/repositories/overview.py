"""The Overview page's numbers, scoped to the caller's org inside every query (ADR-009,
ADR-067). A fixed handful of queries, whatever the org's size; every list is bounded.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.assessment import AssessmentStatus, FindingReview, JobAssessment, RiskFinding
from app.db.models.document import Document
from app.db.models.incident import Incident
from app.db.repositories.base import OrgContext

LIST_LIMIT = 5
HOT_LEVELS = ("High", "Critical")
OPEN = (AssessmentStatus.DRAFT.value, AssessmentStatus.IN_REVIEW.value)


@dataclass(frozen=True)
class AttentionRow:
    assessment: JobAssessment
    critical: int
    high: int
    pending: int


class OverviewRepository:
    def __init__(self, session: AsyncSession, ctx: OrgContext) -> None:
        self.session, self.ctx = session, ctx

    async def document_counts(self) -> dict[str, int]:
        rows = await self.session.execute(
            select(Document.status, func.count())
            .where(Document.org_id == self.ctx.org_id)
            .group_by(Document.status)
        )
        return {status: count for status, count in rows.all()}

    async def incident_total(self) -> int:
        total = await self.session.scalar(
            select(func.count()).where(Incident.org_id == self.ctx.org_id)
        )
        return total or 0

    async def recent_incidents(self) -> Sequence[Incident]:
        rows = await self.session.execute(
            select(Incident)
            .where(Incident.org_id == self.ctx.org_id)
            .order_by(
                Incident.incident_date.desc().nulls_last(),
                Incident.created_at.desc(),
                Incident.id.desc(),
            )
            .limit(LIST_LIMIT)
        )
        return rows.scalars().all()

    async def attention(self) -> tuple[list[AttentionRow], int]:
        """Open assessments with a High or Critical finding a reviewer hasn't rejected:
        the first page (highest risk, then newest) and how many there are. Findings are
        counted per assessment in a LATERAL subquery (ix_risk_findings_assessment_id)."""
        hot: ColumnElement[bool] = RiskFinding.inherent_level.in_(HOT_LEVELS) & (
            RiskFinding.review_status != FindingReview.REJECTED.value
        )
        counts = (
            select(
                func.count()
                .filter(hot & (RiskFinding.inherent_level == "Critical"))
                .label("critical"),
                func.count().filter(hot & (RiskFinding.inherent_level == "High")).label("high"),
                func.max(RiskFinding.inherent_score).filter(hot).label("top"),
                func.count()
                .filter(RiskFinding.review_status == FindingReview.PENDING.value)
                .label("pending"),
            )
            .where(
                RiskFinding.assessment_id == JobAssessment.id,
                RiskFinding.org_id == self.ctx.org_id,
            )
            .lateral("counts")
        )
        needing = (
            select(JobAssessment, counts.c.critical, counts.c.high, counts.c.pending)
            .join(counts, true())
            .where(
                JobAssessment.org_id == self.ctx.org_id,
                JobAssessment.status.in_(OPEN),
                counts.c.top.is_not(None),
            )
        )
        rows = await self.session.execute(
            needing.order_by(
                counts.c.top.desc(), JobAssessment.created_at.desc(), JobAssessment.id.desc()
            ).limit(LIST_LIMIT)
        )
        total = await self.session.scalar(select(func.count()).select_from(needing.subquery()))
        return [AttentionRow(a, critical, high, pending) for a, critical, high, pending in rows], (
            total or 0
        )

    async def awaiting_review(self, user_id: uuid.UUID) -> int:
        """In review and created by someone else: four eyes (ADR-060)."""
        count = await self.session.scalar(
            select(func.count()).where(
                JobAssessment.org_id == self.ctx.org_id,
                JobAssessment.status == AssessmentStatus.IN_REVIEW.value,
                JobAssessment.created_by.is_distinct_from(user_id),
            )
        )
        return count or 0
