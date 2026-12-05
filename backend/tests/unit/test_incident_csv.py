"""CSV log importers: parsed deterministically, validated like LLM output."""

from datetime import date

import pytest

from app.incidents.csv_import import (
    CsvFormatError,
    parse_corrective_action_log,
    parse_incident_log,
)

LOG_HEADER = (
    "incident_ref,incident_date,site,department,activity,incident_type,description,"
    "actual_severity,potential_severity,root_cause,status\n"
)


def _log(*rows: str) -> bytes:
    # utf-8-sig adds a byte-order mark, as Excel does when saving CSV.
    return (LOG_HEADER + "".join(r + "\n" for r in rows)).encode("utf-8-sig")


def test_parses_incident_log_rows_with_row_level_evidence() -> None:
    rows = parse_incident_log(
        _log(
            "IL-0001,2024-12-19,Northmoor Gas Terminal (fictional),Projects,"
            '"Lifting operations (crane)",injury,"A valve was lifted.",2,5,'
            "Rigging inspection was not recorded.,closed"
        )
    )
    assert len(rows) == 1
    row = rows[0]
    assert row.error is None and row.extraction is not None
    ex = row.extraction
    assert (row.row, ex.incident_ref.value, ex.incident_date.value) == (
        1,
        "IL-0001",
        date(2024, 12, 19),
    )
    assert ex.incident_type.value == "injury"
    assert (ex.actual_severity.value, ex.potential_severity.value) == (2, 5)
    assert ex.summary.value == "A valve was lifted."
    assert ex.root_cause.value == "Rigging inspection was not recorded."
    assert ex.equipment.value is None  # not a log column
    assert row.evidence["actual_severity"] == {
        "quote": "actual_severity: 2",
        "row": 1,
        "column": "actual_severity",
        "confidence": "high",
    }
    assert "equipment" not in row.evidence


def test_blank_date_stays_missing() -> None:
    (row,) = parse_incident_log(
        _log("IR-0006,,Halden Chemical Works (fictional),Ops,Work,injury,x,2,4,y,closed")
    )
    assert row.extraction is not None
    assert row.extraction.incident_date.value is None


def test_a_bad_row_fails_alone_and_names_the_field() -> None:
    rows = parse_incident_log(
        _log(
            "IL-0002,2025-10-01,Site,Ops,Work,fire,x,9,5,y,closed",  # severity out of range
            "IL-0003,not a date,Site,Ops,Work,fire,x,2,5,y,closed",
            "IL-0004,2025-10-02,Site,Ops,Work,fire,x,2,5,y,closed",
        )
    )
    assert [r.row for r in rows] == [1, 2, 3]
    assert rows[0].extraction is None and "actual_severity" in (rows[0].error or "")
    assert rows[1].extraction is None and "incident_date" in (rows[1].error or "")
    assert rows[2].error is None


def test_missing_columns_reject_the_file() -> None:
    with pytest.raises(CsvFormatError, match="incident_ref"):
        parse_incident_log(b"date,site\n2024-01-01,X\n")


def test_parses_corrective_action_log() -> None:
    data = (
        b"action_id,incident_ref,action,owner,due_date,status\n"
        b"CA-0001,IR-0001,Install gas detector,HSE Advisor,2024-10-18,in_progress\n"
        b"CA-0002,IR-0001,Train issuers,,2024-11-17,In Progress\n"
        b"CA-0003,IR-0002,,Owner,2024-11-17,closed\n"
        b"CA-0004,IR-0002,Fix it,Owner,soon,closed\n"
    )
    rows = parse_corrective_action_log(data)
    first, second, blank, bad_date = rows
    assert (first.action_ref, first.incident_ref, first.description) == (
        "CA-0001",
        "IR-0001",
        "Install gas detector",
    )
    assert (first.owner, first.due_date, first.status, first.error) == (
        "HSE Advisor",
        date(2024, 10, 18),
        "in_progress",
        None,
    )
    assert (second.owner, second.status) == (None, "in_progress")
    assert blank.error is not None and "action" in blank.error
    assert bad_date.error is not None and "due_date" in bad_date.error


def test_corrective_action_log_requires_its_columns() -> None:
    with pytest.raises(CsvFormatError, match="action_id"):
        parse_corrective_action_log(b"incident_ref,action\nIR-1,x\n")
