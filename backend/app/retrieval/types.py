import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

# The modes the settings and the search API accept.
RetrievalMode = Literal[
    "vector", "keyword", "hybrid", "hybrid_rerank", "hybrid_windows", "hybrid_windows_rerank"
]
# Plus `hybrid_blend`, measured in the eval only (ADR-089; fusion.blend_with_rerank). Kept
# out of RetrievalMode so the API can't be asked for a mode it loads no reranker for.
RankingMode = RetrievalMode | Literal["hybrid_blend"]
RERANKED_MODES = ("hybrid_rerank", "hybrid_blend", "hybrid_windows_rerank")
# Window vectors + keyword search + BM25, and no cap on a report the question names (ADR-093).
WINDOW_MODES = ("hybrid_windows", "hybrid_windows_rerank")


@dataclass(frozen=True)
class RetrievalFilters:
    """Metadata filters (spec §5.3), applied in SQL alongside the org scope."""

    doc_types: tuple[str, ...] = ()
    site: str | None = None  # case-insensitive substring
    date_from: date | None = None
    date_to: date | None = None
    category: str | None = None  # case-insensitive substring
    min_severity: int | None = None
    # Restrict to specific chunks (used by the eval when it runs on a sample).
    chunk_ids: tuple[uuid.UUID, ...] = ()


@dataclass(frozen=True)
class RetrievalConfig:
    mode: RankingMode = "hybrid_rerank"
    candidates: int = 30
    top_n: int = 8
    rerank_candidates: int = 20
    rrf_k: int = 60
    query_expansion: bool = True
    neighbours: int = 0  # top chunks that also get the chunk after them (ADR-078)
    max_per_document: int = 0  # most sources from one document; 0 = no cap (ADR-083)


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    filename: str
    doc_type: str
    header: str
    body: str
    section_path: str
    page_start: int | None
    page_end: int | None
    chunk_index: int = 0
    vector_rank: int | None = None  # of the chunk, or of its best window in a windows mode
    keyword_rank: int | None = None
    bm25_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None
    # Chunks merged in after this one (the following chunk of the same document).
    neighbour_ids: list[uuid.UUID] = field(default_factory=list)

    @property
    def text(self) -> str:
        return f"{self.header}\n{self.body}"


@dataclass
class RetrievalResult:
    query: str
    mode: RankingMode
    chunks: list[RetrievedChunk]
    expanded_terms: list[str] = field(default_factory=list)
    timings_ms: dict[str, float] = field(default_factory=dict)
