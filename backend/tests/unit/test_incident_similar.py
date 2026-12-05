"""Similar-incident scoring (spec §7.5, ADR-043): explainable, computed from data."""

import uuid
from datetime import date
from typing import Any

import pytest

from app.incidents.similar import (
    MIN_SCORE,
    IncidentFacts,
    aggregate_statements,
    rank_similar,
    score_match,
    semantic_part,
)


def _facts(**overrides: Any) -> IncidentFacts:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "incident_ref": "IR-0001",
        "title": "Fire during Hot work",
        "incident_date": date(2024, 1, 1),
        "site": "Kestrel Bay Refinery (fictional)",
        "activity": "Hot work (welding and grinding)",
        "hazard_category": "Fire and explosion",
        "equipment": "Vessel V-310 manway",
        "incident_type": "fire",
        "contributing_factors": ["Time pressure", "Permit issued without site visit"],
        "review_status": "unreviewed",
        "cosine": None,
    }
    base.update(overrides)
    return IncidentFacts(**base)


TARGET = _facts()


@pytest.mark.parametrize(
    ("cosine", "expected"),
    [(None, 0.0), (0.50, 0.0), (0.60, 0.0), (0.775, 0.5), (0.95, 1.0), (0.99, 1.0)],
)
def test_semantic_part_rescales_the_cosine_floor_away(
    cosine: float | None, expected: float
) -> None:
    assert semantic_part(cosine) == pytest.approx(expected)


def test_everything_shared_scores_one_and_explains_each_part() -> None:
    match = score_match(TARGET, _facts(incident_ref="IR-0002", cosine=0.95))
    assert match.score == pytest.approx(1.0)
    assert match.reasons == [
        "same activity: Hot work (welding and grinding)",
        "same hazard: Fire and explosion",
        "same equipment: Vessel V-310 manway",
        "same type: Fire",  # the label, not the stored value
        "shared factors: Time pressure, Permit issued without site visit",
        "similar description",
    ]


def test_text_matches_ignore_case_and_spacing() -> None:
    match = score_match(
        TARGET, _facts(activity="  hot work (WELDING and grinding)", contributing_factors=[])
    )
    assert "same activity: hot work (WELDING and grinding)" in match.reasons


def test_partial_factor_overlap_is_proportional() -> None:
    other = _facts(
        activity="Other",
        hazard_category=None,
        equipment=None,
        incident_type="injury",
        contributing_factors=["time pressure", "Fatigue", "Poor lighting"],
    )
    match = score_match(TARGET, other)
    # 1 shared of 4 distinct factors → a quarter of the factor weight.
    assert match.components["contributing_factors"] == pytest.approx(0.25 * 0.10)
    assert match.reasons == ["shared factors: time pressure"]


def test_missing_values_never_match_each_other() -> None:
    blank_target = _facts(hazard_category=None, equipment=None, contributing_factors=[])
    match = score_match(blank_target, _facts(hazard_category=None, equipment=None))
    assert "hazard_category" not in match.components
    assert "equipment" not in match.components


def test_ranking_drops_weak_matches_and_orders_by_score() -> None:
    strong = _facts(incident_ref="IR-0002", cosine=0.9)
    medium = _facts(
        incident_ref="IR-0003", equipment="Pump P-1", contributing_factors=[], cosine=0.7
    )
    unrelated = _facts(
        incident_ref="IR-0004",
        activity="Lifting",
        hazard_category="Dropped object",
        equipment="Crane",
        incident_type="near_miss",
        contributing_factors=[],
        cosine=0.68,
    )
    ranked = rank_similar(TARGET, [unrelated, medium, strong], limit=5)
    assert [m.incident.incident_ref for m in ranked] == ["IR-0002", "IR-0003"]
    assert all(m.score >= MIN_SCORE for m in ranked)
    assert (
        rank_similar(TARGET, [unrelated, medium, strong], limit=1)[0].incident.incident_ref
        == "IR-0002"
    )


def test_ranking_never_includes_the_incident_itself() -> None:
    assert rank_similar(TARGET, [TARGET], limit=5) == []


def test_aggregate_statements_are_counted_from_the_matches() -> None:
    matches = rank_similar(
        TARGET,
        [
            _facts(incident_ref="A", contributing_factors=["Time pressure"], cosine=0.9),
            _facts(incident_ref="B", contributing_factors=["time pressure", "Fatigue"], cosine=0.9),
            _facts(incident_ref="C", contributing_factors=["Fatigue"], cosine=0.9),
        ],
        limit=5,
    )
    statements = aggregate_statements(matches)
    assert "2 of 3 involved time pressure" in [s.lower() for s in statements]
    assert "2 of 3 involved fatigue" in [s.lower() for s in statements]
    assert "3 of 3 had the same hazard: Fire and explosion" in statements
    assert aggregate_statements([]) == []
