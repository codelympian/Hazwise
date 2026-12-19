"""Job risk assessments API (spec §7.4, ADR-058 to ADR-063).

    create → edit details → activities (mapped, confirmed) → run → submit → review → sign off

Per-change security (backend-design:security-discipline):
- Exposes: any signed-in member of the org reads its assessments; the author (or an
  admin) changes a draft; a reviewer or admin who isn't the author reviews and signs
  off (ADR-060). The rules live in `app/assessments/workflow.py`, shared with the
  permission flags the page shows.
- Trusts nothing beyond the schemas: unknown keys are refused (422), so the org,
  author, status, version, scores and review fields can't be sent. Activity and
  control codes are checked against this org's taxonomy.
- Leaks nothing across orgs: another org's assessment or finding is "not found" (404).
- Writes: lock the row, check who and what state (403/409), check the version the user
  saw (409 if it moved on), apply, bump the version, write the audit entry, commit:
  one transaction. No LLM call happens inside a transaction; queuing a run happens
  after its commit (backend-design:idempotency-and-side-effects).
"""

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic_core import to_jsonable_python
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.documents import get_queue
from app.assessments.mapping import ActivityMatcher, ActivityOption, suggest_with_llm
from app.assessments.workflow import (
    LineState,
    Refusal,
    edit_refusal,
    permissions,
    residual_problem,
    review_refusal,
    run_refusal,
    sign_off_refusal,
    submit_refusal,
)
from app.audit import record_audit
from app.core.deps import get_org_context
from app.core.rate_limit import limit_per_user
from app.db.models import Activity, RiskMatrixConfig, SafetyControl
from app.db.models.assessment import (
    AssessmentStatus,
    FindingReview,
    FindingSource,
    JobActivity,
    JobAssessment,
    MappingMethod,
    RiskFinding,
    RunStatus,
)
from app.db.repositories.assessments import AssessmentRepository
from app.db.repositories.base import OrgContext
from app.db.session import get_session
from app.llm.base import LLMConfigError
from app.llm.factory import get_llm_provider
from app.logging_config import get_logger
from app.risk.matrix import score
from app.risk.seeds import Matrix
from app.schemas.assessments import (
    ActivitiesUpdate,
    ActivityIn,
    AssessmentCreate,
    AssessmentEventOut,
    AssessmentListItemOut,
    AssessmentListOut,
    AssessmentOut,
    AssessmentUpdate,
    CodeNameOut,
    EvidenceOut,
    FindingOut,
    FindingReviewIn,
    JobActivityOut,
    PermissionsOut,
    ScoreOut,
    SignOffIn,
    UsageOut,
    VersionIn,
)
from app.schemas.errors import error_responses
from app.schemas.incidents import UserRefOut
from app.worker.queue import JobQueue

router = APIRouter(prefix="/assessments", tags=["assessments"], responses=error_responses(401, 403))
log = get_logger(__name__)

NOT_FOUND = "Assessment not found"
FINDING_NOT_FOUND = "Finding not found"
STALE = "This changed since you opened it. Reload it and try again."
QUEUE_FAILED = "The analysis couldn't be queued. Try again in a moment."
NO_LLM = "Automatic mapping isn't available right now; choose the activities by hand."
SOURCE_ORDER = {FindingSource.RULE.value: 0, FindingSource.TAXONOMY.value: 1}
DECISIONS = {
    "accept": FindingReview.ACCEPTED.value,
    "edit": FindingReview.EDITED.value,
    "reject": FindingReview.REJECTED.value,
}
DETAIL_FIELDS = (
    "title",
    "description",
    "site",
    "planned_start",
    "planned_end",
    "existing_controls",
    "controls_in_place",
    "permits",
)


# ------------------------------------------------------------------ helpers


def _refuse(refusal: Refusal | None) -> None:
    if refusal is not None:
        raise HTTPException(refusal.status, detail=refusal.detail)


