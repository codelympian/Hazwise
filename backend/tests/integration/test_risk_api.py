"""Risk knowledge API (spec §7, ADR-050, ADR-055): every role reads; admins edit rules
and the matrix, versioned and audited, refused on a stale view; codes are checked
against the org's own taxonomy; another org's rules are invisible."""

import uuid
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import AuditLog, RiskRule
from app.risk.seeding import backfill_risk_knowledge
from app.seed import seed_orgs
from tests.helpers import login

PASSWORD = get_settings().demo_password
ADMIN = "admin@kestrel.example"
REVIEWER = "reviewer@kestrel.example"
ENGINEER = "engineer@kestrel.example"
ORG_B_ADMIN = "admin@harrow.example"


@pytest.fixture(autouse=True)
async def _knowledge(session: AsyncSession) -> None:
    await seed_orgs(session, PASSWORD)
    await backfill_risk_knowledge(session)
    await session.commit()


def _new_rule(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": "R-RAD-HW-01",
        "name": "Radiography near hot work",
        "hazard": "ionising_radiation",
        "when": {
            "activities_all": ["radiography"],
            "activities_any": ["hot_work"],
            "conditions": {"same_zone": True, "time_overlap": True},
        },
        "base_severity": 4,
        "base_likelihood": 2,
        "rationale": "Welders near an exposure can enter the controlled area.",
        "suggested_controls": ["Barrier the controlled area", "Schedule radiography at night"],
    }
    body.update(overrides)
    return body


async def _rule(client: AsyncClient, code: str) -> dict[str, Any]:
    rules = (await client.get("/risk/rules")).json()["items"]
    return next(r for r in rules if r["code"] == code)


async def _audits(session: AsyncSession, action: str) -> list[AuditLog]:
    session.expire_all()
    rows = await session.execute(select(AuditLog).where(AuditLog.action == action))
    return list(rows.scalars())


# ------------------------------------------------------------------ reading


@pytest.mark.parametrize("email", [ENGINEER, REVIEWER, ADMIN])
async def test_every_role_reads_the_taxonomy_rules_and_matrix(
    client: AsyncClient, email: str
) -> None:
    await login(client, email, PASSWORD)
    taxonomy = (await client.get("/risk/taxonomy")).json()
    assert (len(taxonomy["activities"]), len(taxonomy["hazards"]), len(taxonomy["controls"])) == (
        16,
        25,
        10,
    )
    hot_work = next(a for a in taxonomy["activities"] if a["code"] == "hot_work")
    assert "welding" in hot_work["synonyms"]
    fire = next(h for h in hot_work["hazards"] if h["code"] == "fire")
    assert fire["name"] == "Fire" and fire["rationale"]  # why hot work causes it

    rules = (await client.get("/risk/rules")).json()
    assert rules["total"] == 20
    fuel = await _rule(client, "R-HW-FUEL-01")
    assert fuel["hazard"] == {"code": "flammable_atmosphere", "name": "Flammable atmosphere"}
    assert (fuel["base_score"], fuel["base_level"]) == (
        fuel["base_severity"] * fuel["base_likelihood"],
        "High",
    )
    assert (await client.get(f"/risk/rules/{fuel['id']}")).json() == fuel

    matrix = (await client.get("/risk/matrix")).json()
    assert matrix["version"] == 1
    assert len(matrix["cells"]) == 25
    assert {"severity": 5, "likelihood": 5, "score": 25, "level": "Critical"} in matrix["cells"]


async def test_reading_needs_a_login(client: AsyncClient) -> None:
    for path in ("/risk/taxonomy", "/risk/rules", "/risk/matrix"):
        assert (await client.get(path)).status_code == 401


async def test_switched_off_rules_can_be_filtered(client: AsyncClient) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    rule = await _rule(client, "R-HW-WATCH-01")
    await client.patch(
        f"/risk/rules/{rule['id']}",
        headers={"X-CSRF-Token": csrf},
        json={"expected_version": 1, "is_active": False},
    )
    active = (await client.get("/risk/rules", params={"active": True})).json()
    assert active["total"] == 19
    assert "R-HW-WATCH-01" not in {r["code"] for r in active["items"]}
    assert (await client.get("/risk/rules", params={"active": False})).json()["total"] == 1


# ------------------------------------------------------------------ roles


@pytest.mark.parametrize("email", [ENGINEER, REVIEWER])
async def test_only_admins_change_rules_and_the_matrix(client: AsyncClient, email: str) -> None:
    csrf = await login(client, email, PASSWORD)
    headers = {"X-CSRF-Token": csrf}
    rule = await _rule(client, "R-HW-FUEL-01")
    matrix = (await client.get("/risk/matrix")).json()
    attempts = [
        await client.post("/risk/rules", headers=headers, json=_new_rule()),
        await client.patch(
            f"/risk/rules/{rule['id']}",
            headers=headers,
            json={"expected_version": 1, "is_active": False},
        ),
        await client.put(
            "/risk/matrix",
            headers=headers,
            json={
                "expected_version": 1,
                "severity": matrix["severity"],
                "likelihood": matrix["likelihood"],
                "bands": matrix["bands"],
            },
        ),
    ]
    assert [r.status_code for r in attempts] == [403, 403, 403]


