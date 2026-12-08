"""Incident analytics (spec §10, Phase 8, ADR-066): every number the charts show is
checked against a direct, hand-written SQL query over the same incidents, with and
without filters, and against a few values worked out by hand from the data below.
"""

import uuid
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import Incident, Organization, Site
from app.seed import seed_orgs
from tests.helpers import login

PASSWORD = get_settings().demo_password
ENGINEER = "engineer@kestrel.example"
ORG_B_ADMIN = "admin@harrow.example"
TYPES = ["injury", "near_miss", "property_damage", "environmental", "fire", "gas_release", "other"]


def _incident(org_id: uuid.UUID, ref: str, **values: Any) -> Incident:
    return Incident(org_id=org_id, incident_ref=ref, title=f"Incident {ref}", **values)


async def _data(session: AsyncSession) -> dict[str, uuid.UUID]:
    """Org A: two sites, an empty quarter, an undated incident, one without a type or an
    actual severity, a factor written three ways, a tie at the 10th factor, and two
    non-synthetic incidents. Org B: incidents that would change every number if they
    leaked into org A's charts."""
    await seed_orgs(session, PASSWORD)
    orgs = dict((await session.execute(select(Organization.slug, Organization.id))).all())
    org_a, org_b = orgs["kestrel-energy-demo"], orgs["harrow-petrochem-demo"]
    sites = (await session.execute(select(Site).where(Site.org_id == org_a))).scalars().all()
    north = next(s for s in sites if s.name.startswith("Northmoor"))
    kestrel = next(s for s in sites if s.name.startswith("Kestrel"))

    def at(site: Site) -> dict[str, Any]:
        return {"site": site.name, "site_id": site.id}

    session.add_all(
        [
            _incident(
                org_a,
                "A1",
                incident_date=date(2024, 1, 15),
                incident_type="fire",
                actual_severity=2,
                potential_severity=5,
                is_synthetic=True,
                contributing_factors=["Time pressure", "Inadequate gas testing"],
                **at(kestrel),
            ),
            _incident(
                org_a,
                "A2",
                incident_date=date(2024, 3, 31),
                incident_type="fire",
                actual_severity=3,
                potential_severity=5,
                is_synthetic=True,
                # Two spellings of one factor in one incident count once.
                contributing_factors=["time  pressure ", "TIME PRESSURE", "Poor lighting"],
                **at(north),
            ),
            # 2024-Q2 has no incidents: shown as 0.
            _incident(
                org_a,
                "A3",
                incident_date=date(2024, 8, 1),
                incident_type="injury",
                actual_severity=1,
                potential_severity=3,
                is_synthetic=True,
                contributing_factors=["Time pressure", "Procedure gap"],
                **at(kestrel),
            ),
            _incident(
                org_a,
                "A4",
                incident_date=date(2025, 1, 5),
                incident_type="near_miss",
                actual_severity=None,
                potential_severity=4,
                is_synthetic=False,
                contributing_factors=[f"Factor {c}" for c in "ABCDEFGHIJ"],
                **at(north),
            ),
            _incident(  # no date: not on the timeline; left out when a date range is set
                org_a,
                "A5",
                incident_date=None,
                incident_type=None,
                actual_severity=4,
                potential_severity=None,
                is_synthetic=True,
                contributing_factors=["Poor lighting", "  "],
                **at(kestrel),
            ),
            _incident(
                org_a,
                "A6",
                incident_date=date(2024, 10, 1),
                incident_type="injury",
                actual_severity=2,
                potential_severity=2,
                is_synthetic=False,
                contributing_factors=[],
                site=None,
                site_id=None,
            ),
            *[
                _incident(
                    org_b,
                    f"B{i}",
                    incident_date=date(2024, 2, 1),
                    incident_type="gas_release",
                    actual_severity=5,
                    potential_severity=5,
                    is_synthetic=True,
                    contributing_factors=["Time pressure", "Org B only factor"],
                )
                for i in range(3)
            ],
        ]
    )
    await session.commit()
    return {"org_a": org_a, "org_b": org_b, "north": north.id, "kestrel": kestrel.id}


# ------------------------------------------------------------------ direct SQL


def _where(params: dict[str, Any], *, dated_filter: bool = True) -> str:
    clauses = ["org_id = :org"]
    if params.get("site_id"):
        clauses.append("site_id = :site_id")
    if dated_filter and params.get("date_from"):
        clauses.append("incident_date >= :date_from")
    if dated_filter and params.get("date_to"):
        clauses.append("incident_date <= :date_to")
    return " AND ".join(clauses)


