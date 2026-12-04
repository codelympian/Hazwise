"""Retrieval metrics. Pure functions, unit-tested.

For one question, `flags[i]` says whether the result at rank i+1 is a gold chunk,
and `n_gold` is how many gold chunks exist in the whole index for that question.

- Recall@k: share of the question's gold chunks found in the top k.
- Hit@k:    1 if at least one gold chunk is in the top k, else 0.
- MRR@k:    1 / rank of the first gold chunk within the top k, else 0.

Averages are over answerable questions only. Unanswerable ones have no gold and
are analysed separately (score distributions for the Phase 4 refusal threshold).
"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass, field


def recall_at_k(flags: Sequence[bool], n_gold: int, k: int) -> float:
    if n_gold <= 0:
        raise ValueError("recall is undefined for a question with no gold chunks")
    return sum(flags[:k]) / n_gold


def hit_at_k(flags: Sequence[bool], k: int) -> float:
    return 1.0 if any(flags[:k]) else 0.0


def reciprocal_rank(flags: Sequence[bool], k: int) -> float:
    for rank, flag in enumerate(flags[:k], start=1):
        if flag:
            return 1.0 / rank
    return 0.0


@dataclass
class QueryOutcome:
    case_id: str
    tags: tuple[str, ...]
    flags: list[bool]
    n_gold: int
    latency_ms: float
    top_score: float | None = None  # best reranker (or similarity) score, for refusal analysis
    retrieved: list[str] = field(default_factory=list)  # "file › header" of the top results

    @property
    def answerable(self) -> bool:
        return self.n_gold > 0

    @property
    def first_rank(self) -> int | None:
        return next((i for i, f in enumerate(self.flags, start=1) if f), None)


def summarize(outcomes: Sequence[QueryOutcome], ks: Sequence[int] = (5, 10)) -> dict[str, float]:
    answerable = [o for o in outcomes if o.answerable]
    if not answerable:
        return {"n": 0}
    out: dict[str, float] = {"n": len(answerable)}
    for k in ks:
        out[f"recall@{k}"] = round(
            statistics.fmean(recall_at_k(o.flags, o.n_gold, k) for o in answerable), 3
        )
        out[f"hit@{k}"] = round(statistics.fmean(hit_at_k(o.flags, k) for o in answerable), 3)
    out["mrr@10"] = round(statistics.fmean(reciprocal_rank(o.flags, 10) for o in answerable), 3)
    return out


def latency_summary(outcomes: Sequence[QueryOutcome]) -> dict[str, float]:
    values = sorted(o.latency_ms for o in outcomes)
    if not values:
        return {}
    p95 = values[min(len(values) - 1, round(0.95 * (len(values) - 1)))]
    return {
        "mean_ms": round(statistics.fmean(values), 1),
        "p50_ms": round(statistics.median(values), 1),
        "p95_ms": round(p95, 1),
    }


def score_separation(outcomes: Sequence[QueryOutcome]) -> dict[str, float | None]:
    """Top-score statistics for answerable vs unanswerable questions (refusal threshold input)."""

    def stats(values: list[float]) -> tuple[float | None, float | None]:
        return (
            (round(statistics.fmean(values), 3), round(min(values), 3)) if values else (None, None)
        )

    ans = [o.top_score for o in outcomes if o.answerable and o.top_score is not None]
    una = [o.top_score for o in outcomes if not o.answerable and o.top_score is not None]
    ans_mean, ans_min = stats(ans)
    una_mean, _ = stats(una)
    return {
        "answerable_mean_top_score": ans_mean,
        "answerable_min_top_score": ans_min,
        "unanswerable_mean_top_score": una_mean,
        "unanswerable_max_top_score": round(max(una), 3) if una else None,
    }
