"""Incident analytics response (spec §10, ADR-066). Every number is computed by SQL
from the org's incidents; nothing is estimated or written by a model."""

from datetime import date

from pydantic import BaseModel

from app.db.models.incident import IncidentType


class QuarterCountOut(BaseModel):
    quarter: str  # "2024-Q1"
    start: date  # the quarter's first day
    count: int


class TypeCountOut(BaseModel):
    incident_type: IncidentType
    count: int


class SeverityCountOut(BaseModel):
    level: int  # 1–5
    actual: int
    potential: int


class FactorCountOut(BaseModel):
    factor: str  # the most common spelling
    count: int  # incidents that name it


class IncidentAnalyticsOut(BaseModel):
    total: int  # incidents counted (matching every filter)
    synthetic: bool  # any counted incident is synthetic demo data
    # What the charts leave out, so nothing is dropped silently:
    undated: int  # no date: never on the timeline; not counted at all when a date range is set
    untyped: int  # no incident type
    unrated_actual: int  # no actual severity
    unrated_potential: int  # no potential severity
    distinct_factors: int  # how many different factors the top list was taken from
    over_time: list[QuarterCountOut]  # first to last quarter with incidents; empty ones are 0
    by_type: list[TypeCountOut]  # every type, most frequent first
    by_severity: list[SeverityCountOut]  # levels 1–5
    top_factors: list[FactorCountOut]  # at most 10, most frequent first, ties alphabetical
