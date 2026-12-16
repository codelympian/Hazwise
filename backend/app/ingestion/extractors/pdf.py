"""PDF text with page numbers and font-size based heading detection (PyMuPDF).

Footnotes (ADR-080): small text at the foot of a page that starts with a marker is
taken out of the text flow and put back, labelled "Footnote a: ...", at the end of the
section, so it can't split a sentence that runs on to the next page. Superscript
letter markers ("2024.d") are removed from the body text.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from typing import Any

import pymupdf

from app.ingestion.extractors.headings import is_standalone_line, numbered_heading_level
from app.ingestion.text import PAGE_NUMBER, join_wrapped_lines, normalize
from app.ingestion.types import Block, ExtractedDocument, IngestionError

_SUPERSCRIPT = 1  # PyMuPDF span flags
_BOLD = 1 << 4
# A superscript footnote marker: one letter, or several with commas ("a,b"). Not digits,
# which are also units and powers ("m3"), and not ordinals ("21st"), which have two letters.
_MARKER = re.compile(r"^[a-z](?:,\s?[a-z])*,?$")
# A footnote's first line: a marker, then the start of a sentence ("a The code...",
# "cThe station...", "12 See..."). A wrapped line of a note starts mid-sentence instead
# ("a person to...", "2019, 2022..."), and a digit marker is never part of a longer number.
_NOTE_START = re.compile(r"^(?P<mark>[a-z]|\d{1,3}(?!\d)|[*†‡§¶])\s?(?=[A-Z\"\u201c\u2018'(\[])")
_ENDS_SENTENCE = re.compile(r"[.!?:;\"\u201d\u2019)\]]$")
_TOP_MARGIN, _BOTTOM_MARGIN = 0.07, 0.93  # fractions of the page height
_FOOT_OF_PAGE = 0.5  # footnotes start in the bottom half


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
    lead: str | None = None  # a superscript marker the line started with
    # The size most of the line's characters use. `size` is the largest, which suits
    # headings; a footnote line with a body-size formula in it is still small text.
    text_size: float = 0.0

    @property
    def in_margin(self) -> bool:
        return self.bottom < _TOP_MARGIN or self.top > _BOTTOM_MARGIN


def _without_markers(spans: list[dict[str, Any]]) -> tuple[str, str | None]:
    """The line's text without superscript markers, and the marker it starts with."""
    lead, kept = None, []
    for i, span in enumerate(spans):
        if span["flags"] & _SUPERSCRIPT and _MARKER.match(span["text"].strip()):
            if i == 0:
                lead = span["text"].strip()
            kept.append(" " if span["text"] != span["text"].strip() else "")  # its space
            continue
        kept.append(span["text"])
    return normalize("".join(kept)), lead


def _main_size(spans: list[dict[str, Any]]) -> float:
    sizes: Counter[float] = Counter()
    for span in spans:
        sizes[round(span["size"], 1)] += len(span["text"].strip())
    return sizes.most_common(1)[0][0]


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
                text, lead = _without_markers(spans)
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
                            lead=lead,
                            text_size=_main_size(spans),
                        )
                    )
    return lines


def _running_margin_lines(lines: list[_Line], page_count: int) -> set[int]:
    """Margin lines that repeat (numbers aside) on at least half the pages: running
    headers and footers. A line in the margin of one page only, such as a cover title
    set close to the top edge, is ordinary text."""

    def shape(line: _Line) -> str:
        return re.sub(r"\d+", "#", line.text.lower())

    margin = [ln for ln in lines if ln.in_margin]
    pages: dict[str, set[int]] = {}
    for line in margin:
        pages.setdefault(shape(line), set()).add(line.page)
    threshold = max(2, math.ceil(page_count / 2))
    return {id(ln) for ln in margin if len(pages[shape(ln)]) >= threshold}


