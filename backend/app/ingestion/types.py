"""Data shapes passed between ingestion stages.

extract → list[Block] → clean → build_sections → list[Section] → chunk → list[ChunkDraft]
"""

from dataclasses import dataclass, field
from typing import Any, Literal

BlockKind = Literal["heading", "paragraph", "table_row", "record"]


class IngestionError(Exception):
    """A problem with the document itself. The message is shown to the user, so keep it plain."""


@dataclass
class Block:
    kind: BlockKind
    text: str
    page: int | None = None  # 1-based; None where the format has no pages (DOCX, TXT, CSV)
    level: int = 0  # heading depth: 1 = top level
    fields: dict[str, str] = field(default_factory=dict)  # CSV record columns


@dataclass
class ExtractedDocument:
    blocks: list[Block]
    page_count: int | None = None
    native_title: str | None = None  # from PDF/DOCX properties, if set
    columns: list[str] = field(default_factory=list)  # CSV header


@dataclass
class Section:
    path: tuple[str, ...]
    blocks: list[Block]


@dataclass
class ChunkDraft:
    header: str
    body: str
    section_path: str
    page_start: int | None
    page_end: int | None
    token_count: int
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def embed_text(self) -> str:
        """Exactly what gets embedded and counted: header prefix plus body."""
        return f"{self.header}\n{self.body}"
