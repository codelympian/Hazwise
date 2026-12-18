"""The text an extraction reads: the stored file, re-read the way ingestion reads it.

Chunks overlap (that helps retrieval), so concatenating them would show the model
repeated passages. Re-running the deterministic extract → clean steps on the stored
file gives the clean text once, with no embedding and no network.

A volume of several incident reports is split into one section per incident first
(`report_sections`, ADR-087), and each section is extracted on its own.
"""

import re
from dataclasses import dataclass

from app.db.models.document import FileType
from app.incidents.normalize import parse_date
from app.ingestion.clean import clean_blocks
from app.ingestion.extractors import EXTRACTORS
from app.ingestion.types import Block

# Incident reports are a few thousand characters; this only guards against a huge
# upload being sent to the model whole (and billed) by mistake.
MAX_DOCUMENT_CHARS = 60_000
TRUNCATED = "\n[The rest of the document was cut off here.]"

# "12. PBF Energy": a number, a full stop, then a name. Long lines are prose, not headings.
_NUMBERED = re.compile(r"^(\d{1,3})\.\s+(\S.{0,99})$")
_DATE_LINE_CHARS = 40


@dataclass(frozen=True)
class ReportSection:
    number: int  # as printed in the volume: the incident's stable key within the document
    heading: str
    text: str
    page_start: int | None
    page_end: int | None


def document_blocks(data: bytes, file_type: FileType) -> list[Block]:
    extracted = EXTRACTORS[file_type](data)
    return clean_blocks(extracted.blocks, extracted.page_count)


def render_blocks(blocks: list[Block]) -> str:
    """Blocks as plain text, a blank line before each heading, cut at the size guard."""
    lines: list[str] = []
    for block in blocks:
        if block.kind == "heading" and lines:
            lines.append("")
        lines.append(block.text)
    text = "\n".join(lines)
    if len(text) > MAX_DOCUMENT_CHARS:
        text = text[:MAX_DOCUMENT_CHARS] + TRUNCATED
    return text


def document_text(data: bytes, file_type: FileType) -> str:
    return render_blocks(document_blocks(data, file_type))


def _section_start(blocks: list[Block], i: int) -> int | None:
    """The incident number if block i opens an incident: a numbered heading with a date
    line straight after it."""
    block = blocks[i]
    match = _NUMBERED.match(block.text.strip())
    if block.kind != "heading" or match is None or i + 1 >= len(blocks):
        return None
    following = blocks[i + 1].text.strip()
    if len(following) > _DATE_LINE_CHARS or parse_date(following) is None:
        return None
    return int(match.group(1))


def report_sections(blocks: list[Block]) -> list[ReportSection]:
    """One section per incident in a volume of incident reports, or [] for anything else.

    It splits only on two or more incidents numbered in sequence, so an ordinary report
    ("1. Summary", "2. Sequence of Events": no date follows) is never split. Text before
    the first incident (cover, contents, the volume's summary) belongs to none of them."""
    starts = [(i, n) for i in range(len(blocks)) if (n := _section_start(blocks, i)) is not None]
    numbers = [n for _, n in starts]
    if len(starts) < 2 or numbers != list(range(numbers[0], numbers[0] + len(numbers))):
        return []
    sections = []
    ends = [i for i, _ in starts[1:]] + [len(blocks)]
    for (start, number), end in zip(starts, ends, strict=True):
        part = blocks[start:end]
        pages = [b.page for b in part if b.page is not None]
        sections.append(
            ReportSection(
                number=number,
                heading=part[0].text.strip(),
                text=render_blocks(part),
                page_start=min(pages) if pages else None,
                page_end=max(pages) if pages else None,
            )
        )
    return sections
