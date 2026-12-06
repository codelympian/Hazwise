"""Copy the risk seeds into an org: on registration and by `make seed` (ADR-050).

Safe to re-run, with a different rule per kind of data:
- **Taxonomy** (activities, hazards, safeguard checks, the activity-hazard mapping) is
  upserted: it can't be edited in the UI, so the YAML is its source and a change there
  (say, a new synonym) reaches every org on the next seed. Entries removed from the
  YAML are left in place, since rules and incidents may still name them.
- **Rules and the matrix** are inserted only if missing: admins edit them, and
  re-seeding must never undo an edit. A rule added to the YAML reaches existing orgs;
  a change to an existing rule's YAML doesn't.

The caller commits, so registration creates the org and its knowledge in one
transaction.
"""

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Activity,
    ActivityHazard,
    Hazard,
    Organization,
    RiskMatrixConfig,
    RiskRule,
    SafetyControl,
)
from app.risk.seeds import RiskSeeds, get_seeds


@dataclass(frozen=True)
class SeedSummary:
    rules_added: int
    matrix_added: bool


async def _upsert_codes(
    session: AsyncSession, model: Any, rows: list[dict[str, Any]], fields: tuple[str, ...]
) -> dict[str, uuid.UUID]:
    """Insert or update taxonomy rows by (org, code); returns code -> id."""
    insert = pg_insert(model).values(rows)
    upsert = insert.on_conflict_do_update(
        index_elements=["org_id", "code"],
        set_={**{f: insert.excluded[f] for f in fields}, "updated_at": func.now()},
    ).returning(model.code, model.id)
    return {code: id_ for code, id_ in (await session.execute(upsert)).all()}


async def seed_risk_knowledge(
    session: AsyncSession, org_id: uuid.UUID, seeds: RiskSeeds | None = None
) -> SeedSummary:
    seeds = seeds or get_seeds()

    def taxonomy_row(item: Any, *fields: str) -> dict[str, Any]:
        return {"id": uuid.uuid4(), "org_id": org_id, **{f: getattr(item, f) for f in fields}}

    activity_ids = await _upsert_codes(
        session,
        Activity,
        [taxonomy_row(a, "code", "name", "description", "synonyms") for a in seeds.activities],
        ("name", "description", "synonyms"),
    )
    hazard_ids = await _upsert_codes(
        session,
        Hazard,
        [taxonomy_row(h, "code", "name", "description", "synonyms") for h in seeds.hazards],
        ("name", "description", "synonyms"),
    )
    await _upsert_codes(
        session,
        SafetyControl,
        [taxonomy_row(c, "code", "name", "description") for c in seeds.controls],
        ("name", "description"),
    )

    mapping = pg_insert(ActivityHazard).values(
        [
            {
                "org_id": org_id,
                "activity_id": activity_ids[activity.code],
                "hazard_id": hazard_ids[link.hazard],
                "rationale": link.rationale,
            }
            for activity in seeds.activities
            for link in activity.hazards
        ]
    )
    await session.execute(
        mapping.on_conflict_do_update(
            index_elements=["activity_id", "hazard_id"],
            set_={"rationale": mapping.excluded.rationale, "updated_at": func.now()},
        )
    )

    rules = (
        pg_insert(RiskRule)
        .values(
            [
                {
                    "id": uuid.uuid4(),
                    "org_id": org_id,
                    "code": rule.id,
                    "name": rule.name,
                    "hazard_id": hazard_ids[rule.hazard],
                    "conditions": rule.when.model_dump(),
                    "base_severity": rule.base_severity,
                    "base_likelihood": rule.base_likelihood,
                    "rationale": rule.rationale,
                    "suggested_controls": list(rule.suggested_controls),
                    "is_active": rule.is_active,
                }
                for rule in seeds.rules
            ]
        )
        .on_conflict_do_nothing(index_elements=["org_id", "code"])
        .returning(RiskRule.id)
    )
    rules_added = len((await session.execute(rules)).all())

    matrix = seeds.matrix
    matrix_row = (
        pg_insert(RiskMatrixConfig)
        .values(
            id=uuid.uuid4(),
            org_id=org_id,
            severity_definitions=[s.model_dump() for s in matrix.severity],
            likelihood_definitions=[lk.model_dump() for lk in matrix.likelihood],
            bands=[b.model_dump() for b in matrix.bands],
        )
        .on_conflict_do_nothing(index_elements=["org_id"])
        .returning(RiskMatrixConfig.id)
    )
    matrix_added = (await session.execute(matrix_row)).first() is not None
    return SeedSummary(rules_added=rules_added, matrix_added=matrix_added)


async def backfill_risk_knowledge(session: AsyncSession) -> int:
    """Seed every org (`make seed`), so orgs created before Phase 6 get the knowledge
    and existing ones pick up YAML additions. Returns how many orgs gained rules."""
    org_ids = (await session.execute(select(Organization.id))).scalars().all()
    gained = 0
    for org_id in org_ids:
        summary = await seed_risk_knowledge(session, org_id)
        gained += summary.rules_added > 0
    return gained
