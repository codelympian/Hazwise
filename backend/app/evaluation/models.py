"""Embedding-model comparison (spec §5.3): bge-small vs bge-base vs bge-m3.

Every model runs through the *production* Retriever (ADR-034): same indexed chunks,
same SQL scope and filters, same keyword search, RRF fusion and settings. Only the
vector scoring is swapped (InMemoryVectorSearcher), because bge-base (768 dims) and
bge-m3 (1024) don't fit the vector(384) column. Each model is measured in two modes:
vector-only (the model on its own) and hybrid (what the product would actually use).

Resource rules (code review item 5, CLAUDE.md):
- bge-small reuses the vectors already stored in the eval index (no re-embedding).
- Other models' corpus embeddings are cached on disk per (model, revision, index).
- If embedding the full corpus with any model would take more than BUDGET_S, *all*
  models run on the same deterministic sample (every gold chunk plus random
  distractors), so the comparison stays fair.
- Models are processed one at a time: never two CPU-heavy jobs at once.

bge-m3 needs PyTorch, which only the optional `eval-models` group provides (ADR-029).
"""

import random
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
from huggingface_hub import snapshot_download

from app.config import get_settings
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation import embedding_cache
from app.evaluation.dataset import DEFAULT_CASES, load_cases
from app.evaluation.index import ChunkSettings, EvalIndex, build_index
from app.evaluation.retrieval import Experiment, build_report, run_experiment, write_report
from app.evaluation.vector_memory import InMemoryVectorSearcher

BGE_BASE = (
    "BAAI/bge-base-en-v1.5",
    "Qdrant/bge-base-en-v1.5-onnx-Q",
    "199291fdd1aa89faf9c20b722dc72ad5e17aa0d0",
)
BGE_M3 = ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181")
# bge-m3's repo holds the same weights in several formats (4.6 GB). Fetch only these.
BGE_M3_PATTERNS = ["*.json", "pytorch_model.bin", "sentencepiece.bpe.model", "1_Pooling/*"]
BUDGET_S = 600  # ~10 minutes of embedding per model before falling back to a sample
SAMPLE_SIZE = 150
SAMPLE_SEED = 20261204
EMBED_BATCH = 16


@dataclass
class ModelFns:
    model_id: str
    passages: Callable[[list[str]], np.ndarray]
    query: Callable[[str], np.ndarray]


def _bge_small(embedder: FastEmbedProvider) -> ModelFns:
    return ModelFns(
        embedder.model_id,
        lambda texts: np.array(embedder.embed_passages(texts)),
        lambda text: np.array(embedder.embed_query(text)),
    )


def _bge_base(download: bool) -> ModelFns:
    from fastembed import TextEmbedding

    name, repo, revision = BGE_BASE
    settings = get_settings()
    path = snapshot_download(
        repo, revision=revision, cache_dir=settings.model_cache_dir, local_files_only=not download
    )
    model = TextEmbedding(
        model_name=name, specific_model_path=path, threads=settings.embedding_threads
    )
    return ModelFns(
        f"{name}@{revision[:12]}",
        lambda texts: np.array(list(model.passage_embed(texts))),
        lambda text: np.array(next(iter(model.query_embed(text)))),
    )


def _bge_m3(download: bool) -> ModelFns:
    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:  # pragma: no cover - depends on the optional group
        raise SystemExit(
            "bge-m3 needs the optional eval dependencies: `uv sync --group eval-models` (ADR-029)."
        ) from exc
    name, revision = BGE_M3
    settings = get_settings()
    torch.set_num_threads(settings.embedding_threads)  # same thread cap as the runtime (ADR-032)
    path = snapshot_download(
        name,
        revision=revision,
        cache_dir=settings.model_cache_dir,
        allow_patterns=BGE_M3_PATTERNS,
        local_files_only=not download,
    )
    model = SentenceTransformer(path, device="cpu")
    # bge-m3 uses no query instruction. Dense embeddings, normalized for cosine.
    return ModelFns(
        f"{name}@{revision[:12]}",
        lambda texts: model.encode(
            texts, batch_size=EMBED_BATCH, normalize_embeddings=True, show_progress_bar=False
        ),
        lambda text: model.encode([text], normalize_embeddings=True, show_progress_bar=False)[0],
    )


def _estimate_seconds(fns: ModelFns, texts: list[str], n_total: int) -> float:
    probe = texts[:8]
    fns.passages(probe[:1])  # warm-up
    started = time.perf_counter()
    fns.passages(probe)
    return (time.perf_counter() - started) / len(probe) * n_total


