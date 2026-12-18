"""Splitting a volume of several incident reports into one section per incident
(real-document brief, item 11; ADR-087).

A volume such as a CSB "Incident Reports" collection lays each incident out as
"N. Company", then its date, then "Incident Summary". Ordinary reports also number
their headings ("1. Summary"), but no date follows, so they must not split.
"""

from pathlib import Path

import pytest

from app.db.models.document import FileType
from app.evaluation.extraction import load_ground_truth
from app.incidents.source import document_blocks, document_text, render_blocks, report_sections
from app.ingestion.types import Block

SYNTHETIC = Path(__file__).resolve().parents[3] / "data" / "synthetic"


def h(text: str, page: int) -> Block:
    return Block("heading", text, page=page, level=1)


def p(text: str, page: int) -> Block:
    return Block("paragraph", text, page=page)


VOLUME = [
    h("INCIDENT REPORTS", 1),
    h("Summary", 2),
    p("This volume covers two incidents at fictional sites.", 2),
    h("1. Alder Chemicals", 3),
    h("March 3, 2021", 3),
    h("Incident Summary", 3),
    p("A pump seal failed and released solvent vapour, which ignited.", 3),
    h("Probable Cause", 4),
    p("The seal was past its replacement interval.", 4),
    h("2. Birch Refining", 5),
    h("June 14, 2022", 5),
    h("Incident Summary", 5),
    p("A worker opened a flange on a line that had not been isolated.", 5),
    h("Probable Cause", 6),
    p("The isolation list missed a bypass valve.", 6),
]


def test_a_volume_splits_into_one_section_per_numbered_dated_incident() -> None:
    sections = report_sections(VOLUME)
    assert [(s.number, s.heading) for s in sections] == [
        (1, "1. Alder Chemicals"),
        (2, "2. Birch Refining"),
    ]
    assert [(s.page_start, s.page_end) for s in sections] == [(3, 4), (5, 6)]
    first, second = sections
    assert "pump seal" in first.text and "bypass valve" not in first.text
    assert "bypass valve" in second.text and "pump seal" not in second.text
    assert "fictional sites" not in first.text  # the volume's own summary belongs to none


def test_a_section_reads_like_the_whole_document_text() -> None:
    first = report_sections(VOLUME)[0]
    assert first.text == render_blocks(VOLUME[3:9])
    assert first.text.startswith("1. Alder Chemicals\n\nMarch 3, 2021\n\nIncident Summary\n")


def test_numbered_headings_without_a_date_do_not_split() -> None:
    report = [
        h("1. Summary", 1),
        p("Grinding sparks ignited residue in a drain.", 1),
        h("2. Sequence of Events", 1),
        p("The permit was issued at 08:00.", 1),
    ]
    assert report_sections(report) == []


def test_one_dated_section_is_not_a_volume() -> None:
    assert report_sections(VOLUME[:9]) == []


@pytest.mark.parametrize("numbers", [("1", "3"), ("2", "1")])
def test_numbers_out_of_sequence_do_not_split(numbers: tuple[str, str]) -> None:
    blocks = [
        h(f"{numbers[0]}. Alder Chemicals", 1),
        h("March 3, 2021", 1),
        p("A pump seal failed.", 1),
        h(f"{numbers[1]}. Birch Refining", 2),
        h("June 14, 2022", 2),
        p("A flange was opened.", 2),
    ]
    assert report_sections(blocks) == []


def test_no_synthetic_report_splits() -> None:
    files = sorted({g.report_file for g in load_ground_truth() if g.report_file})
    assert files
    for name in files:
        path = SYNTHETIC / name
        blocks = document_blocks(path.read_bytes(), FileType(path.suffix.lstrip(".").lower()))
        assert report_sections(blocks) == [], name


def test_the_whole_document_text_is_unchanged() -> None:
    # document_text now renders through render_blocks; it must read as before.
    name = sorted({g.report_file for g in load_ground_truth() if g.report_file})[0]
    path = SYNTHETIC / name
    file_type = FileType(path.suffix.lstrip(".").lower())
    blocks = document_blocks(path.read_bytes(), file_type)
    assert document_text(path.read_bytes(), file_type) == render_blocks(blocks)
