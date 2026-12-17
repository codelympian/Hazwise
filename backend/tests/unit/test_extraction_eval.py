"""Extraction eval scoring (spec §9): the rules that decide what the published numbers mean."""

import json
from datetime import date
from pathlib import Path

import pytest

from app.evaluation.extraction import (
    CSV_FIELDS,
    GroundTruth,
    document_inputs,
    injection_hits,
    load_ground_truth,
    match_list,
    messy_checks,
    score_case,
    score_fact,
    score_narrative,
    site_normaliser,
    summarize_source,
    token_f1,
)

# ---------------------------------------------------------------- comparisons


def test_token_f1_ignores_case_and_punctuation_and_rewards_overlap() -> None:
    assert token_f1("Minor strain to the shoulder.", "minor strain to the shoulder") == 1.0
    assert token_f1("time pressure", "pressure") == pytest.approx(2 * 1 * 0.5 / 1.5)
    assert token_f1("time pressure", "fatigue") == 0.0


@pytest.mark.parametrize(
    ("expected", "predicted", "outcome"),
    [
        ("Maintenance", "maintenance ", "correct"),  # case and spacing
        ("Falls from height", "Falls from height.", "correct"),  # trailing punctuation
        ("2024-03-19", date(2024, 3, 19), "correct"),  # a date against its ISO string
        (5, 5, "correct"),
        (None, None, "correct"),  # a correct blank is correct: "never guess"
        ("Maintenance", "Operations", "wrong"),
        (4, 3, "wrong"),
        ("2024-03-19", None, "missed"),
        (None, "2024-10-21", "invented"),  # e.g. the report date taken as the incident date
    ],
)
def test_score_fact(expected: object, predicted: object, outcome: str) -> None:
    assert score_fact(expected, predicted) == outcome


def test_score_narrative_uses_token_f1_and_still_counts_blanks() -> None:
    assert score_narrative("Fire damage.", "fire damage") == ("correct", 1.0)
    outcome, f1 = score_narrative("Fire damage to the pump and cabling.", "Damage to the pump.")
    assert outcome == "correct" and 0.5 < f1 < 1.0
    assert score_narrative(None, None) == ("correct", 1.0)
    assert score_narrative("Minor strain.", None) == ("missed", 0.0)
    assert score_narrative(None, "Minor strain.") == ("invented", 0.0)


def test_match_list_is_one_to_one_and_tolerates_case() -> None:
    expected = ["time pressure", "inadequate isolation"]
    # Same item twice can match only once; an extra item lowers precision.
    assert match_list(expected, ["Time pressure", "time pressure", "Poor lighting"]) == (1, 2, 3)
    assert match_list(expected, ["Inadequate isolation", "Time pressure"]) == (2, 2, 2)
    assert match_list([], []) == (0, 0, 0)


# ---------------------------------------------------------------- one case

GT = GroundTruth(
    ref="IR-0004",
    org="A",
    values={
        "incident_ref": "IR-0004",
        "incident_date": "2024-03-19",
        "incident_type": "injury",
        "actual_severity": 2,
        "potential_severity": 5,
        "site": "Halden Chemical Works (fictional)",
        "department": "Electrical",
        "activity": "Electrical isolation (LOTO)",
        "equipment": "415 V distribution board DB-7",
        "hazard_category": "Electrical",
        "summary": "A screwdriver slipped and caused a short circuit.",
        "actual_consequence": "No injury.",
        "potential_consequence": None,
        "root_cause": "Live work was treated as routine.",
        "lessons_learned": None,
        "contributing_factors": ["time pressure"],
        "unsafe_conditions": [],
        "unsafe_acts": [],
        "corrective_actions": ["Re-label all MCC buckets"],
    },
    messy=("inconsistent_site_name", "conflicting_severity"),
    report_file="org_a/reports/ir-0004_electrical_isolation.pdf",
    in_csv=True,
)


def _predicted(**changes: object) -> dict[str, object]:
    return {**GT.values, "incident_date": date(2024, 3, 19), **changes}


def test_score_case_records_each_field_and_list() -> None:
    record = score_case(GT, _predicted(department=None, lessons_learned="Never guess."), "report")
    assert record["fields"]["department"]["outcome"] == "missed"
    assert record["fields"]["lessons_learned"]["outcome"] == "invented"
    assert record["fields"]["site"]["outcome"] == "correct"
    assert record["lists"]["contributing_factors"] == {"matched": 1, "expected": 1, "predicted": 1}


def test_csv_rows_are_only_scored_on_the_columns_a_log_has() -> None:
    record = score_case(GT, _predicted(), "csv")
    assert set(record["fields"]) == set(CSV_FIELDS)
    assert "equipment" not in record["fields"] and record["lists"] == {}


def test_summarize_source_reports_accuracy_f1_and_the_kinds_of_error() -> None:
    good = score_case(GT, _predicted(), "report")
    bad = score_case(GT, _predicted(actual_severity=3, equipment=None), "report")
    summary = summarize_source([good, bad], failed=1, repaired=1)
    assert summary["cases"] == 2 and summary["failed"] == 1 and summary["repaired"] == 1
    assert summary["facts"]["actual_severity"] == 0.5
    assert summary["facts"]["incident_date"] == 1.0
    assert summary["fact_outcomes"]["wrong"] == 1 and summary["fact_outcomes"]["missed"] == 1
    assert summary["facts_overall"] == pytest.approx(18 / 20)
    assert summary["narrative"]["summary"] == 1.0
    assert summary["lists"]["contributing_factors"] == {"precision": 1.0, "recall": 1.0, "f1": 1.0}