# ------------------------------------------------------------------ creating


async def test_admin_creates_a_rule_and_it_is_audited(
    client: AsyncClient, session: AsyncSession
) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    response = await client.post("/risk/rules", headers={"X-CSRF-Token": csrf}, json=_new_rule())
    assert response.status_code == 201, response.text
    created = response.json()
    assert (created["code"], created["version"], created["is_active"]) == ("R-RAD-HW-01", 1, True)
    assert created["hazard"]["code"] == "ionising_radiation"
    assert (created["base_score"], created["base_level"]) == (8, "Medium")
    (audit,) = await _audits(session, "risk_rule.created")
    assert audit.entity_id == uuid.UUID(created["id"])
    assert audit.after is not None and audit.after["code"] == "R-RAD-HW-01"

    again = await client.post("/risk/rules", headers={"X-CSRF-Token": csrf}, json=_new_rule())
    assert again.status_code == 409


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"hazard": "gremlins"}, "unknown hazard 'gremlins'"),
        (
            {"when": {"activities_all": ["juggling"], "controls_missing_any": ["gas_test_done"]}},
            "unknown activity 'juggling'",
        ),
        (
            {"when": {"activities_all": ["hot_work"], "controls_missing_any": ["luck"]}},
            "unknown safeguard check 'luck'",
        ),
        # "Hot work -> radiation" alone is a single-activity hazard: the taxonomy's job.
        ({"when": {"activities_all": ["radiography"]}}, "needs a second activity"),
    ],
)
async def test_a_rule_is_checked_against_the_org_taxonomy(
    client: AsyncClient, change: dict[str, Any], message: str
) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    response = await client.post(
        "/risk/rules", headers={"X-CSRF-Token": csrf}, json=_new_rule(**change)
    )
    assert response.status_code == 422
    assert message in response.json()["detail"]


@pytest.mark.parametrize(
    "change",
    [
        {"code": "hot-work-1"},  # rule IDs look like R-HW-FUEL-01
        {"base_severity": 6},
        {"suggested_controls": []},
        {"org_id": str(uuid.uuid4())},  # never from input
        {"version": 7},
    ],
)
async def test_malformed_rules_are_refused(client: AsyncClient, change: dict[str, Any]) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    response = await client.post(
        "/risk/rules", headers={"X-CSRF-Token": csrf}, json=_new_rule(**change)
    )
    assert response.status_code == 422


# ------------------------------------------------------------------ editing


async def test_admin_edits_a_rule_with_a_version_and_an_audit_trail(
    client: AsyncClient, session: AsyncSession
) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    headers = {"X-CSRF-Token": csrf}
    rule = await _rule(client, "R-HW-FUEL-01")
    response = await client.patch(
        f"/risk/rules/{rule['id']}",
        headers=headers,
        json={"expected_version": 1, "base_likelihood": 4, "reason": "Two near misses this year"},
    )
    assert response.status_code == 200, response.text
    edited = response.json()
    assert (edited["version"], edited["base_likelihood"], edited["base_level"]) == (
        2,
        4,
        "Critical",
    )
    (audit,) = await _audits(session, "risk_rule.updated")
    assert audit.before == {"base_likelihood": 3, "version": 1}
    assert audit.after == {
        "base_likelihood": 4,
        "version": 2,
        "reason": "Two near misses this year",
    }

    # The same edit again changes nothing: no new version, no audit entry.
    same = await client.patch(
        f"/risk/rules/{rule['id']}",
        headers=headers,
        json={"expected_version": 2, "base_likelihood": 4},
    )
    assert same.json()["version"] == 2
    assert len(await _audits(session, "risk_rule.updated")) == 1


async def test_an_edit_from_a_stale_view_is_refused(client: AsyncClient) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    headers = {"X-CSRF-Token": csrf}
    rule = await _rule(client, "R-HW-FUEL-01")
    first = await client.patch(
        f"/risk/rules/{rule['id']}",
        headers=headers,
        json={"expected_version": 1, "base_severity": 4},
    )
    assert first.status_code == 200
    second = await client.patch(
        f"/risk/rules/{rule['id']}",
        headers=headers,
        json={"expected_version": 1, "base_severity": 3},
    )
    assert second.status_code == 409
    assert (await _rule(client, "R-HW-FUEL-01"))["base_severity"] == 4


