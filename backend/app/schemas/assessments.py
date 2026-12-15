"""Job risk assessment API shapes (spec §7.4, Phase 7).

Every request model forbids unknown keys, so `org_id`, `status`, `version`, the author,
scores and review fields can't be sent: they are set by the server alone. Every list
is bounded, so an oversized body is refused before any work is done.
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from app.db.models.assessment import (
    AssessmentStatus,
    Confidence,
    EvidenceStrength,
    EvidenceType,
    FindingReview,
    FindingSource,
    MappingMethod,
    RunStatus,
)
from app.risk.detector import zone_of
from app.risk.seeds import Code, RiskLevel, Scale
from app.schemas.incidents import UserRefOut


def _bounded(max_length: int, min_length: int) -> StringConstraints:
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


Short = Annotated[str, _bounded(60, 0)]
ShortReq = Annotated[str, _bounded(60, 1)]
Zone = Annotated[str, _bounded(120, 0)]
Site = Annotated[str, _bounded(200, 0)]
Title = Annotated[str, _bounded(200, 1)]


def _known_zone(name: str) -> str:
    zone_of(name)  # ValueError (a 422) for a name zoneinfo doesn't know
    return name


# An IANA name such as "Africa/Lagos", from the author's browser (ADR-070).
Timezone = Annotated[str, Field(min_length=1, max_length=64), AfterValidator(_known_zone)]
Line = Annotated[str, _bounded(300, 1)]
FindingTitle = Annotated[str, _bounded(300, 1)]
Control = Annotated[str, _bounded(500, 1)]
Note = Annotated[str, _bounded(1000, 0)]
LongText = Annotated[str, _bounded(4000, 0)]
LongTextReq = Annotated[str, _bounded(4000, 1)]
MAX_LINES = 30


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Permit(_Strict):
    type: ShortReq
    reference: Short = ""


def _check_window(start: datetime | None, end: datetime | None, what: str) -> None:
    if start is not None and end is not None and end <= start:
        raise ValueError(f"{what} must end after it starts")


# ------------------------------------------------------------------ requests


class AssessmentCreate(_Strict):
    title: Title
    description: LongText = ""
    site: Site | None = None
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    # Set once, at creation: findings explain their times in it (ADR-070).
    timezone: Timezone = "UTC"
    existing_controls: LongText = ""
    controls_in_place: Annotated[list[Code], Field(max_length=20)] = []
    permits: Annotated[list[Permit], Field(max_length=10)] = []

    @model_validator(mode="after")
    def _window(self) -> Self:
        _check_window(self.planned_start, self.planned_end, "The job")
        return self


class AssessmentUpdate(_Strict):
    """Only the fields sent change (a draft, by its author or an admin)."""

    expected_version: int = Field(ge=1)  # the version the user saw (409 if it moved on)
    title: Title | None = None
    description: LongText | None = None
    site: Site | None = None
    planned_start: datetime | None = None
    planned_end: datetime | None = None
    existing_controls: LongText | None = None
    controls_in_place: Annotated[list[Code], Field(max_length=20)] | None = None
    permits: Annotated[list[Permit], Field(max_length=10)] | None = None


class ActivityIn(_Strict):
    """One line of the job.

    Mapping to the taxonomy: send `activity_code` to choose or keep a mapping, with
    `confirmed: true` once the user has checked it. Leave the code empty on a new or
    edited line and the server maps it (exact name, synonyms, then the LLM). A line
    whose text is unchanged but whose code is now empty was cleared by the user: it
    stays unmapped and isn't analysed.
    """

    raw_text: Line
    activity_code: Code | None = None
    confirmed: bool = False
    zone: Zone | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    notes: Note = ""

    @model_validator(mode="after")
    def _window(self) -> Self:
        _check_window(self.start_time, self.end_time, "An activity")
        if self.confirmed and self.activity_code is None:
            raise ValueError("Only a mapped activity can be confirmed")
        return self


class ActivitiesUpdate(_Strict):
    expected_version: int = Field(ge=1)
    activities: Annotated[list[ActivityIn], Field(max_length=MAX_LINES)]


class VersionIn(_Strict):
    expected_version: int = Field(ge=1)


class FindingReviewIn(_Strict):
    """A reviewer's decision on one finding. `edit` may change the wording, the proposed
    controls and the residual risk (both values and a reason, never above inherent)."""

    expected_version: int = Field(ge=1)  # the assessment's version
    decision: Literal["accept", "edit", "reject"]
    note: Note | None = None
    title: FindingTitle | None = None
    description: LongTextReq | None = None
    suggested_controls: Annotated[list[Control], Field(max_length=20)] | None = None
    residual_severity: Scale | None = None
    residual_likelihood: Scale | None = None
    residual_reason: Note | None = None

    @model_validator(mode="after")
    def _decision(self) -> Self:
        edits = self.model_fields_set & EDIT_FIELDS
        if self.decision != "edit" and edits:
            raise ValueError("Changes can only be sent with the decision 'edit'")
        if self.decision == "edit" and not edits:
            raise ValueError("Nothing to edit: send a change, or accept the finding")
        if self.decision == "reject" and not (self.note or "").strip():
            raise ValueError("Say why the finding is rejected")
        return self


EDIT_FIELDS = frozenset(
    {
        "title",
        "description",
        "suggested_controls",
        "residual_severity",
        "residual_likelihood",
        "residual_reason",
    }
)


class SignOffIn(_Strict):
    expected_version: int = Field(ge=1)
    note: Note | None = None


# ------------------------------------------------------------------ responses


class CodeNameOut(BaseModel):
    code: str
    name: str


class JobActivityOut(BaseModel):
    id: uuid.UUID
    position: int
    raw_text: str
    activity: CodeNameOut | None
    mapping_method: MappingMethod | None
    mapping_confirmed: bool
    candidates: list[CodeNameOut]  # when the line names more than one activity
    zone: str | None
    start_time: datetime | None
    end_time: datetime | None
    notes: str


class ScoreOut(BaseModel):
    severity: int
    likelihood: int
    score: int
    level: RiskLevel


class EvidenceOut(BaseModel):
    ref: str
    evidence_type: EvidenceType
    title: str
    excerpt: str
    page: int | None
    score: float
    explanation: str  # computed from data, never by the LLM
    incident_id: uuid.UUID | None
    document_id: uuid.UUID | None


class FindingOut(BaseModel):
    id: uuid.UUID
    source: FindingSource
    rule_code: str | None
    rule_version: int | None
    title: str
    description: str
    citations: list[str]  # evidence refs the explanation cites
    why_flagged: dict[str, Any]
    hazard: CodeNameOut | None
    activity_ids: list[uuid.UUID]
    potential_consequences: str
    inherent: ScoreOut | None
    residual: ScoreOut | None
    residual_reason: str | None
    suggested_controls: list[str]  # proposed, not approved
    evidence_strength: EvidenceStrength
    confidence: Confidence
    review_status: FindingReview
    reviewed_by: UserRefOut | None
    reviewed_at: datetime | None
    reviewer_note: str | None
    evidence: list[EvidenceOut]


class PermissionsOut(BaseModel):
    can_edit: bool
    can_run: bool
    can_submit: bool
    can_review: bool
    can_sign_off: bool


class UsageOut(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


class AssessmentEventOut(BaseModel):
    """One audit-log entry about the assessment or one of its findings (spec §7.4 step 8)."""

    action: str  # e.g. "assessment.finding_reviewed"
    actor: UserRefOut | None  # None once the user is gone
    finding_id: uuid.UUID | None  # set for a finding's review
    changes: dict[str, Any]  # the entry's "after": what the action set
    created_at: datetime


class AssessmentOut(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    site: str | None
    planned_start: datetime | None
    planned_end: datetime | None
    timezone: str
    existing_controls: str
    controls_in_place: list[str]
    permits: list[Permit]
    status: AssessmentStatus
    run_status: RunStatus
    run_error: str | None
    run_started_at: datetime | None
    analysed_at: datetime | None
    explanation_error: str | None
    llm_model: str | None
    prompt_version: str | None
    created_by: UserRefOut | None
    created_at: datetime
    updated_at: datetime
    reviewer: UserRefOut | None
    reviewed_at: datetime | None
    sign_off_note: str | None
    version: int
    usage: UsageOut | None  # admins only (ADR-075)
    activities: list[JobActivityOut]
    findings: list[FindingOut]  # highest risk first; unscored after scored
    pending_count: int
    permissions: PermissionsOut
    mapping_error: str | None = None  # set when the LLM mapping fallback couldn't run
    history: list[AssessmentEventOut]  # newest first, at most HISTORY_LIMIT entries


class AssessmentListItemOut(BaseModel):
    id: uuid.UUID
    title: str
    site: str | None
    status: AssessmentStatus
    run_status: RunStatus
    created_by: UserRefOut | None
    created_at: datetime
    analysed_at: datetime | None
    reviewer: UserRefOut | None
    reviewed_at: datetime | None
    finding_count: int
    pending_count: int
    highest_level: RiskLevel | None


class AssessmentListOut(BaseModel):
    items: list[AssessmentListItemOut]
    total: int
