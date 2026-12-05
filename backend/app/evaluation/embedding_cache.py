"""On-disk cache of corpus embeddings for the eval (code review item 5).

Keyed by (model id with revision, eval index fingerprint). The fingerprint already
covers the corpus files, the chunking settings and the index version, so a cached
file can never be reused for different chunks. Stores chunk id → vector, so a
sampled run can be topped up to the full corpus later without re-embedding.
"""

import re
import uuid
from pathlib import Path

import numpy as np

from app.evaluation.dataset import REPO_ROOT

CACHE_ROOT = REPO_ROOT / "backend" / ".cache" / "eval-embeddings"  # git-ignored


def cache_path(model_id: str, fingerprint: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._@-]+", "_", model_id)
    return CACHE_ROOT / safe / f"{fingerprint}.npz"


def load(model_id: str, fingerprint: str) -> dict[uuid.UUID, np.ndarray]:
    path = cache_path(model_id, fingerprint)
    if not path.exists():
        return {}
    with np.load(path) as data:
        return {uuid.UUID(i): v for i, v in zip(data["ids"], data["vectors"], strict=True)}


def save(model_id: str, fingerprint: str, vectors: dict[uuid.UUID, np.ndarray]) -> Path:
    path = cache_path(model_id, fingerprint)
    path.parent.mkdir(parents=True, exist_ok=True)
    ids = list(vectors)
    np.savez_compressed(
        path, ids=np.array([str(i) for i in ids]), vectors=np.stack([vectors[i] for i in ids])
    )
    return path
