"""An org's risk knowledge, loaded from its tables for the detector (Phase 7).

The detector was tested on the YAML seeds (Phase 6). Here: the database copy gives the
same answer, and an admin's edits (a rule switched off, a new severity) take effect.
"""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assessments.knowledge import load_knowledge
from app.db.models import Organization, RiskRule
from app.risk.detector import JobActivity, JobInput, RiskKnowledge, detect
from app.risk.seeding import seed_risk_knowledge
from app.risk.seeds import get_seeds

AT = datetime(2026, 12, 8, 8, tzinfo=UTC)
JOB = JobInput(
    activities=[
        JobActivity("weld", "hot_work", zone="Tank farm", start=AT, end=AT.replace(hour=12)),
        JobActivity("fuel", "fuel_transfer", zone="tank farm", start=AT, end=AT.replace(hour=10)),
        JobActivity("lift", "lifting"),
    ]
)


async def _seeded_org(session: AsyncSession, slug: str = "acme") -> uuid.UUID:
    org = Organization(name=slug.title(), slug=slug)
    session.add(org)
    await session.flush()
    await seed_risk_knowledge(session, org.id)
    await session.commit()
    return org.id


def _fired(knowledge: RiskKnowledge) -> list[tuple[str, int]]:
    return [(f.rule_id, f.score.score) for f in detect(JOB, knowledge).findings]


async def test_the_database_copy_detects_what_the_yaml_does(session: AsyncSession) -> None:
    org_id = await _seeded_org(session)
    loaded = await load_knowledge(session, org_id)

    assert loaded is not None
    expected = _fired(RiskKnowledge.from_seeds(get_seeds()))
    assert expected  # the job does trigger rules
    assert _fired(loaded.knowledge) == expected

    # Same hazards, same coverage; the order differs (the tables keep no YAML order).
    def by_key(knowledge: RiskKnowledge) -> list[tuple[str, str, str | None]]:
        return sorted((h.activity, h.hazard, h.covered_by) for h in detect(JOB, knowledge).inherent)

    assert by_key(loaded.knowledge) == by_key(RiskKnowledge.from_seeds(get_seeds()))


async def test_ids_and_names_come_with_the_codes(session: AsyncSession) -> None:
    org_id = await _seeded_org(session)
    loaded = await load_knowledge(session, org_id)

    assert loaded is not None
    assert loaded.activity_names["hot_work"] == "Hot work"
    assert loaded.hazard_names["flammable_atmosphere"]
    rule = loaded.rules["R-HW-FUEL-01"]
    assert rule.version == 1 and rule.org_id == org_id


async def test_an_admins_edits_take_effect(session: AsyncSession) -> None:
    org_id = await _seeded_org(session)
    rows = {
        r.code: r
        for r in (
            await session.execute(select(RiskRule).where(RiskRule.org_id == org_id))
        ).scalars()
    }
    rows["R-HW-FUEL-01"].is_active = False
    first_other, _ = next(
        fired
        for fired in _fired(RiskKnowledge.from_seeds(get_seeds()))
        if fired[0] != "R-HW-FUEL-01"
    )
    rows[first_other].base_likelihood = 1
    await session.commit()

    loaded = await load_knowledge(session, org_id)
    assert loaded is not None
    fired = dict(_fired(loaded.knowledge))
    assert "R-HW-FUEL-01" not in fired
    assert fired[first_other] == rows[first_other].base_severity * 1


async def test_another_orgs_knowledge_is_never_loaded(session: AsyncSession) -> None:
    ours = await _seeded_org(session, "acme")
    theirs = await _seeded_org(session, "globex")
    rows = (await session.execute(select(RiskRule).where(RiskRule.org_id == theirs))).scalars()
    for row in rows:
        row.is_active = False
    await session.commit()

    loaded = await load_knowledge(session, ours)
    assert loaded is not None and loaded.knowledge.rules
    assert all(r.org_id == ours for r in loaded.rules.values())


async def test_an_org_without_knowledge_has_none(session: AsyncSession) -> None:
    org = Organization(name="Empty", slug="empty")
    session.add(org)
    await session.commit()
    assert await load_knowledge(session, org.id) is None
