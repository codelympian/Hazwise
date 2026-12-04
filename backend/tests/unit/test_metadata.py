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