def _unprocessable(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _json(value: Any) -> Any:
    return to_jsonable_python(value)


async def _load(
    repo: AssessmentRepository, assessment_id: uuid.UUID, *, lock: bool = False
) -> JobAssessment:
    assessment = await repo.one(assessment_id, for_update=lock)
    if assessment is None:  # missing, or another org's: the same answer
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=NOT_FOUND)
    return assessment


def _check_version(assessment: JobAssessment, expected: int) -> None:
    if assessment.version != expected:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=STALE)


def _line_states(lines: list[JobActivity]) -> list[LineState]:
    return [
        LineState(mapped=r.activity_id is not None, confirmed=r.mapping_confirmed) for r in lines
    ]


async def _check_controls(session: AsyncSession, ctx: OrgContext, codes: list[str]) -> None:
    if not codes:
        return
    known = set(
        (
            await session.execute(
                select(SafetyControl.code).where(SafetyControl.org_id == ctx.org_id)
            )
        ).scalars()
    )
    unknown = sorted(set(codes) - known)
    if unknown:
        raise _unprocessable(f"Unknown safeguard check: {', '.join(unknown)}")


async def _clear_analysis(session: AsyncSession, assessment: JobAssessment) -> bool:
    """The job's inputs changed: earlier findings no longer describe it."""
    if assessment.run_status == RunStatus.IDLE.value:
        return False
    await session.execute(
        delete(RiskFinding).where(
            RiskFinding.assessment_id == assessment.id, RiskFinding.org_id == assessment.org_id
        )
    )
    assessment.run_status = RunStatus.IDLE.value
    assessment.run_error = None
    assessment.analysed_at = None
    assessment.explanation_error = None
    return True


async def _matrix(session: AsyncSession, ctx: OrgContext) -> Matrix | None:
    row = (
        await session.execute(select(RiskMatrixConfig).where(RiskMatrixConfig.org_id == ctx.org_id))
    ).scalar_one_or_none()
    if row is None:
        return None
    return Matrix.model_validate(
        {
            "severity": row.severity_definitions,
            "likelihood": row.likelihood_definitions,
            "bands": row.bands,
        }
    )


def _score(
    severity: int | None, likelihood: int | None, total: int | None, level: str | None
) -> ScoreOut | None:
    if severity is None or likelihood is None or total is None or level is None:
        return None
    return ScoreOut(severity=severity, likelihood=likelihood, score=total, level=level)


def _user(user_id: uuid.UUID | None, names: dict[uuid.UUID, str]) -> UserRefOut | None:
    if user_id is None or user_id not in names:
        return None
    return UserRefOut(id=user_id, full_name=names[user_id])


