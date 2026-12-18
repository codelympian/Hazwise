"""Incident intelligence: sites, incidents, their sources, extractions and corrective
actions (ERD §2, ADR-042, migration 0005).

Child rows carry `org_id`, and composite foreign keys make Postgres enforce that
they point at a parent in the same org (the ADR-025 pattern).

`incident_extractions` keeps every extraction exactly as produced (LLM or CSV import).
Reviewers correct the `incidents` row, never an extraction, so the extraction eval
can't be inflated by corrections.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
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
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgOwnedMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.document import EMBEDDING_DIM


class IncidentType(StrEnum):
    INJURY = "injury"
    NEAR_MISS = "near_miss"
    PROPERTY_DAMAGE = "property_damage"
    ENVIRONMENTAL = "environmental"
    FIRE = "fire"
    GAS_RELEASE = "gas_release"
    OTHER = "other"


class ReviewStatus(StrEnum):
    UNREVIEWED = "unreviewed"
    VERIFIED = "verified"
    CORRECTED = "corrected"


class ExtractionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    NO_INCIDENT = "no_incident"  # valid output, but no single incident in it (ADR-082)


class ActionStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    CLOSED = "closed"


class ActionSource(StrEnum):
    EXTRACTED = "extracted"
    CSV = "csv"
    MANUAL = "manual"


def _in(values: type[StrEnum]) -> str:
    return ", ".join(f"'{v.value}'" for v in values)


def _text_array() -> Any:
    return mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"), default=list
    )


def _jsonb(empty: str) -> Any:
    default: Any = list if empty == "[]" else dict
    return mapped_column(
        JSONB, nullable=False, server_default=text(f"'{empty}'::jsonb"), default=default
    )


class Site(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    """A canonical site name per org, with admin-maintained aliases (ADR-042)."""

    __tablename__ = "sites"
    __table_args__ = (
        UniqueConstraint("org_id", "name", name="uq_sites_org_id_name"),
        UniqueConstraint("id", "org_id", name="uq_sites_id_org_id"),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    aliases: Mapped[list[str]] = _text_array()


class Incident(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("id", "org_id", name="uq_incidents_id_org_id"),
        # No ON DELETE (NO ACTION) on purpose: a site still used by incidents can't be
        # deleted; an admin merges or renames it instead.
        ForeignKeyConstraint(
            ["site_id", "org_id"],
            ["sites.id", "sites.org_id"],
            name="fk_incidents_site_same_org",
        ),
        Index("ix_incidents_site_id", "site_id"),
        Index("ix_incidents_reviewed_by", "reviewed_by"),
        # The incident ref (IR-0042) identifies an incident across its sources.
        Index(
            "uq_incidents_org_id_incident_ref",
            "org_id",
            "incident_ref",
            unique=True,
            postgresql_where=text("incident_ref IS NOT NULL"),
        ),
        Index("ix_incidents_org_id_incident_date", "org_id", "incident_date"),
        Index("ix_incidents_org_id_review_status", "org_id", "review_status"),
        # Taxonomy code overlap (`&&`) for similar incidents and finding evidence (ADR-051).
        Index("ix_incidents_activity_codes", "activity_codes", postgresql_using="gin"),
        Index("ix_incidents_hazard_codes", "hazard_codes", postgresql_using="gin"),
        CheckConstraint(
            f"incident_type IS NULL OR incident_type IN ({_in(IncidentType)})",
            name="incident_type_valid",
        ),
        CheckConstraint(
            "actual_severity IS NULL OR actual_severity BETWEEN 1 AND 5",
            name="actual_severity_range",
        ),
        CheckConstraint(
            "potential_severity IS NULL OR potential_severity BETWEEN 1 AND 5",
            name="potential_severity_range",
        ),
        CheckConstraint(f"review_status IN ({_in(ReviewStatus)})", name="review_status_valid"),
    )

    incident_ref: Mapped[str | None] = mapped_column(String(40))
    # Built from type, activity and site (never written by the model).
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    # What happened, in a sentence or two: shown in the library and embedded.
    summary: Mapped[str | None] = mapped_column(Text)
    incident_date: Mapped[date | None] = mapped_column(Date)  # never fabricated
    site: Mapped[str | None] = mapped_column(Text)  # canonical when matched, else as written
    site_id: Mapped[uuid.UUID | None] = mapped_column()
    department: Mapped[str | None] = mapped_column(Text)
    activity: Mapped[str | None] = mapped_column(Text)  # as written
    equipment: Mapped[str | None] = mapped_column(Text)
    incident_type: Mapped[str | None] = mapped_column(String(30))
    hazard_category: Mapped[str | None] = mapped_column(Text)
    actual_consequence: Mapped[str | None] = mapped_column(Text)
    potential_consequence: Mapped[str | None] = mapped_column(Text)
    actual_severity: Mapped[int | None] = mapped_column(SmallInteger)
    potential_severity: Mapped[int | None] = mapped_column(SmallInteger)
    contributing_factors: Mapped[list[str]] = _text_array()
    root_cause: Mapped[str | None] = mapped_column(Text)
    unsafe_conditions: Mapped[list[str]] = _text_array()
    unsafe_acts: Mapped[list[str]] = _text_array()
    lessons_learned: Mapped[str | None] = mapped_column(Text)
    # Filled from the taxonomy in Phase 6 (ADR-043).
    activity_codes: Mapped[list[str]] = _text_array()
    hazard_codes: Mapped[list[str]] = _text_array()
    # Semantic half of similar-incident matching (same local model as the chunks).
    summary_embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    # Where each current value came from: {field: {source, extraction_id, quote,
    # chunk_id, page, confidence}}. A reviewer's correction becomes source "reviewer".
    field_evidence: Mapped[dict[str, Any]] = _jsonb("{}")
    # What a reviewer should look at: sources that disagree, an unmatched site, ...
    review_flags: Mapped[list[dict[str, Any]]] = _jsonb("[]")
    review_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default=ReviewStatus.UNREVIEWED.value
    )
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class IncidentSource(OrgOwnedMixin, TimestampMixin, Base):
    """Incident ↔ document. One CSV holds many incidents; one incident can appear in a
    report and a CSV row."""

    __tablename__ = "incident_sources"
    __table_args__ = (
        ForeignKeyConstraint(
            ["incident_id", "org_id"],
            ["incidents.id", "incidents.org_id"],
            name="fk_incident_sources_incident_same_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["document_id", "org_id"],
            ["documents.id", "documents.org_id"],
            name="fk_incident_sources_document_same_org",
            ondelete="CASCADE",
        ),
        Index("ix_incident_sources_document_id", "document_id"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    document_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # 1-based data row in a CSV log, or a volume's section number (ADR-087). The name
    # predates volumes; renaming the column isn't worth a migration.
    csv_row: Mapped[int | None] = mapped_column(Integer)


class IncidentExtraction(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    """One extraction attempt, kept exactly as produced. Never edited."""

    __tablename__ = "incident_extractions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["document_id", "org_id"],
            ["documents.id", "documents.org_id"],
            name="fk_incident_extractions_document_same_org",
            ondelete="CASCADE",
        ),
        # No ON DELETE (NO ACTION) on purpose: extractions are the audit trail and the
        # eval's input, so an incident can't be deleted while extractions point at it.
        ForeignKeyConstraint(
            ["incident_id", "org_id"],
            ["incidents.id", "incidents.org_id"],
            name="fk_incident_extractions_incident_same_org",
        ),
        Index("ix_incident_extractions_document_created", "document_id", "created_at"),
        Index("ix_incident_extractions_incident_id", "incident_id"),
        CheckConstraint(f"status IN ({_in(ExtractionStatus)})", name="status_valid"),
        # A failed extraction produced no incident and no validated values. One that
        # found no single incident keeps its output and points at no incident.
        CheckConstraint(
            "(status = 'succeeded' AND validated_output IS NOT NULL) OR "
            "(status = 'failed' AND validated_output IS NULL AND error IS NOT NULL) OR "
            "(status = 'no_incident' AND validated_output IS NOT NULL AND incident_id IS NULL)",
            name="outcome_consistent",
        ),
        CheckConstraint("attempts BETWEEN 0 AND 2", name="attempts_range"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    incident_id: Mapped[uuid.UUID | None] = mapped_column()
    # CSV data row for a CSV import; section number for one incident of a volume (ADR-087)
    source_row: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(40), nullable=False)  # anthropic | ... | csv
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(40))
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # 0 for CSV imports
    # none_as_null: Python None is SQL NULL here, not the JSON value null, so the
    # outcome_consistent CHECK sees a failed extraction's missing output as NULL.
    raw_output: Mapped[Any | None] = mapped_column(JSONB(none_as_null=True))  # as returned
    validated_output: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True)
    )  # NEVER edited
    field_evidence: Mapped[dict[str, Any]] = _jsonb("{}")
    error: Mapped[str | None] = mapped_column(Text)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int | None] = mapped_column(Integer)


class CorrectiveAction(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "corrective_actions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["incident_id", "org_id"],
            ["incidents.id", "incidents.org_id"],
            name="fk_corrective_actions_incident_same_org",
            ondelete="CASCADE",
        ),
        Index("ix_corrective_actions_incident_id", "incident_id"),
        Index("ix_corrective_actions_document_id", "document_id"),
        Index(
            "uq_corrective_actions_org_id_action_ref",
            "org_id",
            "action_ref",
            unique=True,
            postgresql_where=text("action_ref IS NOT NULL"),
        ),
        CheckConstraint(f"status IS NULL OR status IN ({_in(ActionStatus)})", name="status_valid"),
        CheckConstraint(f"source IN ({_in(ActionSource)})", name="source_valid"),
    )

    incident_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    action_ref: Mapped[str | None] = mapped_column(String(40))  # e.g. CA-0001 from the CSV log
    description: Mapped[str] = mapped_column(Text, nullable=False)
    owner: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str | None] = mapped_column(String(20))  # unknown unless a source states it
    source: Mapped[str] = mapped_column(String(20), nullable=False)
    # Provenance only: the document it came from (kept if the document is deleted later).
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("documents.id", ondelete="SET NULL")
    )
