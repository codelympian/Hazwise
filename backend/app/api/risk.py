"""Risk knowledge API (spec §7, ADR-050, ADR-055).

Every role in the org reads the taxonomy, rules and matrix. Admins create and edit
rules and edit the matrix; the taxonomy changes only through the YAML seeds.

Per-change security (backend-design:security-discipline):
- Exposes: reads to any signed-in member of the org; writes to admins only.
- Trusts nothing from the body beyond its schema: unknown keys are refused (422), so
  `code`, `version` and `org_id` can't be set; the org comes from the session; every
  code a rule names is checked against this org's taxonomy.
- Leaks nothing across orgs: another org's rule is "not found" (404), never 403.
- Each write runs in one transaction: lock the row, check the version the admin saw
  (409 if it moved on), validate, apply, bump the version, write the audit entry.
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import record_audit
from app.core.deps import get_org_context, require_roles
from app.core.roles import Role
from app.db.models import RiskMatrixConfig, RiskRule
from app.db.repositories.base import OrgContext
from app.db.repositories.risk import RiskRepository, RuleRow
from app.db.session import get_session
from app.logging_config import get_logger
from app.risk.matrix import score
from app.risk.seeds import SCALE, Matrix, Rule, RuleWhen, matrix_problems, rule_problems
from app.schemas.errors import error_responses
from app.schemas.risk import (
    ActivityOut,
    ControlOut,
    HazardOut,
    HazardRefOut,
    LinkedHazardOut,
    MatrixCellOut,
    MatrixOut,
    MatrixUpdate,
    RuleCreate,
    RuleListOut,
    RuleOut,
    RuleUpdate,
    TaxonomyOut,
)

router = APIRouter(prefix="/risk", tags=["risk"], responses=error_responses(401, 403))
log = get_logger(__name__)

_admin = require_roles(Role.ADMIN)
RULE_NOT_FOUND = "Rule not found"
NO_MATRIX = "This organization has no risk matrix"
STALE = "This changed since you opened it. Reload it and try again."
RULE_FIELDS = (
    "name",
    "hazard",
    "when",
    "base_severity",
    "base_likelihood",
    "rationale",
    "suggested_controls",
    "is_active",
)


# ------------------------------------------------------------------ helpers


def _matrix_of(row: RiskMatrixConfig) -> Matrix:
    return Matrix.model_validate(
        {
            "severity": row.severity_definitions,
            "likelihood": row.likelihood_definitions,
            "bands": row.bands,
        }
    )


def _matrix_model(row: RiskMatrixConfig | None) -> Matrix | None:
    return _matrix_of(row) if row is not None else None


async def _reread(repo: RiskRepository, rule_id: uuid.UUID) -> RuleOut:
    """The rule as stored after a commit, with its level from the org's matrix."""
    row = await repo.rule(rule_id)
    if row is None:  # deleted between our commit and this read: rules are never deleted
        raise LookupError(f"Rule {rule_id} vanished after saving")
    return _rule_out(row, _matrix_model(await repo.matrix()))


def _rule_out(row: RuleRow, matrix: Matrix | None) -> RuleOut:
    rule = row.rule
    return RuleOut(
        id=rule.id,
        code=rule.code,
        name=rule.name,
        hazard=HazardRefOut(code=row.hazard_code, name=row.hazard_name),
        when=RuleWhen.model_validate(rule.conditions),
        base_severity=rule.base_severity,
        base_likelihood=rule.base_likelihood,
        base_score=rule.base_severity * rule.base_likelihood,
        base_level=score(matrix, rule.base_severity, rule.base_likelihood).level
        if matrix
        else None,
        rationale=rule.rationale,
        suggested_controls=list(rule.suggested_controls),
        is_active=rule.is_active,
        version=rule.version,
        updated_at=rule.updated_at,
    )


def _snapshot(row: RuleRow) -> dict[str, Any]:
    """A rule's editable fields as plain data, for comparing and for the audit log."""
    rule = row.rule
    return {
        "name": rule.name,
        "hazard": row.hazard_code,
        "when": RuleWhen.model_validate(rule.conditions).model_dump(),
        "base_severity": rule.base_severity,
        "base_likelihood": rule.base_likelihood,
        "rationale": rule.rationale,
        "suggested_controls": list(rule.suggested_controls),
        "is_active": rule.is_active,
    }


