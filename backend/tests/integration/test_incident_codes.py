"""Incident activity and hazard codes in the database (ADR-051, ADR-053): filled on
rebuild, recomputed on a reviewer's correction, and backfilled by `make recode`."""

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Activity, Incident, Organization
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.incidents.service import extract_document
from app.llm.mock import MockProvider
from app.risk.coding import recode_incidents
from app.risk.seeding import seed_risk_knowledge
from app.seed import seed_orgs
from tests.helpers import login
from tests.integration.corpus import ingest_corpus_file

PASSWORD = get_settings().demo_password


async def _org_ids(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    await seed_orgs(session, PASSWORD)
    by_slug = dict((await session.execute(select(Organization.slug, Organization.id))).all())
    return by_slug["kestrel-energy-demo"], by_slug["harrow-petrochem-demo"]


async def _codes(session: AsyncSession, incident_id: uuid.UUID) -> tuple[list[str], list[str]]:
    session.expire_all()
    incident = await session.get(Incident, incident_id)
    assert incident is not None
    return incident.activity_codes, incident.hazard_codes


async def test_extraction_fills_codes_from_the_org_taxonomy(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_corpus_file(session, embedder, "reports/ir-0015_simops.txt")
    await seed_risk_knowledge(session, doc.org_id)
    await session.commit()

    await extract_document(doc.id, provider=MockProvider(), embedder=embedder)
    incident = (
        await session.execute(select(Incident).where(Incident.incident_ref == "IR-0015"))
    ).scalar_one()
    activity, hazard = await _codes(session, incident.id)
    assert activity == ["fuel_transfer", "hot_work"]  # "hot work and fuel transfer"
    assert {"fire", "flammable_atmosphere"} <= set(hazard)  # "Fire and explosion"


async def test_an_org_without_a_taxonomy_gets_no_codes(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc = await ingest_corpus_file(session, embedder, "reports/ir-0015_simops.txt")
    await extract_document(doc.id, provider=MockProvider(), embedder=embedder)
    incident = (await session.execute(select(Incident))).scalar_one()
    assert await _codes(session, incident.id) == ([], [])


async def test_recode_backfills_every_incident_once(session: AsyncSession) -> None:
    org_a, org_b = await _org_ids(session)
    await seed_risk_knowledge(session, org_a)
    reviewed = Incident(
        org_id=org_a,
        title="t",
        activity="Lifting operations (crane)",
        hazard_category="Dropped objects",
        review_status="verified",
    )
    other_org = Incident(org_id=org_b, title="t", activity="Lifting operations (crane)")
    session.add_all([reviewed, other_org])
    await session.commit()
    reviewed_id, other_id, stamp = reviewed.id, other_org.id, reviewed.updated_at

    assert await recode_incidents(session) == 1  # org B has no taxonomy: nothing to give
    await session.commit()
    # Codes are derived data: a reviewed incident is recoded too.
    assert await _codes(session, reviewed_id) == (["lifting"], ["falling_objects"])
    assert await _codes(session, other_id) == ([], [])
    changed = await session.get(Incident, reviewed_id)
    assert changed is not None
    changed_stamp = changed.updated_at

    # Running it again writes nothing, so a reviewer's open page doesn't go stale (409).
    assert await recode_incidents(session) == 0
    await session.commit()
    session.expire_all()
    again = await session.get(Incident, reviewed_id)
    assert again is not None and again.updated_at == changed_stamp != stamp


async def test_recode_follows_a_taxonomy_change(session: AsyncSession) -> None:
    org_a, _ = await _org_ids(session)
    await seed_risk_knowledge(session, org_a)
    incident = Incident(org_id=org_a, title="t", summary="Workers used a cherry picker.")
    session.add(incident)
    await session.commit()
    assert await recode_incidents(session, org_id=org_a) == 0  # nothing matches yet

    await session.execute(
        update(Activity)
        .where(Activity.org_id == org_a, Activity.code == "work_at_height")
        .values(synonyms=func.array_append(Activity.synonyms, "cherry picker"))
    )
    assert await recode_incidents(session, org_id=org_a) == 1
    await session.commit()
    assert await _codes(session, incident.id) == (["work_at_height"], [])


async def test_a_correction_recomputes_the_codes(
    client: AsyncClient, session: AsyncSession
) -> None:
    org_a, _ = await _org_ids(session)
    await seed_risk_knowledge(session, org_a)
    incident = Incident(
        org_id=org_a,
        incident_ref="IR-0100",
        title="t",
        activity="Hot work",
        hazard_category="Fire and explosion",
    )
    session.add(incident)
    await session.commit()
    await recode_incidents(session, org_id=org_a)
    await session.commit()
    assert await _codes(session, incident.id) == (["hot_work"], ["fire", "flammable_atmosphere"])

    csrf = await login(client, "reviewer@kestrel.example", PASSWORD)
    current = (await client.get(f"/incidents/{incident.id}")).json()
    response = await client.patch(
        f"/incidents/{incident.id}",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_updated_at": current["updated_at"],
            "activity": "Confined space entry",
            "hazard_category": "Toxic gas release",
        },
    )
    assert response.status_code == 200, response.text
    assert await _codes(session, incident.id) == (["confined_space_entry"], ["toxic_gas"])
