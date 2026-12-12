"""Pre-job risk assessments: the job, its activities, findings and their evidence
(ERD §3, migration 0007, ADR-058 to ADR-062).

Child rows carry `org_id`, and composite foreign keys make Postgres enforce that they
point at a parent in the same org (the ADR-025 pattern). Rules Postgres can check are
constraints, not only API code: the review states, the four-eyes rule (ADR-060), and
residual risk that can only be lower than inherent risk, always with a reason (§7.3).

Evidence from a document keeps a snapshot (title, excerpt, page) and the chunk id
without a foreign key: reprocessing a document replaces its chunks, and a reviewer must
still see what the analysis was based on (ADR-062).
"""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    REAL,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgOwnedMixin, TimestampMixin, UUIDPrimaryKeyMixin


class AssessmentStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    REVIEWED = "reviewed"


class RunStatus(StrEnum):
    IDLE = "idle"  # never run, or the job changed since the last run
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class MappingMethod(StrEnum):
    EXACT = "exact"
    SYNONYM = "synonym"
    LLM = "llm"
    MANUAL = "manual"


class FindingSource(StrEnum):
    RULE = "rule"
    TAXONOMY = "taxonomy"
    AI_SUGGESTED = "ai_suggested"


class EvidenceStrength(StrEnum):
    STRONG = "strong"
    SOME = "some"
    NONE = "none"


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class FindingReview(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    EDITED = "edited"
    REJECTED = "rejected"


class EvidenceType(StrEnum):
    INCIDENT = "incident"
    CHUNK = "chunk"


def _in(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def _jsonb(empty: str) -> Any:
    default: Any = list if empty == "[]" else dict
    return mapped_column(
        JSONB, nullable=False, server_default=text(f"'{empty}'::jsonb"), default=default
    )


def _user_fk() -> Any:
    return mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class JobAssessment(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "job_assessments"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_job_assessments_id_org_id"),
        Index("ix_job_assessments_org_id_created_at", "org_id", "created_at"),
        Index("ix_job_assessments_created_by", "created_by"),
        Index("ix_job_assessments_reviewer_id", "reviewer_id"),
        CheckConstraint(f"status IN ({_in(AssessmentStatus)})", name="status_valid"),
        CheckConstraint(f"run_status IN ({_in(RunStatus)})", name="run_status_valid"),
        CheckConstraint(
            "planned_start IS NULL OR planned_end IS NULL OR planned_end > planned_start",
            name="planned_window_order",
        ),
        CheckConstraint(
            "status <> 'reviewed' OR (reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL)",
            name="reviewed_has_reviewer",
        ),
        # Four eyes (ADR-060): whoever wrote the job can't sign it off.
        CheckConstraint(
            "reviewer_id IS NULL OR created_by IS NULL OR reviewer_id <> created_by",
            name="reviewer_not_creator",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint(
            "llm_input_tokens >= 0 AND llm_output_tokens >= 0 AND llm_cost_usd >= 0",
            name="llm_usage_non_negative",
        ),
    )

    # (org_id, created_at) already indexes org_id; the mixin's own index would duplicate it.
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by: Mapped[uuid.UUID | None] = _user_fk()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    site: Mapped[str | None] = mapped_column(Text)
    planned_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    planned_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # IANA zone the times were planned in, from the author's browser (ADR-070). Times are
    # stored in UTC; explanations people read show them in this zone.
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, server_default="UTC")
    existing_controls: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    # Safeguard check codes the user confirmed (ADR-048).
    controls_in_place: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"), default=list
    )
    permits: Mapped[list[dict[str, Any]]] = _jsonb("[]")  # [{type, reference}]
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=AssessmentStatus.DRAFT.value
    )
    # The analysis run (ADR-058): a worker job claims `queued` and sets the outcome.
    run_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=RunStatus.IDLE.value
    )
    run_error: Mapped[str | None] = mapped_column(Text)
    run_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    analysed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Why the explanations are missing when the LLM step failed (findings still saved).
    explanation_error: Mapped[str | None] = mapped_column(Text)
    llm_model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    reviewer_id: Mapped[uuid.UUID | None] = _user_fk()
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sign_off_note: Mapped[str | None] = mapped_column(Text)
    # Bumped on every change; a stale view gets 409 instead of overwriting.
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1"), default=1
    )
    llm_input_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    llm_output_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0"), default=0
    )
    llm_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, server_default=text("0"), default=Decimal(0)
    )


