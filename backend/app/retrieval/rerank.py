"""Local cross-encoder reranking (ADR-030: MiniLM-L-6 by default).

Embedding models are *bi-encoders*: the query and each passage are embedded
separately, then compared. That's fast enough to search thousands of chunks.
A *cross-encoder* reads the query and a passage together and scores how well
they match. It's more accurate but much slower, so it only reorders the few
dozen candidates that the fast searches already found.
"""

from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Protocol

from fastembed.rerank.cross_encoder import TextCrossEncoder

from app.config import Settings, get_settings
from app.embeddings.download import RERANKER_ALLOW_PATTERNS
from app.embeddings.fastembed_provider import resolve_snapshot
from app.logging_config import get_logger

_log = get_logger(__name__)


class Reranker(Protocol):
    @property
    def model_id(self) -> str: ...

    @property
    def max_tokens(self) -> int: ...

    def set_max_tokens(self, max_tokens: int) -> None: ...

    def score(self, query: str, passages: Sequence[str]) -> list[float]: ...


class CrossEncoderReranker:
    def __init__(self, settings: Settings) -> None:
        snapshot = resolve_snapshot(
            settings.reranker_model,
            settings.reranker_revision,
            settings.model_cache_dir,
            allow_patterns=RERANKER_ALLOW_PATTERNS,
        )
        self._model = TextCrossEncoder(
            model_name=settings.reranker_model,
            specific_model_path=str(snapshot),
            threads=settings.embedding_threads,
        )
        # Cap what the cross-encoder reads per pair. Attention cost grows with the square
        # of length, so 256 tokens roughly halves CPU time vs 512 (measured).
        # fastembed doesn't expose this publicly, so reach the internal tokenizer carefully.
        self.set_max_tokens(settings.rerank_max_tokens)
        self._model_id = f"{settings.reranker_model}@{settings.reranker_revision[:12]}"
        self._max_tokens = settings.rerank_max_tokens
        _log.info("reranker_loaded", model=self._model_id)

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def max_tokens(self) -> int:
        return self._max_tokens

    def set_max_tokens(self, max_tokens: int) -> None:
        """Cap what the cross-encoder reads per (query, passage) pair."""
        # fastembed doesn't expose this publicly, so reach the internal tokenizer carefully.
        inner: Any = getattr(self._model, "model", None)
        tokenizer = getattr(inner, "tokenizer", None)
        if tokenizer is None:
            _log.warning("reranker_truncation_not_applied", reason="fastembed internals changed")
            return
        tokenizer.enable_truncation(max_length=max_tokens)
        self._max_tokens = max_tokens

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        return [float(s) for s in self._model.rerank(query, list(passages))]


@lru_cache
def get_reranker() -> CrossEncoderReranker:
    """Loaded once per process, on first use."""
    return CrossEncoderReranker(get_settings())
