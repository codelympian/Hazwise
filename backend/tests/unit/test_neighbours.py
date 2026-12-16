"""Merging each top chunk with the chunk that follows it (real-document brief, item 2).

In the owner's test, three answers were in the chunk right after a retrieved one.
These tests pin the merge: what is appended, what is never repeated, and that the
ranked order and the other documents' chunks are kept.
"""

import uuid

from app.retrieval.neighbours import merge_neighbours, wanted_neighbours
from app.retrieval.types import RetrievedChunk

DOC_A, DOC_B = uuid.uuid4(), uuid.uuid4()


def chunk(
    doc: uuid.UUID,
    index: int,
    body: str,
    *,
    section: str = "Summary",
    pages: tuple[int, int] = (1, 1),
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid5(doc, str(index)),
        document_id=doc,
        document_title="Report",
        filename="r.pdf",
        doc_type="incident_report",
        header=f"Report › {section}",
        body=body,
        section_path=section,
        page_start=pages[0],
        page_end=pages[1],
        chunk_index=index,
    )


def test_a_top_chunk_gets_the_next_one_without_the_repeated_overlap() -> None:
    first = chunk(DOC_A, 3, "The fire started at night. Staff called 9-1-1.", pages=(9, 9))
    after = chunk(DOC_A, 4, "Staff called 9-1-1. No injuries were reported.", pages=(9, 10))
    [merged] = merge_neighbours([first], {(DOC_A, 4): after}, count=4)
    assert merged.body == (
        "The fire started at night. Staff called 9-1-1.\nNo injuries were reported."
    )
    assert (merged.chunk_id, merged.page_start, merged.page_end) == (first.chunk_id, 9, 10)
    assert merged.neighbour_ids == [after.chunk_id]
    assert first.body.endswith("9-1-1.")  # the ranked chunk itself isn't changed


def test_text_matching_only_the_end_of_a_word_is_not_treated_as_overlap() -> None:
    # The chunker repeats whole sentences, so a repeat starts at a word boundary.
    first = chunk(DOC_A, 3, "The crew sealed the bays.")
    after = chunk(DOC_A, 4, "ays. was the reading on the gauge.")
    [merged] = merge_neighbours([first], {(DOC_A, 4): after}, count=4)
    assert merged.body == "The crew sealed the bays.\nays. was the reading on the gauge."


def test_only_the_top_count_chunks_are_expanded() -> None:
    ranked = [chunk(DOC_A, i * 10, f"Body {i}.") for i in range(3)]
    following = {(DOC_A, i * 10 + 1): chunk(DOC_A, i * 10 + 1, f"Next {i}.") for i in range(3)}
    merged = merge_neighbours(ranked, following, count=2)
    assert [m.neighbour_ids != [] for m in merged] == [True, True, False]


def test_a_neighbour_ranked_lower_is_merged_up_and_not_repeated() -> None:
    first, other, after = chunk(DOC_A, 3, "A."), chunk(DOC_B, 0, "B."), chunk(DOC_A, 4, "C.")
    merged = merge_neighbours([first, other, after], {}, count=4)
    assert [m.chunk_id for m in merged] == [first.chunk_id, other.chunk_id]
    assert merged[0].body == "A.\nC."


def test_a_neighbour_already_shown_above_is_not_shown_twice() -> None:
    after, first = chunk(DOC_A, 4, "C."), chunk(DOC_A, 3, "A.")
    merged = merge_neighbours([after, first], {}, count=4)
    assert [(m.chunk_id, m.body) for m in merged] == [
        (after.chunk_id, "C."),
        (first.chunk_id, "A."),
    ]


def test_a_neighbour_from_the_next_section_is_marked_with_its_section() -> None:
    first = chunk(DOC_A, 3, "End of the summary.")
    after = chunk(DOC_A, 4, "The employee called 9-1-1.", section="Emergency Response")
    [merged] = merge_neighbours([first], {(DOC_A, 4): after}, count=4)
    assert merged.body == "End of the summary.\n\nEmergency Response\nThe employee called 9-1-1."


def test_the_last_chunk_of_a_document_and_count_zero_change_nothing() -> None:
    ranked = [chunk(DOC_A, 7, "Last chunk.")]
    assert merge_neighbours(ranked, {}, count=4)[0].body == "Last chunk."
    following = {(DOC_A, 8): chunk(DOC_A, 8, "More.")}
    assert merge_neighbours(ranked, following, count=0)[0].neighbour_ids == []


def test_wanted_neighbours_asks_only_for_chunks_not_already_ranked() -> None:
    ranked = [
        chunk(DOC_A, 3, "A."),
        chunk(DOC_A, 4, "B."),
        chunk(DOC_B, 0, "C."),
        chunk(DOC_B, 5, "D."),
    ]
    # A4 is merged into A3, and a merged chunk isn't expanded again: no fetch for A5.
    assert wanted_neighbours(ranked, count=3) == [(DOC_B, 1)]
