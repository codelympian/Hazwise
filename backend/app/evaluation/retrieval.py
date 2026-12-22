"""Run retrieval experiments over the eval index and write result files."""

import hashlib
import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.embeddings.base import EmbeddingProvider
from app.evaluation.dataset import (
    CORPUS_ROOT,
    DEFAULT_CASES,
    REPO_ROOT,
    RetrievalCase,
    is_synthetic_corpus,
)
from app.evaluation.index import ChunkSettings, EvalIndex, build_index
from app.evaluation.metrics import QueryOutcome, latency_summary, score_separation, summarize
from app.retrieval.rerank import Reranker
from app.retrieval.search import PgVectorSearcher, VectorSearcher
from app.retrieval.service import Retriever
from app.retrieval.types import RERANKED_MODES, RankingMode, RetrievalConfig, RetrievalFilters

RESULTS_DIR = REPO_ROOT / "eval" / "results"
TOP_K = 10  # metrics look at the top 10; the assistant itself uses top 8


@dataclass(frozen=True)
class Experiment:
    name: str
    mode: RankingMode
    query_expansion: bool = True
    rerank_candidates: int = 20
    rerank_max_tokens: int | None = None  # None = the configured default
    chunking: ChunkSettings = field(default_factory=ChunkSettings)


SUITES: dict[str, list[Experiment]] = {
    # CI gates what the app runs by default.
    "fast": [Experiment("windows_rerank12", "hybrid_windows_rerank", rerank_candidates=12)],
    "full": [
        Experiment("vector", "vector", query_expansion=False),
        Experiment("keyword_no_expansion", "keyword", query_expansion=False),
        Experiment("keyword", "keyword"),
        Experiment("hybrid_no_expansion", "hybrid", query_expansion=False),
        Experiment("hybrid", "hybrid"),
        Experiment("hybrid_rerank10", "hybrid_rerank", rerank_candidates=10),
        Experiment(
            "hybrid_rerank10_len512", "hybrid_rerank", rerank_candidates=10, rerank_max_tokens=512
        ),
        Experiment("hybrid_rerank20", "hybrid_rerank", rerank_candidates=20),
        # Chunk-size experiment: the same two strongest setups on smaller chunks.
        Experiment("hybrid_t250", "hybrid", chunking=ChunkSettings(target_tokens=250)),
        Experiment(
            "hybrid_rerank20_t250",
            "hybrid_rerank",
            rerank_candidates=20,
            chunking=ChunkSettings(250),
        ),
    ],
}

# Real public reports (ADR-084): the production setup against the reranked ones (item 10).
SUITES["real"] = [
    Experiment("hybrid", "hybrid"),
    Experiment("hybrid_rerank10", "hybrid_rerank", rerank_candidates=10),
    Experiment("hybrid_rerank20", "hybrid_rerank", rerank_candidates=20),
    Experiment(
        "hybrid_rerank20_len512", "hybrid_rerank", rerank_candidates=20, rerank_max_tokens=512
    ),
]

# Blended ranking (after the Q1 re-test): the reranked pool ordered by RRF of the hybrid
# and reranker orders, on both question sets. Measured only; the default stays `hybrid`.
SUITES["blend"] = [
    Experiment("hybrid_blend10", "hybrid_blend", rerank_candidates=10),
    Experiment("hybrid_blend20", "hybrid_blend", rerank_candidates=20),
    Experiment(
        "hybrid_blend20_len512", "hybrid_blend", rerank_candidates=20, rerank_max_tokens=512
    ),
]

# Short windows + BM25 (ADR-093), without and with the small rerank (the default).
WINDOWS = [
    Experiment("windows", "hybrid_windows"),
    Experiment("windows_rerank12", "hybrid_windows_rerank", rerank_candidates=12),
]
SUITES["windows"] = [Experiment("hybrid", "hybrid"), *WINDOWS]
SUITES["full"] += WINDOWS
SUITES["real"] += WINDOWS

