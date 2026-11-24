"""PDF text with page numbers and font-size based heading detection (PyMuPDF)."""

from collections import Counter
from dataclasses import dataclass
from typing import Any

import pymupdf

from app.ingestion.extractors.headings import is_standalone_line, numbered_heading_level
from app.ingestion.text import join_wrapped_lines, normalize
from app.ingestion.types import Block, ExtractedDocument, IngestionError

_BOLD = 1 << 4  # PyMuPDF span flag


@dataclass
class _Line:
    text: str
    size: float
    bold: bool
    page: int
    block_no: int
    # Geometry, as fractions of the page: used to spot margins and wrapped lines.
    top: float = 0.0
    bottom: float = 0.0
    right: float = 0.0


def _read_lines(pdf: pymupdf.Document) -> list[_Line]:
    lines: list[_Line] = []
    for page_index in range(1, pdf.page_count + 1):
        page: Any = pdf[page_index - 1]  # PyMuPDF ships without full type hints
        data = page.get_text("dict", sort=True)
        width, height = float(page.rect.width), float(page.rect.height)
        for block_no, block in enumerate(data.get("blocks", [])):
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                if not spans:
                    continue
                text = normalize("".join(s["text"] for s in spans))
                if text:
                    lines.append(
                        _Line(
                            text=text,
                            size=round(max(s["size"] for s in spans), 1),
                            bold=all(s["flags"] & _BOLD for s in spans),
                            page=page_index,
                            block_no=block_no,
                            top=line["bbox"][1] / height,
                            bottom=line["bbox"][3] / height,
                            right=line["bbox"][2] / width,
                        )
                    )
    return lines


def _body_size(lines: list[_Line]) -> float:
    """The most common font size, weighted by characters: that's the body text."""
    weights: Counter[float] = Counter()
    for line in lines:
        weights[line.size] += len(line.text)
    return weights.most_common(1)[0][0]


def _heading_level(line: _Line, body: float, big_sizes: list[float]) -> int | None:
    if len(line.text) > 100 or line.text.endswith("."):
        return None
    numbered = numbered_heading_level(line.text)
    if line.size >= body * 1.15:
        # Bigger fonts are higher-level headings: rank among the distinct large sizes.
        return numbered or (big_sizes.index(line.size) + 1)
    if numbered and (line.bold or line.size >= body):
        return numbered
    if line.bold and len(line.text) <= 60 and line.size >= body:
        return 3
    return None


def extract_pdf(data: bytes) -> ExtractedDocument:
    with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
        lines = _read_lines(pdf)
        page_count = pdf.page_count
        native_title = (pdf.metadata or {}).get("title") or None

    if not lines:
        raise IngestionError(
            "No extractable text found. The PDF may be scanned images (OCR is not supported yet)."
        )

    body = _body_size(lines)
    # Running headers/footers: small text in the top or bottom margin band. This also
    # catches single-page documents, where repetition across pages can't be used.
    lines = [
        ln for ln in lines if not (ln.size < body * 0.9 and (ln.bottom < 0.07 or ln.top > 0.93))
    ]
    full_width = max((ln.right for ln in lines), default=1.0)
    big_sizes = sorted({line.size for line in lines if line.size >= body * 1.15}, reverse=True)

    blocks: list[Block] = []
    paragraph: list[_Line] = []

    def flush() -> None:
        if paragraph:
            blocks.append(
                Block(
                    "paragraph",
                    join_wrapped_lines([p.text for p in paragraph]),
                    page=paragraph[0].page,
                )
            )
            paragraph.clear()

    previous: _Line | None = None
    previous_standalone = False
    for line in lines:
        # A line that follows one running (almost) to the right margin, in the same
        # block, is a wrapped continuation, even if it happens to look like "Date: ...".
        continues = (
            previous is not None
            and previous.right >= full_width * 0.9
            and previous.block_no == line.block_no
            and previous.page == line.page
        )
        level = None if continues else _heading_level(line, body, big_sizes)
        if level is not None:
            flush()
            blocks.append(Block("heading", line.text, page=line.page, level=level))
            previous, previous_standalone = line, False
            continue
        if continues and previous_standalone:
            blocks[-1].text = join_wrapped_lines([blocks[-1].text, line.text])
            previous = line
            continue
        if is_standalone_line(line.text) and not continues:
            flush()
            blocks.append(Block("paragraph", line.text.lstrip("-•* ").strip(), page=line.page))
            previous, previous_standalone = line, True
            continue
        previous, previous_standalone = line, False
        # A new PyMuPDF block (or page) starts a new paragraph.
        if paragraph and (
            line.block_no != paragraph[-1].block_no or line.page != paragraph[-1].page
        ):
            flush()
        paragraph.append(line)
    flush()

    return ExtractedDocument(blocks=blocks, page_count=page_count, native_title=native_title)
