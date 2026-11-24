"""Plain text: paragraphs split on blank lines; headings from numbering, CAPS or underlines."""

import re

from app.ingestion.extractors.headings import (
    BULLET_LINE,
    looks_like_caps_heading,
    numbered_heading_level,
)
from app.ingestion.text import decode_text, join_wrapped_lines, normalize
from app.ingestion.types import Block, ExtractedDocument

_UNDERLINE = re.compile(r"^(=+|-+)$")


def extract_txt(data: bytes) -> ExtractedDocument:
    lines = normalize(decode_text(data)).split("\n")
    blocks: list[Block] = []
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(Block("paragraph", join_wrapped_lines(paragraph)))
            paragraph.clear()

    for index, line in enumerate(lines):
        next_line = lines[index + 1] if index + 1 < len(lines) else ""
        if _UNDERLINE.match(line) and len(line) >= 3:
            continue  # consumed with the heading above it
        if line and _UNDERLINE.match(next_line) and len(next_line) >= 3:
            flush()
            blocks.append(Block("heading", line, level=1 if next_line[0] == "=" else 2))
        elif (level := numbered_heading_level(line)) is not None:
            flush()
            blocks.append(Block("heading", line, level=level))
        elif looks_like_caps_heading(line):
            flush()
            blocks.append(Block("heading", line, level=1))
        elif not line:
            flush()
        elif BULLET_LINE.match(line):
            flush()
            blocks.append(Block("paragraph", line.lstrip("-•* ").strip()))
        elif ":" in line[:40] and not paragraph:
            # "Site: Kestrel Bay" style label lines stay on their own.
            blocks.append(Block("paragraph", line))
        else:
            paragraph.append(line)
    flush()
    return ExtractedDocument(blocks=blocks)
