from app.ingestion.clean import clean_blocks
from app.ingestion.extractors.csv_extractor import extract_csv
from app.ingestion.extractors.docx_extractor import extract_docx
from app.ingestion.extractors.pdf import extract_pdf
from app.ingestion.extractors.txt import extract_txt
from app.ingestion.structure import build_sections
from tests.factories import SAMPLE_TXT, make_docx, make_pdf


def test_pdf_keeps_pages_and_detects_headings_by_font_size() -> None:
    body = "Gas testing was carried out before the hot work started on the pipe rack."
    data = make_pdf(
        [
            [("Incident Report IR-1", 18, True), ("1 Summary", 13, True), (body, 10, False)],
            [("2 Root Cause", 13, True), ("The permit checklist missed the drains.", 10, False)],
        ]
    )
    doc = extract_pdf(data)
    headings = [(b.text, b.page) for b in doc.blocks if b.kind == "heading"]
    assert ("Incident Report IR-1", 1) in headings
    assert ("1 Summary", 1) in headings
    assert ("2 Root Cause", 2) in headings
    paragraph = next(b for b in doc.blocks if b.text.startswith("The permit"))
    assert paragraph.page == 2
    assert doc.page_count == 2


def test_pdf_repeated_footer_is_removed() -> None:
    bodies = ["Gas testing came first.", "Then the permit was issued.", "Work started at noon."]
    pages = [
        [(body, 10, False), (f"ACME Confidential - Page {n}", 10, False)]
        for n, body in enumerate(bodies, 1)
    ]
    doc = extract_pdf(make_pdf(pages))
    cleaned = clean_blocks(doc.blocks, doc.page_count)
    assert not any("Confidential" in b.text for b in cleaned)
    assert [b.text for b in cleaned] == bodies


def test_docx_reads_heading_styles_and_tables_in_order() -> None:
    def build(d):  # type: ignore[no-untyped-def]
        d.add_heading("JSA: Pump seal", level=0)
        d.add_heading("Steps", level=1)
        table = d.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Step", "Control"
        row = table.add_row().cells
        row[0].text, row[1].text = "Isolate pump", "LOTO with test-before-touch"
        d.add_paragraph("Reviewed at the toolbox talk.")

    doc = extract_docx(make_docx(build))
    kinds = [(b.kind, b.text) for b in doc.blocks]
    assert kinds[0] == ("heading", "JSA: Pump seal")
    assert ("heading", "Steps") in kinds
    assert ("table_row", "Step: Isolate pump; Control: LOTO with test-before-touch") in kinds
    # The table appears before the paragraph that follows it in the document.
    assert kinds.index(
        ("table_row", "Step: Isolate pump; Control: LOTO with test-before-touch")
    ) < kinds.index(("paragraph", "Reviewed at the toolbox talk."))


def test_txt_detects_underlined_and_numbered_headings() -> None:
    doc = extract_txt(SAMPLE_TXT)
    headings = [(b.text, b.level) for b in doc.blocks if b.kind == "heading"]
    assert headings[0] == ("Near Miss Report NM-9001", 1)
    assert ("1. Summary", 1) in headings
    assert any(b.text == "Site: Test Site (fictional)" for b in doc.blocks)


def test_txt_decodes_legacy_encodings() -> None:
    doc = extract_txt("Café area: no hot work\n".encode("cp1252"))
    assert doc.blocks[0].text.startswith("Café")


def test_csv_one_row_is_one_record_labelled_by_id_column() -> None:
    doc = extract_csv(b"incident_ref,site,severity\nIL-0001,North,3\nIL-0002,South,2\n")
    assert [b.kind for b in doc.blocks] == ["record", "record"]
    assert doc.blocks[0].fields["_label"] == "IL-0001"
    assert "site: North" in doc.blocks[0].text
    sections = build_sections(doc.blocks, "Incident log")
    assert [s.path for s in sections] == [("IL-0001",), ("IL-0002",)]


def test_sections_follow_heading_hierarchy() -> None:
    doc = extract_pdf(
        make_pdf(
            [
                [
                    ("Report X", 18, True),
                    ("4 Root Cause Analysis", 13, True),
                    ("4.1 Root Cause", 11, True),
                    ("Checklist gap.", 10, False),
                    ("4.2 Contributing Factors", 11, True),
                    ("Time pressure.", 10, False),
                ]
            ]
        )
    )
    paths = [s.path for s in build_sections(doc.blocks, "Report X")]
    assert ("4 Root Cause Analysis", "4.1 Root Cause") in paths
    assert ("4 Root Cause Analysis", "4.2 Contributing Factors") in paths
