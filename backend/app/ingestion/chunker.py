"""Structure-aware, token-measured chunking (spec §5.2).

Rules:
1. Section boundaries are the preferred split points. Consecutive *whole* small
   sections are packed into one chunk (their headings stay inline), so short
   sections like "Lessons Learned" don't become tiny context-free chunks. A
   section never continues into the next chunk unless it is too big on its own.
2. Inside a section, pack whole sentences (or whole table rows / CSV records)
   up to the target size.
3. Sizes are measured with the embedding model's own tokenizer, *including*
   the header prefix ("Title › Section › Subsection"), because that's exactly
   what gets embedded.
4. Overlap: each new chunk repeats the previous chunk's trailing sentences, up
   to ~overlap_ratio of the target.
5. Hard limit: no chunk may exceed the model's max input (512 for BGE).
   Otherwise the model silently truncates it. The only time a sentence is
   split is when a single sentence is longer than the limit on its own.
"""

import re
from dataclasses import dataclass
from itertools import pairwise

from app.embeddings.base import TokenCounter
from app.ingestion.types import ChunkDraft, Section

HEADER_SEPARATOR = " › "
_SPECIAL_TOKENS = 2  # [CLS] and [SEP], counted once per chunk, not once per sentence
_ABBREVIATIONS = (
    "e.g.",
    "i.e.",
    "approx.",
    "no.",
    "fig.",
    "ref.",
    "vs.",
    "etc.",
    "mr.",
    "ms.",
    "dr.",
)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")


@dataclass(frozen=True)
class ChunkingConfig:
    target_tokens: int = 400
    overlap_ratio: float = 0.12
    max_tokens: int = 512


@dataclass
class _Unit:
    text: str
    page: int | None
    tokens: int
    own_line: bool = False  # table rows and CSV records stay on their own lines
    starts_block: bool = False  # first sentence of a paragraph: begins a new line


def split_sentences(text: str) -> list[str]:
    parts = _SENTENCE_END.split(text)
    sentences: list[str] = []
    for part in parts:
        # Re-join splits that happened right after an abbreviation such as "e.g.".
        if sentences and sentences[-1].lower().endswith(_ABBREVIATIONS):
            sentences[-1] = f"{sentences[-1]} {part}"
        else:
            sentences.append(part)
    return [s.strip() for s in sentences if s.strip()]


def make_header(title: str, path: tuple[str, ...]) -> str:
    return HEADER_SEPARATOR.join([title, *path])


