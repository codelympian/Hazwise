"""Overview page response (spec §10, ADR-067): what needs attention, from one request."""

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

from app.db.models.assessment import AssessmentStatus
from app.db.models.incident import IncidentType
from app.schemas.incidents import UserRefOut


class DocumentCountsOut(BaseModel):
    uploaded: int
    processing: int
    ready: int
    failed: int
    total: int


class OverviewIncidentOut(BaseModel):
    id: uuid.UUID
    incident_ref: str | None
    title: str
    incident_date: date | None
    site: str | None
    incident_type: IncidentType | None
    actual_severity: int | None
    potential_severity: int | None
    is_synthetic: bool


class AttentionAssessmentOut(BaseModel):
    """An open assessment with at least one High or Critical finding not rejected."""

    id: uuid.UUID
    title: str
    site: str | None
    status: AssessmentStatus  # draft or in_review
    highest_level: Literal["High", "Critical"]
    critical: int  # Critical findings, not rejected
    high: int  # High findings, not rejected
    pending_count: int  # findings still awaiting a decision
    created_by: UserRefOut | None
    created_at: datetime


class OverviewOut(BaseModel):
    documents: DocumentCountsOut
    incidents_total: int
    recent_incidents: list[OverviewIncidentOut]  # at most 5, newest incident date first
    attention_total: int
    attention: list[AttentionAssessmentOut]  # at most 5, highest risk first, then newest
    can_review: bool
    awaiting_review: int  # in review and created by someone else; 0 if you can't review
