"""One analysis run of a job assessment, in spec §7.4 order.

    claim → load the org's knowledge → detect (taxonomy hazards + interaction rules)
    → evidence per finding → one LLM call (explanations + suggestions) → save

Steps 1–4 and scoring are deterministic; the LLM step is assistive (ADR-059).

Runs are safe to deliver twice or to crash part-way (ADR-063):

- **Claim.** One UPDATE moves `queued` (or a `running` run older than the job timeout,
  whose worker died) to `running` and stamps `run_started_at`. That stamp is the run's
  token. A second delivery finds nothing to claim and does nothing.
- **No transaction is open during the LLM call.** Reads happen first, in their own
  session, which is closed before the call.
- **Save is one transaction, guarded by the token.** It applies only if the row is still
  `running` with this run's stamp, so a run that was presumed dead and taken over can't
  overwrite the newer run's findings. Old findings are replaced, not added to.
"""

import time
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.assessments.evidence import (
    EvidenceItem,
    EvidenceTarget,
    evidence_strength,
    gather_evidence,
)
from app.assessments.explain import (
    ExplainResult,
    Explanation,
    FindingBrief,
    JobBrief,
    explain_findings,
)
from app.assessments.knowledge import OrgKnowledge, load_knowledge
from app.config import get_settings
from app.core.roles import Role
from app.db.models.assessment import (
    Confidence,
    FindingEvidence,
    FindingReview,
    FindingSource,
    JobActivity,
    JobAssessment,
    RiskFinding,
    RunStatus,
)
from app.db.repositories.base import OrgContext
from app.embeddings.base import EmbeddingProvider
from app.llm.base import LLMProvider
from app.logging_config import get_logger
from app.retrieval.search import PgVectorSearcher
from app.retrieval.service import Retriever, config_from_settings
from app.risk import detector
from app.risk.matrix import RiskScore

_log = get_logger("app.assessments.pipeline")

NO_MATRIX = "This organisation has no risk matrix yet. An admin needs to set one up first."
NO_PROVIDER = "The LLM provider isn't configured, so findings keep their rule rationale."
CRASHED = "The analysis stopped with an unexpected error (job {job}). Run it again."


@dataclass(frozen=True)
class Claim:
    assessment_id: uuid.UUID
    org_id: uuid.UUID
    token: datetime  # run_started_at as this run stamped it


@dataclass
class Planned:
    """A finding before it is saved: detection output plus its evidence."""

    key: str  # F1, F2: how the LLM refers to it
    source: FindingSource
    title: str
    hazard: str
    activity_keys: tuple[str, ...]  # job_activities ids
    rationale: str
    why_flagged: dict[str, Any]
    why_text: str
    confidence: Confidence
    query: str
    score: RiskScore | None = None
    rule_code: str | None = None
    suggested_controls: list[str] = field(default_factory=list)
    evidence: list[EvidenceItem] = field(default_factory=list)


@dataclass(frozen=True)
class Prepared:
    claim: Claim
    job: JobBrief
    findings: list[Planned]
    knowledge: OrgKnowledge
    line_keys: list[str]  # job_activities id per job line (line n is index n-1)


# ------------------------------------------------------------------ claim


def stale_run(timeout_s: int) -> Any:
    """A run whose worker is presumed dead: still queued or running past the job timeout.
    NULL counts as stale, so a row can never stay stuck."""
    return and_(
        JobAssessment.run_status.in_([RunStatus.QUEUED.value, RunStatus.RUNNING.value]),
        or_(
            JobAssessment.run_started_at.is_(None),
            JobAssessment.run_started_at < func.now() - timedelta(seconds=timeout_s),
        ),
    )


async def claim_run(session: AsyncSession, assessment_id: uuid.UUID) -> Claim | None:
    timeout = get_settings().ingest_job_timeout_s
    result = await session.execute(
        update(JobAssessment)
        .where(
            JobAssessment.id == assessment_id,
            or_(JobAssessment.run_status == RunStatus.QUEUED.value, stale_run(timeout)),
        )
        .values(run_status=RunStatus.RUNNING.value, run_started_at=func.now(), run_error=None)
        .returning(JobAssessment.org_id, JobAssessment.run_started_at)
    )
    row = result.one_or_none()
    await session.commit()
    return Claim(assessment_id, row.org_id, row.run_started_at) if row else None