def _embed_missing(
    fns: ModelFns, fingerprint: str, texts: dict[uuid.UUID, str], wanted: list[uuid.UUID]
) -> dict[uuid.UUID, np.ndarray]:
    vectors = embedding_cache.load(fns.model_id, fingerprint)
    missing = [i for i in wanted if i not in vectors]
    if missing:
        print(f"  embedding {len(missing)} chunks ({len(vectors)} cached) ...", flush=True)
        for start in range(0, len(missing), EMBED_BATCH):
            batch = missing[start : start + EMBED_BATCH]
            for chunk_id, vector in zip(
                batch, fns.passages([texts[i] for i in batch]), strict=True
            ):
                vectors[chunk_id] = np.asarray(vector, dtype=np.float32)
        embedding_cache.save(fns.model_id, fingerprint, vectors)
    else:
        print(f"  all {len(wanted)} chunk embeddings loaded from cache", flush=True)
    return {i: vectors[i] for i in wanted}


async def _sample_ids(
    index: EvalIndex, chunk_rows: list[tuple[uuid.UUID, str, str]]
) -> tuple[uuid.UUID, ...]:
    """Every gold chunk, plus seeded random distractors, up to SAMPLE_SIZE chunks."""
    cases = load_cases(DEFAULT_CASES)
    gold = {cid for cid, f, t in chunk_rows if any(c.is_gold(f, t) for c in cases)}
    others = sorted((cid for cid, _, _ in chunk_rows if cid not in gold), key=str)
    # Seeded for reproducibility, not security: S311 doesn't apply to choosing a sample.
    random.Random(SAMPLE_SEED).shuffle(others)  # noqa: S311
    return tuple(sorted(gold | set(others[: max(0, SAMPLE_SIZE - len(gold))]), key=str))


async def run_models(
    publish: bool, download: bool, only: list[str] | None = None
) -> list[dict[str, Any]]:
    settings = get_settings()
    embedder = FastEmbedProvider(settings)
    index = await build_index(embedder, ChunkSettings())
    chunk_rows = await index.chunk_texts()
    texts = {cid: text for cid, _, text in chunk_rows}
    all_ids = [cid for cid, _, _ in chunk_rows]
    cases = load_cases(DEFAULT_CASES)

    loaders: dict[str, Callable[[], ModelFns]] = {
        "bge-small": lambda: _bge_small(embedder),
        "bge-base": lambda: _bge_base(download),
        "bge-m3": lambda: _bge_m3(download),
    }
    names = [n for n in loaders if not only or n in only]

    # Decide on a sample *before* embedding anything, so every model sees the same chunks.
    sample: tuple[uuid.UUID, ...] = ()
    for name in names:
        if name == "bge-small":
            continue
        fns = loaders[name]()
        cached = embedding_cache.load(fns.model_id, index.fingerprint)
        todo = [i for i in all_ids if i not in cached]
        if todo:
            estimate = _estimate_seconds(fns, [texts[i] for i in todo], len(todo))
            print(f"{name}: ~{estimate / 60:.1f} min to embed {len(todo)} chunks", flush=True)
            if estimate > BUDGET_S:
                sample = await _sample_ids(index, chunk_rows)
                print(
                    f"Over the {BUDGET_S // 60}-minute budget: all models run on the same "
                    f"{len(sample)}-chunk sample (all gold chunks + seeded distractors).",
                    flush=True,
                )
                break
    wanted = list(sample) if sample else all_ids

    reports = []
    stored = await index.stored_vectors()
    for name in names:
        print(f"Model {name} ...", flush=True)
        fns = loaders[name]()
        if name == "bge-small":
            vectors = {i: np.asarray(stored[i], dtype=np.float32) for i in wanted}
        else:
            vectors = _embed_missing(fns, index.fingerprint, texts, wanted)
        searcher = InMemoryVectorSearcher(fns.model_id, fns.query, vectors)
        for experiment in (
            Experiment(f"{name}_vector", "vector", query_expansion=False),
            Experiment(f"{name}_hybrid", "hybrid"),
        ):
            outcomes = await run_experiment(
                experiment, index, cases, searcher, None, chunk_ids=sample
            )
            report = build_report(experiment, outcomes, index, searcher, None, DEFAULT_CASES)
            report["kind"] = "models"
            report["config"]["vector_search"] = "in-memory exact cosine via production Retriever"
            report["config"]["sample"] = (
                {"chunks": len(sample), "of": len(all_ids), "seed": SAMPLE_SEED} if sample else None
            )
            path = write_report(report, publish)
            m, jargon = report["metrics"], report["by_tag"]["jargon"]
            print(
                f"  {experiment.mode:6s} recall@5={m['recall@5']} recall@10={m['recall@10']} "
                f"mrr@10={m['mrr@10']} jargon recall@10={jargon.get('recall@10')}"
                f" -> {path.name}",
                flush=True,
            )
            reports.append(report)
    await index.sessionmaker.kw["bind"].dispose()
    return reports
