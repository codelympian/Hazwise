"""The blended ranking (experiment after the Q1 re-test): the reranked pool is ordered by
reciprocal rank fusion of its hybrid order and its reranker order, so a chunk both
rankers like rises and one only the reranker likes doesn't jump straight to the top."""

import uuid

from app.retrieval.fusion import blend_with_rerank
from app.retrieval.types import RetrievedChunk


def _chunk(name: str, rerank_score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        document_title=name,
        filename=f"{name}.pdf",
        doc_type="incident_report",
        header=name,
        body=name,
        section_path="",
        page_start=None,
        page_end=None,
        rerank_score=rerank_score,
    )


def test_the_blend_keeps_the_hybrid_leader_above_a_mild_reranker_favourite() -> None:
    # Hybrid order a, b, c. Reranker order b, c, a. Pure reranking gives b, c, a.
    a, b, c = _chunk("a", 0.1), _chunk("b", 0.9), _chunk("c", 0.5)
    blended = blend_with_rerank([a, b, c], k=60)
    assert [x.document_title for x in blended] == ["b", "a", "c"]


def test_the_blend_agrees_with_both_rankers_when_they_agree() -> None:
    a, b, c = _chunk("a", 0.9), _chunk("b", 0.5), _chunk("c", 0.1)
    assert [x.document_title for x in blend_with_rerank([a, b, c], k=60)] == ["a", "b", "c"]