async def _expected(session: AsyncSession, org: uuid.UUID, **filters: Any) -> dict[str, Any]:
    """The same numbers, written as plain SQL, independently of the app's queries."""
    params: dict[str, Any] = {"org": org, **filters}

    async def rows(template: str, *, dated_filter: bool = True) -> list[Any]:
        # {where} is filled with fixed clauses only; every value is a bound parameter.
        sql = template.format(where=_where(filters, dated_filter=dated_filter))
        return list((await session.execute(text(sql), params)).all())

    summary = (
        await rows(
            "SELECT count(*), coalesce(bool_or(is_synthetic), false),"
            " count(*) FILTER (WHERE incident_type IS NULL),"
            " count(*) FILTER (WHERE actual_severity IS NULL),"
            " count(*) FILTER (WHERE potential_severity IS NULL)"
            " FROM incidents WHERE {where}"
        )
    )[0]
    undated = (
        await rows(
            "SELECT count(*) FROM incidents WHERE {where} AND incident_date IS NULL",
            dated_filter=False,
        )
    )[0][0]
    quarters = await rows(
        "SELECT to_char(date_trunc('quarter', incident_date), 'YYYY-\"Q\"Q'), count(*)"
        " FROM incidents WHERE {where} AND incident_date IS NOT NULL GROUP BY 1 ORDER BY 1"
    )
    counts = "SELECT {column}, count(*) FROM incidents WHERE {{where}} GROUP BY 1"
    types = dict(await rows(counts.format(column="incident_type")))
    actual = dict(await rows(counts.format(column="actual_severity")))
    potential = dict(await rows(counts.format(column="potential_severity")))
    factors = await rows(
        r"SELECT lower(regexp_replace(btrim(f), '\s+', ' ', 'g')) AS k, count(DISTINCT id)"
        " FROM incidents, unnest(contributing_factors) AS f WHERE {where} AND btrim(f) <> ''"
        " GROUP BY k ORDER BY count(DISTINCT id) DESC, k"
    )
    return {
        "total": summary[0],
        "synthetic": summary[1],
        "untyped": summary[2],
        "unrated_actual": summary[3],
        "unrated_potential": summary[4],
        "undated": undated,
        "quarters": {q: n for q, n in quarters},
        "types": types,
        "actual": actual,
        "potential": potential,
        "factors": [(k, n) for k, n in factors[:10]],
        "distinct_factors": len(factors),
    }


def _matches(data: dict[str, Any], want: dict[str, Any]) -> None:
    for key in ("total", "synthetic", "untyped", "unrated_actual", "unrated_potential", "undated"):
        assert data[key] == want[key], key
    assert data["distinct_factors"] == want["distinct_factors"]

    # Over time: the SQL's quarters, with any quarter between them shown as 0.
    shown = {q["quarter"]: q["count"] for q in data["over_time"]}
    assert {q: n for q, n in shown.items() if n} == want["quarters"]
    assert sum(shown.values()) == want["total"] - (want["undated"] if not want["dated"] else 0)
    if shown:
        labels = list(shown)
        assert labels == sorted(labels) and labels[0] == min(want["quarters"])
        assert labels[-1] == max(want["quarters"])

    # By type: every type, in the counts the SQL gives (0 when absent).
    assert {t["incident_type"]: t["count"] for t in data["by_type"]} == {
        t: want["types"].get(t, 0) for t in TYPES
    }
    assert {s["level"]: (s["actual"], s["potential"]) for s in data["by_severity"]} == {
        level: (want["actual"].get(level, 0), want["potential"].get(level, 0))
        for level in range(1, 6)
    }
    assert [(f["factor"].lower(), f["count"]) for f in data["top_factors"]] == want["factors"]


async def _analytics(client: AsyncClient, **params: Any) -> dict[str, Any]:
    response = await client.get(
        "/analytics/incidents", params={k: str(v) for k, v in params.items() if v is not None}
    )
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


# ------------------------------------------------------------------ tests


