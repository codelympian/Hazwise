"""Copying the risk seeds into an org (ADR-050): a full copy, safe to re-run, never
overwriting an admin's rule or matrix edits, and separate per org."""

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import (
    Activity,
    ActivityHazard,
    Hazard,
    Organization,
    RiskMatrixConfig,
    RiskRule,
    SafetyControl,
)
from app.risk.seeding import backfill_risk_knowledge, seed_risk_knowledge
from app.risk.seeds import RiskSeeds, get_seeds
from app.seed import seed_orgs
from tests.helpers import register


async def _org(session: AsyncSession, slug: str = "acme") -> uuid.UUID:
    org = Organization(name=slug.title(), slug=slug)
    session.add(org)
    await session.flush()
    return org.id


async def _count(session: AsyncSession, model: type, org_id: uuid.UUID) -> int:
    query = select(func.count()).select_from(model).where(model.org_id == org_id)  # type: ignore[attr-defined]
    return int((await session.execute(query)).scalar_one())


async def _rule(session: AsyncSession, org_id: uuid.UUID, code: str) -> RiskRule:
    query = select(RiskRule).where(RiskRule.org_id == org_id, RiskRule.code == code)
    return (await session.execute(query)).scalar_one()


async def test_seeding_copies_the_yaml_into_the_org(session: AsyncSession) -> None:
    seeds = get_seeds()
    org_id = await _org(session)
    await seed_risk_knowledge(session, org_id)
    await session.commit()

    assert await _count(session, Activity, org_id) == len(seeds.activities)
    assert await _count(session, Hazard, org_id) == len(seeds.hazards)
    assert await _count(session, SafetyControl, org_id) == len(seeds.controls)
    assert await _count(session, ActivityHazard, org_id) == sum(
        len(a.hazards) for a in seeds.activities
    )
    assert await _count(session, RiskRule, org_id) == len(seeds.rules)

    rule = await _rule(session, org_id, "R-HW-FUEL-01")
    seeded = next(r for r in seeds.rules if r.id == "R-HW-FUEL-01")
    assert rule.conditions == seeded.when.model_dump()  # the YAML `when`, as data
    assert (rule.base_severity, rule.base_likelihood, rule.version) == (5, 3, 1)
    hazard = await session.get(Hazard, rule.hazard_id)
    assert hazard is not None and hazard.code == "flammable_atmosphere"

    matrix = (
        await session.execute(select(RiskMatrixConfig).where(RiskMatrixConfig.org_id == org_id))
    ).scalar_one()
    assert [b["level"] for b in matrix.bands] == ["Low", "Medium", "High", "Critical"]


async def test_reseeding_keeps_admin_edits_and_adds_new_rules(session: AsyncSession) -> None:
    org_id = await _org(session)
    await seed_risk_knowledge(session, org_id)
    rule = await _rule(session, org_id, "R-HW-FUEL-01")
    rule.base_severity, rule.is_active, rule.version = 3, False, 2  # an admin's edit
    matrix = (
        await session.execute(select(RiskMatrixConfig).where(RiskMatrixConfig.org_id == org_id))
    ).scalar_one()
    matrix.version = 2
    await session.commit()

    seeds = get_seeds()
    new_rule = seeds.rules[0].model_copy(update={"id": "R-NEW-01", "name": "A new rule"})
    await seed_risk_knowledge(
        session, org_id, seeds.model_copy(update={"rules": [*seeds.rules, new_rule]})
    )
    await session.commit()

    session.expire_all()
    rule = await _rule(session, org_id, "R-HW-FUEL-01")
    assert (rule.base_severity, rule.is_active, rule.version) == (3, False, 2)  # kept
    assert (await _rule(session, org_id, "R-NEW-01")).name == "A new rule"  # added
    assert await _count(session, RiskRule, org_id) == len(seeds.rules) + 1
    assert await _count(session, RiskMatrixConfig, org_id) == 1


async def test_the_taxonomy_follows_the_yaml(session: AsyncSession) -> None:
    # The taxonomy can't be edited in the UI, so a YAML change (a new synonym) must
    # reach orgs that were seeded before it.
    org_id = await _org(session)
    await seed_risk_knowledge(session, org_id)
    await session.commit()

    seeds = get_seeds()
    hot_work = seeds.activities[0].model_copy(update={"synonyms": ["thermal lance"]})
    changed: RiskSeeds = seeds.model_copy(update={"activities": [hot_work, *seeds.activities[1:]]})
    await seed_risk_knowledge(session, org_id, changed)
    await session.commit()

    session.expire_all()
    row = (
        await session.execute(
            select(Activity).where(Activity.org_id == org_id, Activity.code == hot_work.code)
        )
    ).scalar_one()
    assert row.synonyms == ["thermal lance"]
    assert await _count(session, Activity, org_id) == len(seeds.activities)


async def test_each_org_has_its_own_copy(session: AsyncSession) -> None:
    org_a, org_b = await _org(session, "alpha"), await _org(session, "beta")
    await seed_risk_knowledge(session, org_a)
    await seed_risk_knowledge(session, org_b)
    (await _rule(session, org_a, "R-HW-FUEL-01")).is_active = False
    await session.commit()

    session.expire_all()
    assert (await _rule(session, org_b, "R-HW-FUEL-01")).is_active is True

    # Postgres itself refuses a rule in org A that points at org B's hazard.
    rule = await _rule(session, org_a, "R-HW-FUEL-01")
    foreign = (
        await session.execute(select(Hazard.id).where(Hazard.org_id == org_b).limit(1))
    ).scalar_one()
    rule.hazard_id = foreign
    with pytest.raises(IntegrityError):
        await session.commit()


async def test_registration_and_make_seed_give_each_org_the_knowledge(
    client: AsyncClient, session: AsyncSession
) -> None:
    rules = len(get_seeds().rules)
    await register(client, "founder@example.com", org_name="Founder Co")
    founder = (
        await session.execute(select(Organization.id).where(Organization.name == "Founder Co"))
    ).scalar_one()
    assert await _count(session, RiskRule, founder) == rules

    # `make seed`: the demo orgs, then every org is seeded; re-running adds nothing.
    orgs = await seed_orgs(session, get_settings().demo_password)
    for _ in range(2):
        await backfill_risk_knowledge(session)
        await session.commit()
        for org in orgs.values():
            assert await _count(session, RiskRule, org.id) == rules
    assert await _count(session, RiskRule, founder) == rules


async def test_backfill_seeds_orgs_created_before_the_knowledge_existed(
    session: AsyncSession,
) -> None:
    older = await _org(session, "older")  # e.g. registered before Phase 6
    await session.commit()
    assert await backfill_risk_knowledge(session) == 1
    await session.commit()
    assert await _count(session, RiskRule, older) == len(get_seeds().rules)