class JobActivity(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "job_activities"
    __table_args__ = (
        ForeignKeyConstraint(
            ["assessment_id", "org_id"],
            ["job_assessments.id", "job_assessments.org_id"],
            name="fk_job_activities_assessment_same_org",
            ondelete="CASCADE",
        ),
        # No ON DELETE: taxonomy activities are never deleted (seeding only upserts).
        ForeignKeyConstraint(
            ["activity_id", "org_id"],
            ["activities.id", "activities.org_id"],
            name="fk_job_activities_activity_same_org",
        ),
        Index("ix_job_activities_assessment_id", "assessment_id"),
        Index("ix_job_activities_activity_id", "activity_id"),
        CheckConstraint(
            f"mapping_method IS NULL OR mapping_method IN ({_in(MappingMethod)})",
            name="mapping_method_valid",
        ),
        CheckConstraint(
            "(activity_id IS NULL) = (mapping_method IS NULL)", name="mapping_method_with_activity"
        ),
        CheckConstraint(
            "NOT mapping_confirmed OR activity_id IS NOT NULL", name="confirmed_has_activity"
        ),
        CheckConstraint(
            "start_time IS NULL OR end_time IS NULL OR end_time > start_time",
            name="window_order",
        ),
        CheckConstraint("position >= 0", name="position_non_negative"),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    position: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # order in the job
    raw_text: Mapped[str] = mapped_column(String(300), nullable=False)  # what the user typed
    activity_id: Mapped[uuid.UUID | None] = mapped_column()  # null until mapped
    mapping_method: Mapped[str | None] = mapped_column(String(20))
    mapping_confirmed: Mapped[bool] = mapped_column(
        nullable=False, server_default=text("false"), default=False
    )
    zone: Mapped[str | None] = mapped_column(String(120))
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


class RiskFinding(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "risk_findings"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_risk_findings_id_org_id"),
        ForeignKeyConstraint(
            ["assessment_id", "org_id"],
            ["job_assessments.id", "job_assessments.org_id"],
            name="fk_risk_findings_assessment_same_org",
            ondelete="CASCADE",
        ),
        # No ON DELETE: rules and hazards are never deleted, only switched off.
        ForeignKeyConstraint(
            ["rule_id", "org_id"],
            ["risk_rules.id", "risk_rules.org_id"],
            name="fk_risk_findings_rule_same_org",
        ),
        ForeignKeyConstraint(
            ["hazard_id", "org_id"],
            ["hazards.id", "hazards.org_id"],
            name="fk_risk_findings_hazard_same_org",
        ),
        Index("ix_risk_findings_assessment_id", "assessment_id"),
        Index("ix_risk_findings_rule_id", "rule_id"),
        Index("ix_risk_findings_hazard_id", "hazard_id"),
        Index("ix_risk_findings_reviewed_by", "reviewed_by"),
        CheckConstraint(f"source IN ({_in(FindingSource)})", name="source_valid"),
        CheckConstraint(
            "(source = 'rule') = (rule_id IS NOT NULL AND rule_code IS NOT NULL"
            " AND rule_version IS NOT NULL)",
            name="rule_source_has_rule",
        ),
        CheckConstraint(
            f"evidence_strength IN ({_in(EvidenceStrength)})", name="evidence_strength_valid"
        ),
        CheckConstraint(f"confidence IN ({_in(Confidence)})", name="confidence_valid"),
        CheckConstraint(f"review_status IN ({_in(FindingReview)})", name="review_status_valid"),
        CheckConstraint(
            "(inherent_severity IS NULL) = (inherent_likelihood IS NULL)"
            " AND (inherent_severity IS NULL) = (inherent_score IS NULL)"
            " AND (inherent_severity IS NULL) = (inherent_level IS NULL)",
            name="inherent_all_or_none",
        ),
        CheckConstraint(
            "inherent_severity BETWEEN 1 AND 5 AND inherent_likelihood BETWEEN 1 AND 5",
            name="inherent_range",
        ),
        # Residual risk is set only by a reviewer, all at once, with a reason (§7.3).
        CheckConstraint(
            "(residual_severity IS NULL) = (residual_likelihood IS NULL)"
            " AND (residual_severity IS NULL) = (residual_score IS NULL)"
            " AND (residual_severity IS NULL) = (residual_level IS NULL)"
            " AND (residual_severity IS NULL) = (residual_reason IS NULL)",
            name="residual_all_or_none",
        ),
        # It can only lower the risk, and only from a scored finding.
        CheckConstraint(
            "residual_severity IS NULL OR (inherent_severity IS NOT NULL"
            " AND residual_severity BETWEEN 1 AND inherent_severity"
            " AND residual_likelihood BETWEEN 1 AND inherent_likelihood)",
            name="residual_not_above_inherent",
        ),
        # reviewed_by may later be nulled (user deleted); the time stays.
        CheckConstraint(
            "review_status = 'pending' OR reviewed_at IS NOT NULL", name="reviewed_has_time"
        ),
    )

    assessment_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    rule_id: Mapped[uuid.UUID | None] = mapped_column()
    # What fired, as it was then: rules are edited later (ADR-055).
    rule_code: Mapped[str | None] = mapped_column(String(40))
    rule_version: Mapped[int | None] = mapped_column(Integer)
    hazard_id: Mapped[uuid.UUID | None] = mapped_column()
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # The rule's rationale, then the LLM's cited explanation when it passes validation.
    description: Mapped[str] = mapped_column(Text, nullable=False)
    explanation_citations: Mapped[list[str]] = _jsonb("[]")  # evidence refs it cites
    why_flagged: Mapped[dict[str, Any]] = _jsonb("{}")  # rule + conditions met or assumed
    # The job lines involved. No FK on array elements; they're rows of the same assessment.
    job_activity_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(Uuid), nullable=False, server_default=text("'{}'::uuid[]"), default=list
    )
    potential_consequences: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    inherent_severity: Mapped[int | None] = mapped_column(SmallInteger)
    inherent_likelihood: Mapped[int | None] = mapped_column(SmallInteger)
    inherent_score: Mapped[int | None] = mapped_column(SmallInteger)
    inherent_level: Mapped[str | None] = mapped_column(String(20))
    residual_severity: Mapped[int | None] = mapped_column(SmallInteger)
    residual_likelihood: Mapped[int | None] = mapped_column(SmallInteger)
    residual_score: Mapped[int | None] = mapped_column(SmallInteger)
    residual_level: Mapped[str | None] = mapped_column(String(20))
    residual_reason: Mapped[str | None] = mapped_column(Text)
    suggested_controls: Mapped[list[str]] = _jsonb("[]")  # shown as proposed, not approved
    evidence_strength: Mapped[str] = mapped_column(String(10), nullable=False)
    confidence: Mapped[str] = mapped_column(String(10), nullable=False)
    review_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=FindingReview.PENDING.value
    )
    reviewed_by: Mapped[uuid.UUID | None] = _user_fk()
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewer_note: Mapped[str | None] = mapped_column(Text)