def _this_run(claim: Claim) -> Any:
    return and_(
        JobAssessment.id == claim.assessment_id,
        JobAssessment.org_id == claim.org_id,
        JobAssessment.run_status == RunStatus.RUNNING.value,
        JobAssessment.run_started_at == claim.token,
    )


# ------------------------------------------------------------------ plan


def _names(codes: list[str], names: Mapping[str, str]) -> str:
    return ", ".join(names.get(c, c) for c in codes)


def _rule_why(finding: detector.RuleFinding) -> str:
    details = [c.detail for p in finding.pairs for c in p.checks]
    missing = (
        [f"control not confirmed: {', '.join(finding.missing_controls)}"]
        if finding.missing_controls
        else []
    )
    return "; ".join([f"rule {finding.rule_id}", *details, *missing])


def plan_findings(
    detection: detector.Detection, knowledge: OrgKnowledge, code_of: Mapping[str, str]
) -> list[Planned]:
    """Rule findings (highest score first), then taxonomy hazards no rule covers."""
    hazards, activities = knowledge.hazard_names, knowledge.activity_names
    planned: list[Planned] = []
    for f in detection.findings:
        codes = list(dict.fromkeys(code_of[k] for k in f.activity_keys))
        planned.append(
            Planned(
                key=f"F{len(planned) + 1}",
                source=FindingSource.RULE,
                title=f.rule_name,
                hazard=f.hazard,
                activity_keys=f.activity_keys,
                rationale=f.rationale,
                why_flagged=f.why_flagged(),
                why_text=_rule_why(f),
                confidence=Confidence.MEDIUM if f.assumed else Confidence.HIGH,
                query=f"{f.rule_name}. {hazards.get(f.hazard, f.hazard)}. "
                f"{_names(codes, activities)}",
                score=f.score,
                rule_code=f.rule_id,
                suggested_controls=list(f.suggested_controls),
            )
        )
    for h in detection.inherent:
        if h.covered_by is not None:
            continue  # the rule finding already says it, with a score
        hazard, activity = hazards.get(h.hazard, h.hazard), activities.get(h.activity, h.activity)
        planned.append(
            Planned(
                key=f"F{len(planned) + 1}",
                source=FindingSource.TAXONOMY,
                title=f"{hazard}: {activity}",
                hazard=h.hazard,
                activity_keys=h.activity_keys,
                rationale=h.rationale,
                why_flagged={
                    "taxonomy": {"activity": h.activity, "hazard": h.hazard},
                    "activities": list(h.activity_keys),
                },
                why_text=f"taxonomy: {activity} can cause {hazard}",
                confidence=Confidence.MEDIUM,
                query=f"{activity}: {hazard}",
            )
        )
    return planned


async def prepare(
    session: AsyncSession, claim: Claim, embedder: EmbeddingProvider | None
) -> Prepared | None:
    """Everything before the LLM call. None when the org has no matrix."""
    knowledge = await load_knowledge(session, claim.org_id)
    if knowledge is None:
        return None
    assessment = (
        await session.execute(
            select(JobAssessment).where(
                JobAssessment.id == claim.assessment_id, JobAssessment.org_id == claim.org_id
            )
        )
    ).scalar_one()
    rows = (
        (
            await session.execute(
                select(JobActivity)
                .where(
                    JobActivity.assessment_id == claim.assessment_id,
                    JobActivity.org_id == claim.org_id,
                )
                .order_by(JobActivity.position, JobActivity.id)
            )
        )
        .scalars()
        .all()
    )
    code_by_id = {v: k for k, v in knowledge.activity_ids.items()}
    code_of = {
        str(r.id): code_by_id[r.activity_id]
        for r in rows
        if r.activity_id is not None and r.mapping_confirmed and r.activity_id in code_by_id
    }
    job_input = detector.JobInput(
        activities=[
            detector.JobActivity(str(r.id), code_of[str(r.id)], r.zone, r.start_time, r.end_time)
            for r in rows
            if str(r.id) in code_of
        ],
        controls_in_place=frozenset(assessment.controls_in_place),
        timezone=assessment.timezone,
    )
    planned = plan_findings(detector.detect(job_input, knowledge.knowledge), knowledge, code_of)

    retriever = None
    if embedder is not None:
        settings = get_settings()
        config = config_from_settings(settings)
        config = type(config)(**{**config.__dict__, "mode": "hybrid"})  # no reranker: CPU
        ctx = OrgContext(claim.org_id, assessment.created_by or uuid.UUID(int=0), Role.ENGINEER)
        searcher = PgVectorSearcher(embedder, settings.hnsw_ef_search)
        retriever = Retriever(session, ctx, searcher, None, config)
    targets = [
        EvidenceTarget(
            p.key, p.hazard, tuple(dict.fromkeys(code_of[k] for k in p.activity_keys)), p.query
        )
        for p in planned
    ]
    found = await gather_evidence(
        session,
        claim.org_id,
        targets,
        names={**knowledge.activity_names, **knowledge.hazard_names},
        embedder=embedder,
        retriever=retriever,
    )
    for p in planned:
        p.evidence = found.get(p.key, [])

    job = JobBrief(
        title=assessment.title,
        description=assessment.description,
        lines=tuple(r.raw_text for r in rows),
        existing_controls=assessment.existing_controls,
    )
    return Prepared(claim, job, planned, knowledge, [str(r.id) for r in rows])


