"""The rules Postgres enforces for assessments (migration 0007), so no API bug can
break them: four eyes (ADR-060), residual risk only lower and with a reason (§7.3),
same-org links (ADR-025), and evidence that points at exactly one thing (ADR-062)."""

import uuid
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    FindingEvidence,
    JobActivity,
    JobAssessment,
    Organization,
    RiskFinding,
    User,
)


async def _org(session: AsyncSession, slug: str) -> uuid.UUID:
    org = Organization(name=slug.title(), slug=slug)
    session.add(org)
    await session.flush()
    return org.id


async def _user(session: AsyncSession, org_id: uuid.UUID, name: str, role: str) -> uuid.UUID:
    user = User(
        org_id=org_id,
        email=f"{name}@{org_id.hex[:8]}.example",
        full_name=name.title(),
        password_hash="x",
        role=role,
    )
    session.add(user)
    await session.flush()
    return user.id


async def _assessment(session: AsyncSession, org_id: uuid.UUID, **values: Any) -> JobAssessment:
    assessment = JobAssessment(org_id=org_id, title="Replace pump seal", **values)
    session.add(assessment)
    await session.flush()
    return assessment


def _finding(assessment: JobAssessment, **values: Any) -> RiskFinding:
    defaults: dict[str, Any] = {
        "org_id": assessment.org_id,
        "assessment_id": assessment.id,
        "source": "taxonomy",
        "title": "Flammable atmosphere",
        "description": "Hot work can ignite vapour.",
        "evidence_strength": "none",
        "confidence": "high",
    }
    return RiskFinding(**(defaults | values))


async def _refused(session: AsyncSession, row: Any) -> None:
    """The insert or update must be refused by a constraint, leaving the session usable."""
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            session.add(row)
            await session.flush()


SCORED = {
    "inherent_severity": 4,
    "inherent_likelihood": 3,
    "inherent_score": 12,
    "inherent_level": "high",
}


async def test_the_creator_cannot_be_the_reviewer(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    engineer = await _user(session, org, "engineer", "engineer")
    reviewer = await _user(session, org, "reviewer", "reviewer")
    assessment = await _assessment(session, org, created_by=reviewer)

    with pytest.raises(IntegrityError):
        async with session.begin_nested():  # the change must be inside the savepoint
            assessment.reviewer_id = reviewer
            await session.flush()

    other = await _assessment(session, org, created_by=engineer)
    other.reviewer_id = reviewer
    await session.flush()  # a different person may review


async def test_a_reviewed_assessment_names_its_reviewer(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    await _refused(session, JobAssessment(org_id=org, title="Job", status="reviewed"))


async def test_residual_risk_needs_a_reason_and_can_only_be_lower(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    lowered = {"residual_score": 4, "residual_level": "low"}

    no_reason = _finding(
        assessment, **SCORED, residual_severity=4, residual_likelihood=1, **lowered
    )
    await _refused(session, no_reason)

    higher = _finding(
        assessment,
        **SCORED,
        residual_severity=5,
        residual_likelihood=1,
        residual_score=5,
        residual_level="medium",
        residual_reason="Spark arrestor fitted",
    )
    await _refused(session, higher)

    unscored = _finding(
        assessment,
        residual_severity=1,
        residual_likelihood=1,
        residual_score=1,
        residual_level="low",
        residual_reason="Low risk",
    )
    await _refused(session, unscored)

    session.add(
        _finding(
            assessment,
            **SCORED,
            residual_severity=4,
            residual_likelihood=1,
            residual_reason="Gas test every hour",
            **lowered,
        )
    )
    await session.flush()


async def test_a_rule_finding_records_the_rule_that_fired(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    await _refused(session, _finding(assessment, source="rule"))


async def test_a_partly_scored_finding_is_refused(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    await _refused(session, _finding(assessment, inherent_severity=4))


async def test_rows_cannot_point_at_another_orgs_assessment(session: AsyncSession) -> None:
    org_a = await _org(session, "acme")
    org_b = await _org(session, "globex")
    theirs = await _assessment(session, org_b)

    line = JobActivity(org_id=org_a, assessment_id=theirs.id, position=0, raw_text="welding")
    await _refused(session, line)
    finding = _finding(theirs, org_id=org_a)
    await _refused(session, finding)


async def test_a_mapping_is_confirmed_only_once_it_names_an_activity(
    session: AsyncSession,
) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    line = JobActivity(
        org_id=org,
        assessment_id=assessment.id,
        position=0,
        raw_text="welding",
        mapping_confirmed=True,
    )
    await _refused(session, line)


async def test_evidence_points_at_exactly_one_incident_or_document(
    session: AsyncSession,
) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    finding = _finding(assessment)
    session.add(finding)
    await session.flush()

    nothing = FindingEvidence(
        org_id=org,
        finding_id=finding.id,
        ref="E1",
        evidence_type="incident",
        title="IR-0042",
        excerpt="Vapour ignited.",
        score=0.8,
        explanation="same activity: hot work",
    )
    await _refused(session, nothing)


async def test_deleting_an_assessment_removes_its_rows(session: AsyncSession) -> None:
    org = await _org(session, "acme")
    assessment = await _assessment(session, org)
    session.add(JobActivity(org_id=org, assessment_id=assessment.id, position=0, raw_text="x"))
    session.add(_finding(assessment))
    await session.flush()

    await session.delete(assessment)
    await session.flush()
    for model in (JobActivity, RiskFinding):
        count = select(func.count()).select_from(model).where(model.org_id == org)  # type: ignore[attr-defined]
        assert (await session.execute(count)).scalar_one() == 0
