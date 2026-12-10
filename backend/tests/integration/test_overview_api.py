"""Overview (spec §10, Phase 8, ADR-067): document status counts, recent incidents,
open assessments with a High or Critical finding, and the review queue. Every list and
count is checked against a direct, hand-written SQL query and against values worked out
by hand from the data below.
"""

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Document, Incident, JobAssessment, Organization, RiskFinding, User
from app.seed import seed_orgs
from tests.helpers import login

PASSWORD = get_settings().demo_password
ENGINEER = "engineer@kestrel.example"
REVIEWER = "reviewer@kestrel.example"
ORG_B_ADMIN = "admin@harrow.example"
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
LEVELS = {"Medium": (3, 2, 6), "High": (4, 3, 12), "Critical": (5, 4, 20)}


def _document(org: uuid.UUID, name: str, status: str) -> Document:
    return Document(
        org_id=org,
        filename=f"{name}.txt",
        storage_key=f"{org.hex}/{name}",
        file_type="txt",
        size_bytes=10,
        sha256=uuid.uuid4().hex * 2,
        status=status,
    )


def _finding(a: JobAssessment, level: str, review: str = "pending") -> RiskFinding:
    severity, likelihood, score = LEVELS[level]
    return RiskFinding(
        org_id=a.org_id,
        assessment_id=a.id,
        source="taxonomy",
        title=f"{level} finding",
        description="A hazard.",
        evidence_strength="none",
        confidence="medium",
        inherent_severity=severity,
        inherent_likelihood=likelihood,
        inherent_score=score,
        inherent_level=level,
        review_status=review,
        reviewer_note="Not relevant here." if review == "rejected" else None,
        reviewed_at=None if review == "pending" else T0,  # the database requires it
    )


async def _data(session: AsyncSession) -> dict[str, Any]:
    await seed_orgs(session, PASSWORD)
    orgs = dict((await session.execute(select(Organization.slug, Organization.id))).all())
    org_a, org_b = orgs["kestrel-energy-demo"], orgs["harrow-petrochem-demo"]
    users = dict((await session.execute(select(User.email, User.id))).all())
    engineer, reviewer = users[ENGINEER], users[REVIEWER]
    org_b_admin = users[ORG_B_ADMIN]

    session.add_all(
        [
            *[
                _document(org_a, f"a-{s}-{i}", s)
                for s, n in (("ready", 3), ("processing", 1), ("failed", 2), ("uploaded", 1))
                for i in range(n)
            ],
            *[_document(org_b, f"b-ready-{i}", "ready") for i in range(4)],
        ]
    )
    # Seven incidents in org A (one undated, so it sorts last), one newer one in org B.
    dates = [date(2025, m, 1) for m in (1, 3, 5, 7, 9, 11)] + [None]
    session.add_all(
        [
            *[
                Incident(
                    org_id=org_a,
                    incident_ref=f"A{i}",
                    title=f"Incident A{i}",
                    incident_date=d,
                    incident_type="near_miss",
                    is_synthetic=i % 2 == 0,
                )
                for i, d in enumerate(dates)
            ],
            Incident(
                org_id=org_b,
                incident_ref="B1",
                title="Org B incident",
                incident_date=date(2026, 1, 1),
            ),
        ]
    )

    def assessment(
        org: uuid.UUID, title: str, by: uuid.UUID, status: str, minutes: int, **values: Any
    ) -> JobAssessment:
        return JobAssessment(
            org_id=org,
            title=title,
            created_by=by,
            status=status,
            created_at=T0 + timedelta(minutes=minutes),
            **values,
        )

    rows = {
        "high_draft": assessment(org_a, "High, draft", engineer, "draft", 1),
        "critical_review": assessment(org_a, "Critical, in review", engineer, "in_review", 2),
        "critical_old": assessment(org_a, "Critical, older draft", engineer, "draft", 0),
        "medium_only": assessment(org_a, "Medium only", engineer, "draft", 3),
        "signed_off": assessment(
            org_a,
            "Critical, signed off",
            engineer,
            "reviewed",
            4,
            reviewer_id=reviewer,
            reviewed_at=T0,
        ),
        "rejected_only": assessment(org_a, "Critical rejected", engineer, "in_review", 5),
        "mine_in_review": assessment(org_a, "Reviewer's own, High", reviewer, "in_review", 6),
        "no_findings": assessment(org_a, "Not run yet", engineer, "draft", 7),
        "org_b": assessment(org_b, "Org B Critical", org_b_admin, "in_review", 8),
    }
    session.add_all(rows.values())
    await session.flush()
    session.add_all(
        [
            _finding(rows["high_draft"], "High"),
            _finding(rows["high_draft"], "Medium"),
            _finding(rows["critical_review"], "Critical", "accepted"),
            _finding(rows["critical_review"], "High"),
            _finding(rows["critical_review"], "High"),
            _finding(rows["critical_old"], "Critical"),
            _finding(rows["medium_only"], "Medium"),
            _finding(rows["signed_off"], "Critical", "accepted"),
            _finding(rows["rejected_only"], "Critical", "rejected"),
            _finding(rows["rejected_only"], "Medium"),
            _finding(rows["mine_in_review"], "High"),
            _finding(rows["org_b"], "Critical"),
        ]
    )
    await session.commit()
    return {
        "org_a": org_a,
        "org_b": org_b,
        "engineer": engineer,
        "reviewer": reviewer,
        "org_b_admin": org_b_admin,
        "ids": {k: str(v.id) for k, v in rows.items()},
    }


