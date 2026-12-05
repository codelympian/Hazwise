"""Evidence spans and computed confidence (spec §5.5): never self-reported by the model."""

import uuid
from datetime import date

import pytest

from app.incidents.evidence import SourceChunk, confidence_for, evidence_for, locate

C1, C2 = uuid.uuid4(), uuid.uuid4()
CHUNKS = [
    SourceChunk(
        C1,
        "Report No: IR-0038\nDate of Incident: 19 August 2024\n"
        "Site: Kestrel Bay Ref. (fictional)\nIncident Type: property damage incident\n"
        "Actual Severity: 3\n4.2 Contributing Factors\n- Deferred maintenance",
        page=1,
    ),
    SourceChunk(C2, "7. Corrective Actions\nAction: Train permit issuers – SIMOPS matrix", page=2),
]


def test_locates_a_quote_ignoring_case_and_line_breaks() -> None:
    found = locate("date of incident:   19 AUGUST\n2024", CHUNKS)
    assert found is not None
    assert (found.chunk_id, found.page) == (C1, 1)


def test_locates_across_dash_variants() -> None:
    # PDF text often turns "-" into an en dash; the quote still counts as verbatim.
    found = locate("Train permit issuers - SIMOPS matrix", CHUNKS)
    assert found is not None and found.chunk_id == C2


def test_a_quote_not_in_the_document_is_not_located() -> None:
    assert locate("Actual Severity: 5", CHUNKS) is None
    assert locate("", CHUNKS) is None
    assert locate(None, CHUNKS) is None


@pytest.mark.parametrize(
    ("value", "quote", "expected"),
    [
        ("Kestrel Bay Ref. (fictional)", "Site: Kestrel Bay Ref. (fictional)", "high"),
        (date(2024, 8, 19), "Date of Incident: 19 August 2024", "high"),  # other format
        (3, "Actual Severity: 3", "high"),
        ("property_damage", "Incident Type: property damage incident", "high"),
        ("Deferred maintenance", "- Deferred maintenance", "high"),
        # Found in the document, but the value isn't written in the quote: inferred.
        ("Kestrel Bay Refinery (fictional)", "Site: Kestrel Bay Ref. (fictional)", "medium"),
        (4, "Actual Severity: 3", "medium"),
        # No quote, or a quote that isn't in the document.
        ("Deferred maintenance", None, "low"),
        (5, "Actual Severity: 5", "low"),
    ],
)
def test_confidence(value: object, quote: str | None, expected: str) -> None:
    assert confidence_for(value, quote, locate(quote, CHUNKS)) == expected


def test_severity_digit_must_stand_alone() -> None:
    # "3" inside "IR-0038" is not evidence for severity 3.
    assert confidence_for(3, "Report No: IR-0038", locate("Report No: IR-0038", CHUNKS)) == "medium"


def test_evidence_for_records_where_the_quote_is() -> None:
    assert evidence_for(3, "Actual Severity: 3", CHUNKS) == {
        "quote": "Actual Severity: 3",
        "chunk_id": str(C1),
        "page": 1,
        "confidence": "high",
    }
    assert evidence_for(3, None, CHUNKS) == {
        "quote": None,
        "chunk_id": None,
        "page": None,
        "confidence": "low",
    }
