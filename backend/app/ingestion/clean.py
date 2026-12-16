"""Remove layout noise: running headers/footers, page numbers, empty or repeated blocks,
and table-of-contents and figure-list lines (ADR-079)."""

import math
import re
from collections import Counter

from app.ingestion.types import Block

_PAGE_NUMBER = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")

# Front-matter page numbers: i to xxxix, lower case, as written. A real numeral only,
# so words made of the same letters ("civil", "mix") are kept.
_ROMAN = r"(?:x{1,3}(?:ix|iv|vi{0,3}|i{1,3})?|ix|iv|vi{0,3}|i{1,3})"
_ROMAN_PAGE = re.compile(rf"^{_ROMAN}$")
_PAGE_REF = rf"(?:\d{{1,4}}|{_ROMAN})"
# Contents entry: dot leaders, then the page number. Five dots at least: real text has
# "...." (an ellipsis closing a sentence), never five. Uploads are untrusted and forms
# have long dot runs, so the match can't start inside a run (the lookbehinds) and never
# backtracks through one (the possessive `+`): linear time, not hours on 200,000 dots.
_LEADER_ENTRY = re.compile(
    rf"(?<![.…])(?<![.…]\s)(?:(?:\.\s?){{5,}}+|(?:…\s?){{2,}}+)\s*+{_PAGE_REF}(?=\s|$)"
)
_MAX_TITLE = 250  # longer than any contents title, shorter than a paragraph
_PLAIN_ENTRY = re.compile(rf"^.{{1,{_MAX_TITLE}}}\s{_PAGE_REF}$")
_CONTENTS_HEADING = re.compile(
    r"^(?:table of )?contents$|^list of (?:figures|tables|exhibits|illustrations)$",
    re.IGNORECASE,
)


def _is_leader_entries(text: str) -> bool:
    """Only contents entries: each a short title, dot leaders and a page number.

    The PDF extractor gives one entry per block or several joined into one, so the
    whole block must be entries; a sentence with leaders in it is not. A block of two
    or more entries may end with the start of the next title, which wraps into the
    following block.
    """
    start, found = 0, 0
    for match in _LEADER_ENTRY.finditer(text):
        title = text[start : match.start()].strip()
        if not title or len(title) > _MAX_TITLE:
            return False
        start, found = match.end(), found + 1
    tail = text[start:].strip()
    return found > 0 and (not tail or (found >= 2 and len(tail) <= _MAX_TITLE))


def _is_entry(text: str) -> bool:
    """A contents entry with or without leaders, or a page number between them."""
    return (
        _is_leader_entries(text)
        or bool(_PLAIN_ENTRY.match(text))
        or bool(_ROMAN_PAGE.match(text))
        or bool(_PAGE_NUMBER.match(text))
    )


def _contents_blocks(blocks: list[Block]) -> set[int]:
    """Positions of contents and figure-list blocks.

    Leader entries go wherever they are. Right after a "Contents" or "List of Figures"
    heading, entries without leaders go too, until the first block that isn't one; the
    heading goes only if an entry follows it, so a section that is really called
    "Contents" keeps its heading and text.
    """
    drop: set[int] = set()
    in_contents = False
    for i, block in enumerate(blocks):
        text = block.text.strip()
        if not text:
            continue
        if block.kind == "heading" and _CONTENTS_HEADING.match(text):
            following = next((b.text.strip() for b in blocks[i + 1 :] if b.text.strip()), "")
            in_contents = _is_entry(following)
            if in_contents:
                drop.add(i)
            continue
        if _is_leader_entries(text) or (in_contents and _is_entry(text)):
            drop.add(i)
            continue
        in_contents = False
    return drop


def _shape(text: str) -> str:
    """Compare running lines ignoring numbers, so 'Page 1' and 'Page 2' count as the same footer."""
    return _DIGITS.sub("#", text.strip().lower())


def _running_shapes(blocks: list[Block], page_count: int) -> set[str]:
    """Text shapes that appear at the top or bottom of at least half the pages."""
    if page_count < 2:
        return set()
    by_page: dict[int, list[Block]] = {}
    for block in blocks:
        if block.page is not None:
            by_page.setdefault(block.page, []).append(block)
    edge_counts: Counter[str] = Counter()
    for page_blocks in by_page.values():
        edge_counts.update({_shape(b.text) for b in page_blocks[:2] + page_blocks[-2:]})
    threshold = max(2, math.ceil(page_count / 2))
    return {shape for shape, count in edge_counts.items() if count >= threshold}


def clean_blocks(blocks: list[Block], page_count: int | None) -> list[Block]:
    running = _running_shapes(blocks, page_count or 0)
    contents = _contents_blocks(blocks)
    cleaned: list[Block] = []
    for i, block in enumerate(blocks):
        text = block.text.strip()
        if not text or _PAGE_NUMBER.match(text) or i in contents:
            continue
        if block.kind != "heading" and _ROMAN_PAGE.match(text):
            continue
        # Headings are never treated as running lines: a repeated title is still a title.
        if block.kind != "heading" and _shape(text) in running:
            continue
        if cleaned and cleaned[-1].text == text and cleaned[-1].kind == block.kind:
            continue  # exact consecutive duplicate
        block.text = text
        cleaned.append(block)
    return cleaned
