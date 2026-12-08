"""An analysis run end to end on real Postgres (spec §7.4, ADR-058/059/063).

The mock provider stands in for the LLM, as in CI; scripted providers cover outages,
crashes and a run that is taken over while it waits for the model.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.assessments.pipeline import CRASHED, NO_MATRIX, run_analysis
from app.config import get_settings
from app.db.models import (
    Activity,
    FindingEvidence,
    Incident,
    JobActivity,
    JobAssessment,
    Organization,
    RiskFinding,
    RiskMatrixConfig,
    User,
)
from app.db.session import get_sessionmaker
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.llm.base import LLMRequest, StreamEvent, Tier
from app.llm.mock import MockProvider
from app.risk.seeding import seed_risk_knowledge
from app.seed import seed_orgs
from app.worker.assess import analyse_assessment, recover_stale_assessments
from tests.fakes import Failing

AT = datetime(2026, 12, 8, 8, tzinfo=UTC)


async def _org(session: AsyncSession, slug: str = "kestrel-energy-demo") -> Organization:
    orgs = await seed_orgs(session, get_settings().demo_password)
    return orgs[slug]


async def _assessment(
    session: AsyncSession, org: Organization, *, embedder: FastEmbedProvider | None = None
) -> tuple[uuid.UUID, list[uuid.UUID]]:
    """Grinding and a diesel refuel in the same zone at the same time, plus a line
    outside the taxonomy, queued for analysis."""
    engineer = (
        await session.execute(select(User).where(User.org_id == org.id, User.role == "engineer"))
    ).scalar_one()
    activity = {
        a.code: a.id
        for a in (await session.execute(select(Activity).where(Activity.org_id == org.id)))
        .scalars()
        .all()
    }
    if embedder is not None:
        summary = "Vapour from a diesel bowser ignited when grinding started on the rack."
        session.add(
            Incident(
                org_id=org.id,
                incident_ref="IR-0042",
                title="Flash fire at the tank farm",
                summary=summary,
                incident_type="fire",
                incident_date=datetime(2025, 5, 1).date(),
                activity_codes=["hot_work", "fuel_transfer"],
                hazard_codes=["flammable_atmosphere"],
                summary_embedding=embedder.embed_passages([summary])[0],
            )
        )
    assessment = JobAssessment(
        org_id=org.id,
        created_by=engineer.id,
        title="Valve change on line 4",
        description="Replace a valve at the tank farm.",
        existing_controls="Hot work permit",
        run_status="queued",
        run_started_at=datetime.now(UTC),
    )
    session.add(assessment)
    await session.flush()
    lines = [
        ("Grinding on the pipe rack", "hot_work", "Tank farm", 4),
        ("Diesel bowser refuel", "fuel_transfer", "tank farm", 2),
        ("Paint the handrail", None, None, 1),
        ("Crane lift over the rack", "lifting", "Tank farm", 3),  # mapped, not confirmed
    ]
    rows = [
        JobActivity(
            org_id=org.id,
            assessment_id=assessment.id,
            position=i,
            raw_text=text,
            activity_id=activity[code] if code else None,
            mapping_method="synonym" if code else None,
            mapping_confirmed=code is not None and code != "lifting",
            zone=zone,
            start_time=AT,
            end_time=AT + timedelta(hours=hours),
        )
        for i, (text, code, zone, hours) in enumerate(lines)
    ]
    session.add_all(rows)
    await session.commit()
    return assessment.id, [r.id for r in rows]


async def _findings(session: AsyncSession, assessment_id: uuid.UUID) -> list[RiskFinding]:
    session.expire_all()
    rows = await session.execute(
        select(RiskFinding)
        .where(RiskFinding.assessment_id == assessment_id)
        .order_by(RiskFinding.inherent_score.desc().nulls_last(), RiskFinding.title)
    )
    return list(rows.scalars())


async def _reload(session: AsyncSession, assessment_id: uuid.UUID) -> JobAssessment:
    """The row as the worker left it (the test session may hold an older copy)."""
    row = await session.get(JobAssessment, assessment_id, populate_existing=True)
    assert row is not None
    return row


async def _seeded(session: AsyncSession) -> Organization:
    org = await _org(session)
    await seed_risk_knowledge(session, org.id)
    await session.commit()
    return org


async def test_a_run_saves_scored_explained_findings_with_evidence(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    org = await _seeded(session)
    assessment_id, lines = await _assessment(session, org, embedder=embedder)
    ctx: dict[str, Any] = {"llm": MockProvider(), "embedder": embedder, "job_id": "t-1"}

    assert await analyse_assessment(ctx, str(assessment_id)) == "done"

    assessment = await _reload(session, assessment_id)
    assert assessment.run_status == "done" and assessment.analysed_at is not None
    assert assessment.explanation_error is None and assessment.llm_model == "mock"
    assert assessment.prompt_version == "explain-findings-v1" and assessment.llm_input_tokens > 0

    findings = await _findings(session, assessment_id)
    rule = findings[0]
    assert (rule.source, rule.rule_code, rule.rule_version) == ("rule", "R-HW-FUEL-01", 1)
    assert (rule.inherent_severity, rule.inherent_likelihood) == (5, 3)
    assert (rule.inherent_score, rule.inherent_level) == (15, "High")
    assert rule.confidence == "high"  # same zone and overlapping times, both stated
    assert rule.job_activity_ids == lines[:2]
    assert rule.description.startswith("[MOCK]") and rule.explanation_citations == ["E1"]
    assert rule.potential_consequences  # the hazard's own description
    assert len(rule.suggested_controls) == 3
    assert rule.why_flagged["rule"] == "R-HW-FUEL-01"
    assert rule.evidence_strength == "strong" and rule.review_status == "pending"

    evidence = list(
        (
            await session.execute(
                select(FindingEvidence)
                .where(FindingEvidence.finding_id == rule.id)
                .order_by(FindingEvidence.ref)
            )
        ).scalars()
    )
    assert evidence[0].ref == "E1" and evidence[0].evidence_type == "incident"
    assert evidence[0].title == "IR-0042 · Flash fire at the tank farm"
    assert evidence[0].explanation.startswith("same hazard: Flammable atmosphere")

    taxonomy = [f for f in findings if f.source == "taxonomy"]
    assert taxonomy and all(f.inherent_score is None for f in taxonomy)
    assert all(f.hazard_id is not None and f.description for f in taxonomy)
    assert not any(
        f.hazard_id == rule.hazard_id and lines[0] in f.job_activity_ids for f in taxonomy
    )

    [suggested] = [f for f in findings if f.source == "ai_suggested"]
    assert suggested.confidence == "low" and suggested.inherent_score is None
    assert suggested.evidence_strength == "none" and suggested.job_activity_ids == [lines[0]]
    # Unmapped and unconfirmed lines are never analysed.
    assert all(lines[2] not in f.job_activity_ids for f in findings)
    assert all(lines[3] not in f.job_activity_ids for f in findings)


async def test_a_second_delivery_does_nothing(session: AsyncSession) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)
    ctx: dict[str, Any] = {"llm": MockProvider(), "embedder": None}

    assert await analyse_assessment(ctx, str(assessment_id)) == "done"
    count = len(await _findings(session, assessment_id))
    assert await analyse_assessment(ctx, str(assessment_id)) == "skipped"
    assert len(await _findings(session, assessment_id)) == count


async def test_running_again_replaces_findings_and_adds_up_the_cost(
    session: AsyncSession,
) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)
    provider = MockProvider()

    await run_analysis(get_sessionmaker(), assessment_id, provider=provider, embedder=None)
    first = {f.id for f in await _findings(session, assessment_id)}
    tokens = (await _reload(session, assessment_id)).llm_input_tokens
    await session.execute(
        update(JobAssessment)
        .where(JobAssessment.id == assessment_id)
        .values(run_status="queued", run_started_at=func.now())
    )
    await session.commit()
    status = await run_analysis(get_sessionmaker(), assessment_id, provider=provider, embedder=None)
    assert status == "done"

    second = {f.id for f in await _findings(session, assessment_id)}
    assert len(second) == len(first) and first.isdisjoint(second)
    assert (await _reload(session, assessment_id)).llm_input_tokens == 2 * tokens


async def test_an_llm_outage_still_saves_the_rule_findings(session: AsyncSession) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)

    status = await run_analysis(
        get_sessionmaker(), assessment_id, provider=Failing("Provider down."), embedder=None
    )

    assert status == "done"
    assessment = await _reload(session, assessment_id)
    assert assessment.explanation_error == "Provider down."
    findings = await _findings(session, assessment_id)
    assert findings[0].rule_code == "R-HW-FUEL-01"
    assert findings[0].description.startswith("Ignition sources from hot work")
    assert not any(f.source == "ai_suggested" for f in findings)


class _TakenOverMidCall:
    """While 'the model' is thinking, another worker takes the run over."""

    name = "slow"

    def __init__(self, assessment_id: uuid.UUID) -> None:
        self.assessment_id = assessment_id

    def model_for(self, tier: Tier) -> str:
        return "slow"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        async with get_sessionmaker()() as other:
            await other.execute(
                update(JobAssessment)
                .where(JobAssessment.id == self.assessment_id)
                .values(run_started_at=func.now() + timedelta(seconds=1))
            )
            await other.commit()
        async for event in MockProvider().stream(request):
            yield event


async def test_a_run_taken_over_meanwhile_writes_nothing(session: AsyncSession) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)

    status = await run_analysis(
        get_sessionmaker(), assessment_id, provider=_TakenOverMidCall(assessment_id), embedder=None
    )

    assert status == "superseded"
    assert await _findings(session, assessment_id) == []
    assessment = await _reload(session, assessment_id)
    assert assessment.run_status == "running"  # the newer run's


class _Crashing:
    name = "crashing"

    def model_for(self, tier: Tier) -> str:
        return "crashing"

    async def stream(self, request: LLMRequest) -> AsyncIterator[StreamEvent]:
        raise RuntimeError("bug")
        yield  # pragma: no cover


async def test_an_unexpected_error_fails_the_run_with_a_plain_message(
    session: AsyncSession,
) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)

    status = await run_analysis(
        get_sessionmaker(), assessment_id, provider=_Crashing(), embedder=None, job_id="j-9"
    )

    assert status == "failed"
    assessment = await _reload(session, assessment_id)
    assert assessment.run_status == "failed"
    assert assessment.run_error == CRASHED.format(job="j-9")
    assert await _findings(session, assessment_id) == []


async def test_an_org_without_a_matrix_gets_a_clear_failure(session: AsyncSession) -> None:
    org = await _seeded(session)
    assessment_id, _ = await _assessment(session, org)
    await session.execute(delete(RiskMatrixConfig).where(RiskMatrixConfig.org_id == org.id))
    await session.commit()

    status = await run_analysis(
        get_sessionmaker(), assessment_id, provider=MockProvider(), embedder=None
    )

    assert status == "failed"
    assessment = await _reload(session, assessment_id)
    assert assessment.run_error == NO_MATRIX


class _Redis:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, ...]] = []

    async def enqueue_job(self, *args: str) -> None:
        self.jobs.append(args)


async def test_a_dead_run_is_queued_again_and_taken_over(session: AsyncSession) -> None:
    org = await _seeded(session)
    dead, _ = await _assessment(session, org)
    fresh, _ = await _assessment(session, org)
    await session.execute(
        update(JobAssessment)
        .where(JobAssessment.id == dead)
        .values(run_status="running", run_started_at=func.now() - timedelta(hours=1))
    )
    await session.execute(
        update(JobAssessment)
        .where(JobAssessment.id == fresh)
        .values(run_status="running", run_started_at=func.now())
    )
    await session.commit()

    redis = _Redis()
    assert await recover_stale_assessments({"redis": redis}) == 1
    assert redis.jobs == [("analyse_assessment", str(dead))]

    ctx: dict[str, Any] = {"llm": MockProvider(), "embedder": None}
    assert await analyse_assessment(ctx, str(dead)) == "done"
    assert await analyse_assessment(ctx, str(fresh)) == "skipped"  # its worker is alive