class Chunker:
    def __init__(self, counter: TokenCounter, config: ChunkingConfig) -> None:
        if config.target_tokens >= config.max_tokens:
            raise ValueError("target_tokens must be below max_tokens")
        self.counter = counter
        self.config = config

    def _tokens(self, text: str) -> int:
        return self.counter.count_tokens(text) - _SPECIAL_TOKENS

    def _units(self, section: Section, budget: int) -> list[_Unit]:
        units: list[_Unit] = []
        for block in section.blocks:
            # Table rows and CSV records are kept whole: splitting them loses meaning.
            own_line = block.kind in ("table_row", "record")
            pieces = [block.text] if own_line else split_sentences(block.text)
            for position, piece in enumerate(pieces):
                tokens = self._tokens(piece)
                if tokens <= budget:
                    units.append(_Unit(piece, block.page, tokens, own_line, position == 0))
                else:
                    units.extend(self._split_oversized(piece, block.page, budget))
        return units

    def _split_oversized(self, text: str, page: int | None, budget: int) -> list[_Unit]:
        """Last resort for a single sentence longer than the limit: split on words."""
        words = text.split()
        out: list[_Unit] = []
        current: list[str] = []
        for word in words:
            candidate = " ".join([*current, word])
            if current and self._tokens(candidate) > budget:
                piece = " ".join(current)
                out.append(_Unit(piece, page, self._tokens(piece)))
                current = [word]
            else:
                current.append(word)
        if current:
            piece = " ".join(current)
            out.append(_Unit(piece, page, self._tokens(piece)))
        return out

    def chunk_section(self, title: str, section: Section) -> list[ChunkDraft]:
        header = make_header(title, section.path)
        header_tokens = self.counter.count_tokens(header + "\n")  # includes the special tokens
        hard_budget = self.config.max_tokens - header_tokens
        if hard_budget < 32:
            # Pathologically long heading path: keep only the deepest heading.
            header = make_header(title, section.path[-1:])
            header_tokens = self.counter.count_tokens(header + "\n")
            hard_budget = self.config.max_tokens - header_tokens
        target_budget = max(self.config.target_tokens - header_tokens, min(64, hard_budget))
        overlap_budget = int(self.config.target_tokens * self.config.overlap_ratio)

        units = self._units(section, hard_budget)
        chunks: list[list[_Unit]] = []
        current: list[_Unit] = []
        for unit in units:
            current_tokens = sum(u.tokens for u in current) + len(current)  # +1 per joining space
            if current and current_tokens + unit.tokens > target_budget:
                chunks.append(current)
                current = self._overlap_tail(current, overlap_budget, unit.tokens, hard_budget)
            current.append(unit)
        if current and (not chunks or current != chunks[-1]):
            chunks.append(current)

        drafts: list[ChunkDraft] = []
        for group in chunks:
            drafts.extend(self._finalize(header, section, group))
        record = next((b.fields for b in section.blocks if b.kind == "record"), None)
        if record:
            for draft in drafts:
                draft.metadata["record"] = {k: v for k, v in record.items() if k != "_label"}
        return drafts

    @staticmethod
    def _overlap_tail(
        previous: list[_Unit], overlap_budget: int, next_tokens: int, hard_budget: int
    ) -> list[_Unit]:
        tail: list[_Unit] = []
        used = 0
        for unit in reversed(previous[1:]):  # never carry the whole previous chunk
            if (
                used + unit.tokens > overlap_budget
                or used + unit.tokens + next_tokens > hard_budget
            ):
                break
            tail.insert(0, unit)
            used += unit.tokens + 1
        return tail

    @staticmethod
    def _join(units: list[_Unit]) -> str:
        body = units[0].text
        for previous, unit in pairwise(units):
            new_line = unit.own_line or previous.own_line or unit.starts_block
            body += ("\n" if new_line else " ") + unit.text
        return body

    def _finalize(self, header: str, section: Section, units: list[_Unit]) -> list[ChunkDraft]:
        """Build the chunk and verify its *exact* token count. If summed estimates were
        slightly off and it's over the limit, split the group again instead of failing."""
        pages = [u.page for u in units if u.page is not None]
        draft = ChunkDraft(
            header=header,
            body=self._join(units),
            section_path=HEADER_SEPARATOR.join(section.path),
            page_start=min(pages) if pages else None,
            page_end=max(pages) if pages else None,
            token_count=0,
        )
        draft.token_count = self.counter.count_tokens(draft.embed_text)
        if draft.token_count <= self.config.max_tokens:
            return [draft]
        if len(units) == 1:
            budget = self.config.max_tokens - self.counter.count_tokens(header + "\n") - 8
            units = self._split_oversized(units[0].text, units[0].page, budget)
            if len(units) == 1:  # can't happen with a sane budget; fail loudly rather than truncate
                raise AssertionError("Unable to fit a chunk under the token limit")
        middle = len(units) // 2
        return self._finalize(header, section, units[:middle]) + self._finalize(
            header, section, units[middle:]
        )

    def _section_tokens(self, section: Section) -> int:
        heading = self._tokens(section.path[-1]) + 1 if section.path else 0
        return heading + sum(u.tokens + 1 for u in self._units(section, self.config.max_tokens))

    def _merged(self, title: str, group: list[Section]) -> list[ChunkDraft]:
        """One chunk from several whole, consecutive small sections. The shared heading
        path goes in the header; each section's own heading stays inline in the body."""
        if len(group) == 1:
            return self.chunk_section(title, group[0])
        common: tuple[str, ...] = ()
        for parts in zip(*(s.path for s in group), strict=False):
            if len(set(parts)) != 1:
                break
            common = (*common, parts[0])
        header = make_header(title, common)
        parts_text, pages = [], []
        for section in group:
            units = self._units(section, self.config.max_tokens)
            heading = HEADER_SEPARATOR.join(section.path[len(common) :])
            text = self._join(units) if units else ""
            parts_text.append(f"{heading}\n{text}" if heading else text)
            pages += [u.page for u in units if u.page is not None]
        draft = ChunkDraft(
            header=header,
            body="\n\n".join(parts_text),
            section_path=HEADER_SEPARATOR.join(common),
            page_start=min(pages) if pages else None,
            page_end=max(pages) if pages else None,
            token_count=0,
            metadata={"sections": [HEADER_SEPARATOR.join(s.path) for s in group]},
        )
        draft.token_count = self.counter.count_tokens(draft.embed_text)
        if draft.token_count > self.config.max_tokens:  # estimates were off: don't merge
            return [d for s in group for d in self.chunk_section(title, s)]
        return [draft]

    def chunk(self, title: str, sections: list[Section]) -> list[ChunkDraft]:
        """Pack whole consecutive sections up to the target. A section that is too big on
        its own is split by sentences. CSV records are never merged (one row = one record)."""
        title_tokens = self.counter.count_tokens(title + "\n")
        budget = self.config.target_tokens - title_tokens
        drafts: list[ChunkDraft] = []
        group: list[Section] = []
        group_tokens = 0

        def flush() -> None:
            nonlocal group, group_tokens
            if group:
                drafts.extend(self._merged(title, group))
            group, group_tokens = [], 0

        for section in sections:
            is_record = any(block.kind == "record" for block in section.blocks)
            size = self._section_tokens(section)
            if is_record or size > budget:
                flush()
                drafts.extend(self.chunk_section(title, section))
                continue
            if group and group_tokens + size > budget:
                flush()
            group.append(section)
            group_tokens += size
        flush()
        return drafts
