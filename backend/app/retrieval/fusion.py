"""Reciprocal rank fusion (RRF).

Vector and keyword scores live on different scales (cosine similarity vs ts_rank),
so adding them directly would be meaningless. RRF ignores the raw scores and uses
only each result's *rank* in each list:

    score(d) = sum over lists of 1 / (k + rank_in_list(d))

A document that ranks well in both lists rises to the top. k (60 by convention)
damps the influence of the very top ranks, so one list can't dominate.
"""

from collections.abc import Hashable, Sequence


def reciprocal_rank_fusion[T: Hashable](
    rankings: Sequence[Sequence[T]], k: int = 60
) -> list[tuple[T, float]]:
    """Fuse ranked lists (best first). Returns (item, score) sorted by score, best first.

    Ties keep the order in which items were first seen, so results are deterministic.
    """
    scores: dict[T, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores.items(), key=lambda pair: -pair[1])
