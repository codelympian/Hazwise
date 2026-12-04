"""Local, open-weight embeddings with fastembed (ONNX on CPU, no API, no key).

The model files are fetched once by `make download-models` at a pinned Hub
revision. Here we only ever read them from the local cache
(`local_files_only=True`), so the app works offline and never silently picks
up different weights.
"""

from functools import lru_cache
from pathlib import Path

from fastembed import TextEmbedding
from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError
from tokenizers import Tokenizer

from app.config import Settings, get_settings, onnx_threads
from app.embeddings.base import ModelNotAvailableError
from app.logging_config import get_logger

_log = get_logger(__name__)


def resolve_snapshot(
    repo_id: str, revision: str, cache_dir: str, allow_patterns: list[str] | None = None
) -> Path:
    """Path to the pinned snapshot in the local cache, or a clear error."""
    try:
        return Path(
            snapshot_download(
                repo_id,
                revision=revision,
                cache_dir=cache_dir,
                local_files_only=True,
                # Must match the download: a partial snapshot fails an unfiltered lookup.
                allow_patterns=allow_patterns,
            )
        )
    except LocalEntryNotFoundError as exc:
        raise ModelNotAvailableError(
            f"Model {repo_id}@{revision[:10]} is not in the local cache ({cache_dir}). "
            "Run `make download-models` (Docker) or `make download-models-local` (host) first."
        ) from exc


def load_tokenizer(snapshot: Path) -> Tokenizer:
    tokenizer = Tokenizer.from_file(str(snapshot / "tokenizer.json"))
    # tokenizer.json ships with truncation at 512. Counting must see the *real* length,
    # otherwise an over-long chunk would be reported as exactly 512 and pass.
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


class FastEmbedProvider:
    def __init__(self, settings: Settings) -> None:
        snapshot = resolve_snapshot(
            settings.embedding_repo, settings.embedding_revision, settings.model_cache_dir
        )
        self._model = TextEmbedding(
            model_name=settings.embedding_model,
            specific_model_path=str(snapshot),
            threads=onnx_threads(settings),
        )
        self._tokenizer = load_tokenizer(snapshot)
        self._model_id = f"{settings.embedding_model}@{settings.embedding_revision[:12]}"
        self._dim = settings.embedding_dim
        self._max_tokens = settings.embedding_max_tokens
        _log.info("embedding_model_loaded", model=self._model_id, path=str(snapshot))

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def max_tokens(self) -> int:
        return self._max_tokens

    def count_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text).ids)

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = [v.tolist() for v in self._model.passage_embed(texts)]
        self._check_dims(vectors)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vectors: list[list[float]] = [v.tolist() for v in self._model.query_embed(text)]
        self._check_dims(vectors)
        return vectors[0]

    def _check_dims(self, vectors: list[list[float]]) -> None:
        if vectors and len(vectors[0]) != self._dim:
            raise ModelNotAvailableError(
                f"Model returned {len(vectors[0])} dims, but EMBEDDING_DIM={self._dim}. "
                "The configured model doesn't match the database schema."
            )


@lru_cache
def get_embedding_provider() -> FastEmbedProvider:
    """One instance per process: loading the model per request would be far too slow."""
    return FastEmbedProvider(get_settings())
