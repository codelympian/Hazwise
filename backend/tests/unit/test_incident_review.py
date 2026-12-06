"""Reviewer corrections and verification (spec §5.5): the original is always kept."""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from app.incidents.merge import MergedIncident, flags_after_review
from app.incidents.review import ReviewState, correct, verify

ACTOR = uuid.uuid4()
AT = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
REPORT_EVIDENCE = {
    "source": "report",
    "quote": "Severity (actual): 2",
    "page": 1,
    "chunk_id": str(uuid.uuid4()),
    "confidence": "high",
    "extraction_id": str(uuid.uuid4()),
    "document_id": str(uuid.uuid4()),
}


def _state(**overrides: Any) -> ReviewState:
    values: dict[str, Any] = {
        "incident_ref": "IR-0001",
        "site": "Kestrel Bay Refinery (fictional)",
        "site_id": uuid.uuid4(),
        "activity": "Hot work",
        "incident_type": "fire",
        "incident_date": date(2024, 3, 1),
        "actual_severity": 2,
        "summary": "A small fire.",
        "contributing_factors": ["Time pressure"],
    }
    base: dict[str, Any] = {
        "values": values,
        "evidence": {"actual_severity": dict(REPORT_EVIDENCE)},
        "flags": [
            {"type": "source_conflict", "field": "actual_severity", "kept": {}, "other": {}},
            {"type": "unmatched_site", "field": "site", "value": "KBR"},
        ],
        "status": "unreviewed",
    }
    base.update(overrides)
    return ReviewState(**base)


def test_correction_keeps_the_extracted_value_and_its_evidence() -> None:
    outcome = correct(_state(), {"actual_severity": 3}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.values == {"actual_severity": 3}
    assert outcome.status == "corrected"
    evidence = outcome.evidence["actual_severity"]
    assert evidence["source"] == "reviewer"
    assert evidence["original"] == 2
    assert evidence["original_evidence"] == REPORT_EVIDENCE
    assert evidence["corrected_by"] == str(ACTOR)
    assert evidence["corrected_at"] == AT.isoformat()
    assert outcome.before["actual_severity"] == 2
    assert outcome.after == {"actual_severity": 3}


def test_correcting_again_still_keeps_the_first_original() -> None:
    first = correct(_state(), {"actual_severity": 3}, actor_id=ACTOR, at=AT)
    assert first is not None
    later = _state(
        values={**_state().values, "actual_severity": 3},
        evidence=first.evidence,
        status="corrected",
    )
    second = correct(later, {"actual_severity": 4}, actor_id=ACTOR, at=AT)
    assert second is not None
    assert second.evidence["actual_severity"]["original"] == 2
    assert second.evidence["actual_severity"]["original_evidence"] == REPORT_EVIDENCE
    assert second.before["actual_severity"] == 3


def test_a_field_with_no_evidence_keeps_none_as_its_original() -> None:
    outcome = correct(_state(), {"equipment": "Pump P-101"}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.evidence["equipment"]["original"] is None
    assert outcome.evidence["equipment"]["original_evidence"] is None


def test_unchanged_values_are_not_a_correction() -> None:
    same = {
        "actual_severity": 2,
        "activity": "  hot WORK ",
        "contributing_factors": ["time pressure"],
    }
    assert correct(_state(), same, actor_id=ACTOR, at=AT) is None


def test_only_changed_fields_are_recorded() -> None:
    outcome = correct(
        _state(), {"actual_severity": 2, "summary": "A larger fire."}, actor_id=ACTOR, at=AT
    )
    assert outcome is not None
    assert set(outcome.values) == {"summary"}
    assert set(outcome.evidence) == {"actual_severity", "summary"}  # untouched kept as is
    assert outcome.evidence["actual_severity"] == REPORT_EVIDENCE


def test_correcting_a_field_resolves_its_flags_only() -> None:
    outcome = correct(_state(), {"actual_severity": 3}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.flags == [{"type": "unmatched_site", "field": "site", "value": "KBR"}]
    assert outcome.before["resolved_flags"] == [
        {"type": "source_conflict", "field": "actual_severity", "kept": {}, "other": {}}
    ]


def test_site_correction_moves_the_site_id_with_it() -> None:
    new_site = uuid.uuid4()
    outcome = correct(
        _state(),
        {"site": "Northmoor Gas Terminal (fictional)", "site_id": new_site},
        actor_id=ACTOR,
        at=AT,
    )
    assert outcome is not None
    assert outcome.values["site"] == "Northmoor Gas Terminal (fictional)"
    assert outcome.values["site_id"] == new_site
    assert outcome.evidence["site"]["original"] == "Kestrel Bay Refinery (fictional)"
    assert "site_id" not in outcome.evidence
    assert outcome.flags == [
        {"type": "source_conflict", "field": "actual_severity", "kept": {}, "other": {}}
    ]


def test_title_follows_type_and_activity_and_the_embedding_is_refreshed() -> None:
    outcome = correct(_state(), {"incident_type": "injury"}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.values["title"] == "Injury during Hot work"
    assert outcome.reembed is True

    lessons = correct(_state(), {"lessons_learned": "Walk the job."}, actor_id=ACTOR, at=AT)
    assert lessons is not None
    assert "title" not in lessons.values
    assert lessons.reembed is False


def test_codes_are_recomputed_only_when_a_matched_field_changes() -> None:
    # Codes come from activity, hazard category, equipment and summary (ADR-053).
    for name, value in (("equipment", "Fuel bowser"), ("hazard_category", "Toxic gas release")):
        outcome = correct(_state(), {name: value}, actor_id=ACTOR, at=AT)
        assert outcome is not None and outcome.recode is True
    severity = correct(_state(), {"actual_severity": 5}, actor_id=ACTOR, at=AT)
    assert severity is not None and severity.recode is False


def test_dates_are_json_safe_in_the_audit_and_the_evidence() -> None:
    outcome = correct(_state(), {"incident_date": date(2024, 3, 2)}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.before == {"incident_date": "2024-03-01"}
    assert outcome.after == {"incident_date": "2024-03-02"}
    assert outcome.evidence["incident_date"]["original"] == "2024-03-01"


def test_a_rerun_of_the_same_source_does_not_question_the_correction() -> None:
    """The merge step compares a corrected field with `original`, not the new value."""
    outcome = correct(_state(), {"actual_severity": 3}, actor_id=ACTOR, at=AT)
    assert outcome is not None
    current = {**_state().values, "actual_severity": 3}
    merged = MergedIncident(
        values={**_state().values},  # the source still says 2
        evidence={"actual_severity": REPORT_EVIDENCE},
    )
    assert flags_after_review(current, outcome.evidence, merged, []) == []


def test_verify_clears_flags_and_records_them() -> None:
    outcome = verify(_state(), actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.status == "verified"
    assert outcome.flags == []
    assert outcome.before == {"review_status": "unreviewed", "flags": _state().flags}
    assert outcome.after == {"review_status": "verified"}


def test_verifying_a_corrected_incident_keeps_it_corrected() -> None:
    corrected = correct(_state(), {"actual_severity": 3}, actor_id=ACTOR, at=AT)
    assert corrected is not None
    state = _state(evidence=corrected.evidence, flags=corrected.flags, status="corrected")
    outcome = verify(state, actor_id=ACTOR, at=AT)
    assert outcome is not None
    assert outcome.status == "corrected"
    assert outcome.flags == []


def test_verifying_twice_is_a_no_op() -> None:
    assert verify(_state(flags=[], status="verified"), actor_id=ACTOR, at=AT) is None
