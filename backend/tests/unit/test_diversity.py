"""One long document can't take every slot (real-document brief item 7, ADR-083).

In the owner's test, a 148-page report filled all 8 sources, so a question about
isolation never saw the 13-incident volume that discusses it most.
"""

import uuid

from app.retrieval.diversity import cap_per_document
from app.retrieval.types import RetrievedChunk

LONG, SHORT_A, SHORT_B = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _chunk(document_id: uuid.UUID, name: str) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=document_id,
        document_title=name,
        filename=f"{name}.pdf",
        doc_type="incident_report",
        header=name,
        body=name,
        section_path="",
        page_start=None,
        page_end=None,
    )


def _names(chunks: list[RetrievedChunk]) -> list[str]:
    return [c.header for c in chunks]


def test_a_document_keeps_at_most_its_cap_and_the_rest_go_to_others() -> None:
    ranked = [_chunk(LONG, f"long{i}") for i in range(6)]
    ranked += [_chunk(SHORT_A, "a"), _chunk(SHORT_B, "b")]
    top = cap_per_document(ranked, top_n=5, max_per_document=3)
    assert _names(top) == ["long0", "long1", "long2", "a", "b"]  # still in rank order


def test_with_too_few_other_documents_the_skipped_chunks_fill_the_slots() -> None:
    # A question about one report: the candidates are mostly that report.
    ranked = [_chunk(LONG, f"long{i}") for i in range(4)]
    ranked.insert(2, _chunk(SHORT_A, "a"))
    ranked += [_chunk(LONG, f"long{i}") for i in range(4, 8)]
    top = cap_per_document(ranked, top_n=6, max_per_document=3)
    assert _names(top) == ["long0", "long1", "a", "long2", "long3", "long4"]


def test_a_cap_of_zero_keeps_the_ranking_as_it_is() -> None:
    ranked = [_chunk(LONG, f"long{i}") for i in range(6)] + [_chunk(SHORT_A, "a")]
    assert _names(cap_per_document(ranked, top_n=5, max_per_document=0)) == _names(ranked[:5])


def test_fewer_candidates_than_slots_returns_them_all() -> None:
    ranked = [_chunk(LONG, "long0"), _chunk(SHORT_A, "a")]
    assert _names(cap_per_document(ranked, top_n=8, max_per_document=3)) == ["long0", "a"]