async def _detail(
    repo: AssessmentRepository,
    assessment: JobAssessment,
    *,
    mapping_error: str | None = None,
) -> AssessmentOut:
    lines = list(await repo.lines(assessment.id))
    findings = list(await repo.findings(assessment.id))
    evidence = await repo.evidence(f.id for f in findings)
    history = await repo.history(assessment.id, (f.id for f in findings))
    activities, hazards = await repo.taxonomy()
    names = await repo.user_names(
        [
            assessment.created_by,
            assessment.reviewer_id,
            *(f.reviewed_by for f in findings),
            *(h.actor_id for h in history),
        ]
    )
    activity_by_id = {a.id: a for a in activities}
    hazard_by_id = {h.id: h for h in hazards}
    name_of = {a.code: a.name for a in activities}
    matcher = ActivityMatcher([_option(a) for a in activities])
    evidence_of: dict[uuid.UUID, list[EvidenceOut]] = {}
    for e in evidence:
        evidence_of.setdefault(e.finding_id, []).append(
            EvidenceOut(
                ref=e.ref,
                evidence_type=e.evidence_type,
                title=e.title,
                excerpt=e.excerpt,
                page=e.page,
                score=e.score,
                explanation=e.explanation,
                incident_id=e.incident_id,
                document_id=e.document_id,
            )
        )
    findings.sort(
        key=lambda f: (
            f.inherent_score is None,
            -(f.inherent_score or 0),
            SOURCE_ORDER.get(f.source, 2),
            f.title,
        )
    )
    pending = sum(1 for f in findings if f.review_status == FindingReview.PENDING.value)

    def line_out(r: JobActivity) -> JobActivityOut:
        mapped = activity_by_id.get(r.activity_id) if r.activity_id else None
        candidates = [] if mapped else list(matcher.match(r.raw_text).candidates)
        return JobActivityOut(
            id=r.id,
            position=r.position,
            raw_text=r.raw_text,
            activity=CodeNameOut(code=mapped.code, name=mapped.name) if mapped else None,
            mapping_method=r.mapping_method,
            mapping_confirmed=r.mapping_confirmed,
            candidates=[CodeNameOut(code=c, name=name_of.get(c, c)) for c in candidates],
            zone=r.zone,
            start_time=r.start_time,
            end_time=r.end_time,
            notes=r.notes,
        )

    def finding_out(f: RiskFinding) -> FindingOut:
        hazard = hazard_by_id.get(f.hazard_id) if f.hazard_id else None
        return FindingOut(
            id=f.id,
            source=f.source,
            rule_code=f.rule_code,
            rule_version=f.rule_version,
            title=f.title,
            description=f.description,
            citations=list(f.explanation_citations),
            why_flagged=f.why_flagged,
            hazard=CodeNameOut(code=hazard.code, name=hazard.name) if hazard else None,
            activity_ids=list(f.job_activity_ids),
            potential_consequences=f.potential_consequences,
            inherent=_score(
                f.inherent_severity, f.inherent_likelihood, f.inherent_score, f.inherent_level
            ),
            residual=_score(
                f.residual_severity, f.residual_likelihood, f.residual_score, f.residual_level
            ),
            residual_reason=f.residual_reason,
            suggested_controls=list(f.suggested_controls),
            evidence_strength=f.evidence_strength,
            confidence=f.confidence,
            review_status=f.review_status,
            reviewed_by=_user(f.reviewed_by, names),
            reviewed_at=f.reviewed_at,
            reviewer_note=f.reviewer_note,
            evidence=evidence_of.get(f.id, []),
        )

    return AssessmentOut(
        id=assessment.id,
        title=assessment.title,
        description=assessment.description,
        site=assessment.site,
        planned_start=assessment.planned_start,
        planned_end=assessment.planned_end,
        timezone=assessment.timezone,
        existing_controls=assessment.existing_controls,
        controls_in_place=list(assessment.controls_in_place),
        permits=assessment.permits,
        status=assessment.status,
        run_status=assessment.run_status,
        run_error=assessment.run_error,
        run_started_at=assessment.run_started_at,
        analysed_at=assessment.analysed_at,
        explanation_error=assessment.explanation_error,
        # The model and prompt are technical details, like the usage below (ADR-090).
        llm_model=assessment.llm_model if repo.ctx.technical_details else None,
        prompt_version=assessment.prompt_version if repo.ctx.technical_details else None,
        created_by=_user(assessment.created_by, names),
        created_at=assessment.created_at,
        updated_at=assessment.updated_at,
        reviewer=_user(assessment.reviewer_id, names),
        reviewed_at=assessment.reviewed_at,
        sign_off_note=assessment.sign_off_note,
        version=assessment.version,
        usage=UsageOut(
            input_tokens=assessment.llm_input_tokens,
            output_tokens=assessment.llm_output_tokens,
            cost_usd=assessment.llm_cost_usd,
        )
        if repo.ctx.technical_details
        else None,
        activities=[line_out(r) for r in lines],
        findings=[finding_out(f) for f in findings],
        pending_count=pending,
        permissions=PermissionsOut(
            **permissions(assessment, repo.ctx, _line_states(lines), pending=pending)
        ),
        mapping_error=mapping_error,
        history=[
            AssessmentEventOut(
                action=h.action,
                actor=_user(h.actor_id, names),
                finding_id=h.entity_id if h.entity_type == "risk_finding" else None,
                changes=h.after or {},
                created_at=h.created_at,
            )
            for h in history
        ],
    )


