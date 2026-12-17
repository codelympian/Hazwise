import pytest

from app.db.models.document import FileType
from app.ingestion.metadata import extract_metadata, parse_date
from app.ingestion.types import Block, ExtractedDocument


def _doc(*lines: str, title: str = "Incident Investigation Report IR-0007") -> ExtractedDocument:
    return ExtractedDocument(
        blocks=[Block("heading", title, level=1), *[Block("paragraph", ln) for ln in lines]]
    )


def test_labelled_fields_are_extracted_verbatim_with_evidence() -> None:
    meta = extract_metadata(
        _doc(
            "Date of Incident: 2024-03-19",
            "Site: Kestrel Bay Refinery (fictional)",
            "Actual Severity: 3",
            "Hazard Category: Electrical",
        ),
        FileType.TXT,
        "ir-0007.txt",
    )
    assert meta["incident_date"] == {
        "value": "2024-03-19",
        "provenance": "extracted",
        "evidence": "Date of Incident: 2024-03-19",
    }
    assert meta["site"]["value"] == "Kestrel Bay Refinery (fictional)"
    assert meta["severity"]["value"] == 3
    assert meta["category"]["value"] == "Electrical"
    assert meta["title"]["provenance"] == "extracted"


def test_missing_fields_are_unavailable_never_invented() -> None:
    meta = extract_metadata(_doc("Some narrative without any labels."), FileType.TXT, "x.txt")
    for name in ("incident_date", "site", "severity", "department", "equipment"):
        assert meta[name] == {"value": None, "provenance": "unavailable"}


def test_specific_date_label_wins_over_report_date() -> None:
    meta = extract_metadata(
        _doc("Report Date: 2024-04-01", "Date of Incident: 2024-03-19"), FileType.TXT, "x.txt"
    )
    assert meta["incident_date"]["value"] == "2024-03-19"
    assert meta["report_date"]["value"] == "2024-04-01"


def test_unparseable_date_is_kept_raw_not_guessed() -> None:
    meta = extract_metadata(_doc("Date of Incident: sometime last spring"), FileType.TXT, "x.txt")
    assert meta["incident_date"]["value"] == "sometime last spring"
    assert meta["incident_date"]["parsed"] is None


def test_conflicting_severity_statements_are_flagged() -> None:
    meta = extract_metadata(
        _doc(
            "Actual Severity: 2",
            "The event was initially classified as severity 3 by the supervisor.",
        ),
        FileType.TXT,
        "x.txt",
    )
    assert meta["severity"]["value"] == 2  # the labelled field, not the narrative
    assert meta["severity"]["conflict"] == [2, 3]


def test_document_type_inferred_from_title() -> None:
    meta = extract_metadata(_doc("Body.", title="Near Miss Report NM-0003"), FileType.TXT, "x.txt")
    assert meta["document_type"]["value"] == "near_miss"
    assert meta["document_type"]["provenance"] == "inferred"


def test_csv_document_type_from_columns() -> None:
    doc = ExtractedDocument(
        blocks=[Block("record", "x")], columns=["action_id", "action", "owner", "due_date"]
    )
    meta = extract_metadata(doc, FileType.CSV, "corrective_actions.csv")
    assert meta["document_type"]["value"] == "corrective_action_log"


def test_date_formats() -> None:
    assert str(parse_date("14 March 2025")) == "2025-03-14"
    assert str(parse_date("14th March 2025")) == "2025-03-14"
    assert str(parse_date("2025-03-14")) == "2025-03-14"
    assert parse_date("not a date") is None


def _doc_type(title: str, *lines: str) -> str:
    meta = extract_metadata(_doc(*lines, title=title), FileType.PDF, "x.pdf")
    return str(meta["document_type"]["value"])


def test_a_regulator_panel_report_on_a_fatality_is_an_incident_report() -> None:
    # Real-document brief item 5: this cover was typed `other`, so it was never extracted.
    cover = (
        "BSEE PANEL REPORT 2024-01",
        "Investigation of March 25, 2022, Hydraulic Workover Unit Failure Fatality",
        "Main Pass Block 64 Platform #19",
    )
    assert _doc_type("PANEL REPORT", *cover) == "incident_report"


@pytest.mark.parametrize(
    ("title", "body"),
    [
        ("Accident Investigation: Crane Boom Strike", "The boom struck the pipe rack."),
        ("Final Report", "Investigation into the explosion at the Ashby depot on 4 May."),
        ("Incident Reports, Volume 4", "1. Company A, 2 June: a release of ammonia."),
    ],
)
def test_more_incident_report_wording_is_recognised(title: str, body: str) -> None:
    assert _doc_type(title, body) == "incident_report"


@pytest.mark.parametrize(
    ("title", "body", "expected"),
    [
        ("Incident Investigation Procedure", "Steps for the investigating team.", "procedure"),
        ("Near Miss Reporting Procedure", "How to report a near miss.", "procedure"),
        ("Safe Work Procedure", "This covers the investigation of incidents on site.", "procedure"),
        ("Hot Work Permit", "Investigation of any fire must start within 24 hours.", "permit"),
    ],
)
def test_procedures_and_permits_that_mention_investigation_keep_their_type(
    title: str, body: str, expected: str
) -> None:
    assert _doc_type(title, body) == expected