class FindingEvidence(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "finding_evidence"
    __table_args__ = (
        ForeignKeyConstraint(
            ["finding_id", "org_id"],
            ["risk_findings.id", "risk_findings.org_id"],
            name="fk_finding_evidence_finding_same_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["incident_id", "org_id"],
            ["incidents.id", "incidents.org_id"],
            name="fk_finding_evidence_incident_same_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["document_id", "org_id"],
            ["documents.id", "documents.org_id"],
            name="fk_finding_evidence_document_same_org",
            ondelete="CASCADE",
        ),
        Index("ix_finding_evidence_incident_id", "incident_id"),
        Index("ix_finding_evidence_document_id", "document_id"),
        UniqueConstraint("finding_id", "ref", name="uq_finding_evidence_finding_id_ref"),
        CheckConstraint(f"evidence_type IN ({_in(EvidenceType)})", name="evidence_type_valid"),
        CheckConstraint(
            "(evidence_type = 'incident' AND incident_id IS NOT NULL AND document_id IS NULL)"
            " OR (evidence_type = 'chunk' AND document_id IS NOT NULL AND incident_id IS NULL)",
            name="one_target",
        ),
    )

    finding_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    ref: Mapped[str] = mapped_column(String(10), nullable=False)  # E1, E2: what citations name
    evidence_type: Mapped[str] = mapped_column(String(10), nullable=False)
    incident_id: Mapped[uuid.UUID | None] = mapped_column()
    document_id: Mapped[uuid.UUID | None] = mapped_column()
    chunk_id: Mapped[uuid.UUID | None] = mapped_column()  # no FK: chunks are replaced (ADR-062)
    # A snapshot of what the analysis saw, so it survives a reprocess.
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    excerpt: Mapped[str] = mapped_column(Text, nullable=False)
    page: Mapped[int | None] = mapped_column(Integer)
    score: Mapped[float] = mapped_column(REAL, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)  # computed, never the LLM's