# ------------------------------------------------------------------ direct SQL

DOCUMENTS = "SELECT status, count(*) FROM documents WHERE org_id = :org GROUP BY status"
RECENT = (
    "SELECT id::text FROM incidents WHERE org_id = :org"
    " ORDER BY incident_date DESC NULLS LAST, created_at DESC, id DESC LIMIT 5"
)
ATTENTION = """
    SELECT a.id::text,
           count(*) FILTER (WHERE f.inherent_level = 'Critical') AS critical,
           count(*) FILTER (WHERE f.inherent_level = 'High') AS high
    FROM job_assessments a
    JOIN risk_findings f ON f.assessment_id = a.id AND f.org_id = a.org_id
    WHERE a.org_id = :org AND a.status IN ('draft', 'in_review')
      AND f.inherent_level IN ('High', 'Critical') AND f.review_status <> 'rejected'
    GROUP BY a.id, a.created_at
    ORDER BY max(f.inherent_score) DESC, a.created_at DESC, a.id DESC
"""
AWAITING = (
    "SELECT count(*) FROM job_assessments WHERE org_id = :org AND status = 'in_review'"
    " AND created_by IS DISTINCT FROM :user"
)


async def _sql(session: AsyncSession, sql: str, **params: Any) -> list[Any]:
    return list((await session.execute(text(sql), params)).all())


async def _matches_sql(
    session: AsyncSession, data: dict[str, Any], org: uuid.UUID, user: uuid.UUID
) -> None:
    docs = dict(await _sql(session, DOCUMENTS, org=org))
    assert data["documents"] == {
        **{s: docs.get(s, 0) for s in ("uploaded", "processing", "ready", "failed")},
        "total": sum(docs.values()),
    }
    total = await _sql(session, "SELECT count(*) FROM incidents WHERE org_id = :org", org=org)
    assert data["incidents_total"] == total[0][0]
    assert [i["id"] for i in data["recent_incidents"]] == [
        r[0] for r in await _sql(session, RECENT, org=org)
    ]
    attention = await _sql(session, ATTENTION, org=org)
    assert data["attention_total"] == len(attention)
    assert [(a["id"], a["critical"], a["high"]) for a in data["attention"]] == [
        tuple(r) for r in attention[:5]
    ]
    if data["can_review"]:
        awaiting = await _sql(session, AWAITING, org=org, user=user)
        assert data["awaiting_review"] == awaiting[0][0]
    else:
        assert data["awaiting_review"] == 0


