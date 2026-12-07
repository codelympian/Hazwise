"""Evidence for a finding (spec §7.4 step 4): which past incidents support it, why, and
how strong the evidence is. Everything here is computed from data, never by the LLM."""

import uuid
from datetime import date

import pytest

from app.assessments.evidence import (
    MIN_INCIDENT_SCORE,
    EvidenceItem,
    EvidenceTarget,
    IncidentCandidate,
    evidence_strength,
    rank_incidents,
    score_incident,
)

NAMES = {
    "hot_work": "Hot work",
    "fuel_transfer": "Fuel transfer",
    "lifting": "Lifting operations",
    "flammable_atmosphere": "Flammable atmosphere",
    "falling_objects": "Falling objects",
}
TARGET = EvidenceTarget(
    key="R-HW-FUEL-01",
    hazard="flammable_atmosphere",
    activities=("hot_work", "fuel_transfer"),
    query="Hot work near fuel transfer",
)


def _incident(
    ref: str,
    activities: tuple[str, ...] = (),
    hazards: tuple[str, ...] = (),
    cosine: float | None = None,
    when: date | None = date(2025, 1, 1),
) -> IncidentCandidate:
    return IncidentCandidate(
        id=uuid.uuid4(),
        ref=ref,
        title=f"Incident {ref}",
        summary="Vapour from a bowser ignited during grinding.",
        activity_codes=activities,
        hazard_codes=hazards,
        incident_date=when,
        cosine=cosine,
    )


def test_an_incident_sharing_the_hazard_and_both_activities_scores_highest() -> None:
    full = score_incident(
        TARGET, _incident("IR-1", ("hot_work", "fuel_transfer"), ("flammable_atmosphere",)), NAMES
    )
    part = score_incident(
        TARGET, _incident("IR-2", ("hot_work",), ("flammable_atmosphere",)), NAMES
    )
    assert full is not None and part is not None
    assert full.score > part.score
    assert (
        full.explanation
        == "same hazard: Flammable atmosphere; same activities: Hot work, Fuel transfer"
    )
    assert part.explanation == "same hazard: Flammable atmosphere; same activity: Hot work"


def test_similar_wording_adds_to_the_score_and_says_so() -> None:
    plain = score_incident(TARGET, _incident("IR-1", ("hot_work",)), NAMES)
    close = score_incident(TARGET, _incident("IR-2", ("hot_work",), cosine=0.93), NAMES)
    assert plain is not None and close is not None
    assert close.score > plain.score
    assert close.explanation.endswith("; similar description")
    assert "similar description" not in plain.explanation


def test_an_incident_sharing_nothing_is_not_evidence_however_close_the_wording() -> None:
    assert (
        score_incident(TARGET, _incident("IR-1", ("lifting",), ("falling_objects",), 0.99), NAMES)
        is None
    )


def test_ranking_keeps_the_best_few_above_the_floor_newest_first_on_ties() -> None:
    # Refs sort the other way round, so only the date can put the newer one first.
    old = _incident(
        "IR-A", ("hot_work", "fuel_transfer"), ("flammable_atmosphere",), when=date(2020, 1, 1)
    )
    new = _incident(
        "IR-B", ("hot_work", "fuel_transfer"), ("flammable_atmosphere",), when=date(2025, 6, 1)
    )
    weak = _incident("IR-WEAK", ("fuel_transfer",))  # one activity of two: 0.175
    ranked = rank_incidents(TARGET, [weak, old, new], NAMES, limit=3)
    assert [r.candidate.ref for r in ranked] == ["IR-B", "IR-A"]
    assert all(r.score >= MIN_INCIDENT_SCORE for r in ranked)
    assert len(rank_incidents(TARGET, [old, new], NAMES, limit=1)) == 1


def _item(kind: str, hazard: bool = False, activity: bool = False) -> EvidenceItem:
    return EvidenceItem(
        evidence_type=kind,  # type: ignore[arg-type]
        title="t",
        excerpt="e",
        score=0.5,
        explanation="x",
        shares_hazard=hazard,
        shares_activity=activity,
    )


@pytest.mark.parametrize(
    ("items", "strength"),
    [
        ([_item("incident", hazard=True, activity=True)], "strong"),
        ([_item("incident", hazard=True), _item("chunk")], "some"),
        ([_item("incident", activity=True)], "some"),
        ([_item("chunk")], "some"),
        ([], "none"),
    ],
)
def test_evidence_strength(items: list[EvidenceItem], strength: str) -> None:
    """Strong: a past incident with the same hazard during the same activity."""
    assert evidence_strength(items) == strength