# Hypothesis test (ADR-030): does the 256-token rerank cap cause the drop on 400-token chunks?
SUITES["rerank_length"] = [
    Experiment(
        "hybrid_rerank10_len512", "hybrid_rerank", rerank_candidates=10, rerank_max_tokens=512
    ),
]

_TAGS = ("procedure", "permit", "jsa", "incident", "log", "jargon", "paraphrase")
# A case the app is known not to handle yet: reported on its own, kept out of the headline.
KNOWN_LIMITATION = "known_limitation"


def headline_outcomes(outcomes: Sequence[QueryOutcome]) -> list[QueryOutcome]:
    return [o for o in outcomes if KNOWN_LIMITATION not in o.tags]


def corpus_label(corpus: Path) -> str:
    """ "synthetic" for the default corpus, else the folder name (e.g. "real")."""
    return "synthetic" if is_synthetic_corpus(corpus) else corpus.name


def report_name(name: str, corpus: Path) -> str:
    """Report names carry the corpus, so a real-document run never overwrites a synthetic
    result file."""
    label = corpus_label(corpus)
    return name if label == "synthetic" else f"{label}_{name}"


async def run_experiment(
    experiment: Experiment,
    index: EvalIndex,
    cases: list[RetrievalCase],
    vector_searcher: VectorSearcher,
    reranker: Reranker | None,
    chunk_ids: tuple[uuid.UUID, ...] = (),
) -> list[QueryOutcome]:
    """Run one configuration through the production Retriever. `chunk_ids` restricts every
    search (vector and keyword alike) to a sample of the index, for slow models."""
    config = RetrievalConfig(
        mode=experiment.mode,
        candidates=get_settings().retrieval_candidates,
        top_n=TOP_K,
        rerank_candidates=experiment.rerank_candidates,
        rrf_k=get_settings().rrf_k,
        query_expansion=experiment.query_expansion,
        max_per_document=get_settings().retrieval_max_per_document,
    )
    gold = await index.gold_counts(cases, restrict=chunk_ids)
    filters = RetrievalFilters(chunk_ids=chunk_ids)
    previous_max = reranker.max_tokens if reranker is not None else None
    if experiment.rerank_max_tokens and reranker is not None:
        reranker.set_max_tokens(experiment.rerank_max_tokens)
    outcomes = []
    async with index.sessionmaker() as session:
        retriever = Retriever(
            session,
            index.ctx,
            vector_searcher,
            reranker if experiment.mode in RERANKED_MODES else None,
            config,
        )
        for case in cases:
            started = time.perf_counter()
            result = await retriever.retrieve(case.question, filters)
            latency = (time.perf_counter() - started) * 1000
            top = result.chunks[0] if result.chunks else None
            top_score = None
            if top is not None:
                top_score = top.rerank_score if top.rerank_score is not None else top.rrf_score
            outcomes.append(
                QueryOutcome(
                    case_id=case.id,
                    tags=case.tags,
                    flags=[case.is_gold(c.filename, c.text) for c in result.chunks],
                    n_gold=gold[case.id],
                    latency_ms=latency,
                    top_score=top_score,
                    retrieved=[
                        f"{c.filename} › {c.section_path or c.header}" for c in result.chunks[:3]
                    ],
                )
            )
    if reranker is not None and previous_max is not None:
        reranker.set_max_tokens(previous_max)  # restore for the next experiment
    return outcomes


