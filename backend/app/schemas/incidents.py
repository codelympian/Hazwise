"""Incident API shapes (spec §5.5, §8). Field evidence is spelled out so the generated
frontend types know every key the detail view can show."""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.db.models.document import DocType, FileType
from app.db.models.incident import ActionStatus, IncidentType, ReviewStatus
from app.incidents.schema import MAX_TEXT

Confidence = Literal["high", "medium", "low"]
EvidenceSource = Literal["report", "csv", "reviewer"]


class IncidentSort(StrEnum):
    INCIDENT_DATE = "incident_date"
    ACTUAL_SEVERITY = "actual_severity"
    POTENTIAL_SEVERITY = "potential_severity"
    INCIDENT_REF = "incident_ref"
    SITE = "site"
    UPDATED_AT = "updated_at"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


# ------------------------------------------------------------------ list


class IncidentListItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    incident_ref: str | None
    title: str
    summary: str | None
    incident_date: date | None
    site: str | None
    site_id: uuid.UUID | None
    activity: str | None
    equipment: str | None
    incident_type: IncidentType | None
    hazard_category: str | None
    actual_severity: int | None
    potential_severity: int | None
    review_status: ReviewStatus
    flag_count: int
    is_synthetic: bool
    updated_at: datetime


class IncidentListOut(BaseModel):
    items: list[IncidentListItemOut]
    total: int


class FilterOptionOut(BaseModel):
    value: str
    count: int


class SiteOptionOut(BaseModel):
    id: uuid.UUID
    name: str
    count: int


class IncidentFiltersOut(BaseModel):
    """Choices for the library's filter controls, counted from the org's incidents."""

    sites: list[SiteOptionOut]
    hazard_categories: list[FilterOptionOut]
    activities: list[FilterOptionOut]
    incident_types: list[FilterOptionOut]


# ------------------------------------------------------------------ detail


class EvidenceItemOut(BaseModel):
    """One item of a list field (a contributing factor, ...) with its own quote."""

    value: str
    quote: str | None = None
    chunk_id: uuid.UUID | None = None
    page: int | None = None
    confidence: Confidence | None = None


class FieldEvidenceOut(BaseModel):
    """Where a value came from. Reports give a quote located in a chunk (page); CSV
    rows give the row and column; a reviewer's value keeps the original it replaced."""

    source: EvidenceSource
    confidence: Confidence | None = None
    quote: str | None = None
    chunk_id: uuid.UUID | None = None
    page: int | None = None
    document_id: uuid.UUID | None = None
    extraction_id: uuid.UUID | None = None
    row: int | None = None
    column: str | None = None
    items: list[EvidenceItemOut] | None = None
    written: str | None = None  # the site as written, before matching
    site_rule: str | None = None
    original: Any = None
    original_evidence: "FieldEvidenceOut | None" = None
    corrected_by: uuid.UUID | None = None
    corrected_at: datetime | None = None


class IncidentSourceOut(BaseModel):
    document_id: uuid.UUID
    title: str | None
    filename: str
    doc_type: DocType
    file_type: FileType
    csv_row: int | None


class ExtractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    source_row: int | None
    status: Literal["succeeded", "failed"]
    provider: str
    model: str | None
    prompt_version: str | None
    attempts: int
    error: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    latency_ms: int | None
    created_at: datetime


class CorrectiveActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action_ref: str | None
    description: str
    owner: str | None
    due_date: date | None
    status: ActionStatus | None
    source: Literal["extracted", "csv", "manual"]
    document_id: uuid.UUID | None


class ReviewEventOut(BaseModel):
    action: str
    actor_id: uuid.UUID | None
    actor_name: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    reason: str | None
    created_at: datetime


class UserRefOut(BaseModel):
    id: uuid.UUID
    full_name: str


class IncidentDetailOut(BaseModel):
    id: uuid.UUID
    incident_ref: str | None
    title: str
    summary: str | None
    incident_date: date | None
    site: str | None
    site_id: uuid.UUID | None
    department: str | None
    activity: str | None
    equipment: str | None
    incident_type: IncidentType | None
    hazard_category: str | None
    actual_consequence: str | None
    potential_consequence: str | None
    actual_severity: int | None
    potential_severity: int | None
    contributing_factors: list[str]
    root_cause: str | None
    unsafe_conditions: list[str]
    unsafe_acts: list[str]
    lessons_learned: str | None
    evidence: dict[str, FieldEvidenceOut]
    review_flags: list[dict[str, Any]]
    review_status: ReviewStatus
    reviewed_by: UserRefOut | None
    reviewed_at: datetime | None
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime
    sources: list[IncidentSourceOut]
    extractions: list[ExtractionOut]
    corrective_actions: list[CorrectiveActionOut]
    history: list[ReviewEventOut]


# ------------------------------------------------------------------ review


def _strip(value: Any) -> Any:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return value


def _clean_items(value: Any) -> Any:
    """Strip each item and drop blank ones; non-strings are left for validation to reject."""
    if isinstance(value, list):
        return [_strip(v) for v in value if _strip(v) is not None]
    return value


EditText = Annotated[Annotated[str, Field(max_length=MAX_TEXT)] | None, BeforeValidator(_strip)]
EditList = Annotated[
    list[Annotated[str, Field(max_length=1000)]],
    BeforeValidator(_clean_items),
    Field(max_length=30),
]
EditSeverity = Annotated[int, Field(ge=1, le=5, strict=True)]


class ReviewRequest(BaseModel):
    # The incident as the reviewer last saw it. If it changed since (another
    # reviewer, or a new source re-ran extraction), the request is refused with 409.
    expected_updated_at: datetime


class IncidentCorrection(ReviewRequest):
    """Fields a reviewer can correct. Only the fields sent are changed; `null` clears a
    value. Anything else (review status, org, incident ref) is rejected (422)."""

    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str | None, Field(max_length=500), BeforeValidator(_strip)] = None
    site_id: uuid.UUID | None = None  # one of the org's sites (see /incidents/filters)
    department: EditText = None
    activity: EditText = None
    equipment: EditText = None
    hazard_category: EditText = None
    summary: EditText = None
    actual_consequence: EditText = None
    potential_consequence: EditText = None
    root_cause: EditText = None
    lessons_learned: EditText = None
    incident_date: date | None = None
    incident_type: IncidentType | None = None
    actual_severity: EditSeverity | None = None
    potential_severity: EditSeverity | None = None
    contributing_factors: EditList | None = None
    unsafe_conditions: EditList | None = None
    unsafe_acts: EditList | None = None

    def changes(self) -> dict[str, Any]:
        """The fields the reviewer sent, as incident values (site_id handled apart)."""
        skip = {"expected_updated_at", "reason", "site_id"}
        out: dict[str, Any] = {}
        for name in self.model_fields_set - skip:
            value = getattr(self, name)
            if isinstance(value, StrEnum):
                value = value.value
            if name in {"contributing_factors", "unsafe_conditions", "unsafe_acts"}:
                value = value or []
            out[name] = value
        return out


class VerifyRequest(ReviewRequest):
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ similar


class SimilarIncidentOut(BaseModel):
    id: uuid.UUID
    incident_ref: str | None
    title: str
    incident_date: date | None
    site: str | None
    activity: str | None
    hazard_category: str | None
    incident_type: IncidentType | None
    review_status: ReviewStatus
    score: float
    components: dict[str, float]
    reasons: list[str]


class SimilarIncidentsOut(BaseModel):
    incident_id: uuid.UUID
    matches: list[SimilarIncidentOut]
    statements: list[str]