def briefs(prepared: Prepared) -> list[FindingBrief]:
    """Only rule findings are sent with evidence (taxonomy ones keep their rationale)."""
    line_of = {key: n for n, key in enumerate(prepared.line_keys, 1)}
    return [
        FindingBrief(
            key=p.key,
            title=p.title,
            hazard=p.hazard,
            lines=tuple(sorted(line_of[k] for k in p.activity_keys if k in line_of)),
            rationale=p.rationale,
            why_flagged=p.why_text,
            evidence=tuple((f"E{i}", item) for i, item in enumerate(p.evidence, 1))
            if p.source == FindingSource.RULE
            else (),
        )
        for p in prepared.findings
    ]


# ------------------------------------------------------------------ save


def _evidence_rows(
    org_id: uuid.UUID, finding_id: uuid.UUID, items: list[EvidenceItem]
) -> list[FindingEvidence]:
    return [
        FindingEvidence(
            org_id=org_id,
            finding_id=finding_id,
            ref=f"E{i}",
            evidence_type=item.evidence_type,
            incident_id=item.incident_id,
            document_id=item.document_id,
            chunk_id=item.chunk_id,
            title=item.title[:300],
            excerpt=item.excerpt,
            page=item.page,
            score=item.score,
            explanation=item.explanation,
        )
        for i, item in enumerate(items, 1)
    ]


def finding_rows(
    prepared: Prepared, explained: ExplainResult
) -> tuple[list[RiskFinding], list[FindingEvidence]]:
    claim, knowledge = prepared.claim, prepared.knowledge
    findings: list[RiskFinding] = []
    evidence: list[FindingEvidence] = []
    for p in prepared.findings:
        explanation = explained.explanations.get(p.key) or Explanation(p.rationale, fell_back=True)
        rule = knowledge.rules.get(p.rule_code) if p.rule_code else None
        row = RiskFinding(
            id=uuid.uuid4(),
            org_id=claim.org_id,
            assessment_id=claim.assessment_id,
            source=p.source.value,
            rule_id=rule.id if rule else None,
            rule_code=rule.code if rule else None,
            rule_version=rule.version if rule else None,
            hazard_id=knowledge.hazard_ids.get(p.hazard),
            title=p.title[:300],
            description=explanation.text,
            explanation_citations=explanation.cited_refs,
            why_flagged=p.why_flagged,
            job_activity_ids=[uuid.UUID(k) for k in p.activity_keys],
            potential_consequences=knowledge.hazard_descriptions.get(p.hazard, ""),
            inherent_severity=p.score.severity if p.score else None,
            inherent_likelihood=p.score.likelihood if p.score else None,
            inherent_score=p.score.score if p.score else None,
            inherent_level=p.score.level if p.score else None,
            suggested_controls=p.suggested_controls,
            evidence_strength=evidence_strength(p.evidence),
            confidence=p.confidence.value,
            review_status=FindingReview.PENDING.value,
        )
        findings.append(row)
        evidence.extend(_evidence_rows(claim.org_id, row.id, p.evidence))
    for s in explained.suggestions:
        keys = [prepared.line_keys[n - 1] for n in s.lines]
        findings.append(
            RiskFinding(
                id=uuid.uuid4(),
                org_id=claim.org_id,
                assessment_id=claim.assessment_id,
                source=FindingSource.AI_SUGGESTED.value,
                hazard_id=knowledge.hazard_ids.get(s.hazard),
                title=s.title,
                description=s.description,
                why_flagged={
                    "ai_suggested": {
                        "prompt_version": explained.prompt_version,
                        "lines": list(s.lines),
                    },
                    "activities": keys,
                },
                job_activity_ids=[uuid.UUID(k) for k in keys],
                potential_consequences=s.consequences,
                evidence_strength="none",
                confidence=Confidence.LOW.value,
                review_status=FindingReview.PENDING.value,
            )
        )
    return findings, evidence


