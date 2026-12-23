"""Which documents a question names, and what that does to the per-document cap (ADR-093)."""

import uuid

from app.retrieval.diversity import cap_per_document
from app.retrieval.named import name_words, named_documents
from app.retrieval.types import RetrievedChunk

BIO, VOL = uuid.uuid4(), uuid.uuid4()


def test_name_words_are_the_capitalised_ones() -> None:
    question = "What did the Bio-Lab employee in Conyers report to OSHA?"
    assert name_words(question) == ["Bio-Lab", "Conyers", "OSHA"]
    assert name_words("which incidents involved corrosion?") == []


def test_the_first_word_of_a_sentence_counts_only_if_it_looks_like_a_name() -> None:
    assert name_words("List corrosion findings. Compare them.") == []
    assert name_words("Bio-Lab: what burned? OSHA fined whom?") == ["Bio-Lab", "OSHA"]


# Counts are (word, document, chunks holding the word, chunks in the document).
def test_a_word_found_mostly_in_one_document_names_it() -> None:
    assert named_documents([("Bio-Lab", BIO, 200, 286), ("Bio-Lab", VOL, 3, 41)]) == {BIO}


def test_a_long_document_is_not_named_by_a_word_it_only_has_more_of() -> None:
    """30 of the 32 chunks with "PPE" are in the long report, but it is no more about PPE
    than the short ones."""
    short, other = uuid.uuid4(), uuid.uuid4()
    counts = [("PPE", BIO, 30, 286), ("PPE", short, 1, 3), ("PPE", other, 1, 3)]
    assert named_documents(counts) == set()


def test_a_word_spread_over_documents_names_none() -> None:
    assert named_documents([("CSB", BIO, 50, 100), ("CSB", VOL, 40, 100)]) == set()


def test_a_word_seen_once_or_twice_is_not_enough() -> None:
    assert named_documents([("Smith", BIO, 2, 4)]) == set()


def _chunk(document: uuid.UUID) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(), document_id=document, document_title="", filename="",
        doc_type="other", header="", body="", section_path="", page_start=None, page_end=None,
    )  # fmt: skip


def test_the_cap_is_lifted_only_for_the_named_document() -> None:
    ranked = [_chunk(BIO) for _ in range(5)] + [_chunk(VOL) for _ in range(5)]
    capped = cap_per_document(ranked, 6, 2)
    assert [c.document_id for c in capped].count(BIO) == 4  # 2, then leftover slots
    named = cap_per_document(ranked, 7, 2, uncapped={BIO})
    assert [c.document_id for c in named] == [BIO] * 5 + [VOL] * 2