async def _reread(repo: AssessmentRepository, assessment_id: uuid.UUID, **kw: Any) -> AssessmentOut:
    repo.session.expire_all()
    return await _detail(repo, await _load(repo, assessment_id), **kw)


# ------------------------------------------------------------------ read


@router.get("", response_model=AssessmentListOut)
async def list_assessments(
    status_: Annotated[AssessmentStatus | None, Query(alias="status")] = None,
    mine: bool = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentListOut:
    """Assessment history, newest first."""
    repo = AssessmentRepository(session, ctx)
    rows, total = await repo.page(
        status=status_.value if status_ else None, mine=mine, limit=limit, offset=offset
    )
    matrix = await _matrix(session, ctx)
    names = await repo.user_names(
        [i for r in rows for i in (r.assessment.created_by, r.assessment.reviewer_id)]
    )

    def level(top: int | None) -> Any:
        if top is None or matrix is None:
            return None
        return next((b.level for b in matrix.bands if b.min <= top <= b.max), None)

    return AssessmentListOut(
        items=[
            AssessmentListItemOut(
                id=r.assessment.id,
                title=r.assessment.title,
                site=r.assessment.site,
                status=r.assessment.status,
                run_status=r.assessment.run_status,
                created_by=_user(r.assessment.created_by, names),
                created_at=r.assessment.created_at,
                analysed_at=r.assessment.analysed_at,
                reviewer=_user(r.assessment.reviewer_id, names),
                reviewed_at=r.assessment.reviewed_at,
                finding_count=r.finding_count,
                pending_count=r.pending_count,
                highest_level=level(r.top_score),
            )
            for r in rows
        ],
        total=total,
    )


@router.get("/{assessment_id}", response_model=AssessmentOut, responses=error_responses(404))
async def get_assessment(
    assessment_id: uuid.UUID,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """The assessment with its lines, findings (highest risk first) and evidence. The
    page polls this while a run is queued or running."""
    repo = AssessmentRepository(session, ctx)
    return await _detail(repo, await _load(repo, assessment_id))


# ------------------------------------------------------------------ draft


@router.post("", response_model=AssessmentOut, status_code=status.HTTP_201_CREATED)
async def create_assessment(
    body: AssessmentCreate,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Start a draft. Any member of the org can; they become its author."""
    await _check_controls(session, ctx, body.controls_in_place)
    values = body.model_dump(mode="json")
    assessment = JobAssessment(
        org_id=ctx.org_id,
        created_by=ctx.user_id,
        **{**body.model_dump(), "permits": values["permits"]},
    )
    session.add(assessment)
    await session.flush()
    record_audit(
        session,
        ctx,
        action="assessment.created",
        entity_type="job_assessment",
        entity_id=assessment.id,
        after=values,
    )
    await session.commit()
    log.info("assessment_created", assessment_id=str(assessment.id))
    repo = AssessmentRepository(session, ctx)
    return await _reread(repo, assessment.id)


@router.patch("/{assessment_id}", response_model=AssessmentOut, responses=error_responses(404, 409))
async def update_assessment(
    assessment_id: uuid.UUID,
    body: AssessmentUpdate,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Edit a draft's details. Only the fields sent change. Changing the safeguard checks
    changes what the rules see, so earlier findings are cleared."""
    repo = AssessmentRepository(session, ctx)
    assessment = await _load(repo, assessment_id, lock=True)
    _refuse(edit_refusal(assessment, ctx))
    _check_version(assessment, body.expected_version)

    sent = body.model_dump(include=set(DETAIL_FIELDS) & body.model_fields_set)
    if "title" in sent and sent["title"] is None:
        raise _unprocessable("The title can't be empty")
    for name in ("description", "existing_controls", "controls_in_place", "permits"):
        if name in sent and sent[name] is None:
            sent[name] = [] if name in ("controls_in_place", "permits") else ""
    if "controls_in_place" in sent:
        await _check_controls(session, ctx, sent["controls_in_place"])
    start = sent.get("planned_start", assessment.planned_start)
    end = sent.get("planned_end", assessment.planned_end)
    if start is not None and end is not None and end <= start:
        raise _unprocessable("The job must end after it starts")

    current = {name: _json(getattr(assessment, name)) for name in DETAIL_FIELDS}
    new = {**current, **_json(sent)}
    changed = [name for name in DETAIL_FIELDS if new[name] != current[name]]
    if not changed:  # nothing changes: no new version, no audit entry
        unchanged = await _detail(repo, assessment)
        await session.rollback()
        return unchanged

    for name in changed:
        setattr(assessment, name, sent[name])
    cleared = "controls_in_place" in changed and await _clear_analysis(session, assessment)
    before = {name: current[name] for name in changed} | {"version": assessment.version}
    assessment.version += 1
    after = {name: new[name] for name in changed} | {"version": assessment.version}
    record_audit(
        session,
        ctx,
        action="assessment.updated",
        entity_type="job_assessment",
        entity_id=assessment.id,
        before=before,
        after=after | ({"findings_cleared": True} if cleared else {}),
    )
    await session.commit()
    log.info("assessment_updated", assessment_id=str(assessment_id), fields=changed)
    return await _reread(repo, assessment_id)


# ------------------------------------------------------------------ activities


def _option(activity: Activity) -> ActivityOption:
    return ActivityOption(
        activity.code, activity.name, activity.description, tuple(activity.synonyms)
    )


Resolved = tuple[uuid.UUID | None, str | None, bool]  # activity id, method, confirmed


def _resolve(
    lines: list[ActivityIn],
    previous: list[JobActivity],
    activities: list[Activity],
) -> tuple[list[Resolved | None], list[int]]:
    """Each line's mapping without the LLM; None + an index in the second list for the
    lines the LLM should try. Auto-mapping runs once per distinct line text."""
    by_code = {a.code: a for a in activities}
    matcher = ActivityMatcher([_option(a) for a in activities])
    earlier: dict[str, list[JobActivity]] = {}
    for row in previous:
        earlier.setdefault(row.raw_text, []).append(row)

    resolved: list[Resolved | None] = []
    ask_llm: list[int] = []
    for index, line in enumerate(lines):
        before = earlier[line.raw_text].pop(0) if earlier.get(line.raw_text) else None
        if line.activity_code is not None:
            activity = by_code.get(line.activity_code)
            if activity is None:
                raise _unprocessable(f"Line {index + 1}: unknown activity '{line.activity_code}'")
            if before is not None and before.activity_id == activity.id:
                method = before.mapping_method
            else:
                auto = matcher.match(line.raw_text)
                method = auto.method if auto.code == activity.code else MappingMethod.MANUAL.value
            resolved.append((activity.id, method, line.confirmed))
        elif before is not None:  # same text as before, no code now: cleared or unmappable
            resolved.append((None, None, False))
        else:
            auto = matcher.match(line.raw_text)
            if auto.code is not None:
                resolved.append((by_code[auto.code].id, auto.method, False))
            elif auto.candidates:  # names two activities: the user splits or picks
                resolved.append((None, None, False))
            else:
                resolved.append(None)
                ask_llm.append(index)
    return resolved, ask_llm


def _same_lines(
    previous: list[JobActivity], lines: list[ActivityIn], resolved: list[Resolved]
) -> bool:
    def key_old(r: JobActivity) -> tuple[Any, ...]:
        return (
            r.raw_text,
            r.activity_id,
            r.mapping_confirmed,
            r.zone,
            r.start_time,
            r.end_time,
            r.notes,
        )

    def key_new(line: ActivityIn, res: Resolved) -> tuple[Any, ...]:
        return (
            line.raw_text,
            res[0],
            res[2],
            line.zone,
            line.start_time,
            line.end_time,
            line.notes,
        )

    return [key_old(r) for r in previous] == [
        key_new(li, r) for li, r in zip(lines, resolved, strict=True)
    ]


@router.put(
    "/{assessment_id}/activities", response_model=AssessmentOut, responses=error_responses(404, 409)
)
async def replace_activities(
    assessment_id: uuid.UUID,
    body: ActivitiesUpdate,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Set the job's activity lines. New lines are mapped to the taxonomy (exact name,
    synonyms, then one fast LLM call for the rest); every mapping starts unconfirmed.
    Changing the lines clears earlier findings."""
    repo = AssessmentRepository(session, ctx)

    # 1. Read and resolve without holding a lock.
    assessment = await _load(repo, assessment_id)
    _refuse(edit_refusal(assessment, ctx))
    _check_version(assessment, body.expected_version)
    activities = list((await repo.taxonomy())[0])
    resolved, ask_llm = _resolve(body.activities, list(await repo.lines(assessment_id)), activities)
    # Plain copies: the rollback below expires every loaded row.
    options = [_option(a) for a in activities]
    id_of = {a.code: a.id for a in activities}
    code_of = {a.id: a.code for a in activities}
    await session.rollback()  # no transaction stays open during the LLM call

    # 2. The LLM fallback, outside any transaction.
    mapping_error: str | None = None
    usage = (0, 0, Decimal(0))
    if ask_llm:
        try:
            provider = get_llm_provider()
        except LLMConfigError:
            provider = None
        if provider is None:
            mapping_error = NO_LLM
            suggested: list[str | None] = [None] * len(ask_llm)
        else:
            result = await suggest_with_llm(
                provider,
                [body.activities[i].raw_text for i in ask_llm],
                options,
            )
            suggested = result.codes
            mapping_error = NO_LLM if result.error else None
            usage = (result.input_tokens, result.output_tokens, result.cost_usd)
        for index, code in zip(ask_llm, suggested, strict=True):
            resolved[index] = (
                (id_of[code], MappingMethod.LLM.value, False) if code else (None, None, False)
            )
    final: list[Resolved] = [r for r in resolved if r is not None]

    # 3. Lock, count the mapping call's usage, check nothing moved meanwhile, write.
    assessment = await _load(repo, assessment_id, lock=True)
    assessment.llm_input_tokens += usage[0]
    assessment.llm_output_tokens += usage[1]
    assessment.llm_cost_usd += usage[2]
    refusal = edit_refusal(assessment, ctx)
    stale = assessment.version != body.expected_version
    if refusal is not None or stale:
        # The model was called, so its cost counts even on a refusal. (The commit
        # expires the row: decide before it, don't read the row after it.)
        await session.commit()
        _refuse(refusal)
        raise HTTPException(status.HTTP_409_CONFLICT, detail=STALE)
    previous = list(await repo.lines(assessment_id))
    if _same_lines(previous, body.activities, final):
        await session.commit()  # only the mapping call's usage, if any
        return await _reread(repo, assessment_id, mapping_error=mapping_error)

    await session.execute(
        delete(JobActivity).where(
            JobActivity.assessment_id == assessment_id, JobActivity.org_id == ctx.org_id
        )
    )
    cleared = await _clear_analysis(session, assessment)
    session.add_all(
        JobActivity(
            org_id=ctx.org_id,
            assessment_id=assessment_id,
            position=index,
            raw_text=line.raw_text,
            activity_id=activity_id,
            mapping_method=method,
            mapping_confirmed=confirmed,
            zone=line.zone or None,
            start_time=line.start_time,
            end_time=line.end_time,
            notes=line.notes,
        )
        for index, (line, (activity_id, method, confirmed)) in enumerate(
            zip(body.activities, final, strict=True)
        )
    )
    before_version = assessment.version
    assessment.version += 1
    record_audit(
        session,
        ctx,
        action="assessment.activities_updated",
        entity_type="job_assessment",
        entity_id=assessment.id,
        before={"lines": len(previous), "version": before_version},
        after={
            "lines": [
                {
                    "text": line.raw_text,
                    "activity": code_of.get(activity_id) if activity_id else None,
                    "method": method,
                    "confirmed": confirmed,
                }
                for line, (activity_id, method, confirmed) in zip(
                    body.activities, final, strict=True
                )
            ],
            "version": assessment.version,
        }
        | ({"findings_cleared": True} if cleared else {}),
    )
    await session.commit()
    log.info(
        "assessment_activities_updated",
        assessment_id=str(assessment_id),
        lines=len(final),
        llm_lines=len(ask_llm),
    )
    return await _reread(repo, assessment_id, mapping_error=mapping_error)


# ------------------------------------------------------------------ run and submit


@router.post(
    "/{assessment_id}/run",
    response_model=AssessmentOut,
    status_code=status.HTTP_202_ACCEPTED,
    responses=error_responses(404, 409, 429),
    dependencies=[Depends(limit_per_user("analysis-user", "rate_limit_analysis_user"))],
)
async def run_assessment(
    assessment_id: uuid.UUID,
    body: VersionIn,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
    queue: JobQueue = Depends(get_queue),
) -> AssessmentOut:
    """Queue an analysis (ADR-058). Poll the assessment until its run is done or failed.
    A second click while one is queued or running gets 409, never a second run."""
    repo = AssessmentRepository(session, ctx)
    assessment = await _load(repo, assessment_id, lock=True)
    _refuse(run_refusal(assessment, ctx, _line_states(list(await repo.lines(assessment_id)))))
    _check_version(assessment, body.expected_version)

    queued_at = datetime.now(UTC)
    assessment.run_status = RunStatus.QUEUED.value
    assessment.run_started_at = queued_at  # the run's token until a worker claims it
    assessment.run_error = None
    assessment.version += 1
    record_audit(
        session,
        ctx,
        action="assessment.run_requested",
        entity_type="job_assessment",
        entity_id=assessment.id,
        after={"version": assessment.version},
    )
    await session.commit()

    try:  # after the commit: the worker must find the run queued
        await queue.enqueue_analysis(assessment_id)
    except Exception:
        log.exception("assessment_enqueue_failed", assessment_id=str(assessment_id))
        await session.execute(
            update(JobAssessment)
            .where(
                JobAssessment.id == assessment_id,
                JobAssessment.org_id == ctx.org_id,
                JobAssessment.run_status == RunStatus.QUEUED.value,
                JobAssessment.run_started_at == queued_at,
            )
            .values(run_status=RunStatus.FAILED.value, run_error=QUEUE_FAILED)
        )
        await session.commit()
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail=QUEUE_FAILED) from None
    log.info("assessment_run_queued", assessment_id=str(assessment_id))
    return await _reread(repo, assessment_id)


@router.post(
    "/{assessment_id}/submit", response_model=AssessmentOut, responses=error_responses(404, 409)
)
async def submit_assessment(
    assessment_id: uuid.UUID,
    body: VersionIn,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Send the analysed draft for review. It can't change after this."""
    repo = AssessmentRepository(session, ctx)
    assessment = await _load(repo, assessment_id, lock=True)
    _refuse(submit_refusal(assessment, ctx))
    _check_version(assessment, body.expected_version)
    assessment.status = AssessmentStatus.IN_REVIEW.value
    assessment.version += 1
    record_audit(
        session,
        ctx,
        action="assessment.submitted",
        entity_type="job_assessment",
        entity_id=assessment.id,
        before={"status": AssessmentStatus.DRAFT.value},
        after={"status": assessment.status, "version": assessment.version},
    )
    await session.commit()
    log.info("assessment_submitted", assessment_id=str(assessment_id))
    return await _reread(repo, assessment_id)


# ------------------------------------------------------------------ review


def _finding_snapshot(f: RiskFinding) -> dict[str, Any]:
    return {
        "review_status": f.review_status,
        "title": f.title,
        "description": f.description,
        "suggested_controls": list(f.suggested_controls),
        "residual_severity": f.residual_severity,
        "residual_likelihood": f.residual_likelihood,
        "residual_reason": f.residual_reason,
        "reviewer_note": f.reviewer_note,
    }


@router.patch(
    "/{assessment_id}/findings/{finding_id}",
    response_model=AssessmentOut,
    responses=error_responses(404, 409),
)
async def review_finding(
    assessment_id: uuid.UUID,
    finding_id: uuid.UUID,
    body: FindingReviewIn,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Accept, edit or reject one finding (a reviewer or admin who isn't the author). A
    decision can be changed until sign-off. Residual risk: both values and a reason,
    never above the inherent risk (§7.3)."""
    repo = AssessmentRepository(session, ctx)
    assessment = await _load(repo, assessment_id, lock=True)
    _refuse(review_refusal(assessment, ctx))
    _check_version(assessment, body.expected_version)
    finding = await repo.finding(assessment_id, finding_id)
    if finding is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=FINDING_NOT_FOUND)

    before = _finding_snapshot(finding)
    sent = body.model_fields_set
    if sent & {"residual_severity", "residual_likelihood", "residual_reason"}:
        if body.residual_severity is None or body.residual_likelihood is None:
            raise _unprocessable("Set both residual severity and likelihood.")
        inherent = (
            (finding.inherent_severity, finding.inherent_likelihood)
            if finding.inherent_severity is not None and finding.inherent_likelihood is not None
            else None
        )
        problem = residual_problem(
            inherent, body.residual_severity, body.residual_likelihood, body.residual_reason
        )
        if problem:
            raise _unprocessable(problem)
        matrix = await _matrix(session, ctx)
        if matrix is None:
            raise _unprocessable("This organisation has no risk matrix.")
        residual = score(matrix, body.residual_severity, body.residual_likelihood)
        finding.residual_severity = residual.severity
        finding.residual_likelihood = residual.likelihood
        finding.residual_score = residual.score
        finding.residual_level = residual.level
        finding.residual_reason = (body.residual_reason or "").strip()
    if body.title is not None:
        finding.title = body.title
    if body.description is not None:
        finding.description = body.description
    if body.suggested_controls is not None:
        finding.suggested_controls = list(body.suggested_controls)
    finding.review_status = DECISIONS[body.decision]
    finding.reviewed_by = ctx.user_id
    finding.reviewed_at = datetime.now(UTC)
    finding.reviewer_note = (body.note or "").strip() or None

    after = _finding_snapshot(finding)
    assessment.version += 1
    record_audit(
        session,
        ctx,
        action="assessment.finding_reviewed",
        entity_type="risk_finding",
        entity_id=finding.id,
        before={k: v for k, v in before.items() if after[k] != v},
        after={k: v for k, v in after.items() if before[k] != v}
        | {"decision": body.decision, "assessment_id": str(assessment_id)},
    )
    await session.commit()
    log.info(
        "assessment_finding_reviewed",
        assessment_id=str(assessment_id),
        finding_id=str(finding_id),
        decision=body.decision,
    )
    return await _reread(repo, assessment_id)


@router.post(
    "/{assessment_id}/sign-off", response_model=AssessmentOut, responses=error_responses(404, 409)
)
async def sign_off_assessment(
    assessment_id: uuid.UUID,
    body: SignOffIn,
    ctx: OrgContext = Depends(get_org_context),
    session: AsyncSession = Depends(get_session),
) -> AssessmentOut:
    """Sign the assessment off once every finding has a decision (four eyes, ADR-060)."""
    repo = AssessmentRepository(session, ctx)
    assessment = await _load(repo, assessment_id, lock=True)
    _refuse(sign_off_refusal(assessment, ctx, pending=await repo.pending_count(assessment_id)))
    _check_version(assessment, body.expected_version)
    assessment.status = AssessmentStatus.REVIEWED.value
    assessment.reviewer_id = ctx.user_id
    assessment.reviewed_at = datetime.now(UTC)
    assessment.sign_off_note = (body.note or "").strip() or None
    assessment.version += 1
    record_audit(
        session,
        ctx,
        action="assessment.signed_off",
        entity_type="job_assessment",
        entity_id=assessment.id,
        before={"status": AssessmentStatus.IN_REVIEW.value},
        after={
            "status": assessment.status,
            "note": assessment.sign_off_note,
            "version": assessment.version,
        },
    )
    await session.commit()
    log.info("assessment_signed_off", assessment_id=str(assessment_id))
    return await _reread(repo, assessment_id)
