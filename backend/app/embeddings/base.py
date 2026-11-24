"""The EmbeddingProvider interface (spec §5.1).

Passages and queries are embedded through *different* methods, because BGE
models expect a query instruction prefix that passages must not get. Mixing
them up silently degrades retrieval.
"""

from typing import Protocol


class ModelNotAvailableError(RuntimeError):
    """The pinned model isn't in the local cache. Never fall back to another model."""


class TokenCounter(Protocol):
    def count_tokens(self, text: str) -> int:
        """Tokens as the embedding model sees them, including special tokens."""
        ...


class EmbeddingProvider(TokenCounter, Protocol):
    @property
    def model_id(self) -> str:
        """Model name plus pinned revision, stored on every chunk."""
        ...

    @property
    def dim(self) -> int: ...

    @property
    def max_tokens(self) -> int: ...

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...
