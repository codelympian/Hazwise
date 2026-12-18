"""Incident API: library filters, detail with evidence, review with an audit trail,
similar incidents, roles and tenant isolation (spec §5.5, §8, §9)."""

import asyncio
import uuid
from datetime import date
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import AuditLog, Incident, IncidentExtraction, Organization, Site
from app.db.session import get_sessionmaker
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.incidents.service import extract_document
from app.llm.mock import MockProvider
from app.seed import seed_orgs
from tests.helpers import login, set_technical_details
from tests.integration.corpus import ingest_corpus_file

PASSWORD = get_settings().demo_password
ADMIN = "admin@kestrel.example"
ENGINEER = "engineer@kestrel.example"
REVIEWER = "reviewer@kestrel.example"
ORG_B_ADMIN = "admin@harrow.example"


async def _orgs(session: AsyncSession) -> tuple[uuid.UUID, uuid.UUID]:
    await seed_orgs(session, PASSWORD)
    by_slug = dict((await session.execute(select(Organization.slug, Organization.id))).all())
    return by_slug["kestrel-energy-demo"], by_slug["harrow-petrochem-demo"]


async def _site(session: AsyncSession, org_id: uuid.UUID, name_start: str) -> Site:
    return (
        await session.execute(
            select(Site).where(Site.org_id == org_id, Site.name.startswith(name_start))
        )
    ).scalar_one()


def _incident(org_id: uuid.UUID, ref: str, **values: Any) -> Incident:
    base: dict[str, Any] = {"org_id": org_id, "incident_ref": ref, "title": f"Incident {ref}"}
    base.update(values)
    return Incident(**base)


async def _library(session: AsyncSession) -> dict[str, uuid.UUID]:
    """A small library in org A, plus one incident in org B."""
    org_a, org_b = await _orgs(session)
    kestrel = await _site(session, org_a, "Kestrel")
    northmoor = await _site(session, org_a, "Northmoor")
    rows = [
        _incident(
            org_a,
            "IR-0001",
            title="Fire during Hot work",
            summary="Sparks from grinding ignited residue in a vessel.",
            incident_date=date(2024, 3, 1),
            site=kestrel.name,
            site_id=kestrel.id,
            activity="Hot work (welding and grinding)",
            equipment="Vessel V-310",
            incident_type="fire",
            hazard_category="Fire and explosion",
            actual_severity=2,
            potential_severity=5,
        ),
        _incident(
            org_a,
            "NM-0002",
            title="Near miss during Lifting",
            summary="A load swung near a worker during a crane lift.",
            incident_date=date(2024, 6, 10),
            site=northmoor.name,
            site_id=northmoor.id,
            activity="Lifting operations",
            equipment="Mobile crane 50% load",
            incident_type="near_miss",
            hazard_category="Dropped object",
            actual_severity=1,
            potential_severity=4,
            review_status="verified",
        ),
        _incident(
            org_a,
            "IR-0003",
            title="Injury during Hot work",
            incident_date=date(2023, 11, 5),
            site=kestrel.name,
            site_id=kestrel.id,
            activity="hot work (welding and grinding)",
            incident_type="injury",
            hazard_category="fire and explosion",
            actual_severity=3,
            potential_severity=3,
            review_flags=[{"type": "unmatched_site", "field": "site", "value": "KBR"}],
        ),
        _incident(org_a, "IL-0004", title="Incident IL-0004"),  # no date, no severity
        _incident(org_b, "IR-0001", title="Other org's fire", incident_type="fire"),
    ]
    session.add_all(rows)
    await session.commit()
    return {f"{'B:' if r.org_id == org_b else ''}{r.incident_ref}": r.id for r in rows}


async def _refs(client: AsyncClient, **params: Any) -> list[str]:
    response = await client.get("/incidents", params=params)
    assert response.status_code == 200, response.text
    return [i["incident_ref"] for i in response.json()["items"]]


# ------------------------------------------------------------------ library


