"""Building an incident from its sources: deterministic, conflicts flagged, sites normalised."""

import uuid
from datetime import date
from typing import Any

from app.incidents.merge import (
    SourceExtraction,
    build_incident,
    embedding_text,
    flags_after_review,
    make_title,
)
from app.incidents.normalize import SiteNormaliser, SiteRef

KBR = uuid.uuid4()
SITES = SiteNormaliser([SiteRef(KBR, "Kestrel Bay Refinery (fictional)", ("KBR",))])


def _report(**values: Any) -> SourceExtraction:
    base: dict[str, Any] = {
        "incident_ref": "IR-0030",
        "site": "Kestrel Bay Ref. (fictional)",
        "activity": "Process operations",
        "incident_type": "property_damage",
        "actual_severity": 2,
        "contributing_factors": ["Deferred maintenance"],
    }
    base.update(values)
    return SourceExtraction(
        extraction_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        kind="report",
        values=base,
        evidence={k: {"quote": f"q:{k}", "confidence": "high"} for k in base},
    )


def _csv(**values: Any) -> SourceExtraction:
    base: dict[str, Any] = {
        "incident_ref": "IR-0030",
        "site": "Kestrel Bay Refinery (fictional)",
        "activity": "process operations ",
        "incident_type": "property_damage",
        "actual_severity": 2,
    }
    base.update(values)
    return SourceExtraction(
        extraction_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        kind="csv",
        values=base,
        evidence={k: {"quote": f"{k}: x", "row": 4, "confidence": "high"} for k in base},
    )


def test_single_report_builds_a_normalised_incident() -> None:
    report = _report()
    merged = build_incident([report], SITES)

    assert merged.values["site"] == "Kestrel Bay Refinery (fictional)"
    assert merged.values["site_id"] == KBR
    assert merged.values["actual_severity"] == 2
    assert merged.values["title"] == "Property damage during Process operations"
    site_evidence = merged.evidence["site"]
    assert site_evidence["extraction_id"] == str(report.extraction_id)
    assert site_evidence["written"] == "Kestrel Bay Ref. (fictional)"
    assert site_evidence["site_rule"] == "distinctive_word"
    assert merged.evidence["actual_severity"]["source"] == "report"
    assert merged.flags == []


def test_a_second_source_fills_blanks_without_conflict() -> None:
    report = _report(incident_date=None)
    csv = _csv(incident_date=date(2024, 11, 29))
    merged = build_incident([report, csv], SITES)

    assert merged.values["incident_date"] == date(2024, 11, 29)
    assert merged.evidence["incident_date"]["source"] == "csv"
    assert merged.evidence["incident_date"]["extraction_id"] == str(csv.extraction_id)
    # Same activity apart from case and spacing; same site once normalised.
    assert merged.flags == []


def test_disagreement_keeps_the_report_value_and_flags_both() -> None:
    report, csv = _report(actual_severity=2), _csv(actual_severity=3)
    merged = build_incident([csv, report], SITES)

    assert merged.values["actual_severity"] == 2
    assert merged.flags == [
        {
            "type": "source_conflict",
            "field": "actual_severity",
            "kept": {"value": 2, "source": "report", "extraction_id": str(report.extraction_id)},
            "other": {"value": 3, "source": "csv", "extraction_id": str(csv.extraction_id)},
        }
    ]


def test_different_wording_of_narrative_fields_is_not_a_conflict() -> None:
    report = _report(summary="On 2024-11-29 a fire damaged a pump.", root_cause="Not inspected.")
    csv = _csv(summary="Operators noticed flames.", root_cause="Inspection gap.")
    merged = build_incident([csv, report], SITES)
    assert merged.values["summary"] == "On 2024-11-29 a fire damaged a pump."  # the report's
    assert merged.evidence["summary"]["source"] == "report"
    assert merged.flags == []


def test_result_does_not_depend_on_source_order() -> None:
    report = _report(actual_severity=2, incident_date=None)
    csv = _csv(actual_severity=4, incident_date=date(2024, 1, 2))
    assert build_incident([report, csv], SITES) == build_incident([csv, report], SITES)


def test_unmatched_site_is_kept_as_written_and_flagged() -> None:
    merged = build_incident([_report(site="Ridgeway Polymer Plant (fictional)")], SITES)
    assert merged.values["site"] == "Ridgeway Polymer Plant (fictional)"
    assert merged.values["site_id"] is None
    assert {
        "type": "unmatched_site",
        "field": "site",
        "value": "Ridgeway Polymer Plant (fictional)",
    } in merged.flags


def test_an_empty_list_is_not_a_conflict() -> None:
    merged = build_incident([_csv(contributing_factors=[]), _report()], SITES)
    assert merged.values["contributing_factors"] == ["Deferred maintenance"]
    assert merged.flags == []


def test_title_falls_back_when_type_or_activity_is_missing() -> None:
    assert (
        make_title({"incident_type": "near_miss", "activity": None, "incident_ref": "NM-0001"})
        == "Near miss NM-0001"
    )
    assert (
        make_title({"incident_type": None, "activity": "Lifting", "incident_ref": None})
        == "Incident during Lifting"
    )
    assert make_title({}) == "Incident"


def test_reviewed_incident_gets_flags_not_changes() -> None:
    current = build_incident([_report(actual_severity=2)], SITES).values
    merged = build_incident([_report(actual_severity=3, incident_date=date(2024, 5, 1))], SITES)
    flags = flags_after_review(current, {}, merged, existing=[])

    assert {f["field"] for f in flags} == {"actual_severity", "incident_date"}
    assert all(f["type"] == "new_source_after_review" for f in flags)
    # Running it again adds nothing new.
    assert flags_after_review(current, {}, merged, existing=flags) == []


def test_a_reviewer_correction_is_only_questioned_by_a_changed_source() -> None:
    # The reviewer changed severity 2 → 3; the evidence keeps the original.
    same_source = build_incident([_report(actual_severity=2)], SITES)
    current = {**same_source.values, "actual_severity": 3}
    evidence = {"actual_severity": {"source": "reviewer", "original": 2}}
    assert flags_after_review(current, evidence, same_source, existing=[]) == []

    changed_source = build_incident([_report(actual_severity=4)], SITES)
    (flag,) = flags_after_review(current, evidence, changed_source, existing=[])
    assert (flag["field"], flag["value"]) == ("actual_severity", 4)


def test_embedding_text_uses_the_descriptive_fields() -> None:
    merged = build_incident(
        [_report(summary="Oil-soaked lagging auto-ignited.", root_cause="Not inspected.")], SITES
    )
    text = embedding_text(merged.values)
    assert text.startswith("Property damage during Process operations.")
    assert "Oil-soaked lagging auto-ignited." in text
    assert "Root cause: Not inspected." in text
    assert "None" not in text
