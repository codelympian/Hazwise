"""Risk knowledge API shapes (spec §7, ADR-050, ADR-055).

Requests reuse the seed models (`RuleWhen`, `SeverityLevel`, `Band`, ...), so a rule an
admin edits passes the same checks as one in the YAML. Every request model forbids
unknown keys: `code`, `version` and `org_id` can't be sent, so they can't be changed.
"""

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.risk.seeds import (
    Band,
    Code,
    LikelihoodLevel,
    RiskLevel,
    RuleId,
    RuleWhen,
    Scale,
    SeverityLevel,
    Text,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Control = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Controls = Annotated[list[Control], Field(min_length=1, max_length=20)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None


# ------------------------------------------------------------------ taxonomy


class LinkedHazardOut(BaseModel):
    code: str
    name: str
    rationale: str  # why the activity can cause it


class ActivityOut(BaseModel):
    code: str
    name: str
    description: str
    synonyms: list[str]
    hazards: list[LinkedHazardOut]


class HazardOut(BaseModel):
    code: str
    name: str
    description: str
    synonyms: list[str]


class ControlOut(BaseModel):
    code: str
    name: str
    description: str


class TaxonomyOut(BaseModel):
    """Read-only in the UI; changed in the YAML seeds (ADR-050)."""

    activities: list[ActivityOut]
    hazards: list[HazardOut]
    controls: list[ControlOut]


# ------------------------------------------------------------------ rules


class HazardRefOut(BaseModel):
    code: str
    name: str


class RuleOut(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    hazard: HazardRefOut
    when: RuleWhen
    base_severity: int
    base_likelihood: int
    base_score: int
    base_level: RiskLevel | None  # from the org's matrix; None only without one
    rationale: str
    suggested_controls: list[str]
    is_active: bool
    version: int
    updated_at: datetime


class RuleListOut(BaseModel):
    items: list[RuleOut]
    total: int


class RuleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: RuleId
    name: Name
    hazard: Code
    when: RuleWhen
    base_severity: Scale
    base_likelihood: Scale
    rationale: Text
    suggested_controls: Controls
    is_active: bool = True


class RuleUpdate(BaseModel):
    """Only the fields sent change. `is_active: false` switches the rule off; rules are
    never deleted, because findings will point at them (ADR-050)."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)  # the version the admin saw (409 if it moved on)
    reason: Reason = None
    name: Name | None = None
    hazard: Code | None = None
    when: RuleWhen | None = None
    base_severity: Scale | None = None
    base_likelihood: Scale | None = None
    rationale: Text | None = None
    suggested_controls: Controls | None = None
    is_active: bool | None = None


# ------------------------------------------------------------------ matrix


class MatrixCellOut(BaseModel):
    severity: int
    likelihood: int
    score: int
    level: RiskLevel


class MatrixOut(BaseModel):
    severity: list[SeverityLevel]
    likelihood: list[LikelihoodLevel]
    bands: list[Band]
    cells: list[MatrixCellOut]  # all 25, so the UI never re-implements the banding
    version: int
    updated_at: datetime


class MatrixUpdate(BaseModel):
    """The whole matrix: definitions and bands. Every possible score must land in
    exactly one band."""

    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(ge=1)
    reason: Reason = None
    # Bounded here, so an oversized body is refused before any checking.
    severity: Annotated[list[SeverityLevel], Field(max_length=5)]
    likelihood: Annotated[list[LikelihoodLevel], Field(max_length=5)]
    bands: Annotated[list[Band], Field(max_length=4)]
