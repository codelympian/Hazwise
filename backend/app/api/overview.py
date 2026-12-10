"""The Overview page (spec §10, ADR-067).

Per-change security (backend-design:security-discipline):
- Exposes: counts and short lists from the caller's own org to any signed-in member,
  who can already read all of it on the Documents, Incident Library and Job Risk
  Analysis pages. The review queue count is only computed for reviewers and admins.
- Trusts: nothing; there are no parameters.
- Leaks nothing across orgs: every query is scoped to the caller's org.
- Reads only; no writes, no model calls.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.assessments.workflow import REVIEW_ROLES
from app.core.deps import get_org_context
from app.db.models.document import DocumentStatus
from app.db.repositories.assessments import AssessmentRepository
from app.db.repositories.base import OrgContext
from app.db.repositories.overview import OverviewRepository
from app.db.session import get_session
from app.schemas.errors import error_responses
from app.schemas.incidents import UserRefOut
from app.schemas.overview import (
    AttentionAssessmentOut,
    DocumentCountsOut,
    OverviewIncidentOut,
    OverviewOut,
)

router = APIRouter(prefix="/overview", tags=["overview"], responses=error_responses(401))


@router.get("", response_model=OverviewOut)
async def overview(
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> OverviewOut:
    """Document processing status, the most recent incidents, open assessments with a
    High or Critical finding, and (for reviewers and admins) the review queue."""
    repo = OverviewRepository(session, ctx)
    docs = await repo.document_counts()
    attention, attention_total = await repo.attention()
    can_review = ctx.role in REVIEW_ROLES
    names = await AssessmentRepository(session, ctx).user_names(
        r.assessment.created_by for r in attention
    )

    def author(user_id: uuid.UUID | None) -> UserRefOut | None:
        return UserRefOut(id=user_id, full_name=names[user_id]) if user_id in names else None

    return OverviewOut(
        documents=DocumentCountsOut(
            **{s.value: docs.get(s.value, 0) for s in DocumentStatus},
            total=sum(docs.values()),
        ),
        incidents_total=await repo.incident_total(),
        recent_incidents=[
            OverviewIncidentOut.model_validate(i, from_attributes=True)
            for i in await repo.recent_incidents()
        ],
        attention_total=attention_total,
        attention=[
            AttentionAssessmentOut(
                id=r.assessment.id,
                title=r.assessment.title,
                site=r.assessment.site,
                status=r.assessment.status,
                highest_level="Critical" if r.critical else "High",
                critical=r.critical,
                high=r.high,
                pending_count=r.pending,
                created_by=author(r.assessment.created_by),
                created_at=r.assessment.created_at,
            )
            for r in attention
        ],
        can_review=can_review,
        awaiting_review=await repo.awaiting_review(ctx.user_id) if can_review else 0,
    )