def _without_page_numbers(lines: list[_Line]) -> list[_Line]:
    """Drop a page number that is the first or last text line of its page.

    Some layouts put it just inside the margin band. Left in, it would sit between a
    sentence and its continuation on the next page.
    """
    drop: set[int] = set()
    for _, group in groupby(lines, key=lambda ln: ln.page):
        text_lines = [ln for ln in group if not ln.in_margin]
        for line in text_lines[:1] + text_lines[-1:]:
            if PAGE_NUMBER.match(line.text):
                drop.add(id(line))
    return [ln for ln in lines if id(ln) not in drop]


def _footnote_start(line: _Line) -> tuple[str, str] | None:
    """(marker, note text) if the line opens a footnote."""
    if line.lead:
        return line.lead, line.text
    match = _NOTE_START.match(line.text)
    return (match["mark"], line.text[match.end() :].strip()) if match else None


def _split_footnotes(lines: list[_Line], body: float) -> tuple[list[_Line], list[Block]]:
    """Take each page's footnotes out of the line flow.

    A page's footnotes are its last run of small-font lines (margin lines aside), from
    the first one in the bottom half that starts with a marker. Small lines above that
    (a caption, say) stay in the text.
    """
    kept: list[_Line] = []
    notes: list[tuple[int, str, list[str]]] = []
    for page, group in groupby(lines, key=lambda ln: ln.page):
        page_lines = list(group)
        text_lines = [ln for ln in page_lines if not ln.in_margin]
        start = len(text_lines)
        while start > 0 and text_lines[start - 1].text_size < body * 0.9:
            start -= 1
        zone = next(
            (
                i
                for i in range(start, len(text_lines))
                if text_lines[i].top > _FOOT_OF_PAGE and _footnote_start(text_lines[i])
            ),
            len(text_lines),
        )
        for line in text_lines[zone:]:
            opened = _footnote_start(line)
            if opened:
                notes.append((page, opened[0], [opened[1]]))
            else:
                notes[-1][2].append(line.text)
        footnotes = {id(ln) for ln in text_lines[zone:]}
        kept.extend(ln for ln in page_lines if id(ln) not in footnotes)
    blocks = [
        Block("paragraph", f"Footnote {mark}: {join_wrapped_lines(parts)}", page=page)
        for page, mark, parts in notes
    ]
    return kept, blocks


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
    # Running headers/footers: small text or page numbers in the top or bottom margin
    # band. This also catches single-page documents, where repetition can't be used.
    lines = [
        ln
        for ln in lines
        if not (ln.in_margin and (ln.size < body * 0.9 or PAGE_NUMBER.match(ln.text)))
    ]
    lines, footnotes = _split_footnotes(_without_page_numbers(lines), body)
    running = _running_margin_lines(lines, page_count)
    full_width = max((ln.right for ln in lines), default=1.0)
    big_sizes = sorted({line.size for line in lines if line.size >= body * 1.15}, reverse=True)

    blocks: list[Block] = []
    paragraph: list[_Line] = []

    def end_section(before_page: int | None) -> None:
        """Footnotes of the pages read so far go at the end of the section they're in."""
        while footnotes and (before_page is None or (footnotes[0].page or 0) < before_page):
            blocks.append(footnotes.pop(0))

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
        if id(line) in running:
            # A running header or footer: its own block (clean_blocks drops it), not a
            # heading, and it doesn't end a paragraph that runs on to the next page.
            blocks.append(Block("paragraph", line.text, page=line.page))
            continue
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
            end_section(before_page=line.page)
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
        # A sentence left open at the foot of a page continues on the next one.
        runs_on = (
            paragraph
            and line.page == paragraph[-1].page + 1
            and not _ENDS_SENTENCE.search(paragraph[-1].text)
            and line.text[:1].islower()
        )
        # Otherwise a new PyMuPDF block (or page) starts a new paragraph.
        if (
            paragraph
            and not runs_on
            and (line.block_no != paragraph[-1].block_no or line.page != paragraph[-1].page)
        ):
            flush()
        paragraph.append(line)
    flush()
    end_section(before_page=None)

    return ExtractedDocument(blocks=blocks, page_count=page_count, native_title=native_title)
