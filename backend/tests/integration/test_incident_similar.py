"""find_similar against Postgres: candidates, org isolation, and explanations."""

import math
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Incident, Organization
from app.incidents.similar import find_similar
from app.seed import seed_orgs

DIM = 384


def _vector(*weights: tuple[int, float]) -> list[float]:
    v = [0.0] * DIM
    for index, weight in weights:
        v[index] = weight
    norm = math.sqrt(sum(x * x for x in v))
    return [x / norm for x in v]


async def _orgs(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    await seed_orgs(session, get_settings().demo_password)
    rows = (await session.execute(select(Organization.slug, Organization.id))).all()
    by_slug = dict(rows)
    return by_slug["kestrel-energy-demo"], by_slug["harrow-petrochem-demo"]


def _incident(org_id: uuid.UUID, ref: str, **values: Any) -> Incident:
    base: dict[str, Any] = {
        "org_id": org_id,
        "incident_ref": ref,
        "title": f"Incident {ref}",
        "activity": "Confined space entry",
        "hazard_category": "Toxic atmosphere",
        "incident_type": "near_miss",
        "contributing_factors": ["Inadequate gas testing"],
    }
    base.update(values)
    return Incident(**base)


async def test_similar_incidents_are_ranked_explained_and_org_scoped(
    session: AsyncSession,
) -> None:
    org_a, org_b = await _orgs(session)
    target = _incident(org_a, "NM-0001", summary_embedding=_vector((0, 1.0)))
    twin = _incident(org_a, "NM-0002", summary_embedding=_vector((0, 1.0), (1, 0.3)))
    # Same activity and hazard but described very differently (cosine 0): found
    # through the structured part. (Same activity alone scores 0.20, under MIN_SCORE.)
    same_activity = _incident(
        org_a,
        "IR-0003",
        incident_type="injury",
        contributing_factors=[],
        summary_embedding=_vector((2, 1.0)),
    )
    unrelated = _incident(
        org_a,
        "IR-0004",
        activity="Lifting operations",
        hazard_category="Dropped object",
        incident_type="property_damage",
        contributing_factors=["Rigging not inspected"],
        summary_embedding=_vector((3, 1.0)),
    )
    other_org_twin = _incident(org_b, "NM-0001", summary_embedding=_vector((0, 1.0)))
    session.add_all([target, twin, same_activity, unrelated, other_org_twin])
    await session.commit()

    result = await find_similar(session, org_a, target.id)
    assert result is not None
    refs = [m.incident.incident_ref for m in result.matches]
    assert refs == ["NM-0002", "IR-0003"]  # no self, no other org, nothing unrelated
    assert other_org_twin.id not in {m.incident.id for m in result.matches}

    twin_match, activity_match = result.matches
    assert twin_match.incident.cosine is not None and twin_match.incident.cosine > 0.95
    assert "similar description" in twin_match.reasons
    assert "shared factors: Inadequate gas testing" in twin_match.reasons
    assert activity_match.reasons == [
        "same activity: Confined space entry",
        "same hazard: Toxic atmosphere",
    ]
    assert "semantic" not in activity_match.components
    assert "2 of 2 were during the same activity: Confined space entry" in result.statements

    assert len((await find_similar(session, org_a, target.id, limit=1) or result).matches) == 1


async def test_another_orgs_incident_is_not_found(session: AsyncSession) -> None:
    org_a, org_b = await _orgs(session)
    theirs = _incident(org_b, "NM-0009", summary_embedding=_vector((0, 1.0)))
    session.add(theirs)
    await session.commit()
    assert await find_similar(session, org_a, theirs.id) is None


async def test_incident_without_embedding_still_matches_on_facts(session: AsyncSession) -> None:
    org_a, _ = await _orgs(session)
    target = _incident(org_a, "IL-0001", summary_embedding=None)
    peer = _incident(org_a, "IL-0002", summary_embedding=None)
    session.add_all([target, peer])
    await session.commit()

    result = await find_similar(session, org_a, target.id)
    assert result is not None
    (match,) = result.matches
    assert match.incident.incident_ref == "IL-0002"
    assert "semantic" not in match.components


async def test_an_incident_sharing_only_taxonomy_codes_is_found_and_named(
    session: AsyncSession,
) -> None:
    from app.risk.seeding import seed_risk_knowledge

    org_a, _ = await _orgs(session)
    await seed_risk_knowledge(session, org_a)  # for the code names
    target = _incident(
        org_a,
        "IR-0001",
        activity="Hot work (welding and grinding)",
        hazard_category="Fire and explosion",
        activity_codes=["hot_work"],
        hazard_codes=["fire"],
        contributing_factors=[],
    )
    # Different wording everywhere and no embedding: only the codes connect them.
    log_row = _incident(
        org_a,
        "IL-0009",
        activity="Welding repair",
        hazard_category=None,
        activity_codes=["hot_work"],
        hazard_codes=["fire"],
        contributing_factors=[],
    )
    session.add_all([target, log_row])
    await session.commit()

    result = await find_similar(session, org_a, target.id)
    assert result is not None
    (match,) = result.matches
    assert match.incident.incident_ref == "IL-0009"
    assert match.reasons == [
        "shared activity: Hot work",
        "shared hazard: Fire",
        "same type: Near miss",
    ]