async def _check_rule(repo: RiskRepository, code: str, values: dict[str, Any]) -> None:
    """The seed checks, against this org's taxonomy (422 listing every problem)."""
    try:
        rule = Rule.model_validate({"id": code, **values, "when": RuleWhen(**values["when"])})
    except ValidationError as exc:  # e.g. a field sent as null
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()),
        ) from None
    codes = await repo.codes()
    problems = rule_problems(rule, codes.activities, codes.hazards, codes.controls)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="; ".join(problems))


async def _hazard_id(repo: RiskRepository, code: str) -> uuid.UUID:
    hazard = await repo.hazard_by_code(code)
    if hazard is None:  # checked just before; only a concurrent taxonomy change gets here
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"unknown hazard '{code}'"
        )
    return hazard.id


def _matrix_out(row: RiskMatrixConfig) -> MatrixOut:
    matrix = _matrix_of(row)
    cells = [score(matrix, s, lk) for s in SCALE for lk in SCALE]
    return MatrixOut(
        severity=matrix.severity,
        likelihood=matrix.likelihood,
        bands=matrix.bands,
        cells=[MatrixCellOut(**vars(c)) for c in cells],
        version=row.version,
        updated_at=row.updated_at,
    )


# ------------------------------------------------------------------ taxonomy


@router.get("/taxonomy", response_model=TaxonomyOut)
async def get_taxonomy(
    ctx: OrgContext = Depends(get_org_context), session: AsyncSession = Depends(get_session)
) -> TaxonomyOut:
    """Activities (with the hazards each can cause, and why), hazards and safeguard checks."""
    repo = RiskRepository(session, ctx)
    links: dict[uuid.UUID, list[LinkedHazardOut]] = {}
    for link in await repo.activity_links():
        links.setdefault(link.activity_id, []).append(
            LinkedHazardOut(code=link.hazard_code, name=link.hazard_name, rationale=link.rationale)
        )
    return TaxonomyOut(
        activities=[
            ActivityOut(
                code=a.code,
                name=a.name,
                description=a.description,
                synonyms=list(a.synonyms),
                hazards=links.get(a.id, []),
            )
            for a in await repo.activities()
        ],
        hazards=[
            HazardOut(
                code=h.code, name=h.name, description=h.description, synonyms=list(h.synonyms)
            )
            for h in await repo.hazards()
        ],
        controls=[
            ControlOut(code=c.code, name=c.name, description=c.description)
            for c in await repo.controls()
        ],
    )


# ------------------------------------------------------------------ rules


@router.get("/rules", response_model=RuleListOut)
async def list_rules(
    active: bool | None = Query(None, description="Only switched-on (true) or off (false) rules"),
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> RuleListOut:
    repo = RiskRepository(session, ctx)
    matrix = _matrix_model(await repo.matrix())
    rows = await repo.rules(active=active)
    return RuleListOut(
        items=[_rule_out(r, matrix) for r in rows], total=await repo.count_rules(active=active)
    )


@router.get("/rules/{rule_id}", response_model=RuleOut, responses=error_responses(404))
async def get_rule(
    rule_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> RuleOut:
    repo = RiskRepository(session, ctx)
    row = await repo.rule(rule_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=RULE_NOT_FOUND)
    return _rule_out(row, _matrix_model(await repo.matrix()))


@router.post(
    "/rules",
    response_model=RuleOut,
    status_code=status.HTTP_201_CREATED,
    responses=error_responses(409),
)
async def create_rule(
    body: RuleCreate,
    ctx: OrgContext = Depends(_admin),
    session: AsyncSession = Depends(get_session),
) -> RuleOut:
    """Add a rule (admin). Its codes must exist in this org's taxonomy."""
    repo = RiskRepository(session, ctx)
    values = body.model_dump(exclude={"code"})
    await _check_rule(repo, body.code, values)
    if await repo.rule_code_taken(body.code):
        raise HTTPException(status.HTTP_409_CONFLICT, detail=f"Rule {body.code} already exists")
    rule = RiskRule(
        org_id=ctx.org_id,
        code=body.code,
        name=body.name,
        hazard_id=await _hazard_id(repo, body.hazard),
        conditions=body.when.model_dump(),
        base_severity=body.base_severity,
        base_likelihood=body.base_likelihood,
        rationale=body.rationale,
        suggested_controls=list(body.suggested_controls),
        is_active=body.is_active,
        version=1,
    )
    session.add(rule)
    try:
        await session.flush()
    except IntegrityError:  # the same code created at the same moment
        await session.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail=f"Rule {body.code} already exists"
        ) from None
    record_audit(
        session,
        ctx,
        action="risk_rule.created",
        entity_type="risk_rule",
        entity_id=rule.id,
        after={"code": body.code, **body.model_dump(mode="json", exclude={"code"})},
    )
    await session.commit()
    log.info("risk_rule_created", rule=body.code)
    return await _reread(repo, rule.id)


@router.patch("/rules/{rule_id}", response_model=RuleOut, responses=error_responses(404, 409))
async def update_rule(
    rule_id: uuid.UUID,
    body: RuleUpdate,
    ctx: OrgContext = Depends(_admin),
    session: AsyncSession = Depends(get_session),
) -> RuleOut:
    """Edit a rule (admin). Only the fields sent change; the code never does."""
    repo = RiskRepository(session, ctx)
    row = await repo.rule(rule_id, for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=RULE_NOT_FOUND)
    if row.rule.version != body.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=STALE)

    current = _snapshot(row)
    sent = body.model_dump(include=set(RULE_FIELDS) & body.model_fields_set)
    new = {**current, **sent}
    await _check_rule(repo, row.rule.code, new)
    changed = [name for name in RULE_FIELDS if new[name] != current[name]]
    if not changed:  # nothing actually changes: no new version, no audit entry
        # Build the answer before the rollback: a rollback expires the loaded rule.
        unchanged = _rule_out(row, _matrix_model(await repo.matrix()))
        await session.rollback()  # releases the row lock
        return unchanged

    rule = row.rule
    if "hazard" in changed:
        rule.hazard_id = await _hazard_id(repo, new["hazard"])
    for name in changed:
        if name == "when":
            rule.conditions = new["when"]
        elif name != "hazard":
            setattr(rule, name, new[name])
    before = {name: current[name] for name in changed} | {"version": rule.version}
    rule.version += 1
    after = {name: new[name] for name in changed} | {"version": rule.version}
    record_audit(
        session,
        ctx,
        action="risk_rule.updated",
        entity_type="risk_rule",
        entity_id=rule.id,
        before=before,
        after=after | ({"reason": body.reason} if body.reason else {}),
    )
    await session.commit()
    log.info("risk_rule_updated", rule=rule.code, fields=changed, version=rule.version)
    return await _reread(repo, rule_id)