async def _overview(client: AsyncClient) -> dict[str, Any]:
    response = await client.get("/overview")
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


# ------------------------------------------------------------------ tests


async def test_every_list_and_count_matches_a_direct_sql_query(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _data(session)
    for email, user in ((ENGINEER, ids["engineer"]), (REVIEWER, ids["reviewer"])):
        await login(client, email, PASSWORD)
        await _matches_sql(session, await _overview(client), ids["org_a"], user)


async def test_the_overview_worked_out_by_hand(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _data(session)
    await login(client, ENGINEER, PASSWORD)
    data = await _overview(client)

    assert data["documents"] == {
        "uploaded": 1,
        "processing": 1,
        "ready": 3,
        "failed": 2,
        "total": 7,
    }
    assert data["incidents_total"] == 7
    # Newest first; the undated one is the oldest of the seven, so it isn't in the five.
    assert [i["incident_ref"] for i in data["recent_incidents"]] == ["A5", "A4", "A3", "A2", "A1"]
    assert data["recent_incidents"][0]["is_synthetic"] is False

    # Open with a High or Critical finding that isn't rejected; Critical first, then
    # newest. Not: Medium only, signed off, its only Critical rejected, not run yet.
    a = ids["ids"]
    assert [x["id"] for x in data["attention"]] == [
        a["critical_review"],
        a["critical_old"],
        a["mine_in_review"],
        a["high_draft"],
    ]
    first = data["attention"][0]
    assert (first["highest_level"], first["critical"], first["high"]) == ("Critical", 1, 2)
    assert first["pending_count"] == 2 and first["status"] == "in_review"
    assert first["created_by"]["full_name"] == "Elena Petrova (demo)"
    assert data["attention_total"] == 4

    # An engineer has no review queue.
    assert data["can_review"] is False and data["awaiting_review"] == 0


async def test_a_reviewer_sees_what_awaits_their_review_but_not_their_own(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _data(session)
    await login(client, REVIEWER, PASSWORD)
    data = await _overview(client)
    # In review: "Critical, in review" and "Critical rejected" (by the engineer), and
    # the reviewer's own, which someone else must review.
    assert data["can_review"] is True and data["awaiting_review"] == 2


async def test_another_org_sees_only_its_own(client: AsyncClient, session: AsyncSession) -> None:
    ids = await _data(session)
    await login(client, ORG_B_ADMIN, PASSWORD)
    data = await _overview(client)
    await _matches_sql(session, data, ids["org_b"], ids["org_b_admin"])
    assert data["documents"]["total"] == 4 and data["incidents_total"] == 1
    assert [x["title"] for x in data["attention"]] == ["Org B Critical"]
    assert data["awaiting_review"] == 0  # its only one in review is the admin's own


async def test_at_most_five_assessments_are_listed_with_the_total(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _data(session)
    extra = [
        JobAssessment(org_id=ids["org_a"], title=f"Extra {i}", created_by=ids["engineer"])
        for i in range(3)
    ]
    session.add_all(extra)
    await session.flush()
    session.add_all(_finding(x, "High") for x in extra)
    await session.commit()
    await login(client, ENGINEER, PASSWORD)
    data = await _overview(client)
    assert len(data["attention"]) == 5 and data["attention_total"] == 7


async def test_an_empty_org(client: AsyncClient, session: AsyncSession) -> None:
    await seed_orgs(session, PASSWORD)
    await session.commit()
    await login(client, ENGINEER, PASSWORD)
    data = await _overview(client)
    assert data["documents"]["total"] == 0 and data["recent_incidents"] == []
    assert data["attention"] == [] and data["attention_total"] == 0


async def test_the_overview_needs_a_login(client: AsyncClient) -> None:
    assert (await client.get("/overview")).status_code == 401
