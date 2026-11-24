"""Remove layout noise: running headers/footers, page numbers, empty or repeated blocks."""

import math
import re
from collections import Counter

from app.ingestion.types import Block

_PAGE_NUMBER = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.IGNORECASE)
_DIGITS = re.compile(r"\d+")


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
    cleaned: list[Block] = []
    for block in blocks:
        text = block.text.strip()
        if not text or _PAGE_NUMBER.match(text):
            continue
        # Headings are never treated as running lines: a repeated title is still a title.
        if block.kind != "heading" and _shape(text) in running:
            continue
        if cleaned and cleaned[-1].text == text and cleaned[-1].kind == block.kind:
            continue  # exact consecutive duplicate
        block.text = text
        cleaned.append(block)
    return cleaned
