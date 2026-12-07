"""Risk knowledge queries, always scoped to the caller's org (ADR-050).

Every query filters on `ctx.org_id` in the SQL, like `OrgScopedRepository`: a rule of
another org is never loaded, so the API answers 404 for it, as for a missing one.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Activity,
    ActivityHazard,
    Hazard,
    RiskMatrixConfig,
    RiskRule,
    SafetyControl,
)
from app.db.repositories.base import OrgContext

MAX_RULES = 500  # a hard cap on the list; orgs have tens of rules, not thousands


@dataclass(frozen=True)
class RuleRow:
    rule: RiskRule
    hazard_code: str
    hazard_name: str


@dataclass(frozen=True)
class ActivityLink:
    activity_id: uuid.UUID
    hazard_code: str
    hazard_name: str
    rationale: str


@dataclass(frozen=True)
class TaxonomyCodes:
    activities: set[str]
    hazards: set[str]
    controls: set[str]


class RiskRepository:
    def __init__(self, session: AsyncSession, ctx: OrgContext) -> None:
        self.session = session
        self.org_id = ctx.org_id

    # -------------------------------------------------------------- taxonomy

    async def activities(self) -> Sequence[Activity]:
        rows = await self.session.execute(
            select(Activity).where(Activity.org_id == self.org_id).order_by(Activity.name)
        )
        return rows.scalars().all()

    async def hazards(self) -> Sequence[Hazard]:
        rows = await self.session.execute(
            select(Hazard).where(Hazard.org_id == self.org_id).order_by(Hazard.name)
        )
        return rows.scalars().all()

    async def controls(self) -> Sequence[SafetyControl]:
        rows = await self.session.execute(
            select(SafetyControl)
            .where(SafetyControl.org_id == self.org_id)
            .order_by(SafetyControl.name)
        )
        return rows.scalars().all()

    async def activity_links(self) -> list[ActivityLink]:
        rows = await self.session.execute(
            select(ActivityHazard.activity_id, Hazard.code, Hazard.name, ActivityHazard.rationale)
            .join(
                Hazard,
                (Hazard.id == ActivityHazard.hazard_id) & (Hazard.org_id == ActivityHazard.org_id),
            )
            .where(ActivityHazard.org_id == self.org_id)
            .order_by(Hazard.name)
        )
        return [ActivityLink(*row) for row in rows]

    async def codes(self) -> TaxonomyCodes:
        async def of(model: type[Activity] | type[Hazard] | type[SafetyControl]) -> set[str]:
            rows = await self.session.execute(select(model.code).where(model.org_id == self.org_id))
            return set(rows.scalars())

        return TaxonomyCodes(await of(Activity), await of(Hazard), await of(SafetyControl))

    async def hazard_by_code(self, code: str) -> Hazard | None:
        rows = await self.session.execute(
            select(Hazard).where(Hazard.org_id == self.org_id, Hazard.code == code)
        )
        return rows.scalar_one_or_none()

    # -------------------------------------------------------------- rules

    def _rules(self) -> Select[RiskRule, str, str]:
        return (
            select(RiskRule, Hazard.code, Hazard.name)
            .join(Hazard, (Hazard.id == RiskRule.hazard_id) & (Hazard.org_id == RiskRule.org_id))
            .where(RiskRule.org_id == self.org_id)
        )

    async def rules(self, *, active: bool | None) -> list[RuleRow]:
        query = self._rules().order_by(RiskRule.code).limit(MAX_RULES)
        if active is not None:
            query = query.where(RiskRule.is_active.is_(active))
        return [RuleRow(r[0], r[1], r[2]) for r in await self.session.execute(query)]

    async def count_rules(self, *, active: bool | None) -> int:
        query = select(func.count()).select_from(RiskRule).where(RiskRule.org_id == self.org_id)
        if active is not None:
            query = query.where(RiskRule.is_active.is_(active))
        return (await self.session.execute(query)).scalar_one()

    async def rule(self, rule_id: uuid.UUID, *, for_update: bool = False) -> RuleRow | None:
        """One rule. `for_update` locks it, so a concurrent edit waits and then sees the
        new version (409) instead of overwriting this one."""
        query = self._rules().where(RiskRule.id == rule_id)
        if for_update:
            query = query.with_for_update(of=RiskRule).execution_options(populate_existing=True)
        row = (await self.session.execute(query)).one_or_none()
        return RuleRow(row[0], row[1], row[2]) if row else None

    async def rule_code_taken(self, code: str) -> bool:
        query = select(func.count()).select_from(RiskRule)
        query = query.where(RiskRule.org_id == self.org_id, RiskRule.code == code)
        return (await self.session.execute(query)).scalar_one() > 0

    # -------------------------------------------------------------- matrix

    async def matrix(self, *, for_update: bool = False) -> RiskMatrixConfig | None:
        query = select(RiskMatrixConfig).where(RiskMatrixConfig.org_id == self.org_id)
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return (await self.session.execute(query)).scalar_one_or_none()