# ------------------------------------------------------------------ matrix


@router.get("/matrix", response_model=MatrixOut, responses=error_responses(404))
async def get_matrix(
    ctx: OrgContext = Depends(get_org_context), session: AsyncSession = Depends(get_session)
) -> MatrixOut:
    row = await RiskRepository(session, ctx).matrix()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NO_MATRIX)
    return _matrix_out(row)


@router.put("/matrix", response_model=MatrixOut, responses=error_responses(404, 409))
async def update_matrix(
    body: MatrixUpdate,
    ctx: OrgContext = Depends(_admin),
    session: AsyncSession = Depends(get_session),
) -> MatrixOut:
    """Replace the matrix definitions and bands (admin). Every possible score must land
    in exactly one band; rules' levels follow at once."""
    row = await RiskRepository(session, ctx).matrix(for_update=True)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NO_MATRIX)
    if row.version != body.expected_version:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=STALE)
    matrix = Matrix(severity=body.severity, likelihood=body.likelihood, bands=body.bands)
    problems = matrix_problems(matrix)
    if problems:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail="; ".join(problems))

    current = {
        "severity": row.severity_definitions,
        "likelihood": row.likelihood_definitions,
        "bands": row.bands,
    }
    new = {
        "severity": [s.model_dump() for s in matrix.severity],
        "likelihood": [lk.model_dump() for lk in matrix.likelihood],
        "bands": [b.model_dump() for b in matrix.bands],
    }
    changed = [name for name in new if new[name] != current[name]]
    if not changed:  # nothing changes: no new version, no audit entry
        unchanged = _matrix_out(row)  # before the rollback, which expires the row
        await session.rollback()  # releases the row lock
        return unchanged
    row.severity_definitions = new["severity"]
    row.likelihood_definitions = new["likelihood"]
    row.bands = new["bands"]
    before = {name: current[name] for name in changed} | {"version": row.version}
    row.version += 1
    after = {name: new[name] for name in changed} | {"version": row.version}
    record_audit(
        session,
        ctx,
        action="risk_matrix.updated",
        entity_type="risk_matrix",
        entity_id=row.id,
        before=before,
        after=after | ({"reason": body.reason} if body.reason else {}),
    )
    await session.commit()
    await session.refresh(row)
    log.info("risk_matrix_updated", fields=changed, version=row.version)
    return _matrix_out(row)