def build_report(
    experiment: Experiment,
    outcomes: list[QueryOutcome],
    index: EvalIndex,
    vector_searcher: VectorSearcher,
    reranker: Reranker | None,
    cases_path: Path,
    corpus: Path = CORPUS_ROOT,
) -> dict[str, Any]:
    tags = (
        (*_TAGS, KNOWN_LIMITATION) if any(KNOWN_LIMITATION in o.tags for o in outcomes) else _TAGS
    )
    by_tag = {tag: summarize([o for o in outcomes if tag in o.tags]) for tag in tags}
    headline = headline_outcomes(outcomes)
    held_out = "heldout_" if cases_path.stem.startswith("heldout") else ""
    return {
        "kind": "retrieval",
        "name": report_name(held_out + experiment.name, corpus),
        "corpus": corpus_label(corpus),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "config": {
            **{k: v for k, v in asdict(experiment).items() if k != "chunking"},
            "chunk_target_tokens": experiment.chunking.target_tokens,
            "chunk_overlap_ratio": experiment.chunking.overlap_ratio,
            "top_k": TOP_K,
            "candidates_per_search": get_settings().retrieval_candidates,
            "max_per_document": get_settings().retrieval_max_per_document,
            "rrf_k": get_settings().rrf_k,
            "rerank_max_tokens": experiment.rerank_max_tokens or get_settings().rerank_max_tokens,
            "embedding_model": vector_searcher.model_id,
            "reranker_model": reranker.model_id
            if reranker and experiment.mode in RERANKED_MODES
            else None,
            "index_fingerprint": index.fingerprint,
            "index_chunks": index.chunk_count,
        },
        "dataset": {
            "path": str(cases_path.relative_to(REPO_ROOT)).replace("\\", "/"),
            "sha256": hashlib.sha256(cases_path.read_bytes()).hexdigest()[:16],
            "answerable": sum(o.answerable for o in headline),
            "unanswerable": sum(not o.answerable for o in headline),
            "known_limitations": len(outcomes) - len(headline),
        },
        "metrics": summarize(headline),
        "by_tag": by_tag,
        "latency": latency_summary(outcomes),
        "score_separation": score_separation(headline),
        "per_query": [
            {
                "id": o.case_id,
                "first_rank": o.first_rank,
                "gold_found_top10": sum(o.flags),
                "gold_total": o.n_gold,
                "latency_ms": round(o.latency_ms, 1),
                "top_score": None if o.top_score is None else round(o.top_score, 4),
                "top3": o.retrieved,
            }
            for o in outcomes
        ],
    }


def write_report(
    report: dict[str, Any], publish: bool, public: dict[str, Any] | None = None
) -> Path:
    """Write the run to eval/results/ (git-ignored) and, when publishing, to published/.
    `public` replaces the published copy's content, e.g. without text quoted from the
    real reports; the local copy always keeps everything."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    path = RESULTS_DIR / f"{stamp}_{report['kind']}_{report['name']}.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    if publish:
        published = RESULTS_DIR / "published"
        published.mkdir(exist_ok=True)
        (published / f"{report['kind']}_{report['name']}.json").write_text(
            json.dumps(public or report, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    return path


async def run_suite(
    suite: str,
    embedder: EmbeddingProvider,
    reranker: Reranker | None,
    publish: bool,
    cases_path: Path = DEFAULT_CASES,
    corpus: Path = CORPUS_ROOT,
) -> list[dict[str, Any]]:
    from app.evaluation.dataset import load_cases

    cases = load_cases(cases_path)
    searcher = PgVectorSearcher(embedder, get_settings().hnsw_ef_search)
    indexes: dict[ChunkSettings, EvalIndex] = {}
    reports = []
    for experiment in SUITES[suite]:
        if experiment.chunking not in indexes:
            indexes[experiment.chunking] = await build_index(
                embedder, experiment.chunking, corpus=corpus
            )
        index = indexes[experiment.chunking]
        print(f"Running {experiment.name} ({len(cases)} questions) ...", flush=True)
        outcomes = await run_experiment(experiment, index, cases, searcher, reranker)
        report = build_report(experiment, outcomes, index, searcher, reranker, cases_path, corpus)
        path = write_report(report, publish)
        m = report["metrics"]
        print(
            f"  recall@5={m['recall@5']} recall@10={m['recall@10']} "
            f"hit@5={m['hit@5']} mrr@10={m['mrr@10']}"
            f"  mean latency {report['latency']['mean_ms']} ms -> {path.name}",
            flush=True,
        )
        reports.append(report)
    for index in indexes.values():
        await index.sessionmaker.kw["bind"].dispose()
    return reports