async def test_edited_conditions_are_checked_and_the_code_never_changes(
    client: AsyncClient,
) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    headers = {"X-CSRF-Token": csrf}
    rule = await _rule(client, "R-HW-FUEL-01")
    url = f"/risk/rules/{rule['id']}"
    bad = await client.patch(
        url,
        headers=headers,
        json={
            "expected_version": 1,
            "when": {"activities_all": ["hot_work"], "activities_any": ["x"]},
        },
    )
    assert bad.status_code == 422 and "unknown activity 'x'" in bad.json()["detail"]
    rename = await client.patch(
        url, headers=headers, json={"expected_version": 1, "code": "R-X-01"}
    )
    assert rename.status_code == 422
    assert (await _rule(client, "R-HW-FUEL-01"))["version"] == 1


async def test_another_orgs_rule_is_not_found(client: AsyncClient, session: AsyncSession) -> None:
    await login(client, ADMIN, PASSWORD)
    org_a_rule = await _rule(client, "R-HW-FUEL-01")
    csrf = await login(client, ORG_B_ADMIN, PASSWORD)
    url = f"/risk/rules/{org_a_rule['id']}"
    assert (await client.get(url)).status_code == 404
    patch = await client.patch(
        url, headers={"X-CSRF-Token": csrf}, json={"expected_version": 1, "is_active": False}
    )
    assert patch.status_code == 404
    # Each org has its own copy, untouched.
    org_b_rule = await _rule(client, "R-HW-FUEL-01")
    assert org_b_rule["id"] != org_a_rule["id"] and org_b_rule["is_active"] is True
    session.expire_all()
    active = await session.execute(
        select(func.count()).select_from(RiskRule).where(RiskRule.is_active.is_(False))
    )
    assert active.scalar_one() == 0


# ------------------------------------------------------------------ matrix


async def test_admin_edits_the_matrix_bands_and_rules_follow(
    client: AsyncClient, session: AsyncSession
) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    headers = {"X-CSRF-Token": csrf}
    matrix = (await client.get("/risk/matrix")).json()
    bands = [
        {"level": "Low", "min": 1, "max": 3},
        {"level": "Medium", "min": 4, "max": 9},
        {"level": "High", "min": 10, "max": 14},
        {"level": "Critical", "min": 15, "max": 25},
    ]
    body = {
        "expected_version": 1,
        "severity": matrix["severity"],
        "likelihood": matrix["likelihood"],
        "bands": bands,
        "reason": "Align with the group standard",
    }
    response = await client.put("/risk/matrix", headers=headers, json=body)
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["version"] == 2
    assert {"severity": 5, "likelihood": 3, "score": 15, "level": "Critical"} in updated["cells"]
    assert (await _rule(client, "R-HW-FUEL-01"))["base_level"] == "Critical"  # 5 x 3
    (audit,) = await _audits(session, "risk_matrix.updated")
    assert audit.before is not None and audit.before["bands"] == matrix["bands"]
    assert audit.after is not None and audit.after["reason"] == "Align with the group standard"

    stale = await client.put("/risk/matrix", headers=headers, json=body)
    assert stale.status_code == 409


async def test_saving_an_unchanged_matrix_keeps_its_version(
    client: AsyncClient, session: AsyncSession
) -> None:
    # The editor always sends the whole matrix, so "Save" with no edit is a normal request.
    csrf = await login(client, ADMIN, PASSWORD)
    matrix = (await client.get("/risk/matrix")).json()
    response = await client.put(
        "/risk/matrix",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_version": 1,
            "severity": matrix["severity"],
            "likelihood": matrix["likelihood"],
            "bands": matrix["bands"],
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 1
    assert response.json()["cells"] == matrix["cells"]
    assert await _audits(session, "risk_matrix.updated") == []


async def test_an_oversized_matrix_is_refused_by_its_schema(client: AsyncClient) -> None:
    # Bounded at the boundary: thousands of levels are refused before any checking.
    csrf = await login(client, ADMIN, PASSWORD)
    matrix = (await client.get("/risk/matrix")).json()
    response = await client.put(
        "/risk/matrix",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_version": 1,
            "severity": matrix["severity"] * 400,
            "likelihood": matrix["likelihood"],
            "bands": matrix["bands"],
        },
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    # A list of field errors from the schema, not the checks' single message.
    assert isinstance(detail, list) and detail[0]["loc"][-1] == "severity"


async def test_bands_must_cover_every_score_once(client: AsyncClient) -> None:
    csrf = await login(client, ADMIN, PASSWORD)
    matrix = (await client.get("/risk/matrix")).json()
    gap = [
        {"level": "Low", "min": 1, "max": 4},
        {"level": "Medium", "min": 6, "max": 9},  # 5 is in no band
        {"level": "High", "min": 10, "max": 16},
        {"level": "Critical", "min": 20, "max": 25},
    ]
    response = await client.put(
        "/risk/matrix",
        headers={"X-CSRF-Token": csrf},
        json={
            "expected_version": 1,
            "severity": matrix["severity"],
            "likelihood": matrix["likelihood"],
            "bands": gap,
        },
    )
    assert response.status_code == 422
    assert "score 5 is in no band" in response.json()["detail"]