async def save(session: AsyncSession, prepared: Prepared, explained: ExplainResult) -> bool:
    """False when this run was taken over meanwhile: nothing is written."""
    claim = prepared.claim
    done = await session.execute(
        update(JobAssessment)
        .where(_this_run(claim))
        .values(
            run_status=RunStatus.DONE.value,
            analysed_at=func.now(),
            run_error=None,
            explanation_error=explained.error,
            llm_model=explained.model,
            prompt_version=explained.prompt_version if explained.model else None,
            llm_input_tokens=JobAssessment.llm_input_tokens + explained.input_tokens,
            llm_output_tokens=JobAssessment.llm_output_tokens + explained.output_tokens,
            llm_cost_usd=JobAssessment.llm_cost_usd + explained.cost_usd,
        )
        .returning(JobAssessment.id)
    )
    if done.scalar_one_or_none() is None:
        await session.rollback()
        return False
    await session.execute(
        delete(RiskFinding).where(
            RiskFinding.assessment_id == claim.assessment_id, RiskFinding.org_id == claim.org_id
        )
    )  # their evidence goes with them (ON DELETE CASCADE)
    findings, evidence = finding_rows(prepared, explained)
    session.add_all(findings)
    await session.flush()
    session.add_all(evidence)
    await session.commit()
    return True


async def mark_failed(
    sessionmaker: async_sessionmaker[AsyncSession], claim: Claim, reason: str
) -> None:
    async with sessionmaker() as session:
        await session.execute(
            update(JobAssessment)
            .where(_this_run(claim))
            .values(run_status=RunStatus.FAILED.value, run_error=reason[:1000])
        )
        await session.commit()


# ------------------------------------------------------------------ the run


async def run_analysis(
    sessionmaker: async_sessionmaker[AsyncSession],
    assessment_id: uuid.UUID,
    *,
    provider: LLMProvider | None,
    embedder: EmbeddingProvider | None,
    job_id: str | None = None,
) -> str:
    """Returns what happened: skipped, done, superseded or failed."""
    log = _log.bind(assessment_id=str(assessment_id), job_id=job_id)
    async with sessionmaker() as session:
        claim = await claim_run(session, assessment_id)
    if claim is None:
        log.info("analysis_skipped")
        return "skipped"
    log = log.bind(org_id=str(claim.org_id))
    started = time.perf_counter()
    try:
        async with sessionmaker() as session:
            prepared = await prepare(session, claim, embedder)
        if prepared is None:
            await mark_failed(sessionmaker, claim, NO_MATRIX)
            log.info("analysis_failed", reason="no_matrix")
            return "failed"

        if provider is None:
            explained = ExplainResult(
                explanations={
                    p.key: Explanation(p.rationale, fell_back=True) for p in prepared.findings
                },
                error=NO_PROVIDER,
            )
        else:
            explained = await explain_findings(
                provider, prepared.job, briefs(prepared), prepared.knowledge.hazard_names
            )

        async with sessionmaker() as session:
            saved = await save(session, prepared, explained)
    except Exception:
        log.exception("analysis_crashed")
        await mark_failed(sessionmaker, claim, CRASHED.format(job=job_id or "-"))
        return "failed"

    log.info(
        "analysis_done" if saved else "analysis_superseded",
        findings=len(prepared.findings),
        suggestions=len(explained.suggestions),
        explanation_error=explained.error,
        input_tokens=explained.input_tokens,
        output_tokens=explained.output_tokens,
        cost_usd=str(explained.cost_usd or Decimal(0)),
        seconds=round(time.perf_counter() - started, 2),
    )
    return "done" if saved else "superseded"