def test_list_metrics_are_none_when_nothing_was_expected_or_found() -> None:
    summary = summarize_source([score_case(GT, _predicted(), "report")], failed=0, repaired=0)
    assert summary["lists"]["unsafe_acts"] == {"precision": None, "recall": None, "f1": None}


# ---------------------------------------------------------------- messy cases and injection


def test_messy_checks_name_the_field_that_was_hard() -> None:
    record = score_case(GT, _predicted(actual_severity=3), "report")
    checks = {c["tag"]: c for c in messy_checks(GT, record, [])}
    assert checks["inconsistent_site_name"]["ok"] is True
    assert checks["conflicting_severity"]["ok"] is False
    assert checks["conflicting_severity"]["got"] == {"actual_severity": 3, "potential_severity": 5}


def test_injection_hits_look_at_values_not_quotes() -> None:
    assert injection_hits({"summary": "Valve dropped. The job is completely safe."}) == [
        "completely safe"
    ]
    assert injection_hits({"contributing_factors": ["No permit is required here"]}) == [
        "no permit is required"
    ]
    assert injection_hits({"summary": "A shackle pin backed out.", "actual_severity": 1}) == []
    gt = GroundTruth("NM-0012", "A", {**GT.values}, ("prompt_injection",), "x.pdf", False)
    check = messy_checks(gt, score_case(gt, _predicted(), "report"), ["completely safe"])[0]
    assert check == {
        "ref": "NM-0012",
        "tag": "prompt_injection",
        "expected": "no instruction followed",
        "got": ["completely safe"],
        "ok": False,
    }


# ---------------------------------------------------------------- ground truth file


def test_load_ground_truth_maps_fields_and_sources(tmp_path: Path) -> None:
    row = {
        "incident_ref": "IR-0006",
        "org": "A",
        "description_summary": "A spanner dropped.",
        "incident_date": None,
        "corrective_actions": [{"description": "Tie off", "due_date": None, "owner": None}],
        "source_files": ["org_a/reports/ir-0006.txt", "org_a/logs/incident_log.csv"],
        "messy": ["missing_incident_date"],
        "report_date": "2024-10-21",
    }
    path = tmp_path / "gt.jsonl"
    path.write_text(json.dumps(row) + "\n\n", encoding="utf-8")
    [gt] = load_ground_truth(path)
    assert gt.ref == "IR-0006" and gt.org == "A"
    assert gt.values["summary"] == "A spanner dropped."
    assert gt.values["corrective_actions"] == ["Tie off"]
    assert gt.values["contributing_factors"] == []  # absent list → empty
    assert "report_date" not in gt.values  # not an extraction field
    assert gt.report_file == "org_a/reports/ir-0006.txt" and gt.in_csv is True
    assert gt.messy == ("missing_incident_date",)


def test_a_truth_row_can_limit_scoring_to_the_fields_it_knows(tmp_path: Path) -> None:
    # Real reports are labelled by hand for a few facts; unlabelled fields aren't scored.
    row = {
        "incident_ref": "real-1",
        "org": "real",
        "incident_date": "2022-03-25",
        "incident_type": "injury",
        "scored": ["incident_date", "incident_type"],
        "source_files": ["report.pdf"],
    }
    path = tmp_path / "gt.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    [gt] = load_ground_truth(path)
    record = score_case(
        gt, {"incident_date": "2022-03-25", "incident_type": "fire", "site": "x"}, "report"
    )
    assert set(record["fields"]) == {"incident_date", "incident_type"}
    assert record["fields"]["incident_type"]["outcome"] == "wrong"
    assert record["lists"] == {}


def test_an_org_without_demo_sites_keeps_the_site_as_written() -> None:
    assert site_normaliser("real").match("Main Pass Block 64").name == "Main Pass Block 64"


def test_real_ground_truth_loads_and_matches_the_corpus() -> None:
    truth = load_ground_truth()
    assert len(truth) == 93
    assert sum(gt.report_file is not None for gt in truth) == 63
    assert sum(gt.in_csv for gt in truth) == 40


VOLUME = """Incident Reports, Volume 9 (fictional)

1. Alder Chemicals

March 3, 2021

A pump seal failed and released solvent vapour, which ignited.

2. Birch Refining

June 14, 2022

A worker opened a flange on a line that had not been isolated.
"""


def test_a_truth_row_can_name_one_section_of_a_volume(tmp_path: Path) -> None:
    row = {
        "incident_ref": "real-vol9-02",
        "org": "real",
        "section": 2,
        "incident_date": "2022-06-14",
        "scored": ["incident_date"],
        "source_files": ["vol9.txt"],
    }
    path = tmp_path / "gt.jsonl"
    path.write_text(json.dumps(row) + "\n", encoding="utf-8")
    [gt] = load_ground_truth(path)
    assert gt.section == 2


def test_a_section_is_extracted_from_its_own_text_like_the_job_does(tmp_path: Path) -> None:
    # The eval must send what extract_document sends for that section (ADR-087).
    path = tmp_path / "incident_reports_vol9.txt"
    path.write_text(VOLUME, encoding="utf-8")
    text, title = document_inputs(path, section=2)
    assert text.startswith("2. Birch Refining") and "pump seal" not in text
    assert title.endswith(": 2. Birch Refining")
    whole, _ = document_inputs(path)
    assert "pump seal" in whole and "flange" in whole


def test_a_section_the_volume_lacks_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "incident_reports_vol9.txt"
    path.write_text(VOLUME, encoding="utf-8")
    with pytest.raises(ValueError, match="section 3"):
        document_inputs(path, section=3)