async def test_library_lists_only_own_org_newest_first(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _library(session)
    await login(client, ENGINEER, PASSWORD)  # every role can browse
    body = (await client.get("/incidents")).json()
    assert body["total"] == 4
    # Newest first, undated last.
    assert [i["incident_ref"] for i in body["items"]] == [
        "NM-0002",
        "IR-0001",
        "IR-0003",
        "IL-0004",
    ]
    flagged = next(i for i in body["items"] if i["incident_ref"] == "IR-0003")
    assert flagged["flag_count"] == 1
    assert "summary_embedding" not in flagged and "field_evidence" not in flagged


async def test_library_filters(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _library(session)
    org_a, _ = await _orgs(session)
    kestrel = await _site(session, org_a, "Kestrel")
    await login(client, ENGINEER, PASSWORD)

    assert await _refs(client, incident_type="fire") == ["IR-0001"]
    assert await _refs(client, site_id=str(kestrel.id)) == ["IR-0001", "IR-0003"]
    # Category is a choice from the filter list: exact, ignoring case.
    assert await _refs(client, hazard_category="FIRE AND EXPLOSION") == ["IR-0001", "IR-0003"]
    # Activity and equipment are free text: "contains".
    assert await _refs(client, activity="lifting") == ["NM-0002"]
    assert await _refs(client, equipment="v-310") == ["IR-0001"]
    assert await _refs(client, min_potential_severity=4) == ["NM-0002", "IR-0001"]
    assert await _refs(client, min_actual_severity=3) == ["IR-0003"]
    assert await _refs(client, date_from="2024-01-01", date_to="2024-04-01") == ["IR-0001"]
    assert await _refs(client, review_status="verified") == ["NM-0002"]
    assert await _refs(client, flagged=True) == ["IR-0003"]
    # Search covers the ref, title and summary.
    assert await _refs(client, q="crane") == ["NM-0002"]
    assert await _refs(client, q="ir-0003") == ["IR-0003"]
    assert ids  # (fixtures used)


async def test_search_treats_wildcards_as_text(client: AsyncClient, session: AsyncSession) -> None:
    await _library(session)
    await login(client, ENGINEER, PASSWORD)
    assert await _refs(client, q="%") == []
    assert await _refs(client, equipment="50%") == ["NM-0002"]
    assert await _refs(client, q="_") == []


async def test_library_sort_and_pages(client: AsyncClient, session: AsyncSession) -> None:
    await _library(session)
    await login(client, ENGINEER, PASSWORD)
    by_severity = await _refs(client, sort="actual_severity", order="desc")
    assert by_severity == ["IR-0003", "IR-0001", "NM-0002", "IL-0004"]  # blanks last
    assert await _refs(client, sort="actual_severity", order="asc") == [
        "NM-0002",
        "IR-0001",
        "IR-0003",
        "IL-0004",
    ]
    # Ties (two incidents at Kestrel) fall back to newest first, not to a random id.
    assert await _refs(client, sort="site", order="asc") == [
        "IR-0001",
        "IR-0003",
        "NM-0002",
        "IL-0004",
    ]
    assert await _refs(client, sort="incident_ref", order="asc", limit=2, offset=1) == [
        "IR-0001",
        "IR-0003",
    ]
    page = (await client.get("/incidents", params={"limit": 2})).json()
    assert page["total"] == 4 and len(page["items"]) == 2
    assert (await client.get("/incidents", params={"sort": "summary_embedding"})).status_code == 422
    assert (await client.get("/incidents", params={"limit": 500})).status_code == 422


async def test_filter_options_are_counted_per_org(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _library(session)
    await login(client, ENGINEER, PASSWORD)
    body = (await client.get("/incidents/filters")).json()
    sites = {s["name"].split(" ")[0]: s["count"] for s in body["sites"]}
    assert sites["Kestrel"] == 2 and sites["Northmoor"] == 1
    assert sites["Halden"] == 0  # every site is a choice, even with no incidents yet
    categories = {c["value"].lower(): c["count"] for c in body["hazard_categories"]}
    assert categories == {"fire and explosion": 2, "dropped object": 1}
    types = {t["value"]: t["count"] for t in body["incident_types"]}
    assert types == {"fire": 1, "near_miss": 1, "injury": 1}  # org B's fire not counted


# ------------------------------------------------------------------ detail and review


async def _extracted_incident(
    session: AsyncSession, embedder: FastEmbedProvider
) -> tuple[uuid.UUID, uuid.UUID]:
    """A real report through the real pipeline (mock LLM): (document id, incident id)."""
    doc = await ingest_corpus_file(session, embedder, "reports/ir-0030_fire.txt")
    await extract_document(doc.id, provider=MockProvider(), embedder=embedder)
    incident_id = (
        await session.execute(select(Incident.id).where(Incident.incident_ref == "IR-0030"))
    ).scalar_one()
    return doc.id, incident_id


async def test_detail_shows_sources_evidence_and_extraction_history(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc_id, incident_id = await _extracted_incident(session, embedder)
    csrf = await login(client, ENGINEER, PASSWORD)
    await set_technical_details(client, csrf, False)
    body = (await client.get(f"/incidents/{incident_id}")).json()

    assert body["incident_ref"] == "IR-0030"
    assert [s["document_id"] for s in body["sources"]] == [str(doc_id)]
    (extraction,) = body["extractions"]
    assert extraction["status"] == "succeeded" and extraction["provider"] == "mock"
    # Tokens, cost and the model are technical details (ADR-075, ADR-090); whether the
    # extraction was by AI or from the incident log (provider) isn't.
    assert extraction["input_tokens"] is None and extraction["output_tokens"] is None
    assert extraction["cost_usd"] is None
    assert extraction["model"] is None and extraction["prompt_version"] is None
    severity = body["evidence"]["actual_severity"]
    assert severity["source"] == "report"
    assert severity["confidence"] == "high"
    assert severity["quote"] and severity["chunk_id"]
    assert severity["document_id"] == str(doc_id)
    factors = body["evidence"]["contributing_factors"]
    assert factors["items"] and factors["items"][0]["value"] in body["contributing_factors"]
    assert body["corrective_actions"]
    assert body["history"] == [] and body["reviewed_by"] is None

    client.cookies.clear()
    await login(client, ADMIN, PASSWORD)
    (extraction,) = (await client.get(f"/incidents/{incident_id}")).json()["extractions"]
    assert extraction["input_tokens"] > 0 and extraction["cost_usd"] == 0.0
    assert extraction["model"] and extraction["prompt_version"]


async def test_correction_persists_keeps_the_original_and_is_audited(
    client: AsyncClient, session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    doc_id, incident_id = await _extracted_incident(session, embedder)
    csrf = await login(client, REVIEWER, PASSWORD)
    before = (await client.get(f"/incidents/{incident_id}")).json()
    new_severity = before["actual_severity"] % 5 + 1
    old_embedding = (
        await session.execute(select(Incident.summary_embedding).where(Incident.id == incident_id))
    ).scalar_one()

    response = await client.patch(
        f"/incidents/{incident_id}",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_updated_at": before["updated_at"],
            "actual_severity": new_severity,
            "summary": "Corrected summary of the fire.",
            "reason": "Investigation report revision B",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["actual_severity"] == new_severity
    assert body["review_status"] == "corrected"
    assert body["reviewed_by"]["full_name"]
    evidence = body["evidence"]["actual_severity"]
    assert evidence["source"] == "reviewer"
    assert evidence["original"] == before["actual_severity"]
    assert evidence["original_evidence"]["quote"] == before["evidence"]["actual_severity"]["quote"]
    (event,) = body["history"]
    assert event["action"] == "incident.corrected"
    assert event["reason"] == "Investigation report revision B"
    assert event["before"]["actual_severity"] == before["actual_severity"]
    assert event["after"]["actual_severity"] == new_severity

    # Persisted, and the extraction row itself is untouched.
    session.expire_all()
    stored = await session.get(Incident, incident_id)
    assert stored is not None and stored.actual_severity == new_severity
    assert stored.summary_embedding is not None and old_embedding is not None
    assert list(stored.summary_embedding) != list(old_embedding)  # re-embedded
    extraction = (
        await session.execute(
            select(IncidentExtraction).where(IncidentExtraction.incident_id == incident_id)
        )
    ).scalar_one()
    assert extraction.validated_output is not None
    assert extraction.validated_output["actual_severity"]["value"] == before["actual_severity"]
    audit = (
        await session.execute(select(AuditLog).where(AuditLog.entity_id == incident_id))
    ).scalar_one()
    assert audit.actor_id is not None and audit.after == {
        "actual_severity": new_severity,
        "summary": "Corrected summary of the fire.",
        "reason": "Investigation report revision B",
    }

    # Re-running extraction doesn't undo the correction.
    await extract_document(doc_id, provider=MockProvider(), embedder=embedder, force=True)
    again = (await client.get(f"/incidents/{incident_id}")).json()
    assert again["actual_severity"] == new_severity
    assert again["review_flags"] == []


async def test_verify_clears_flags_once(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _library(session)
    csrf = await login(client, REVIEWER, PASSWORD)
    url = f"/incidents/{ids['IR-0003']}"
    current = (await client.get(url)).json()

    response = await client.post(
        f"{url}/verify",
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": current["updated_at"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review_status"] == "verified"
    assert body["review_flags"] == []
    assert body["history"][0]["before"]["flags"] == current["review_flags"]

    # Verifying again changes nothing and logs nothing.
    again = await client.post(
        f"{url}/verify",
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": body["updated_at"]},
    )
    assert again.status_code == 200
    assert len(again.json()["history"]) == 1


async def test_stale_review_is_refused(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _library(session)
    csrf = await login(client, REVIEWER, PASSWORD)
    url = f"/incidents/{ids['IR-0001']}"
    seen = (await client.get(url)).json()["updated_at"]
    first = await client.patch(
        url,
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": seen, "actual_severity": 3},
    )
    assert first.status_code == 200
    # A second edit made from the same (now stale) view is refused, not silently merged.
    stale = await client.patch(
        url,
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": seen, "actual_severity": 4},
    )
    assert stale.status_code == 409
    verify = await client.post(
        f"{url}/verify", headers={"X-CSRF-Token": csrf}, json={"expected_updated_at": seen}
    )
    assert verify.status_code == 409


async def test_correction_accepts_only_reviewable_fields(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _library(session)
    csrf = await login(client, REVIEWER, PASSWORD)
    url = f"/incidents/{ids['IR-0001']}"
    seen = (await client.get(url)).json()["updated_at"]
    bad_bodies: tuple[dict[str, Any], ...] = (
        {"review_status": "verified"},
        {"org_id": str(uuid.uuid4())},
        {"incident_ref": "IR-9999"},
        {"field_evidence": {}},
        {"actual_severity": 7},
        {"actual_severity": "3"},
        {"incident_type": "explosion"},
        {"contributing_factors": ["x"] * 31},
    )
    for bad in bad_bodies:
        response = await client.patch(
            url, headers={"X-CSRF-Token": csrf}, json={"expected_updated_at": seen, **bad}
        )
        assert response.status_code == 422, (bad, response.text)


async def test_site_is_corrected_by_choosing_an_org_site(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _library(session)
    org_a, org_b = await _orgs(session)
    halden = await _site(session, org_a, "Halden")
    foreign = (await session.execute(select(Site).where(Site.org_id == org_b))).scalars().first()
    assert foreign is not None
    csrf = await login(client, REVIEWER, PASSWORD)
    url = f"/incidents/{ids['IR-0003']}"
    seen = (await client.get(url)).json()["updated_at"]

    # Another org's site is "unknown", exactly like a made-up id.
    for site_id in (foreign.id, uuid.uuid4()):
        response = await client.patch(
            url,
            headers={"X-CSRF-Token": csrf},
            json={"expected_updated_at": seen, "site_id": str(site_id)},
        )
        assert response.status_code == 422
        assert response.json()["detail"] == "Unknown site"

    response = await client.patch(
        url,
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": seen, "site_id": str(halden.id)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["site"] == halden.name and body["site_id"] == str(halden.id)
    assert body["review_flags"] == []  # the unmatched-site flag is resolved


async def test_engineers_cannot_review(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _library(session)
    csrf = await login(client, ENGINEER, PASSWORD)
    url = f"/incidents/{ids['IR-0001']}"
    seen = (await client.get(url)).json()["updated_at"]
    patch = await client.patch(
        url,
        headers={"X-CSRF-Token": csrf},
        json={"expected_updated_at": seen, "actual_severity": 3},
    )
    verify = await client.post(
        f"{url}/verify", headers={"X-CSRF-Token": csrf}, json={"expected_updated_at": seen}
    )
    assert patch.status_code == 403 and verify.status_code == 403


async def test_another_orgs_incident_is_404_everywhere(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _library(session)
    csrf = await login(client, REVIEWER, PASSWORD)
    theirs = f"/incidents/{ids['B:IR-0001']}"
    body = {"expected_updated_at": "2026-01-01T00:00:00Z"}
    assert (await client.get(theirs)).status_code == 404
    assert (await client.get(f"{theirs}/similar")).status_code == 404
    patch = await client.patch(
        theirs, headers={"X-CSRF-Token": csrf}, json={**body, "actual_severity": 3}
    )
    assert patch.status_code == 404
    verify = await client.post(f"{theirs}/verify", headers={"X-CSRF-Token": csrf}, json=body)
    assert verify.status_code == 404

    # And org B's admin can't see org A's.
    client.cookies.clear()
    await login(client, ORG_B_ADMIN, PASSWORD)
    assert await _refs(client) == ["IR-0001"]
    assert (await client.get(f"/incidents/{ids['IR-0001']}")).status_code == 404


async def test_similar_incidents_are_explained(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _library(session)
    await login(client, ENGINEER, PASSWORD)
    response = await client.get(f"/incidents/{ids['IR-0001']}/similar")
    assert response.status_code == 200, response.text
    body = response.json()
    (match,) = body["matches"]
    assert match["incident_ref"] == "IR-0003"
    assert "same activity: hot work (welding and grinding)" in match["reasons"]
    assert match["score"] >= 0.3
    assert (
        await client.get(f"/incidents/{ids['IR-0001']}/similar", params={"limit": 50})
    ).status_code == 422


# ------------------------------------------------------------------ concurrency


async def test_extraction_waits_for_a_reviewer_and_keeps_the_correction(
    session: AsyncSession, embedder: FastEmbedProvider
) -> None:
    """A re-extraction that runs while a reviewer is saving must not overwrite them.

    The reviewer's transaction holds the incident row; the extraction job has to wait
    for it, then see the incident is reviewed and leave its values alone."""
    doc_id, incident_id = await _extracted_incident(session, embedder)
    extracted = (
        await session.execute(select(Incident.actual_severity).where(Incident.id == incident_id))
    ).scalar_one()
    assert extracted is not None
    # Make the stored value differ from what the source says, so the re-extraction
    # has something to write (SQLAlchemy only writes values that changed).
    drifted = extracted % 5 + 1
    corrected = drifted % 5 + 1
    await session.execute(
        update(Incident).where(Incident.id == incident_id).values(actual_severity=drifted)
    )
    await session.commit()

    # Like the API: lock the row first, write the correction at commit. (An UPDATE sent
    # early would make the job's INSERT ... ON CONFLICT wait anyway, hiding the race.)
    async with get_sessionmaker()() as reviewer:
        row = (
            await reviewer.execute(
                select(Incident).where(Incident.id == incident_id).with_for_update()
            )
        ).scalar_one()
        job = asyncio.create_task(
            extract_document(doc_id, provider=MockProvider(), embedder=embedder, force=True)
        )
        await _until_a_backend_waits_on_a_lock(session, job)
        row.actual_severity = corrected
        row.review_status = "corrected"
        await reviewer.commit()
    await asyncio.wait_for(job, timeout=30)

    session.expire_all()
    stored = await session.get(Incident, incident_id)
    assert stored is not None
    assert stored.actual_severity == corrected
    assert stored.review_status == "corrected"


async def _until_a_backend_waits_on_a_lock(session: AsyncSession, job: asyncio.Task[Any]) -> None:
    """Poll pg_stat_activity (a condition, not a fixed sleep) until the job blocks."""
    query = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    async with asyncio.timeout(30):
        while (await session.execute(query)).scalar_one() == 0:
            assert not job.done(), "the job finished without waiting for the reviewer"
            await session.rollback()  # fresh snapshot of pg_stat_activity
            await asyncio.sleep(0.05)
