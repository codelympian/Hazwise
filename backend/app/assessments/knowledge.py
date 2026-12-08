"""An org's risk knowledge from its own tables, in the detector's input types.

The detector (Phase 6) is a pure function of `RiskKnowledge`, tested on the YAML
seeds. Each org has its own copy that admins edit (ADR-050), so an analysis loads that
copy: active rules only, with the matrix as it is now. Ids and names come along, so
findings can point at the rule and hazard rows and show readable names.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Activity,
    ActivityHazard,
    Hazard,
    RiskMatrixConfig,
    RiskRule,
    SafetyControl,
)
from app.risk import seeds
from app.risk.detector import RiskKnowledge


@dataclass(frozen=True)
class OrgKnowledge:
    knowledge: RiskKnowledge
    activity_ids: dict[str, uuid.UUID]
    activity_names: dict[str, str]
    hazard_ids: dict[str, uuid.UUID]
    hazard_names: dict[str, str]
    hazard_descriptions: dict[str, str]  # what the hazard can do: a finding's consequences
    control_names: dict[str, str]
    rules: dict[str, RiskRule]  # by code, active only: the row a finding points at


async def load_knowledge(session: AsyncSession, org_id: uuid.UUID) -> OrgKnowledge | None:
    """None when the org has no matrix (never seeded): nothing can be scored."""
    matrix_row = (
        await session.execute(select(RiskMatrixConfig).where(RiskMatrixConfig.org_id == org_id))
    ).scalar_one_or_none()
    if matrix_row is None:
        return None

    activities = (
        (await session.execute(select(Activity).where(Activity.org_id == org_id))).scalars().all()
    )
    hazards = (await session.execute(select(Hazard).where(Hazard.org_id == org_id))).scalars().all()
    controls = (
        (await session.execute(select(SafetyControl).where(SafetyControl.org_id == org_id)))
        .scalars()
        .all()
    )
    links = (
        await session.execute(
            select(ActivityHazard.activity_id, Hazard.code, ActivityHazard.rationale)
            .join(
                Hazard,
                (Hazard.id == ActivityHazard.hazard_id) & (Hazard.org_id == ActivityHazard.org_id),
            )
            .where(ActivityHazard.org_id == org_id)
        )
    ).all()
    rules = (
        await session.execute(
            select(RiskRule, Hazard.code)
            .join(Hazard, (Hazard.id == RiskRule.hazard_id) & (Hazard.org_id == RiskRule.org_id))
            .where(RiskRule.org_id == org_id, RiskRule.is_active)
            .order_by(RiskRule.code)
        )
    ).all()

    hazards_of: dict[uuid.UUID, list[seeds.ActivityHazard]] = {}
    for activity_id, hazard_code, rationale in sorted(links, key=lambda r: (str(r[0]), r[1])):
        hazards_of.setdefault(activity_id, []).append(
            seeds.ActivityHazard(hazard=hazard_code, rationale=rationale)
        )
    # Built without re-validating: the rows were checked as seeds or by the admin API.
    seed_activities = [
        seeds.Activity.model_construct(
            code=a.code,
            name=a.name,
            description=a.description,
            synonyms=list(a.synonyms),
            hazards=hazards_of.get(a.id, []),
        )
        for a in sorted(activities, key=lambda a: a.code)
    ]
    seed_rules = [
        seeds.Rule.model_construct(
            id=rule.code,
            name=rule.name,
            when=seeds.RuleWhen.model_validate(rule.conditions),
            hazard=hazard_code,
            base_severity=rule.base_severity,
            base_likelihood=rule.base_likelihood,
            rationale=rule.rationale,
            suggested_controls=list(rule.suggested_controls),
            is_active=True,
        )
        for rule, hazard_code in rules
    ]
    matrix = seeds.Matrix.model_validate(
        {
            "severity": matrix_row.severity_definitions,
            "likelihood": matrix_row.likelihood_definitions,
            "bands": matrix_row.bands,
        }
    )
    return OrgKnowledge(
        knowledge=RiskKnowledge(activities=seed_activities, rules=seed_rules, matrix=matrix),
        activity_ids={a.code: a.id for a in activities},
        activity_names={a.code: a.name for a in activities},
        hazard_ids={h.code: h.id for h in hazards},
        hazard_names={h.code: h.name for h in hazards},
        hazard_descriptions={h.code: h.description for h in hazards},
        control_names={c.code: c.name for c in controls},
        rules={rule.code: rule for rule, _ in rules},
    )