async def test_every_number_matches_a_direct_sql_query(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _data(session)
    await login(client, ENGINEER, PASSWORD)
    cases: list[dict[str, Any]] = [
        {},
        {"site_id": ids["north"]},
        {"date_from": date(2024, 1, 1), "date_to": date(2024, 12, 31)},
        {"site_id": ids["kestrel"], "date_from": date(2024, 3, 1)},
        {"date_to": date(2024, 3, 31)},
    ]
    for filters in cases:
        data = await _analytics(client, **filters)
        want = await _expected(session, ids["org_a"], **filters)
        want["dated"] = "date_from" in filters or "date_to" in filters
        _matches(data, want)


async def test_the_charts_from_the_data_worked_out_by_hand(
    client: AsyncClient, session: AsyncSession
) -> None:
    """The same checks without SQL, so a mistake shared by the app and the test query
    can't hide: these numbers come from reading the incidents in `_data`."""
    await _data(session)
    await login(client, ENGINEER, PASSWORD)
    data = await _analytics(client)

    assert data["total"] == 6 and data["undated"] == 1 and data["synthetic"] is True
    assert [(q["quarter"], q["count"]) for q in data["over_time"]] == [
        ("2024-Q1", 2),
        ("2024-Q2", 0),
        ("2024-Q3", 1),
        ("2024-Q4", 1),
        ("2025-Q1", 1),
    ]
    assert data["over_time"][1]["start"] == "2024-04-01"
    types = {t["incident_type"]: t["count"] for t in data["by_type"]}
    assert types["fire"] == 2 and types["injury"] == 2 and types["gas_release"] == 0
    assert data["untyped"] == 1
    assert data["by_severity"][1] == {"level": 2, "actual": 2, "potential": 1}
    assert data["unrated_actual"] == 1 and data["unrated_potential"] == 1

    # "Time pressure" in three spellings over three incidents (twice in A2): 3, shown as
    # its most common spelling (A1 and A3). "Poor lighting" 2. Then 12 factors with 1 each: 12
    # distinct + 2 = 14, of which the top 10 are shown, ties alphabetical. A blank
    # factor isn't one. Org B's "Time pressure" doesn't count.
    assert data["top_factors"][:2] == [
        {"factor": "Time pressure", "count": 3},
        {"factor": "Poor lighting", "count": 2},
    ]
    assert len(data["top_factors"]) == 10 and data["distinct_factors"] == 14
    assert [f["factor"] for f in data["top_factors"][2:]] == [
        "Factor A",
        "Factor B",
        "Factor C",
        "Factor D",
        "Factor E",
        "Factor F",
        "Factor G",
        "Factor H",
    ]


async def test_a_date_range_leaves_undated_incidents_out_and_says_so(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _data(session)
    await login(client, ENGINEER, PASSWORD)
    data = await _analytics(client, date_from=date(2024, 1, 1))
    assert data["total"] == 5 and data["undated"] == 1
    assert data["untyped"] == 0  # the untyped incident is the undated one


async def test_only_real_data_drops_the_synthetic_label(
    client: AsyncClient, session: AsyncSession
) -> None:
    await _data(session)
    await login(client, ENGINEER, PASSWORD)
    data = await _analytics(client, date_from=date(2024, 9, 1))  # A4 and A6: not synthetic
    assert data["total"] == 2 and data["synthetic"] is False


async def test_another_org_sees_only_its_own_incidents(
    client: AsyncClient, session: AsyncSession
) -> None:
    ids = await _data(session)
    await login(client, ORG_B_ADMIN, PASSWORD)
    data = await _analytics(client)
    _matches(data, {**await _expected(session, ids["org_b"]), "dated": False})
    assert data["total"] == 3 and data["synthetic"] is True
    # Org A's site id filters org B's incidents down to nothing, not to org A's.
    assert (await _analytics(client, site_id=ids["north"]))["total"] == 0


async def test_no_incidents_gives_empty_charts(client: AsyncClient, session: AsyncSession) -> None:
    await seed_orgs(session, PASSWORD)
    await session.commit()
    await login(client, ENGINEER, PASSWORD)
    data = await _analytics(client)
    assert data["total"] == 0 and data["synthetic"] is False
    assert data["over_time"] == [] and data["top_factors"] == []
    assert all(t["count"] == 0 for t in data["by_type"])


@pytest.mark.parametrize(
    "params",
    [{"date_from": "2025-01-01", "date_to": "2024-01-01"}, {"site_id": "not-a-uuid"}],
)
async def test_bad_filters_are_refused(
    client: AsyncClient, session: AsyncSession, params: dict[str, str]
) -> None:
    await seed_orgs(session, PASSWORD)
    await session.commit()
    await login(client, ENGINEER, PASSWORD)
    response = await client.get("/analytics/incidents", params=params)
    assert response.status_code == 422


async def test_analytics_needs_a_login(client: AsyncClient) -> None:
    assert (await client.get("/analytics/incidents")).status_code == 401
