"""Risk knowledge: taxonomy, safeguard checks, rules and the matrix (ERD §3, migration 0006).

Every table is per org, copied from the YAML seeds (`app/risk/seed/`) when an org is
created, so an admin's edit in one org never changes another (ADR-050). Child rows use
composite foreign keys so Postgres enforces same-org references (the ADR-025 pattern).

Rule conditions name activities and safeguard checks by *code*, as JSONB data that
mirrors the YAML. Postgres can't enforce a foreign key inside JSON, so the API checks
codes against the taxonomy; codes can't be renamed in the UI, which keeps them stable.
"""

import uuid
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, OrgOwnedMixin, TimestampMixin, UUIDPrimaryKeyMixin

CODE_LENGTH = 60


def _text_array() -> Any:
    return mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]"), default=list
    )


class Activity(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "activities"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_activities_org_id_code"),
        UniqueConstraint("id", "org_id", name="uq_activities_id_org_id"),
    )

    code: Mapped[str] = mapped_column(String(CODE_LENGTH), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    synonyms: Mapped[list[str]] = _text_array()


class Hazard(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "hazards"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_hazards_org_id_code"),
        UniqueConstraint("id", "org_id", name="uq_hazards_id_org_id"),
    )

    code: Mapped[str] = mapped_column(String(CODE_LENGTH), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    synonyms: Mapped[list[str]] = _text_array()


class ActivityHazard(OrgOwnedMixin, TimestampMixin, Base):
    """An activity can cause a hazard, and why (spec §7.1). Single-activity findings."""

    __tablename__ = "activity_hazards"
    __table_args__ = (
        ForeignKeyConstraint(
            ["activity_id", "org_id"],
            ["activities.id", "activities.org_id"],
            name="fk_activity_hazards_activity_same_org",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["hazard_id", "org_id"],
            ["hazards.id", "hazards.org_id"],
            name="fk_activity_hazards_hazard_same_org",
            ondelete="CASCADE",
        ),
        Index("ix_activity_hazards_hazard_id", "hazard_id"),
    )

    activity_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    hazard_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)


class SafetyControl(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    """A safeguard check a job can confirm, e.g. "isolation verified" (ADR-048)."""

    __tablename__ = "safety_controls"
    __table_args__ = (UniqueConstraint("org_id", "code", name="uq_safety_controls_org_id_code"),)

    code: Mapped[str] = mapped_column(String(CODE_LENGTH), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)


class RiskRule(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    __tablename__ = "risk_rules"
    __table_args__ = (
        UniqueConstraint("org_id", "code", name="uq_risk_rules_org_id_code"),
        UniqueConstraint("id", "org_id", name="uq_risk_rules_id_org_id"),
        # No ON DELETE: a hazard that rules still use can't be removed.
        ForeignKeyConstraint(
            ["hazard_id", "org_id"],
            ["hazards.id", "hazards.org_id"],
            name="fk_risk_rules_hazard_same_org",
        ),
        Index("ix_risk_rules_hazard_id", "hazard_id"),
        CheckConstraint("base_severity BETWEEN 1 AND 5", name="base_severity_range"),
        CheckConstraint("base_likelihood BETWEEN 1 AND 5", name="base_likelihood_range"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    hazard_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    # {activities_all, activities_any, any_other_activity, controls_missing_any,
    #  conditions: {same_zone, time_overlap}}: the YAML `when`, by code.
    conditions: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    base_severity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    base_likelihood: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    suggested_controls: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb"), default=list
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true"), default=True
    )
    # Bumped on every edit; findings record the version that fired (Phase 7).
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1"), default=1
    )


class RiskMatrixConfig(UUIDPrimaryKeyMixin, OrgOwnedMixin, TimestampMixin, Base):
    """One 5x5 matrix per org (spec §7.3)."""

    __tablename__ = "risk_matrix_config"
    __table_args__ = (
        UniqueConstraint("org_id", name="uq_risk_matrix_config_org_id"),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    # The unique constraint already indexes org_id; the mixin's extra index would duplicate it.
    org_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    severity_definitions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    likelihood_definitions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    bands: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("1"), default=1
    )
