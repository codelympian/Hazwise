"""Embedding-model comparison (spec §5.3): bge-small vs bge-base vs bge-m3, vector search only.

All three models see the same chunks (default chunking) and the same questions.
Search runs in memory with exact cosine similarity, so the only difference is the
model. bge-m3 needs PyTorch, which never enters the runtime image (ADR-029): it
comes from the optional `eval-models` dependency group.
"""

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from huggingface_hub import snapshot_download

from app.config import get_settings, onnx_threads
from app.embeddings.fastembed_provider import FastEmbedProvider
from app.evaluation.dataset import CORPUS_ROOT, DEFAULT_CASES, RetrievalCase, load_cases
from app.evaluation.metrics import QueryOutcome, latency_summary, summarize
from app.evaluation.retrieval import TOP_K, write_report
from app.ingestion.pipeline import analyze
from app.ingestion.validate import validate_upload
from app.worker.ingest import chunker_from_settings

BGE_BASE = (
    "BAAI/bge-base-en-v1.5",
    "Qdrant/bge-base-en-v1.5-onnx-Q",
    "199291fdd1aa89faf9c20b722dc72ad5e17aa0d0",
)
BGE_M3 = ("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181")
# bge-m3's repo holds the same weights in several formats (4.6 GB). Fetch only these.
BGE_M3_PATTERNS = ["*.json", "pytorch_model.bin", "sentencepiece.bpe.model", "1_Pooling/*"]


@dataclass
class EmbedFns:
    model_id: str
    passages: Callable[[list[str]], np.ndarray]
    query: Callable[[str], np.ndarray]


def _normalize(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1, norms)


def _bge_small() -> EmbedFns:
    provider = FastEmbedProvider(get_settings())
    return EmbedFns(
        provider.model_id,
        lambda texts: np.array(provider.embed_passages(texts)),
        lambda text: np.array(provider.embed_query(text)),
    )


def _bge_base(download: bool) -> EmbedFns:
    from fastembed import TextEmbedding

    name, repo, revision = BGE_BASE
    path = snapshot_download(
        repo,
        revision=revision,
        cache_dir=get_settings().model_cache_dir,
        local_files_only=not download,
    )
    model = TextEmbedding(
        model_name=name, specific_model_path=path, threads=onnx_threads(get_settings())
    )
    return EmbedFns(
        f"{name}@{revision[:12]}",
        lambda texts: np.array(list(model.passage_embed(texts))),
        lambda text: np.array(next(iter(model.query_embed(text)))),
    )


def _bge_m3(download: bool) -> EmbedFns:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:  # pragma: no cover - depends on the optional group
        raise SystemExit(
            "bge-m3 needs the optional eval dependencies: "
            "`uv sync --group eval-models` (see ADR-029)."
        ) from exc
    name, revision = BGE_M3
    path = snapshot_download(
        name,
        revision=revision,
        cache_dir=get_settings().model_cache_dir,
        allow_patterns=BGE_M3_PATTERNS,
        local_files_only=not download,
    )
    model = SentenceTransformer(path, device="cpu")
    # bge-m3 uses no query instruction; dense embeddings, normalized for cosine.
    return EmbedFns(
        f"{name}@{revision[:12]}",
        lambda texts: model.encode(
            texts, batch_size=16, normalize_embeddings=True, show_progress_bar=False
        ),
        lambda text: model.encode([text], normalize_embeddings=True, show_progress_bar=False)[0],
    )


def corpus_chunks() -> list[tuple[str, str]]:
    """(filename, header+body) for every org-A chunk at the default chunk settings."""
    import json

    chunker = chunker_from_settings(FastEmbedProvider(get_settings()))
    manifest = json.loads((CORPUS_ROOT / "manifest.json").read_text(encoding="utf-8"))
    chunks: list[tuple[str, str]] = []
    for entry in manifest:
        if entry["org"] != "A":
            continue
        data = (CORPUS_ROOT / entry["path"]).read_bytes()
        validated = validate_upload(Path(entry["path"]).name, data, 20 * 1024 * 1024)
        for draft in analyze(data, validated.file_type, validated.filename, chunker).chunks:
            chunks.append((validated.filename, draft.embed_text))
    return chunks


def evaluate_model(
    fns: EmbedFns, chunks: Sequence[tuple[str, str]], cases: list[RetrievalCase]
) -> dict[str, Any]:
    started = time.perf_counter()
    matrix = _normalize(np.asarray(fns.passages([text for _, text in chunks]), dtype=np.float32))
    index_seconds = time.perf_counter() - started
    outcomes = []
    for case in cases:
        t0 = time.perf_counter()
        query = np.asarray(fns.query(case.question), dtype=np.float32)
        query = query / (np.linalg.norm(query) or 1.0)
        scores = matrix @ query
        top = np.argsort(-scores)[:TOP_K]
        latency = (time.perf_counter() - t0) * 1000
        outcomes.append(
            QueryOutcome(
                case_id=case.id,
                tags=case.tags,
                flags=[case.is_gold(chunks[i][0], chunks[i][1]) for i in top],
                n_gold=sum(case.is_gold(f, t) for f, t in chunks),
                latency_ms=latency,
                top_score=float(scores[top[0]]),
            )
        )
    return {
        "kind": "models",
        "name": fns.model_id.split("@")[0].split("/")[-1],
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": {
            "model": fns.model_id,
            "mode": "vector (exact cosine, in memory)",
            "top_k": TOP_K,
            "chunks": len(chunks),
        },
        "metrics": summarize(outcomes),
        "by_tag": {
            tag: summarize([o for o in outcomes if tag in o.tags])
            for tag in ("jargon", "paraphrase", "procedure", "incident")
        },
        "latency": {**latency_summary(outcomes), "index_build_s": round(index_seconds, 1)},
        "per_query": [
            {"id": o.case_id, "first_rank": o.first_rank, "gold_total": o.n_gold} for o in outcomes
        ],
    }


def run_models(
    publish: bool, download: bool, only: list[str] | None = None
) -> list[dict[str, Any]]:
    loaders: dict[str, Callable[[], EmbedFns]] = {
        "bge-small": _bge_small,
        "bge-base": lambda: _bge_base(download),
        "bge-m3": lambda: _bge_m3(download),
    }
    cases = load_cases(DEFAULT_CASES)
    print("Chunking the corpus ...", flush=True)
    chunks = corpus_chunks()
    reports = []
    for name, loader in loaders.items():
        if only and name not in only:
            continue
        print(f"Embedding {len(chunks)} chunks with {name} ...", flush=True)
        report = evaluate_model(loader(), chunks, cases)
        path = write_report(report, publish)
        m = report["metrics"]
        print(
            f"  recall@5={m['recall@5']} recall@10={m['recall@10']} mrr@10={m['mrr@10']}  "
            f"jargon recall@10={report['by_tag']['jargon'].get('recall@10')} -> {path.name}",
            flush=True,
        )
        reports.append(report)
    return reports
