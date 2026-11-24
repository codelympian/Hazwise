"""DOCX text in reading order, with heading styles and tables (python-docx)."""

import io
import re

import docx
from docx.document import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph

from app.ingestion.extractors.headings import numbered_heading_level
from app.ingestion.text import normalize
from app.ingestion.types import Block, ExtractedDocument

_HEADING_STYLE = re.compile(r"^Heading (\d)$")


def _iter_body(document: DocxDocument) -> list[Paragraph | Table]:
    """Paragraphs and tables interleaved, in document order (python-docx lists them separately)."""
    items: list[Paragraph | Table] = []
    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            items.append(Paragraph(child, document))
        elif tag == "tbl":
            items.append(Table(child, document))
    return items


def _table_blocks(table: Table) -> list[Block]:
    """One block per data row, labelled with the header: 'Step: Isolate pump; Hazard: ...'."""
    rows = [[normalize(cell.text) for cell in row.cells] for row in table.rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        return []
    header = rows[0]
    if len(rows) == 1:  # a one-row table has no header to label with
        return [Block("table_row", "; ".join(dict.fromkeys(v for v in header if v)))]
    blocks = []
    for row in rows[1:]:
        if len(row) == len(header):
            parts = [
                f"{h}: {v}" if h and h != v else v for h, v in zip(header, row, strict=True) if v
            ]
        else:
            parts = [v for v in row if v]
        # Merged cells repeat their text across columns; drop exact repeats.
        text = "; ".join(dict.fromkeys(parts))
        if text:
            blocks.append(Block("table_row", text))
    return blocks


def extract_docx(data: bytes) -> ExtractedDocument:
    document = docx.Document(io.BytesIO(data))
    blocks: list[Block] = []
    for item in _iter_body(document):
        if isinstance(item, Table):
            blocks.extend(_table_blocks(item))
            continue
        text = normalize(item.text)
        if not text:
            continue
        style = item.style.name if item.style is not None else ""
        match = _HEADING_STYLE.match(style or "")
        if style == "Title":
            blocks.append(Block("heading", text, level=1))
        elif match:
            blocks.append(Block("heading", text, level=int(match.group(1))))
        elif (level := numbered_heading_level(text)) is not None and len(text) <= 90:
            blocks.append(Block("heading", text, level=level))
        else:
            blocks.append(Block("paragraph", text))

    title = document.core_properties.title or None
    return ExtractedDocument(blocks=blocks, page_count=None, native_title=title)
