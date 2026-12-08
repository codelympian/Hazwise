"""Job assessments, scoped to the caller's org inside every query (ADR-009).

Reads for a detail page are a fixed handful of queries however many findings there
are: the assessment, its lines, its findings, all their evidence in one `IN` query,
and the names of the people involved.
"""

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from sqlalchemy import Select, and_, func, or_, select, true

from app.db.models import Activity, AuditLog, Hazard, User
from app.db.models.assessment import (
    FindingEvidence,
    FindingReview,
    JobActivity,
    JobAssessment,
    RiskFinding,
)
from app.db.repositories.base import OrgScopedRepository

HISTORY_LIMIT = 100


@dataclass(frozen=True)
class ListRow:
    assessment: JobAssessment
    finding_count: int
    pending_count: int
    top_score: int | None


class AssessmentRepository(OrgScopedRepository[JobAssessment]):
    model = JobAssessment

    async def one(
        self, assessment_id: uuid.UUID, *, for_update: bool = False
    ) -> JobAssessment | None:
        query = self._select().where(JobAssessment.id == assessment_id)
        if for_update:  # serialises writes to one assessment; readers aren't blocked
            query = query.with_for_update()
        return (await self.session.execute(query)).scalar_one_or_none()

    def _filtered(self, status: str | None, mine: bool) -> Select[JobAssessment]:
        query = self._select()
        if status is not None:
            query = query.where(JobAssessment.status == status)
        if mine:
            query = query.where(JobAssessment.created_by == self.ctx.user_id)
        return query

    async def page(
        self, *, status: str | None, mine: bool, limit: int, offset: int
    ) -> tuple[list[ListRow], int]:
        """Newest first, with finding counts and the highest score, in one query. The
        counts are a LATERAL subquery per listed assessment (ix_risk_findings_assessment_id),
        so only the page's findings are read, not every finding in the org."""
        counts = (
            select(
                func.count().label("findings"),
                func.count()
                .filter(RiskFinding.review_status == FindingReview.PENDING.value)
                .label("pending"),
                func.max(RiskFinding.inherent_score).label("top"),
            )
            .where(
                RiskFinding.assessment_id == JobAssessment.id,
                RiskFinding.org_id == self.ctx.org_id,
            )
            .lateral("counts")
        )
        rows = await self.session.execute(
            self._filtered(status, mine)
            .add_columns(counts.c.findings, counts.c.pending, counts.c.top)
            .join(counts, true())
            .order_by(JobAssessment.created_at.desc(), JobAssessment.id.desc())
            .limit(limit)
            .offset(offset)
        )
        total = await self.session.scalar(
            select(func.count()).select_from(self._filtered(status, mine).subquery())
        )
        items = [ListRow(a, findings or 0, pending or 0, top) for a, findings, pending, top in rows]
        return items, total or 0

    async def lines(self, assessment_id: uuid.UUID) -> Sequence[JobActivity]:
        return (
            (
                await self.session.execute(
                    select(JobActivity)
                    .where(
                        JobActivity.assessment_id == assessment_id,
                        JobActivity.org_id == self.ctx.org_id,
                    )
                    .order_by(JobActivity.position, JobActivity.id)
                )
            )
            .scalars()
            .all()
        )

    async def findings(self, assessment_id: uuid.UUID) -> Sequence[RiskFinding]:
        return (
            (
                await self.session.execute(
                    select(RiskFinding).where(
                        RiskFinding.assessment_id == assessment_id,
                        RiskFinding.org_id == self.ctx.org_id,
                    )
                )
            )
            .scalars()
            .all()
        )

    async def finding(self, assessment_id: uuid.UUID, finding_id: uuid.UUID) -> RiskFinding | None:
        return (
            await self.session.execute(
                select(RiskFinding).where(
                    RiskFinding.id == finding_id,
                    RiskFinding.assessment_id == assessment_id,
                    RiskFinding.org_id == self.ctx.org_id,
                )
            )
        ).scalar_one_or_none()

    async def evidence(self, finding_ids: Iterable[uuid.UUID]) -> Sequence[FindingEvidence]:
        ids = list(finding_ids)
        if not ids:
            return []
        return (
            (
                await self.session.execute(
                    select(FindingEvidence)
                    .where(
                        FindingEvidence.finding_id.in_(ids),
                        FindingEvidence.org_id == self.ctx.org_id,
                    )
                    .order_by(FindingEvidence.finding_id, FindingEvidence.ref)
                )
            )
            .scalars()
            .all()
        )

    async def pending_count(self, assessment_id: uuid.UUID) -> int:
        count = await self.session.scalar(
            select(func.count()).where(
                RiskFinding.assessment_id == assessment_id,
                RiskFinding.org_id == self.ctx.org_id,
                RiskFinding.review_status == FindingReview.PENDING.value,
            )
        )
        return count or 0

    async def history(
        self, assessment_id: uuid.UUID, finding_ids: Iterable[uuid.UUID]
    ) -> Sequence[AuditLog]:
        """The assessment's audit trail, newest first: its own entries and its findings'
        reviews. Both branches use ix_audit_log_org_entity (org, type, id)."""
        about = AuditLog.entity_type == "job_assessment", AuditLog.entity_id == assessment_id
        ids = list(finding_ids)
        where = and_(*about)
        if ids:
            reviews = and_(AuditLog.entity_type == "risk_finding", AuditLog.entity_id.in_(ids))
            where = or_(where, reviews)
        rows = await self.session.execute(
            select(AuditLog)
            .where(AuditLog.org_id == self.ctx.org_id, where)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(HISTORY_LIMIT)
        )
        return rows.scalars().all()

    async def user_names(self, ids: Iterable[uuid.UUID | None]) -> dict[uuid.UUID, str]:
        wanted = {i for i in ids if i is not None}
        if not wanted:
            return {}
        rows = await self.session.execute(
            select(User.id, User.full_name).where(
                User.id.in_(wanted), User.org_id == self.ctx.org_id
            )
        )
        return {user_id: name for user_id, name in rows.all()}

    async def taxonomy(self) -> tuple[Sequence[Activity], Sequence[Hazard]]:
        activities = (
            (
                await self.session.execute(
                    select(Activity)
                    .where(Activity.org_id == self.ctx.org_id)
                    .order_by(Activity.code)
                )
            )
            .scalars()
            .all()
        )
        hazards = (
            (await self.session.execute(select(Hazard).where(Hazard.org_id == self.ctx.org_id)))
            .scalars()
            .all()
        )
        return activities, hazards
